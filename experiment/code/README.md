# Dynamic Containers experiment

This is a deterministic Python tool-worker study, **not an autonomous-agent or LLM-quality evaluation, or production infrastructure**. Kubernetes Dynamic Containers and Dynamic Node-Local Ephemeral Volumes are **1.38 default-off alpha** in the tested baseline. These instructions describe that baseline, not a fresh live validation of this source candidate.

The original 48 measured tasks and eight pilots used the pre-repair receipt helper at serial concurrency. This source contains the repaired writer transaction and nine regression tests. The original timing study was not rerun with that repair. The separate twelve-task serial Aspire integration used the repaired helper and must not be merged into the original benchmark sample.

## Safety and layout

- `code/`: standalone source only. No kubeconfig, logs, database, image archives, host paths or credentials belong here.
- `local/`: private task-local executables, kubeconfig, ownership receipt, archives and host SQLite/artifacts.
- `evidence/`: actual commands, raw trials/statuses, checksums and test receipts.
- All clients use the explicit task-local kubeconfig and `kind-dynamic-containers-lab` context. `cluster.py` checks the exact owned Podman node ID/labels and `kube-system` UID before operations. It never loads a user's current context. The fixed cluster name is `dynamic-containers-lab`; refuse any pre-existing matching cluster before creation.
- Workers have `automountServiceAccountToken:false`, non-root UID1000, no privilege escalation, dropped capabilities, seccomp, resource ceilings and only `emptyDir` mounts. Cluster-admin credentials stay outside workers.
- This is a same-trust workspace model. Shared networking/Pod identity is not hostile-tenant isolation. Dummy inputs and credentials only.
- Single owned node capped at4CPUs/8GiB. Never stop Docker, WSL, shared services, unrelated containers, images or volumes. Cleanup must verify exact ownership IDs, not use prune or broad filters.

## Runtime preparation actually used

The official kind0.33 release defaults to1.37. The `kindest/node:1.38.0` manifest probe failed. `prepare_runtime.py` downloads official `dl.k8s.io`1.38 kubeadm/kubelet/kubectl binaries and verifies each against its official SHA256. `Runtime.Dockerfile` overlays those unpatched binaries onto the official digest-pinned kind1.37 base and updates `/kind/version` to1.38. The latter is necessary: otherwise kind selects1.37 control-plane images despite1.38 local tools, and bootstrap fails. Actual server versions, registry images, feature gates and dynamic discovery must be verified, not inferred from the image tag.

In the recorded environment, Docker-compatible API export became unresponsive. Native existing Podman connection worked; the actual cluster used `KIND_EXPERIMENTAL_PROVIDER=podman`. No host service was restarted. This is a Windows-host harness: its guarded client explicitly uses the task-local Windows kubectl executable; cross-platform host execution was not validated.

From the experiment directory, after confirming the proposed cluster name does not already exist:

```powershell
New-Item -ItemType Directory .\local, .\evidence | Out-Null
python .\code\prepare_runtime.py
podman build -f .\code\Runtime.Dockerfile -t localhost/dynamic-containers-lab-runtime:1.38.0 .\local
$env:KIND_EXPERIMENTAL_PROVIDER='podman'
$env:KUBECONFIG = [IO.Path]::GetFullPath('.\local\kubeconfig')
kind create cluster --name dynamic-containers-lab --kubeconfig $env:KUBECONFIG --image localhost/dynamic-containers-lab-runtime:1.38.0 --config .\code\kind-config.yaml --wait 180s --retain
python .\code\cluster.py
```

`cluster.py` initializes a new ownership receipt once and rejects overwriting it. Do not copy it to a new cluster. A new approved run requires a fresh experiment directory and ownership receipt.

`kind-config.yaml` is the actual single-node config; it does not pretend the single-node local environment models production node isolation. Before live tests, apply the recorded 4CPU/8GiB outer-container cap to the exact new ownership-receipt node ID, reusing `cluster.guard()` immediately before the mutation. The Aspire preparation adapter implements this guarded cap and image loading. Raw command evidence and original resource IDs are intentionally not distributed.

## Workload image and execution

`Worker.Dockerfile` uses a digest-pinned official Python image. It installs no packages. The worker reconstructs a small dummy repository, compiles Python, runs two unittest methods, writes/reads32 one-MiB deterministic files and validates hashes. The output is a real content-addressed validation artifact. It is not an echo-only agent mock.

Build/load commands use task-owned local image/archive names:

```powershell
podman build -f .\code\Worker.Dockerfile -t localhost/dynamic-containers-lab-worker:fixture1 .\code
podman save --format docker-archive --output .\local\worker.tar localhost/dynamic-containers-lab-worker:fixture1
kind load image-archive .\local\worker.tar --name dynamic-containers-lab
python .\code\test_protocol.py
python .\code\benchmark.py --phase pilot --rounds 2
python .\code\benchmark.py --phase measured --rounds 6
python .\code\benchmark.py --phase measured --rounds 6
python .\code\failure_tests.py
python .\code\analyze.py
```

