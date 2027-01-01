"""The standalone Ollama server this app installs into its own data folder.

Ollama's desktop application opens a window that asks people to sign in. The server builds published with each
Ollama release (MIT licence) have no window and no account: they are only ever run as ``ollama serve`` on
loopback, with the cloud features switched off. Each build is pinned here by size and SHA-256, so nothing else
is ever unpacked or run, and an interrupted download continues from the same file after a restart. To take a
newer Ollama, change VERSION and BUILDS together from the release's sha256sum.txt.
"""
from __future__ import annotations

import errno
import hashlib
import http.client
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from . import resume
from .jobs import Job
from .self_update import _clean_env

logger = logging.getLogger(__name__)

VERSION = "0.40.26"
_RELEASE = "https://github.com/ollama/ollama/releases/download"


@dataclass(frozen=True)
class Build:
    asset: str
    size: int      # bytes to download
    sha256: str
    unpacked: int  # bytes on disk once unpacked (measured, rounded up)
    without_cuda: int = 0  # the same when NVIDIA's libraries are left out; 0 = the build has none

    @property
    def url(self) -> str:
        return f"{_RELEASE}/v{VERSION}/{self.asset}"


_MAC = Build("ollama-darwin.tgz", 199141603,
             "9398294c675959cbe0e01aa87682dc01efd36a38d307eaa7ce1ba4bae040ab3c", 700_000_000)
BUILDS = {
    ("darwin", "arm64"): _MAC,
    ("darwin", "amd64"): _MAC,
    ("win32", "amd64"): Build("ollama-windows-amd64.zip", 1812044673,
                              "29af00634c3e9122d0c48bc4973b96b5a1fd62ce359b0a25043c36c522bfc891", 2_600_000_000,
                              400_000_000),
    ("win32", "arm64"): Build("ollama-windows-arm64.zip", 467698014,
                              "fe1fd4d173883f2f4cc2dee2b33df05412afdc7ca4635690a3048aaa67687984", 1_500_000_000),
    ("linux", "amd64"): Build("ollama-linux-amd64.tar.zst", 1757318934,
                              "af4d3fd9162092b20626fcf1c28903d45fffe4b32a58a10343121467122a802d", 2_900_000_000,
                              300_000_000),
    ("linux", "arm64"): Build("ollama-linux-arm64.tar.zst", 1822722683,
                              "9be76f2e6c315b9d60b4a4bdcf6620e91bb742ab238f0daffb71a4c8e110aaaa", 4_000_000_000,
                              500_000_000),
}

# Who must have signed what is run: Ollama's Apple Developer team, and the Windows certificate's organisation.
# Linux binaries carry no signature; there the pinned checksum is the whole check.
MAC_TEAM_ID = "3MU9H2V9Y9"
WINDOWS_PUBLISHER = "Ollama Inc."
_MAC_REQUIREMENT = f'-R=anchor apple generic and certificate leaf[subject.OU] = "{MAC_TEAM_ID}"'
_MARKER = "fixitlab.json"  # written last: a folder without it is a half-unpacked one
# Hosts a download (and each redirect hop) may touch. HTTPS only.
_ALLOWED_HOST_SUFFIXES = ("github.com", "githubusercontent.com")


def arch() -> str:
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return "arm64"
    return "amd64" if machine in ("x86_64", "amd64") else machine


def unsupported() -> str:
    """Why no server can be installed here ("" when one can)."""
    if sys.platform == "darwin":
        major = platform.mac_ver()[0].split(".")[0]
        if major.isdigit() and int(major) < 14:
            return "Ollama needs macOS 14 or newer"
    return "" if build() else "Ollama publishes no server for this computer"


def build() -> Build | None:
    """The build published for this kind of computer, or None."""
    return BUILDS.get(("linux" if sys.platform.startswith("linux") else sys.platform, arch()))


def has_nvidia() -> bool:
    if shutil.which("nvidia-smi"):
        return True
    if sys.platform == "win32":
        return Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvcuda.dll").is_file()
    return Path("/proc/driver/nvidia/version").exists()


