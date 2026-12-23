"""Fetch the speech-to-text model that ships inside the desktop app.

    python packaging/fetch_stt_model.py [target-folder]     (default: build/stt-model)

The revision is pinned and every file is checked against its SHA-256, so a build
either contains exactly these bytes or fails. The files are never committed to git.
Standard library only: packaging/backend.spec imports this too.
"""
import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

REPO = "Systran/faster-whisper-base.en"  # MIT, see packaging/THIRD_PARTY_SPEECH.txt
REVISION = "3d3d5dee26484f91867d81cb899cfcf72b96be6c"
FILES = {
    "config.json": "f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb",
    "model.bin": "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef",
    "tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
}
ROOT = Path(__file__).resolve().parent.parent


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        path = target / name
        if path.is_file() and _sha256(path) == digest:
            continue
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"
        print(f"downloading {url}", flush=True)
        part = path.with_name(name + ".part")
        with urllib.request.urlopen(url, timeout=120) as response, part.open("wb") as out:
            shutil.copyfileobj(response, out, 1 << 20)
        got = _sha256(part)
        if got != digest:
            part.unlink()
            raise SystemExit(f"checksum mismatch for {name}: expected {digest}, got {got}")
        part.replace(path)
    shutil.copyfile(ROOT / "packaging" / "THIRD_PARTY_SPEECH.txt", target / "NOTICE.txt")
    return target


if __name__ == "__main__":
    print(fetch(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "stt-model"))
