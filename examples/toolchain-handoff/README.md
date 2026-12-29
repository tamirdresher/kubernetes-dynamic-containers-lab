# Three toolchains, one workspace: fixture and wiring outline

These are the small workload inputs from one successful local demonstration:
**.NET build → real Playwright/Chromium test → defensive Gitleaks static scan**.
They are a **fixture and outline, not a turnkey cluster harness**.

For environment preparation, version/gate verification, image loading and
ownership-aware operations, use the companion's
[existing lab guide](../../experiment/code/README.md).
That guide describes its historical experiments; use its safety procedures, not
its benchmark commands or historical resource identities, for a separately
authorized handoff demonstration.

## Included files

| File | Purpose |
|---|---|
| `Program.cs`, `Fixture.csproj` | Tiny package-free .NET 10 console program that writes harmless HTML and a marker |
| `NuGet.Config` | Clears external package sources for this fixture |
| `build.sh` | Compiles and runs the fixture, then records the HTML checksum |
| `browser.js` | Uses actual Playwright/Chromium to verify that artifact and exercise JavaScript |
| `scan.sh` | Verifies earlier markers/checksum and runs a real read-only Gitleaks workspace scan |
| `Browser.Dockerfile` | Minimal browser-image extension; expects separately supplied pinned `playwright-core` package contents |

The six workload files are byte-identical to the retained source files for the
demonstrated fixture; no workload content was changed. The
Dockerfile only removes a run-specific ownership label from the demonstrated
browser-image recipe; its public upstream base digest and package copy remain
unchanged. That neutral packaging change and this README were not runtime-tested.
No packages, generated artifacts, receipts, credentials or runtime harnesses are
bundled.

## Artifact handoff

1. **Build:** `build.sh` copies the three fixture inputs from `/scripts` into
   `/workspace/src`, builds `/workspace/out/Fixture.dll`, then runs that DLL.
   The program writes `/workspace/index.html` and `/workspace/build.marker`.
   The script writes `/workspace/site.sha256`.
2. **Browser:** `browser.js` reads the build marker, verifies those exact HTML
   bytes against `site.sha256`, and serves the bytes at
   `http://127.0.0.1:8080/` inside the Pod. Playwright checks title and DOM content
   and clicks a button to check JavaScript execution. It writes
   `/workspace/browser.json` and `/workspace/browser.pass`.
3. **Scanner:** `scan.sh` reads both earlier markers, verifies `site.sha256`, and
   runs `gitleaks dir /workspace`. The workspace is mounted **read-only** for this
   stage. Its findings report goes to the separate writable
   `/results/gitleaks.json`; the script requires an empty findings array.

The synthetic marker is `harmless-toolchain-fixture-v1`. The demonstrated HTML
SHA256 was
`1d7b0317d6aeda0307acb7444c9507fae3fce7cc7b33e6fcba8b7a2a044a9548`.
These outputs are generated during execution; none are included here.

## Wire into a newly authorized, explicitly owned environment

This outline does not authorize creating or using a cluster. Establish a fresh
local environment with a unique owner and dedicated kubeconfig using the lab
guide. Never select an existing/default context or reuse historical ownership
records. Supply that explicit kubeconfig and context for every Kubernetes
operation. Keep credentials outside application containers.

- Verify actual Kubernetes client/server/kubelet **1.38.0**, relevant component
  gates, and discovery of `pods/dynamic` before workload mutations. The observed
  run enabled **DynamicContainers**. It used a local official-binary overlay on
  a digest-pinned kind 1.37 node, **not an officially published kind 1.38 image**.
- Prepare **three distinct, digest-pinned application images**. The tested
  versions were .NET SDK **10.0.101**, Playwright core **1.57.0** with Chromium
  **143.0.7499.4**, and Gitleaks **8.30.0**. Public upstream image families were
  `mcr.microsoft.com/dotnet/sdk`, `mcr.microsoft.com/playwright`, and
  `ghcr.io/gitleaks/gitleaks`. Resolve and verify immutable platform-appropriate
  image inputs and pin the resulting custom browser image, not just its base.
