"""Download only official, checksum-verified Kubernetes release executables."""
import concurrent.futures
import datetime
import hashlib
import json
import pathlib
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
VERSION = "v1.38.0"
FILES = [
    ("linux/amd64", name)
    for name in ("kubelet", "kubeadm", "kubectl")
] + [("windows/amd64", "kubectl.exe")]


def fetch(item, binaries=ROOT / "local" / "binaries"):
    platform, name = item
    directory = binaries / platform
    directory.mkdir(parents=True, exist_ok=True)
    url = f"https://dl.k8s.io/release/{VERSION}/bin/{platform}/{name}"
    expected = urllib.request.urlopen(url + ".sha256", timeout=60).read().decode().strip()
    destination = directory / name
    with urllib.request.urlopen(url, timeout=180) as source, destination.open("wb") as target:
        while chunk := source.read(1024 * 1024):
            target.write(chunk)
    actual = hashlib.sha256(destination.read_bytes()).hexdigest()
    if actual != expected:
        raise ValueError(f"Checksum mismatch: {name}")
    return {
        "url": url,
        "checksum_url": url + ".sha256",
        "sha256": actual,
        "bytes": destination.stat().st_size,
        "retrieved_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


if __name__ == "__main__":
    records = list(concurrent.futures.ThreadPoolExecutor(max_workers=4).map(fetch, FILES))
    (ROOT / "evidence" / "runtime-downloads.json").write_text(
        json.dumps(records, indent=2), encoding="utf-8"
    )
    print(json.dumps(records, indent=2))
