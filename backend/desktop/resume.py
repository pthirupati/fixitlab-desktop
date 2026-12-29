"""Download a file, continuing an interrupted one with an HTTP range request.

The partial file is kept when the connection drops (or the app is closed) and the
next attempt asks only for what is missing. Nothing here decides whether the file
is good: the caller checks the SHA-256 of the whole file, and deletes it if it is
wrong.
"""
from __future__ import annotations

import hashlib
import re
import urllib.error
import urllib.request
from pathlib import Path


class Interrupted(Exception):
    """The connection ended before the file did. The partial file is still there."""


class TooLarge(Exception):
    """The server sent, or announced, more than the file may be."""


def _hash_file(path: Path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest


def fetch(open_url, url: str, part: Path, max_bytes: int, on_progress=None, chunk_size: int = 1024 * 256) -> tuple[str, int]:
    """Complete ``part`` from ``url`` and return ``(sha256 of the whole file, its size)``.

    ``open_url(request, timeout)`` opens the request (it enforces HTTPS and redirects).
    ``on_progress(got, total)`` is called after each chunk and may raise to stop.
    """
    part.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.is_file() else 0
    if have > max_bytes:
        part.unlink()
        have = 0
    headers = {"User-Agent": "FixItLab-Desktop"}
    if have:
        headers["Range"] = f"bytes={have}-"
    try:
        response = open_url(urllib.request.Request(url, headers=headers), 60)
    except urllib.error.HTTPError as exc:
        if have and exc.code == 416:  # nothing after what we have: the checksum says whether it is complete
            return _hash_file(part).hexdigest(), have
        raise
    with response as resp:
        resumed = bool(have) and getattr(resp, "status", 200) == 206 and re.match(
            rf"bytes {have}-", resp.headers.get("Content-Range") or "") is not None
        if have and getattr(resp, "status", 200) == 206 and not resumed:
            part.unlink()
            raise Interrupted("the server sent a different part of the file")
        digest = _hash_file(part) if resumed else hashlib.sha256()
        got = have if resumed else 0
        length = int(resp.headers.get("Content-Length") or 0)
        total = got + length if length else 0
        if total > max_bytes:
            raise TooLarge()
        with open(part, "ab" if resumed else "wb") as out:
            while chunk := resp.read(chunk_size):
                got += len(chunk)
                if got > max_bytes:
                    raise TooLarge()
                digest.update(chunk)
                out.write(chunk)
                if on_progress:
                    on_progress(got, total)
    if total and got < total:  # read() ends quietly when a connection drops
        raise Interrupted(f"{got} of {total} bytes")
    return digest.hexdigest(), got