def disk_needed() -> int:
    """Bytes the unpacked server takes on this computer."""
    wanted = build()
    if wanted is None:
        return 0
    return wanted.without_cuda if wanted.without_cuda and not has_nvidia() else wanted.unpacked


def _skipped(name: str, cuda: bool) -> bool:
    """NVIDIA's libraries are about nine tenths of the unpacked size and do nothing without an NVIDIA card."""
    return not cuda and "lib/ollama/cuda_" in name.replace("\\", "/")


def root() -> Path:
    return Path(settings.DATA_DIR) / "ollama"


def part_path() -> Path | None:
    """Where the download is kept until it is unpacked (listed as an unfinished download in Disk space)."""
    from . import updater  # updater imports this package's other modules

    wanted = build()
    return updater.downloads_dir() / f"Ollama.{wanted.sha256[:12]}.part" if wanted else None


def _executable(folder: Path) -> Path | None:
    names = ("ollama.exe",) if sys.platform == "win32" else ("ollama", "bin/ollama")
    return next((folder / n for n in names if (folder / n).is_file()), None)


def installed() -> dict[str, Path]:
    """``{version: folder}`` of the complete installs in the data folder."""
    try:
        folders = [p for p in root().iterdir() if not p.name.startswith(".") and (p / _MARKER).is_file()]
    except OSError:
        return {}
    return {p.name: p for p in folders if _executable(p)}


def binary() -> str | None:
    """The server this app installed: the pinned version, else an older one still here."""
    have = installed()
    folder = have.get(VERSION) or next((have[v] for v in sorted(have, reverse=True)), None)
    return str(_executable(folder)) if folder else None


def current() -> bool:
    return VERSION in installed()


def remaining_bytes() -> int:
    """What is still to be downloaded."""
    wanted, part = build(), part_path()
    if not wanted or current():
        return 0
    have = part.stat().st_size if part.is_file() else 0
    return max(0, wanted.size - have)


def size_on_disk() -> int:
    try:
        return sum(p.lstat().st_size for p in root().rglob("*") if p.is_file())
    except OSError:
        return 0


def remove() -> None:
    if root().is_dir() and not root().is_symlink():
        shutil.rmtree(root())


# --------------------------------------------------------------------------- #
# Download
# --------------------------------------------------------------------------- #
def _check_url(url: str, hosts: tuple = _ALLOWED_HOST_SUFFIXES) -> None:
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS") and host in ("127.0.0.1", "localhost"):
        return
    if p.scheme != "https":
        raise ValueError("Downloads must use HTTPS")
    if not any(host == s or host.endswith("." + s) for s in hosts):
        raise ValueError(f"Download host not allowed: {host}")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts: tuple = _ALLOWED_HOST_SUFFIXES):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(wanted, part: Path, job: Job, progress, hosts: tuple = _ALLOWED_HOST_SUFFIXES,
             publisher: str = "Ollama") -> None:
    """Complete ``part`` and check it. What has arrived is kept if the connection drops, the app closes or the
    learner cancels, and the next attempt continues from there."""
    url = wanted.url
    _check_url(url, hosts)
    job.checkpoint()
    if part.is_file() and part.stat().st_size == wanted.size:
        digest = _sha256(part)  # fetched earlier, not yet unpacked
    else:
        opener = urllib.request.build_opener(_SafeRedirect(hosts))

        def on_progress(got: int, _total: int) -> None:
            job.checkpoint()
            progress(got, wanted.size)

        try:
            digest, _size = resume.fetch(lambda req, timeout: opener.open(req, timeout=timeout), url, part,
                                         wanted.size, on_progress)
        except resume.TooLarge as exc:
            part.unlink(missing_ok=True)
            raise RuntimeError("The download is larger than expected; not installing") from exc
        except (resume.Interrupted, http.client.HTTPException, OSError) as exc:
            if getattr(exc, "errno", None) == errno.ENOSPC:
                raise RuntimeError("There is not enough free disk space. Free some space and try again.") from exc
            raise RuntimeError("The download was interrupted. It continues where it stopped when you "
                               "are connected again.") from exc
    if digest != wanted.sha256:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"The download does not match {publisher}'s published checksum; it was deleted")


