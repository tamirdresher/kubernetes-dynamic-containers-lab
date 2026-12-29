# Dynamic Containers through the actual Aspire KinD resource

**Recorded integration: completed with tested limitations.** This is a source-only
candidate, not a claim of a new live integration. The actual published toolkit resource
created local KinD clusters. Aspire ran the unchanged benchmark entrypoints:
four pilot attempts and eight measured integration attempts, all successful.
The real add/remove/volume/denial smoke passed. A separately fresh lifecycle
verified a healthy dashboard and cluster. Cleanup is verified complete.

**Important:** in this environment, `aspire stop` stopped the AppHost but left the
custom KinD cluster running. The existing exact-node-ID/label/UID guard followed
by explicit-context `kind delete cluster` was required. Do not promise automatic
teardown here.

## What the developer writes

The real published `CommunityToolkit.Aspire.Hosting.Kind` package owns creation,
configuration, health, and session cleanup:

```csharp
var cluster = builder.AddKindCluster(ExperimentOptions.ClusterName)
    .WithNodeImage(options.NodeImage)
    .WithKindConfig(ExperimentGraph.ConfigureKind)
    .WithClusterLifetime(ClusterLifetime.Session);
```

`ConfigureKind` uses the real `KindConfigModel.FeatureGates` dictionary to enable
`DynamicContainers` and `DynamicNodeLocalEphemeralVolumes`. It does not substitute
a generic executable that runs `kind create`.

The toolkit itself invokes the actual `kind` CLI and writes its generated
configuration. It needs a compatible prebuilt node image: an image name ending in
`1.38.0` is **not** proof of Kubernetes version or enabled APIs. The original
experiment's custom image and worker archives were cleaned up and must be rebuilt
and verified from the frozen inputs before a fresh runtime.

## Versions and important compatibility findings

- .NET SDK used for compilation: **10.0.405**, target **net10.0**.
- Task-local Aspire CLI and hosting packages: **17.0.2**.
- Actual toolkit: **17.0.1-beta.1223**. The queried package history contains **no
  stable version**; this is explicitly a published prerelease, not a stable claim.
- Direct `YamlDotNet` pin: **18.1.2**, the advisory's patched version.
- Initial installed Aspire 13.4.6 was rejected by NuGet audit for critical/high
  advisories. Nothing was suppressed. The task-local CLI was upgraded instead.
- Aspire 17 uses `Microsoft.NET.Sdk`, `Aspire.Hosting.AppHost`, and
  `Aspire.Hosting.Dotnet` with `AddDotnetProject`; the old AppHost SDK and generic
  `AddProject<T>` are obsolete. No obsolete workload is needed.

The recorded validation used a separate NuGet configuration and task-local
package cache. The repository's `nuget.config` clears inherited sources and
provides no fallback registry. Supply a NuGet configuration approved for your
environment; no feed URL or credentials are bundled.
Do not export `local` or `evidence` trees, kubeconfigs, dashboard output, or logs.

The final locked restore/build had **0 warnings and 0 errors**. Validation passed
five focused .NET checks (including actual owned-drive-alias canonicalization),
three preparation-adapter checks, and nine protocol regression tests. Those are
historical validation results. The standard offline graph run does not exercise
the Windows drive-alias check unless you supply an owned test alias.
The original benchmark used the pre-repair receipt helper at serial concurrency
and was not rerun after repair. No old benchmark data was changed or combined
with the separate twelve-task serial integration.

## Graph and unchanged harness

```
Toolkit KinD (healthy)
  -> harness-config (copy task kubeconfig, never overwrite)
  -> harness-bootstrap (existing python code/cluster.py, exit 0)
  -> runtime-preparation (existing ownership guard; cap exact node; load verified archives)
  -> [explicit operator gate: verify preparation receipt]
  -> dynamic-api-smoke (existing python code/smoke.py, exit 0)
  -> benchmark-pilot (existing benchmark.py --phase pilot --rounds 2)
  -> benchmark-measured-a (existing benchmark.py --phase measured --rounds 6)
  -> benchmark-measured-b (same entrypoint, separately sequenced second block)
  -> benchmark-analysis (existing code/analyze.py)
```

All task-to-task dependencies use `WaitForCompletion` with the default successful
exit code. The bridge waits for the real toolkit resource to be healthy. The
smoke task has `WithExplicitStart`, so it and all timing tasks remain blocked
until the runtime owner has checked the preparation result. `prepare_runtime.py`
hash-verifies the frozen `cluster.py` and archives, then reuses that module's
`guard()` immediately before each node-cap/image-load command. It does not
reimplement its ownership or benchmark logic.
There is no duplicated Python measurement, Kubernetes workload, or ledger logic.

