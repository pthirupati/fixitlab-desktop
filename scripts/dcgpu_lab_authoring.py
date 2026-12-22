#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the dcgpu-* GPU-hall labs from `scripts/dcgpu_specs.py` and the lab registry.

The task list and guided steps always come from `apps/vmware_sim/dcgpu_labs.LABS`, so the text the learner reads can never
describe a task the grader does not check. Spec fields: title, difficulty, minutes, xp, priority, summary, symptom,
objectives[3+], hints[5 of (cost, text)], solution, fail, tags, learn.
"""
from __future__ import annotations

import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "datacenter"
TEMPLATE_SLUG = "dc-power-supply-replace"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# GPU-hall training-model lab: validation runs in-process through apps.vmware_sim.dcgpu_engine (validate_dcgpu_lab ->
# dcgpu_labs.LABS.validate), graded on the modelled hall state: every task true and every constraint holding.
# This stub only satisfies the scenario file contract.
exit 0
"""
LIM = ["A training model of a GPU hall, not measurements from real hardware: temperatures, power, throughput, firmware versions and DCGM "
       "results are computed from the lab state, never measured, and were never compared with a real HGX/DGX system.",
       "Jobs are pinned to the nodes they were placed on (no spare capacity to reschedule onto).",
       "The GPU hall console is a 2D panel (racks, nodes, jobs, DCGM-style output), not the 3D hall; the labs are driven through the same action API."]
ENV = ("A modelled GPU hall: racks gr01 and gr02, four HGX H100 8-GPU (DGX-style) nodes dgx-01 to dgx-04 with four NVSwitch chips each, "
       "four training jobs (llm-70b-pretrain across dgx-01 and dgx-02, recsys-ranker-train, vision-eval-sweep, lora-finetune), per-rack PDU "
       "and cooling budgets, a Slurm-style drain/requeue scheduler, DCGM-style health and diagnostics, a fleet firmware baseline and spare "
       "parts. Operated through typed actions (drain, requeue, reset, power-cycle, lockout/tagout, sled pull, baseboard swap, flash, "
       "fabric manager, fan swap, power limit).")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({"step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
                      "instruction": f"{t['do']} Then check this task; the check reads the live hall state.", "expected_output": t["text"]})
    return steps


def build(slug: str, spec: dict, old: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(slug=slug, title=spec["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"],
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = False
    d["simulation_type"] = "datacenter"
    d["description"] = (
        f"CONTEXT: The GPU platform on-call team raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {ENV}\n\nSYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the checklist must be true on the live hall state and every constraint (no healthy node or job "
        "disturbed, no spare parts wasted, no fault hidden by capping power) must hold. Nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(LIM))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]],
                     "reference_docs": "datacenter-fundamentals"}
    d["limitations"] = LIM
    d["consoles"] = ["datacenter"]
    d.pop("lab_servers", None)
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim.dcgpu_labs import LABS
    from dcgpu_specs import SPECS
    tpl = yaml.safe_load(open(SCEN / TEMPLATE_SLUG / "scenario.yaml"))
    wrote = 0
    for slug, spec in SPECS.items():
        if only and slug not in only:
            continue
        if not LABS.has_lab(slug):
            print("skip (no registered lab):", slug)
            continue
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in LABS.labs[slug]["tasks"]]
        path = SCEN / slug
        path.mkdir(exist_ok=True)
        (path / "scenario.yaml").write_text(yaml.safe_dump(build(slug, spec, tpl, tasks), sort_keys=False, allow_unicode=True, width=110),
                                            encoding="utf-8")
        (path / "check.sh").write_text(STUB, encoding="utf-8")
        (path / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
