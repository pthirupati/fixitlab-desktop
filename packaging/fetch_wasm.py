"""Fetch the WebAssembly interpreters that run learner code where the OS cannot confine it.

    python packaging/fetch_wasm.py [target-folder]     (default: build/wasm)

Each download is pinned to one release and checked against its SHA-256, so a build either contains exactly these bytes
or fails. The files are never committed to git. Python and the shell machine are built, not downloaded: see
packaging/python-wasi/build.sh and packaging/shell-vm/build.py.
Standard library only: packaging/backend.spec imports this too.
"""
import hashlib
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# QuickJS-ng (MIT) for WASI.
QUICKJS = ("https://github.com/quickjs-ng/quickjs/releases/download/v0.19.0/qjs-wasi.wasm",
           "bfc10fe54bea5428cc25c90284eefa06e91f48ec57c4c5c2407f838da61d4f22")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _download(source: tuple[str, str], path: Path) -> None:
    url, digest = source
    if path.is_file() and _sha256(path) == digest:
        return
    print(f"downloading {url}", flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    # The hosts answer 429 or 503 now and then; a build should not fail for that. The checksum below still decides.
    for attempt in range(1, 6):
        try:
            with urllib.request.urlopen(url, timeout=300) as response, part.open("wb") as out:
                shutil.copyfileobj(response, out, 1 << 20)
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            code = getattr(exc, "code", None)
            if attempt == 5 or (code is not None and code < 500 and code != 429):
                raise
            print(f"download failed ({exc}), trying again", flush=True)
            time.sleep(15 * attempt)
    got = _sha256(part)
    if got != digest:
        part.unlink()
        raise SystemExit(f"checksum mismatch for {url}: expected {digest}, got {got}")
    part.replace(path)


def fetch(target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    _download(QUICKJS, target / "qjs.wasm")
    return target


if __name__ == "__main__":
    print(fetch(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "wasm"))
