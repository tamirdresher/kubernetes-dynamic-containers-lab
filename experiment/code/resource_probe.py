"""Bounded idle-worker probes; no metrics-server or universal efficiency claim."""
import json
import time
import uuid

from benchmark import prepare, remove_pod
from cluster import NAMESPACE, EVIDENCE, kubectl

PROBE = """import json,os,time,pathlib
status=pathlib.Path('/proc/1/status').read_text()
stat=pathlib.Path('/proc/1/stat').read_text().split()
out={'worker_monotonic_ns':time.monotonic_ns(),'pid1_utime_ticks':int(stat[13]),'pid1_stime_ticks':int(stat[14]),'clock_ticks_per_second':os.sysconf('SC_CLK_TCK'),'pid1_status_rss_lines':[l for l in status.splitlines() if l.startswith(('VmRSS:','VmHWM:'))]}
for f in ['memory.current','memory.peak','cpu.stat']:
 p=pathlib.Path('/sys/fs/cgroup')/f
 try: out[f]=p.read_text()
 except OSError as e: out[f]={'unavailable':str(e)}
print(json.dumps(out))
"""

if __name__ == "__main__":
    records = []
    for dynamic in (False, True):
        name = "dp-idle-" + uuid.uuid4().hex[:8]
        try:
            prepare(name, dynamic)
            for index in range(3):
                result = kubectl(["exec", name, "-n", NAMESPACE, "-c",
                                  "keeper" if dynamic else "worker", "--", "python", "-c", PROBE])
                records.append({"model": "dynamic_keeper" if dynamic else "warm_exec_worker",
                                "sample": index, "probe": json.loads(result.stdout)})
                if index < 2:
                    time.sleep(2)
        finally:
            remove_pod(name)
    (EVIDENCE / "idle-worker-probes.json").write_text(json.dumps({
        "records": records,
        "qualification": "PID1 idle RSS/CPU ticks and container cgroup values. Exec probes add their own small CPU/memory overhead to cgroup totals; not metrics-server, not steady-state service cost.",
    }, indent=2), encoding="utf-8")
    print("PASS: six bounded idle-worker probes")
