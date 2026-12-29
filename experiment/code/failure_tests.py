"""Bounded real Pod failures and deterministic host coordinator crash/recovery."""
import concurrent.futures
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time
import uuid

from benchmark import definition, worker_args, prepare, remove_pod, collect_container, parse_result
from cluster import NAME, NAMESPACE, ROOT, LOCAL, EVIDENCE, guard, kubectl, pod, wait
from protocol import Ledger
from smoke import patch, statuses, terminated
from worker import REVISION


def artifact_from_worker(name, container, task, attempt, epoch):
    output = kubectl(["exec", name, "-n", NAMESPACE, "-c", container, "--",
                      "python", "-c",
                      "from pathlib import Path;print((Path('/workspace')/" + repr(task) + "/'artifact.json').read_text())"]).stdout
    artifact = json.loads(output)
    digest = hashlib.sha256(json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"task": task, "attempt": attempt, "epoch": epoch, "artifact": artifact, "digest": digest}


def start_worker(name, task, attempt, epoch, delay=0):
    container = "job-" + attempt[:12]
    patch(name, {"spec": {"containers": [definition(container, worker_args(task, attempt, epoch, delay))]}})
    wait(lambda: statuses(name).get(container))
    return container


def stop_worker(name, container):
    patch(name, {"spec": {"containers": [{"name": container, "$patch": "delete"}]}})
    return wait(lambda: terminated(name, container))


def expect_denial(action):
    try:
        action()
    except ValueError as error:
        return str(error)
    raise AssertionError("Expected receipt denial")


def coordinator_crash(directory, result_path):
    ledger = Ledger(directory)
    result = json.loads(pathlib.Path(result_path).read_text(encoding="utf-8"))
    ledger.persist_effect(result)
    # Deliberately skip receipt and process teardown to model loss of acknowledgement.
    os._exit(73)


