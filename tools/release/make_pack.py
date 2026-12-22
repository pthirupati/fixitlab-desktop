#!/usr/bin/env python3
"""Build a scenario/content pack zip and print its manifest entry.

    python tools/release/make_pack.py --id core-scenarios --version 2026.12.3 \
        --title "Core scenarios" --src scenarios --out dist-packs \
        --url https://github.com/pthirupati/fixitlab-desktop/releases/download/packs-2026.12.3/core-scenarios-2026.12.3.zip

`--src` has the same layout as the repo's `scenarios/` folder (one folder per technology).
The zip is deterministic (sorted, fixed timestamps), so rebuilding unchanged content gives the same SHA-256.
Paste the printed JSON into the "packs" list of your manifest source file, then run sign_manifest.py.
"""
import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
VER_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,31}$")
FIXED_TIME = (2020, 1, 1, 0, 0, 0)
SKIP_DIRS = {"__pycache__", ".git", "node_modules"}


def build(src: Path, out_zip: Path) -> int:
    files = sorted(p for p in src.rglob("*") if p.is_file() and not (set(p.relative_to(src).parts) & SKIP_DIRS))
    if not files:
        raise SystemExit(f"No files found under {src}")
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in files:
            info = zipfile.ZipInfo(p.relative_to(src).as_posix(), FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, p.read_bytes())
    return len(files)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--src", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--url", required=True, help="Final public HTTPS URL of the zip")
    ap.add_argument("--notes", default="")
    ap.add_argument("--min-app-version", default="0")
    a = ap.parse_args()
    if not ID_RE.match(a.id) or not VER_RE.match(a.version):
        raise SystemExit("Invalid --id or --version")
    if not a.url.startswith("https://"):
        raise SystemExit("--url must be https://")
    a.out.mkdir(parents=True, exist_ok=True)
    zip_path = a.out / f"{a.id}-{a.version}.zip"
    n = build(a.src, zip_path)
    data = zip_path.read_bytes()
    entry = {"id": a.id, "title": a.title, "version": a.version, "url": a.url,
             "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
             "notes": a.notes, "min_app_version": a.min_app_version}
    print(f"# {n} files -> {zip_path}", file=sys.stderr)
    print(json.dumps(entry, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
