"""Optional components: downloaded only when the learner asks, never part of the installer.

Each is pinned here by URL, size and SHA-256, comes from its publisher without an account or key, is unpacked into
this app's data folder and is removed from there. Programs the learner installed themselves are never looked for,
used or touched: every path used is inside the data folder. A download continues where it stopped (resume.py).
"""
from __future__ import annotations

import errno
import gzip
import io
import json
import logging
import lzma
import os
import shutil
import sys
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from . import jobs, ollama_server
from .jobs import Job

logger = logging.getLogger(__name__)

# HTTPS only, redirects included (githubusercontent.com serves the emulator's two BIOS files).
HOSTS = ("dl.google.com", "registry.npmjs.org", "repo1.maven.org", "dl-cdn.alpinelinux.org",
         "raw.githubusercontent.com")
_MARKER = "fixitlab.json"  # written last: a folder without it is a half-unpacked one


@dataclass(frozen=True)
class Artifact:
    name: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Component:
    id: str
    name: str
    summary: str
    licence: str
    version: str
    unpacked: int  # bytes on disk once unpacked (rounded up)
    artifacts: dict  # platform key (or "any") -> tuple of Artifact
    no_platform: str = "It is not published for this kind of computer."

    def files(self) -> tuple:
        return self.artifacts.get(platform_key()) or self.artifacts.get("any") or ()

    def bytes(self) -> int:
        return sum(a.size for a in self.files())


def platform_key() -> str:
    system = "linux" if sys.platform.startswith("linux") else sys.platform
    return f"{system}-{ollama_server.arch()}"


def _go(suffix: str, size: int, sha256: str) -> tuple:
    return (Artifact("go", f"https://dl.google.com/go/go{GO_VERSION}.{suffix}", size, sha256),)


def _pg(platform: str, size: int, sha256: str) -> tuple:
    name = f"embedded-postgres-binaries-{platform}"
    return (Artifact("postgres", f"https://repo1.maven.org/maven2/io/zonky/test/postgres/{name}/{PG_VERSION}/"
                                 f"{name}-{PG_VERSION}.jar", size, sha256),)


GO_VERSION = "1.27.5"
TS_VERSION = "5.9.3"
PG_VERSION = "17.12.0"
V86_VERSION = "0.5.553"
ALPINE_VERSION = "3.25.1"
_ALPINE = "https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/x86"
_V86_BIOS = "https://raw.githubusercontent.com/copy/v86/d7a5364d4c760cd9f758a3b5fe6654180f3c1e80/bios"

_PG_ARM64_MAC = _pg("darwin-arm64v8", 62186320, "31fcf0b329fa909e050c1bc615bdb0fd6180add1043c2612f5acd5a086449c0b")
_PG_AMD64_WIN = _pg("windows-amd64", 23884116, "bebadbe868ed53adb1c12033a381e41005915205ea9fedaa2349f5467fa7016b")

