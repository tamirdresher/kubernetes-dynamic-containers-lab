"""Build, click and scan the same file with three successive application containers."""
import argparse
import hashlib
import json
import os
import shutil
import tarfile
from pathlib import Path
from urllib.parse import urlsplit

from examples.lab import PYTHON, Workspace, command, disposable_cluster

HERE = Path(__file__).resolve().parent
SDK = "mcr.microsoft.com/dotnet/sdk@sha256:ab41a603bcdce28563e4cca6b9f010c3a8663eea9a0020d7591a180c8f6a81ca"
GITLEAKS = "ghcr.io/gitleaks/gitleaks@sha256:105ac66a57b2bb8afb61a3b8a5dcc4817773d03724a7e8a515214cfe58225556"
PLAYWRIGHT = "1.57.0"
PACKAGE_SHA512 = (
    "6a04dc2a5330fe68c158e9c3ea4159b6d000187822fcdc34099da8e89a9649b3"
    "25236d7d94014b6590b2a81c93b2f54026ae570391fc700e8faef051a41584b9"
)
HTML_SHA256 = "1d7b0317d6aeda0307acb7444c9507fae3fce7cc7b33e6fcba8b7a2a044a9548"
INPUTS = ("Fixture.csproj", "Program.cs", "NuGet.Config", "build.sh", "browser.js", "scan.sh")


def browser_image(lab, registry):
    context = lab.directory / "browser"
    context.mkdir()
    npm_env = dict(os.environ, NPM_CONFIG_REGISTRY=registry, NPM_CONFIG_CACHE=str(lab.directory / "npm-cache"))
    command(shutil.which("npm"), "pack", "playwright-core@" + PLAYWRIGHT, "--ignore-scripts",
            "--loglevel=error", cwd=lab.directory, env=npm_env, timeout=180)
    package = lab.directory / f"playwright-core-{PLAYWRIGHT}.tgz"
    with package.open("rb") as stream:
        if hashlib.file_digest(stream, "sha512").hexdigest() != PACKAGE_SHA512:
            raise RuntimeError("playwright-core tarball checksum mismatch")
    with tarfile.open(package) as archive:
        archive.extractall(context, filter="data")
    (context / "package").rename(context / "playwright-core")
    return lab.build("browser", HERE / "Browser.Dockerfile", context)


def container(name, image, command_line):
    keeper = name == "keeper"
    mounts = [
        {"name": "workspace", "mountPath": "/workspace", "readOnly": keeper or name == "scan"},
    ]
    if keeper or name == "scan":
        mounts.append({"name": "results", "mountPath": "/results", "readOnly": keeper})
    if not keeper:
        mounts.extend([
            {"name": "scripts", "mountPath": "/scripts", "readOnly": True},
            {"name": "scratch", "mountPath": "/scratch"},
            {"name": "scratch", "mountPath": "/tmp"},
        ])
    env = {"HOME": "/scratch", "TMPDIR": "/scratch"}
    if name == "build":
        env.update(DOTNET_CLI_HOME="/scratch", DOTNET_CLI_TELEMETRY_OPTOUT="1",
                   DOTNET_GENERATE_ASPNET_CERTIFICATE="false", DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="1")
    return {
        "name": name,
        "image": image,
        "imagePullPolicy": "Never",
        "command": command_line,
        "workingDir": "/workspace",
        "env": [{"name": key, "value": value} for key, value in env.items()] if not keeper else [],
        "volumeMounts": mounts,
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
        "resources": {
            "requests": {"cpu": "25m", "memory": "32Mi"} if keeper else {"cpu": "250m", "memory": "256Mi"},
            "limits": {"cpu": "100m", "memory": "64Mi"} if keeper else {"cpu": "2", "memory": "2Gi"},
        },
    }


