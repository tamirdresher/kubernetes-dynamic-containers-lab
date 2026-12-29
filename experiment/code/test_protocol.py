import hashlib
import json
import os
import pathlib
import sqlite3
import threading
import unittest
import uuid

from cluster import LOCAL
from protocol import Ledger


class SelectHook:
    """Pause only after a real SELECT cursor has returned and been finalized."""

    def __init__(self, connection, marker, callback):
        self.connection = connection
        self.marker = marker
        self.callback = callback
        self.used = False

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, *args):
        return self.connection.__exit__(*args)

    def execute(self, sql, *args):
        cursor = self.connection.execute(sql, *args)
        if self.marker in sql and not self.used:
            self.used = True
            callback = self.callback

            class Cursor:
                def fetchone(self):
                    row = cursor.fetchone()
                    cursor.close()
                    callback()
                    return row

            return Cursor()
        return cursor


def interleave_after_select(ledger, operation, competitor, marker):
    """A zero-timeout real competitor probes the held lock, then retries after commit."""
    ready = threading.Event()
    start = threading.Event()
    probed = threading.Event()
    release = threading.Event()
    observed = {}
    errors = []

    def compete():
        other = None
        try:
            other = Ledger(ledger.directory)
            other.db.execute("PRAGMA busy_timeout=0")
            ready.set()
            if not start.wait(5):
                raise TimeoutError("Main SELECT did not reach interleaving hook")
            try:
                observed["competitor_result"] = competitor(other)
                observed["probe"] = "completed_before_main_write"
            except sqlite3.OperationalError as error:
                if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY:
                    raise
                observed["probe"] = "SQLITE_BUSY"
                observed["competitor_transaction_after_busy"] = other.db.in_transaction
                # cancel's ordinary deferred context must roll back too.
                if other.db.in_transaction:
                    raise AssertionError("Competitor leaked a transaction after lock rejection")
                probed.set()
                if not release.wait(5):
                    raise TimeoutError("Main transaction was not released")
                other.db.execute("PRAGMA busy_timeout=5000")
                try:
                    observed["competitor_result"] = competitor(other)
                except ValueError as rejected:
                    observed["competitor_denied"] = str(rejected)
            finally:
                probed.set()
        except BaseException as error:
            errors.append(error)
            ready.set()
            probed.set()
        finally:
            if other is not None:
                other.close()

    thread = threading.Thread(target=compete)
    thread.start()
    original = ledger.db
    try:
        if not ready.wait(5) or errors:
            raise AssertionError(f"Competitor preparation failed: {errors}")

        def after_select():
            observed["writer_in_transaction_after_select"] = original.in_transaction
            start.set()
            if not probed.wait(5):
                raise TimeoutError("Competing SQLite probe did not finish")
            if errors:
                raise errors[0]

        ledger.db = SelectHook(original, marker, after_select)
        observed["main_result"] = operation()
    finally:
        ledger.db = original
        release.set()
        thread.join(timeout=6)
    if thread.is_alive():
        raise AssertionError("Competing connection thread failed to finish")
    if errors:
        raise errors[0]
    observed["final_task"] = ledger.db.execute(
        "SELECT state,epoch,attempt FROM tasks WHERE task='test'"
    ).fetchone()
    observed["receipts"] = ledger.db.execute("SELECT task,epoch,digest FROM receipts").fetchall()
    return observed


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.path = pathlib.Path(os.environ.get("ENG_F01_TEST_ROOT", str(LOCAL))) / ("unit-" + uuid.uuid4().hex)
        self.ledger = Ledger(self.path)

    def tearDown(self):
        self.ledger.close()
        import shutil
        shutil.rmtree(self.path)

    def result(self, task="test"):
        attempt, epoch = self.ledger.lease(task, "revision")
        artifact = {"revision": "revision", "value": "validated"}
        digest = hashlib.sha256(json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return {"task": task, "attempt": attempt, "epoch": epoch, "artifact": artifact, "digest": digest}

    def test_receipt_and_digest(self):
        result = self.result()
        self.ledger.persist_effect(result)
        self.ledger.receipt(result)
        with self.assertRaises(ValueError):
            self.ledger.receipt(result)
        self.assertEqual(self.ledger.db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0], 1)

    def test_cancellation_and_stale_epoch(self):
        stale = self.result()
        self.ledger.expire_for_failpoint(stale["task"])
        current = self.result()
        self.assertGreater(current["epoch"], stale["epoch"])
        with self.assertRaises(ValueError):
            self.ledger.receipt(stale)
        self.ledger.cancel(current["task"])
        with self.assertRaises(ValueError):
            self.ledger.receipt(current)

    def test_digest_mismatch_and_live_lease(self):
        result = self.result()
        with self.assertRaises(ValueError):
            self.ledger.lease("test", "revision")
        result["digest"] = "incorrect"
        with self.assertRaises(ValueError):
            self.ledger.persist_effect(result)
        self.assertEqual(list(self.ledger.artifacts.iterdir()), [])

    def test_receipt_serializes_cancellation_after_real_select(self):
        result = self.result()
        self.ledger.persist_effect(result)
        proof = interleave_after_select(
            self.ledger, lambda: self.ledger.receipt(result),
            lambda other: other.cancel("test"),
            "SELECT epoch,attempt,state,lease_until,revision",
        )
        self.assertTrue(proof["writer_in_transaction_after_select"])
        self.assertEqual(proof["probe"], "SQLITE_BUSY")
        self.assertEqual(proof["final_task"][:2], ("done", 1))
        self.assertEqual([row[1] for row in proof["receipts"]], [1])

    def test_competing_leases_serialize_after_real_select(self):
        self.result()
        self.ledger.expire_for_failpoint("test")
        proof = interleave_after_select(
            self.ledger, lambda: self.ledger.lease("test", "revision"),
            lambda other: other.lease("test", "revision"),
            "SELECT epoch,state,lease_until,revision",
        )
        self.assertTrue(proof["writer_in_transaction_after_select"])
        self.assertEqual(proof["probe"], "SQLITE_BUSY")
        self.assertEqual(proof["main_result"][1], 2)
        self.assertEqual(proof["final_task"], ("leased", 2, proof["main_result"][0]))
        self.assertEqual(proof["competitor_denied"], "Active lease cannot be stolen")

    def test_committed_other_connection_cancel_wins_before_receipt(self):
        result = self.result()
        other = Ledger(self.path)
        try:
            other.cancel("test")
            with self.assertRaisesRegex(ValueError, "Stale, cancelled, or duplicate"):
                self.ledger.receipt(result)
            self.assertFalse(self.ledger.db.in_transaction)
            self.assertEqual(other.db.execute("SELECT state,epoch FROM tasks").fetchone(), ("cancelled", 2))
            self.assertEqual(other.db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0], 0)
        finally:
            other.close()

    def test_busy_timeout_is_propagated_without_partial_lease_or_lock_leak(self):
        self.result()
        self.ledger.expire_for_failpoint("test")
        other = Ledger(self.path)
        try:
            self.assertEqual(self.ledger.db.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
            self.ledger.db.execute("PRAGMA busy_timeout=20")
            other.db.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError) as raised:
                self.ledger.lease("test", "revision")
            self.assertEqual(raised.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
            self.assertFalse(self.ledger.db.in_transaction)
            other.db.rollback()
            _, epoch = self.ledger.lease("test", "revision")
            self.assertEqual(epoch, 2)
            self.assertFalse(self.ledger.db.in_transaction)
        finally:
            other.db.rollback()
            other.close()

    def test_active_caller_transaction_is_not_committed_or_rolled_back(self):
        result = self.result()
        for operation in (lambda: self.ledger.lease("another", "revision"),
                          lambda: self.ledger.receipt(result)):
            self.ledger.db.execute("BEGIN IMMEDIATE")
            try:
                with self.assertRaisesRegex(RuntimeError, "ownership of a new transaction"):
                    operation()
                self.assertTrue(self.ledger.db.in_transaction)
            finally:
                self.ledger.db.rollback()
        self.assertEqual(self.ledger.db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0], 0)

    def test_validation_failure_rolls_back_and_releases_writer(self):
        self.result()
        with self.assertRaisesRegex(ValueError, "Workspace revision changed"):
            self.ledger.lease("test", "different")
        self.assertFalse(self.ledger.db.in_transaction)
        other = Ledger(self.path)
        try:
            other.db.execute("PRAGMA busy_timeout=0")
            self.assertEqual(other.lease("unrelated", "revision")[1], 1)
        finally:
            other.close()


if __name__ == "__main__":
    unittest.main()
