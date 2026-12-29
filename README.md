# Kubernetes Dynamic Containers lab

Source-only companion examples for comparing four deterministic tool-worker
lifecycles and orchestrating the same harness through the actual Aspire KinD
resource. This is an experimental, same-trust local lab, not a production
deployment, hostile-tenant sandbox, autonomous-agent evaluation, or cloud demo.
Reading or extracting these files starts nothing.

## Start here

- [Experiment instructions](experiment/code/README.md): versions, runtime
  preparation, worker models, protocol, failure cases, and safety.
- [Aspire instructions](aspire/code/README.md): real toolkit resource graph,
  isolated kubeconfig bridge, preparation gate, and teardown limitations.
- `experiment/code/kind-config.yaml`: actual one-node feature-gate configuration.
- `experiment/code/smoke.py`: real add/remove and separate scratch-volume patches.
- `experiment/code/protocol.py`: repaired host-side SQLite writer transaction.
- `aspire/code/AppHost/ExperimentGraph.cs`: typed resource and completion chain.

The `experiment/code` and `aspire/code` relative layout is intentional. Keep it
when copying the examples; the Aspire launcher requires a fresh copy of the
experiment harness underneath `aspire/local`, rather than attaching to an
existing cluster. The Python harness uses only the standard library.

## Tested baseline, not a new integration result

The supplied source originated from a Windows/native-Podman integration using
kind **0.33.0**, Kubernetes **1.38.0**, Python image **3.13.11-slim**, .NET SDK
**10.0.405** / **net10.0**, Aspire CLI/hosting **17.0.2**, toolkit
**17.0.1-beta.1223** (prerelease), and YamlDotNet **18.1.2**.
Package locks and image digests are retained. Nothing was upgraded for this
source candidate. Kubernetes Dynamic Containers and Dynamic Node-Local
Ephemeral Volumes were **1.38 default-off alpha** in that baseline.

The node image is an official-binary overlay on a digest-pinned kind 1.37 base,
not an officially published kind 1.38 image. Verify actual server version,
feature gates, and API discovery before any separately authorized runtime.

The original benchmark used a pre-repair receipt helper at serial concurrency:
48 measured tasks and eight pilots. Its timings were **not rerun after the
writer-transaction repair**. A separate serial Aspire integration used the
repaired helper for twelve tasks (four pilots and eight integration attempts).
Those integration tasks are not additional samples for the original table.
The source here contains the repair and its offline regression tests, not the
historical helper or raw observations.

## Offline checks

Run from the companion root in PowerShell, with scratch data outside the source
tree. Use a fresh checks directory; no cluster, container runtime, image
download, or package restore is needed for these Python tests.

```powershell
$checks = [IO.Path]::GetFullPath('..\companion-checks')
if (Test-Path $checks) { throw 'Choose a fresh checks directory' }
New-Item -ItemType Directory $checks | Out-Null
$env:ENG_F01_TEST_ROOT = Join-Path $checks 'protocol'
$env:ASPIRE_CHECK_ROOT = Join-Path $checks 'adapter'
python -B -m unittest discover -s .\experiment\code -p test_protocol.py -v
python -B -m unittest discover -s .\aspire\code -p test_prepare_runtime.py -v
```

For .NET model-only graph checks, follow the Aspire README. Restores require an
approved NuGet configuration for your environment. No feed credentials
or private feed URL are distributed. `aspire/code/nuget.config` intentionally
clears inherited sources and supplies **no fallback registry**. Missing packages
therefore block a build until an approved configuration is supplied.

## Safety and scope

Use only a disposable, explicitly owned local cluster, one runtime owner, and
dummy inputs. Never use a default/current or production kubeconfig. Exact node
ID, ownership labels, and `kube-system` UID checks remain mandatory; names alone
are not ownership proof. Workers are non-root, unprivileged, tokenless, and
resource-limited. Shared Pod networking/identity is not hostile-code isolation.

The recorded Aspire lifecycles left the node running after `aspire stop`.
An ownership-checked explicit-kubeconfig deletion was required. Verify teardown
instead of assuming `ClusterLifetime.Session` guarantees it. No current live
integration or teardown is claimed by this source-only preparation.

This lab does not establish intrinsic Kubernetes startup latency, a causal
warming advantage, billing savings, AKS support, arbitrary external-effect
exactly-once semantics, or a full durable workflow engine.

## Source and reproducibility scope

Run-specific cluster/context/owner-label and local-image names were consistently
replaced with `dynamic-containers-lab` names. The Aspire adapter's frozen
`cluster.py` digest was updated to match those exact distributed bytes; the
digest check and ownership checks were not removed or relaxed.
The root `.gitattributes` disables automatic line-ending conversion so a later
checkout preserves the exact frozen bytes and does not invalidate this pin.

This repository contains the current examples, not the original measurement
revision or raw results. It does not include generated runtime state or the
original run's cleanup script. Follow the ownership-checked teardown steps in
the Aspire README instead.
