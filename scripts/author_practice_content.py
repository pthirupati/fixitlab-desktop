#!/usr/bin/env python3
"""Write the learner text of the practice (unscored) labs so statement, hints and solution agree.

    backend/.venv/bin/python scripts/author_practice_content.py [--check]

Practice labs are the ones shipped ``is_active: false`` with a ``retired_reason``. Their text used to be generated from
keyword templates (an MTU lab hinting at sshd, a "documented fix" documented nowhere). This rewrites title numbering,
description, objectives, hints and solution from two tables in ``scripts/practice_content/``:

* ``topics_*.txt``: per technology and topic, what to look at and the commands that show it;
* ``fixes.txt``: per lab, the setting that "Apply the documented fix in <file>" refers to;
* ``rules.txt``: for one-off labs, the evidence commands that belong to the problem the lab describes;
* ``terminal.txt``: table entries the practice terminal does not model, mapped to a terminal command, a command for the
  lab's console or a step in the console.

``solution.commands_run`` holds terminal commands only; console commands and steps are listed separately.

Deterministic and safe to run again. ``--check`` writes nothing and fails if a file is out of date.
"""
from __future__ import annotations

import argparse
import collections
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "scenarios"
CONTENT = ROOT / "scripts" / "practice_content"
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
DUMPER = getattr(yaml, "CSafeDumper", yaml.SafeDumper)

NAMES = {
    "ai-infra": "AI Infrastructure", "ai-ml": "AI & Machine Learning", "ansible": "Ansible", "aws": "AWS",
    "azure": "Microsoft Azure", "baremetal": "Bare Metal & IPMI", "commvault": "Commvault", "database": "Database",
    "datacenter": "Data Center", "dellemc": "Dell EMC PowerMax", "devops": "DevOps",
    "devsecops-supplychain": "DevSecOps Supply Chain", "docker": "Docker", "gcp": "Google Cloud", "gitops": "GitOps",
    "gpu": "NVIDIA GPU & CUDA", "grafana": "Grafana", "html": "HTML & Web Servers", "java": "Java",
    "kubernetes": "Kubernetes", "linux": "Linux", "mysql": "MySQL", "netapp": "NetApp ONTAP",
    "networking": "Networking", "nmap": "Nmap", "nodejs": "Node.js", "openstack": "OpenStack",
    "opentelemetry": "OpenTelemetry", "peoplesoft": "PeopleSoft", "postgresql": "PostgreSQL",
    "prometheus": "Prometheus", "prompt-engineering": "Prompt Engineering", "react": "React",
    "rhel-linux": "RHEL Linux", "security": "Security", "service-mesh": "Service Mesh",
    "shell-script": "Shell Scripting", "soc": "SOC / SIEM", "sqlite": "SQLite", "terraform": "Terraform",
    "vmware": "VMware vSphere", "windows": "Windows Server", "wireshark": "Wireshark",
}

# title variant -> (what this session is for, what to write down)
MODES = {
    "learn": ("Learn how it works by reading the current state.", "Write down what normal looks like."),
    "build": ("Find what already exists and what you would have to create.", "Write down the pieces you would add."),
    "operate": ("Do the checks an operator does at the start of a shift.", "Write down which values you would watch."),
    "troubleshoot": ("Treat it as a ticket: collect evidence in order before forming a theory.",
                     "Write down your theory and the one output that supports it."),
    "security": ("Look for more access, exposure or secrets than the job needs.", "Write down anything you would tighten."),
    "integration": ("Find what this depends on and what depends on it.", "Write down each dependency you can see."),
    "backup": ("Capture the current state so it could be restored after a change.",
               "Write down what you would save and how you would restore it."),
    "production": ("Decide whether this is ready for production.", "Write down what is missing before you would sign off."),
    "automation": ("Turn the manual checks into a repeatable list.", "Write down the commands you would put in a script."),
    "observability": ("Decide what you would monitor and alert on.", "Write down the signal and threshold you would use."),
    "project": ("Work through the area end to end.", "Write down a short summary of what you found."),
}
SUFFIX_MODE = {
    "learn lab": "learn", "fundamentals lab": "learn", "build lab": "build", "build from scratch": "build",
    "operate lab": "operate", "daily operations": "operate", "troubleshoot lab": "troubleshoot",
    "troubleshooting drill": "troubleshoot", "security lab": "security", "security practice": "security",
    "integration lab": "integration", "backup lab": "backup", "backup and recovery": "backup",
    "production lab": "production", "production readiness": "production", "automation lab": "automation",
    "automation practice": "automation", "observability lab": "observability", "observability practice": "observability",
}
VERB_MODE = {
    "Repair": "troubleshoot", "Diagnose": "troubleshoot", "Debug": "troubleshoot", "Restore": "backup",
    "Migrate": "project", "Refactor": "project", "Harden": "security", "Secure": "security", "Patch": "security",
    "Automate": "automation", "Monitor": "observability", "Validate": "production", "Optimize": "operate",
    "Tune": "operate", "Scale": "operate", "Configure": "build",
}
GENERIC_TITLE = re.compile(r"^(%s) (\S+) (.+?) \(lab (\d+)\)$" % "|".join(VERB_MODE))
SET_SUFFIX = re.compile(r" \(set \d+\)$")
PATH = re.compile(r"(?<![\w.])/(?:[\w.-]+/)*[\w.-]+\.[\w-]+|(?<![\w.])/etc/(?:[\w.-]+/)*[\w-]+")
# commands an objective may spell out; anything with a placeholder is left to the text
SPELLED = re.compile(r"`([^`<>]+)`")
TEMPLATE_HINT = re.compile(r"^(ORIENT|APPROACH|WHICH TOOL|NARROW DOWN|NEAR-SOLUTION)\b")


