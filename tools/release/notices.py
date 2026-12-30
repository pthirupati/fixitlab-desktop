#!/usr/bin/env python3
"""Rewrite the dependency tables of THIRD_PARTY_NOTICES.md from what is installed.

    (cd frontend && npm ci) && pip install -r backend/requirements-desktop.txt
    python tools/release/notices.py
"""
import json
import re
from datetime import date
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTICES = ROOT / "THIRD_PARTY_NOTICES.md"
# Where a package's own metadata says nothing usable, checked against its repository.
KNOWN = {"@react-three/rapier": "MIT", "django-ratelimit": "Apache-2.0", "python-dateutil": "Apache-2.0 OR BSD-3-Clause"}


def npm_rows() -> list[tuple[str, str, str]]:
    package = json.loads((ROOT / "frontend" / "package.json").read_text())
    rows = []
    # What goes into the app; build and test tools are not distributed, except Pyodide and MediaPipe,
    # whose files are copied into it (frontend/scripts/vendor-assets.mjs).
    names = [*package["dependencies"], "@mediapipe/selfie_segmentation", "pyodide"]
    for name in sorted(names):
        meta = json.loads((ROOT / "frontend" / "node_modules" / name / "package.json").read_text())
        rows.append((name, meta["version"], KNOWN.get(name) or str(meta.get("license") or "UNKNOWN")))
    return rows


def requirement_names() -> list[str]:
    names = []
    for file in ("requirements.txt", "requirements-desktop.txt"):
        for line in (ROOT / "backend" / file).read_text().splitlines():
            match = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)", line)
            if match and match.group(1).lower() not in [n.lower() for n in names]:
                names.append(match.group(1))
    return sorted(names, key=str.lower)


def python_license(meta) -> str:
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    text = (meta.get("License") or "").strip()
    if text and "\n" not in text and len(text) <= 60:
        return text
    found = [c.rsplit("::", 1)[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    return " / ".join(found) or "UNKNOWN"


def pip_rows() -> list[tuple[str, str, str]]:
    rows = []
    for name in requirement_names():
        try:
            meta = metadata.metadata(name)
        except metadata.PackageNotFoundError:
            continue  # a requirement for another system
        rows.append((name, meta["Version"], KNOWN.get(name) or python_license(meta)))
    return rows


def table(rows) -> str:
    return "| Package | Version | License |\n|---|---|---|\n" + "".join(f"| `{n}` | {v} | {l} |\n" for n, v, l in rows)


def replace_section(text: str, heading: str, body: str) -> str:
    start = text.index(f"\n## {heading}")
    end = text.index("\n## ", start + 1)
    return f"{text[:start]}\n## {heading}\n\n{body}{text[end:]}"


def main() -> None:
    text = NOTICES.read_text(encoding="utf-8")
    text = re.sub(r"Generated from installed package metadata on [0-9-]+\.",
                  f"Generated from installed package metadata on {date.today().isoformat()}.", text)
    text = replace_section(text, "Frontend (npm direct dependencies)", table(npm_rows()))
    text = replace_section(text, "Backend (pip direct dependencies)", table(pip_rows()))
    NOTICES.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
