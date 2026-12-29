"""Explicit-context client guarded by owned node labels and kube-system UID."""
import datetime
import json
import pathlib
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
NAME = "dynamic-containers-lab"
CONTEXT = "kind-" + NAME
NAMESPACE = "dp-experiment"
LOCAL = ROOT / "local"
EVIDENCE = ROOT / "evidence"


def command(args, timeout=60, data=None):
    start = time.perf_counter_ns()
    result = subprocess.run(args, input=data, capture_output=True, text=True, timeout=timeout)
    with (EVIDENCE / "commands.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "args": [str(x) for x in args],
            "exit": result.returncode,
            "duration_ns": time.perf_counter_ns() - start,
            "stderr": result.stderr[-4000:],
        }) + "\n")
    return result


def owned_node():
    result = command(["podman", "inspect", NAME + "-control-plane"], timeout=25)
    if result.returncode:
        raise RuntimeError("Owned node unavailable: " + result.stderr)
    node = json.loads(result.stdout)[0]
    labels = node["Config"]["Labels"]
    if labels.get("experiment.owner") != NAME or labels.get("io.x-k8s.kind.cluster") != NAME:
        raise RuntimeError("Node ownership guard rejected")
    return node


def raw(args, data=None, timeout=60):
    executable = LOCAL / "binaries" / "windows" / "amd64" / "kubectl.exe"
    return command([
        str(executable), "--kubeconfig", str(LOCAL / "kubeconfig"),
        "--context", CONTEXT, "--request-timeout=30s", *args,
    ], data=data, timeout=timeout)


def guard(initialize=False):
    node = owned_node()
    result = raw(["get", "namespace", "kube-system", "-o", "json"])
    if result.returncode:
        raise RuntimeError(result.stderr)
    uid = json.loads(result.stdout)["metadata"]["uid"]
    path = LOCAL / "ownership.json"
    if initialize:
        if path.exists():
            raise RuntimeError("Ownership receipt already exists; do not overwrite")
        path.write_text(json.dumps({
            "cluster": NAME, "context": CONTEXT,
            "node_id": node["Id"] if "Id" in node else node["ID"],
            "kube_system_uid": uid,
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }, indent=2), encoding="utf-8")
    else:
        expected = json.loads(path.read_text(encoding="utf-8"))
        if uid != expected["kube_system_uid"] or (node.get("Id") or node.get("ID")) != expected["node_id"]:
            raise RuntimeError("Cluster UID/node ID changed; refusing operation")


def kubectl(args, data=None, timeout=60, check=True):
    guard()
    result = raw(args, data=data, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"kubectl {args}: {result.stderr}")
    return result


def obj(args):
    return json.loads(kubectl([*args, "-o", "json"]).stdout)


def apply(value):
    if value["kind"] != "Namespace" and value["metadata"].get("namespace") != NAMESPACE:
        raise RuntimeError("Namespace allowlist rejected")
    if value["metadata"].get("labels", {}).get("experiment.owner") != NAME:
        raise RuntimeError("Resource owner label missing")
    return kubectl(["apply", "-f", "-"], data=json.dumps(value))


def pod(name):
    return obj(["get", "pod", name, "-n", NAMESPACE])


def wait(predicate, timeout=90, interval=0.15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise TimeoutError("Condition deadline expired")


if __name__ == "__main__":
    guard(initialize=True)
    version = obj(["version"])
    if version["serverVersion"]["gitVersion"] != "v1.38.0":
        raise RuntimeError("Wrong server version")
    discovery = json.loads(kubectl(["get", "--raw", "/api/v1"]).stdout)
    if not any(item["name"] == "pods/dynamic" for item in discovery["resources"]):
        raise RuntimeError("Dynamic API absent")
    (EVIDENCE / "verified-version.json").write_text(json.dumps(version, indent=2), encoding="utf-8")
    (EVIDENCE / "verified-discovery.json").write_text(json.dumps(discovery, indent=2), encoding="utf-8")
    apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {
        "name": NAMESPACE, "labels": {"experiment.owner": NAME}}})
    print("Owned cluster UID, v1.38.0, dynamic discovery and isolated namespace verified")
