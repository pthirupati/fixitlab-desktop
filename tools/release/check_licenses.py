#!/usr/bin/env python3
"""Fail when something the app ships has no known licence, or a copyleft one that would bind the app.

    (cd frontend && npm ci) && pip install -r backend/requirements-desktop.txt
    python tools/release/check_licenses.py

Looks at every npm package the interface ships (from frontend/package-lock.json) and every Python package
installed in the running environment. Weak copyleft (LGPL, MPL) is allowed: THIRD_PARTY_NOTICES.md says how.
The GPL software inside shell.wasm is separate and ships with its source (packaging/shell-vm).
"""
from __future__ import annotations

import json
import re
import sys
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from notices import KNOWN, ROOT, python_license  # noqa: E402

PERMISSIVE = re.compile(r"\b(MIT|BSD|Apache|ISC|MPL|Zlib|PSF|Unlicense|0BSD|CC0|Python)", re.I)
STRONG = re.compile(r"(?<![L])\bA?GPL|GNU (Affero )?General Public", re.I)
# Checked by hand, where the package's own metadata says too little: name -> licence.
CHECKED = {
    "khroma": "MIT",  # its `license` file; package.json names none
    "webgl-constants": "MIT",  # its LICENSE and README; package.json names none
}


def problem(license_text: str) -> str:
    """Why a licence expression stops a release, or ""."""
    text = (license_text or "").strip()
    if not text or text.upper() in ("UNKNOWN", "UNLICENSED") or text.upper().startswith("SEE LICEN"):
        return "no licence stated"
    if STRONG.search(text) and "exception" not in text.lower():
        if re.search(r"\bOR\b|/", text) and PERMISSIVE.search(text):
            return ""  # offered under a permissive licence too
        return "strong copyleft"
    return ""


def npm_packages() -> list[tuple[str, str]]:
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    out = []
    for path, entry in lock["packages"].items():
        if not path or entry.get("dev") or entry.get("devOptional") or entry.get("link"):
            continue
        name = path.rsplit("node_modules/", 1)[-1]
        license_text = entry.get("license")
        package = ROOT / "frontend" / path / "package.json"
        if not license_text and package.is_file():
            data = json.loads(package.read_text(encoding="utf-8"))
            found = data.get("license") or data.get("licenses")
            if isinstance(found, list):
                found = " OR ".join(str(x.get("type", "")) for x in found)
            license_text = found.get("type") if isinstance(found, dict) else found
        out.append((name, str(license_text or "")))
    return out


def python_packages() -> list[tuple[str, str]]:
    return [(d.metadata["Name"], python_license(d.metadata)) for d in metadata.distributions()]


def main() -> int:
    problems, count = [], 0
    for kind, packages in (("npm", npm_packages()), ("python", python_packages())):
        for name, license_text in packages:
            count += 1
            license_text = CHECKED.get(name) or KNOWN.get(name) or license_text
            why = problem(license_text)
            if why:
                problems.append(f"{kind} {name}: {why} ({license_text[:80] or 'nothing'})")
    for line in sorted(set(problems)):
        print(line)
    print(f"{count} packages checked, {len(set(problems))} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