COMPONENTS: dict[str, Component] = {c.id: c for c in (
    Component(
        "go", "Go toolchain", "Compile and run Go in the Go playground.", "BSD-3-Clause (go.dev)", GO_VERSION,
        # The toolchain plus the compiled standard library it keeps after the first run.
        600_000_000, {
            "darwin-amd64": _go("darwin-amd64.tar.gz", 71849432,
                                "830cfc7aa9cac957f03908131bee2a0e0e5d5b22f1596e2b5dcdd8740e1ee597"),
            "darwin-arm64": _go("darwin-arm64.tar.gz", 68324942,
                                "fc3e42ad253316ca380b8c79650e5949a2070035240bcba14020400eef19d2b0"),
            "linux-amd64": _go("linux-amd64.tar.gz", 70771336,
                               "174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91"),
            "linux-arm64": _go("linux-arm64.tar.gz", 67208130,
                               "6646f0fca41f88090aef3ebbfc2b93a80b33c329f16f8a140302809eea0ebbdb"),
            "win32-amd64": _go("windows-amd64.zip", 79174232,
                               "d32fac0b088b92c35df5c230fd5e8a71f3b68c5196c5c53dd349cbcb989e1847"),
            "win32-arm64": _go("windows-arm64.zip", 75269911,
                               "b7e41817ec8dac63a69df507c489b0ea4d958e7fd14fd16e2cf3656b14abf2ef"),
        }),
    Component(
        "typescript", "TypeScript compiler", "Real type checking for TypeScript before it runs.",
        "Apache-2.0 (Microsoft)", TS_VERSION, 24_000_000, {
            "any": (Artifact("typescript", f"https://registry.npmjs.org/typescript/-/typescript-{TS_VERSION}.tgz",
                             4377468, "10e108c9cf7d5f2879053dff18515fb405abf2ccef63eaaf017d9c571687a1d3"),),
        }),
    Component(
        "postgres", "PostgreSQL server", "A real PostgreSQL server for the PostgreSQL console.",
        "PostgreSQL Licence (binaries from the embedded-postgres-binaries project)", PG_VERSION, 300_000_000, {
            "darwin-arm64": _PG_ARM64_MAC,
            "darwin-amd64": _pg("darwin-amd64", 62186320,
                                "aa639f96ffc1358a6191364835d93a8739289cee01d95ff1eab54ffe365625a8"),
            "linux-amd64": _pg("linux-amd64", 14966948,
                               "7a8951dc117490f2d4161600836c8b1055306aff86e0a472aad55457651e5cbd"),
            "linux-arm64": _pg("linux-arm64v8", 13919492,
                               "b1b880df7027b711852b6fb64d8ceb4d149e1d02bc5fc7665b6af881c64d0fdc"),
            "win32-amd64": _PG_AMD64_WIN,
            # There is no ARM build for Windows; Windows on ARM runs the x64 one under its own emulation.
            "win32-arm64": _PG_AMD64_WIN,
        }),
    Component(
        "linux", "Real Linux machine",
        "An interactive Alpine Linux in an emulator inside the window: a real kernel and shell, with no network.",
        "v86 BSD-2-Clause; SeaBIOS LGPL; Alpine packages under their own (mostly GPL) licences", ALPINE_VERSION,
        40_000_000, {"any": (
            Artifact("v86", f"https://registry.npmjs.org/v86/-/v86-{V86_VERSION}.tgz", 4230683,
                     "873fe6d6796e46b69533f49a0f494d92f204f554d16ecb5e08cd9c305b3e7655"),
            Artifact("seabios.bin", f"{_V86_BIOS}/seabios.bin", 131072,
                     "abbce549d75a0cfe9c2b920002c03a08ffa4de3a9cb76b8cd7704d29700b489b"),
            Artifact("vgabios.bin", f"{_V86_BIOS}/vgabios.bin", 36352,
                     "0294200cc57bea6bcf6e5592394952561598205d726b70173c2d55c503fdaa30"),
            Artifact("vmlinuz", f"{_ALPINE}/netboot-{ALPINE_VERSION}/vmlinuz-lts", 9335296,
                     "822ae681b4dfb36e586f600013ee490cc0e48b578ff41a18d314d55ef551a024"),
            Artifact("rootfs", f"{_ALPINE}/alpine-minirootfs-{ALPINE_VERSION}-x86.tar.gz", 3564403,
                     "791a9ba30055c227a16aa05a0a21fc8c5c25c148861b0ce238c6082ca892d17e"),
        )}),
)}


def root() -> Path:
    return Path(settings.DATA_DIR) / "components"


def folder(component_id: str) -> Path | None:
    """The complete, current install of a component, or None."""
    component = COMPONENTS[component_id]
    path = root() / component_id / component.version
    return path if (path / _MARKER).is_file() else None


def _tree_size(path: Path) -> int:
    try:
        return sum(p.lstat().st_size for p in path.rglob("*") if p.is_file())
    except OSError:
        return 0


def size_on_disk(component_id: str) -> int:
    return _tree_size(root() / component_id)


def unsupported(component_id: str) -> str:
    """Why this component cannot be used here ("" when it can)."""
    component = COMPONENTS[component_id]
    return "" if component.files() else component.no_platform


def _part(artifact: Artifact) -> Path:
    from . import updater

    return updater.downloads_dir() / f"{artifact.name}.{artifact.sha256[:12]}.part"


