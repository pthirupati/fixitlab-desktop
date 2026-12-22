#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the graded Commvault operations labs from their specs and the lab registry.

The lab text lives in `scripts/commvault_specs.py` (a `SPECS` dict keyed by slug). The task list,
and therefore the guided steps ("Check this task"), always come from `apps/vmware_sim/commvault_labs_ops.LABS`, so the
text the learner reads can never describe a task the grader does not check.

Spec fields: title, difficulty, minutes, xp, priority, summary, symptom, objectives[3+], hints[5 of (cost, text)],
solution, fail, tags, learn, and optional limits.
"""
from __future__ import annotations

import glob
import importlib
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "commvault"
TEMPLATE_SLUG = "cv-backup-client-offline"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Graded Commvault lab - validation runs in-process through apps.vmware_sim.commvault_labs_ops (validate_commvault_lab ->
# commvault_labs_ops.LABS.validate), graded on the live CommCell state: every task true and every constraint holding.
# This stub only satisfies the scenario file contract.
exit 0
"""
LIM = ["A training model of a CommCell console, not Commvault software: names and behaviour follow the product documentation for the part a lab needs, "
       "job timelines are seconds, and nothing was compared with a licensed install.",
       "The CommServe clock only moves when you press 'advance time'."]
FAMILIES = ("core",)
ENV = ("FixitLab's training Command Center for a small CommCell: clients web01, db01 and app01 (plus lab-specific servers), storage policies "
       "Gold-Retention-30d and Silver-Retention-7d, libraries DiskLib-01 and CloudLib-S3, MediaAgents MA-01 and MA-02. Sign in with the lab credentials "
       "shown on the login card. Everything you see is computed from the lab's CommCell state; nothing real is touched.")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({
            "step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
            "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live engine state.",
            "expected_output": t["text"],
        })
    return steps


def build(slug: str, spec: dict, old: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(title=spec["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"],
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = old.get("is_free", False)
    d["simulation_type"] = "commvault"
    d["consoles"] = ["commvault"]
    d["environment"] = {"nodes": [{"role": "primary", "os": "FixitLab Commvault CommCell environment", "hostname": "lab-primary", "ip": "127.0.0.1", "specs": "simulated Commvault Command Center"}],
                        "pre_installed": ["commvault-command-center"], "credentials": [{"user": "admin", "password": "lab123"}]}
    d["category"] = "Fix"
    d["description"] = (
        f"CONTEXT: The backup team has raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {spec.get('environment') or ENV}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the live engine state and every constraint "
        "(no unrelated device configuration disturbed, no workaround that only hides the fault) must hold. The checklist "
        "updates as you work and each task can be checked on its own; nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(spec.get("limits") or LIM))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]],
                     "reference_docs": "commvault-fundamentals"}
    d["limitations"] = spec.get("limits") or LIM
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim import commvault_labs_ops as vl
    vl.LABS._load()

    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    wrote = 0
    for fam in FAMILIES:
        try:
            specs = importlib.import_module("commvault_specs").SPECS
        except ModuleNotFoundError:
            continue
        for slug, spec in specs.items():
            if only and slug not in only:
                continue
            if slug not in vl.LABS.labs:
                print("skip (no registered lab yet):", slug)
                continue
            if slug not in by_slug:
                tpl_path, tpl = by_slug[TEMPLATE_SLUG]
                new_dir = SCEN / slug
                new_dir.mkdir(exist_ok=True)
                old = dict(tpl, slug=slug)
                path = new_dir / "scenario.yaml"
            else:
                path, old = by_slug[slug]
            spec = dict(spec, title=vl.LABS.labs[slug]["title"])
            tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in vl.LABS.labs[slug]["tasks"]]
            path.write_text(yaml.safe_dump(build(slug, spec, old, tasks), sort_keys=False, allow_unicode=True, width=110),
                            encoding="utf-8")
            (path.parent / "check.sh").write_text(STUB, encoding="utf-8")
            (path.parent / "check.sh").chmod(0o755)
            wrote += 1
            print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
