"""Deterministic dummy repository validation, not an LLM or real Squad agent."""
import argparse
import compileall
import hashlib
import json
import pathlib
import subprocess
import sys
import time

FIXTURE = """def transform(value):
    return (value * value + 17 * value + 31) % 65521
"""
TEST = """import unittest
from library import transform
class Validation(unittest.TestCase):
    def test_domain(self):
        for value in range(4096):
            self.assertEqual(transform(value), (value * value + 17 * value + 31) % 65521)
    def test_known(self):
        self.assertEqual(transform(0), 31)
        self.assertEqual(transform(1), 49)
"""
REVISION = hashlib.sha256((FIXTURE + TEST).encode()).hexdigest()


def event(kind, **values):
    print(json.dumps({"event": kind, "worker_monotonic_ns": time.monotonic_ns(), **values}), flush=True)


def run(task, attempt, epoch, delay=0):
    import resource
    event("worker_ready", task=task, attempt=attempt, epoch=epoch, revision=REVISION)
    started = time.monotonic_ns()
    before = resource.getrusage(resource.RUSAGE_SELF)
    workspace = pathlib.Path("/workspace") / task
    workspace.mkdir(parents=True, exist_ok=True)
    event("first_useful_work", task=task)
    (workspace / "library.py").write_text(FIXTURE)
    (workspace / "test_library.py").write_text(TEST)
    assert compileall.compile_dir(str(workspace), quiet=1)
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(workspace)],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    hashes = []
    for index in range(32):
        data = hashlib.sha256(f"{REVISION}:{index}".encode()).digest() * 32768
        path = workspace / f"data-{index:02}.bin"
        path.write_bytes(data)
        hashes.append(hashlib.sha256(path.read_bytes()).hexdigest())
    artifact = {
        "revision": REVISION, "tests_passed": 2, "validated_files": 32,
        "content_digest": hashlib.sha256("".join(hashes).encode()).hexdigest(),
    }
    data = json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode()
    (workspace / "artifact.json").write_bytes(data)
    event("artifact_effect", task=task, digest=hashlib.sha256(data).hexdigest())
    if delay:
        time.sleep(delay)
    after = resource.getrusage(resource.RUSAGE_SELF)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    event(
        "result", task=task, attempt=attempt, epoch=epoch,
        artifact=artifact, digest=hashlib.sha256(data).hexdigest(),
        useful_work_ns=time.monotonic_ns() - started,
        process_cpu_seconds=(after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime),
        child_cpu_seconds=children.ru_utime + children.ru_stime,
        max_rss_kib=after.ru_maxrss,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--attempt", required=True)
    parser.add_argument("--epoch", type=int, required=True)
    parser.add_argument("--delay-after-effect", type=float, default=0)
    args = parser.parse_args()
    run(args.task, args.attempt, args.epoch, args.delay_after_effect)