def create_workspace(lab, keeper_image):
    # Read as text so the shell scripts and C# raw string use LF even on Windows.
    scripts = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "fixture"},
        "immutable": True,
        "data": {name: (HERE / name).read_text(encoding="utf-8") for name in INPUTS},
    }
    lab.k("create", "-f", "-", input=json.dumps(scripts))
    pod = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": "handoff", "labels": {"experiment.owner": lab.name}},
        "spec": {
            "automountServiceAccountToken": False,
            "restartPolicy": "Never",
            "terminationGracePeriodSeconds": 2,
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": 1000,
                "runAsGroup": 1000,
                "fsGroup": 1000,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "resources": {
                "requests": {"cpu": "500m", "memory": "512Mi"},
                "limits": {"cpu": "2500m", "memory": "3Gi"},
            },
            "volumes": [
                {"name": "workspace", "emptyDir": {"sizeLimit": "512Mi"}},
                {"name": "scratch", "emptyDir": {"sizeLimit": "1Gi"}},
                {"name": "results", "emptyDir": {"sizeLimit": "16Mi"}},
                {"name": "scripts", "configMap": {"name": "fixture"}},
            ],
            "containers": [container("keeper", keeper_image, ["sleep", "1800"])],
        },
    }
    created = lab.k("create", "-f", "-", "-o", "json", input=json.dumps(pod))
    return Workspace(lab, json.loads(created))


def run_worker(workspace, worker, required_lines):
    name = worker["name"]
    workspace.patch("-p", json.dumps({"spec": {"containers": [worker]}}))
    workspace.wait_for_termination(name)
    status = workspace.check(name)[name]
    output = workspace.lab.k("logs", workspace.name, "-c", name)
    print(output, flush=True)
    if status["state"]["terminated"]["exitCode"] != 0 or status["restartCount"] != 0:
        raise RuntimeError(f"{name} failed: {status['state']}")
    for line in required_lines:
        if line not in output.splitlines():
            raise RuntimeError(f"Missing {name} output: {line}")

    remove = {"name": name, "$patch": "delete"}
    workspace.patch("-p", json.dumps({"spec": {"containers": [remove]}}))
    workspace.wait("condition=Ready")
    workspace.check()


def run(lab, registry):
    keeper = lab.load(PYTHON)
    sdk = lab.load(SDK)
    browser = lab.load(browser_image(lab, registry))
    scanner = lab.load(GITLEAKS)
    workspace = create_workspace(lab, keeper)
    run_worker(workspace, container("build", sdk, ["/bin/sh", "/scripts/build.sh"]),
               ["10.0.101", HTML_SHA256 + "  index.html", "DOTNET_BUILD_PASS"])
    run_worker(workspace, container("browser", browser, ["node", "/scripts/browser.js"]),
               ["PLAYWRIGHT_BROWSER_PASS"])
    run_worker(workspace, container("scan", scanner, ["/bin/sh", "/scripts/scan.sh"]),
               ["v8.30.0", "index.html: OK", "SCANNER_READ_BUILD_AND_BROWSER_MARKERS",
                HTML_SHA256 + "  index.html", "[]", "GITLEAKS_DEFENSIVE_STATIC_SCAN_PASS"])

    read = ("exec", workspace.name, "-c", "keeper", "--", "cat")
    receipt = json.loads(lab.k(*read, "/workspace/browser.json"))
    if (receipt["result"] != "PASS" or receipt["sha256"] != HTML_SHA256 or receipt["uid"] != 1000
            or receipt["playwright"] != PLAYWRIGHT or receipt["chromium"] != "143.0.7499.4"
            or "JavaScript-click" not in receipt["checks"]):
        raise RuntimeError("Unexpected browser result")
    if json.loads(lab.k(*read, "/results/gitleaks.json")) != []:
        raise RuntimeError("Expected an empty Gitleaks report")
    print("Handoff passed: same Pod, keeper, volumes and HTML; all three workers removed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", required=True, help="Approved HTTPS npm registry URL without credentials")
    args = parser.parse_args()
    source = urlsplit(args.registry)
    if source.scheme != "https" or not source.hostname or source.username is not None or source.query or source.fragment:
        parser.error("Supply an approved HTTPS registry URL without credentials, query or fragment")
    if not shutil.which("npm"):
        parser.error("Install Node.js with npm before running the handoff")
    with disposable_cluster() as cluster:
        run(cluster, args.registry)
