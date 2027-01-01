#!/usr/bin/env python3
"""Audit the CODING-language labs (python, java, javascript, nodejs, react, html).

Every ACTIVE scenario with a coding_spec is graded by CodeValidateView: the learner's files are
composed (apps.labs.code_exec.compose_user_code_from_files) and run through grade_submission against
visible + hidden tests.  This script runs the SAME grader (so the verdict is what production gives)
twice per scenario:

  (a) against the untouched starter  - must FAIL (a lab that passes on its own starter is auto-pass)
  (b) against the reference solution - must PASS (references live in scripts/coding_gen: the
      hand-authored banks by slug, scripts/coding_gen/academy_references.py by function / topic)

Primary class (first match wins):
  not-runnable       no gradeable runtime here (java authoring language with no JDK; node missing)
  starter-passes     every test passes on the untouched starter  (auto-pass)
  tests-never-fail   no test is capable of failing: all tests are tautologies (assert(true),
                     typeof f === "function" || ...) or there are no real assertions
  title-mismatch     the tests/starter exercise something unrelated to the title or description
                     (another technology named in the title; tests never call anything the
                     starter defines)
  reference-fails    a reference exists but does not pass every test
  solution-missing   starter fails, tests are real, but no reference solution is registered, so
                     'passes when solved' is unproven
  sound              starter fails, reference passes, tests are real

Extra flags (not exclusive): filler_tests (tautology padding inside an otherwise real scenario),
java_graded_as_js (Java-titled lab whose learner code is JavaScript), static_html_only.

Usage (repo root):
  backend/.venv/bin/python scripts/coding_lab_audit.py            # table + totals
  backend/.venv/bin/python scripts/coding_lab_audit.py --list     # per-scenario rows
  backend/.venv/bin/python scripts/coding_lab_audit.py --json out.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts" / "coding_gen"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

TECHS = ("python", "java", "javascript", "nodejs", "react", "html")
CLASSES = ("not-runnable", "starter-passes", "tests-never-fail", "title-mismatch",
           "reference-fails", "solution-missing", "sound")

_TAUTOLOGY = [
    re.compile(r"^\s*assert\s*\(\s*true\s*\)\s*;?\s*$"),
    re.compile(r"^\s*assert\s+True\s*$"),
    re.compile(r"""^\s*assert\s*\(\s*typeof\s+\w+\s*===?\s*["']function["']\s*\|\|\s*typeof\s+\w+\s*!==?\s*["']undefined["']\s*\)\s*;?\s*$"""),
    re.compile(r"""^\s*assert\s*\(\s*typeof\s+\w+\s*!==?\s*["']undefined["']\s*\)\s*;?\s*$"""),
    re.compile(r"""^\s*assert\s+callable\(\s*\w+\s*\)\s*$"""),
    re.compile(r"""^\s*assert\s+\w+\s+is\s+not\s+None\s*$"""),
]
# technology -> words that name ANOTHER technology if they appear in a coding lab's title
_FOREIGN = ("terraform", "kubernetes", "ansible", "docker", "vmware", "openstack", "prometheus",
            "grafana", "netapp", "commvault", "azure", "gcp", "aws", "helm", "jenkins")

_runtime_cache: dict = {}


def is_tautology(code: str) -> bool:
    c = (code or "").strip()
    if not any(k in c for k in ("assert", "raise", "throw", "expect", "eq(", "rejects(", "getBy", "waitFor(")):
        return True  # no assertion at all
    return any(p.match(c) for p in _TAUTOLOGY)


def starter_files(spec: dict) -> dict:
    return {f["path"]: f.get("content", "") for f in spec.get("files") or []}


def defined_names(src: str) -> set[str]:
    names = set(re.findall(r"^\s*(?:async\s+)?def\s+(\w+)", src, re.M))
    names |= set(re.findall(r"^\s*(?:async\s+)?function\s+(\w+)", src, re.M))
    names |= set(re.findall(r"^\s*class\s+(\w+)", src, re.M))
    names |= set(re.findall(r"^\s*(?:const|let|var)\s+(\w+)", src, re.M))
    return names


def all_tests(spec: dict) -> list[dict]:
    out = []
    for i, t in enumerate(spec.get("visible_tests") or []):
        out.append({"name": t.get("name", f"v{i}"), "code": t.get("code", ""), "hidden": False})
    for i, t in enumerate(spec.get("hidden_tests") or []):
        out.append({"name": t.get("name", f"h{i}"), "code": t.get("code", ""), "hidden": True})
    return out


def graded_source(spec: dict, files: dict) -> str:
    from apps.labs.code_exec import compose_user_code_from_files
    return compose_user_code_from_files(files, spec.get("entrypoint") or "")


