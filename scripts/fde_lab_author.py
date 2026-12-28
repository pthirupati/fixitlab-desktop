#!/usr/bin/env python3
"""Write scenarios/fde/<slug>/ for the Forward Deployed Engineering coding labs (specs in scripts/fde_labs_*.py).

  python3 scripts/fde_lab_author.py

Only writes files. Idempotent. The two Linux labs of this track live in
backend/apps/labs/provisioner/simulation/linux_labs_fde.py and are written by scripts/linux_lab_authoring.py.
The proof that each lab fails untouched and passes with its reference is backend/tests/test_fde_labs.py.
"""
from __future__ import annotations

import stat
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fde_common  # noqa: E402

SCEN = HERE.parent / "scenarios" / "fde"
PRIORITY = {"easy": "Low", "medium": "Medium", "hard": "High", "expert": "Critical"}


def tests(lab: dict, kind: str) -> list[dict]:
    return [{"name": name, "code": code} for name, code in lab[kind]]


def scenario(lab: dict) -> dict:
    edit, language = lab["edit"], lab["language"]
    sql = language == "sql"
    how = ("Your script runs after the read-only setup on a fresh in-memory database for every check."
           if sql else "Your code runs for real against visible and hidden behaviour checks.")
    instructions = (f"{lab['engagement']}: {lab['stage']}.\n"
                    f"Ticket: {lab['ticket']}\n\n"
                    f"Edit {edit}; every other file is read-only. {how} Then press Check Solution.\n")
    description = (
        f"CONTEXT: You are the forward deployed engineer on the {lab['engagement']} engagement. Stage: {lab['stage']}. "
        "The customer and its data are invented for training.\n\n"
        f"ENVIRONMENT: {'SQL (SQLite) in the editor' if sql else 'Python in the editor, standard library only'}; "
        "no network, account or API key is needed.\n\n"
        f"SYMPTOM / STARTING STATE: {lab['ticket']}\n\n"
        f"OBJECTIVE: {lab['summary']}\n\n"
        f"WORK TO DO: edit {edit}.\n\n"
        f"VERIFY: Check Solution runs behaviour checks, including hidden ones. {how} Any correct solution passes.\n\n"
        f"LIMITATIONS: {' '.join(lab['limits'])}\n"
    )
    reference = lab["solution"]
    return {
        "title": lab["title"],
        "slug": lab["slug"],
        "technology": "fde",
        "category": lab["stage"],
        "difficulty": lab["difficulty"],
        "scenario_type": "fix",
        "lab_mode": "simulation",
        "simulation_type": "database" if sql else "python",
        "coding_mode": True,
        "time_limit": lab["minutes"] * 60 + 600,
        "max_score": 100,
        "is_free": lab["difficulty"] == "easy",
        "jira_priority": PRIORITY[lab["difficulty"]],
        "description": description,
        "objectives": list(lab["objectives"]),
        "initial_state": lab["ticket"],
        "hints": [{"order": i + 1, "cost": cost, "content": text} for i, (cost, text) in enumerate(lab["hints"])],
        "coding_spec": {
            "language": language,
            "entrypoint": fde_common.entrypoint(lab),
            "kind": "fix",
            "instructions": instructions,
            "files": [{"path": p, "content": c, "readonly": p != edit} for p, c in lab["files"].items()],
            "visible_tests": tests(lab, "visible"),
            "hidden_tests": tests(lab, "hidden"),
            "timeout": 12,
        },
        "summary": lab["summary"],
        "estimated_minutes": lab["minutes"],
        "xp_reward": lab["xp"],
        "prerequisites": ["Basic SQL" if sql else "Basic Python"],
        "tags": ["fde", lab["engagement"].split()[0].lower(), lab["stage"].lower().replace(" ", "-"), "graded-by-execution"],
        "linked_tutorial": "",
        "what_you_will_learn": list(lab["learn"]),
        "environment": {
            "nodes": [{"role": "primary", "os": "FixitLab code editor", "hostname": "lab-primary", "ip": "127.0.0.1",
                       "specs": "local offline lab environment"}],
            "pre_installed": ["sqlite3" if sql else "python3"],
            "credentials": [{"user": "root", "password": "lab123"}],
        },
        "tasks": [{
            "id": "task_1",
            "title": lab["title"],
            "description": lab["summary"],
            "background": lab["ticket"],
            "validation": {"type": "custom_script", "script": "hidden_tests",
                           "error_message": "Some checks still fail: compare the ticket's rules with what your work does."},
        }],
        "solution_explanation": f"{lab['explanation']}\n\nOne correct {edit} (others pass too):\n\n{reference}",
        "solution": {"summary": f"{lab['explanation']} The change is in {edit}.", "files_changed": [edit],
                     "commands_run": [], "reference_docs": ""},
    }


def main() -> None:
    for lab in fde_common.load():
        folder = SCEN / lab["slug"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "scenario.yaml").write_text(
            yaml.dump(scenario(lab), default_flow_style=False, sort_keys=False, allow_unicode=True, width=110),
            encoding="utf-8")
        check = folder / "check.sh"
        check.write_text(f"#!/usr/bin/env bash\n# {lab['slug']}: coding_mode lab, graded by hidden_tests via /code-validate/\nexit 0\n",
                         encoding="utf-8")
        check.chmod(check.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        print("wrote", folder.name)


if __name__ == "__main__":
    main()
