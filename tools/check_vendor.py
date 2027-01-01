#!/usr/bin/env python3
"""Check the third-party files committed under site/vendor/ against site/vendor/vendor.json.

    python3 tools/check_vendor.py            # the committed files are the recorded ones
    python3 tools/check_vendor.py --upstream # also: they are the npm releases, with no known advisory (needs npm)

To update one, copy the file from `npm pack <package>@<version>` and record its version and SHA-256.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

VENDOR = Path(__file__).resolve().parents[1] / "site" / "vendor"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def upstream(entry: dict, work: Path) -> str:
    """What is wrong with this release upstream, or ""."""
    spec = f"{entry['package']}@{entry['version']}"
    name = subprocess.run(["npm", "pack", spec, "--silent"], cwd=work, check=True,  # noqa: S603,S607
                          capture_output=True, text=True).stdout.strip().splitlines()[-1]
    with tarfile.open(work / name) as tar:
        if sha256(tar.extractfile(f"package/{entry['path']}").read()) != entry["sha256"]:
            return f"not the file that {spec} publishes"
    project = work / entry["package"]
    project.mkdir()
    (project / "package.json").write_text(json.dumps({"name": "vendor-check", "version": "0.0.0",
                                                      "dependencies": {entry["package"]: entry["version"]}}))
    subprocess.run(["npm", "install", "--package-lock-only", "--silent"], cwd=project, check=True)  # noqa: S603,S607
    audit = subprocess.run(["npm", "audit", "--audit-level=moderate"], cwd=project,  # noqa: S603,S607
                           capture_output=True, text=True)
    return "" if audit.returncode == 0 else f"npm audit:\n{audit.stdout}{audit.stderr}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--upstream", action="store_true")
    a = ap.parse_args(argv)
    recorded = json.loads((VENDOR / "vendor.json").read_text())
    unlisted = sorted(p.name for p in VENDOR.glob("*.js") if p.name not in recorded)
    problems = [f"{name}: not listed in vendor.json" for name in unlisted]
    for name, entry in recorded.items():
        if sha256((VENDOR / name).read_bytes()) != entry["sha256"]:
            problems.append(f"{name}: differs from the SHA-256 in vendor.json")
        elif a.upstream:
            with tempfile.TemporaryDirectory() as tmp:
                wrong = upstream(entry, Path(tmp))
            if wrong:
                problems.append(f"{name}: {wrong}")
    for line in problems:
        print(line)
    print(f"{len(recorded)} vendored file(s) checked, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
