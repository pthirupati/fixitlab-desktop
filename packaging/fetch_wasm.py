"""Fetch the WebAssembly interpreters that run learner code where the OS cannot confine it.

    python packaging/fetch_wasm.py [target-folder]     (default: build/wasm)

Each download is pinned to one release and checked against its SHA-256, so a build either contains exactly these bytes
or fails. The files are never committed to git. The shell machine (shell.wasm) is built, not downloaded: see
packaging/shell-vm/build.py. Standard library only: packaging/backend.spec imports this too.
"""
import hashlib
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# CPython 3.12.0 for WASI with sqlite3 and zlib, from VMware's WebAssembly Language Runtimes (see THIRD_PARTY_NOTICES.md).
PYTHON = ("https://github.com/vmware-labs/webassembly-language-runtimes/releases/download/"
          "python%2F3.12.0%2B20231211-040d5a6/python-3.12.0-wasi-sdk-20.0.tar.gz",
          "6c1cddbb69ae09e87eee2906bdc70539bff5f2969818a6f8457d4e6a6eb67d4d")
# QuickJS-ng (MIT) for WASI.
QUICKJS = ("https://github.com/quickjs-ng/quickjs/releases/download/v0.19.0/qjs-wasi.wasm",
           "bfc10fe54bea5428cc25c90284eefa06e91f48ec57c4c5c2407f838da61d4f22")
# CPython's licence (PSF), which the WASI build does not carry.
PYTHON_LICENSE = ("https://raw.githubusercontent.com/python/cpython/v3.12.0/LICENSE",
                  "3b2f81fe21d181c499c59a256c8e1968455d6689d269aa85373bfb6af41da3bf")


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
    downloads = target.parent / "wasm-downloads"
    archive = downloads / "python-wasi.tar.gz"
    _download(PYTHON, archive)
    _download(QUICKJS, target / "qjs.wasm")
    _download(PYTHON_LICENSE, target / "LICENSE-CPython.txt")
    with tempfile.TemporaryDirectory(dir=downloads) as unpacked:
        with tarfile.open(archive) as tar:
            tar.extractall(unpacked, filter="data")
        shutil.copyfile(Path(unpacked, "bin", "python-3.12.0.wasm"), target / "python.wasm")
        shutil.rmtree(target / "pylib", ignore_errors=True)
        shutil.copytree(Path(unpacked, "usr", "local", "lib"), target / "pylib")
    return target


if __name__ == "__main__":
    print(fetch(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "wasm"))