def run(spec: dict, files: dict, tests=None):
    from apps.labs.code_exec import grade_submission, resolve_runtime
    runtime = resolve_runtime(spec)
    return grade_submission(
        runtime, graded_source(spec, files), tests or all_tests(spec),
        timeout=int(spec.get("timeout", 8)),
        api_client=spec.get("api_client") if isinstance(spec.get("api_client"), dict) else None,
        authoring_language=spec.get("language") or "",
    )


# ── reference registry ──────────────────────────────────────────────────────
_REFS: dict | None = None


def _load_refs() -> dict:
    """slug -> {path: content} for the ENTRYPOINT/other editable files of a correct solution."""
    global _REFS
    if _REFS is not None:
        return _REFS
    refs: dict = {}
    try:
        import scenarios_javascript, scenarios_python  # noqa: E401
        for scn in list(scenarios_python.S) + list(scenarios_javascript.S):
            refs[scn.slug] = {scn.entrypoint: scn.reference}
    except Exception as exc:  # pragma: no cover
        print("warning: generator banks not importable:", exc, file=sys.stderr)
    import build_coding_labs as own  # the per-lab tables win over the generator banks
    for tech in own.techs():
        for lab in own.load(tech):
            refs[lab["slug"]] = own.reference_files(tech, lab)
    import dev_coding_common
    refs.update(dev_coding_common.references())  # the topic coding labs
    _REFS = refs
    return refs


def reference_for(slug: str, tech: str, spec: dict):
    """Return {path: content} (full files map for grading) or None."""
    base = starter_files(spec)
    refs = _load_refs()
    if slug in refs:
        out = dict(base)
        out.update(refs[slug])
        return out
    if BANK_REFS_ONLY:
        return None
    try:
        import academy_references as ar
    except Exception:
        return None
    return ar.reference_files(slug, tech, spec, base)


def spec_key(d: dict) -> tuple:
    """Identity of what a lab actually asks: starter + instructions (numbered variants folded) + tests."""
    spec = d["coding_spec"]
    ins = re.sub(r"Variant \d+\.?", "", spec.get("instructions", ""))
    return (
        tuple(sorted(starter_files(spec).items())), re.sub(r"\s+", " ", ins).strip(),
        tuple(t["code"] for t in all_tests(spec)),
    )


def generic_stub_titles(items) -> dict:
    """spec_key -> set of distinct titles, over hand-named (non-academy) labs only.

    A hand-named lab ('Zoom Disabled Hurting Accessibility') whose spec is identical to labs with other
    titles ('Mixed Content', 'Heading Skip', ...) is a generic stub: the tests cannot be about the title.
    """
    out: dict = defaultdict(set)
    for tech, d, _p in items:
        if d["slug"].startswith("academy-"):
            continue
        out[spec_key(d)].add(d.get("title", ""))
    return out


def classify(tech: str, d: dict, with_reference: bool = True, generic: dict | None = None) -> dict:
    spec = d["coding_spec"]
    slug = d["slug"]
    row = {"tech": tech, "slug": slug, "title": d.get("title", ""), "class": None, "detail": "",
           "n_tests": 0, "filler_tests": 0, "starter_failing": 0, "ref": "none"}
    tests = all_tests(spec)
    row["n_tests"] = len(tests)
    row["filler_tests"] = sum(1 for t in tests if is_tautology(t["code"]))
    row["java_graded_as_js"] = (tech == "java" and spec.get("language") != "java")
    row["static_html_only"] = (tech == "html" and tests and all("PAGE_" in t["code"] for t in tests))
    files = starter_files(spec)

    from apps.labs.code_exec import resolve_runtime, language_runtime_available
    runtime = resolve_runtime(spec)
    if not language_runtime_available(runtime) or runtime in ("java", "bash"):
        row["class"], row["detail"] = "not-runnable", f"runtime {runtime} unavailable"
        return row
    if not tests:
        row["class"], row["detail"] = "tests-never-fail", "no tests"
        return row

    res = run(spec, files)
    failing = [o for o in res.outcomes if not o.passed]
    row["starter_failing"] = len(failing)
    if res.all_passed:
        row["class"], row["detail"] = "starter-passes", "all tests pass on untouched starter"
        return row
    real = [t for t in tests if not is_tautology(t["code"])]
    if not real:
        row["class"], row["detail"] = "tests-never-fail", "only tautology tests"
        return row

    # title mismatch heuristics
    title = (d.get("title") or "").lower()
    foreign = [w for w in _FOREIGN if w in title and w not in tech]
    names = set()
    for p, c in files.items():
        names |= defined_names(c)
    names -= {"main"}
    called = any(re.search(r"\b" + re.escape(n) + r"\b", t["code"]) for n in names for t in real)
    is_markup = tech == "html" or all("PAGE_" in t["code"] for t in real)
    if foreign:
        row["class"], row["detail"] = "title-mismatch", f"title names another technology: {foreign}"
        return row
    if generic and not slug.startswith("academy-") and len(generic.get(spec_key(d), ())) >= 3:
        row["class"] = "title-mismatch"
        row["detail"] = f"generic stub shared by {len(generic[spec_key(d)])} labs with different titles"
        return row
    # A framework lab's tests use the module's exports, not every name the starter declares.
    if names and not called and not is_markup and runtime not in ("react", "node-api"):
        row["class"], row["detail"] = "title-mismatch", "tests never call anything the starter defines"
        return row

    ref = reference_for(slug, tech, spec) if with_reference else None
    if ref is None:
        row["class"], row["detail"] = "solution-missing", "no reference solution registered"
        return row
    rres = run(spec, ref)
    if not rres.all_passed:
        bad = [o.name for o in rres.outcomes if not o.passed][:4]
        row["class"] = "reference-fails"
        row["detail"] = f"ref fails {bad} {(rres.error or '')[:80]}"
        row["ref"] = "fails"
        return row
    row["class"], row["ref"] = "sound", "passes"
    return row


