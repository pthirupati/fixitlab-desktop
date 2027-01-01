#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the graded Ansible / AWX labs from their specs and the lab registry.

Lab text lives in `scripts/awx_specs.py` (a `SPECS` dict keyed by slug). The task list, and therefore the guided steps ("Check this
task"), always come from `apps/vmware_sim/awx_labs.LABS`, so the text the learner reads can never describe a task the grader does not
check. Run it with no arguments to (re)write every lab; pass slugs to write some.

Spec fields: title, category, difficulty, minutes, xp, priority, summary, symptom, objectives[3+], hints[5 of (cost, text)], solution,
fail, tags, learn.
"""
from __future__ import annotations

import os
import pathlib
import sys

import yaml

from lab_environment import ensure_environment

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "ansible"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Graded AWX training-model lab: validation runs in-process through apps.vmware_sim.awx_labs
# (validate_awx_lab -> awx_labs.LABS.validate), graded on controller state, node state and job history.
# This stub only satisfies the scenario file contract.
exit 0
"""
ENV = ("FixitLab's AWX controller console: a Production inventory (web01 to web03 and db01), Git projects served from git.fixitlab.local, "
       "machine, vault and source-control credentials, job templates and a job history. You work in the web console; its Terminal page is a model of the "
       "control node (ansible-playbook, ansible, ansible-inventory, ansible-vault, ansible-galaxy), with no access to the managed hosts.")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({
            "step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
            "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live controller state.",
            "expected_output": t["text"],
        })
    return steps


def build(slug: str, spec: dict, tpl: dict, tasks: list[dict], limits: list[str]) -> dict:
    d = {k: v for k, v in tpl.items() if k not in ("environment", "prerequisites", "linked_tutorial", "is_active", "retired_reason", "initial_state")}
    d.update(title=spec["title"], slug=slug, technology="ansible", category=spec["category"], difficulty=spec["difficulty"],
             jira_priority=spec["priority"], time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d.update(scenario_type="fix", lab_mode="simulation", simulation_type="ansible-awx", infrastructure_type="simulation", max_score=100,
             is_free=False, awx_link=True, consoles=["awx"])
    d["description"] = (
        f"CONTEXT: The automation team has raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {ENV}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the live controller state (projects, inventory, credentials, "
        "templates, job history and the managed hosts' resulting state) and every constraint (no collateral changes) must hold. The checklist "
        "updates as you work and each task can be checked on its own; nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(limits))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]], "reference_docs": "ansible-fundamentals"}
    d["limitations"] = limits
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim.awx_labs import LABS
    from awx_specs import SPECS as SPECS1
    from awx_specs_w2 import SPECS as SPECS2
    SPECS = {**SPECS1, **SPECS2}

    tpl = yaml.safe_load((SCEN / "ansible-awx-project-sync" / "scenario.yaml").read_text())
    wrote = 0
    LABS._load()
    for slug, spec in SPECS.items():
        if only and slug not in only:
            continue
        if slug not in LABS.labs:
            print("skip (no registered lab yet):", slug)
            continue
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in LABS.labs[slug]["tasks"]]
        out = SCEN / slug
        out.mkdir(exist_ok=True)
        (out / "scenario.yaml").write_text(
            yaml.safe_dump(ensure_environment(build(slug, spec, tpl, tasks, LABS.labs[slug]["limitations"])), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (out / "check.sh").write_text(STUB, encoding="utf-8")
        (out / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
