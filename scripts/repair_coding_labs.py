#!/usr/bin/env python3
"""One-shot, idempotent repair of the coding-language labs found by scripts/coding_lab_audit.py.

  1. drop tautology filler tests (``assert(true)``, ``typeof f === "function" || ...``) that padded
     the academy labs: they can never fail, so they only inflate the 'hidden test' count;
  2. academy 'Terraform Modules' (javascript) / 'Terraform State' (react) labs: the title and prose named
     another technology; retitle to what the code actually does;
  3. html hero labs whose spec was a generic '<main>' stub unrelated to the title: write the real
     defect, instructions and tests from scripts/coding_gen/html_references.py;
  4. retire the two html labs that are infrastructure tasks (DigitalOcean deploy, Nginx root);
  5. java-titled labs are graded as JavaScript (no JDK in the grader): say so in ``starter_note``;
  6. fix a template typo (``{{level, msg}}``) in nodejs instructions;
  7. record a retired_reason on earlier retirements that had none.

Usage: backend/.venv/bin/python scripts/repair_coding_labs.py [--dry-run]
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "coding_gen"))

import coding_lab_audit as audit  # noqa: E402
import html_references as hr  # noqa: E402

JAVA_NOTE = (
    "Java concept, JavaScript exercise: the in-browser grader runs JavaScript (there is no JDK in the "
    "grading sandbox), so you write this function in solution.js. The task mirrors a Java-ecosystem "
    "utility; the logic carries over directly."
)
LEGACY_REASON = (
    "Retired before the 2026-10 coding-lab audit: the stub and tests are Python (language: python) filed "
    "under a JavaScript-family technology, unrelated to the lab title."
)
TEXT_MAP = {
    "Terraform Modules": "Function Composition",
    "Terraform modules": "function composition",
    "terraform modules": "function composition",
    "Terraform State": "Component State",
    "Terraform state": "component state",
    "terraform state": "component state",
    "module upgrades break dependents or outputs changed unexpectedly": "a composed function returns values in the wrong order",
    "module sources, versions, outputs, and composition": "combining small functions so the output of one feeds the next",
    "state and real infrastructure disagree or locks block applies": "a counter or store loses updates or shares state between instances",
    "local vs remote state, locking, drift, and resource addressing": "keeping state private in a closure and exposing it through a small API",
}


def _walk(o, fn):
    if isinstance(o, dict):
        return {k: _walk(v, fn) for k, v in o.items()}
    if isinstance(o, list):
        return [_walk(v, fn) for v in o]
    if isinstance(o, str):
        return fn(o)
    return o


def _retext(s: str) -> str:
    for a, b in TEXT_MAP.items():
        s = s.replace(a, b)
    return s


def repair(tech: str, d: dict) -> bool:
    changed = False
    spec = d["coding_spec"]
    slug = d["slug"]

    # 1. filler tests
    vis = spec.get("visible_tests") or []
    hid = spec.get("hidden_tests") or []
    nv = [t for t in vis if not audit.is_tautology(t.get("code", ""))]
    nh = [t for t in hid if not audit.is_tautology(t.get("code", ""))]
    if not nh and len(nv) > 1:
        nh, nv = [nv[-1]], nv[:-1]
    if (nv, nh) != (vis, hid) and nv and nh:
        spec["visible_tests"], spec["hidden_tests"] = nv, nh
        changed = True

    # 2. foreign-technology wording
    if "erraform" in str(d) and tech in ("javascript", "react"):
        new = _walk(d, _retext)
        if new != d:
            d.clear()
            d.update(new)
            spec = d["coding_spec"]
            changed = True

    # 3. html heroes
    if tech == "html" and slug in hr.H:
        h = hr.H[slug]
        for f in spec["files"]:
            if f["path"] == "index.html":
                f["content"] = h["html"]
            elif f["path"] == "styles.css" and h["css"]:
                f["content"] = h["css"]
        spec["instructions"] = h["instr"] + "\nEdit index.html / styles.css, use Preview, then Check Solution.\n"
        spec["visible_tests"] = [{"name": n, "code": c} for n, c in h["vis"]]
        spec["hidden_tests"] = [{"name": n, "code": c} for n, c in h["hid"]]
        d["initial_state"] = h["instr"]
        d["objectives"] = [
            "Reproduce the defect named in the title in index.html / styles.css",
            "Fix it with the smallest correct markup/CSS change",
            "Pass Check Solution (hidden tests)",
        ]
        changed = True
    elif tech == "html" and slug in hr.KEEP:
        pass
    # 4. retire
    if tech == "html" and slug in hr.RETIRE and d.get("is_active") is not False:
        d["is_active"] = False
        d["retired_reason"] = hr.RETIRE[slug]
        changed = True

    # 5. java note
    if tech == "java" and spec.get("language") != "java" and spec.get("starter_note") != JAVA_NOTE:
        spec["starter_note"] = JAVA_NOTE
        changed = True

    # 6. template typo
    ins = spec.get("instructions", "")
    if "{{" in ins:
        spec["instructions"] = ins.replace("{{", "{").replace("}}", "}")
        changed = True
    return changed


def main() -> int:
    dry = "--dry-run" in sys.argv
    n = 0
    for tech, d, path in audit.load_all():
        if not d.get("coding_spec"):
            continue
        if d.get("is_active") is False and d["slug"] not in hr.RETIRE:
            if not d.get("retired_reason"):  # 7. earlier retirements recorded no reason
                d["retired_reason"] = LEGACY_REASON
                n += 1
                if not dry:
                    path.write_text(yaml.dump(d, default_flow_style=False, sort_keys=False, allow_unicode=True), encoding="utf-8")
            continue
        if repair(tech, d):
            n += 1
            if not dry:
                path.write_text(yaml.dump(d, default_flow_style=False, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(("would change" if dry else "changed"), n, "scenario files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
