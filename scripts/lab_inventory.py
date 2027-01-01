#!/usr/bin/env python3  # run with backend/.venv/bin/python
"""Canonical, machine-readable lab inventory with STATIC quality-gate findings.

One record per directory under ``scenarios/<technology>/<slug>/``.  Reads only files; never executes a lab, so
every record's ``validation`` is ``static`` unless an evidence file ``docs/lab-inventory/evidence/<tech>/<slug>.json``
exists (written by the executing validators).  A static pass is NOT a validated lab.

Outputs (deterministic, sorted):
  docs/lab-inventory/lab-inventory.jsonl   one JSON record per scenario
  docs/lab-inventory/summary.json          counts per technology / flag, with denominators
  docs/lab-inventory/summary.md            the same, human readable

Static findings (``flags``), each objective and reproducible:
  orphan-dir            directory without scenario.yaml
  slug-mismatch         scenario.yaml slug != directory name (catalog/grader lookups may disagree)
  technology-mismatch   scenario.yaml technology != parent directory (after case/space/hyphen normalisation)
  missing-metadata      required keys absent / empty (title, category, difficulty, description, objectives,
                        initial_state, hints)
  few-hints             fewer than 3 hints, or hint order not 1..n, or non-monotonic cost
  templated-hints       hint text (title words removed) shared verbatim by >= 6 scenarios
  hints-ungrounded      no technical atom (path, flag, command, identifier) of check.sh / solution appears in any hint
  no-solution           no `solution` and no fix.sh
  generic-solution      solution is the stock stub ('Identify the misconfiguration affecting this <tech> lab ...', commands_run = bash check.sh)
  no-grader             no check.sh, no validation_script, and no production grader judged the untouched lab (runtime runs
                        execute coding tests, prompt rubrics and engine validators; --static cannot see those)
  grader-fail-open      production validator PASSES the unfixed state (runtime check, via scripts/scan_grader_integrity.classify)
  grader-matches-nothing production validator matched no check on the unfixed state and check.sh is not a declared engine stub
  grader-error          production validator raised on the unfixed state
  retired-no-reason     is_active false without retired_reason
"""
from __future__ import annotations

import collections
import concurrent.futures
import hashlib
import json
import pathlib
import re
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SC = ROOT / "scenarios"
OUT = ROOT / "docs" / "lab-inventory"
REQUIRED = ("title", "category", "difficulty", "description", "objectives", "initial_state", "hints")

_ATOM = re.compile(r"(?:/[\w.\-]+){2,}|--?[a-z][\w-]{2,}|\b[a-z][\w]*[-_.][\w.\-]+\b|\b(?:systemctl|journalctl|kubectl|docker|grep|awk|sed|"
                   r"curl|ss|netstat|iptables|nft|ip|dig|nslookup|mount|df|du|lsof|ps|top|chmod|chown|crontab|git|terraform|helm|"
                   r"psql|mysql|sqlite3|ansible|nmap|tcpdump|esxcli|az|aws|gcloud|openstack|python3?|pytest|npm|node)\b")
_STATE_READ = re.compile(r"\b(test|systemctl|stat|grep|cat|curl|kubectl|docker|ss|netstat|ip|df|mount|lsof|ps|pgrep|crontab|ls|find|"
                         r"python3?|psql|mysql|sqlite3|jq|awk|sed|diff|cmp|wc|head|tail|dig|nslookup|iptables|nft|getent|id|"
                         r"helm|terraform|git|nmap|tcpdump|ansible|openstack|aws|az|gcloud|esxcli)\b|\[\[? .* \]\]?")


def _atoms(text: str) -> set[str]:
    found = {a.lower().strip("-./") for a in _ATOM.findall((text or "").lower()) if len(a.strip("-./")) >= 3}
    # A hint that names `motd.sh` or `hmac.compare_digest` is grounded in a fix that says `/home/x/motd.sh` or
    # `compare_digest`; "e.g" and "i.e" are not identifiers.
    parts = {p for a in found for p in [a.rsplit("/", 1)[-1], *(a.rsplit(".", 1)[-1:] if "_" in a else [])] if len(p) >= 3}
    return (found | parts) - {"e.g", "i.e"}


def _norm_hint(content: str, title: str) -> str:
    t = (content or "").lower()
    for w in set(re.findall(r"[a-z0-9]{4,}", title.lower())):
        t = t.replace(w, "~")
    return re.sub(r"\s+", " ", t).strip()


_STUB_DECL = re.compile(r"graded (?:by|in|through|via)|validation runs in|validated (?:by|in)|hidden[_ ]tests|engine state|in-process|"
                        r"code-validate|apps\.\w+", re.I)


def _norm_tech(x) -> str:
    return re.sub(r"[^a-z0-9]", "", str(x or "").lower())


