"""Build shell.wasm: a small Linux with GNU bash and coreutils, compiled to WebAssembly with container2wasm.

    python packaging/shell-vm/build.py [target-folder]     (default: build/wasm)

Needs Docker with buildx, on any host system. container2wasm is pinned and checked against its SHA-256; the base image is
pinned by digest. It takes 10-20 minutes the first time (it compiles a Linux kernel), so CI caches the result on the
hash of this folder. The package versions that went in are written to shell-packages.txt: they are GPL software, and
THIRD_PARTY_NOTICES.md tells users where its source is.
"""
import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
VERSION = "v0.8.5"
RELEASES = f"https://github.com/container2wasm/container2wasm/releases/download/{VERSION}"
CHECKSUMS = {
    "amd64": "95112619c1d9dd61d2b1000ac5695e935ec05c100f6a854c093e0f3c875908f4",
    "arm64": "9882b1eae9c3513e3e7568ddc753dc0085cd4de9a6dea430afd1ec83e0b55e39",
}
IMAGE, BUILDER = "fixitlab-shell-vm", "fixitlab-c2w"


def run(*argv, **kwargs):
    return subprocess.run(argv, check=True, **kwargs)


def build(target: Path) -> Path:
    arch = run("docker", "version", "--format", "{{.Server.Arch}}", capture_output=True, text=True).stdout.strip()
    if arch not in CHECKSUMS:
        raise SystemExit(f"container2wasm has no release for {arch}")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        name = f"container2wasm-{VERSION}-linux-{arch}.tar.gz"
        with urllib.request.urlopen(f"{RELEASES}/{name}", timeout=300) as response:
            data = response.read()
        got = hashlib.sha256(data).hexdigest()
        if got != CHECKSUMS[arch]:
            raise SystemExit(f"checksum mismatch for {name}: expected {CHECKSUMS[arch]}, got {got}")
        (work / name).write_bytes(data)
        with tarfile.open(work / name) as tar:
            tar.extract("c2w", work / "context", filter="data")
        (work / "context" / "Dockerfile").write_text(
            "FROM docker:29-cli\nRUN apk add --no-cache git\nCOPY c2w /usr/local/bin/c2w\n", encoding="utf-8")
        run("docker", "buildx", "build", "--load", "-t", BUILDER, str(work / "context"))
        run("docker", "buildx", "build", "--load", "--platform=linux/riscv64", "-t", IMAGE, str(HERE))
        container = f"{BUILDER}-run"
        subprocess.run(["docker", "rm", "-f", container], capture_output=True)
        run("docker", "run", "--name", container, "-v", "/var/run/docker.sock:/var/run/docker.sock", BUILDER,
            "c2w", "--target-arch=riscv64", "--build-arg", "LINUX_LOGLEVEL=0", "--build-arg", "INIT_DEBUG=false",
            "--build-arg", "VM_MEMORY_SIZE_MB=128", IMAGE, "/shell.wasm")
        target.mkdir(parents=True, exist_ok=True)
        run("docker", "cp", f"{container}:/shell.wasm", str(work / "shell.wasm"))
        run("docker", "rm", container)
        packages = run("docker", "run", "--rm", "--platform=linux/riscv64", IMAGE, "apk", "list", "--installed",
                       capture_output=True, text=True).stdout
        (target / "shell-packages.txt").write_text("".join(sorted(packages.splitlines(True))), encoding="utf-8")
        shutil.move(work / "shell.wasm", target / "shell.wasm")
    return target / "shell.wasm"


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "wasm"))
