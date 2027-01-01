#!/usr/bin/env python3
"""Write the scenario folders of the topic labs: terminal labs (backend/apps/labs/tracks/dev_*.py) and coding labs
(scripts/dev_coding_*.py).

    backend/.venv/bin/python scripts/dev_lab_authoring.py

Idempotent; writes only those labs.  Proof that each fails untouched and passes with its fix:
backend/tests/test_linux_wave2_labs.py (terminal) and backend/tests/test_topic_code_labs.py (coding).
"""
from __future__ import annotations

import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

import dev_coding_common as coding  # noqa: E402

TUTORIALS = {
    "ansible": "ansible-automation-zero-hero", "devops": "devops-engineering-zero-hero", "devsecops-supplychain": "devsecops-zero-hero",
    "docker": "docker-containers-zero-hero", "gitops": "argocd-gitops-zero-hero", "grafana": "grafana-visualization-zero-hero",
    "java": "java-zero-hero", "mysql": "mysql-dba-zero-hero", "nmap": "nmap-zero-hero", "opentelemetry": "jaeger-tracing-zero-hero",
    "peoplesoft": "peoplesoft-zero-hero", "postgresql": "postgresql-dba-zero-hero", "prometheus": "prometheus-grafana-zero-hero",
    "security": "cybersecurity-zero-hero", "service-mesh": "kubernetes-deep-zero-hero", "shell-script": "bash-shell-zero-hero",
    "soc": "soc-operations-zero-hero", "wireshark": "wireshark-zero-hero",
}
PRIORITY = {"easy": "Low", "medium": "Medium", "hard": "High"}
MINUTES = {"easy": 15, "medium": 25, "hard": 35}
XP = {"easy": 150, "medium": 220, "hard": 300}


def terminal(lab) -> dict:
    import linux_lab_authoring as base
    from apps.labs.tracks import devkit

    info = devkit.INFO[lab.slug]
    base.TECH_BASE[lab.tech] = {"os": "FixitLab build host", "pre": ["bash", *info["tools"]], "tutorial": TUTORIALS[lab.tech],
                                "prereq": "Basic Linux command-line literacy"}
    doc = base.build(lab)
    doc["description"] = doc["description"].replace("on the live state of the host (parsed unit files, permissions, disk accounting, firewall zones, labels ...)",
                                                    f"on the files in {info['root']}, read the way the lab's tools read them")
    # the objective says what must be true at the end, not the symptom a second time
    goal = "; ".join(o.rstrip(".") for o in lab.objectives) + "."
    doc["description"] = doc["description"].replace(f"OBJECTIVE: {doc['tasks'][0]['description']}\n", f"OBJECTIVE: Make each of these true: {goal}\n")
    return doc


def code_lab(lab: dict) -> dict:
    file, language, runtime, tutorial, editor = coding.SHAPES[lab["tech"]]
    how = "Your code runs for real against visible and hidden behaviour checks."
    limits = f"\n\nLIMITATIONS: {lab['limits']}" if lab["limits"] else ""
    reference = f"Reference solution ({file}):\n{lab['solution']}"
    spec = {"language": language, "entrypoint": file, "kind": "fix", "instructions": f"{lab['task']}\n\nEdit {file}. {how} Then press Check Solution.\n",
            "files": [{"path": file, "content": lab["starter"], "readonly": False}],
            "visible_tests": [{"name": n, "code": c} for n, c in lab["visible"]],
            "hidden_tests": [{"name": n, "code": c} for n, c in lab["hidden"]], "timeout": 15}
    if runtime:
        spec["runtime"] = runtime
    hints = [*lab["hints"], reference.rstrip()]
    return {
        "title": lab["title"], "slug": lab["slug"], "technology": lab["tech"], "category": "Fix", "difficulty": lab["difficulty"],
        "scenario_type": "fix", "lab_mode": "simulation", "simulation_type": "python" if language == "python" else lab["tech"],
        "coding_mode": True, "time_limit": MINUTES[lab["difficulty"]] * 60 + 600, "max_score": 100, "is_free": lab["difficulty"] == "easy",
        "jira_priority": PRIORITY[lab["difficulty"]],
        "description": (f"CONTEXT: {lab['ticket']}\n\nENVIRONMENT: {editor}; no network, account or API key is needed.\n\n"
                        f"SYMPTOM / STARTING STATE: {lab['ticket']}\n\nOBJECTIVE: {lab['task']}\n\n"
                        f"VERIFY: Check Solution runs behaviour checks, including hidden ones. Any correct solution passes.{limits}\n"),
        "objectives": [lab["task"].split(". ")[0].rstrip(".") + ".", "Pass the visible checks with Run", "Pass the hidden checks with Check Solution"],
        "initial_state": lab["ticket"],
        "hints": [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(zip((0, 10, 25, 40, 60), hints))],
        "coding_spec": spec, "summary": lab["title"], "estimated_minutes": MINUTES[lab["difficulty"]], "xp_reward": XP[lab["difficulty"]],
        "prerequisites": [f"Basic {lab['tech']} literacy"], "tags": [lab["tech"], *lab["slug"].split("-")[1:3]], "linked_tutorial": tutorial,
        "what_you_will_learn": lab["learn"],
        "environment": {"nodes": [{"role": "primary", "os": "FixitLab code editor", "hostname": "lab-primary", "ip": "127.0.0.1", "specs": "local offline lab environment"}],
                        "pre_installed": ["python3" if language == "python" else "node"], "credentials": [{"user": "root", "password": "lab123"}]},
        "tasks": [{"id": "task_1", "title": lab["title"], "description": lab["task"].split(". ")[0], "background": lab["ticket"],
                   "validation": {"type": "custom_script", "script": "hidden_tests", "error_message": "Some checks still fail: compare the task with what your code does."}}],
        "solution_explanation": reference,
        "solution": {"summary": f"The change is in {file}: {lab['hints'][-1]}", "files_changed": [file], "commands_run": [], "reference_docs": ""},
    }


def write(doc: dict, check: str) -> None:
    folder = ROOT / "scenarios" / doc["technology"] / doc["slug"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scenario.yaml").write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
    (folder / "check.sh").write_text(check, encoding="utf-8")
    (folder / "check.sh").chmod(0o755)


def main() -> None:
    import django
    django.setup()
    import linux_lab_authoring as base
    from apps.labs.provisioner.simulation.linux_labs import LABS
    from apps.labs.tracks import devkit

    for slug in devkit.SLUGS:
        doc = terminal(LABS[slug])
        doc["tags"] = [*doc["tags"], "terminal-lab"]  # LabRunner keeps the terminal as the primary surface
        write(doc, base.stub(LABS[slug]))
    for lab in coding.load():
        write(code_lab(lab), f"#!/usr/bin/env bash\n# {lab['slug']}: coding_mode lab, graded by hidden_tests via /code-validate/\nexit 0\n")
    print(f"wrote {len(devkit.SLUGS)} terminal labs and {len(coding.load())} coding labs")


if __name__ == "__main__":
    main()
