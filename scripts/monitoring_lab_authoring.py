#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the graded Prometheus (prom-*) and Grafana (graf-*) labs from scripts/monitoring_specs.py
and the lab registry (apps/vmware_sim/monitoring_labs.LABS). The task list and guided steps always come from the registry."""
from __future__ import annotations

import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Graded monitoring training-model lab: validation runs in-process through apps.vmware_sim.monitoring_labs
# (validate_monitoring_lab -> LABS.validate), on the world derived from the files and objects you edit.
# This stub only satisfies the scenario file contract.
exit 0
"""
ENV = {"prometheus": ("FixitLab's Prometheus stack: a Prometheus server with prometheus.yml and rule files, Alertmanager, node and api exporters, "
                      "and a Lab workbench to edit configuration, reload services, query and wait for alert timers."),
       "grafana": ("FixitLab's Grafana stack: Grafana over a Prometheus datasource with node and api exporters, dashboards, alert rules, contact "
                   "points and a notification policy, plus a Lab workbench to edit their JSON models.")}
LOGIN = {"prometheus": "lab_prometheus / lab_prometheus@123", "grafana": "lab_grafana / lab_grafana@123"}


def guided_steps(tasks):
    return [{"step": i, "task": t[0], "command": f"# task:{t[0]}", "next_on": "task_check",
             "title": t[1] if len(t[1]) <= 80 else t[1][:79] + "…",
             "instruction": f"{t[2]} Press Check this task when you are done; the check reads the live simulator state.",
             "expected_output": t[1]} for i, t in enumerate(tasks, 1)]


def build(slug, spec, tasks, limits):
    tech = spec["tech"]
    prod = "Prometheus" if tech == "prometheus" else "Grafana"
    d = {"title": spec["title"], "slug": slug, "technology": tech, "category": "Fix", "difficulty": spec["difficulty"],
         "lab_mode": "simulation", "simulation_type": tech, "infrastructure_type": "docker", "time_limit": spec["minutes"] * 60,
         "max_score": 100, "is_free": bool(spec["free"]), "jira_priority": spec["priority"], "dual_terminal": False}
    d["description"] = (
        f"CONTEXT: The observability team has raised a ticket: {spec['title']}.\n\nENVIRONMENT: {ENV[tech]}\n\n"
        f"SYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the checklist must hold on what the console derives from your configuration "
        "(targets, query results, alert states, who is notified) and every constraint (nothing else broken, no security control "
        "weakened) must hold. The checklist updates as you work; nothing is checked by a marker file and one-click fix tools are disabled.\n\n"
        "LIMITATIONS: " + " ".join(limits))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = [f"Open the {prod} console from the lab toolbar and sign in ({LOGIN[tech]})"] + spec["objectives"]
    pad = " Change one thing at a time and re-check the result before the next change."
    d["hints"] = [{"order": i + 1, "cost": c, "content": t if len(t) >= 40 else t + pad} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d.update(summary=spec["summary"], estimated_minutes=spec["minutes"], xp_reward=spec["xp"], prerequisites=[f"Basic {tech} literacy"],
             tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["environment"] = {"nodes": [{"role": "primary", "os": f"FixitLab {prod} console", "hostname": "lab-primary", "ip": "127.0.0.1",
                                   "specs": "local offline lab environment"}], "pre_installed": [tech], "credentials": [{"user": "root", "password": "lab123"}]}
    d["tasks"] = [{"id": "task_1", "title": spec["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]], "reference_docs": f"{tech}-fundamentals"}
    d["limitations"] = limits
    return d


def main(only=None):
    import django
    django.setup()
    from apps.vmware_sim.monitoring_labs import LABS
    from monitoring_specs import SPECS
    LABS._load()
    n = 0
    for slug, spec in SPECS.items():
        if only and slug not in only:
            continue
        if slug not in LABS.labs:
            print("skip (no registered lab):", slug)
            continue
        lab = LABS.labs[slug]
        path = ROOT / "scenarios" / spec["tech"] / slug
        path.mkdir(parents=True, exist_ok=True)
        (path / "scenario.yaml").write_text(yaml.safe_dump(build(slug, spec, lab["tasks"], lab["limitations"]), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (path / "check.sh").write_text(STUB, encoding="utf-8")
        (path / "check.sh").chmod(0o755)
        n += 1
        print("wrote", slug)
    return n


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
