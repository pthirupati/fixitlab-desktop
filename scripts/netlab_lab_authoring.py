#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the graded networking labs from their specs and the lab registry.

The lab text lives in `scripts/netlab_specs.py` (a `SPECS` dict keyed by slug). The task list,
and therefore the guided steps ("Check this task"), always come from `apps/vmware_sim/netlab_labs.LABS`, so the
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
SCEN = ROOT / "scenarios" / "networking"
TEMPLATE_SLUG = "networking-bgp-as-mismatch"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Graded networking lab - validation runs in-process through apps.vmware_sim.netlab_labs (validate_netlab_lab ->
# netlab_labs.LABS.validate), graded on the computed state of the network model: every task true and every constraint
# holding. This stub only satisfies the scenario file contract.
exit 0
"""
LIM = ["A deterministic model of a small network, not real devices: only the IOS and Linux commands listed by `?` / `help` exist and anything "
       "else says it is not modelled. Timing, queues, hardware limits and vendor quirks are not modelled; nothing was compared with real gear."]
FAMILIES = ("core",)
ENV = ("FixitLab's network lab console: a topology of routers, switches, firewalls and Linux hosts. Click a device (or its tab) to open its "
       "console: IOS-style commands on routers and switches, a Linux shell on hosts. Everything you observe is computed from device "
       "configuration; nothing real is touched.")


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
    d["simulation_type"] = "networking"
    d["consoles"] = ["netlab"]
    d["environment"] = {"nodes": [{"role": "primary", "os": "FixitLab network lab", "hostname": "netlab", "ip": "127.0.0.1", "specs": "modelled topology"}],
                        "pre_installed": ["ip", "ping", "traceroute", "ios-cli"], "credentials": []}
    d["category"] = "Fix"
    d["description"] = (
        f"CONTEXT: The network operations team has raised a ticket: {spec['title']}.\n\n"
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
    # The console lines of the fix are kept in the lab file (they match the tables the tests type); a new lab
    # starts with the summary until its lines are written.
    typed = (old.get("solution") or {}).get("commands_run") or []
    d["solution"] = {"summary": spec["solution"], "files_changed": [],
                     "commands_run": typed if len(typed) > 1 else [spec["solution"]],
                     "reference_docs": "networking-fundamentals"}
    d["limitations"] = spec.get("limits") or LIM
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim import netlab_labs as vl
    vl.LABS._load()

    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    wrote = 0
    all_specs = {}
    for modname in ("netlab_specs", "netlab_specs_more"):
        try:
            all_specs.update(importlib.import_module(modname).SPECS)
        except ModuleNotFoundError:
            continue
    for fam in FAMILIES:
        specs = all_specs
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
