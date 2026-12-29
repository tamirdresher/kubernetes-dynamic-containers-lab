"""Verify real add/remove, policy denial, and the separate dynamic volume gate."""
import json
import time

from cluster import NAME, NAMESPACE, EVIDENCE, apply, kubectl, pod, wait

IMAGE = "docker.io/library/python:3.13.11-slim"
RESOURCES = {
    "requests": {"cpu": "100m", "memory": "64Mi"},
    "limits": {"cpu": "500m", "memory": "256Mi"},
}


def container(name, script, mounts=None):
    value = {
        "name": name, "image": IMAGE, "imagePullPolicy": "Never",
        "command": ["python", "-u", "-c", script],
        "resources": RESOURCES,
        "securityContext": {
            "allowPrivilegeEscalation": False, "runAsNonRoot": True,
            "runAsUser": 1000, "capabilities": {"drop": ["ALL"]},
        },
    }
    if mounts:
        value["volumeMounts"] = mounts
    return value


def patch(name, value, check=True):
    return kubectl([
        "patch", "pod", name, "-n", NAMESPACE, "--subresource=dynamic",
        "--type=strategic", "-p", json.dumps(value),
    ], check=check)


def statuses(name):
    return {item["name"]: item for item in pod(name)["status"].get("containerStatuses", [])}


def terminated(name, worker):
    status = statuses(name).get(worker, {})
    return status if "terminated" in status.get("state", {}) else None


if __name__ == "__main__":
    name = "dp-smoke"
    apply({
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "namespace": NAMESPACE, "labels": {"experiment.owner": NAME}},
        "spec": {
            "automountServiceAccountToken": False, "terminationGracePeriodSeconds": 2,
            "securityContext": {"fsGroup": 1000, "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [container("keeper", "import time;print('keeper-ready');time.sleep(3600)")],
        },
    })
    wait(lambda: pod(name)["status"].get("phase") == "Running")
    before = pod(name)
    worker = container("added", "import time;print('actual-dynamic-container-ready');time.sleep(3600)")
    patch(name, {"spec": {"containers": [worker]}})
    wait(lambda: statuses(name).get("added", {}).get("state", {}).get("running"))
    running = pod(name)
    denied = container("denied", "pass")
    denied["securityContext"]["privileged"] = True
    rejected = patch(name, {"spec": {"containers": [denied]}}, check=False)
    assert rejected.returncode and "privileged" in rejected.stderr
    patch(name, {"spec": {"containers": [{"name": "added", "$patch": "delete"}]}})
    stopped = wait(lambda: terminated(name, "added"))
    volume = {"name": "new-scratch", "emptyDir": {}}
    mounts = [{"name": "new-scratch", "mountPath": "/scratch"}]
    script = "from pathlib import Path;import time;p=Path('/scratch/actual.txt');p.write_text('volume-gate-ok');print(p.read_text());time.sleep(3600)"
    patch(name, {"spec": {"volumes": [volume], "containers": [container("vol-worker", script, mounts)]}})
    wait(lambda: statuses(name).get("vol-worker", {}).get("state", {}).get("running"))
    log = kubectl(["logs", name, "-n", NAMESPACE, "-c", "vol-worker"]).stdout
    assert "volume-gate-ok" in log
    mount_rejection = patch(name, {"spec": {"containers": [{
        "name": "keeper", "volumeMounts": mounts,
    }]}}, check=False)
    assert mount_rejection.returncode
    patch(name, {"spec": {
        "containers": [{"name": "vol-worker", "$patch": "delete"}],
        "volumes": [{"name": "new-scratch", "$patch": "delete"}],
    }})
    wait(lambda: terminated(name, "vol-worker"))
    final = wait(lambda: pod(name) if not pod(name)["status"].get("volumeStatuses") else None)
    receipt = {
        "result": "PASS", "same_pod_uid": before["metadata"]["uid"] == running["metadata"]["uid"],
        "pod_uid": before["metadata"]["uid"], "dynamic_container_id": statuses(name)["added"].get("containerID"),
        "removed_container_terminated": stopped, "volume_output": log.strip(),
        "privileged_update_denied": rejected.stderr, "retained_mount_change_denied": mount_rejection.stderr,
        "final_volume_statuses": final["status"].get("volumeStatuses", []),
    }
    (EVIDENCE / "smoke-proof.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    kubectl(["delete", "pod", name, "-n", NAMESPACE, "--wait=true", "--timeout=45s"])
    print(json.dumps({"result": "PASS", "pod_uid": receipt["pod_uid"], "checks": ["add", "remove-terminated", "volume-write", "volume-unmount", "privileged-denied", "retained-mount-denied"]}))
