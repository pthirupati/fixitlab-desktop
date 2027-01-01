#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the rebuilt Google Cloud labs from their specs and the lab registry.

Lab text lives in `scripts/gcp_specs.py` (a `SPECS` dict keyed by slug). The task list, and therefore the guided
steps ("Check this task"), always come from `apps/vmware_sim/gcp_labs.LABS`, so the text the learner reads can never
describe a task the grader does not check.

Spec fields: title, difficulty, minutes, xp, priority, summary, symptom, objectives[3+], hints[5 of (cost, text)],
solution, fail, tags, learn, and optional specs (the primary node line shown in the environment block).
"""
from __future__ import annotations

import glob
import os
import pathlib
import sys

import yaml

from lab_environment import ensure_environment

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "gcp"
TEMPLATE_SLUG = "gcp-attach-persistent-disk"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")
import solution_text  # noqa: E402

STUB = """#!/usr/bin/env bash
# Google Cloud training-model lab: validation runs in-process through apps.vmware_sim.gcp_labs
# (validate_gcp_lab -> gcp_labs.LABS.validate), graded on the Cloud Console simulator state: every task true and
# every constraint holding. This stub only satisfies the scenario file contract.
exit 0
"""
LIM = ["A training model of a Google Cloud project, not the real platform: it was never compared with a live project, "
       "settings apply instantly, and quotas, billing and propagation delays are not modelled."]
ENV = ("FixitLab's Google Cloud Console and Cloud Shell for project fixitlab-prod-247319: VPC vpc-prod with subnet-us-central1, "
       "firewall rules, Compute Engine instance web01 (Debian 12, tag web), persistent disks, Cloud Storage, IAM and Cloud Monitoring. "
       "Everything runs locally; no real Google Cloud account is used.")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({
            "step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
            "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live project state.",
            "expected_output": t["text"],
        })
    return steps


def build(slug: str, spec: dict, old: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(title=spec["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"],
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = old.get("is_free", False)
    d["simulation_type"] = "gcp"
    d["description"] = (
        f"CONTEXT: The cloud operations team has raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {spec.get('environment') or ENV}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the live project state and every constraint "
        "(least privilege kept, nothing else disturbed, no resource deleted and re-created) must hold. The checklist "
        "updates as you work and each task can be checked on its own; nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(spec.get("limits") or LIM))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [],
                     "commands_run": solution_text.split(slug, spec["solution"])[0] or [spec["solution"]],
                     "reference_docs": "gcp-fundamentals"}
    written = str(old.get("solution_explanation") or "")
    prefix = written[:written.find("Reference solution")] if "Reference solution" in written else ""
    d["solution_explanation"] = prefix + solution_text.explanation(slug, spec["solution"])
    d["limitations"] = spec.get("limits") or LIM
    d["environment"] = {"nodes": [{"role": "primary", "os": "Debian GNU/Linux 12", "hostname": "web01", "ip": "10.128.0.4",
                                   "specs": spec.get("specs") or "e2-medium (2 vCPU / 4 GiB)"}],
                        "pre_installed": ["gcp-console"],
                        "credentials": [{"user": "admin@fixitlab.io", "password": "lab123"}]}
    d["consoles"] = ["gcp", "terminal"]
    d["prerequisites"] = spec.get("prerequisites") or ["Basic Google Cloud console and gcloud familiarity"]
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim import gcp_labs as gl
    gl.LABS._load()
    from gcp_specs import SPECS

    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    wrote = 0
    for slug, spec in SPECS.items():
        if only and slug not in only:
            continue
        if slug not in gl.LABS.labs:
            print("skip (no registered lab yet):", slug)
            continue
        if slug not in by_slug:
            new_dir = SCEN / slug
            new_dir.mkdir(exist_ok=True)
            old = dict(by_slug[TEMPLATE_SLUG][1], slug=slug)
            path = new_dir / "scenario.yaml"
        else:
            path, old = by_slug[slug]
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in gl.LABS.labs[slug]["tasks"]]
        path.write_text(yaml.safe_dump(ensure_environment(build(slug, spec, old, tasks)), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (path.parent / "check.sh").write_text(STUB, encoding="utf-8")
        (path.parent / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