# --------------------------------------------------------------------------- #
# Unpack and verify
# --------------------------------------------------------------------------- #
def _unpack(archive: Path, asset: str, dest: Path, job: Job) -> None:
    dest.mkdir(parents=True)
    cuda = has_nvidia()
    if asset.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                job.checkpoint()
                name = Path(member.filename.replace("\\", "/"))
                if name.is_absolute() or ".." in name.parts or ":" in member.filename:
                    raise RuntimeError("Unsafe archive")
                if not _skipped(member.filename, cuda):
                    zf.extract(member, dest)
        return

    def keep(member, path):
        job.checkpoint()
        if _skipped(member.name, cuda):
            return None
        return tarfile.data_filter(member, path)  # refuses anything that would land outside ``dest``

    if asset.endswith(".tar.zst"):
        import zstandard  # Linux only (requirements-desktop.txt)

        with open(archive, "rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as stream, \
                tarfile.open(fileobj=stream, mode="r|") as tar:
            tar.extractall(dest, filter=keep)
    else:
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(dest, filter=keep)


def _ps_quote(value) -> str:
    """Inside a single-quoted PowerShell string only ' is special (think C:\\Users\\O'Brien)."""
    import re

    return re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", str(value))


def _signed_by_ollama(output: str) -> bool:
    """``output``: the signature status, then the signing certificate's subject."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if len(lines) < 2 or lines[0] != "Valid":
        return False
    subject = lines[1]
    return any(f"O={name}" in subject for name in (WINDOWS_PUBLISHER, f'"{WINDOWS_PUBLISHER}"'))


def verify_signature(folder: Path) -> None:
    """The programs that will run must carry Ollama's own signature (macOS and Windows)."""
    if sys.platform == "darwin":
        for name in ("ollama", "llama-server"):
            program = folder / name
            if not program.is_file():
                continue
            check = subprocess.run(["/usr/bin/codesign", "--verify", "--strict", _MAC_REQUIREMENT, str(program)],
                                   capture_output=True, text=True, timeout=300, env=_clean_env())  # noqa: S603
            if check.returncode != 0:
                raise RuntimeError("Ollama's signature check failed; not installing")
    elif sys.platform == "win32":
        # Started from PowerShell 7, this variable makes Windows PowerShell load the wrong modules and fail.
        env = {k: v for k, v in _clean_env().items() if k.upper() != "PSMODULEPATH"}
        for program in (folder / "ollama.exe", folder / "lib" / "ollama" / "llama-server.exe"):
            if not program.is_file():
                continue
            sig = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"$s = Get-AuthenticodeSignature -LiteralPath '{_ps_quote(program)}'; "
                 "$s.Status; $s.SignerCertificate.Subject"],
                capture_output=True, text=True, timeout=300, env=env)  # noqa: S603,S607
            if not _signed_by_ollama(sig.stdout):
                logger.warning("Signature of %s: %s %s", program.name, sig.stdout[:500], sig.stderr[:500])
                raise RuntimeError("The download is not signed by Ollama; not installing")


def install(job: Job, progress) -> None:
    """Download, check and unpack the pinned build. ``progress(done_bytes, total_bytes)`` follows the download."""
    wanted, why_not = build(), unsupported()
    if why_not:
        raise RuntimeError(f"{why_not}. Interviews use the built-in engine.")
    if current():
        return
    part = part_path()
    download(wanted, part, job, progress)
    job.update(message="Unpacking and checking the AI server…")
    root().mkdir(parents=True, exist_ok=True)
    staging, final = root() / f".{VERSION}.new", root() / VERSION
    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(final, ignore_errors=True)  # no marker or no program: what a stopped install left
    try:
        _unpack(part, wanted.asset, staging, job)
        verify_signature(staging)
        if _executable(staging) is None:
            raise RuntimeError("The download did not contain the Ollama server")
        (staging / _MARKER).write_text(json.dumps({"version": VERSION, "sha256": wanted.sha256}))
        os.replace(staging, final)
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise RuntimeError("There is not enough free disk space. Free some space and try again.") from exc
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    part.unlink(missing_ok=True)
    for version, folder in installed().items():
        if version != VERSION:
            shutil.rmtree(folder, ignore_errors=True)  # an older server of ours
