"""Exercise the four walkthrough manifests on a fresh, explicitly targeted cluster."""
import json

from examples.lab import PYTHON, READINESS, Workspace, disposable_cluster


def run(lab):
    lab.load(PYTHON, alias="docker.io/library/python:3.13.11-slim")
    created = lab.k("create", "-f", READINESS / "workspace.yaml", "-o", "json")
    workspace = Workspace(lab, json.loads(created))
    lab.k("exec", "workshop", "-c", "keeper", "--", "sh", "-c", 'echo "build 42" > /workspace/index.html')

    workspace.patch("--patch-file", READINESS / "add.yaml")
    workspace.wait('jsonpath={.status.containerStatuses[?(@.name=="checker")].started}=true')
    workspace.wait("condition=Ready=false")
    statuses = workspace.check("checker")
    log = lab.k("logs", "workshop", "-c", "checker")
    if log != "Verified build 42" or not statuses["keeper"]["ready"] or statuses["checker"]["ready"]:
        raise RuntimeError("Expected a successful check but a failing checker readiness probe")
    print(log)

    workspace.patch("--patch-file", READINESS / "remove.yaml")
    workspace.wait_for_termination("checker")
    workspace.wait("condition=Ready")
    workspace.check()
    contents = lab.k("exec", "workshop", "-c", "keeper", "--", "cat", "/workspace/checked.txt")
    if contents != "build 42":
        raise RuntimeError("Checker output did not survive removal")
    print(f"Keeper read checked.txt: {contents}")


if __name__ == "__main__":
    with disposable_cluster() as cluster:
        run(cluster)
