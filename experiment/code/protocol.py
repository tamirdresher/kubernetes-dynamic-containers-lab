"""Host-side lease/fencing/receipt demonstration; not a durable workflow product."""
from contextlib import contextmanager
import hashlib
import json
import pathlib
import sqlite3
import time
import uuid


class Ledger:
    def __init__(self, directory):
        self.directory = pathlib.Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.artifacts = self.directory / "artifacts"
        self.artifacts.mkdir(exist_ok=True)
        self.db = sqlite3.connect(self.directory / "tasks.sqlite", timeout=5.0)
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS tasks(
                task TEXT PRIMARY KEY, revision TEXT NOT NULL, epoch INTEGER NOT NULL,
                attempt TEXT, lease_until REAL, state TEXT NOT NULL, digest TEXT);
            CREATE TABLE IF NOT EXISTS events(
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
                task TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS receipts(
                task TEXT PRIMARY KEY, epoch INTEGER NOT NULL, digest TEXT NOT NULL);
        """)
        self.db.commit()

    def record(self, task, kind, **detail):
        self.db.execute("INSERT INTO events(at,task,kind,detail) VALUES(?,?,?,?)",
                        (time.time(), task, kind, json.dumps(detail, sort_keys=True)))

    @contextmanager
    def _write_transaction(self):
        if self.db.in_transaction:
            raise RuntimeError("lease and receipt require ownership of a new transaction")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def lease(self, task, revision, seconds=120):
        with self._write_transaction():
            row = self.db.execute("SELECT epoch,state,lease_until,revision FROM tasks WHERE task=?", (task,)).fetchone()
            if row:
                if row[3] != revision:
                    raise ValueError("Workspace revision changed for existing task")
                if row[1] in ("done", "cancelled"):
                    raise ValueError("Terminal task cannot be leased")
                if row[2] is not None and row[2] > time.time():
                    raise ValueError("Active lease cannot be stolen")
                epoch = row[0] + 1
            else:
                epoch = 1
            attempt = uuid.uuid4().hex[:16]
            self.db.execute("INSERT OR REPLACE INTO tasks VALUES(?,?,?,?,?,?,?)",
                            (task, revision, epoch, attempt, time.time() + seconds, "leased", None))
            self.record(task, "lease", epoch=epoch, attempt=attempt)
        return attempt, epoch

    def persist_effect(self, result):
        data = json.dumps(result["artifact"], sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(data).hexdigest()
        if digest != result["digest"]:
            raise ValueError("Artifact digest mismatch")
        destination = self.artifacts / (digest + ".json")
        if destination.exists():
            if destination.read_bytes() != data:
                raise ValueError("Content-address collision")
        else:
            with destination.open("xb") as stream:
                stream.write(data)
                stream.flush()
                import os
                os.fsync(stream.fileno())
        with self.db:
            self.record(result["task"], "artifact_effect_persisted", digest=digest, epoch=result["epoch"])
        return digest

    def receipt(self, result):
        with self._write_transaction():
            task = result["task"]
            row = self.db.execute("SELECT epoch,attempt,state,lease_until,revision FROM tasks WHERE task=?", (task,)).fetchone()
            if not row or row[2] != "leased" or row[0] != result["epoch"] or row[1] != result["attempt"]:
                raise ValueError("Stale, cancelled, or duplicate receipt")
            if row[3] < time.time() or row[4] != result["artifact"]["revision"]:
                raise ValueError("Expired lease or wrong revision")
            self.db.execute("INSERT INTO receipts VALUES(?,?,?)", (task, result["epoch"], result["digest"]))
            self.db.execute("UPDATE tasks SET state='done',digest=? WHERE task=?", (result["digest"], task))
            self.record(task, "receipt_committed", digest=result["digest"], epoch=result["epoch"])

    def cancel(self, task):
        with self.db:
            self.db.execute("UPDATE tasks SET state='cancelled',epoch=epoch+1,lease_until=NULL WHERE task=? AND state!='done'", (task,))
            self.record(task, "cancel")

    def expire_for_failpoint(self, task):
        with self.db:
            self.db.execute("UPDATE tasks SET lease_until=0 WHERE task=? AND state='leased'", (task,))
            self.record(task, "deterministic_lease_expiry_failpoint")

    def close(self):
        self.db.close()
