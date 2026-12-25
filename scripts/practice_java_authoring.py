#!/usr/bin/env python3
"""Turn the practice labs of java and the two web deployment labs of html into graded workbench labs.

  backend/.venv/bin/python scripts/practice_java_authoring.py

The labs are defined in apps/vmware_sim/practice_java_*.py; scenario.yaml and check.sh are rewritten from them.
"""
from __future__ import annotations

import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
DUMPER = getattr(yaml, "CSafeDumper", yaml.SafeDumper)
STUB = """#!/usr/bin/env bash
# Workbench repair lab: validation runs in-process through apps.vmware_sim.secops_engine (validate_secops_lab ->
# secops_labs.LABS.validate) over the learner's files; see apps/vmware_sim/practice_java_labs.py.
# This stub only satisfies the scenario file contract.
exit 0
"""


def full_solution(lab) -> str:
    steps = " ".join(f"({i}) {t.path}: {t.how}." for i, t in enumerate(lab.tasks, 1))
    files = []
    for path, content in lab.reference().items():
        files.append(f"Delete the file {path}." if content is None else f"Complete corrected {path}:\n{content.rstrip()}")
    return f"Full solution. {steps}\n\n" + "\n\n".join(files) + "\n\nRun `review` until every line passes, then press Check."


def build(lab, tech: str, limits: list, old: dict) -> dict:
    logs = [p for p in lab.evidence if p.startswith("logs/")] or list(lab.evidence)
    first, rest = lab.tasks[0], lab.tasks[1:]
    evidence = [ln.strip() for ln in lab.evidence[logs[0]].splitlines() if len(ln.strip()) > 12] if logs else []
    hints = [
        (0, f"{lab.title}: {len(lab.tasks)} requirements, listed in README.md; the first is \"{first.text}\"."
            + (f" The evidence in {logs[0]} includes: {evidence[0][:160]}" if evidence else "")
            + " Run `review` in the console to see what is not met yet."),
        (10, "Where to look. " + " ".join(f"In {t.path}, check {t.look}." for t in lab.tasks)),
        (20, "Background. " + lab.concept),
        (35, f"Start with {first.path}: {first.how}." + (" Then apply the same care to: " + "; ".join(t.text for t in rest) + "." if rest else "")),
        (50, full_solution(lab)),
    ]
    steps = [{"step": i, "task": f"t{i}", "command": f"# task:t{i}", "next_on": "task_check", "title": t.text,
              "instruction": f"Edit {t.path}: {t.look}. Press Check this task when you are done.", "expected_output": t.text}
             for i, t in enumerate(lab.tasks, 1)]
    summary = "; ".join(t.text for t in lab.tasks) + "."
    what = {"html": "web server", "terraform": "Terraform or vCenter"}.get(tech, "JVM, compiler or build tool")
    d = dict(old)
    for key in ("is_active", "retired_reason", "guided_mode", "prerequisites_note", "ai_hints", "walkthrough", "validation_script",
                "consoles", "limitations", "tasks", "coding_mode", "coding_spec", "cross_technology", "requires_companion_hosts",
                "companion_hosts", "awx_link", "vmware_link", "hosted_as"):
        d.pop(key, None)
    d.update(
        title=lab.title, slug=lab.slug, technology=tech, lab_mode="simulation", scenario_type="do", simulation_type="secops",
        consoles=["secops"], dual_terminal=False, graded_family="practice_java_labs",
        description=(f"CONTEXT: {lab.title}.\n\nENVIRONMENT: An editor holding the project files and the logs captured during the "
                     f"incident, and a console where `review` checks your files. No {what} runs in this lab.\n\nTICKET: {lab.ticket}"
                     f"\n\nOBJECTIVE: {summary}\n\nHOW IT IS GRADED: every objective must hold on the current content of your files, "
                     "and what already worked must still work."),
        initial_state=lab.ticket, summary=summary, objectives=[t.text for t in lab.tasks], what_you_will_learn=[lab.concept],
        hints=[{"order": i + 1, "cost": cost, "content": text} for i, (cost, text) in enumerate(hints)],
        guided_mode={"authored": True, "enabled": True, "steps": steps},
        tasks=[{"id": "task_1", "title": lab.title, "description": summary, "background": lab.ticket,
                "validation": {"type": "custom_script", "script": "check.sh", "error_message": "Not every requirement is met yet."}}],
        solution={"summary": " ".join(f"{t.path}: {t.how}." for t in lab.tasks), "files_changed": list(lab.reference()),
                  "commands_run": ["review"], "reference_docs": old.get("linked_tutorial") or tech},
        solution_explanation="\n".join(f"{i}. {t.path}: {t.how}." for i, t in enumerate(lab.tasks, 1)) + f"\n\nWhy: {lab.concept}",
        limitations=limits,
        environment={"nodes": [{"role": "primary", "os": "FixitLab workbench", "hostname": "workbench", "ip": "10.10.10.10",
                                "specs": "editor + console over a synthetic project"}], "pre_installed": [], "credentials": []},
    )
    return d


def main() -> int:
    import django
    django.setup()
    from apps.vmware_sim import practice_java_labs as lib

    index = {}
    for tech in ("java", "html", "terraform"):
        for path in sorted((ROOT / "scenarios" / tech).glob("*/scenario.yaml")):
            data = yaml.load(path.read_text(encoding="utf-8"), Loader=LOADER)
            index[data.get("slug") or path.parent.name] = (path, data)
    changed = 0
    for slug, lab in sorted(lib.ALL.items()):
        path, old = index[slug]
        if not lab.title.startswith(old.get("title")):
            raise SystemExit(f"{slug}: scenario title {old.get('title')!r} differs from the lab's {lab.title!r}")
        tech = lib.tech_of(slug)
        new = build(lab, tech, lib.limitations(tech), old)
        if old != new:
            path.write_text(yaml.dump(new, Dumper=DUMPER, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
            changed += 1
        check = path.parent / "check.sh"
        if not check.is_file() or check.read_text(encoding="utf-8") != STUB:
            check.write_text(STUB, encoding="utf-8")
            check.chmod(0o755)
            changed += 1
    print(f"labs {len(lib.ALL)}, files changed {changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
