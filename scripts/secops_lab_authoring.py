#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.11+)
"""Write scenario.yaml + check.sh for the rebuilt security / DevSecOps labs from their specs and the lab registry, then retire clones.

The lab text lives in `scripts/secops_specs.py` (a `SPECS` dict keyed by slug). The title, ticket, task list and therefore the guided
steps ("Check this task") always come from `apps/vmware_sim/secops_labs*.LABS`, so the text a learner reads can never describe a task
the grader does not check.

  backend/.venv/bin/python scripts/secops_lab_authoring.py                 write every scenario in secops_specs.py and secops_specs_more.py
  backend/.venv/bin/python scripts/secops_lab_authoring.py --retire        also retire legacy scenarios (see the rule below)
  backend/.venv/bin/python scripts/secops_lab_authoring.py --retire --audit-json audit.json   reuse a scripts/security_lab_audit.py run

Retirement rule (from scripts/security_lab_audit.py, applied to each ACTIVE legacy `security` / `devsecops-supplychain` scenario):
keep it only if its grader genuinely checks the subject in its title (`sound`: a service named in the title is probed and the simulated
host can solve it) and it is the first of its family (numbered exact duplicates, same title and same check.sh, are retired); retire it (is_active: false + retired_reason, all content kept) when the audit finds it `untouched` (passes with
no work), `dead` (cannot pass), `marker` (graded by a planted file) or `mismatch` (grades something unrelated to its title).
"""
from __future__ import annotations

import glob
import json
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

TEMPLATES = {"security": "academy-security-001-learn-ssh-hardening", "devsecops-supplychain": "academy-devsecops-supplychain-001-learn-sca"}
STUB = """#!/usr/bin/env bash
# Security workbench lab: validation runs in-process through apps.vmware_sim.secops_engine (validate_secops_lab ->
# secops_labs.LABS.validate). The learner's files are run against hidden attack and legitimate-use cases in the coding sandbox, or
# through a deterministic model of the target (TLS handshake, CSP, IAM, git history, CI pipeline with stubbed scanners); every task
# must be true and every constraint must hold. Nothing here is checked by a marker file or a service state.
# This stub only satisfies the scenario file contract.
exit 0
"""
ENV = {
    "security": ("FixitLab's security workbench: a small project (vulnerable code, a web server or policy file, or a repository) in an editor, "
                 "and a console for the lab's defensive tools. Everything is synthetic and runs offline; nothing is sent to a network."),
    "devsecops-supplychain": ("FixitLab's DevSecOps workbench: a small repository with a GitHub-Actions-style workflow, scanner configuration and "
                              "supply-chain policy files in an editor, and a console that runs the pipeline model with deterministic stub scanners. "
                              "Offline and synthetic: real YAML grammar, real flag semantics, nothing executed for real."),
}
RETIRED = {
    "untouched": "Template clone: its check passes on an untouched session (fail-open), so it proves nothing.",
    "dead": "Template clone: its check.sh probes files and settings the simulated host does not model, so it can never pass.",
    "marker": "Template clone: graded by a planted marker file (grep FIXED-OK), which a learner can create without doing the task.",
    "mismatch": "Template clone: its grader probes a service or state unrelated to the lab's title (e.g. `systemctl is-active auditd` for a TLS, IAM or supply-chain lab).",
}


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 90 else t["text"][:89] + "…"
        steps.append({"step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
                      "instruction": f"{t['do']} Press Check this task when you are done; the check runs your files against the lab's hidden cases.",
                      "expected_output": t["text"]})
    return steps