The independent smoke check needs the pinned Python base image loaded into this cluster before `python .\code\smoke.py`. It proves real application-container add/remove, supported volume addition/write/teardown, privileged-container denial and retained-container-mount mutation denial.

Every benchmark arm uses the same fixture image and command, same effective Pod budget, same cache policy and serial concurrency:

| Arm | Lifecycle |
|---|---|
| A | Fresh cached-image Pod per task; create/admission/scheduling/Pod setup included |
| B | Prewarmed dedicated Pod; exec one child task, then delete; prewarming outside dispatch interval but separately recorded |
| C | Reused long-lived Pod/container; exec one child process per task |
| D | Reused workspace Pod with keeper; add a new application container per task via `pods/dynamic`, then physically remove it |

These are physical worker models, not a requirement that every logical agent or role have a container/Pod. C and D warm envelopes coexist throughout each block and are recreated between blocks. Total reservation must be accounted for before drawing any packing/cost conclusion. B's excluded-from-dispatch preparation is not free capacity.

All images are preloaded and all worker containers use `imagePullPolicy:Never`. No uncached-image benefit was measured. Measured end-to-end timings include Windows client startup, ownership guards, API requests/polling and log retrieval. They are **not intrinsic Kubernetes startup latency**. Worker monotonic timestamps are a separate clock; exact allocation and host first-useful-work timestamps are not fabricated. Podman node samples include control plane/runtime; worker `ru_maxrss` is process peak RSS, not a full container working-set series. No metrics-server is implied.

## External receipts and failures

`protocol.py` keeps SQLite WAL/FULL-synchronous task/attempt/lease/fencing history outside the Pod. The host writes/fsyncs a content-addressed artifact before the single durable receipt. Task revision, epoch, attempt, lease and terminal state are checked; stale/cancelled/duplicate receipts are rejected. Lease and receipt validation/write sequences hold a `BEGIN IMMEDIATE` writer transaction before their first read. This is a narrowly scoped demo, not a full durable workflow engine or exactly-once arbitrary external effects.

`failure_tests.py` has five real bounded cases:

1. A worker writes its artifact, a separate host coordinator process persists that effect then exits73 before its receipt, and the worker is physically terminated. A restarted coordinator retries under a new epoch, yielding one identical content-addressed file and one durable task receipt.
2. The entire workspace Pod is deleted, gets a new UID on recreation, and its scratch sentinel disappears. External acknowledged artifacts/history remain; a pending task is retried from the same deterministic fixture revision. This does **not** preserve arbitrary `emptyDir` workspace contents or process memory.
3. Immediate cancellation fences late results and removes the worker; final terminated status is checked, not just absence from desired spec.
4. An allocated new worker with a deliberately failing readiness probe makes the whole Pod unready. Removing that worker restores readiness without restarting the keeper; Service traffic is not tested.
5. Concurrent requests use the same resourceVersion; a real API Conflict is preserved and reread/reconcile retains both independently named workers without duplicate desired entries. These two sleeping conflict-only containers use25mCPU/32Mi requests each so they fit the unchanged Pod envelope; they are not benchmark tasks.

Lease expiry is an explicit deterministic failpoint in these tests; it is not random packet loss. The first failure-suite attempt preserved four passing cases but failed the conflict stage because two normal100mCPU/64Mi workers plus keeper exceeded the Pod's200mCPU/128Mi requests. That rejected test is retained; only conflict-only sleeper requests were corrected, with no benchmark-data changes. Node loss, power loss, high concurrency, multi-image tools, HPA, autoscaling, hostile code and cloud providers are not tested.

## Cleanup and reproduction limits

Every workload mutation and delete stays inside the owned namespace. On harness failure, inspect newly captured proof before retrying; do not overwrite raw trials. The original cleanup script is intentionally omitted: it pins a particular historical helper/network identity and is not safe to reuse for another run. After stopping all harness writers (and the AppHost if used), recheck `cluster.guard()` immediately before an explicit `kind delete cluster --name dynamic-containers-lab --kubeconfig <owned-file>` with the Podman provider. Never turn its exact historical identity checks into name-only or broad-filter cleanup.

Verify that the recorded node ID and node volumes are gone. Reconcile any remaining task-created images, archives, network, kubeconfig and other resources against receipts from the new run; delete only exact verified owned IDs and preserve official cached base images and unrelated containers. Never use prune, restart host services, or change global kubeconfig. A future reproduction must repeat capability verification and use fresh ownership records, not assume a retained cluster. No publication or cloud permissions are granted by these scripts.
