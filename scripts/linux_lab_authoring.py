#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the graded Linux and shell-script labs from the lab registry.

The lab text (title, ticket, objectives, hints, limitations ...) lives next to the grader in
`backend/apps/labs/provisioner/simulation/linux_labs.py`, `linux_labs2.py` and `linux_script_labs.py`, so what the
learner reads can never describe a task the grader does not check.  The per-task guided steps ("Check this task")
come straight from `Lab.tasks`.

    backend/.venv/bin/python scripts/linux_lab_authoring.py            # all labs
    backend/.venv/bin/python scripts/linux_lab_authoring.py lx-sudoers-syntax
"""
from __future__ import annotations

import os
import pathlib
import re
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

TECH_BASE = {
    "linux": {"os": "FixitLab RHEL 9 host", "pre": ["bash", "coreutils", "systemctl", "journalctl", "firewall-cmd", "dnf"],
              "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy"},
    "rhel-linux": {"os": "FixitLab RHEL 9 host", "pre": ["bash", "coreutils", "systemctl", "journalctl", "firewall-cmd", "dnf"],
                   "tutorial": "rhel-linux-zero-hero", "prereq": "Basic Linux command-line literacy"},
    "fde": {"os": "FixitLab RHEL 9 host", "pre": ["bash", "coreutils", "systemctl", "journalctl", "firewall-cmd", "logrotate"],
            "tutorial": "linux-zero-hero", "prereq": "Comfortable with systemd and file permissions"},
    "shell-script": {"os": "FixitLab bash lab host", "pre": ["bash", "coreutils", "awk", "sed", "grep", "find"],
                     "tutorial": "bash-shell-zero-hero", "prereq": "Basic shell script literacy"},
}
BANNED = [(re.compile(r"\bsimulated\b", re.I), "modelled"), (re.compile(r"\bsimulation\b", re.I), "model"),
          (re.compile(r"\bsimulator\b", re.I), "training host"), (re.compile(r"\bmock\b", re.I), "stand-in"),
          (re.compile(r"\bfake\b", re.I), "pretend"), (re.compile(r"\bdemo\b", re.I), "example")]


def clean(text: str) -> str:
    for rx, rep in BANNED:
        text = rx.sub(rep, text)
    return text


def guided_steps(tasks) -> list:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t.text if len(t.text) <= 80 else t.text[:79] + "…"
        steps.append({"step": i, "task": t.id, "command": f"# task:{t.id}", "next_on": "task_check", "title": title,
                      "instruction": f"{t.text}. Work in the terminal, then press Check this task; the check reads the live state of the host.",
                      "expected_output": t.text})
    return steps


def command_lines(lab) -> list:
    """``solution.commands_run``: the commands themselves (never the explanation), as the revealed solution shows them."""
    from apps.labs.shown_solution import fix_lines

    return fix_lines(lab)[0]


# Labs whose reboot needs an approved change request (apps.itsm.change).
CHANGE_CONTROLLED = {
    "lx-persist-unit-no-install", "lx-fstab-new-disk-check", "lx-journal-persistent-logs", "lx-persist-runtime-vs-saved",
    "lx-persist-tmp-spool-lost", "lx-persist-volatile-paths-unit", "lx-swap-file-persistent", "lx-limits-systemd-nofile",
    "lx-sysctl-hardening-persist", "lx-timer-calendar-persistent",
}
# Vulnerability labs: the patch itself (and any reboot) needs the approved change.
CHANGE_ACTIONS = {
    "lx-cve-openssl-restart": ["patch"], "lx-cve-core-update": ["patch", "reboot"], "lx-cve-sudo-advisory": ["patch"],
}
PATCH_OBJECTIVE = ("Change control: before patching or rebooting, raise a change request on the Ticket tab, get CAB "
                   "approval and start the implementation")
CHANGE_OBJECTIVE = ("Change control: before any reboot, raise a change request on the Ticket tab, get CAB approval "
                    "and start the implementation")


def build(lab) -> dict:
    base = TECH_BASE[lab.tech]
    is_script = lab.script is not None
    host = lab.hostname
    desc = (f"CONTEXT: {lab.ticket}\n\n"
            f"ENVIRONMENT: One {base['os']} (hostname {host}). You are {'student, working in /home/student/lab' if is_script else 'root'} on a "
            f"training host that behaves like a real server; there is no other machine to log in to.\n\n"
            f"SYMPTOM: {lab.symptom}\n\n"
            f"OBJECTIVE: {lab.summary}\n\n"
            f"HOW IT IS GRADED: every task in the checklist must be true"
            + (" when your script is run for real against hidden test inputs (new inputs every session), " if is_script else
               " on the live state of the host (parsed unit files, permissions, disk accounting, firewall zones, labels ...), ")
            + "and the collateral-damage constraint must still hold. The checklist updates as you work and each task can be checked "
              "on its own. Nothing is graded by looking for a marker or a magic string.\n\n"
            f"LIMITATIONS: {' '.join(lab.limits)}")
    d = {
        "title": lab.title, "slug": lab.slug, "technology": lab.tech, "category": "Fix", "difficulty": lab.difficulty,
        "scenario_type": "fix", "lab_mode": "simulation", "simulation_type": "rhel", "time_limit": lab.minutes * 60, "max_score": 100,
        "is_free": lab.difficulty == "easy", "infrastructure_type": "docker", "jira_priority": lab.priority, "dual_terminal": False,
        "description": clean(desc), "objectives": [clean(o) for o in lab.objectives], "initial_state": clean(lab.symptom),
        "hints": [{"order": i + 1, "cost": c, "content": clean(t)} for i, (c, t) in enumerate(lab.hints)],
        "summary": clean(lab.summary), "estimated_minutes": lab.minutes, "xp_reward": lab.xp,
        "prerequisites": [base["prereq"]], "tags": lab.tags, "linked_tutorial": base["tutorial"],
        "what_you_will_learn": lab.learn,
        "environment": {"nodes": [{"role": "primary", "os": base["os"], "hostname": host, "ip": "10.20.0.15", "specs": "training host"}],
                        "pre_installed": base["pre"],
                        "credentials": [{"user": "student" if is_script else "root", "password": "lab123"}]},
        "tasks": [{"id": "task_1", "title": lab.title, "description": clean(lab.summary), "background": clean(lab.symptom),
                   "validation": {"type": "custom_script", "script": "check.sh",
                                  "error_message": "The checklist shows which task is not done yet; the host state decides, not a marker."}}],
        "solution": {"summary": clean(lab.solution.split(" Commands: ")[0]), "files_changed": [],
                     "commands_run": command_lines(lab), "reference_docs": base["tutorial"]},
        "guided_mode": {"authored": True, "enabled": True, "steps": guided_steps(lab.tasks)},
        "limitations": [clean(x) for x in lab.limits],
    }
    d["solution_explanation"] = "\n".join([clean(lab.solution.split(" Commands: ")[0]), "", "Commands:",
                                          *d["solution"]["commands_run"]])
    if lab.slug.startswith("lx-virt-"):
        add_walkthrough(d, lab)
    if lab.slug in CHANGE_CONTROLLED:
        d["objectives"].append(CHANGE_OBJECTIVE)
        d.update(itsm_enabled=True, itsm_ticket_type="incident",
                 itsm_config={"assignment_group": "app", "change_required": ["reboot"]})
    if lab.slug in CHANGE_ACTIONS:
        d["objectives"].append(PATCH_OBJECTIVE)
        d.update(itsm_enabled=True, itsm_ticket_type="incident",
                 itsm_config={"assignment_group": "app", "change_required": CHANGE_ACTIONS[lab.slug]})
    return d


def add_walkthrough(d: dict, lab) -> None:
    """KVM labs: the real commands of the documented fix and the output they leave behind."""
    from apps.labs.provisioner.simulation.kvm_labs import transcript
    seen = transcript(lab.slug)
    d["solution"]["commands_run"] = list(lab.fix)
    d["solution"]["expected_output"] = seen
    d["solution_explanation"] = "\n".join([lab.solution, "", "Commands:", *lab.fix, "", "Expected output afterwards:", seen])
    d["guided_mode"]["steps"][-1]["expected_output"] = f"{lab.tasks[-1].text}\n{seen}"
    d["environment"]["pre_installed"] = ["virsh", "qemu-img", "cloud-localds", "nmcli", "ip", "systemctl"]
    d["linked_tutorial"] = d["solution"]["reference_docs"] = "linux-zero-hero"


def stub(lab) -> str:
    return (f"#!/usr/bin/env bash\n# {lab.slug}: graded in-process (SimulationProvisioner.run_validation -> linux_labs.validate_linux_lab).\n"
            f"# {'Runs the learner script against hidden inputs in the script sandbox' if lab.script else 'Reads the live host state'}; "
            "this file only satisfies the scenario file contract.\nexit 0\n")


def main(only: set | None = None) -> int:
    import django
    django.setup()
    from apps.labs.provisioner.simulation.linux_labs import LABS
    wrote = 0
    for slug, lab in LABS.items():
        if only and slug not in only:
            continue
        d = ROOT / "scenarios" / lab.tech / slug
        d.mkdir(parents=True, exist_ok=True)
        (d / "scenario.yaml").write_text(yaml.safe_dump(build(lab), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (d / "check.sh").write_text(stub(lab), encoding="utf-8")
        (d / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", d.relative_to(ROOT))
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