By default the graph schedules the original two separately sequenced six-round
measured blocks. For the actual integration run, both
`DYNAMIC_PODS_PILOT_ROUNDS=1` and `DYNAMIC_PODS_MEASURED_ROUNDS=1` were used:
four pilot tasks and two four-task integration blocks. This is intentionally
smaller than the original 48 measured trials and is not a new performance study.

Use the same frozen benchmark timing boundaries. Do not combine old CLI data and
fresh Aspire data or claim equivalent sample counts without running both.
The optional `expected-nonzero` resource really exited **23**; its successful-exit
dependent became **FailedToStart**, and its body did not run.

The distributed harness must be copied byte-for-byte into a **fresh, owner-approved** root under
this integration's `../local` directory,
containing `code/`. Its exact fixed cluster/context and ownership receipt remain
authoritative; an arbitrary kubeconfig/context override is intentionally absent.
The host-side SQLite receipt/artifact store stays outside Kubernetes pods.

## Kubeconfig ownership and local runtime setup

The package has **no public custom-kubeconfig setter**. Its read-only
`KindClusterResource.KubeconfigPath` is constructed as:

```
Path.GetTempPath()/aspire-kind/<cluster-name>/kubeconfig.yaml
```

Before any authorized runtime, scope `TMP` and `TEMP` to `../local/t` in the
launching process and set `KUBECONFIG` to that exact generated file. This confines
both toolkit configuration and credentials to task-owned storage and prevents
`kind delete cluster` from editing the user's default kubeconfig. The bridge
copies it once into the fresh harness's required `local/kubeconfig`.

Required process environment (paths relative to this directory):

```powershell
$local = [IO.Path]::GetFullPath((Join-Path $PWD '..\local'))
$env:TMP = Join-Path $local 't'
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Force $env:TMP | Out-Null
$env:KUBECONFIG = Join-Path $env:TMP 'aspire-kind\dynamic-containers-lab\kubeconfig.yaml'
$env:ASPIRE_CONTAINER_RUNTIME = 'podman'
$env:KIND_EXPERIMENTAL_PROVIDER = 'podman'
$env:DYNAMIC_PODS_HARNESS_ROOT = '<fresh approved copy of experiment under aspire/local>'
$env:DYNAMIC_PODS_NODE_IMAGE = '<verified rebuilt Kubernetes 1.38 node image>'
$env:DYNAMIC_PODS_BASE_ARCHIVE = '<verified rebuilt base image archive path>'
$env:DYNAMIC_PODS_BASE_ARCHIVE_SHA256 = '<exact SHA256>'
$env:DYNAMIC_PODS_WORKER_ARCHIVE = '<verified rebuilt worker image archive path>'
$env:DYNAMIC_PODS_WORKER_ARCHIVE_SHA256 = '<exact SHA256>'
$env:DYNAMIC_PODS_RUNTIME_HANDOFF = 'approved' # only AFTER actual owner transfer
$env:DYNAMIC_PODS_PILOT_ROUNDS = '1'          # reduced integration, not the full study
$env:DYNAMIC_PODS_MEASURED_ROUNDS = '1'
```

**The string `approved` is only an accidental-launch guard, not authorization.**
The operator must first establish sole physical-runtime ownership and confirm that
no cluster with the fixed name exists. The toolkit would otherwise reuse a
running matching cluster, or delete/recreate a stale one; it does not implement
this experiment's stronger ownership receipt guard.

### Windows long-path handling actually needed here

The recorded workspace was deep enough to hit two separate Windows
constraints: launching the bundled DCP executable at a 297-character physical
path, and a DCP logging socket path exceeding the platform's 108-character limit.
An 8.3 executable path alone was insufficient: DCP re-launched itself using its
original long physical path.

The tested fix copied the **unchanged** CLI-bundled `dcp`, `dashboard`, and
`terminalhost` directories into `../local/components`, verifying DCP's source and
copy hashes. Supported process configuration selected the shorter executables:

```powershell
$env:DcpPublisher__CliPath = Join-Path $local 'components\dcp\dcp.exe'
$env:DcpPublisher__DashboardPath = Join-Path $local 'components\dashboard\Aspire.Dashboard.exe'
$env:DcpPublisher__TerminalHostPath = Join-Path $local 'components\terminalhost\Aspire.TerminalHost.exe'
```

`DashboardPath` must name the executable, **not its containing directory**.
The first successful benchmark lifecycle had that configuration mistake; a
fresh corrected lifecycle subsequently verified both dashboard and cluster as
healthy and `aspire otel logs` succeeded.

