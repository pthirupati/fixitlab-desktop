"""Where voice packs live, whether they are complete, and the one-at-a-time downloader."""
from __future__ import annotations

import logging
import os
import shutil
import threading
import urllib.request
from pathlib import Path

from django.conf import settings

from desktop import resume

from .packs import LANGUAGE_PACKS, PACKS

logger = logging.getLogger(__name__)

_lock = threading.Lock()
# The single running download: {"language", "done", "total", "error", "active"}
_state: dict = {"language": "", "done": 0, "total": 0, "error": "", "active": False}


def root() -> Path:
    override = os.environ.get("FIXITLAB_SPEECH_DIR")
    if override:
        return Path(override)
    return Path(getattr(settings, "DATA_DIR", Path.home() / ".fixitlab")) / "speech"


def pack_dir(pack: str) -> Path:
    return root() / PACKS[pack][1]


def installed(pack: str) -> bool:
    """Every file present with its expected size (hashes are checked when written)."""
    folder = pack_dir(pack)
    try:
        return all((folder / rel).stat().st_size == size for rel, _u, size, _h in PACKS[pack][2])
    except OSError:
        return False


def language_ready(language: str) -> bool:
    packs = LANGUAGE_PACKS.get((language or "en")[:2])
    return bool(packs) and all(installed(p) for p in packs)


def pack_size(pack: str) -> int:
    return sum(size for _r, _u, size, _h in PACKS[pack][2])


def _pack_files(pack: str):
    folder = pack_dir(pack)
    for rel, _url, _size, _hash in PACKS[pack][2]:
        target = folder / rel
        yield target
        yield target.with_name(target.name + ".part")


def disk_bytes(pack: str) -> int:
    """Space the pack's files (complete or partial) take now."""
    total = 0
    for path in _pack_files(pack):
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def remove(pack: str) -> None:
    """Delete the pinned files of one pack, and the folders that leaves empty. Nothing else is touched."""
    with _lock:
        if _state["active"]:
            raise RuntimeError("A voice is downloading. Remove voices when it has finished.")
        folder = pack_dir(pack)
        parents = set()
        for path in _pack_files(pack):
            path.unlink(missing_ok=True)
            parents.add(path.parent)
        for parent in sorted(parents | {folder}, key=lambda p: len(p.parts), reverse=True):
            try:
                parent.rmdir()
            except OSError:
                pass  # not empty, or already gone


def status(language: str) -> dict:
    language = (language or "en")[:2]
    packs = LANGUAGE_PACKS.get(language, LANGUAGE_PACKS["en"])
    with _lock:
        state = dict(_state)
    return {
        "language": language,
        "ready": language_ready(language),
        "packs": [{"id": p, "label": PACKS[p][0], "bytes": pack_size(p), "installed": installed(p)} for p in packs],
        "download_bytes": sum(pack_size(p) for p in packs if not installed(p)),
        "download": state,
    }


def _fetch(url: str, target: Path, size: int, digest: str) -> None:
    if not url.startswith("https://"):
        raise ValueError("voice packs are only downloaded over https")
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    counted = 0

    def progress(got, _total):
        nonlocal counted
        with _lock:
            _state["done"] += got - counted
        counted = got

    def open_url(request, timeout):
        return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 - https checked above

    try:
        found, got = resume.fetch(open_url, url, part, size, progress)
        if got < size:  # short without saying so: keep it for the next try
            raise resume.Interrupted(f"{target.name}: {got} of {size} bytes")
        if found != digest:
            raise ValueError(f"{target.name}: checksum mismatch")
        part.replace(target)
    except resume.TooLarge as exc:
        part.unlink(missing_ok=True)
        raise ValueError(f"{target.name}: larger than expected") from exc
    except ValueError:
        part.unlink(missing_ok=True)
        raise


def _run(language: str, wanted: list[str]) -> None:
    try:
        for pack in wanted:
            for rel, url, size, digest in PACKS[pack][2]:
                target = pack_dir(pack) / rel
                if target.is_file() and target.stat().st_size == size:
                    with _lock:
                        _state["done"] += size
                    continue
                _fetch(url, target, size, digest)
    except Exception as exc:  # noqa: BLE001 - reported to the lobby, which offers a retry
        logger.warning("voice pack download failed: %s", exc)
        message = "The download failed. Check your internet connection and try again."
        if isinstance(exc, ValueError):
            message = "A downloaded file did not match its checksum and was discarded. Try again."
        with _lock:
            _state["error"] = message
    finally:
        with _lock:
            _state["active"] = False


def start_download(language: str) -> dict:
    """Start downloading what ``language`` is missing. A download already running is left alone."""
    language = (language or "en")[:2]
    wanted = [p for p in LANGUAGE_PACKS.get(language, []) if not installed(p)]
    total = sum(pack_size(p) for p in wanted)
    with _lock:
        if _state["active"] or not wanted:
            busy = True
        else:
            busy = False
            _state.update(language=language, done=0, total=total, error="", active=True)
    if not busy:
        root().mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(root()).free < total + (200 << 20):
            with _lock:
                _state.update(active=False, error="There is not enough free disk space for this voice.")
        else:
            threading.Thread(target=_run, args=(language, wanted), daemon=True, name="voice-pack").start()
    return status(language)
