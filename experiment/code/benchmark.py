"""Four-arm cached-image experiment with external task receipts and explicit guards."""
import argparse
import csv
import datetime
import json
import random
import threading
import time
import uuid

from cluster import NAME, NAMESPACE, ROOT, EVIDENCE, LOCAL, apply, command, guard, kubectl, obj, pod, wait
from protocol import Ledger
from smoke import patch, statuses, terminated
from worker import REVISION

IMAGE = "localhost/dynamic-containers-lab-worker:fixture1"
WORKER_RESOURCES = {
    "requests": {"cpu": "100m", "memory": "64Mi"},
    "limits": {"cpu": "500m", "memory": "256Mi"},
}
POD_RESOURCES = {
    "requests": {"cpu": "200m", "memory": "128Mi"},
    "limits": {"cpu": "1", "memory": "512Mi"},
}
KEEP = "import time;print('dispatch-ready',flush=True);time.sleep(86400)"
SECURITY = {"allowPrivilegeEscalation": False, "runAsNonRoot": True,
            "runAsUser": 1000, "capabilities": {"drop": ["ALL"]}}


def worker_args(task, attempt, epoch, delay=0):
    return ["python", "-u", "/opt/worker.py", "--task", task,
            "--attempt", attempt, "--epoch", str(epoch), "--delay-after-effect", str(delay)]


def definition(name, args, keeper=False):
    return {
        "name": name, "image": IMAGE, "imagePullPolicy": "Never",
        "command": args, "resources": WORKER_RESOURCES if not keeper else {
            "requests": {"cpu": "25m", "memory": "32Mi"},
            "limits": {"cpu": "100m", "memory": "64Mi"}},
        "securityContext": SECURITY,
        "volumeMounts": [{"name": "workspace", "mountPath": "/workspace"}],
    }


def manifest(name, containers):
    return {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "namespace": NAMESPACE, "labels": {"experiment.owner": NAME}},
        "spec": {
            "automountServiceAccountToken": False, "restartPolicy": "Never",
            "terminationGracePeriodSeconds": 2, "resources": POD_RESOURCES,
            "securityContext": {"fsGroup": 1000, "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": containers, "volumes": [{"name": "workspace", "emptyDir": {}}],
        },
    }


def prepare(name, dynamic=False):
    started = time.perf_counter_ns()
    apply(manifest(name, [definition("keeper" if dynamic else "worker",
                                    ["python", "-u", "-c", KEEP], keeper=dynamic)]))
    state = wait(lambda: pod(name) if pod(name)["status"].get("phase") == "Running" else None)
    return {"prewarm_ns": time.perf_counter_ns() - started, "pod_uid": state["metadata"]["uid"]}


def remove_pod(name):
    state = pod(name)
    if state["metadata"]["labels"].get("experiment.owner") != NAME:
        raise RuntimeError("Delete ownership mismatch")
    kubectl(["delete", "pod", name, "-n", NAMESPACE, "--wait=true", "--timeout=45s"])


def parse_result(output):
    events = []
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and "event" in event:
            events.append(event)
    results = [event for event in events if event["event"] == "result"]
    if len(results) != 1:
        raise RuntimeError("Exactly one successful result required: " + output[-2000:])
    return events, results[0]


def collect_container(name, container):
    state = wait(lambda: statuses(name).get(container) if
                 "terminated" in statuses(name).get(container, {}).get("state", {}) else None)
    if state["state"]["terminated"]["exitCode"] != 0:
        raise RuntimeError("Worker container failed: " + json.dumps(state))
    output = kubectl(["logs", name, "-n", NAMESPACE, "-c", container]).stdout
    return output, state


