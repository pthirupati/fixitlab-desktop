#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the graded Kubernetes labs from their specs and the lab registry.

Lab text lives in `scripts/k8s_specs.py` (a `SPECS` dict keyed by slug). The task list, and therefore the guided steps
("Check this task"), always come from `apps/vmware_sim/k8s_labs.LABS`, so the text the learner reads can never describe a task
the grader does not check.

Spec fields: title, difficulty, minutes, xp, priority, summary, symptom, objectives[3+], hints[5 of (cost, text)],
solution, fail, tags, learn, and optional environment / limits.
"""
from __future__ import annotations

import glob
import importlib
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios" / "kubernetes"
TEMPLATE_SLUG = "k8s-crashloop-bad-liveness"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Kubernetes training-model lab: validation runs in-process through apps.vmware_sim.k8s_labs
# (validate_k8s_lab -> k8s_labs.LABS.validate), graded on the live object-model cluster: every task true and every
# constraint holding. This stub only satisfies the scenario file contract.
exit 0
"""
LIM = ["A training model of Kubernetes v1.30 semantics, not a real cluster: there is no container runtime, so what a container does when it starts is "
       "decided from a small per-image contract (listening port, health paths, required environment and files, memory working set). Timings are instant; "
       "port-forward is not available."]
NODES = [{"role": "control-plane", "os": "Ubuntu 22.04 (modelled)", "hostname": "cp-1", "ip": "10.0.1.10", "specs": "4 vCPU / 8 GiB, tainted NoSchedule"},
         {"role": "worker", "os": "Ubuntu 22.04 (modelled)", "hostname": "worker-1", "ip": "10.0.1.11", "specs": "4 vCPU / 8 GiB"},
         {"role": "worker", "os": "Ubuntu 22.04 (modelled)", "hostname": "worker-2", "ip": "10.0.1.12", "specs": "4 vCPU / 8 GiB"},
         {"role": "worker", "os": "Ubuntu 22.04 (modelled)", "hostname": "worker-3", "ip": "10.0.1.13", "specs": "4 vCPU / 8 GiB"}]


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({
            "step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
            "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live cluster state.",
            "expected_output": t["text"],
        })
    return steps


def build(slug: str, spec: dict, old: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(title=spec["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"],
             time_limit=spec["minutes"] * 60, estimated_minutes=spec["minutes"], xp_reward=spec["xp"],
             summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = old.get("is_free", False)
    d["simulation_type"] = "kubernetes"
    d["category"] = "Fix"
    d["description"] = (
        f"CONTEXT: The platform team has raised a ticket: {spec['title']}.\n\n"
        f"ENVIRONMENT: {spec['environment']}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the live cluster state and every constraint "
        "(no security control weakened, nothing unrelated changed) must hold. The checklist "
        "updates as you work and each task can be checked on its own; nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(spec.get("limits") or LIM))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]],
                     "reference_docs": "kubernetes-fundamentals"}
    d["solution_explanation"] = "\n".join(
        [spec["summary"], "", "What has to be true:", *[f"{i}. {t['text']}. {t['do']}" for i, t in enumerate(tasks, 1)],
         "", "One way to get there:", spec["solution"]])
    d["limitations"] = spec.get("limits") or LIM
    env = dict(d.get("environment") or {})
    env["nodes"] = NODES
    env["pre_installed"] = ["kubectl", "ssh"]
    d["environment"] = env
    d.pop("dual_terminal", None)
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    return d


CURATED = ("description", "initial_state", "limitations", "solution", "solution_explanation")


def main(only: set[str] | None = None, rewrite_text: bool = False) -> int:
    import django
    django.setup()
    from apps.vmware_sim import k8s_labs as kl
    kl.LABS._load()

    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    specs = importlib.import_module("k8s_specs").SPECS
    wrote = 0
    for slug, spec in specs.items():
        if only and slug not in only:
            continue
        if slug not in kl.LABS.labs:
            print("skip (no registered lab yet):", slug)
            continue
        if slug not in by_slug:
            tpl_path, tpl = by_slug[TEMPLATE_SLUG]
            new_dir = SCEN / slug
            new_dir.mkdir(exist_ok=True)
            old = dict(tpl, slug=slug, is_free=False)
            path = new_dir / "scenario.yaml"
        else:
            path, old = by_slug[slug]
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in kl.LABS.labs[slug]["tasks"]]
        if only and not spec.get("limits"):
            spec = dict(spec, limits=list(kl.LABS.labs[slug]["limitations"]))  # a new lab states exactly what its own simulation simplifies
        data = build(slug, spec, old, tasks)
        if slug in by_slug and not rewrite_text:
            # Text of a committed lab has been revised since its spec was written; the spec only seeds new labs.
            data.update({k: old[k] for k in CURATED if k in old})
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (path.parent / "check.sh").write_text(STUB, encoding="utf-8")
        (path.parent / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
