# Can a successful checker make a Pod unready?

Yes. The checker verifies the right page, then deliberately fails its own
readiness probe. Watch the **Pod's** `Ready` condition, not just the test log.

Use the [Windows and Podman prerequisites](../../README.md#quick-start).
From the repository root:

```powershell
python -B -m examples.readiness.run
```

[The runner](run.py) creates a disposable cluster from [kind.yaml](kind.yaml)
and the [node Containerfile](node/Containerfile). It overrides the YAML name
with a fresh `workshop-...` name, passes its own `--kubeconfig` and
`--context kind-workshop-...` to kubectl, and creates a new namespace.
It verifies Kubernetes 1.38.0 and the gate on both components before loading
Python 3.13.11-slim. Don't apply these manifests to your current cluster.

| Step | What to look for |
|---|---|
| Create [workspace.yaml](workspace.yaml) | `keeper` serves `/workspace` on Pod loopback. The runner writes `build 42` to `index.html`. `Ready=True`. |
| Patch with [add.yaml](add.yaml) | `checker` compares the HTTP response with the file and writes `checked.txt`. Its startup probe passes, but its readiness probe always fails. `Verified build 42` and `Ready=False` are both correct. |
| Patch with [remove.yaml](remove.yaml) | Kubernetes stops `checker`. `Ready=True` again. The original keeper reads `build 42` from `checked.txt`. |

Both patches use `kubectl patch pod workshop --subresource=dynamic
--type=strategic` with `--patch-file`. The merge key is the container name,
so removing `checker` doesn't replace `keeper`. The runner waits for actual
termination, verifies the same Pod UID, keeper container ID and zero restarts,
then tears down its own cluster. This checks Pod conditions, not Service routing.