- The browser base contains browser binaries, not the required Node API package.
  Obtain and verify **playwright-core 1.57.0** through your approved package
  source. For the optional Dockerfile, place its extracted package contents in a
  build-context directory named `playwright-core`; they will appear at
  `/opt/playwright-core`. The package and build context are deliberately omitted.
  No host installation or fallback package source is prescribed.
- Create one keeper Pod with **all volumes predeclared**: writable workspace at
  `/workspace`, writable scratch at `/scratch` and `/tmp`, writable scanner output
  at `/results`, and these fixture/script files read-only at `/scripts`.
  This predeclared `emptyDir` workspace did **not** require the separate
  `DynamicNodeLocalEphemeralVolumes` gate; that gate was not enabled in the run.
- Preserve the tested worker controls: UID/GID **1000**, non-root, no service
  account token, no privilege escalation, all capabilities dropped, seccomp
  RuntimeDefault, read-only root filesystem, and resource ceilings. Make the
  writable volumes accessible to UID/GID1000. Set `HOME`, `TMPDIR` and
  `DOTNET_CLI_HOME` to `/scratch`, disable .NET telemetry, and use `/workspace` as
  the working directory. Preload pinned images and avoid worker-time pulls.
- The tested limits were 4 CPUs / 8 GiB for the local node, 2.5 CPUs / 3 GiB for
  the Pod, and 2 CPUs / 2 GiB per sequential worker, with smaller keeper limits.
  Bound workspace/scratch volumes too; these values are not sizing guidance.
- Add each application container through **`pods/dynamic`**, wait for actual
  terminated exit-zero status and its validation output, then remove it through
  that same subresource before adding the next:

  | Role | Container command | Workspace access |
  |---|---|---|
  | .NET build | `/bin/sh /scripts/build.sh` | Read/write |
  | Playwright browser | `node /scripts/browser.js` | Read/write |
  | Defensive static scan | `/bin/sh /scripts/scan.sh` | Read-only |

  The workers expect ordinary tool-image utilities such as `sh`, `id`,
  `sha256sum` and `tr` where their scripts use them.
- Verify the same Pod UID, unchanged keeper identity/restart count, unchanged
  declared workspace, matching artifact checksum and earlier-stage markers.
  Check workers are absent from desired containers **and no longer running** in
  the container runtime; only the keeper should remain. Do not substitute worker
  `exec` or replacement Pods for dynamic add/remove.
- Collect only synthetic validation output. Use environment-specific, exact
  ownership guards for cleanup, then verify owned resources and credentials are
  gone without changing unrelated runtime resources. **No cleanup commands or
  generalized destructive guard are distributed in this fixture.**

## Observed result and limits

One sequential demonstration passed all three stages with distinct image digests,
exit zero, exact artifact/marker continuity, unchanged Pod/keeper/volume identity,
and worker removal. The .NET build succeeded with zero warnings/errors, though
the SDK emitted a workload-verification advisory. Guarded cleanup completed.

An image-import canonical-name issue was repaired **before any worker admission**;
the existing Pod was retained. Cleanup also required reconciling omitted untagged
build intermediates. The full corrected orchestration source was **not replayed**.
Packaging this fixture adds no new execution evidence or measurements.

This is local upstream alpha evidence, not AKS/production qualification or a
latency, throughput, CPU, cost or isolation comparison. Shared Pod networking and
workspace require the same trust domain. Chromium used `--no-sandbox` inside the
restricted non-root container; this is **not hostile-code isolation**. Browsing
was Pod-loopback-only. Gitleaks performed a harmless static secret-pattern scan,
not an external-target scan, dependency vulnerability assessment or proof of
application safety. No malicious payloads or real secrets were planted.