def execute(arm, trial, ledger, phase, run_id):
    task = f"{run_id}-{phase}-{arm.lower()}-{trial}"
    attempt, epoch = ledger.lease(task, REVISION)
    name = "dp-" + task[-48:]
    container_name = "job-" + attempt[:12]
    prewarm = None
    if arm == "B":
        prewarm = prepare(name)
    elif arm == "C":
        name = "dp-process-" + run_id
    elif arm == "D":
        name = "dp-dynamic-" + run_id
    submitted = time.perf_counter_ns()
    ack = None
    container_status = None
    if arm == "A":
        apply(manifest(name, [definition(container_name, worker_args(task, attempt, epoch))]))
        ack = time.perf_counter_ns()
        output, container_status = collect_container(name, container_name)
    elif arm in ("B", "C"):
        result = kubectl(["exec", name, "-n", NAMESPACE, "-c", "worker", "--",
                          *worker_args(task, attempt, epoch)], timeout=90)
        output = result.stdout
    elif arm == "D":
        patch(name, {"spec": {"containers": [
            definition(container_name, worker_args(task, attempt, epoch))]}})
        ack = time.perf_counter_ns()
        output, container_status = collect_container(name, container_name)
    else:
        raise ValueError(arm)
    received = time.perf_counter_ns()
    events, result = parse_result(output)
    assert result["task"] == task and result["attempt"] == attempt and result["epoch"] == epoch
    ledger.persist_effect(result)
    ledger.receipt(result)
    committed = time.perf_counter_ns()
    state = pod(name)
    if arm in ("A", "B"):
        remove_pod(name)
    elif arm in ("C",):
        kubectl(["exec", name, "-n", NAMESPACE, "-c", "worker", "--",
                 "python", "-c", "import pathlib,shutil;shutil.rmtree(pathlib.Path('/workspace')/" + repr(task) + ")"])
    else:
        patch(name, {"spec": {"containers": [{"name": container_name, "$patch": "delete"}]}})
        wait(lambda: terminated(name, container_name))
        kubectl(["exec", name, "-n", NAMESPACE, "-c", "keeper", "--",
                 "python", "-c", "import pathlib,shutil;shutil.rmtree(pathlib.Path('/workspace')/" + repr(task) + ")"])
    cleaned = time.perf_counter_ns()
    return {
        "run_id": run_id, "phase": phase, "arm": arm, "trial": trial,
        "task": task, "attempt": attempt, "epoch": epoch, "status": "success",
        "submitted_monotonic_ns": submitted, "api_ack_monotonic_ns": ack,
        "result_received_monotonic_ns": received, "receipt_committed_monotonic_ns": committed,
        "cleanup_complete_monotonic_ns": cleaned,
        "dispatch_to_result_ms": (received - submitted) / 1e6,
        "dispatch_to_receipt_ms": (committed - submitted) / 1e6,
        "dispatch_to_api_ack_ms": (ack - submitted) / 1e6 if ack else None,
        "cleanup_ms": (cleaned - committed) / 1e6,
        "prewarm": prewarm, "pod_uid": state["metadata"]["uid"],
        "pod_resources": state["spec"]["resources"],
        "runtime_container_status": container_status,
        "worker_events": events, "artifact_digest": result["digest"],
        "worker_cpu_seconds": result["process_cpu_seconds"],
        "worker_max_rss_kib": result["max_rss_kib"],
        "useful_work_ms": result["useful_work_ns"] / 1e6,
        "image_cache": "preloaded same fixture image; imagePullPolicy Never",
        "concurrency": 1,
        "unobservable_phases": ["precise kubelet allocation", "host-clock first useful work", "exec API acknowledgement separate from completed response"],
    }


def sample_node(stop, node_id):
    while not stop.is_set():
        try:
            result = command(["podman", "stats", "--no-stream", "--format", "json", node_id], timeout=20)
            record = {"at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                      "host_monotonic_ns": time.perf_counter_ns(), "exit": result.returncode,
                      "stdout": result.stdout, "stderr": result.stderr}
            with (EVIDENCE / "node-resource-samples.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
        except Exception as error:
            with (EVIDENCE / "node-resource-samples.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"sampling_error": str(error)}) + "\n")
        stop.wait(2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--phase", choices=("pilot", "measured"), required=True)
    args = parser.parse_args()
    run_id = uuid.uuid4().hex[:8]
    guard()
    ownership = json.loads((LOCAL / "ownership.json").read_text(encoding="utf-8"))
    ledger = Ledger(LOCAL / ("ledger-" + run_id))
    stop = threading.Event()
    sampler = threading.Thread(target=sample_node, args=(stop, ownership["node_id"]))
    prepared = {}
    sampler.start()
    rows = []
    try:
        for arm, prefix, dynamic in [("C", "dp-process-", False), ("D", "dp-dynamic-", True)]:
            prepared[arm] = prepare(prefix + run_id, dynamic)
        for trial in range(args.rounds):
            order = list("ABCD")
            random.Random(73810 + trial).shuffle(order)
            for arm in order:
                try:
                    row = execute(arm, trial, ledger, args.phase, run_id)
                except Exception as error:
                    row = {"run_id": run_id, "phase": args.phase, "arm": arm,
                           "trial": trial, "status": "failed", "error": str(error)}
                    rows.append(row)
                    with (EVIDENCE / "trials.jsonl").open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps(row) + "\n")
                    raise
                rows.append(row)
                with (EVIDENCE / "trials.jsonl").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(row) + "\n")
                print(json.dumps({key: row.get(key) for key in ["phase", "arm", "trial", "dispatch_to_receipt_ms", "cleanup_ms"]}), flush=True)
        (EVIDENCE / (args.phase + "-" + run_id + "-setup.json")).write_text(
            json.dumps({"prepared": prepared, "run_id": run_id, "rows": len(rows),
                        "ledger_relative": "local/ledger-" + run_id,
                        "worker_revision": REVISION}, indent=2), encoding="utf-8")
    finally:
        stop.set()
        sampler.join(timeout=25)
        ledger.close()
        for prefix in ("dp-process-", "dp-dynamic-"):
            result = kubectl(["get", "pod", prefix + run_id, "-n", NAMESPACE, "-o", "name"], check=False)
            if result.returncode == 0:
                remove_pod(prefix + run_id)
