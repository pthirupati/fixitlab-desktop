"""The complete corresponding source of shell.wasm, as one archive that the release publishes beside the installers.

It holds the recipe, patches and upstream files of every Alpine package in the image (at the commit and version the
image records), the Linux kernel, BusyBox and the other programs container2wasm compiles in, the GNU C library those
are statically linked with, and the scripts that build it all. Anything that cannot be fetched or does not match fails
the build: a binary without its source must not be shipped. Called by build.py.
"""
import hashlib
import http.client
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARCHIVE = "FixItLab-shell-vm-source.tar"
LICENSES = HERE.parent / "licenses"
TOOLCHAIN = "fixitlab-c2w-toolchain"
# The stages of container2wasm's Dockerfile that link programs statically -> where their C library's source is kept.
# BusyBox, tini and vmtouch are built on Ubuntu; runc is built on Debian (the golang image), with another glibc.
C_LIBRARIES = {"gcc-riscv64-linux-gnu-base": "ubuntu", "runc-riscv64-dev": "debian"}

GITHUB = "https://github.com"
VMTOUCH_COMMIT = "af86e27675843b3c7e4ddfee66ddbaf44eff43c4"
# name -> (URL, text that must appear in container2wasm's Dockerfile, so that a new version cannot be missed)
UPSTREAM = {
    "linux-6.1": (f"{GITHUB}/torvalds/linux/archive/830b3c68c1fb1e9176028d02ef86f3cf76aa2476.tar.gz",
                  "git clone -b v6.1 --depth 1 https://github.com/torvalds/linux"),
    "busybox-1_38_0": (f"{GITHUB}/vda-linux/busybox_mirror/archive/refs/tags/1_38_0.tar.gz",
                       "ARG BUSYBOX_VERSION=1_38_0"),
    "runc-1.3.0": (f"{GITHUB}/opencontainers/runc/archive/refs/tags/v1.3.0.tar.gz", "ARG RUNC_VERSION=v1.3.0"),
    "tini-0.19.0": (f"{GITHUB}/krallin/tini/archive/refs/tags/v0.19.0.tar.gz", "git clone -b v0.19.0"),
    "vmtouch": (f"{GITHUB}/hoytech/vmtouch/archive/{VMTOUCH_COMMIT}.tar.gz", "github.com/hoytech/vmtouch.git"),
    "riscv-pk": (f"{GITHUB}/riscv-software-src/riscv-pk/archive/7e9b671c0415dfd7b562ac934feb9380075d4aa2.tar.gz",
                 "git checkout 7e9b671c0415dfd7b562ac934feb9380075d4aa2"),
    "tinyemu-c2w": (f"{GITHUB}/ktock/tinyemu-c2w/archive/e4e9bd198f9c0505ab4c77a6a9d038059cd1474a.tar.gz",
                    "ARG TINYEMU_REPO_VERSION=e4e9bd198f9c0505ab4c77a6a9d038059cd1474a"),
    "container2wasm-0.8.5": (f"{GITHUB}/container2wasm/container2wasm/archive/refs/tags/v0.8.5.tar.gz",
                             "ARG SOURCE_REPO_VERSION=v0.8.5"),
}


def run(*argv, **kwargs):
    return subprocess.run(argv, check=True, **kwargs)


def fetch(url: str) -> bytes:
    for attempt in range(1, 9):
        try:
            with urllib.request.urlopen(url, timeout=600) as response:
                return response.read()
        except (OSError, http.client.HTTPException) as error:  # the latter: a download that broke off
            if attempt == 8:
                raise
            limited = getattr(error, "code", None) == 429  # GitHub asks for minutes, not seconds
            print(f"retrying {url}: {error}", flush=True)
            time.sleep((120 if limited else 15) * attempt)


def pinned_dockerfile(text: str) -> str:
    """container2wasm's Dockerfile with its one unpinned source pinned; checked against the list of sources above."""
    for name, (_, expected) in UPSTREAM.items():
        if expected not in text:
            raise SystemExit(f"container2wasm's Dockerfile no longer builds {name} as recorded in sources.py")
    before = 'cd vmtouch && \\\n    CC="riscv64-linux-gnu-gcc -static"'
    if text.count(before) != 1:
        raise SystemExit("cannot pin vmtouch in container2wasm's Dockerfile")
    return text.replace(before, f'cd vmtouch && \\\n    git checkout {VMTOUCH_COMMIT} && \\\n'
                                '    CC="riscv64-linux-gnu-gcc -static"')


def installed_origins(image: str) -> list[tuple[str, str, str]]:
    """(origin, version, aports commit) of every package in the image, read from apk's own database."""
    database = run("docker", "run", "--rm", "--platform=linux/riscv64", image, "cat", "/lib/apk/db/installed",
                   capture_output=True, text=True, encoding="utf-8").stdout
    found = set()
    for block in database.split("\n\n"):
        fields = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
        if "P" in fields:
            found.add((fields["o"], fields["V"], fields["c"].removesuffix("-dirty")))
    if not found:
        raise SystemExit("the image lists no packages")
    return sorted(found)


