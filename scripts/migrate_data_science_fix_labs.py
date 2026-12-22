#!/usr/bin/env python3
"""Replace the 41 placeholder non-academy data-science labs with real fix-the-bug Python labs.

Targets scenarios under scenarios/data-science that are NOT `academy-*` and either have only
`assert solution() is not None` tests (a constant-returning stub passes them) or are one of the labs this
script already owns (so it can be re-run after the catalog changes). 36 are generic
`data-science-lab-N` titles that name no data-science task ("Harden data-science logging"); 5 are named
`ds-*` labs whose titles describe a real task. See scripts/data_science_fix_catalog.py and
backend/tests/test_data_science_fix_labs.py.

Slugs, categories and difficulty are preserved, so progress and links keep working. Generic titles are
replaced (they carried no learning content); named titles are kept.

Usage:
  python3 scripts/migrate_data_science_fix_labs.py [--dry-run]
"""
from __future__ import annotations

import argparse
import re
import stat
from pathlib import Path

import yaml

from data_science_fix_catalog import NAMED, build
from migrate_academy_data_science_labs import description, hints

ROOT = Path(__file__).resolve().parents[1]
SCEN = ROOT / "scenarios" / "data-science"


def _is_placeholder(data: dict) -> bool:
    spec = data.get("coding_spec") or {}
    tests = [t.get("code", "") for t in (spec.get("visible_tests") or []) + (spec.get("hidden_tests") or [])]
    return bool(tests) and all("is not None" in t for t in tests)


def _generic_number(slug: str) -> int | None:
    m = re.fullmatch(r"data-science-lab-(\d+)", slug)
    return int(m.group(1)) if m else None


def patch_yaml(path: Path, spec: dict, *, keep_title: bool, dry_run: bool) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not keep_title:
        data["title"] = spec["title"]
    data["coding_mode"] = True
    # These were parked `is_active: false` (audit §G1) until they had real content and a grader that
    # checks it. Both now exist and are proven by tests/test_data_science_fix_labs.py, so publish them.
    data["is_active"] = True
    data["simulation_type"] = "python"
    data["scenario_type"] = data.get("scenario_type") or "fix"
    data["coding_spec"] = {
        "language": "python",
        "entrypoint": "solution.py",
        "kind": "fix",
        "instructions": spec["instructions"] + "\nClick Run to try it, then Check Solution to grade.\n",
        "files": [{"path": "solution.py", "content": spec["stub"], "readonly": False}],
        "visible_tests": [{"name": n, "code": c} for n, c in spec["visible"]],
        "hidden_tests": [{"name": n, "code": c} for n, c in spec["hidden"]],
        "timeout": 8,
    }
    shown = dict(spec, title=data["title"])
    data["description"] = description(shown)
    data["objectives"] = [
        "Reproduce the bug with the visible tests (Run)",
        "Fix solution.py so it follows the rules in the instructions",
        "Pass Check Solution (hidden tests cover the edge cases)",
    ]
    data["initial_state"] = spec["symptom"] + " solution.py runs but has a bug; the tests fail until you fix it."
    data["hints"] = hints(spec)
    data["solution_explanation"] = (
        "One correct solution (others pass too — the grader tests behaviour):\n\n" + spec["reference"]
    )
    data["solution"] = {
        "summary": "Fix the function so every visible and hidden test passes.",
        "files_changed": ["solution.py"],
        "commands_run": [],
        "reference_docs": data.get("linked_tutorial") or "data-science",
    }
    data["tasks"] = [{
        "id": "task_1",
        "title": data["title"],
        "description": "Fix solution.py and pass all tests in the Python editor.",
        "background": "This lab is graded by running your code against test cases, not by matching commands.",
        "validation": {
            "type": "script",
            "script": "hidden_tests",
            "error_message": "Hidden tests still failing — re-read the rules and check the edge cases.",
        },
    }]
    data.pop("guided_mode", None)
    env = data.get("environment")
    if isinstance(env, dict):
        env["pre_installed"] = ["python3"]
    if dry_run:
        return
    path.write_text(yaml.dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True, width=100),
                    encoding="utf-8")
    check = path.parent / "check.sh"
    check.write_text("#!/usr/bin/env bash\n# coding_mode lab — graded by hidden_tests via /code-validate/\nexit 0\n",
                     encoding="utf-8")
    check.chmod(check.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    targets = []
    for f in sorted(SCEN.glob("*/scenario.yaml")):
        if f.parent.name.startswith("academy-"):
            continue
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        slug = data["slug"]
        # Owned labs are selected by slug, not by the placeholder test, so the script can be re-run to
        # regenerate them from the catalog after the catalog changes.
        if _is_placeholder(data) or slug in NAMED or _generic_number(slug) is not None:
            targets.append((f, slug))
    generic = sorted((t for t in targets if _generic_number(t[1]) is not None), key=lambda t: _generic_number(t[1]))
    gindex = {slug: i for i, (_, slug) in enumerate(generic)}

    done = 0
    for f, slug in targets:
        if slug in NAMED:
            spec, keep = build(slug), True
        else:
            spec, keep = build(slug, gindex.get(slug)), False
        if not spec:
            print(f"  SKIP {slug}: no catalog entry")
            continue
        patch_yaml(f, spec, keep_title=keep, dry_run=args.dry_run)
        done += 1
    print(f"{'would convert' if args.dry_run else 'converted'} {done} of {len(targets)} placeholder labs "
          f"({len(generic)} generic, {len(targets) - len(generic)} named)")


if __name__ == "__main__":
    main()