def is_declared_stub(check: str) -> bool:
    """check.sh that only `exit 0`s AND says (in a comment) that grading happens elsewhere (engine / hidden tests)."""
    body = [l.strip() for l in check.splitlines() if l.strip() and not l.strip().startswith("#")]
    comments = " ".join(l for l in check.splitlines() if l.strip().startswith("#"))
    return body == ["exit 0"] and bool(_STUB_DECL.search(comments))


def grader_flags(check: str) -> list[str]:
    flags = []
    if is_declared_stub(check):
        return flags
    body = "\n".join(l for l in check.splitlines() if not l.strip().startswith("#"))
    if not _STATE_READ.search(body):
        flags.append("grader-no-state-read")
    lines = [l.strip() for l in body.splitlines() if l.strip()]
    if lines and re.fullmatch(r"exit\s+0", lines[-1]) and not re.search(r"\bexit\s+[1-9]|\|\|\s*exit|\bfail\b|return\s+1|set\s+-e", body):
        flags.append("grader-fail-open")
    return flags


def load(runtime: dict | None = None) -> list[dict]:
    recs: list[dict] = []
    raw: list[tuple[pathlib.Path, dict | None, str]] = []
    for tdir in sorted(p for p in SC.iterdir() if p.is_dir()):
        for d in sorted(p for p in tdir.iterdir() if p.is_dir()):
            f = d / "scenario.yaml"
            y = None
            if f.exists():
                try:
                    y = yaml.safe_load(f.read_text()) or {}
                except Exception:
                    y = {"__yaml_error__": True}
            raw.append((d, y, tdir.name))
    # templated hints: normalised hint text shared by many scenarios
    shared = collections.Counter()
    for d, y, _t in raw:
        if not y:
            continue
        seen = set()
        for h in y.get("hints") or []:
            if isinstance(h, dict):
                seen.add(hashlib.md5(_norm_hint(h.get("content", ""), str(y.get("title", ""))).encode()).hexdigest())
        shared.update(seen)
    evidence_dir = OUT / "evidence"
    for d, y, tech in raw:
        slug = d.name
        flags: list[str] = []
        if y is None:
            recs.append({"id": f"{tech}/{slug}", "technology": tech, "slug": slug, "active": None, "flags": ["orphan-dir"],
                         "validation": "static", "files": sorted(p.name for p in d.iterdir())})
            continue
        if y.get("__yaml_error__"):
            recs.append({"id": f"{tech}/{slug}", "technology": tech, "slug": slug, "active": None, "flags": ["yaml-error"],
                         "validation": "static"})
            continue
        active = str(y.get("is_active", True)).lower() != "false"
        if y.get("slug") != slug:
            flags.append("slug-mismatch")
        if _norm_tech(y.get("technology")) != _norm_tech(tech):
            flags.append("technology-mismatch")
        if any(not y.get(k) for k in REQUIRED):
            flags.append("missing-metadata")
        hints = [h for h in (y.get("hints") or []) if isinstance(h, dict)]
        orders = [h.get("order") for h in hints]
        costs = [h.get("cost", 0) or 0 for h in hints]
        if len(hints) < 3 or orders != list(range(1, len(hints) + 1)) or costs != sorted(costs):
            flags.append("few-hints")
        if hints and any(shared[hashlib.md5(_norm_hint(h.get("content", ""), str(y.get("title", ""))).encode()).hexdigest()] >= 6
                         for h in hints):
            flags.append("templated-hints")
        check = (d / "check.sh").read_text(errors="replace") if (d / "check.sh").exists() else ""
        sol = y.get("solution") or ""
        sol_text = json.dumps(sol) if not isinstance(sol, str) else sol
        fix = (d / "fix.sh").read_text(errors="replace") if (d / "fix.sh").exists() else ""
        # comments are not grading logic, and the solution's field names and docs slug are not facts about the fault
        graded = "\n".join(l for l in check.splitlines() if not l.strip().startswith("#"))
        spec = y.get("coding_spec") or {}
        if y.get("coding_mode") and (spec.get("hidden_tests") or spec.get("prompt_config")):
            graded = ""  # the coding grader never reads check.sh, so nothing in it is a fact about the fault
        stated = sol if not isinstance(sol, dict) else json.dumps(
            [sol.get(k) for k in ("summary", "files_changed", "commands_run")])
        grader_atoms = _atoms(graded) | _atoms(str(stated)) | _atoms(fix)
        hint_atoms = _atoms(" ".join(str(h.get("content", "")) for h in hints))
        if hints and grader_atoms and not (grader_atoms & hint_atoms):
            flags.append("hints-ungrounded")
        if not sol and not fix:
            flags.append("no-solution")
        elif isinstance(sol, dict) and str(sol.get("summary", "")).startswith("Identify the misconfiguration affecting this") \
                and not sol.get("files_changed") and list(sol.get("commands_run") or []) == ["bash check.sh"] and not fix:
            flags.append("generic-solution")
        rt = runtime.get(slug) if runtime else None
        # A lab without its own script still has a grader when the production grading code, run on the untouched lab, judged it.
        engine_graded = bool(rt) and rt[0] in ("ENGINE-GRADED", "FAIL-CLOSED")
        # A coding lab is graded by its own tests (or prompt rubric); the static run can see that they are there, the
        # runtime run below also proves that they fail on the starting files.
        own_tests = bool(y.get("coding_mode")) and bool(spec.get("hidden_tests") or spec.get("visible_tests") or spec.get("prompt_config"))
        if not check and not y.get("validation_script") and not engine_graded and not own_tests:
            flags.append("no-grader")
        if rt:
            if rt[0] == "FAIL-OPEN":
                flags.append("grader-fail-open")
            elif rt[0] == "ERROR":
                flags.append("grader-error")
            elif rt[0] == "NO-MATCH" and not (check and is_declared_stub(check)):
                flags.append("grader-matches-nothing")
        if not active and not y.get("retired_reason"):
            flags.append("retired-no-reason")
        ev = evidence_dir / tech / f"{slug}.json"
        recs.append({
            "id": f"{tech}/{slug}", "technology": tech, "slug": slug, "title": y.get("title"),
            "category": y.get("category"), "difficulty": y.get("difficulty"), "active": active,
            "retired_reason": y.get("retired_reason"), "lab_mode": y.get("lab_mode"),
            "simulation_type": y.get("simulation_type"), "infrastructure_type": y.get("infrastructure_type"),
            "grader": ("declared-engine-stub" if check and is_declared_stub(check) else "check.sh") if check else ("validation_script" if y.get("validation_script") else "coding-tests" if own_tests else "engine" if engine_graded else "engine/unknown"),
            "n_hints": len(hints), "n_objectives": len(y.get("objectives") or []),
            "has_solution": bool(sol or fix), "has_fix_sh": bool(fix),
            "guided_authored": bool((y.get("guided_mode") or {}).get("authored")),
            "has_limitations": bool(y.get("limitations")), "flags": sorted(set(flags)),
            "runtime_grader": rt[0] if rt else None, "runtime_grader_output": (rt[1] or "")[:160] if rt else None,
            "validation": "executed" if ev.exists() else "static",
            "evidence": str(ev.relative_to(ROOT)) if ev.exists() else None,
        })
    return recs