def _job_kind(component_id: str) -> str:
    return f"component-{component_id}"


def busy(component_id: str) -> bool:
    job = jobs.latest(_job_kind(component_id))
    return job is not None and job.state == "running"


def status(component_id: str) -> dict:
    component = COMPONENTS[component_id]
    job = jobs.latest(_job_kind(component_id))
    have = sum(_part(a).stat().st_size for a in component.files() if _part(a).is_file())
    return {
        "id": component_id, "name": component.name, "summary": component.summary, "licence": component.licence,
        "version": component.version, "installed": folder(component_id) is not None,
        "download_bytes": component.bytes(), "unpacked_bytes": component.unpacked, "downloaded_bytes": have,
        "disk_bytes": size_on_disk(component_id), "unsupported": unsupported(component_id),
        "job": job.to_dict() if job else None,
    }


def listing() -> list[dict]:
    return [status(c) for c in COMPONENTS]


def remove(component_id: str) -> None:
    if component_id not in COMPONENTS:
        raise ValueError("Unknown download")
    if busy(component_id):
        raise ValueError("It is being downloaded. Cancel the download first.")
    _stop(component_id)
    path = root() / component_id
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    for artifact in COMPONENTS[component_id].files():
        _part(artifact).unlink(missing_ok=True)


def _stop(component_id: str) -> None:
    if component_id == "postgres":
        from . import pg_server

        pg_server.stop()


# --------------------------------------------------------------------------- #
# Install
# --------------------------------------------------------------------------- #
def request_install(component_id: str) -> Job:
    if component_id not in COMPONENTS:
        raise ValueError("Unknown component")
    why = unsupported(component_id)
    if why:
        raise ValueError(why)
    return jobs.start(_job_kind(component_id), install, component_id, tag=component_id)


def install(job: Job, component_id: str) -> None:
    component = COMPONENTS[component_id]
    if folder(component_id):
        return
    files, total = component.files(), component.bytes()
    root().mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root()).free < total + component.unpacked:
        raise RuntimeError("There is not enough free disk space. Free some space and try again.")
    done = 0
    job.update(message=f"Downloading {component.name}…")
    for artifact in files:
        def progress(got, _size, before=done):
            job.update(percent=95 * (before + got) / total)

        ollama_server.download(artifact, _part(artifact), job, progress, hosts=HOSTS, publisher="the publisher")
        done += artifact.size
    job.update(message="Unpacking…")
    home = root() / component_id
    staging, final = home / ".new", home / component.version
    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(final, ignore_errors=True)
    try:
        staging.mkdir(parents=True)
        _UNPACK[component_id]({a.name: _part(a) for a in files}, staging, job)
        (staging / _MARKER).write_text(json.dumps({"version": component.version}))
        os.replace(staging, final)
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise RuntimeError("There is not enough free disk space. Free some space and try again.") from exc
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    for artifact in files:
        _part(artifact).unlink(missing_ok=True)
    for old in home.iterdir():  # an older version of ours
        if old.name not in (component.version, "cache"):
            shutil.rmtree(old, ignore_errors=True)


def _extract_tar(tar: tarfile.TarFile, dest: Path, job: Job) -> None:
    def keep(member, path):
        job.checkpoint()
        return tarfile.data_filter(member, path)  # refuses anything that would land outside ``dest``

    tar.extractall(dest, filter=keep)


def _extract_zip(archive: Path, dest: Path, job: Job) -> None:
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            job.checkpoint()
            name = Path(member.filename.replace("\\", "/"))
            if name.is_absolute() or ".." in name.parts or ":" in member.filename:
                raise RuntimeError("Unsafe archive")
            zf.extract(member, dest)


def _unpack_go(parts: dict, dest: Path, job: Job) -> None:
    if zipfile.is_zipfile(parts["go"]):
        _extract_zip(parts["go"], dest, job)
    else:
        with tarfile.open(parts["go"], "r:gz") as tar:
            _extract_tar(tar, dest, job)


def _unpack_typescript(parts: dict, dest: Path, job: Job) -> None:
    with tarfile.open(parts["typescript"], "r:gz") as tar:
        _extract_tar(tar, dest, job)


