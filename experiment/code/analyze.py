"""Dependency-free descriptive analysis; small-N P95 is explicitly unstable."""
import collections
import csv
import hashlib
import json
import math
import pathlib
import random
import statistics

ROOT = pathlib.Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "evidence"


def quantile(values, p):
    values = sorted(values)
    position = (len(values) - 1) * p
    low, high = math.floor(position), math.ceil(position)
    return values[low] + (values[high] - values[low]) * (position - low)


def median_interval(values):
    rng = random.Random(1385972)
    medians = [statistics.median(rng.choices(values, k=len(values))) for _ in range(5000)]
    return [quantile(medians, 0.025), quantile(medians, 0.975)]


def summarize(values):
    return {
        "n": len(values), "min": min(values), "p50": statistics.median(values),
        "p95_descriptive_unstable": quantile(values, 0.95),
        "max": max(values), "mean": statistics.mean(values),
        "median_bootstrap_95pct_interval": median_interval(values),
        "p99": None,
    }


def analyze():
    rows = [json.loads(line) for line in (EVIDENCE / "trials.jsonl").read_text(encoding="utf-8").splitlines()]
    measured = [row for row in rows if row["phase"] == "measured"]
    failures = [row for row in measured if row["status"] != "success"]
    successful = [row for row in measured if row["status"] == "success"]
    metrics = ["dispatch_to_receipt_ms", "dispatch_to_result_ms", "cleanup_ms",
               "useful_work_ms", "worker_cpu_seconds", "worker_max_rss_kib"]
    arms = {}
    for arm in "ABCD":
        samples = [row for row in successful if row["arm"] == arm]
        if not samples:
            continue
        arms[arm] = {
            "metrics": {metric: summarize([row[metric] for row in samples]) for metric in metrics},
            "samples": len(samples),
            "run_ids": sorted({row["run_id"] for row in samples}),
            "prewarm_ms": summarize([row["prewarm"]["prewarm_ns"] / 1e6 for row in samples if row.get("prewarm")])
            if any(row.get("prewarm") for row in samples) else None,
            "artifact_digests": sorted({row["artifact_digest"] for row in samples}),
        }
    commands = [json.loads(line) for line in (EVIDENCE / "commands.jsonl").read_text(encoding="utf-8").splitlines()]
    command_counts = collections.Counter()
    errors = []
    for item in commands:
        args = item["args"]
        if "kubectl.exe" in args[0]:
            guard = args[-6:] == ["get", "namespace", "kube-system", "-o", "json"]
            if "kube-system" in args and "namespace" in args:
                category = "kubectl_guard_namespace_uid_read"
            else:
                start = args.index("--request-timeout=30s") + 1
                category = "kubectl_" + args[start]
        else:
            category = "podman_" + args[1]
        command_counts[category] += 1
        if item["exit"]:
            errors.append(item)
    fields = ["run_id", "phase", "arm", "trial", "status", *metrics, "task", "artifact_digest", "pod_uid"]
    with (EVIDENCE / "trials.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    output = {
        "measurement_type": "local end-to-end harness; not pure server provisioning",
        "pilot_rows": sum(row["phase"] == "pilot" for row in rows),
        "measured_attempts": len(measured), "measured_successes": len(successful),
        "measured_failures": failures, "excluded_timing_rows": [],
        "arms": arms,
        "command_counts_whole_instrumented_experiment": dict(sorted(command_counts.items())),
        "nonzero_commands_including_expected_denials": errors,
        "p95_warning": "12 observations per arm cannot establish a stable population P95; reported value is descriptive interpolation only.",
        "bootstrap_warning": "Seeded ordinary within-arm bootstrap median interval,5000 replicates; serial samples can be correlated and two blocks do not establish independence.",
        "p99_omitted_reason": "Insufficient tail sample size.",
        "resource_warning": "Worker ru_maxrss is process peak RSS; node Podman samples include control plane and runtime. No metrics-server/cAdvisor per-container series was collected.",
        "phase_warning": "Host/client command, guard and polling overhead included; worker monotonic clock not aligned with host. Allocation and first-useful-work host timestamps are unobserved.",
        "cache_warning": "Only cached-image trials; no uncached-image comparison or general startup claim.",
    }
    (EVIDENCE / "analysis.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps({arm: value["metrics"]["dispatch_to_receipt_ms"] for arm, value in arms.items()}, indent=2))


if __name__ == "__main__":
    analyze()