def summarise(recs: list[dict]) -> dict:
    flags = collections.Counter()
    by_tech: dict[str, dict] = {}
    for r in recs:
        t = by_tech.setdefault(r["technology"], {"total": 0, "active": 0, "retired": 0, "flags_active": collections.Counter(),
                                                 "executed": 0})
        t["total"] += 1
        if r.get("active"):
            t["active"] += 1
            for f in r["flags"]:
                t["flags_active"][f] += 1
                flags[f] += 1
        elif r.get("active") is False:
            t["retired"] += 1
        else:
            for f in r["flags"]:
                flags[f] += 1
        if r["validation"] == "executed":
            t["executed"] += 1
    active = [r for r in recs if r.get("active")]
    return {
        "total_records": len(recs), "active": len(active), "retired": sum(1 for r in recs if r.get("active") is False),
        "executed_with_evidence": sum(1 for r in recs if r["validation"] == "executed"),
        "active_with_no_flags": sum(1 for r in active if not r["flags"]),
        "flag_counts_over_active": dict(flags.most_common()),
        "by_technology": {k: {**{x: v for x, v in t.items() if x != "flags_active"}, "flags_active": dict(t["flags_active"].most_common())}
                          for k, t in sorted(by_tech.items())},
    }


def coding_class(spec: dict) -> tuple[str, str]:
    """Run the production coding / prompt grader on the lab's untouched starting files."""
    from apps.labs.code_exec import compose_user_code_from_files, grade_submission, resolve_runtime
    from apps.labs.prompt_eval import evaluate_course

    if spec.get("kind") == "prompt":
        verdict = evaluate_course(spec.get("prompt_config") or {}, {})
        if not verdict["total"]:
            return "NO-MATCH", "prompt lab without exercises"
        return ("FAIL-OPEN" if verdict["all_passed"] else "ENGINE-GRADED"), f"prompt rubric: {verdict['passed_count']}/{verdict['total']} on empty prompts"
    tests = [{"name": t.get("name", f"t{i}"), "code": t.get("code", ""), "hidden": False}
             for i, t in enumerate(list(spec.get("visible_tests") or []) + list(spec.get("hidden_tests") or []))]
    if not tests:
        return "NO-MATCH", "coding lab without tests"
    runtime, extra = resolve_runtime(spec), {}
    if runtime == "sql" and spec.get("dialect"):
        from apps.public_api.views import sql_lab_inputs

        fixture, code, files, files0 = sql_lab_inputs(spec, {})
        extra = {"fixture": fixture, "files": files, "files0": files0}
    else:
        starter = {f.get("path"): f.get("content", "") for f in spec.get("files") or [] if isinstance(f, dict)}
        code = compose_user_code_from_files(starter, spec.get("entrypoint") or "")
    result = grade_submission(runtime, code, tests, timeout=int(spec.get("timeout", 8)), authoring_language=spec.get("language") or "",
                              api_client=spec.get("api_client") if isinstance(spec.get("api_client"), dict) else None,
                              dialect=spec.get("dialect"), **extra)
    if result.needs_review:
        return "NO-MATCH", f"not auto-graded: {result.error}"
    if result.all_passed:
        return "FAIL-OPEN", "starting files pass every test"
    if not result.outcomes and not result.ran and result.error_code:
        return "ERROR", f"grader did not run: {result.error}"
    passed = sum(o.passed for o in result.outcomes)
    return "ENGINE-GRADED", f"coding tests: {passed}/{len(tests)} pass on the starting files; {result.error}"


