"""Build shell.wasm: a small Linux with GNU bash and coreutils, compiled to WebAssembly with container2wasm.

    python packaging/shell-vm/build.py [target-folder] [source-folder]     (default: build/wasm build/shell-src)

Needs Docker with buildx, on any host system. container2wasm and its Dockerfile are pinned and checked against their
SHA-256; the base image is pinned by digest and the packages by version. It takes 10-20 minutes the first time (it
compiles a Linux kernel), so CI caches the result on the hash of this folder. The package versions that went in are
written to shell-packages.txt, and the source of everything that went in to the source folder (sources.py): much of it
is GPL software, and the release publishes that archive beside the installers.
"""
import hashlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import sources  # noqa: E402
from sources import fetch, run  # noqa: E402

VERSION = "v0.8.5"
RELEASES = f"https://github.com/container2wasm/container2wasm/releases/download/{VERSION}"
DOCKERFILE = f"https://raw.githubusercontent.com/container2wasm/container2wasm/{VERSION}/Dockerfile"
DOCKERFILE_SHA256 = "f122e849fcb79d718a73dbef6c6cff6b2b71fd3032c8ea7686dc26c007caa508"
CHECKSUMS = {
    "amd64": "95112619c1d9dd61d2b1000ac5695e935ec05c100f6a854c093e0f3c875908f4",
    "arm64": "9882b1eae9c3513e3e7568ddc753dc0085cd4de9a6dea430afd1ec83e0b55e39",
}
IMAGE, BUILDER = "fixitlab-shell-vm", "fixitlab-c2w"


def checked(url: str, expected: str) -> bytes:
    data = fetch(url)
    got = hashlib.sha256(data).hexdigest()
    if got != expected:
        raise SystemExit(f"checksum mismatch for {url}: expected {expected}, got {got}")
    return data


def build(target: Path, source_target: Path) -> Path:
    arch = run("docker", "version", "--format", "{{.Server.Arch}}", capture_output=True, text=True).stdout.strip()
    if arch not in CHECKSUMS:
        raise SystemExit(f"container2wasm has no release for {arch}")
    base = re.search(r"^FROM .*?(alpine:\S+)$", (HERE / "Dockerfile").read_text(encoding="utf-8"), re.MULTILINE)[1]
    dockerfile = sources.pinned_dockerfile(checked(DOCKERFILE, DOCKERFILE_SHA256).decode("utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        context = work / "context"
        context.mkdir()
        name = f"container2wasm-{VERSION}-linux-{arch}.tar.gz"
        (work / name).write_bytes(checked(f"{RELEASES}/{name}", CHECKSUMS[arch]))
        with tarfile.open(work / name) as tar:
            tar.extract("c2w", context, filter="data")
        (context / "c2w.Dockerfile").write_text(dockerfile, encoding="utf-8", newline="\n")
        (context / "Dockerfile").write_text(
            "FROM docker:29-cli\nRUN apk add --no-cache git\nCOPY c2w /usr/local/bin/c2w\n"
            "COPY c2w.Dockerfile /c2w.Dockerfile\n", encoding="utf-8", newline="\n")
        run("docker", "buildx", "build", "--load", "-t", BUILDER, str(context))
        run("docker", "buildx", "build", "--load", "--platform=linux/riscv64", "-t", IMAGE, str(HERE))
        container = f"{BUILDER}-run"
        subprocess.run(["docker", "rm", "-f", container], capture_output=True)
        run("docker", "run", "--name", container, "-v", "/var/run/docker.sock:/var/run/docker.sock", BUILDER,
            "c2w", "--dockerfile", "/c2w.Dockerfile", "--target-arch=riscv64", "--build-arg", "LINUX_LOGLEVEL=0",
            "--build-arg", "INIT_DEBUG=false", "--build-arg", "VM_MEMORY_SIZE_MB=128", IMAGE, "/shell.wasm")
        run("docker", "cp", f"{container}:/shell.wasm", str(work / "shell.wasm"))
        run("docker", "rm", container)
        listed = run("docker", "run", "--rm", "--platform=linux/riscv64", IMAGE, "apk", "list", "--installed",
                     capture_output=True, text=True).stdout
        packages = "".join(sorted(listed.splitlines(True)))
        # Before shell.wasm is put in place: without its source there is no binary to ship.
        print(sources.collect(IMAGE, base, dockerfile, packages, source_target))
        target.mkdir(parents=True, exist_ok=True)
        (target / "shell-packages.txt").write_text(packages, encoding="utf-8", newline="\n")
        shutil.move(work / "shell.wasm", target / "shell.wasm")
    return target / "shell.wasm"


if __name__ == "__main__":
    given = [Path(a) for a in sys.argv[1:3]]
    print(build(*given, *[ROOT / "build" / "wasm", ROOT / "build" / "shell-src"][len(given):]))
