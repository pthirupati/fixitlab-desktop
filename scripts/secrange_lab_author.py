#!/usr/bin/env python3
"""Write scenarios/cybersecurity/<slug>/ for the cyber range labs from their registrations (apps/vmware_sim/secrange_*.py).

  python3 scripts/secrange_lab_author.py

Only reads the lab modules and writes files; needs no Django and no third-party package. Idempotent. The proof that each
lab fails untouched and passes with its documented answer is backend/tests/test_secrange_labs.py, which also fails when the
files on disk are not what this script generates.
"""
from __future__ import annotations

import importlib
import json
import stat
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "cybersecurity"
PRIORITY = {"easy": "Low", "medium": "Medium", "hard": "High", "expert": "Critical"}
STUB = """#!/usr/bin/env bash
# Cyber range lab: validation runs in-process through apps.vmware_sim.secops_engine (validate_secops_lab ->
# secops_labs.LABS.validate) on the engine state of the simulated estate. Nothing is checked by a marker file.
# This stub only satisfies the scenario file contract.
exit 0
"""


def load_specs() -> dict:
    """SPECS of the range, importing only the lab modules (not the Django app package around them)."""
    if "django" not in sys.modules:
        for name, path in (("apps", ROOT / "backend" / "apps"), ("apps.vmware_sim", ROOT / "backend" / "apps" / "vmware_sim")):
            package = types.ModuleType(name)
            package.__path__ = [str(path)]
            sys.modules.setdefault(name, package)
    return importlib.import_module("apps.vmware_sim.secrange_labs").SPECS


def solution_text(spec: dict) -> str:
    parts = [spec["solution"]]
    if spec["fix"]["commands"]:
        parts.append("Console commands:\n" + "\n".join(spec["fix"]["commands"]))
    for path, body in spec["fix"]["files"].items():
        parts.append(f"{path}:\n{body.rstrip()}")
    if spec["fix"]["after"]:
        parts.append("Then, to retest:\n" + "\n".join(spec["fix"]["after"]))
    return "\n\n".join(parts) + "\n"


def scenario(slug: str, spec: dict) -> dict:
    tasks = spec["tasks"]
    description = (
        f"CONTEXT: {spec['title']}.\n\n"
        "ENVIRONMENT: the FixItLab cyber range. A simulated company estate with its logs, traffic, accounts and endpoints, "
        "console tools and an editor for your report and configuration files. Nothing leaves the app.\n\n"
        f"TICKET: {spec['ticket']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task must be true on the current state of the estate and your files, and nothing that had to keep "
        "working may be broken. Free text is not graded.\n\n"
        f"LIMITATIONS: {' '.join(spec['limitations'])}\n")
    steps = [{"step": i, "task": tid, "command": f"# task:{tid}", "next_on": "task_check",
              "title": text if len(text) <= 90 else text[:89] + "…",
              "instruction": f"{how} Press Check this task when you are done.", "expected_output": text}
             for i, (tid, text, how) in enumerate(tasks, 1)]
    return {
        "title": spec["title"], "slug": slug, "technology": "cybersecurity", "category": spec["area"],
        "difficulty": spec["difficulty"], "scenario_type": "do", "lab_mode": "simulation", "simulation_type": "secops",
        "time_limit": (spec["minutes"] + 15) * 60, "max_score": 100, "is_free": spec["difficulty"] == "easy",
        "jira_priority": PRIORITY[spec["difficulty"]], "description": description,
        "objectives": [t[1] for t in tasks], "initial_state": spec["ticket"],
        "hints": [{"order": i + 1, "cost": cost, "content": text}
                  for i, (cost, text) in enumerate(zip((0, 10, 20, 35, 50), spec["hints"]))],
        "summary": spec["summary"], "estimated_minutes": spec["minutes"], "xp_reward": spec["xp"],
        "prerequisites": ["Basic Linux and networking"], "tags": spec["tags"], "linked_tutorial": "",
        "what_you_will_learn": spec["learn"],
        "environment": {"nodes": [{"role": "primary", "os": "FixitLab security workbench", "hostname": "workbench",
                                   "ip": "10.10.10.10", "specs": "console and editor over a simulated estate"}],
                        "pre_installed": [], "credentials": []},
        "consoles": ["secops"], "dual_terminal": False,
        "guided_mode": {"authored": True, "enabled": True, "steps": steps},
        "tasks": [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["ticket"],
                   "validation": {"type": "custom_script", "script": "check.sh",
                                  "error_message": "Not every task is complete yet."}}],
        "solution": {"summary": spec["solution"], "files_changed": sorted(spec["fix"]["files"]),
                     "commands_run": spec["fix"]["commands"] + spec["fix"]["after"] or [spec["solution"]]},
        "solution_explanation": solution_text(spec),
        "limitations": spec["limitations"],
    }


def emit(value, indent: int = 0) -> str:
    """A small block-style YAML writer. Strings are written as JSON strings, which are valid YAML double-quoted scalars."""
    pad = "  " * indent
    if isinstance(value, dict) and value:
        out = []
        for key, item in value.items():
            if isinstance(item, (dict, list)) and item:
                out.append(f"{pad}{key}:\n{emit(item, indent + 1)}")
            else:
                out.append(f"{pad}{key}: {emit(item)}\n")
        return "".join(out)
    if isinstance(value, list) and value:
        out = []
        for item in value:
            if isinstance(item, (dict, list)) and item:
                body = emit(item, indent + 1)
                out.append(f"{pad}- {body[len(pad) + 2:]}")
            else:
                out.append(f"{pad}- {emit(item)}\n")
        return "".join(out)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return json.dumps(value)


def main() -> None:
    for slug, spec in load_specs().items():
        folder = SCEN / slug
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "scenario.yaml").write_text(emit(scenario(slug, spec)), encoding="utf-8")
        check = folder / "check.sh"
        check.write_text(STUB, encoding="utf-8")
        check.chmod(check.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        print("wrote", slug)


if __name__ == "__main__":
    main()
