#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the graded DevOps and GitOps labs from their specs and the lab registry.

Lab text lives in `scripts/cicd_specs.py` and `cicd_specs_w2.py` (DevOps) and `scripts/cicd_specs_gitops.py` and `cicd_specs_gitops_w2.py` (GitOps): a `SPECS` dict keyed by slug. The
task list, and therefore the guided steps ("Check this task"), always come from `apps/vmware_sim/cicd_labs.LABS`, so the text
the learner reads can never describe a task the grader does not check.

Spec fields: title, difficulty, minutes, xp, priority, summary, symptom, objectives[3+], hints[5 of (cost, text)], solution, fail,
tags, learn, optional tabs.
"""
from __future__ import annotations

import glob
import importlib
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

TECH = {"cicd_specs": ("devops", "devops-ci-pipeline-bad-image-tag"), "cicd_specs_gitops": ("gitops", "gitops-flux-source-timeout"),
        "cicd_specs_w2": ("devops", "devops-ci-pipeline-bad-image-tag"),
        "cicd_specs_fixitlab": ("devops", "devops-ci-pipeline-bad-image-tag"), "cicd_specs_fixitlab_gitops": ("gitops", "gitops-flux-source-timeout"), "cicd_specs_gitops_w2": ("gitops", "gitops-flux-source-timeout")}

STUB = """#!/usr/bin/env bash
# Graded CI/CD / GitOps lab: validation runs in-process through apps.vmware_sim.cicd_engine (validate_cicd_lab ->
# cicd_labs.LABS.validate), graded on the repository, the workflow runs, the settings and the cluster: every task true and every
# constraint holding. This stub only satisfies the scenario file contract.
exit 0
"""
LIM = ["A training model of GitHub Actions, a container registry, Kubernetes, Argo CD and Flux, not the real services: only a subset of each exists, "
       "controller intervals are compressed, and nothing leaves the lab."]
ENV = {
    "devops": ("FixitLab's CI/CD console for the fixitlab/app repository: the Code tab (files, branches, commits), Actions (workflow runs and job logs), "
               "Settings (secrets, environments, branch protection), a container registry and the production Kubernetes cluster. Every push runs the workflows in the repository."),
    "gitops": ("FixitLab's GitOps console for the fixitlab/gitops-config repository, the Argo CD or Flux controllers that watch it, and the Kubernetes cluster "
               "they reconcile. Git is the source of truth; the controllers apply what is committed."),
}


GRADED = {"devops": "the repository, the workflow runs, the settings and the cluster", "gitops": "the repository, the Argo CD and Flux controllers and the cluster"}


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({
            "step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
            "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live state of the repository, pipeline and cluster.",
            "expected_output": t["text"],
        })
    return steps


def build(tech: str, slug: str, spec: dict, old: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(title=spec["title"], slug=slug, difficulty=spec["difficulty"], jira_priority=spec["priority"],
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = old.get("is_free", False)
    d["technology"] = tech
    d["simulation_type"] = "devops"
    d["lab_mode"] = "simulation"
    d["description"] = (
        f"CONTEXT: The platform team has raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {spec.get('environment') or ENV[tech]}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the live state of " + GRADED[tech] + ", "
        "and every constraint (nothing else weakened or removed) must hold. The checklist updates as you work and each task can be checked on its own; "
        "no marker file is involved.\n\n"
        "LIMITATIONS: " + " ".join(spec.get("limits") or LIM))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]], "reference_docs": f"{tech}-fundamentals"}
    d["limitations"] = spec.get("limits") or LIM
    d["scenario_type"] = "fix"
    d["category"] = "Fix"
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim import cicd_labs as cl
    cl.LABS._load()

    wrote = 0
    for mod_name, (tech, template_slug) in TECH.items():
        scen = ROOT / "scenarios" / tech
        by_slug = {}
        for f in glob.glob(str(scen / "*" / "scenario.yaml")):
            d = yaml.safe_load(open(f))
            by_slug[d["slug"]] = (pathlib.Path(f), d)
        specs = importlib.import_module(mod_name).SPECS
        for slug, spec in specs.items():
            if only and slug not in only:
                continue
            if slug not in cl.LABS.labs:
                print("skip (no registered lab yet):", slug)
                continue
            if slug not in by_slug:
                new_dir = scen / slug
                new_dir.mkdir(exist_ok=True)
                old = dict(by_slug[template_slug][1], slug=slug)
                path = new_dir / "scenario.yaml"
            else:
                path, old = by_slug[slug]
            tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in cl.LABS.labs[slug]["tasks"]]
            path.write_text(yaml.safe_dump(build(tech, slug, spec, old, tasks), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
            (path.parent / "check.sh").write_text(STUB, encoding="utf-8")
            (path.parent / "check.sh").chmod(0o755)
            wrote += 1
            print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
