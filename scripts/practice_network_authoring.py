#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Turn the unscored labs of networking, nmap, wireshark, windows, vmware and peoplesoft into graded labs.

Each technology has a pool of independent faults (`apps/vmware_sim/<engine>_labs_practice.py`). This script gives every
unscored lab a unique combination of them, records it in `apps/vmware_sim/practice_<name>_map.py` (which the registry
reads) and writes scenario.yaml + check.sh from the same fault definitions, so the text can never describe something the
grader does not check. Rerunning it changes nothing.

    backend/.venv/bin/python scripts/practice_network_authoring.py [technology ...]
"""
from __future__ import annotations

import importlib
import os
import pathlib
import pprint
import re
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
APPS = ROOT / "backend" / "apps" / "vmware_sim"
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
COSTS = (0, 10, 25, 40, 60)
VERBS = {"learn", "build", "operate", "troubleshoot", "production", "security", "automation", "observability", "backup", "integration"}

def _fmt(step) -> str:
    return step if isinstance(step, str) else " | ".join(str(x) for x in step)


def _fmt_ws(step) -> str:
    action, payload = step
    return f"display filter: {payload['filter']}" if action == "set_display_filter" else f"record finding {payload['id']} = {payload['value']}"


def _fmt_nmap(step) -> str:
    if isinstance(step, str):
        return step
    return "record finding: " + ", ".join(f"{k}={v}" for k, v in step[1].items() if v not in (None, ""))


def _fmt_action(step) -> str:
    action, params = step
    return action + " " + ", ".join(f"{k}={v}" for k, v in params.items())


CONFIG = {
    "networking": dict(
        faults=3, family="netlab_practice", map="practice_net_map", module="netlab_labs_practice", registry="netlab_labs",
        consoles=["netlab"], simulation_type="networking",
        env="FixitLab's network lab console: routers, switches and Linux hosts. Click a device (or its tab) to open its console: "
            "IOS-style commands on routers and switches, a Linux shell on hosts. Everything you observe is computed from device "
            "configuration; nothing real is touched.",
        nodes=[{"role": "primary", "os": "FixitLab network lab", "hostname": "netlab", "ip": "127.0.0.1", "specs": "modelled topology"}],
        installed=["ip", "ping", "traceroute", "ios-cli"],
        check="""#!/usr/bin/env bash
# Graded networking lab - validation runs in-process through apps.vmware_sim.netlab_labs (validate_netlab_lab ->
# netlab_labs.LABS.validate), graded on the computed state of the network model: every task true and every constraint
# holding. This stub only satisfies the scenario file contract.
exit 0
""",
    ),
    "nmap": dict(
        faults=3, family="nmap_practice", map="practice_nmap_map", module="nmap_labs_practice", registry="nmap_labs",
        limits_name="LAB_LIMITS", consoles=["nmap"], simulation_type="nmap", fmt=_fmt_nmap,
        env="FixitLab's Nmap console on a jump host: type an nmap command or build one with the chips, read the scan output, and "
            "record your findings in the report panel. The targets are a lab network that answers the way nmap's documentation says "
            "a real one would; nothing you scan leaves the lab.",
        nodes=[{"role": "primary", "os": "FixitLab scanning lab", "hostname": "jump-host", "ip": "10.10.10.250",
                "specs": "nmap console on the lab network"}],
        installed=["nmap"],
        check="""#!/usr/bin/env bash
# Network-scanning lab: validation runs in-process through apps.vmware_sim.nmap_labs
# (validate_nmap_lab -> nmap_labs.LABS.validate), graded on the evidence of the scans the learner ran and the findings they
# recorded: every task true and every constraint (scope, no false findings, no incident) holding.
# This stub only satisfies the scenario file contract.
exit 0
""",
    ),
    "wireshark": dict(
        faults=3, family="wireshark_practice", map="practice_ws_map", module="wireshark_labs_practice", registry="wireshark_labs",
        limits_name="LIMITATIONS", consoles=["wireshark"], simulation_type="wireshark", fmt=_fmt_ws,
        env="FixitLab's Wireshark console with a capture taken on a mirror port: apply display filters, follow streams, open the "
            "Statistics windows and record what you find in the Findings panel.",
        nodes=[{"role": "primary", "os": "FixitLab capture lab", "hostname": "analyzer", "ip": "127.0.0.1", "specs": "synthetic capture"}],
        installed=["wireshark"],
        check="""#!/usr/bin/env bash