REV: str | None = None
BANK_REFS_ONLY = False


def _read(p: Path) -> str:
    if REV is None:
        return p.read_text(encoding="utf-8")
    import subprocess
    rel = p.relative_to(ROOT).as_posix()
    return subprocess.run(["git", "show", f"{REV}:{rel}"], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout


def _paths(tech: str):
    if REV is None:
        return sorted((ROOT / "scenarios" / tech).glob("*/scenario.yaml"))
    import subprocess
    out = subprocess.run(["git", "ls-tree", "-r", "--name-only", REV, f"scenarios/{tech}/"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.split()
    return sorted(ROOT / x for x in out if x.endswith("/scenario.yaml"))


def load_all(techs=TECHS):
    import yaml
    for tech in techs:
        for p in _paths(tech):
            d = yaml.safe_load(_read(p)) or {}
            d.setdefault("slug", p.parent.name)
            yield tech, d, p


def active_coding(techs=TECHS):
    for tech, d, p in load_all(techs):
        if d.get("is_active") is False or not d.get("coding_spec"):
            continue
        yield tech, d, p


def main() -> int:
    import django
    django.setup()
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--tech")
    ap.add_argument("--rev", help="audit the scenarios as committed at this git revision (e.g. HEAD)")
    ap.add_argument("--bank-refs-only", action="store_true",
                    help="only references that existed in scripts/coding_gen banks (the pre-audit state)")
    a = ap.parse_args()
    global REV, BANK_REFS_ONLY
    REV = a.rev
    BANK_REFS_ONLY = a.bank_refs_only
    techs = (a.tech,) if a.tech else TECHS
    items = list(active_coding(techs))
    with ThreadPoolExecutor(max_workers=6) as ex:
        generic = generic_stub_titles(items)
        rows = list(ex.map(lambda x: classify(x[0], x[1], True, generic), items))
    cnt: dict = defaultdict(Counter)
    for r in rows:
        cnt[r["tech"]][r["class"]] += 1
    hdr = ["tech", "active coding"] + list(CLASSES) + ["filler-padded", "java=JS", "html static-only", "distinct tasks"]
    lines = ["| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
    tot = Counter()
    keys = {(t, id(d)): d for t, d, _p in items}
    for t in techs:
        rs = [r for r in rows if r["tech"] == t]
        folded = {
            (tuple(c for _p, c in spec_key(d)[0]), re.sub(r"\d+", "N", spec_key(d)[1]),
             tuple(re.sub(r"\d+", "N", x) for x in spec_key(d)[2]))
            for tt, d, _p in items if tt == t
        }
        vals = [len(rs)] + [cnt[t][c] for c in CLASSES] + [
            sum(1 for r in rs if r["filler_tests"]),
            sum(1 for r in rs if r["java_graded_as_js"]), sum(1 for r in rs if r["static_html_only"]),
            len(folded)]
        lines.append(f"| {t} | " + " | ".join(str(v) for v in vals) + " |")
        for h, v in zip(hdr[1:], vals):
            tot[h] += v
    lines.append("| **total** | " + " | ".join(str(tot[h]) for h in hdr[1:]) + " |")
    print("\n".join(lines))
    if a.list:
        for r in rows:
            print(f"{r['tech']:10} {r['class']:17} {r['slug']:55} {r['detail']}")
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
