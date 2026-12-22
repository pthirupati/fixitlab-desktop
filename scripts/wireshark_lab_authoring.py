#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the rebuilt Wireshark labs from their specs and the lab registry.

Specs live in `scripts/wireshark_specs.py` (SPECS keyed by slug). Title, ticket text and the task list, and therefore
the guided steps ("Check this task"), always come from `apps/vmware_sim/wireshark_labs.LABS`, so the text the learner
reads can never describe a task the grader does not check.

Also retires the template-clone scenarios of this technology: `academy-wireshark-*` and `wireshark-lab-*` graded as
"apply any display filter" (see docs/implementation-progress.md); their content is kept, `is_active: false` is appended.
"""
from __future__ import annotations

import glob
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "wireshark"
TEMPLATE_SLUG = "ws-tcp-retrans"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Packet-analysis training lab: validation runs in-process through apps.vmware_sim.wireshark_labs (validate_wireshark_lab),
# graded on the session state: filters applied, streams followed, frames opened and findings recorded, each compared with
# what the lab's synthetic capture shows. This stub only satisfies the scenario file contract.
exit 0
"""
ENV = ("FixitLab's Wireshark console on a synthetic, deterministic capture: packet list, capture and display filters, packet "
       "details, Follow TCP Stream, Statistics (Conversations, I/O Graph, Expert Information) and a Findings panel.")
RETIRED = ("Template clone whose grader accepted any display filter ('Apply a display filter to characterise the traffic'); "
           "replaced by the graded ws-* / wireshark-* labs, see docs/implementation-progress.md")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({"step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
                      "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live capture-analysis state.",
                      "expected_output": t["text"]})
    return steps


def build(slug: str, spec: dict, old: dict, lab: dict, tasks: list[dict], limits: list[str]) -> dict:
    d = dict(old)
    d.update(title=lab["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"],
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = old.get("is_free", False)
    d["simulation_type"] = "wireshark"
    d["description"] = (
        f"CONTEXT: {lab['ticket']}\n\nENVIRONMENT: {ENV}\n\nSYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the checklist must be true on the live session state AND every finding you record must "
        "match what the capture shows. A filter alone does not pass a task; a wrong conclusion fails it. The checklist updates as "
        "you work and each task can be checked on its own; nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(limits))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": lab["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]],
                     "reference_docs": "wireshark-zero-hero"}
    d["limitations"] = limits
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    d.pop("scenario_type", None)
    d["scenario_type"] = "fix"
    return d


def retire(path: pathlib.Path) -> bool:
    text = path.read_text(encoding="utf-8")
    if "\nis_active: false" in text:
        return False
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text + f"is_active: false\nretired_reason: {RETIRED}\n", encoding="utf-8")
    return True


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim import wireshark_labs as wl
    from apps.vmware_sim import wireshark_labs_defs  # noqa: F401  registers the labs
    from wireshark_specs import SPECS

    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    wrote = 0
    for slug, spec in SPECS.items():
        if only and slug not in only:
            continue
        if slug not in wl.LABS.labs:
            print("skip (no registered lab):", slug)
            continue
        lab = wl.LABS.labs[slug]
        if slug in by_slug:
            path, old = by_slug[slug]
        else:
            new_dir = SCEN / slug
            new_dir.mkdir(exist_ok=True)
            old = dict(by_slug[TEMPLATE_SLUG][1], slug=slug)
            path = new_dir / "scenario.yaml"
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in lab["tasks"]]
        path.write_text(yaml.safe_dump(build(slug, spec, old, lab, tasks, lab["limitations"]), sort_keys=False,
                                       allow_unicode=True, width=110), encoding="utf-8")
        (path.parent / "check.sh").write_text(STUB, encoding="utf-8")
        (path.parent / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    if not only:
        retired = 0
        for slug, (path, _) in sorted(by_slug.items()):
            if slug in SPECS or not (slug.startswith("academy-wireshark-") or slug.startswith("wireshark-lab-")):
                continue
            retired += retire(path)
        print("retired", retired)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
