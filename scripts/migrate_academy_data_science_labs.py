#!/usr/bin/env python3
"""Convert academy data-science labs from placeholder service drills to real Python labs.

The 100 `academy-data-science-*` scenarios were generated from a template that graded
`systemctl is-active nginx` / `jupyter` — unrelated to cleaning, joins, group-by, dates,
statistics, notebooks, data quality, exports or pipelines. Each is rewritten as a coding_mode
lab graded by the python runtime (pure standard library: the grading sandbox has no
pandas/numpy). See scripts/data_science_academy_catalog.py and
backend/tests/test_data_science_academy_labs.py, which proves every starter fails and every
reference solution passes.

Slugs are preserved, so progress, links and tutorials keep working.

Usage:
  python3 scripts/migrate_academy_data_science_labs.py [--dry-run]
"""
from __future__ import annotations

import argparse
import re
import stat
from pathlib import Path

import yaml

from data_science_academy_catalog import TOPICS, catalog

ROOT = Path(__file__).resolve().parents[1]
SCEN = ROOT / "scenarios" / "data-science"
PRESET_OUT = ROOT / "backend/apps/labs/provisioner/simulation/academy_service_presets.py"
E2E_OUT = ROOT / "backend/apps/labs/provisioner/simulation/academy_service_e2e_fixes.py"

SLUG_RE = re.compile(
    r"^academy-data-science-(\d{3})-(learn|build|operate|troubleshoot|production|security|"
    r"automation|observability|backup|integration)-(.+)$"
)


def parse_slug(slug: str) -> tuple[str, int] | None:
    """-> (topic, cycle). Topic is e.g. 'build-joins'; cycle is 1 when unsuffixed."""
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
        f"CONTEXT: {spec['title']}. A data team relies on this code in production and has raised a "
        "ticket; the engineer on call (you) implements the fix in the Python editor.\n\n"
        "ENVIRONMENT: FixitLab Python editor. Implement the function(s) in solution.py using only the "
        "standard library; Check Solution runs your code against visible and hidden test cases.\n\n"
        f"SYMPTOM / STARTING STATE: {spec['symptom']}\n\n"
        "OBJECTIVE: " + " ".join(spec["instructions"].split("\n\n")[0].split()) + "\n\n"
        "VERIFY: Check Solution passes every visible and hidden test. Any correct implementation "
        "passes — the grader checks behaviour, not wording.\n"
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
    data["simulation_type"] = "python"
    data["coding_spec"] = {
        "language": "python",
        "entrypoint": "solution.py",
        "kind": "impl",
        "instructions": spec["instructions"] + "\nClick Run to try it, then Check Solution to grade.\n",
        "files": [{"path": "solution.py", "content": spec["stub"], "readonly": False}],
        "visible_tests": [{"name": n, "code": c} for n, c in spec["visible"]],
        "hidden_tests": [{"name": n, "code": c} for n, c in spec["hidden"]],
        "timeout": 8,
    }
    data["description"] = description(spec)
    data["objectives"] = [
        "Implement the required function(s) in solution.py",
        "Pass the visible tests with Run",
        "Pass Check Solution (hidden tests cover the edge cases)",
    ]
    data["initial_state"] = spec["symptom"] + " solution.py contains stubs; the tests fail until you implement them."
    data["hints"] = hints(spec)
    data["solution_explanation"] = (
        "One correct solution (others pass too — the grader tests behaviour):\n\n" + spec["reference"]
    )
    data["solution"] = {
        "summary": "Implement the function(s) so every visible and hidden test passes.",
        "files_changed": ["solution.py"],
        "commands_run": [],
        "reference_docs": data.get("linked_tutorial") or "data-science",
    }
    data["tasks"] = [{
        "id": "task_1",
        "title": spec["title"],
        "description": "Implement solution.py and pass all tests in the Python editor.",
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


def strip_generated_maps(*, dry_run: bool) -> None:
    """Remove migrated slugs from the generated preset/e2e modules (they model a failing service)."""
    for path in (PRESET_OUT, E2E_OUT):
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        keep = [ln for ln in lines if not re.match(r"""\s*['"]academy-data-science-""", ln)]
        print(f"  {path.name}: removed {len(lines) - len(keep)} lines")
        if not dry_run:
            path.write_text("".join(keep), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    done = skipped = 0
    for d in sorted(SCEN.glob("academy-data-science-*")):
        f = d / "scenario.yaml"
        if not f.is_file():
            continue
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        if data.get("coding_mode"):  # already a real lab
            skipped += 1
            continue
        parsed = parse_slug(d.name)
        if not parsed:
            print(f"  SKIP unparsed slug {d.name}")
            skipped += 1
            continue
        if patch_yaml(f, *parsed, dry_run=args.dry_run):
            done += 1
    strip_generated_maps(dry_run=args.dry_run)
    print(f"{'would convert' if args.dry_run else 'converted'} {done}, skipped {skipped}")


if __name__ == "__main__":
    main()