For the overlong socket path, an unused temporary drive alias mapped **only**
the owned `local` directory. `TMP/TEMP` used a dedicated `t` subdirectory of that
alias, never its root. The AppHost resolves a DOS-device alias and rejects it
unless its physical target is the exact owned local directory. The mapping was
removed after cleanup. Do not replace an existing drive mapping, point it at
another workspace, or modify services/global tool settings to work around this.
In an ordinarily short checkout, this alias should not be necessary.

After transfer and preflight, use a CLI version matching the packages:

```powershell
aspire start --isolated --non-interactive
aspire wait dynamic-containers-lab --non-interactive
aspire describe --non-interactive
```

Once preparation is running, wait for termination and require `Finished` with
exit code zero in `aspire describe`; `down` alone is not proof of success:

```powershell
aspire wait runtime-preparation --status down --non-interactive
aspire describe --non-interactive
aspire resource dynamic-api-smoke start --non-interactive
aspire wait dynamic-api-smoke --status up --non-interactive
aspire wait dynamic-api-smoke --status down --non-interactive
```

Preparation actually passed on both verified clusters. On the first, the smoke,
pilot, both measured integration blocks, and analysis all reached `Finished/0`.
Actual kubelet configuration and apiserver manifests confirmed both feature
gates enabled and `registry.k8s.io/kube-apiserver:v1.38.0`.

Use `aspire logs`, `aspire otel logs`, `aspire describe`, and resource commands for
diagnostics. Stop with `aspire stop --non-interactive`; session cleanup is
best-effort and must be verified against exact owned resource receipts. In both
tested successful lifecycles it left the node running. With the AppHost stopped,
run the copied harness's `cluster.guard()` immediately before explicit
`kind delete cluster --name <fixed-name> --kubeconfig <owned-file>`, with
`KIND_EXPERIMENTAL_PROVIDER=podman`. Verify node and recorded volume disappearance.
Remove only exact task-built image IDs and the exact unattached task-created
network; preserve official cached base images.

Twelve acknowledged host-side artifact hashes were reverified after cluster
deletion. Final receipts show zero owned nodes/images, both recorded node volumes
absent, task-created network and archives removed, kubeconfigs removed, and the
temporary drive alias removed. Never
prune unrelated images/containers, kill the AppHost manually, or modify global
kubeconfig/tool configuration.

## Focused build-stage validation

From a scratch copy of this directory, using an approved NuGet configuration
outside the source tree (set `$nugetConfig` to its absolute path;
do not commit it or credentials):

```powershell
dotnet restore .\GraphChecks\GraphChecks.csproj --configfile $nugetConfig --locked-mode --packages ..\local\packages
dotnet build .\GraphChecks\GraphChecks.csproj --no-restore
dotnet run --project .\GraphChecks\GraphChecks.csproj --no-build --no-restore -- ..\local\checks-fresh
$env:ASPIRE_CHECK_ROOT = [IO.Path]::GetFullPath('..\local\python-checks-fresh')
python -B -m unittest discover -s . -p test_prepare_runtime.py -v
```

The checks cover serialized gates, rejecting foreign/default kubeconfig paths,
non-overwriting ownership-sensitive config staging, and the actual resource
dependency graph. Three additional Python checks prove digest mismatch and
ownership rejection stop preparation before mutation, and every preparation
mutation reuses the frozen guard and exact receipt node ID. They deliberately
never build/start a distributed application
model and therefore never create or delete a cluster. Use a fresh check directory.

## Limits

Aspire supplies reproducibility/lifecycle/visibility, not a new durability
mechanism, scheduler speedup, or AKS/cloud-support proof. These are deterministic
tool tasks, not a demonstrated authenticated LLM/Squad workload. Runtime
checks and local serial artifact integration were exercised; high concurrency,
production, power-loss, authenticated LLM/Squad behavior, and cloud support were
not. Client-side guard/API/polling/log overhead remains in these timings; they
are not intrinsic Kubernetes provisioning latency. The repaired helper has
offline concurrency regression tests, but the recorded Aspire run itself was serial.

## Source-candidate portability

Cluster/context/owner-label and local-image names use neutral
`dynamic-containers-lab` identifiers consistently. The preparation adapter pins
the exact SHA256 of the distributed `experiment/code/cluster.py`; this pin was
recomputed after identifier substitution, not disabled. Other guard logic,
versions, graph dependencies, and benchmark boundaries are unchanged.

No generalized cleanup tool is supplied. The original cleanup script contains
historical helper/network identities and was omitted rather than weakened.
Before any later runtime, follow the experiment README's exact-ownership
cleanup requirements and reconcile all newly created resources.
