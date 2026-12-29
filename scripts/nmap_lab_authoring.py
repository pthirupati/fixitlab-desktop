#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the rebuilt Nmap labs from their specs and the lab registry, then retire the clones.

The lab text lives in `scripts/nmap_specs.py` (a `SPECS` dict keyed by slug). The ticket, the task list and therefore the
guided steps ("Check this task") always come from `apps/vmware_sim/nmap_labs.LABS`, so the text the learner reads can
never describe a task the grader does not check.

Spec fields: title, difficulty, minutes, xp, priority, summary, objectives[3+], hints[5 of (cost, text)], solution, fail,
tags, learn.  `--retire` also marks every other nmap scenario (academy clones and the nmap-lab-NN template clones) with
`is_active: false` and a `retired_reason`, keeping all their content.
"""
from __future__ import annotations

import glob
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "nmap"
TEMPLATE_SLUG = "nmap-discover-live-hosts"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Network-scanning lab: validation runs in-process through apps.vmware_sim.nmap_labs
# (validate_nmap_lab -> nmap_labs.LABS.validate), graded on the evidence of the scans the learner ran and the findings they
# recorded: every task true and every constraint (scope, no false findings, no incident, scan window) holding.
# This stub only satisfies the scenario file contract.
exit 0
"""
ENV = ("FixitLab's Nmap console on a jump host: type an nmap command or build one with the chips, read the scan output, "
       "and write your findings in the report panel. The targets are a lab network that answers the way nmap's documentation "
       "says a real one would; nothing you scan leaves the lab. Options the console does not model are refused, not guessed.")
RETIRED = ("Template clone: graded by a fixed free-play goal that ignored the lab's title. Replaced by the evidence-graded "
           "nmap-* labs rebuilt on the same engine (apps/vmware_sim/nmap_labs.py).")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({
            "step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
            "instruction": f"{t['do']} Press Check this task when you are done; the check reads the scans you ran and the findings you recorded.",
            "expected_output": t["text"],
        })
    return steps


def build(slug: str, spec: dict, old: dict, lab: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(title=spec["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"],
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = old.get("is_free", False)
    d["simulation_type"] = "nmap"
    d["technology"] = "nmap"
    d["lab_mode"] = "simulation"
    d["description"] = (
        f"CONTEXT: The security team has raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {ENV}\n\n"
        f"TICKET: {lab['ticket']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the evidence of the scans you really ran, and every "
        "constraint must hold: you stayed inside the authorised scope, you recorded no finding that is wrong or unsupported, "
        "your scanning caused no incident (a crashed host, a tripped IDS) and you finished inside the scan window when there "
        "is one. Running every flag does not help: only the right scan, and a correct finding written from its output, count. "
        "Nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(lab["limitations"]))
    d["initial_state"] = lab["ticket"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": lab["ticket"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]],
                     "reference_docs": "nmap-fundamentals"}
    d["limitations"] = lab["limitations"]
    d["environment"] = {"nodes": [{"role": "primary", "os": "FixitLab scanning lab", "hostname": "jump-host", "ip": "10.10.10.250",
                                   "specs": "nmap console on the lab network"}],
                        "pre_installed": ["nmap"], "credentials": []}
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


def main(retire: bool) -> int:
    import django
    django.setup()
    from apps.vmware_sim import nmap_labs as nl
    from nmap_specs import SPECS
    nl.LABS._load()

    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    wrote = 0
    for slug, spec in SPECS.items():
        if slug not in nl.LABS.labs:
            print("skip (no registered lab yet):", slug)
            continue
        if slug not in by_slug:
            new_dir = SCEN / slug
            new_dir.mkdir(exist_ok=True)
            old = dict(by_slug[TEMPLATE_SLUG][1], slug=slug, is_free=False)  # a new lab never inherits the free flag
            path = new_dir / "scenario.yaml"
        else:
            path, old = by_slug[slug]
        lab = nl.LABS.labs[slug]
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in lab["tasks"]]
        path.write_text(yaml.safe_dump(build(slug, spec, old, lab, tasks), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (path.parent / "check.sh").write_text(STUB, encoding="utf-8")
        (path.parent / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    if retire:
        for slug, (path, d) in sorted(by_slug.items()):
            if slug in nl.LABS.labs:
                continue
            text = path.read_text(encoding="utf-8")
            if "is_active: false" in text:
                continue
            path.write_text(text.rstrip("\n") + f"\nis_active: false\nretired_reason: {RETIRED!r}\n", encoding="utf-8")
            print("retired", slug)
    return wrote


if __name__ == "__main__":
    main("--retire" in sys.argv)
