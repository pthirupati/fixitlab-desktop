#!/usr/bin/env python3
"""Write the scenario folders of the NVIDIA (scenarios/gpu/nv-*) and AMD (scenarios/amd/amd-*) lifecycle labs.

The words come from apps/vmware_sim/gpu_vendor_specs.py (read as a literal, nothing is imported).
Run from anywhere: ``python3 scripts/gpu_vendor_lab_authoring.py``.
"""

import ast
import pathlib

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPECS_FILE = ROOT / "backend/apps/vmware_sim/gpu_vendor_specs.py"
HONESTY = ("No GPU exists behind this lab. Every temperature, clock, power, memory, bandwidth and latency figure is "
           "computed by a small deterministic model from the node state, never measured; do not use these numbers to "
           "size or tune real hardware.")
CHECK = """#!/usr/bin/env bash
# GPU / AI-infrastructure training-model lab: validation runs in-process through apps.vmware_sim.gpu_labs
# (validate_gpu_lab -> gpu_labs.LABS.validate), graded on the modelled GPU node's state: every task true and every
# constraint holding. This stub only satisfies the scenario file contract.
exit 0
"""
TIME = {"easy": (1200, 120, 20), "medium": (1800, 180, 30), "hard": (2700, 260, 45)}


def specs():
    for node in ast.parse(SPECS_FILE.read_text()).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "SPECS":
            return ast.literal_eval(node.value)
    raise SystemExit("SPECS not found")


def document(slug, spec):
    amd = slug.startswith("amd-")
    vendor = "AMD ROCm" if amd else "NVIDIA"
    limit, xp, minutes = TIME[spec["difficulty"]]
    tasks = spec["tasks"]
    summary = "; ".join(t[1] for t in tasks) + "."
    listing = "\n".join(f"{i}. {line}" for i, line in enumerate(spec["solution"], 1))
    return {
        "title": spec["title"], "slug": slug, "technology": "amd" if amd else "gpu", "category": "Operate",
        "scenario_type": "fix", "difficulty": spec["difficulty"], "lab_mode": "simulation",
        "simulation_type": "gpu", "infrastructure_type": "docker", "time_limit": limit, "max_score": 100,
        "is_free": False, "jira_priority": "High", "dual_terminal": False,
        "description": (f"CONTEXT: {spec['ticket']}\n\nENVIRONMENT: A simulated {vendor} GPU server reached through the "
                        "lab terminal (typed commands, real command grammar): gpu-node-07, Ubuntu 22.04, Docker and a "
                        "single-node Kubernetes. A live checklist shows each task as the node reaches that state.\n\n"
                        "HOW IT IS GRADED: every task in the checklist must be true on the live state of the node and "
                        "every constraint must hold. Nothing is checked by a marker file.\n\n"
                        f"LIMITATIONS: {HONESTY} {' '.join(spec['limitations'])}"),
        "initial_state": spec["ticket"],
        "objectives": [t[1] for t in tasks] if len(tasks) >= 3 else [t[1] for t in tasks] + ["Verify the result on the node"],
        "hints": [{"order": i, "cost": (0, 10, 25, 40, 60)[i - 1], "content": h} for i, h in enumerate(spec["hints"], 1)],
        "summary": summary, "estimated_minutes": minutes, "xp_reward": xp,
        "prerequisites": ["Basic Linux command line (running commands and reading their output)"],
        "tags": ["fix", "hands-on", "gpu", "amd" if amd else "nvidia", *slug.split("-")[1:3]],
        "linked_tutorial": "gpu-nvidia-zero-hero",
        "what_you_will_learn": [t[1] for t in tasks][:3],
        "environment": {
            "nodes": [{"role": "primary", "os": "Ubuntu 22.04 GPU node (modelled)", "hostname": "gpu-node-07",
                       "ip": "127.0.0.1", "specs": "local offline lab environment"}],
            "pre_installed": ["amd-smi" if amd else "nvidia-smi", "docker", "kubectl", "systemctl"],
            "credentials": [{"user": "root", "password": "lab123"}],
        },
        "tasks": [{"id": "task_1", "title": spec["title"], "description": summary, "background": spec["ticket"],
                   "validation": {"type": "custom_script", "script": "check.sh",
                                  "error_message": "At least one checklist task or constraint does not hold on the node yet."}}],
        "solution": {"summary": "; ".join(spec["solution"]), "files_changed": [], "commands_run": spec["solution"],
                     "reference_docs": "gpu-fundamentals"},
        "consoles": ["gpu", "terminal"],
        "guided_mode": {"authored": True, "enabled": True, "steps": [
            {"step": i, "task": key, "command": f"# task:{key}", "next_on": "task_check", "title": title,
             "instruction": f"{how} Press Check this task when you are done; the check reads the live state of the node.",
             "expected_output": title}
            for i, (key, title, how) in enumerate(tasks, 1)]},
        "limitations": [HONESTY, *spec["limitations"]],
        "solution_explanation": f"Reference solution, in order:\n\n{listing}",
    }


def main():
    for slug, spec in specs().items():
        folder = ROOT / "scenarios" / ("amd" if slug.startswith("amd-") else "gpu") / slug
        folder.mkdir(parents=True, exist_ok=True)
        text = yaml.safe_dump(document(slug, spec), sort_keys=False, allow_unicode=True, width=110)
        (folder / "scenario.yaml").write_text(text)
        check = folder / "check.sh"
        check.write_text(CHECK)
        check.chmod(0o755)
        print(folder.relative_to(ROOT))


if __name__ == "__main__":
    main()
