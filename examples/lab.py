"""One new, single-use kind/Podman cluster for each example. No attach mode."""
import json
import os
import subprocess
import tarfile
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

from experiment.code.prepare_runtime import FILES, VERSION, fetch

READINESS = Path(__file__).resolve().parent / "readiness"
PYTHON = "docker.io/library/python@sha256:25ec71a3df55517ab5f6f2fcd0e45b8dba3d197faf0ef2e5611a9a8bbd495c1e"


def command(*args, timeout=60, **kwargs):
    result = subprocess.run(args, capture_output=True, encoding="utf-8", timeout=timeout, **kwargs)
    if result.returncode:
        raise RuntimeError(f"{args[0]} {args[1]}: {result.stderr or result.stdout}")
    return result.stdout.strip()


def exists(kind, name):
    result = subprocess.run(["podman", kind, "exists", name], timeout=30)
    if result.returncode not in (0, 1):
        raise RuntimeError(f"Cannot check {kind} {name}")
    return result.returncode == 0


def exported_image(archive, source):
    # Docker-to-OCI conversion can change both the manifest and config digests.
    # The ordered uncompressed filesystem layers must still match the pinned input.
    with tarfile.open(archive) as tar:
        def blob(descriptor):
            return json.load(tar.extractfile("blobs/" + descriptor["digest"].replace(":", "/")))

        descriptor, = json.load(tar.extractfile("index.json"))["manifests"]
        manifest = blob(descriptor)
        config = blob(manifest["config"])
    if (config["os"] != "linux" or config["architecture"] != "amd64"
            or config["rootfs"]["diff_ids"] != source["RootFS"]["Layers"]):
        raise RuntimeError("Expected the pinned linux/amd64 filesystem in the OCI archive")
    return descriptor["digest"], manifest["config"]["digest"]


