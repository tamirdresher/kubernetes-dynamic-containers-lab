# Kubernetes Dynamic Containers lab

Can you remove the .NET SDK container that built a page **before** starting
Chromium to test it? Yes, if the file lives on a volume that belongs to the
Pod. The more surprising part: adding a checker can make the whole Pod
unready even when the page is correct.

These two examples use Kubernetes 1.38's [Dynamic Containers](https://kubernetes.io/docs/concepts/workloads/pods/dynamic-containers/)
to add and remove application containers through `pods/dynamic`. A small
`keeper` stays running. The workers change, but the Pod UID and its `emptyDir`
stay the same.

## Quick start

Use **Windows x64**, PowerShell 7.4+, Python 3.12+, kind 0.33.0 and a running
native Podman 5.x connection for Linux/amd64 containers. Allow 4 CPUs and
8 GiB for the node, additional space for the host and several GB of disk for
images. You'll need access to the official Kubernetes downloads and container
registries. Run only where you can create a disposable, privileged kind node.

From the repository root, start with [the readiness exercise](examples/readiness/).
It needs neither npm nor a preconfigured Kubernetes cluster:

```powershell
python -B -m examples.readiness.run
```

Look for `Verified build 42` while `Ready=False`, followed by `Ready=True`
and `Keeper read checked.txt: build 42` under the original Pod UID.

For [the toolchain handoff](examples/toolchain-handoff/), also install Node.js
with npm and supply an approved HTTPS npm registry URL without credentials.
You don't need a host .NET SDK, browser, Playwright installation or Gitleaks.

```powershell
$registry = Read-Host 'Approved HTTPS npm registry URL'
python -B -m examples.toolchain-handoff.run --registry $registry
```

The SDK builds the page, Chromium clicks its button, and Gitleaks scans the
workspace read-only. Each worker must exit successfully, produce the expected
result and be removed before the next is added.

## What runs on your machine

Each command creates its **own** single-node cluster, private temporary
directory, kubeconfig, context and Podman network. There's no mode that
attaches to your current cluster. [The runner](examples/lab.py) verifies the
official 1.38.0 binaries against their published SHA-256 checksums. It overlays
them on a [pinned kind 1.37 node](examples/readiness/node/Containerfile), not
an official kind 1.38 image. It checks the actual client, API server, Linux
kubelet, feature gate on both components and `pods/dynamic` discovery.

In 1.38, `DynamicContainers` is Linux-only, alpha and off by default. The
[kind config](examples/readiness/kind.yaml) also enables the separate
`DynamicNodeLocalEphemeralVolumes` gate. Neither example needs it: both
declare their volumes before adding any workers.

Let the runner finish teardown. It checks the owner labels, node ID and
`kube-system` UID before deleting the cluster and removes its temporary
images, network and files. It leaves cached upstream images alone. If
teardown fails, keep the printed run directory private. Compare its
`ownership.json` with the live resources before any manual cleanup. Never
delete by name alone, prune shared resources or switch your default kubeconfig.

Use **trusted tools and dummy inputs only**. Workers are non-root, resource
limited and have no service account token. They still share Pod networking
and files. Chromium runs without its own sandbox. Deleting the Pod loses the
workspace. These examples don't test Service traffic, hostile workloads, node
loss or a managed Kubernetes service.

## Earlier experiments

The two commands above are functional examples, **not a benchmark rerun**.

- [Experiment code and instructions](experiment/code/): compare a fresh Pod,
  a prewarmed Pod, a reused process host and a dynamic worker. Includes the
  [volume smoke test](experiment/code/smoke.py) and
  [host-side task receipts](experiment/code/protocol.py).
- [Methodology and results](docs/experiment-notes.md): the original serial
  study used eight pilots and 48 measured tasks **before** the receipt writer
  transaction was repaired. The timings include client and ownership checks,
  not just Kubernetes startup. The repaired code is here; raw trials aren't.
- [Aspire integration](aspire/code/): a separate run used the repaired helper
  for four pilots and eight integration attempts. Those don't extend the
  original sample. Keep the directory layout and frozen harness bytes intact.
  `aspire stop` left the node running in the recorded runs; follow the
  adapter's ownership-checked teardown instructions.

The historical harness and Aspire adapter have their own setup and ownership
requirements. Don't point them at the quick-start clusters.

### Offline checks

These Python tests need no cluster, package restore or container runtime:

```powershell
$checks = Join-Path ([IO.Path]::GetTempPath()) ('lab-checks-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $checks | Out-Null
$env:ENG_F01_TEST_ROOT = Join-Path $checks 'protocol'
$env:ASPIRE_CHECK_ROOT = Join-Path $checks 'adapter'
python -B -m unittest examples.test_lab
python -B -m unittest discover -s .\experiment\code -p test_protocol.py
python -B -m unittest discover -s .\aspire\code -p test_prepare_runtime.py
```

The author's sample code is [MIT licensed](LICENSE). Third-party tools,
packages and container images retain their own licenses.