def load_topics() -> tuple[dict, dict]:
    academy: dict = collections.defaultdict(dict)
    generic: dict = collections.defaultdict(dict)
    for path in sorted(CONTENT.glob("topics_*.txt")):
        table = generic if path.name == "topics_generic.txt" else academy
        tech = ""
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("@"):
                tech = line[1:]
            elif line:
                topic, focus, cmds = line.split("|", 2)
                table[tech][topic] = (focus, cmds.split(";;"))
    return academy, generic


def load_fixes() -> dict:
    out = {}
    for line in (CONTENT / "fixes.txt").read_text(encoding="utf-8").splitlines():
        slug, fix = line.split("|", 1)
        out[slug] = fix.replace("\\n", "\n")
    return out


def load_rules() -> dict:
    out: dict = collections.defaultdict(list)
    tech = "*"
    for line in (CONTENT / "rules.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("@"):
            tech = line[1:]
        elif line and not line.startswith("#"):
            pattern, cmds = line.split("=>", 1)
            out[tech].append((None if pattern == "." else re.compile(r"(?<![a-z])(?:" + pattern + ")"), cmds.split(";;")))
    return out


def evidence(rules: dict, tech: str, text: str, target: str) -> list[str]:
    """Commands of the first two rules that match the lab's own words; the technology's catch-all when none does."""
    table = rules.get(tech) or []
    found = [cmds for pattern, cmds in table if pattern and pattern.search(text)][:2]
    found = found or [cmds for pattern, cmds in table if pattern is None]
    picked = [c for cmds in found for c in cmds]
    return [c.replace("{file}", target) for c in picked if target or "{file}" not in c]


def load_terminal() -> dict:
    out = {}
    for line in (CONTENT / "terminal.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            tech, rest = line.split("|", 1)
            # the entry and its replacement may both contain a shell pipe; the separator is the pipe without spaces
            entry, actual = re.split(r"(?<! )\|(?! )", rest, maxsplit=1)
            out[(tech, entry)] = actual
    return out


# consoles that run typed commands, and where the learner types them
SHELLS = {"nmap": "In the Nmap console, run", "openstack": "In the OpenStack console's Cloud shell (sign in first), run",
          "windows": "In PowerShell in the Windows console, run"}


def adapt(tech: str, entries: list[str], table: dict) -> list[str]:
    """The table entries as the learner can really carry them out in this technology's lab."""
    out = []
    for entry in entries:
        step = table.get((tech, entry)) or table.get(("*", entry)) or entry
        if tech == "nmap" and step.removeprefix("cli:").startswith("nmap "):       # nmap lives in its console
            step = step.removeprefix("cli:").replace("localhost", "10.10.10.10").replace("127.0.0.1", "10.10.10.10")
            step = step.replace("10.0.0.0/29", "10.10.10.0/29").replace("@HOST@", "10.10.10.10").replace("@NET@", "10.10.10.0/24")
            if re.search(r" -(sS|sU|O|A)\b", step):
                step = "sudo " + step
            step = "cli:" + step
        elif tech == "nmap":
            step = step.replace("@HOST@", "10.10.10.10")
        out.append(step)
    return list(dict.fromkeys(out))


def render(tech: str, step: str) -> str:
    if step.startswith("say:"):
        return step[4:]
    if step.startswith("cli:"):
        return f"{SHELLS[tech]} `{step[4:]}`"
    if step.startswith("gui:"):
        return f"In the {NAMES[tech]} console, {step[4:]}"
    return f"In the terminal, run `{step}`"


def solution_steps(data: dict, tech: str, steps: list[str], summary: str, files: list[str]) -> dict:
    out = {"summary": summary, "files_changed": files, "commands_run": [s for s in steps if s[:4] not in ("cli:", "gui:", "say:")]}
    for key, prefix in (("console_commands", "cli:"), ("console_steps", "gui:"), ("manual_steps", "say:")):
        found = [s[4:] for s in steps if s.startswith(prefix)]
        if found:
            out[key] = found
    out["reference_docs"] = (data.get("solution") or {}).get("reference_docs") or f"{tech}-fundamentals"
    return out


def numbered(items: list[str]) -> str:
    return "\n".join(f"{i}. {c}" for i, c in enumerate(items, 1))


def hint_list(texts: list[str]) -> list[dict]:
    return [{"order": i, "cost": c, "content": t} for i, (c, t) in enumerate(zip((0, 10, 25, 40, 60), texts), 1)]


def description(context: str, tech: str, objective: str, steps: list[str]) -> str:
    where = "terminal and console" if any(s[:4] in ("cli:", "gui:") for s in steps) else "terminal"
    return (f"CONTEXT: {context}\n\n"
            f"ENVIRONMENT: The {NAMES[tech]} practice {where}. Changes stay inside this lab session.\n\n"
            f"OBJECTIVE: {objective}\n\n"
            "VERIFY: This is a practice lab and is not scored. Repeat the walkthrough and compare what you see "
            "with your notes.")


def topic_lab(data: dict, tech: str, topic: str, mode: str, focus: str, steps: list[str]) -> None:
    goal, note = MODES[mode]
    name = topic.replace("_", " ")
    data["description"] = description(f"Practice on {NAMES[tech]} {name}: {focus}. Nothing is marked pass or fail, so "
                                      "explore freely.", tech, f"{goal} Focus on {focus}.", steps)
    data["objectives"] = [f"Identify {focus}", "Explain what each walkthrough step tells you", note.rstrip(".")]
    data["initial_state"] = f"The practice lab is open. Start by looking at {focus}."
    shown = [render(tech, s) for s in steps]
    after = ["Read everything it shows.", "Compare it with what the first step showed.", "Put the three results together."]
    data["hints"] = hint_list([f"Look first and change nothing. This lab is about {name}: {focus}."]
                              + [f"Step {i}: {text}. {then}" for i, (text, then) in enumerate(zip(shown, after), 1)]
                              + [f"Full walkthrough:\n{numbered(shown)}\n{note}"])
    data["solution"] = solution_steps(data, tech, steps, f"Practice walkthrough for {name} (not scored): look at {focus}.", [])
    data["solution_explanation"] = f"Work through these, looking at {focus}:\n{numbered(shown)}\n{note}"


def objective_text(objective) -> str:
    if isinstance(objective, dict):          # "Remove the ALL=(ALL) NOPASSWD: ALL grant" parsed as a mapping
        return "; ".join(f"{k}: {v}" for k, v in objective.items())
    return str(objective).strip()


def specific_lab(data: dict, tech: str, rules: dict, fixes: dict, terminal: dict) -> None:
    title, slug = data["title"], data["slug"]
    objectives = [objective_text(o) for o in data.get("objectives") or []]
    symptom = " ".join(str(data.get("initial_state") or title).split()).rstrip(".")
    fix = fixes.get(slug)
    target = next((m.group(0) for o in objectives for m in [PATH.search(o)] if m), "")
    spelled = [c for o in objectives for c in SPELLED.findall(o)
               if " " in c and c.split()[0] in {"nginx", "systemctl", "ip", "kubectl", "docker", "journalctl", "nmap",
                                                 "ansible", "terraform", "nvidia-smi", "firewall-cmd", "curl", "ss",
                                                 "openssl", "chronyc", "helm", "dnf"}]
    words_of_lab = " ".join([slug.removeprefix("sim-"), title, target, *objectives]).lower()
    look = ([f"cat {target}"] if fix and target.startswith("/") else []) + spelled + evidence(rules, tech, words_of_lab, target)
    override = terminal.get((f"lab:{slug}", "walkthrough"))
    if data.get("coding_mode"):                       # worked in the editor, not the terminal
        override = ("say:Read the task and the starter file in the editor;;say:Press Run / Preview and read the output"
                    ";;say:Change one thing at a time until the behaviour matches the objectives")
    steps_shown = override.split(";;") if override else adapt(tech, look, terminal)[:4]
    shown = [render(tech, s) for s in steps_shown]
    change = f"Put this in {target}:\n{fix}" if fix and target else (f"Make this change:\n{fix}" if fix else "")
    steps = objectives or [f"Investigate {title}"]
    data["description"] = description(f"{title}. {symptom}.", tech, "; ".join(s.rstrip(".") for s in steps) + ".", steps_shown)
    later = "; ".join(s.rstrip(".") for s in steps[1:]) or steps[0]
    data["hints"] = hint_list([
        f"Symptom: {symptom}. Look before changing anything.",
        ("Start here. " if override else "Gather evidence. ") + " ".join(s.rstrip(".") + "." for s in shown[:2]),
        f"First goal: {steps[0].rstrip('.')}.",
        f"Then: {later.rstrip('.')}.",
        "Full walkthrough:\n" + numbered(shown) + (f"\n{change}" if change else "\nThen: " + later.rstrip(".") + "."),
    ])
    data["solution"] = solution_steps(data, tech, steps_shown,
                                      f"{title} (practice, not scored): " + "; ".join(s.rstrip(".") for s in steps) + ".",
                                      [target] if fix and target.startswith("/") else [])
    data["solution_explanation"] = (f"{symptom}.\n\nWalkthrough:\n{numbered(shown)}\n\n"
                                    + (change if change else "Goals:\n" + numbered(steps)))


def rewrite(data: dict, tech: str, tables, rules, fixes, terminal) -> None:
    academy, generic = tables
    title = SET_SUFFIX.sub("", data["title"])
    head, _, suffix = title.partition(" — ")
    mode = SUFFIX_MODE.get(suffix.lower())
    topic = head.split(": ", 1)[-1]
    match = GENERIC_TITLE.match(title)
    if data["slug"].startswith("academy-") and mode and topic in academy.get(tech, {}):
        focus, cmds = academy[tech][topic]
        topic_lab(data, tech, topic, mode, focus, adapt(tech, cmds, terminal))
    elif match and match.group(3) in generic.get(tech, {}):
        focus, cmds = generic[tech][match.group(3)]
        topic_lab(data, tech, match.group(3), VERB_MODE[match.group(1)], focus, adapt(tech, cmds, terminal))
    elif data["slug"] in fixes or any(TEMPLATE_HINT.match(str(h.get("content", ""))) for h in data.get("hints") or []) \
            or str((data.get("solution") or {}).get("summary", "")).startswith(title + " (practice"):
        specific_lab(data, tech, rules, fixes, terminal)
    else:                                                          # hand-written hints: keep them
        if not data.get("solution"):
            steps = [str(h["content"]) for h in data.get("hints") or []]
            data["solution"] = {"summary": f"Practice walkthrough for {title}; not scored.", "files_changed": [], "commands_run": []}
            data["solution_explanation"] = numbered(steps)
        return
    if data.get("lab_mode") != "docker" and not data.get("coding_mode"):
        for key in ("tasks", "guided_mode"):                       # nothing grades a practice lab
            data.pop(key, None)
    data["what_you_will_learn"] = data["objectives"]
    data["summary"] = data["solution"]["summary"]


def practice_labs():
    for path in sorted(SCENARIOS.glob("*/*/scenario.yaml")):
        text = path.read_text(encoding="utf-8")
        if not re.search(r"^is_active: false", text, re.M):
            continue
        data = yaml.load(text, Loader=LOADER)
        if data.get("retired_reason") and data.get("practice", True):
            yield path, text, data


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    tables, rules, fixes, terminal = load_topics(), load_rules(), load_fixes(), load_terminal()
    labs = list(practice_labs())
    # The academy sets repeat a title up to 15 times; number them so a learner can tell them apart.
    groups = collections.defaultdict(list)
    for path, _text, data in labs:
        groups[(path.parts[-3], SET_SUFFIX.sub("", data["title"]))].append(path)
    number = {p: i for paths in groups.values() if len(paths) > 1 for i, p in enumerate(sorted(paths), 1)}
    changed = 0
    for path, text, data in labs:
        rewrite(data, path.parts[-3], tables, rules, fixes, terminal)
        data["title"] = SET_SUFFIX.sub("", data["title"]) + (f" (set {number[path]})" if path in number else "")
        new = yaml.dump(data, Dumper=DUMPER, sort_keys=False, allow_unicode=True, width=100)
        if new != text:
            changed += 1
            if not args.check:
                path.write_text(new, encoding="utf-8")
    print(f"practice labs: {len(labs)}, {'out of date' if args.check else 'rewritten'}: {changed}")
    return 1 if args.check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