class Lab:
    def __init__(self, directory):
        self.directory = directory
        self.name = "workshop-" + uuid.uuid4().hex[:16]
        self.node = self.name + "-control-plane"
        self.config = directory / "kubeconfig"
        self.kubectl = directory / "windows" / "amd64" / "kubectl.exe"
        self.images = {}
        self.network_id = None
        self.node_id = None
        self.env = dict(os.environ, KUBECONFIG=str(self.config), KIND_EXPERIMENTAL_PROVIDER="podman",
                        KIND_EXPERIMENTAL_PODMAN_NETWORK=self.name)

    def build(self, role, dockerfile, context):
        tag = VERSION if role == "node" else "local"
        image = f"localhost/{self.name}-{role}:{tag}"
        if exists("image", image):
            raise RuntimeError(f"Refusing to replace {image}")
        command("podman", "build", "--layers=false", "--pull=missing", "--network=none",
                "--label", "experiment.owner=" + self.name, "-t", image, "-f", dockerfile,
                context, timeout=600)
        self.images[image] = command("podman", "image", "inspect", "--format", "{{.Id}}", image)
        return image

    def inspect_image(self, image):
        source = json.loads(command("podman", "image", "inspect", image))[0]
        if image in self.images and (source["Id"] != self.images[image]
                                     or source["Labels"].get("experiment.owner") != self.name):
            raise RuntimeError(f"Refusing to use or remove changed image {image}")
        return source

    def start(self):
        print(f"Preparing {self.name} ({self.directory})", flush=True)
        for item in FILES:
            fetch(item, self.directory)
        self.node_image = self.build("node", READINESS / "node" / "Containerfile",
                                     self.directory / "linux" / "amd64")
        if (exists("container", self.node) or exists("network", self.name) or self.config.exists()
                or self.name in command("kind", "get", "clusters", env=self.env).splitlines()):
            raise RuntimeError("Refusing to reuse a cluster or kubeconfig")
        command("podman", "network", "create", "--label", "experiment.owner=" + self.name, self.name)
        self.network_id = command("podman", "network", "inspect", "--format", "{{.ID}}", self.name)
        command("kind", "create", "cluster", "--name", self.name, "--config", READINESS / "kind.yaml",
                "--image", self.node_image, "--kubeconfig", self.config, "--wait", "180s",
                env=self.env, timeout=600)
        node = self.owned_node()
        self.volumes = [m["Name"] for m in node["Mounts"] if m["Type"] == "volume"]
        self.system_uid = self.cluster_uid()
        self.node_id = node["Id"]
        self.guard()
        with (self.directory / "ownership.json").open("x", encoding="utf-8") as receipt:
            json.dump({
                "cluster": self.name,
                "node_id": self.node_id,
                "kube_system_uid": self.system_uid,
                "network_id": self.network_id,
                "node_volumes": self.volumes,
            }, receipt, indent=2)
        command("podman", "update", "--cpus", "4", "--memory", "8g", self.node_id)
        self.check_api()
        self.k("create", "namespace", self.name)

    def owned_node(self):
        node = json.loads(command("podman", "container", "inspect", self.node))[0]
        labels = node["Config"]["Labels"]
        if (labels.get("experiment.owner") != self.name
                or labels.get("io.x-k8s.kind.cluster") != self.name
                or node["Image"] != self.images[self.node_image]):
            raise RuntimeError("Node owner, kind cluster or image mismatch")
        return node

    def client(self, *args, **kwargs):
        return command(self.kubectl, "--kubeconfig", self.config, "--context", "kind-" + self.name,
                       "--cache-dir", self.directory / "cache", *args, env=self.env, **kwargs)

    def cluster_uid(self):
        return self.client("get", "namespace", "kube-system", "-o", "jsonpath={.metadata.uid}")

    def guard(self):
        if not self.system_uid or self.owned_node()["Id"] != self.node_id or self.cluster_uid() != self.system_uid:
            raise RuntimeError("Node ID or kube-system UID changed; refusing operation")

    def k(self, *args, **kwargs):
        self.guard()
        return self.client("--namespace", self.name, *args, **kwargs)

    def check_api(self):
        versions = json.loads(self.client("version", "-o", "json"))
        node = json.loads(self.client("get", "node", self.node, "-o", "json"))["status"]["nodeInfo"]
        if (versions["clientVersion"]["gitVersion"] != VERSION or versions["serverVersion"]["gitVersion"] != VERSION
                or node["kubeletVersion"] != VERSION or node["operatingSystem"] != "linux"):
            raise RuntimeError(f"Expected kubectl, API server and Linux kubelet {VERSION}")
        api = json.loads(self.client("get", "-n", "kube-system", "pod", "kube-apiserver-" + self.node, "-o", "json"))
        flags = api["spec"]["containers"][0]["command"]
        gates = next((arg.split("=", 1)[1] for arg in flags if arg.startswith("--feature-gates=")), "")
        config = json.loads(self.client("get", "--raw", f"/api/v1/nodes/{self.node}/proxy/configz"))
        discovery = json.loads(self.client("get", "--raw", "/api/v1"))
        if ("DynamicContainers=true" not in gates.split(",")
                or not config["kubeletconfig"]["featureGates"].get("DynamicContainers")
                or not any(r["name"] == "pods/dynamic" for r in discovery["resources"])):
            raise RuntimeError("DynamicContainers must be enabled on the API server and kubelet")
        print(f"kubectl, API server and kubelet {VERSION}; DynamicContainers and pods/dynamic verified", flush=True)

    def load(self, image, alias=None):
        """Use the digest of the exported platform manifest, not a registry index digest."""
        if image not in self.images and not exists("image", image):
            command("podman", "pull", "--platform", "linux/amd64", image, timeout=900)
        source = self.inspect_image(image)
        archive = self.directory / "image.tar"
        command("podman", "save", "--format", "oci-archive", "-o", archive, image, timeout=600)
        digest, config_id = exported_image(archive, source)
        repository = f"localhost/{self.name}/{source['Id'][:12]}"
        reference = repository + "@" + digest
        self.guard()
        ctr = ["podman", "exec", "-i", self.node_id, "ctr", "-n", "k8s.io", "images"]
        with archive.open("rb") as stream:
            command(*ctr, "import", "--local", "--base-name", repository, "--digests", "-",
                    stdin=stream, timeout=600)
        archive.unlink()
        if alias:
            command(*ctr, "tag", reference, alias)
        status = json.loads(command("podman", "exec", self.node_id, "crictl", "inspecti", alias or reference))
        if status["status"]["id"] != config_id:
            raise RuntimeError(f"Image identity changed during import: {image}")
        print(f"Loaded {alias or reference}", flush=True)
        return reference

    def close(self):
        if self.node_id:
            self.guard()
            nodes = command("podman", "ps", "-aq", "--no-trunc", "--filter", "label=io.x-k8s.kind.cluster=" + self.name)
            if nodes != self.node_id:
                raise RuntimeError("Unexpected kind cluster membership; refusing deletion")
            command("kind", "delete", "cluster", "--name", self.name, "--kubeconfig", self.config,
                    env=self.env, timeout=180)
            if exists("container", self.node_id) or any(exists("volume", v) for v in self.volumes):
                raise RuntimeError("Node or node volume still present")
        if self.network_id:
            network = json.loads(command("podman", "network", "inspect", self.name))[0]
            if network["id"] != self.network_id or network["labels"].get("experiment.owner") != self.name:
                raise RuntimeError("Refusing to remove changed network")
            command("podman", "network", "rm", self.network_id)
        for image in self.images:
            self.inspect_image(image)
            command("podman", "image", "rm", "--no-prune", image)