# Packet-analysis lab: validation runs in-process through apps.vmware_sim.wireshark_labs
# (validate_wireshark_lab -> wireshark_labs.LABS.validate), graded on the display filters applied and the findings recorded.
# This stub only satisfies the scenario file contract.
exit 0
""",
    ),
    "windows": dict(
        faults=3, family="windows_practice", map="practice_win_map", module="windows_labs_practice", registry="windows_labs",
        limits_name="LIMITS", simulation_type="windows", lab_mode="simulation",
        env="FixitLab's Windows Server estate for corp.fixitlab.local: DC01 (PDC emulator, DNS, DHCP), DC02, the file server FS01, "
            "the application server WIN-SRV-APP01 and workstations. Your PowerShell console is on DC01; reach another server with "
            "Invoke-Command -ComputerName <server> -ScriptBlock { ... }.",
        environment_text=True,
        check="""#!/usr/bin/env bash
# Windows Server training-model lab: validation runs in-process through apps.vmware_sim.windows_labs
# (validate_windows_lab -> windows_labs.LABS.validate), graded on the Windows Server model state: every task true and every
# constraint holding. This stub only satisfies the scenario file contract.
exit 0
""",
    ),
    "vmware": dict(
        faults=3, family="vmware_practice", map="practice_vmware_map", module="vmware_labs_practice", registry="vmware_labs_practice",
        limits_name="LIMITATIONS", simulation_type="vmware", lab_mode="simulation", fmt=_fmt_action,
        env="FixitLab's vSphere console for datacenter DC-Prod, cluster Cluster-01: the hosts esxi-01 and esxi-02, their virtual "
            "machines, datastores, networks, users, permissions and alarms.",
        environment_text=True,
        check="""#!/usr/bin/env bash
# vSphere training-model lab: validation runs in-process through apps.vmware_sim.engine.validate_vmware_lab
# (vmware_labs.validate), graded on the live inventory: every task true and every constraint holding.
# This stub only satisfies the scenario file contract.
exit 0
""",
    ),
    "peoplesoft": dict(
        faults=3, family="peoplesoft_practice", map="practice_psft_map", module="peoplesoft_labs_practice",
        registry="peoplesoft_labs", limits_name="LIMITS", simulation_type="peoplesoft", lab_mode="simulation", fmt=_fmt_action,
        env="FixitLab's PeopleSoft administration console: the PIA pages (Process Monitor, Integration Broker, Security), PSADMIN "
            "for the application server, web server and Process Scheduler domains, and a read-only SQL console.",
        environment_text=True,
        check="""#!/usr/bin/env bash