def alpine(image: str, base: str, work: Path, out: Path) -> None:
    (work / "origins").write_text("".join(f"{o} {v} {c}\n" for o, v, c in installed_origins(image)),
                                  encoding="utf-8", newline="\n")
    shutil.copy(HERE / "alpine-sources.sh", work / "alpine-sources.sh")
    out.mkdir()
    owner = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else "0:0"
    run("docker", "run", "--rm", "-v", f"{work}:/in:ro", "-v", f"{out}:/out", base,
        "sh", "/in/alpine-sources.sh", owner)


def glibc(dockerfile_dir: Path, out: Path) -> None:
    """The C libraries of the cross compilers: BusyBox, runc, tini and vmtouch carry a static copy of one.

    Each toolchain stage comes from the build cache that just compiled them, so its version is the one linked in.
    """
    out.mkdir()
    for stage, distribution in C_LIBRARIES.items():
        image = f"{TOOLCHAIN}-{distribution}"
        run("docker", "buildx", "build", "--load", "--target", stage, "-t", image, str(dockerfile_dir))
        told = run("docker", "run", "--rm", image, "dpkg-query", "-W", "-f", "${Version}\n${Built-Using}",
                   "libc6-dev-riscv64-cross", capture_output=True, text=True).stdout
        package, _, built_using = told.partition("\n")
        match = re.search(r"\bglibc \(= ([^)]+)\)", built_using)
        version = match.group(1) if match else re.sub(r"cross[0-9.]*$", "", package.strip())
        version = version.split(":")[-1]
        base = f"https://launchpad.net/{distribution}/+archive/primary/+sourcefiles/glibc/{version}"
        description = fetch(f"{base}/glibc_{version}.dsc")
        (out / f"glibc_{version}.dsc").write_bytes(description)
        files = re.findall(r"^ ([0-9a-f]{64}) \d+ (\S+)$", description.decode("utf-8", "replace"), re.MULTILINE)
        if not files:
            raise SystemExit(f"no files listed for glibc {version}")
        for digest, name in files:
            data = fetch(f"{base}/{name}")
            if Path(name).name != name or hashlib.sha256(data).hexdigest() != digest:
                raise SystemExit(f"glibc source {name} does not match its description")
            (out / name).write_bytes(data)


def collect(image: str, base: str, dockerfile: str, packages: str, target: Path) -> Path:
    """Write target/FixItLab-shell-vm-source.tar for the image that was just compiled with `dockerfile`."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work, tree = Path(tmp) / "work", Path(tmp) / "source"
        for folder in (work, tree / "upstream", tree / "build"):
            folder.mkdir(parents=True)
        alpine(image, base, work, tree / "alpine")
        for name, (url, _) in UPSTREAM.items():
            print(f"source of {name}", flush=True)
            (tree / "upstream" / f"{name}.tar.gz").write_bytes(fetch(url))
        (work / "Dockerfile").write_text(dockerfile, encoding="utf-8", newline="\n")
        glibc(work, tree / "glibc")
        for name in ("Dockerfile", "packages.lock", "build.py", "sources.py", "alpine-sources.sh"):
            shutil.copy(HERE / name, tree / "build" / name)
        (tree / "build" / "container2wasm.Dockerfile").write_text(dockerfile, encoding="utf-8", newline="\n")
        shutil.copytree(LICENSES, tree / "licenses")
        (tree / "shell-packages.txt").write_text(packages, encoding="utf-8", newline="\n")
        (tree / "README.txt").write_text(
            "Complete corresponding source of shell.wasm, shipped with FixItLab Desktop for Windows and Linux.\n\n"
            "alpine/    each Alpine package: its recipe and patches (aport/) and upstream files (distfiles/)\n"
            "upstream/  Linux kernel, BusyBox, runc, tini, vmtouch, riscv-pk, TinyEMU, container2wasm (with the\n"
            "           kernel configuration under config/tinyemu/)\n"
            "glibc/     the GNU C library statically linked into BusyBox, tini and vmtouch (Ubuntu) and runc (Debian)\n"
            "build/     the scripts that build shell.wasm: python build/build.py (needs Docker), with the files of\n"
            "           build/ in packaging/shell-vm/ and licenses/ in packaging/licenses/\n"
            "licenses/  licence texts\n", encoding="utf-8", newline="\n")
        target.mkdir(parents=True, exist_ok=True)
        with tarfile.open(target / ARCHIVE, "w") as tar:  # the contents are compressed already
            tar.add(tree, arcname="FixItLab-shell-vm-source")
    return target / ARCHIVE