def _unpack_postgres(parts: dict, dest: Path, job: Job) -> None:
    with zipfile.ZipFile(parts["postgres"]) as jar:
        inner = next(n for n in jar.namelist() if n.endswith(".txz"))
        with jar.open(inner) as packed, lzma.open(packed) as stream, tarfile.open(fileobj=stream, mode="r|") as tar:
            _extract_tar(tar, dest, job)


def _unpack_linux(parts: dict, dest: Path, job: Job) -> None:
    with tarfile.open(parts["v86"], "r:gz") as tar:
        for member, name in (("package/build/libv86.js", "libv86.js"), ("package/build/v86.wasm", "v86.wasm"),
                             ("package/LICENSE", "LICENSE.v86")):
            (dest / name).write_bytes(tar.extractfile(member).read())
    for name in ("seabios.bin", "vgabios.bin", "vmlinuz"):
        shutil.copyfile(parts[name], dest / name)
    job.checkpoint()
    (dest / "initrd").write_bytes(gzip.compress(initramfs(parts["rootfs"]), 6, mtime=0))


# The emulated machine runs entirely from memory: its first program mounts the system folders and keeps a root shell
# on the serial line, which is what the window's terminal is connected to.
INIT = b"""#!/bin/sh
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev 2>/dev/null
mkdir -p /dev/pts /dev/shm && mount -t devpts devpts /dev/pts
mount -t tmpfs tmpfs /tmp
hostname fixitlab
ifconfig lo 127.0.0.1 up
while :; do
    setsid sh -c 'exec </dev/ttyS0 >/dev/ttyS0 2>&1
        export HOME=/root TERM=xterm USER=root; cd /root
        stty rows 30 cols 100
        printf "\\nAlpine Linux %s, a real kernel in an emulator. Files are gone when you stop it.\\n" "$(cat /etc/alpine-release)"
        exec sh -l'
done
"""


def _cpio_entry(out: io.BytesIO, ino: int, name: str, mode: int, data: bytes = b"", device=(0, 0)) -> None:
    encoded = name.encode() + b"\0"
    fields = (ino, mode, 0, 0, 1, 0, len(data), 0, 0, device[0], device[1], len(encoded), 0)
    out.write(b"070701" + b"".join(b"%08X" % f for f in fields) + encoded)
    out.write(b"\0" * (-out.tell() % 4))
    out.write(data + b"\0" * (-len(data) % 4))


def initramfs(rootfs: Path) -> bytes:
    """The root filesystem archive as the "newc" cpio a Linux kernel starts from, with INIT as its first program."""
    out, ino, seen = io.BytesIO(), 1, set()
    with tarfile.open(rootfs, "r:gz") as tar:
        for member in tar:
            name = member.name.removeprefix("./").strip("/")
            if not name or name == "." or name in seen or name == "init":
                continue
            seen.add(name)
            ino += 1
            if member.isdir():
                _cpio_entry(out, ino, name, 0o040000 | member.mode)
            elif member.issym():
                _cpio_entry(out, ino, name, 0o120777, member.linkname.encode())
            elif member.isfile() or member.islnk():
                _cpio_entry(out, ino, name, 0o100000 | member.mode, tar.extractfile(member).read())
    if "dev" not in seen:
        _cpio_entry(out, ino + 1, "dev", 0o040755)
    _cpio_entry(out, ino + 2, "dev/console", 0o020600, device=(5, 1))
    _cpio_entry(out, ino + 3, "init", 0o100755, INIT)
    _cpio_entry(out, 0, "TRAILER!!!", 0)
    return out.getvalue()


_UNPACK = {"go": _unpack_go, "typescript": _unpack_typescript, "postgres": _unpack_postgres, "linux": _unpack_linux}
# What the window may read from the installed Linux machine.
LINUX_FILES = {"libv86.js": "text/javascript", "v86.wasm": "application/wasm", "seabios.bin": "application/octet-stream",
               "vgabios.bin": "application/octet-stream", "vmlinuz": "application/octet-stream",
               "initrd": "application/octet-stream"}
