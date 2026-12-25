#!/usr/bin/env python3
"""Convert academy SQLite labs from placeholder systemd drills to real SQL labs.

The 100 `academy-sqlite-*` scenarios with simulation_type `database` were generated
from a template that graded `systemctl is-active postgresql` — unrelated to SQLite and
unsolvable by the learner's actual work. Each is rewritten as a coding_mode lab graded by
the `sql` runtime against real stdlib sqlite3 (see scripts/sqlite_academy_catalog.py and
backend/tests/test_sqlite_academy_labs.py, which proves every starter fails and every
reference solution passes).

Slugs are preserved, so progress, links and tutorials keep working.

Usage:
  python3 scripts/migrate_academy_sqlite_labs.py [--dry-run]
"""
from __future__ import annotations

import argparse
import re
import stat
from pathlib import Path

import yaml

from sqlite_academy_catalog import TOPICS, catalog

ROOT = Path(__file__).resolve().parents[1]
SCEN = ROOT / "scenarios" / "sqlite"

SLUG_RE = re.compile(
    r"^academy-sqlite-(\d{3})-(learn|build|operate|troubleshoot|production|security|"
    r"automation|observability|backup|integration)-(.+)$"
)


def parse_slug(slug: str) -> tuple[str, int] | None:
    """-> (topic, cycle). Topic is e.g. 'build-indexes'; cycle is 1 when unsuffixed."""
    m = SLUG_RE.match(slug)
    if not m:
        return None
    kind, rest = m.group(2), m.group(3)
    cycle = 1
    cm = re.match(r"^(.+)-(\d+)$", rest)
    if cm:
        rest, cycle = cm.group(1), int(cm.group(2))
    topic = f"{kind}-{rest}"
    return (topic, cycle) if topic in TOPICS else None


def description(spec: dict) -> str:
    return (
        f"CONTEXT: {spec['title']}. A team runs this service on SQLite and has raised a ticket; the "
        "on-call engineer (you) fixes it in the SQL editor.\n\n"
        "ENVIRONMENT: FixitLab SQL editor on a real SQLite engine. You write one SQL script; "
        "Check Solution runs it on a fresh database and tests the resulting tables, rows, "
        "indexes and query plans.\n\n"
        f"SYMPTOM / STARTING STATE: {spec['symptom']}\n\n"
        "OBJECTIVE: " + " ".join(spec["instructions"].split("\n\n")[0].split()) + "\n\n"
        "VERIFY: Check Solution passes every visible and hidden test. Any correct SQL passes — the "
        "grader checks behaviour, not wording.\n"
    )


def hints(spec: dict) -> list[dict]:
    costs = (0, 10, 25, 40, 60)
    labels = ("ORIENT", "APPROACH", "WHICH TOOL", "NARROW DOWN", "NEAR-SOLUTION")
    return [
        {"order": i + 1, "cost": costs[i], "content": f"{labels[i]} — {text}"}
        for i, text in enumerate(spec["hints"])
    ]


def patch_yaml(path: Path, topic: str, cycle: int, *, dry_run: bool) -> bool:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    spec = catalog(topic, cycle)
    if not spec:
        print(f"  SKIP unknown topic {topic} in {path.parent.name}")
        return False

    data["title"] = spec["title"]
    data["coding_mode"] = True
    data["coding_spec"] = {
        "language": "sql",
        "entrypoint": "solution.sql",
        "kind": "impl",
        "instructions": spec["instructions"] + "\nEdit solution.sql, then Check Solution to grade it.\n",
        "files": [{"path": "solution.sql", "content": spec["stub"], "readonly": False}],
        "visible_tests": [{"name": n, "code": c} for n, c in spec["visible"]],
        "hidden_tests": [{"name": n, "code": c} for n, c in spec["hidden"]],
        "timeout": 8,
    }
    data["description"] = description(spec)
    data["objectives"] = [
        "Complete solution.sql so the visible tests pass",
        "Pass Check Solution (hidden tests assert real behaviour)",
        "Understand why each constraint, index or pragma is needed",
    ]
    data["initial_state"] = spec["symptom"] + " solution.sql contains the starting point; the tests fail until you finish it."
    data["hints"] = hints(spec)
    data["summary"] = spec["summary"]
    data["what_you_will_learn"] = spec["learn"]
    data["solution_explanation"] = (
        "One correct solution (others pass too — the grader tests behaviour):\n\n" + spec["solution"]
    )
    data["solution"] = {
        "summary": "Complete solution.sql so every visible and hidden test passes.",
        "files_changed": ["solution.sql"],
        "commands_run": [],
        "reference_docs": data.get("linked_tutorial") or "sqlite",
    }
    data["tasks"] = [{
        "id": "task_1",
        "title": spec["title"],
        "description": "Finish solution.sql and pass all tests in the SQL editor.",
        "background": "This lab is graded against a real SQLite engine, not a script of expected commands.",
        "validation": {
            "type": "script",
            "script": "hidden_tests",
            "error_message": "Hidden tests still failing — re-read the instructions and check each requirement.",
        },
    }]
    # Terminal-era artefacts that no longer apply.
    data.pop("guided_mode", None)
    env = data.get("environment")
    if isinstance(env, dict):
        env["pre_installed"] = ["sqlite3"]
    if dry_run:
        return True
    path.write_text(
        yaml.dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True, width=100),
        encoding="utf-8",
    )
    check = path.parent / "check.sh"
    check.write_text(
        "#!/usr/bin/env bash\n# coding_mode lab — graded by hidden_tests via /code-validate/\nexit 0\n",
        encoding="utf-8",
    )
    check.chmod(check.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    done = skipped = 0
    for d in sorted(SCEN.glob("academy-sqlite-*")):
        f = d / "scenario.yaml"
        if not f.is_file():
            continue
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        # Only the placeholder database labs; academy-sqlite python coding labs are already real.
        if str(data.get("simulation_type") or "") != "database":
            skipped += 1
            continue
        parsed = parse_slug(d.name)
        if not parsed:
            print(f"  SKIP unparsed slug {d.name}")
            skipped += 1
            continue
        if patch_yaml(f, *parsed, dry_run=args.dry_run):
            done += 1
    print(f"{'would convert' if args.dry_run else 'converted'} {done}, skipped {skipped}")


if __name__ == "__main__":
    main()
