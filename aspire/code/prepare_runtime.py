"""Prepare only the exact guarded node; reuse the frozen harness ownership guard."""
import hashlib
import importlib.util
import json
import pathlib
import sys

FROZEN_CLUSTER_SHA256 = "af8582fa6ad5da0cf61d175dffcaada75a647f810d322a2d6399ccbc564557e8"


def verified_file(path, expected):
    path = pathlib.Path(path).resolve(strict=True)
    if len(expected) != 64:
        raise ValueError("An exact SHA256 is required")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest.lower() != expected.lower():
        raise RuntimeError(f"SHA256 mismatch for {path.name}")
    return path


def prepare(harness_root, base_archive, base_sha256, worker_archive, worker_sha256):
    root = pathlib.Path(harness_root).resolve(strict=True)
    source = verified_file(root / "code" / "cluster.py", FROZEN_CLUSTER_SHA256)
    base = verified_file(base_archive, base_sha256)
    worker = verified_file(worker_archive, worker_sha256)
    spec = importlib.util.spec_from_file_location("frozen_cluster_guard", source)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load the frozen ownership guard")
    cluster = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cluster)

    def checked(arguments, timeout=60):
        cluster.guard()
        result = cluster.command(arguments, timeout=timeout)
        if result.returncode:
            raise RuntimeError(result.stderr)

    cluster.guard()
    ownership = json.loads((cluster.LOCAL / "ownership.json").read_text(encoding="utf-8"))
    checked(["podman", "update", "--cpus", "4", "--memory", "8g", ownership["node_id"]])
    for archive in (base, worker):
        checked(["kind", "load", "image-archive", str(archive), "--name", cluster.NAME], timeout=600)
    cluster.guard()
    (cluster.EVIDENCE / "aspire-preparation.json").write_text(json.dumps({
        "node_id": ownership["node_id"],
        "kube_system_uid": ownership["kube_system_uid"],
        "guard_source_sha256": FROZEN_CLUSTER_SHA256,
        "base_archive_sha256": base_sha256,
        "worker_archive_sha256": worker_sha256,
        "cap_command_succeeded": True,
        "image_load_commands_succeeded": True,
    }, indent=2), encoding="utf-8")
    print("Frozen ownership guard passed; exact node capped and verified archives loaded.")


if __name__ == "__main__":
    if len(sys.argv) != 6:
        raise SystemExit("Expected harness root, base archive/SHA256, worker archive/SHA256")
    prepare(*sys.argv[1:])
