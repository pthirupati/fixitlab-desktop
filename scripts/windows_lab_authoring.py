#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the rebuilt Windows Server labs from their specs and the lab registry.

Lab text lives in `scripts/windows_specs.py` (a `SPECS` dict keyed by slug). The task list, and therefore the guided steps
("Check this task"), always come from `apps/vmware_sim/windows_labs.LABS`, so the text the learner reads can never describe a
task the grader does not check.

Spec fields: title, difficulty, minutes, xp, priority, summary, symptom, objectives[3+], hints[5 of (cost, text)],
solution, fail, tags, learn, and optional consoles/lab_servers.
"""
from __future__ import annotations

import glob
import importlib
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "windows"
TEMPLATE_SLUG = "win-dns-stale-records"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Windows Server training-model lab: validation runs in-process through apps.vmware_sim.windows_labs
# (validate_windows_lab -> windows_labs.LABS.validate), graded on the Windows Server model state: every task true and every
# constraint holding. This stub only satisfies the scenario file contract.
exit 0
"""
from apps.vmware_sim.windows_labs import ENVIRONMENT as ENV, LIMITS as LIM  # noqa: E402  (after sys.path setup above)
FAMILIES = ("windows_specs", "windows_specs_ops", "windows_specs_product")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({
            "step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
            "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live server state.",
            "expected_output": t["text"],
        })
    return steps


def build(slug: str, spec: dict, old: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(title=spec["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"],
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = old.get("is_free", False)
    d["simulation_type"] = "windows"
    d["environment"] = spec.get("environment") or ENV
    d["description"] = (
        f"CONTEXT: The data-centre operations team has raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {spec.get('environment') or ENV}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the live server state and every constraint "
        "(no collateral damage, no weakened security setting) must hold. The checklist "
        "updates as you work and each task can be checked on its own; nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(spec.get("limits") or LIM))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]],
                     "reference_docs": "windows-fundamentals"}
    d["limitations"] = spec.get("limits") or LIM
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim import windows_labs as wlabs
    vl = wlabs.LABS
    vl._load()

    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    wrote = 0
    for fam in FAMILIES:
        try:
            specs = importlib.import_module(fam).SPECS
        except ModuleNotFoundError:
            continue
        for slug, spec in specs.items():
            if only and slug not in only:
                continue
            if slug not in vl.labs:
                print("skip (no registered lab yet):", slug)
                continue
            spec = dict(spec)
            spec.setdefault("limits", list(LIM) + list(vl.labs[slug]["limitations"]))
            if slug not in by_slug:
                tpl_path, tpl = by_slug[TEMPLATE_SLUG]
                new_dir = SCEN / slug
                new_dir.mkdir(exist_ok=True)
                old = dict(tpl, slug=slug)
                path = new_dir / "scenario.yaml"
            else:
                path, old = by_slug[slug]
            tasks = [
                {"id": t[0], "text": t[1], "do": t[2]} for t in vl.labs[slug]["tasks"]]
            path.write_text(yaml.safe_dump(build(slug, spec, old, tasks), sort_keys=False, allow_unicode=True, width=110),
                            encoding="utf-8")
            (path.parent / "check.sh").write_text(STUB, encoding="utf-8")
            (path.parent / "check.sh").chmod(0o755)
            wrote += 1
            print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
