# Three toolchains, one workspace

Build an HTML page, remove the build container, then click a button on that
same page in Chromium. A third container checks what both predecessors left
behind. Only the keeper is present for all three steps.

## Run it

Follow the [Windows, kind and Podman prerequisites](../../README.md#quick-start).
You'll also need Node.js with npm on `PATH` and an approved HTTPS npm
registry that serves `playwright-core@1.57.0`. Use your normal host-side
registry authentication, not credentials in the URL. Run from the repository
root in PowerShell:

```powershell
$registry = Read-Host 'Approved HTTPS npm registry URL'
python -B -m examples.toolchain-handoff.run --registry $registry
```

This creates a **new** disposable Kubernetes 1.38.0 cluster, not a connection
to the last cluster you used. Allow time and disk space for the SDK and
browser images. No earlier lab files, host browser, `node_modules`, NuGet
feed or host .NET SDK are needed.

## Follow the file

[run.py](run.py) creates an immutable ConfigMap from just the six fixture
files and a Pod with a single `keeper`. The Pod declares `/workspace`,
scratch space and `/results` up front. For each row the host sends a strategic
patch to `pods/dynamic`, waits for that worker's **terminated** status, checks
its exit code and logs, then removes it through the same subresource.

| Worker | What it does | Evidence |
|---|---|---|
| [.NET SDK 10.0.101](build.sh) | Builds the [package-free fixture](Program.cs), runs it and hashes `index.html`. | `DOTNET_BUILD_PASS` and `site.sha256` |
| [Playwright and Chromium](browser.js) | Verifies the hash, serves those bytes on `127.0.0.1:8080` and clicks **Check**. The text must change from `Waiting` to `Browser executed JavaScript`. | `PLAYWRIGHT_BROWSER_PASS`, `browser.json` and `browser.pass` |
| [Gitleaks 8.30.0](scan.sh) | Mounts `/workspace` **read-only**, verifies both markers and the hash, then scans the dummy files. Writes its JSON report to a separate writable `/results`. | `index.html: OK`, `[]` and `GITLEAKS_DEFENSIVE_STATIC_SCAN_PASS` |

The runner checks the Pod UID, volume declarations and keeper container ID
and restart count. After each removal it checks the desired containers **and**
the running containers in the node runtime. Only the keeper should remain.
It reads the saved browser receipt and scan report before tearing down the
cluster. `Ready` alone is not a test result.

In the local run, all three stages agreed on the HTML SHA-256:
`1d7b0317d6aeda0307acb7444c9507fae3fce7cc7b33e6fcba8b7a2a044a9548`.
The SDK printed a workload-verification advisory. The package-free build
succeeded with zero warnings and errors; no workload update was needed.

## Where the images come from

The [browser base](Browser.Dockerfile) supplies Chromium 143.0.7499.4, not
the matching Node API. The runner uses `npm pack playwright-core@1.57.0
--ignore-scripts` against the registry you supply, verifies the tarball's
pinned SHA-512, and extracts it as `playwright-core` in a fresh build context.
Podman copies it to `/opt/playwright-core`. No npm configuration, cache or
credentials go into the image.

The [cluster helper](../lab.py) preloads the pinned Linux/amd64 images and
the locally built browser into the exact owned node. Workers use the imported
manifest digests and `imagePullPolicy: Never`. Node, Pod and worker limits
are lab settings, not sizing recommendations.

Use trusted dummy inputs only. All containers run as UID/GID 1000 with
read-only roots, no service account token, no privilege escalation, dropped
capabilities and runtime-default seccomp. They share Pod networking and
scratch space. Chromium runs with `--no-sandbox`; it visits only the local
fixture. An empty Gitleaks report means no findings on those files, not a
security guarantee. This is a functional handoff, not a performance comparison.
