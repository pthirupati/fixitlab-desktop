#!/usr/bin/env python3
"""Write backend/apps/itsm/lab_changes.json from recorded lab runs.

    python tools/verify_labs.py --all --record-changes
    python tools/build_change_steps.py [--merge] build/labverify/results.json [more results.json ...]

The table lists the scored labs whose own solution does something that needs an approved change. Their solution text,
hints and walkthrough then carry the change step (apps/itsm/lab_steps.py). Regenerate it when lab solutions change.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

TABLE = Path(__file__).resolve().parent.parent / "backend" / "apps" / "itsm" / "lab_changes.json"


def main(paths: list[str]) -> int:
    merge = "--merge" in paths  # keep what the table already has: for a run of a few labs
    paths = [p for p in paths if p != "--merge"]
    if not paths:
        print(__doc__)
        return 2
    table: dict[str, set] = {}
    if merge:
        table = {k: set(v) for k, v in json.loads(TABLE.read_text(encoding="utf-8")).items()}
    for path in paths:
        for row in json.loads(Path(path).read_text(encoding="utf-8")):
            if row.get("changes"):
                table.setdefault(row["slug"], set()).update(row["changes"])
    TABLE.write_text(json.dumps({k: sorted(v) for k, v in sorted(table.items())}, indent=0) + "\n", encoding="utf-8")
    print(f"{len(table)} labs need a change step -> {TABLE}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
