#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the rebuilt Microsoft Azure labs from their specs and the lab registry.

Lab text lives in `scripts/azure_specs.py` (a `SPECS` dict keyed by slug). The task list, and therefore the guided steps
("Check this task"), always come from `apps/vmware_sim/azure_labs.LABS`, so the text the learner reads can never describe a
task the grader does not check. Then every `academy-azure-*` clone still active is retired (content kept).

Spec fields: title, difficulty, minutes, xp, priority, summary, symptom, objectives[3+], hints[5 of (cost, text)],
solution, fail, tags, learn, and optional limits.
"""
from __future__ import annotations

import glob
import os
import pathlib
import sys

import yaml

from lab_environment import ensure_environment

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "azure"
TEMPLATE_SLUG = "azure-nsg-blocks-ssh"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")
import solution_text  # noqa: E402

STUB = """#!/usr/bin/env bash
# Microsoft Azure training-model lab — validation runs in-process through apps.vmware_sim.azure_engine
# (validate_azure_lab -> azure_labs.LABS.validate), graded on the Azure resource state: every task true and every
# constraint holding. This stub only satisfies the scenario file contract.
exit 0
"""
RETIRED = ("Template clone whose grader demanded a fixed fault unrelated to its text (117 of 147 academy-azure-* had no validation, "
           "15 required the same unattached disk and 15 the same NSG fix); replaced by the graded az-* labs, "
           "see docs/implementation-progress.md")
LIM = ["A training model of the Azure portal and CLI, never compared with a real subscription: rule and route evaluation covers the "
       "cases these labs need, changes apply instantly, and prices and metrics are illustrative."]
ENV = ("FixitLab's Azure practice subscription: the Azure portal (virtual machines, disks, networking, storage, Key Vault, access control, "
       "App Service, Monitor), Cloud Shell with the az CLI, Network Watcher diagnostics, and a lab terminal for the primary VM.")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({
            "step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
            "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live Azure state.",
            "expected_output": t["text"],
        })
    return steps


def build(slug: str, spec: dict, old: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(title=spec["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"],
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["slug"] = slug
    d["technology"] = "azure"
    d["is_free"] = False if slug.startswith("az-") else old.get("is_free", False)
    d["simulation_type"] = "azure"
    d["dual_terminal"] = False
    d["description"] = (
        f"CONTEXT: The cloud operations team has raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {spec.get('environment') or ENV}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the live Azure resource state and every constraint "
        "(least privilege kept, nothing deleted, no security control weakened) must hold. The checklist updates as you work and "
        "each task can be checked on its own; nothing is checked by a marker file, and the legacy one-click shortcuts do not exist.\n\n"
        "LIMITATIONS: " + " ".join(spec.get("limits") or LIM))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [],
                     "commands_run": solution_text.split(slug, spec["solution"])[0] or [spec["solution"]],
                     "reference_docs": "azure-cloud-zero-hero"}
    written = str(old.get("solution_explanation") or "")
    prefix = written[:written.find("Reference solution")] if "Reference solution" in written else ""
    d["solution_explanation"] = prefix + solution_text.explanation(slug, spec["solution"])
    d["limitations"] = spec.get("limits") or LIM
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    import azure_specs
    from apps.vmware_sim import azure_labs as al
    al.LABS._load()

    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    wrote = 0
    for slug, spec in azure_specs.SPECS.items():
        if only and slug not in only:
            continue
        if slug not in al.LABS.labs:
            print("skip (no registered lab yet):", slug)
            continue
        if slug in by_slug:
            path, old = by_slug[slug]
        else:
            old = dict(by_slug[TEMPLATE_SLUG][1], is_free=False)
            path = SCEN / slug / "scenario.yaml"
            path.parent.mkdir(exist_ok=True)
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in al.LABS.labs[slug]["tasks"]]
        path.write_text(yaml.safe_dump(ensure_environment(build(slug, spec, old, tasks)), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (path.parent / "check.sh").write_text(STUB, encoding="utf-8")
        (path.parent / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    if not only:
        retire(al)
    return wrote


def retire(al) -> None:
    """Append is_active:false + retired_reason to every academy-azure-* clone (content kept)."""
    n = 0
    for f in sorted(glob.glob(str(SCEN / "academy-azure-*" / "scenario.yaml"))):
        p = pathlib.Path(f)
        text = p.read_text(encoding="utf-8")
        d = yaml.safe_load(text)
        if d.get("is_active") is False or d["slug"] in al.LABS.labs:
            continue
        if not text.endswith("\n"):
            text += "\n"
        p.write_text(text + f"is_active: false\nretired_reason: {RETIRED}\n", encoding="utf-8")
        n += 1
    print("retired", n, "academy-azure clones")


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