def runtime_classes() -> dict[str, tuple[str, str]]:
    """Run the production validator on the UNFIXED state of every scenario (read-only), via the grader-integrity scanner."""
    sys.path.insert(0, str(ROOT / "backend"))
    sys.path.insert(0, str(ROOT / "scripts"))
    import os
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")
    import django

    django.setup()
    import scan_grader_integrity as sg

    out = {}
    for slug, _tech, sim_type, db_script in sg._iter_from_fs():
        out[slug] = sg.classify(slug, sim_type, db_script)
    coding = []
    for path in sorted(SC.glob("*/*/scenario.yaml")):
        y = yaml.safe_load(path.read_text()) or {}
        slug = y.get("slug") or path.parent.name
        # Check on a coding lab grades its tests, whatever check.sh sits beside it: ask that grader when the script said nothing.
        if y.get("coding_mode") and str(y.get("is_active", True)).lower() != "false"                 and (not (path.parent / "check.sh").exists() or out.get(slug, ("NO-MATCH",))[0] == "NO-MATCH"):
            coding.append((slug, y.get("coding_spec") or {}))

    def safely(item):
        try:
            return item[0], coding_class(item[1])
        except Exception as exc:  # noqa: BLE001 - recorded as a grader error, never as a pass
            return item[0], ("ERROR", f"{type(exc).__name__}: {exc}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        out.update(pool.map(safely, coding))
    return out


STATIC_GATE_FLAGS = ("missing-metadata", "few-hints", "templated-hints", "hints-ungrounded", "no-solution", "generic-solution",
                     "slug-mismatch", "technology-mismatch")
BASELINE = OUT / "baseline-flagged.txt"


def gate_violations(recs: list[dict]) -> list[str]:
    """Active labs with a static gate finding that are NOT in the frozen baseline (a list that may only shrink)."""
    base = set(BASELINE.read_text().split()) if BASELINE.exists() else set()
    return sorted(r["id"] for r in recs if r.get("active") and set(r["flags"]) & set(STATIC_GATE_FLAGS) and r["id"] not in base)


def main() -> None:
    recs = load(None if "--static" in sys.argv else runtime_classes())
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "lab-inventory.jsonl").write_text("\n".join(json.dumps(r, sort_keys=True) for r in recs) + "\n")
    s = summarise(recs)
    (OUT / "summary.json").write_text(json.dumps(s, indent=1, sort_keys=True) + "\n")
    lines = ["# Lab inventory summary (static)", "",
             f"Generated by `scripts/lab_inventory.py`. {s['total_records']} records, {s['active']} active, {s['retired']} retired; "
             f"{s['executed_with_evidence']} have execution evidence; {s['active_with_no_flags']} of {s['active']} active labs have no static finding "
             "(a static pass is not validation).", "", "Findings over ACTIVE labs (denominator = active):", ""]
    for f, n in s["flag_counts_over_active"].items():
        lines.append(f"- `{f}`: {n} of {s['active']}")
    lines += ["", "| Technology | Total | Active | Retired | Executed | Findings (active) |", "|---|---:|---:|---:|---:|---|"]
    for k, t in s["by_technology"].items():
        lines.append(f"| {k} | {t['total']} | {t['active']} | {t['retired']} | {t['executed']} | "
                     + ", ".join(f"{f}={n}" for f, n in t["flags_active"].items()) + " |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n")
    if "--write-baseline" in sys.argv:
        BASELINE.write_text("\n".join(sorted(r["id"] for r in recs if r.get("active") and set(r["flags"]) & set(STATIC_GATE_FLAGS))) + "\n")
    print("\n".join(lines[:16]))


if __name__ == "__main__":
    sys.exit(main())
