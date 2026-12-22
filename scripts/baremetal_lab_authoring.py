#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the graded bare-metal / MAAS labs from their specs and the lab registry.

Lab text lives in `scripts/baremetal_specs.py` (a `SPECS` dict keyed by slug). The task list, and therefore the guided steps
("Check this task"), always comes from `apps/vmware_sim/baremetal_labs.LABS`, so the text the learner reads can never describe a
task the grader does not check.

Spec fields: title, difficulty, minutes, xp, priority, summary, symptom, objectives[3+], hints[5 of (cost, text)], solution,
fail, tags, learn, and optional limits.
"""
from __future__ import annotations

import glob
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "baremetal"
TEMPLATE_SLUG = "maas-commission-gpu-node"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Bare-metal / MAAS training-model lab: validation runs in-process through apps.vmware_sim.baremetal_labs
# (validate_baremetal_lab -> LABS.validate), graded on the MAAS, BMC, network and hardware state: every task true and every
# constraint holding. This stub only satisfies the scenario file contract.
exit 0
"""
LIM = ["A training model of MAAS 3.x, IPMI 2.0 and a server rack, not real hardware or a real MAAS region: it was never compared "
       "with a production MAAS, and commissioning, testing and deployment take seconds."]
ENV = ("FixitLab's MAAS console for a small bare-metal site: a region controller (region-1) and a rack controller (rack-1) "
       "serving VLANs mgmt (BMC network, vid 10), pxe (vid 20), storage (vid 30) and rack-b (vid 40); servers with IPMI/Redfish BMCs; "
       "an IPMI console with ipmitool; and DC-Ops technicians who work on machines marked Broken.")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({
            "step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
            "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live MAAS state.",
            "expected_output": t["text"],
        })
    return steps


def build(slug: str, spec: dict, old: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(title=spec["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"], slug=slug,
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = old.get("is_free", False)
    d["simulation_type"] = "baremetal"
    d["description"] = (
        f"CONTEXT: The bare-metal operations team has raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {spec.get('environment') or ENV}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the live MAAS, BMC, network and hardware state, and "
        "every constraint (no other machine disturbed, least privilege kept, no failed test overridden) must hold. The checklist "
        "updates as you work and each task can be checked on its own; nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(spec.get("limits") or LIM))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]],
                     "reference_docs": "baremetal-fundamentals"}
    d["limitations"] = spec.get("limits") or LIM
    d["infrastructure_type"] = "simulation"
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim.baremetal_labs import LABS
    import baremetal_specs
    import baremetal_specs_ops
    specs_all = {**baremetal_specs.SPECS, **baremetal_specs_ops.SPECS}
    LABS._load()
    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    wrote = 0
    for slug, spec in specs_all.items():
        if only and slug not in only:
            continue
        if slug not in LABS.labs:
            print("skip (no registered lab yet):", slug)
            continue
        if slug not in by_slug:
            new_dir = SCEN / slug
            new_dir.mkdir(exist_ok=True)
            old = dict(by_slug[TEMPLATE_SLUG][1], slug=slug)
            path = new_dir / "scenario.yaml"
        else:
            path, old = by_slug[slug]
        spec = dict(spec, title=LABS.labs[slug]["title"]) if not spec.get("title") else spec
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in LABS.labs[slug]["tasks"]]
        path.write_text(yaml.safe_dump(build(slug, spec, old, tasks), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (path.parent / "check.sh").write_text(STUB, encoding="utf-8")
        (path.parent / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
