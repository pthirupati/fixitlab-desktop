#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Turn the cloud practice labs (aws, azure, gcp, openstack, terraform) into composed graded labs.

    backend/.venv/bin/python scripts/practice_cloud_authoring.py [tech ...]

For every practice lab it picks a combination of 2 or 3 faults from `apps/vmware_sim/<tech>_practice_faults.py`, records
it in `apps/vmware_sim/<tech>_practice_map.py` (existing choices are kept) and writes scenario.yaml + check.sh from the
same fault definitions the grader uses. Running it again changes nothing.
"""
from __future__ import annotations

import importlib
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SIM = ROOT / "backend" / "apps" / "vmware_sim"
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

TECHS = {
    "aws": {
        "team": "cloud operations", "clash": (),
        "env": "FixitLab's offline AWS practice account (us-east-1, account 123456789012). Use the AWS console or the lab terminal. No real AWS API is called.",
    },
    "azure": {
        "team": "Azure platform", "clash": (),
        "env": "FixitLab's offline Azure subscription (resource group rg-fixitlab-prod, East US). Sign in to the portal in the lab console or use az there. No real Azure API is called.",
    },
    "gcp": {
        "team": "Google Cloud platform", "clash": (),
        "env": "FixitLab's offline Google Cloud project. Use the Cloud console in the lab or gcloud there. No real Google API is called.",
    },
    "openstack": {
        "team": "private cloud", "clash": (),
        "env": "FixitLab's offline OpenStack cloud. Use Horizon in the lab or the openstack CLI there. No real cloud is contacted.",
    },
    "terraform": {
        "team": "platform", "clash": (),
        "env": "FixitLab's Terraform workspace: the HCL files in the editor, a Terraform CLI console and a modelled AWS account.",
    },
}


class NoAlias(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def stub(tech: str) -> str:
    return (f"#!/usr/bin/env bash\n# {tech} training-model lab: validation runs in-process through apps.vmware_sim.{tech}_labs_practice,\n"
            "# graded on the engine state: every task true and every constraint holding. This stub only satisfies the scenario\n"
            "# file contract.\nexit 0\n")


def build(tech: str, slug: str, old: dict, faults: list, kit, limits: list[str]) -> dict:
    cfg = TECHS[tech]
    t = kit.texts(slug, faults)
    d = dict(old)
    n = len(faults)
    minutes = 12 * n
    d.update(title=t["title"], summary=t["summary"], time_limit=minutes * 120, estimated_minutes=minutes)
    d["simulation_type"] = tech
    d["graded_family"] = f"{tech}_practice"
    d["description"] = (
        f"CONTEXT: The {cfg['team']} team has raised a ticket with {n} separate problems.\n\n"
        f"ENVIRONMENT: {cfg['env']}\n\n"
        f"SYMPTOM: {t['ticket']}\n\nOBJECTIVE: {' '.join(x['text'] for x in t['tasks'])}\n\n"
        "HOW IT IS GRADED: every task in the lab's checklist must be true on the simulated environment and nothing else may be "
        "damaged or opened up on the way. Each task can be checked on its own; nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(limits))
    d["initial_state"] = t["ticket"]
    d["objectives"] = [x["text"] for x in t["tasks"]]
    d["what_you_will_learn"] = [f.cause for f in faults]
    d["hints"] = [dict(h) for h in t["hints"]]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": [
        {"step": i, "task": x["id"], "command": f"# task:{x['id']}", "next_on": "task_check",
         "title": x["text"] if len(x["text"]) <= 80 else x["text"][:79] + "…",
         "instruction": f"{x['do']} Press Check this task when you are done; the check reads the live state.",
         "expected_output": x["text"]} for i, x in enumerate(t["tasks"], 1)]}
    d["tasks"] = [{"id": "task_1", "title": t["title"], "description": t["summary"], "background": t["ticket"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": "Not every task is complete yet."}}]
    d["solution"] = {"summary": t["solution"], "files_changed": [], "commands_run": [kit.command_text(s) for f in faults for s in f.fix],
                     "reference_docs": (old.get("solution") or {}).get("reference_docs") or f"{tech}-fundamentals"}
    d["solution_explanation"] = t["explanation"]
    d["limitations"] = list(limits)
    for key in ("is_active", "retired_reason", "validation_script"):
        d.pop(key, None)
    return d


def write(path: pathlib.Path, text: str) -> int:
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return 0
    path.write_text(text, encoding="utf-8")
    return 1


# Left as practice labs: the slug routes to the vSphere engine and the Terraform provider model has no vSphere resources.
SKIP = {"terraform-vmware-vm-clone-from-template"}


def plant_named(kit, mapping: dict, faults: dict, topics: dict, clash: tuple) -> dict:
    """A lab of a series without a TOPICS entry gets one fault tagged with the series name, if it has none."""
    out = dict(mapping)
    for slug in sorted(out):
        name = kit.series(slug)
        named = [k for k, f in faults.items() if name in f.topics]
        if not name or name in topics or not named or any(k in named for k in out[slug]):
            continue
        used = {frozenset(v) for s, v in out.items() if s != slug}
        for combo in ([n, *out[slug][:i], *out[slug][i + 1:]] for i in reversed(range(len(out[slug]))) for n in named):
            found = frozenset(combo)
            if found not in used and not any(frozenset(c) <= found for c in clash) and any(faults[k].keep for k in combo):
                out[slug] = combo
                break
        else:
            raise ValueError(f"{slug}: no unused combination with a {name} fault")
    return out


def run(tech: str) -> None:
    kit = importlib.import_module("apps.vmware_sim.practice_kit")
    difficulty = importlib.import_module("apps.vmware_sim.practice_difficulty")
    faults = importlib.import_module(f"apps.vmware_sim.{tech}_practice_faults").BY_KEY
    map_path = SIM / f"{tech}_practice_map.py"
    ns: dict = {}
    if map_path.exists():
        exec(compile(map_path.read_text(), str(map_path), "exec"), ns)
    scen = {}
    for f in sorted((ROOT / "scenarios" / tech).glob("*/scenario.yaml")):
        d = yaml.load(f.read_text(encoding="utf-8"), Loader=LOADER)
        if d["slug"] in SKIP:
            continue
        if d.get("retired_reason") or d.get("graded_family") == f"{tech}_practice":
            scen[d["slug"]] = (f, d)
    mapping = kit.assign([(s, d.get("difficulty") or "medium") for s, (_, d) in scen.items()], faults,
                         {s: k for s, k in (ns.get("MAP") or {}).items() if s in scen}, TECHS[tech]["clash"])
    module = importlib.import_module(f"apps.vmware_sim.{tech}_practice_faults")
    mapping = kit.retopic(mapping, faults, getattr(module, "TOPICS", {}), TECHS[tech]["clash"])
    if tech == "aws":
        mapping = plant_named(kit, mapping, faults, getattr(module, "TOPICS", {}), TECHS[tech]["clash"])
    head = f'"""Which faults each composed {tech} lab plants (written by scripts/practice_cloud_authoring.py)."""\n\nMAP: dict[str, list[str]] = {{\n'
    changed = write(map_path, head + "".join(f'    "{s}": {mapping[s]},\n'.replace("'", '"') for s in sorted(mapping)) + "}\n")
    ns = {}
    exec(compile((SIM / f"{tech}_labs_practice.py").read_text().split("LIMITS = ")[1].split("\n\n")[0].join(("LIMITS = ", "")), "limits", "exec"), ns)
    for slug, (path, old) in scen.items():
        d = build(tech, slug, old, [faults[k] for k in mapping[slug]], kit, ns["LIMITS"])
        d["difficulty"] = difficulty.level(tech, mapping[slug])
        changed += write(path, yaml.dump(d, Dumper=NoAlias, sort_keys=False, allow_unicode=True, width=110))
        check = path.parent / "check.sh"
        changed += write(check, stub(tech))
        check.chmod(0o755)
    print(f"{tech}: {len(scen)} labs, {len({frozenset(k) for k in mapping.values()})} distinct combinations, {len(faults)} faults, {changed} files changed")


if __name__ == "__main__":
    for name in sys.argv[1:] or list(TECHS):
        if (SIM / f"{name}_practice_faults.py").exists():
            run(name)