def run():
    identifier = uuid.uuid4().hex[:8]
    name = "dp-failures-" + identifier
    directory = LOCAL / ("failures-" + identifier)
    ledger = Ledger(directory)
    proofs = {"run_id": identifier, "cases": [], "ledger_relative": str(directory.relative_to(ROOT))}
    try:
        setup = prepare(name, dynamic=True)
        task = "lost-ack-" + identifier
        attempt, epoch = ledger.lease(task, REVISION)
        container = start_worker(name, task, attempt, epoch, delay=90)
        wait(lambda: "artifact_effect" in kubectl(["logs", name, "-n", NAMESPACE, "-c", container]).stdout)
        first_result = artifact_from_worker(name, container, task, attempt, epoch)
        result_path = directory / "first-result.json"
        result_path.write_text(json.dumps(first_result), encoding="utf-8")
        # A separate actual Python coordinator process commits the artifact effect then exits73.
        crashed = subprocess.run([sys.executable, __file__, "coordinator-crash", str(directory), str(result_path)],
                                 capture_output=True, text=True, timeout=30)
        assert crashed.returncode == 73
        stopped = stop_worker(name, container)
        assert stopped["state"]["terminated"]["exitCode"] != 0
        assert ledger.db.execute("SELECT COUNT(*) FROM receipts WHERE task=?", (task,)).fetchone()[0] == 0
        ledger.close()
        ledger = Ledger(directory)
        ledger.expire_for_failpoint(task)
        retry_attempt, retry_epoch = ledger.lease(task, REVISION)
        stale_denial = expect_denial(lambda: ledger.receipt(first_result))
        retry = start_worker(name, task, retry_attempt, retry_epoch)
        output, retry_status = collect_container(name, retry)
        _, second_result = parse_result(output)
        ledger.persist_effect(second_result)
        ledger.receipt(second_result)
        assert first_result["digest"] == second_result["digest"]
        duplicate_denial = expect_denial(lambda: ledger.receipt(second_result))
        assert ledger.db.execute("SELECT COUNT(*) FROM receipts WHERE task=?", (task,)).fetchone()[0] == 1
        assert len(list(ledger.artifacts.glob("*.json"))) == 1
        stop_worker(name, retry)
        proofs["cases"].append({
            "case": "worker-loss-after-effect-before-receipt-and-coordinator-crash",
            "status": "PASS", "task": task, "first_attempt": attempt, "retry_attempt": retry_attempt,
            "epochs": [epoch, retry_epoch], "coordinator_process_exit": crashed.returncode,
            "first_worker_terminated": stopped, "retry_worker_terminated": retry_status,
            "artifact_digest": second_result["digest"], "host_content_addressed_artifact_count": 1,
            "durable_receipt_count": 1, "stale_receipt_denial": stale_denial,
            "duplicate_receipt_denial": duplicate_denial,
            "qualification": "Deterministic failpoint, not arbitrary network chaos. Demonstrates this content-addressed file effect and SQLite receipt only, not exactly-once arbitrary external side effects.",
        })

        # Acknowledged artifact survives deletion; only scratch inside emptyDir is lost.
        kubectl(["exec", name, "-n", NAMESPACE, "-c", "keeper", "--", "python", "-c",
                 "from pathlib import Path;Path('/workspace/lost-scratch.txt').write_text('must-disappear')"])
        pending_task = "pod-loss-pending-" + identifier
        pending_attempt, pending_epoch = ledger.lease(pending_task, REVISION)
        old_uid = pod(name)["metadata"]["uid"]
        remove_pod(name)
        replacement = prepare(name, dynamic=True)
        assert replacement["pod_uid"] != old_uid
        scratch = kubectl(["exec", name, "-n", NAMESPACE, "-c", "keeper", "--", "python", "-c",
                           "from pathlib import Path;print(Path('/workspace/lost-scratch.txt').exists())"]).stdout.strip()
        assert scratch == "False"
        assert (ledger.artifacts / (second_result["digest"] + ".json")).exists()
        ledger.close()
        ledger = Ledger(directory)
        ledger.expire_for_failpoint(pending_task)
        resume_attempt, resume_epoch = ledger.lease(pending_task, REVISION)
        resumed = start_worker(name, pending_task, resume_attempt, resume_epoch)
        output, state = collect_container(name, resumed)
        _, resumed_result = parse_result(output)
        ledger.persist_effect(resumed_result)
        ledger.receipt(resumed_result)
        stop_worker(name, resumed)
        proofs["cases"].append({
            "case": "whole-workspace-pod-delete-and-new-uid-recovery", "status": "PASS",
            "old_pod_uid": old_uid, "new_pod_uid": replacement["pod_uid"],
            "scratch_exists_after_replacement": False, "acknowledged_external_artifact_survived": True,
            "pending_task_epochs": [pending_epoch, resume_epoch],
            "pending_task_attempts": [pending_attempt, resume_attempt],
            "resumed_result_digest": resumed_result["digest"],
            "qualification": "Fixture workspace rebuilt from deterministic revision; emptyDir files are NOT persistent. External content-addressed artifacts and SQLite survive; transparent whole-workspace/process restoration is not claimed.",
        })

        task = "cancel-" + identifier
        attempt, epoch = ledger.lease(task, REVISION)
        container = "job-" + attempt[:12]
        patch(name, {"spec": {"containers": [definition(container, worker_args(task, attempt, epoch, delay=90))]}})
        cancel_at = time.perf_counter_ns()
        ledger.cancel(task)
        immediate = patch(name, {"spec": {"containers": [{"name": container, "$patch": "delete"}]}}, check=False)
        if immediate.returncode:
            wait(lambda: statuses(name).get(container))
            final_status = stop_worker(name, container)
        else:
            final_status = wait(lambda: terminated(name, container))
        denial = expect_denial(lambda: ledger.receipt({
            "task": task, "attempt": attempt, "epoch": epoch,
            "artifact": {"revision": REVISION}, "digest": "not-accepted"}))
        proofs["cases"].append({
            "case": "immediate-cancel-and-physical-removal", "status": "PASS",
            "first_remove_exit": immediate.returncode, "first_remove_stderr": immediate.stderr,
            "final_terminated_status": final_status,
            "cancel_to_observed_termination_ms": (time.perf_counter_ns() - cancel_at) / 1e6,
            "late_receipt_denied": denial,
        })

        keeper_before = statuses(name)["keeper"]
        readiness_worker = definition("readiness-worker", ["python", "-u", "-c", "import time;time.sleep(120)"])
        readiness_worker["readinessProbe"] = {
            "exec": {"command": ["python", "-c", "raise SystemExit(1)"]},
            "periodSeconds": 1, "failureThreshold": 1,
        }
        patch(name, {"spec": {"containers": [readiness_worker]}})
        wait(lambda: statuses(name).get("readiness-worker", {}).get("state", {}).get("running"))
        unready = wait(lambda: pod(name) if any(c["type"] == "Ready" and c["status"] == "False"
                                              for c in pod(name)["status"].get("conditions", [])) else None)
        stop_worker(name, "readiness-worker")
        restored = wait(lambda: pod(name) if any(c["type"] == "Ready" and c["status"] == "True"
                                               for c in pod(name)["status"].get("conditions", [])) else None)
        keeper_after = statuses(name)["keeper"]
        assert keeper_before["containerID"] == keeper_after["containerID"]
        assert keeper_before["restartCount"] == keeper_after["restartCount"]
        proofs["cases"].append({
            "case": "new-worker-readiness-affects-whole-pod", "status": "PASS",
            "not_ready_conditions": unready["status"]["conditions"],
            "ready_after_removal_conditions": restored["status"]["conditions"],
            "keeper_container_id_unchanged": keeper_after["containerID"],
            "keeper_restart_count_unchanged": keeper_after["restartCount"],
            "qualification": "Readiness transition observed; no Service endpoint/traffic test was performed.",
        })

        # Real stale-resourceVersion conflict; reread/reconcile instead of replaying a lost response.
        baseline = pod(name)
        rv = baseline["metadata"]["resourceVersion"]
        names = ["conflict-" + uuid.uuid4().hex[:6] for _ in range(2)]

        def update(which, resource_version):
            return patch(name, {
                "metadata": {"resourceVersion": resource_version},
                "spec": {"containers": [definition(which, ["python", "-u", "-c", "import time;time.sleep(120)"], keeper=True)]},
            }, check=False)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda value: update(value, rv), names))
        conflicts = [r for r in responses if r.returncode and "Conflict" in r.stderr]
        assert conflicts, [r.stderr for r in responses]
        for target in names:
            current = pod(name)
            if target not in {c["name"] for c in current["spec"]["containers"]}:
                # Retry recomputes from current desired state; strategy merges by container name.
                retried = update(target, current["metadata"]["resourceVersion"])
                if retried.returncode:
                    current = pod(name)
                    retried = update(target, current["metadata"]["resourceVersion"])
                assert retried.returncode == 0, retried.stderr
        current = pod(name)
        assert set(names).issubset({c["name"] for c in current["spec"]["containers"]})
        # Discarded-response reconciliation: an already present desired name is not re-added.
        reconciled_existing = [c["name"] for c in current["spec"]["containers"] if c["name"] in names]
        assert sorted(reconciled_existing) == sorted(names)
        for target in names:
            wait(lambda target=target: statuses(name).get(target))
            stop_worker(name, target)
        proofs["cases"].append({
            "case": "concurrent-stale-version-conflict-and-reconcile", "status": "PASS",
            "shared_initial_resource_version": rv, "container_names": names,
            "initial_responses": [{"exit": r.returncode, "stderr": r.stderr} for r in responses],
            "reconciled_exactly_one_entry_each": reconciled_existing,
            "qualification": "Real API conflict, plus read-after-discarded-response reconciliation; not actual network packet loss.",
        })
        proofs["result"] = "PASS"
    finally:
        ledger.close()
        present = kubectl(["get", "pod", name, "-n", NAMESPACE, "-o", "name"], check=False)
        if present.returncode == 0:
            remove_pod(name)
        (EVIDENCE / ("failure-proof-" + identifier + ".json")).write_text(json.dumps(proofs, indent=2), encoding="utf-8")
    print(json.dumps({"result": proofs["result"], "cases": len(proofs["cases"]), "run_id": identifier}))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "coordinator-crash":
        coordinator_crash(sys.argv[2], sys.argv[3])
    else:
        run()
