# Dynamic Containers Lab: Methodology and Receipt/Lease Repair

This note records the earlier local experiment and the later protocol repair; it does not announce a new run. Source links below are pinned to existing companion commit `00df7beae27b777c75e3f68d7aeb46bad372642a`. The companion distributes current repaired examples, not the historical timing revision or raw observations.

## Runtime and source lineage

The original study ran on Windows with native Podman, kind **0.33.0**, and a verified Kubernetes **1.38.0** overlay. The official kind release defaulted to 1.37, and the attempted 1.38 node-image manifest lookup failed.

[`Runtime.Dockerfile`](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/Runtime.Dockerfile) starts with `kindest/node:v1.37.0` pinned to digest `sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5`. [`prepare_runtime.py`](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/prepare_runtime.py) obtains official Linux/amd64 1.38 kubeadm, kubelet, and kubectl binaries and verifies each against its official SHA-256. The Dockerfile overlays the unpatched binaries and updates `/kind/version` to `v1.38.0`; without that change, kind selected the older control-plane images.

The actual server reported 1.38.0. Verification included API discovery for `pods/dynamic`, API-server configuration, and target-kubelet configuration. An image tag alone is not capability evidence. Both `DynamicContainers` and the distinct `DynamicNodeLocalEphemeralVolumes` gate were enabled; both are 1.38 alpha/default-off.

The single node was capped at **4 CPUs/8 GiB**. Workers used the same digest-pinned Python **3.13.11-slim** fixture image with `imagePullPolicy: Never`; images were preloaded. This was not an uncached-pull test.

The source-only companion consistently substitutes neutral lab names for original run-specific identifiers, preserves image/package pins, and updates the Aspire adapter's frozen harness digest to match the distributed bytes. Its `.gitattributes` preserves those bytes across checkout. This is a reproducible source baseline, **not a byte-identical checkout of the pre-repair measured revision**.

## Reproduction boundaries

Follow the [experiment README](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/README.md) and [Aspire README](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/aspire/code/README.md) for executable setup. Use a fresh explicitly owned local harness and cluster, not a current/default kubeconfig or an existing cluster inferred from its name.

The guard verifies the exact node identity/ownership labels and `kube-system` UID before operations. Credentials remain host-side. Workers are non-root, unprivileged, resource-limited, have token automount disabled, and use only scratch `emptyDir` mounts. They are trusted workers sharing a Pod, not mutually hostile tenants.

Runtime creation, image preparation, and cleanup require separate authorization. Preserve checksums and verify actual capabilities before running trials. The distributed repository omits the original destructive cleanup helper; use its documented exact-ownership, explicit-kubeconfig teardown steps. Never prune unrelated resources.

## Workload and four alternatives

[`worker.py`](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/worker.py) reconstructs a small deterministic repository, compiles Python files, runs two unittest methods (including a 4,096-value check and fixed examples), and writes/reads/hashes **32 one-MiB files**. It emits a structured validation artifact. No LLM, external booking/deployment service, or authenticated Squad session participates.

[`benchmark.py`](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/benchmark.py) executes:

| Execution setup | Lifecycle |
|---|---|
| A | Create a cached-image Pod after task dispatch; run once; delete. |
| B | Prepare a dedicated Pod before dispatch; exec one task; delete. |
| C | Retain a Pod/container across tasks; exec a new child process per task. |
| D | Retain a workspace Pod/keeper; add an application container through `pods/dynamic`; run; remove and observe termination. |

All paths used the same image, input, command, effective Pod request **200m CPU/128 MiB**, and limits **1 CPU/512 MiB**. The benchmark worker requested **100m/64 MiB**, limited to **500m/256 MiB**. D's keeper requested **25m/32 MiB**, limited to **100m/64 MiB**. C and D warm Pods coexisted within each block and were recreated between blocks. Per-Pod budget matching does not imply matching total reserved resources.

There were eight successful pilot tasks, then two separately prepared six-round measured blocks: **48 measured tasks**, twelve per execution setup, serial concurrency **one**. Each round shuffled `ABCD` with `random.Random(73810 + trial)`. Restarting the trial index in block two repeated the same order sequence; these were not independently randomized blocks.

The timer started at host dispatch after lease acquisition and any B prewarming, and ended at durable host receipt commit. It included Windows client startup, ownership/UID guards, API interaction, polling, logs, artifact persistence, and SQLite commit. Cleanup followed the receipt; B preparation preceded dispatch and was recorded separately.

| Execution setup | Samples | Median dispatch → durable host receipt |
|---|---:|---:|
| A | 12 | 10.56 s |
| B | 12 | 3.86 s |
| C | 12 | 3.28 s |
| D | 12 | 8.44 s |

A/D typically executed 10–12 timed guard commands versus two for B/C. Approximate summed median guard durations were **7.36/1.20/1.03/5.96 seconds** for A/B/C/D. These unequal client workflows are not intrinsic Kubernetes provisioning timings. Subtracting component medians does not fix that experimental asymmetry.

All measured trials were retained, including a D cleanup of approximately **37.5 seconds**, outside the dispatch-to-receipt interval. Estimated median ranges overlapped for A/D and B/C. No reliable P99 follows from twelve samples. Worker monotonic timestamps are a separate clock; exact kubelet allocation and host-clock first-useful-work timestamps were not fabricated. Node-level samples include control-plane/runtime work; process peak RSS is not a full container working-set series.

No causal warming advantage, toolchain-switching performance, throughput, saturation, cloud cost, managed-service support, elastic capacity, autoscaler recovery, or hostile-code isolation was established.

## Bounded failure observations