@contextmanager
def disposable_cluster():
    # Retain the private directory if ownership-checked teardown itself fails.
    directory = tempfile.TemporaryDirectory(prefix="dynamic-lab-", delete=False)
    lab = Lab(Path(directory.name))
    try:
        lab.start()
        yield lab
    finally:
        lab.close()
        directory.cleanup()
    print(f"Removed {lab.name} and its temporary files")


class Workspace:
    def __init__(self, lab, created):
        self.lab = lab
        self.name = created["metadata"]["name"]
        self.uid = created["metadata"]["uid"]
        self.volumes = created["spec"]["volumes"]
        self.wait("condition=Ready")
        self.keeper_id = self.statuses(self.pod())["keeper"]["containerID"]
        self.check()

    def pod(self):
        pod = json.loads(self.lab.k("get", "pod", self.name, "-o", "json"))
        if pod["metadata"]["uid"] != self.uid or pod["spec"]["volumes"] != self.volumes:
            raise RuntimeError("Pod UID or declared volumes changed")
        return pod

    @staticmethod
    def statuses(pod):
        return {item["name"]: item for item in pod["status"]["containerStatuses"]}

    def wait(self, condition):
        self.lab.k("wait", "pod/" + self.name, "--for=" + condition, "--timeout=120s", timeout=150)

    def wait_for_termination(self, name):
        self.wait(f'jsonpath={{.status.containerStatuses[?(@.name=="{name}")].state.terminated}}')

    def patch(self, *args):
        self.pod()
        self.lab.k("patch", "pod", self.name, "--subresource=dynamic", "--type=strategic", *args)

    def check(self, worker=None):
        pod = self.pod()
        statuses = self.statuses(pod)
        keeper = statuses["keeper"]
        if (keeper["containerID"] != self.keeper_id or keeper["restartCount"] != 0
                or "running" not in keeper["state"]):
            raise RuntimeError("Keeper stopped or restarted")
        desired = {c["name"] for c in pod["spec"]["containers"]}
        expected = {"keeper", worker} if worker else {"keeper"}
        if desired != expected:
            raise RuntimeError(f"Unexpected containers: {desired}")
        if not worker:
            running = json.loads(command("podman", "exec", self.lab.node_id, "crictl", "ps",
                                         "--label", "io.kubernetes.pod.uid=" + self.uid, "-o", "json"))
            if [c["id"] for c in running["containers"]] != [self.keeper_id.removeprefix("containerd://")]:
                raise RuntimeError("Expected only the original keeper in the container runtime")
        ready = next(c["status"] for c in pod["status"]["conditions"] if c["type"] == "Ready")
        print(f"Pod {self.uid}: {', '.join(sorted(desired))}; Ready={ready}", flush=True)
        return statuses
