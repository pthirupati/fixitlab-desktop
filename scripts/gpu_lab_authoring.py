#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the graded GPU-node (`gn-*`) and AI-infrastructure (`inf-*`) labs.

Lab text lives in `scripts/gpu_specs.py` (a `SPECS` dict keyed by slug). The task list, and therefore the guided steps ("Check this
task"), always come from `apps/vmware_sim/gpu_labs.LABS`, so the text the learner reads can never describe a task the grader does not
check. Output goes to scenarios/<tech>/<slug>/ (tech is `gpu` for gn-*, `ai-infra` for inf-*).
"""
from __future__ import annotations

import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# GPU / AI-infrastructure training-model lab: validation runs in-process through apps.vmware_sim.gpu_labs
# (validate_gpu_lab -> gpu_labs.LABS.validate), graded on the modelled GPU node's state: every task true and every
# constraint holding. This stub only satisfies the scenario file contract.
exit 0
"""
LINKED = {"gpu": "gpu-nvidia-zero-hero", "ai-infra": None}


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({"step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
                      "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live state of the node.",
                      "expected_output": t["text"]})
    return steps


def build(slug: str, spec: dict, tasks: list[dict], limits: list[str]) -> dict:
    tech = spec["tech"]
    d = {"title": spec["title"], "slug": slug, "technology": tech, "category": "Fix", "difficulty": spec["difficulty"],
         "lab_mode": "simulation", "simulation_type": "gpu", "infrastructure_type": "docker", "time_limit": spec["minutes"] * 60,
         "max_score": 100, "is_free": False, "jira_priority": spec["priority"], "dual_terminal": False}
    d["description"] = (
        f"CONTEXT: The platform team has raised a ticket: {spec['title']}.\n\nENVIRONMENT: {spec['environment']}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the live state of the node and every constraint "
        "(production workloads untouched, existing settings kept, nothing hidden) must hold. The checklist updates as you work and "
        "each task can be checked on its own; nothing is checked by a marker file, and one-command shortcuts that skip the diagnosis fail a constraint.\n\n"
        "LIMITATIONS: " + " ".join(limits))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["summary"] = spec["summary"]
    d["estimated_minutes"] = spec["minutes"]
    d["xp_reward"] = spec["xp"]
    d["prerequisites"] = ["Basic Linux command line (running commands and reading their output)"]
    d["tags"] = spec["tags"]
    if LINKED.get(tech):
        d["linked_tutorial"] = LINKED[tech]
    d["what_you_will_learn"] = spec["learn"]
    d["environment"] = {"nodes": [{"role": "primary", "os": "Ubuntu 22.04 GPU node (modelled)", "hostname": "gpu-node-07", "ip": "127.0.0.1",
                                   "specs": "local offline lab environment"}],
                        "pre_installed": ["nvidia-smi", "docker", "kubectl", "systemctl"], "credentials": [{"user": "root", "password": "lab123"}]}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]], "reference_docs": "gpu-fundamentals"}
    d["consoles"] = ["gpu", "terminal"]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["limitations"] = limits
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    import gpu_specs
    from apps.vmware_sim.gpu_labs import LABS
    LABS._load()
    wrote = 0
    for slug, spec in gpu_specs.SPECS.items():
        if only and slug not in only:
            continue
        if slug not in LABS.labs:
            print("skip (no registered lab yet):", slug)
            continue
        lab = LABS.labs[slug]
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in lab["tasks"]]
        out = ROOT / "scenarios" / spec["tech"] / slug
        out.mkdir(parents=True, exist_ok=True)
        (out / "scenario.yaml").write_text(yaml.safe_dump(build(slug, spec, tasks, lab["limitations"]), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (out / "check.sh").write_text(STUB, encoding="utf-8")
        (out / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