[`smoke.py`](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/smoke.py) exercised real app-container add/remove in the same Pod, a supported scratch-volume add/write/remove, denial of a privileged added worker, and denial of a mount change to the retained keeper.

[`failure_tests.py`](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/failure_tests.py) exercised five cases:

1. **Effect before receipt:** a separate host coordinator persisted/fsynced the content-addressed artifact, exited **73** before receipt commit, and the worker was physically terminated. A restarted coordinator retried under a new epoch. Identical deterministic content converged to one artifact file and one task receipt.
2. **Whole-Pod loss:** deletion/recreation changed Pod UID and lost a scratch sentinel. External acknowledged artifacts/history survived; a pending task reconstructed the known fixture. Arbitrary workspace files or process memory were not restored.
3. **Cancellation:** ledger fencing preceded worker removal; termination was observed and a late receipt rejected. This does not undo prior external effects.
4. **Readiness:** an allocated worker's deliberately failing readiness probe made the whole Pod unready. Removal restored readiness without restarting the keeper. Service traffic was not exercised.
5. **Concurrent mutations:** two real requests using the same `resourceVersion` produced a success and Conflict. Reread/reconcile preserved both independently named workers.

The initial conflict case attempted two normal benchmark workers plus keeper, totaling **225m CPU/160 MiB**, above the **200m/128 MiB** envelope. That attempt was rejected. The corrected conflict-only sleepers requested **25m/32 MiB** each; benchmark resources and timing samples were unchanged.

Lease expiry was an explicit failpoint, not random packet loss. Node loss, power loss, high concurrency, and cloud failover were not tested. After cluster deletion, all **56** original benchmark receipts still resolved to artifacts. They shared **one deterministic content digest**, stored once per benchmark ledger directory, not 56 distinct physical files.

## SQLite: why the original serial helper was insufficient

[`protocol.py`](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/protocol.py) keeps task identity, fixture revision, attempts, lease expiry, fencing epoch, events, and receipts in a host-side SQLite database configured with WAL and `synchronous=FULL`. Its connection/busy timeout is **five seconds**.

The host validates the artifact digest, writes the content-addressed file, flushes and fsyncs it, then commits the receipt. The file write and receipt are separate operations, not one atomic transaction across two stores.

The old lease/receipt code used Python's SQLite connection context manager, but a validation `SELECT` happened before a write transaction began. The context manager did not reserve the writer before that read.

That allowed a second connection to cancel after receipt validation but before the first connection wrote completion. Two lease callers could likewise read the same expired state before either acquired ownership.

The repair takes the writer reservation **before reading the state that controls the write**. The actual [`Ledger._write_transaction`](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/protocol.py#L37-L47) is:

```python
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
```

Both `lease` and `receipt` perform validation and mutation inside this transaction. Lease acquisition checks fixture revision, terminal state, and existing lease expiry before assigning a new attempt and incremented epoch. Receipt acceptance checks current epoch, attempt, leased state, expiry, and fixture revision before inserting the receipt and marking the task done.

For example, attempt A at epoch 1 becomes stale after lease expiry and attempt B at epoch 2. A's late receipt cannot complete B's task. Cancellation increments the epoch and makes the task terminal; a receipt arriving after that committed cancellation is rejected.

With the repair, a competing cancellation that tries to write **after receipt validation while its transaction is open** encounters the SQLite writer lock. After the receipt commits, cancellation cannot change an already-done task. If cancellation commits first, receipt validation sees the cancelled state and rejects it. This serializes the ledger decision; it doesn't retract an external side effect.

## Regression evidence and remaining limits

The nine [`test_protocol.py`](https://github.com/tamirdresher/kubernetes-dynamic-containers-lab/blob/00df7beae27b777c75e3f68d7aeb46bad372642a/experiment/code/test_protocol.py) tests passed with the repair; three failed against the old helper. Real separate SQLite connections and a hook after a finalized `SELECT` force the interleavings. The tests cover receipt/cancellation ordering, competing leases, already-committed cancellation, duplicate/stale receipts, live leases, revision/digest rejection, busy timeout without partial mutation or leaked transaction, caller-owned transaction rejection, and rollback/released ownership after validation failure.

`BEGIN IMMEDIATE` may itself time out. That error remains caller-visible; the helper does not silently retry forever or claim another connection's lease. Rejecting an already-active caller transaction avoids committing or rolling back work owned by the caller.

The content-addressed artifact example converges identical bytes after retry. It is not a concurrent artifact-publication guarantee, a distributed lease service, a workflow replay engine, or a host-power-loss proof. Arbitrary deployments, messages, payments, and other external effects require destination-side idempotency, deduplication, or reconciliation.

**Evidence separation:** the original eight pilots and 48 measured tasks used the pre-repair serial helper. The timing study was not rerun after this repair. A later separate serial Aspire integration exercised the repaired helper for **twelve tasks: four pilots plus eight reduced measured integration attempts**. Its successful runs and failure-propagation check do not extend the earlier table or prove concurrent runtime correctness.

The actual Aspire AppHost used the typed toolkit KinD resource and success-dependent finite steps. The historical baseline passed five .NET graph/configuration checks, three Python adapter checks, and the nine protocol tests. A second fresh lifecycle checked healthy dashboard/cluster and bootstrap/preparation/telemetry, not a second benchmark.

Despite `ClusterLifetime.Session`, `aspire stop` left the node running in both completed lifecycles on that setup. Explicit ownership-checked teardown was required and verified; the twelve external task artifacts still resolved afterward. Neither Aspire nor dynamic membership adds persistence for workspace contents or managed Kubernetes support.