# PeopleSoft training-model lab: validation runs in-process through apps.vmware_sim.peoplesoft_engine
# (validate_peoplesoft_lab -> peoplesoft_labs.LABS.validate), graded on the administration model: every task true and every
# constraint holding. This stub only satisfies the scenario file contract.
exit 0
""",
    ),
}


# What the model covers for a series whose name promises more than it does.
NOT_MODELLED = {
    ("networking", "tls"): "TLS is modelled as which certificate and key a web server serves and whether a client accepts them: "
                           "handshakes, ciphers and certificate chains are not modelled.",
    ("networking", "packet-capture"): "tcpdump records ICMP echo traffic only; other protocols are in the Wireshark labs.",
}


def topics_of(tech: str, slug: str) -> tuple:
    words = [w for w in slug.split("-") if not w.isdigit()]
    if words[0] == "academy":
        words = words[1:]
        rest = [w for w in words if w not in (tech, "ai")]
        if rest and rest[0] in VERBS:
            rest = rest[1:]
        return tuple(rest)
    return tuple(w for w in words if w not in (tech, "lab", "win", "do"))


def sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "?", "!")) else text + "."


def build(tech: str, cfg: dict, old: dict, mods: list, title: str, ticket: str, limitations: list) -> dict:
    d = {k: v for k, v in old.items() if k not in ("is_active", "retired_reason", "lab_mode", "practice_console")}
    n = len(mods)
    difficulty = old.get("difficulty", "medium")
    minutes = max(int(old.get("estimated_minutes") or 0), 8 * n)
    summary = " ".join(sentence(m.task) for m in mods)
    shorts = [m.short for m in mods]
    fixes = " ".join(m.solution for m in mods)
    hints = [
        "Several separate faults are present. Start here: " + " ".join(f"({i}) {sentence(m.look)}" for i, m in enumerate(mods, 1)),
        "What shows each one: " + " ".join(f"({i}) {m.short}: `{m.diag}`." for i, m in enumerate(mods, 1)),
        f"Cause of fault 1: {sentence(mods[0].cause)} Still to find after that: {', '.join(shorts[1:])}.",
        "All the causes: " + " ".join(f"({i}) {sentence(m.cause)}" for i, m in enumerate(mods, 1)),
        "Full fix: " + " ".join(f"({i}) {m.solution}" for i, m in enumerate(mods, 1)),
    ]
    commands = []
    for m in mods:
        for step in m.fix:
            commands.append(cfg.get("fmt", _fmt)(step))
    d.update(
        title=title,
        category="Fix",
        difficulty=difficulty,
        graded_family=cfg["family"],
        simulation_type=cfg["simulation_type"],
        estimated_minutes=minutes,
        time_limit=minutes * 60,
        summary=summary,
        tags=sorted({tech, *[t for m in mods for t in m.topics]}),
        what_you_will_learn=[sentence(m.why) for m in mods],
        description=(
            f"CONTEXT: A ticket has been raised. {ticket}\n\n"
            f"ENVIRONMENT: {cfg['env']}\n\n"
            "SYMPTOM: " + " ".join(sentence(m.symptom) for m in mods) + "\n\n"
            f"OBJECTIVE: {summary}\n\n"
            "HOW IT IS GRADED: every task in the checklist must be true on the live state of the environment and nothing that "
            "already worked may be broken or loosened. Each task can be checked on its own.\n\n"
            "LIMITATIONS: " + " ".join(limitations)),
        initial_state=" ".join(sentence(m.symptom) for m in mods),
        objectives=[sentence(m.task) for m in mods] + ["Leave everything that already works exactly as it was."],
        hints=[{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(zip(COSTS, hints))],
        guided_mode={"authored": True, "enabled": True, "steps": [
            {"step": i, "task": m.key, "command": f"# task:{m.key}", "next_on": "task_check",
             "title": m.task if len(m.task) <= 80 else m.task[:79] + "…",
             "instruction": f"{sentence(m.look)} Press Check this task when you are done; the check reads the live state.",
             "expected_output": m.task} for i, m in enumerate(mods, 1)]},
        tasks=[{"id": "task_1", "title": title, "description": summary, "background": ticket,
                "validation": {"type": "custom_script", "script": "check.sh",
                               "error_message": "Not fixed yet: " + "; ".join(shorts) + "."}}],
        environment=cfg["env"] if cfg.get("environment_text") else {"nodes": cfg["nodes"], "pre_installed": cfg["installed"], "credentials": []},
        solution={"summary": fixes, "files_changed": [], "commands_run": commands,
                  "reference_docs": (old.get("solution") or {}).get("reference_docs") or f"{tech}-fundamentals"},
        solution_explanation="\n".join(f"{i}. {m.short[0].upper() + m.short[1:]}: {m.why} {m.solution}" for i, m in enumerate(mods, 1)),
        limitations=limitations,
    )
    if cfg.get("consoles"):
        d["consoles"] = cfg["consoles"]
    if cfg.get("lab_mode"):
        d["lab_mode"] = cfg["lab_mode"]
    return d


def run(tech: str) -> int:
    cfg = CONFIG[tech]
    scen = {}
    for path in sorted((ROOT / "scenarios" / tech).glob("*/scenario.yaml")):
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=LOADER)
        if data.get("is_active", True) is False or data.get("graded_family") == cfg["family"]:
            scen[data["slug"]] = (path, data)
    module = importlib.import_module(f"apps.vmware_sim.{cfg['module']}")
    combo = importlib.import_module("apps.vmware_sim.practice_combo")
    map_path = APPS / f"{cfg['map']}.py"
    existing = dict(getattr(module, "MAP", {}))
    labs = [(slug, topics_of(tech, slug), cfg.get("faults") or (2 if d.get("difficulty") in ("easy", "beginner") else 3)) for slug, (_, d) in scen.items()]
    mapping = combo.assign(labs, module.POOL, existing)
    kit = importlib.import_module("apps.vmware_sim.practice_kit")

    def disjoint(keys):
        res = [r for k in keys for r in module.POOL[k].res]
        return len(res) == len(set(res))

    mapping = dict(sorted(kit.retopic(mapping, module.POOL, getattr(module, "TOPICS", {}), fits=disjoint).items()))
    text = (f'"""Which faults make up each composed {tech} lab. Written by scripts/practice_network_authoring.py."""\n\n'
            f"MAP = {pprint.pformat(mapping, width=130)}\n")
    if not map_path.exists() or map_path.read_text(encoding="utf-8") != text:
        map_path.write_text(text, encoding="utf-8")
    limitations = cfg.get("limitations") or list(getattr(importlib.import_module(f"apps.vmware_sim.{cfg['registry']}"), cfg.get("limits_name", "NET_LIMITS")))
    changed = 0
    for slug, (path, old) in scen.items():
        mods = [module.POOL[k] for k in mapping[slug]]
        extra = NOT_MODELLED.get((tech, kit.series(slug)))
        data = build(tech, cfg, old, mods, combo.title_for(mods), combo.ticket_for(mods), limitations + ([extra] if extra else []))
        out = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110)
        for target, body in ((path, out), (path.parent / "check.sh", cfg["check"])):
            if not target.exists() or target.read_text(encoding="utf-8") != body:
                target.write_text(body, encoding="utf-8")
                changed += 1
        (path.parent / "check.sh").chmod(0o755)
    print(f"{tech}: {len(scen)} composed labs, {changed} files changed")
    return changed


if __name__ == "__main__":
    import django
    django.setup()
    for name in (sys.argv[1:] or list(CONFIG)):
        run(name)
