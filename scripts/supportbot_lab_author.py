#!/usr/bin/env python3
"""Write scenarios/ai-ml/supportbot-* from scripts/supportbot_labs.py and scripts/supportbot_project/.

  python3 scripts/supportbot_lab_author.py

Only writes files. Idempotent. The proof that the labs are solvable and cannot be passed by a partial fix is
backend/tests/test_supportbot_labs.py.
"""
from __future__ import annotations

import stat
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import supportbot_labs  # noqa: E402

PROJECT = HERE / "supportbot_project"
SCEN = HERE.parent / "scenarios" / "ai-ml"
TUTORIAL = "ai-infrastructure-zero-hero"
PRIORITY = {"easy": "Low", "medium": "Medium", "hard": "High"}
HINT_LABELS = ("ORIENT", "APPROACH", "WHICH TOOL", "NARROW DOWN", "NEAR-SOLUTION")


def project_files() -> dict[str, str]:
    """The working project, {path: content}, in the order the explorer should show it."""
    ref = PROJECT / "ref"
    paths = sorted(p.relative_to(ref).as_posix() for p in ref.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    return {p: (ref / p).read_text(encoding="utf-8") for p in paths}


def starter(spec: dict) -> str:
    return (PROJECT / "starters" / spec["module"].rsplit("/", 1)[-1]).read_text(encoding="utf-8")


def tests(spec: dict, kind: str) -> list[dict]:
    setup = spec["setup"].strip("\n") + "\n"
    return [{"name": name, "code": setup + code.strip("\n") + "\n"} for name, code in spec[kind]]


def scenario(spec: dict, number: int) -> dict:
    module = spec["module"]
    files = project_files()
    files[module] = starter(spec)
    ordered = [module] + [p for p in files if p != module]
    total = len(supportbot_labs.LABS)
    instructions = (
        f"Project: FixItLab support assistant, step {number} of {total}.\n"
        f"Ticket: {spec['symptom']}\n\n"
        f"Edit {module} (every other file already works and is read-only). Read its docstring: it states the rules "
        "your code is graded on. Then press Check Solution: your module runs inside the whole project.\n"
    )
    description = (
        f"CONTEXT: FixItLab runs a support assistant that answers customers and staff from the company knowledge base. "
        f"This is step {number} of {total} of that project, and you are the engineer on call.\n\n"
        "ENVIRONMENT: A multi-file Python project in the editor (ingest, chunking, retrieval, access control, prompting, "
        "tools, agent, guardrails, evals, serving, monitoring, release). Standard library only; the language model is a "
        "small local stand-in, so no network, API key or download is needed.\n\n"
        f"SYMPTOM / STARTING STATE: {spec['symptom']}\n\n"
        f"OBJECTIVE: {spec['summary']}\n\n"
        f"WORK TO DO: fix {module}. Its docstring states the rules.\n\n"
        "VERIFY: Check Solution runs visible and hidden behaviour tests against your module. Any correct solution "
        "passes; the tests look at what the code does, not how it is written.\n\n"
        "LIMITATIONS: The model quotes sentences and does not reason, and retrieval is word based (BM25) with no neural "
        "embeddings. Those change the numbers in production, not the engineering practised here.\n"
    )
    return {
        "title": spec["title"],
        "slug": spec["slug"],
        "technology": "ai-ml",
        "category": "Project",
        "difficulty": spec["difficulty"],
        "scenario_type": "fix",
        "lab_mode": "simulation",
        "simulation_type": "python",
        "coding_mode": True,
        "time_limit": spec["minutes"] * 60 + 600,
        "max_score": 100,
        "is_free": spec["difficulty"] == "easy",
        "jira_priority": PRIORITY[spec["difficulty"]],
        "description": description,
        "objectives": [
            "Read the ticket and the module's docstring, and find where the current code breaks each rule",
            f"Fix {module} so the behaviour matches the rules",
            "Pass Check Solution: hidden tests cover cases you have not seen",
        ],
        "initial_state": spec["symptom"],
        "hints": [{"order": i + 1, "cost": cost, "content": f"{HINT_LABELS[i]} — {text}" + (f" The file to change is {module}." if i == 0 else "")}
                  for i, (cost, text) in enumerate(spec["hints"])],
        "coding_spec": {
            "language": "python",
            "entrypoint": "run.py",
            "kind": "fix",
            "instructions": instructions,
            "files": [{"path": p, "content": files[p], "readonly": p != module} for p in ordered],
            "visible_tests": tests(spec, "visible"),
            "hidden_tests": tests(spec, "hidden"),
            "timeout": 12,
        },
        "summary": spec["summary"],
        "estimated_minutes": spec["minutes"],
        "xp_reward": spec["xp"],
        "prerequisites": ["Basic Python"],
        "tags": ["ai-ml", "llm", "rag", "agents", "project", "graded-by-execution"],
        "linked_tutorial": TUTORIAL,
        "what_you_will_learn": spec["learn"],
        "environment": {
            "nodes": [{"role": "primary", "os": "FixitLab Python editor", "hostname": "lab-primary", "ip": "127.0.0.1",
                       "specs": "local offline lab environment"}],
            "pre_installed": ["python3"],
            "credentials": [{"user": "root", "password": "lab123"}],
        },
        "tasks": [{
            "id": "task_1",
            "title": spec["title"],
            "description": f"Fix {module} and pass every test.",
            "background": "This lab is graded by running your module inside the project and checking its behaviour.",
            "validation": {"type": "custom_script", "script": "hidden_tests",
                           "error_message": "Hidden tests still failing: re-read the rules in the module's docstring."},
        }],
        "solution_explanation": spec["explanation"] + "\n\nOne correct " + module + " (others pass too):\n\n"
                                + project_files()[module],
        "solution": {"summary": f"{spec['explanation']} Fix is in: {module}.", "files_changed": [module],
                     "commands_run": [], "reference_docs": TUTORIAL},
    }


def main() -> None:
    for number, spec in enumerate(supportbot_labs.LABS, 1):
        folder = SCEN / spec["slug"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "scenario.yaml").write_text(
            yaml.dump(scenario(spec, number), default_flow_style=False, sort_keys=False, allow_unicode=True, width=110),
            encoding="utf-8")
        check = folder / "check.sh"
        check.write_text("#!/usr/bin/env bash\n# coding_mode lab: graded by hidden_tests via /code-validate/\nexit 0\n",
                         encoding="utf-8")
        check.chmod(check.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        print("wrote", folder.name)


if __name__ == "__main__":
    main()