def build(slug: str, tech: str, spec: dict, old: dict, lab: dict, tasks: list[dict]) -> dict:
    d = dict(old)
    d.update(title=lab["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"], time_limit=spec["minutes"] * 60,
             estimated_minutes=spec["minutes"], xp_reward=spec["xp"], summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["slug"] = slug
    d["category"] = "Fix"
    d["is_free"] = False
    d["simulation_type"] = "secops"
    d["technology"] = tech
    d["lab_mode"] = "simulation"
    d["consoles"] = ["secops"]
    d["dual_terminal"] = False
    d["description"] = (
        f"CONTEXT: {lab['title']}.\n\nENVIRONMENT: {ENV[tech]}\n\nTICKET: {lab['ticket']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the checklist must be true on the CURRENT state of your files, and every constraint must hold. "
        "The grader runs your code or configuration against attack cases and legitimate-use cases it does not show you: a fix that blocks "
        "everything fails the legitimate cases, a fix that matches the strings it expects fails the variants it did not anticipate, and "
        "disabling a scanner or allow-listing everything fails the collateral checks. Nothing is checked by a marker file.\n\n"
        "LIMITATIONS: " + " ".join(lab["limitations"]))
    d["initial_state"] = lab["ticket"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": lab["title"], "description": spec["summary"], "background": lab["ticket"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]],
                     "reference_docs": "security-fundamentals" if tech == "security" else "devsecops-supplychain"}
    d["limitations"] = lab["limitations"]
    d["environment"] = {"nodes": [{"role": "primary", "os": "FixitLab security workbench", "hostname": "workbench", "ip": "10.10.10.10",
                                   "specs": "editor + console over a synthetic project"}], "pre_installed": [], "credentials": []}
    d.pop("is_active", None)
    d.pop("retired_reason", None)
    d.pop("prerequisites_note", None)
    return d


def main(retire: bool, audit_json: str | None) -> int:
    import django
    django.setup()
    from apps.vmware_sim import secops_labs as sl
    from secops_specs import SPECS as BASE_SPECS
    from secops_specs_more import SPECS as MORE_SPECS
    SPECS = {**BASE_SPECS, **MORE_SPECS}
    sl.LABS._load()
    wrote = 0
    for slug, spec in SPECS.items():
        if slug not in sl.LABS.labs:
            print("skip (no registered lab):", slug)
            continue
        tech = sl.META[slug]["tech"]
        scen = ROOT / "scenarios" / tech
        tpl = yaml.safe_load((scen / TEMPLATES[tech] / "scenario.yaml").read_text(encoding="utf-8"))
        lab = sl.LABS.labs[slug]
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in lab["tasks"]]
        out = scen / slug
        out.mkdir(exist_ok=True)
        (out / "scenario.yaml").write_text(yaml.safe_dump(build(slug, tech, spec, tpl, lab, tasks), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (out / "check.sh").write_text(STUB, encoding="utf-8")
        (out / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    if retire:
        import security_lab_audit as audit
        rows = json.loads(pathlib.Path(audit_json).read_text()) if audit_json else audit.audit()
        verdict = {r["slug"]: r["verdict"] for r in rows}
        counts: dict = {}
        seen_sound: dict = {}
        for tech in ("security", "devsecops-supplychain"):
            for f in sorted(glob.glob(str(ROOT / "scenarios" / tech / "*" / "scenario.yaml"))):
                path = pathlib.Path(f)
                d = yaml.safe_load(path.read_text(encoding="utf-8"))
                if d["slug"] in sl.LABS.labs or d.get("is_active") is False:
                    continue
                v = verdict.get(d["slug"])
                if v is None:
                    continue
                if v == "sound":
                    check = (path.parent / "check.sh").read_text(encoding="utf-8") if (path.parent / "check.sh").is_file() else ""
                    key = (tech, str(d.get("title", "")).strip().lower(), check)
                    if key not in seen_sound:
                        seen_sound[key] = d["slug"]
                        continue
                    v = "duplicate"
                    RETIRED["duplicate"] = f"Exact duplicate of {seen_sound[key]} (same title, same check.sh): numbered clones add no content. Kept: the first of each family."
                text = path.read_text(encoding="utf-8")
                path.write_text(text.rstrip("\n") + f"\nis_active: false\nretired_reason: {(RETIRED[v] + ' Replaced by the graded sec-* / dso-* labs (apps/vmware_sim/secops_labs*.py); see docs/implementation-progress.md.')!r}\n", encoding="utf-8")
                counts[(tech, v)] = counts.get((tech, v), 0) + 1
        for k, n in sorted(counts.items()):
            print("retired", k, n)
    return wrote


if __name__ == "__main__":
    aj = sys.argv[sys.argv.index("--audit-json") + 1] if "--audit-json" in sys.argv else None
    main("--retire" in sys.argv, aj)
