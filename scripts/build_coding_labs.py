#!/usr/bin/env python3
"""Give every academy coding lab its own task, from the tables in scripts/coding_specs/<technology>.py.

    build_coding_labs.py --validate [TECH ...]   # reference passes, starter fails, a constant answer fails, no repeats
    build_coding_labs.py --write [TECH ...]      # write scenario.yaml (then run scripts/author_lab_content.py)

A table holds LABS, a list of dicts. Every entry: slug (an existing lab), title, task (what to build, with the rules
the tests check). Then by technology:

  react / nodejs (see coding_specs/_framework.py): a module graded by apps.labs.jsrealm
      starter  App.jsx / app.js as shipped
      ref      the whole solved file
      tests    [{"name": ..., "code": js with awaits, ...}] at least 2, the first is visible
      fix      True when the starter holds broken code to repair

  javascript / java / python / data-science:
      fn     the function (or class) name
      starter the stub the learner gets (a signature with an empty body)
      ref    a correct solution, the whole file
      cases  [[expression, expected], ...] source strings in the lab's language; at least 5, the first is visible
  html:
      starter_html   body of the page the learner starts with
      ref            a complete correct index.html
      css            (optional) a complete correct styles.css
      cases          [[check name, "assert(<js over PAGE_HTML / PAGE_CSS>);"], ...] at least 4
  sqlite:
      starter  solution.sql as shipped (schema, data and a TODO comment)
      ref      the whole solved solution.sql
      cases    [[check name, python source using db / explain / sqlite3], ...] at least 3
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import os
import re
import sys
from pathlib import Path

import yaml
from coding_specs._symptom import symptom

ROOT = Path(__file__).resolve().parent.parent
SPECS = ROOT / "scripts" / "coding_specs"
JS_TECHS = ("javascript", "java")
# technology -> (grader runtime, file the learner edits, what the learner is told about the runtime)
FRAMEWORK_TECHS = {
    "react": ("react", "App.jsx", "Export what the task names from App.jsx. It is rendered and tested with real "
                                  "React (JSX and hooks) inside the sandbox; there is no browser DOM, so inputs and "
                                  "events are driven by the tests."),
    "nodejs": ("node-api", "app.js", "Export what the task names from app.js with module.exports. require() gives "
                                     "sandbox versions of fs, path, events, stream, http and crypto: files are kept "
                                     "in memory and servers listen on an in-memory network. npm packages are not "
                                     "available."),
}
DEEP = ("const __eq=(a,b)=>Object.is(a,b)||(!!a&&!!b&&typeof a==='object'&&typeof b==='object'&&Array.isArray(a)==="
        "Array.isArray(b)&&Object.keys(a).length===Object.keys(b).length&&Object.keys(a).every(k=>Object.prototype."
        "hasOwnProperty.call(b,k)&&__eq(a[k],b[k])));")


def load(tech: str) -> list[dict]:
    path = SPECS / f"{tech.replace('-', '_')}.py"
    if not path.exists():
        return []
    spec = importlib.util.spec_from_file_location(f"coding_specs_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.LABS


def techs() -> list[str]:
    return sorted(p.stem.replace("_", "-") for p in SPECS.glob("*.py") if not p.stem.startswith("_"))


def entrypoint(tech: str) -> str:
    if tech in FRAMEWORK_TECHS:
        return FRAMEWORK_TECHS[tech][1]
    return {"html": "index.html", "sqlite": "solution.sql", "python": "solution.py", "data-science": "solution.py"}.get(
        tech, "solution.js")


def reference_files(tech: str, lab: dict) -> dict:
    files = {entrypoint(tech): lab["ref"]}
    if lab.get("css"):
        files["styles.css"] = lab["css"]
    return files


def tests(tech: str, lab: dict) -> list[dict]:
    if tech in FRAMEWORK_TECHS:
        return [dict(t) for t in lab["tests"]]
    out = []
    for i, (left, right) in enumerate(lab["cases"]):
        if tech in ("html", "sqlite"):
            out.append({"name": left, "code": right})
        elif tech in JS_TECHS:
            out.append({"name": f"case {i + 1}", "code": f"{DEEP} const __got=({left}); assert(__eq(__got, ({right})), "
                                                         f"'got ' + JSON.stringify(__got));"})
        else:
            out.append({"name": f"case {i + 1}", "code": f"_got = ({left})\nassert _got == ({right}), repr(_got)"})
    return out


PLUMBING = re.compile(r"""^([)}\];,{(]+|(\#|//|/\*|\*|""\").*|--.*|(export\s+)?(default\s+)?(async\s+)?(def|function|class)\b.*
    |(module\.exports|exports\.|export\b|import\b|from\b|const\s+\w+\s*=\s*require).*|(static\s+|async\s+)?\w+\s*\([^=]*\)\s*\{(\s*\})?
    |return(\s+(None|null|undefined|0|-1|false|False|\[\]|\{\}|''|""))?\s*;?|pass|\.\.\.|raise\s+NotImplementedError.*|throw\s+new\s+Error.*)$""", re.X)


def is_stub(starter: str) -> bool:
    """True when nothing in the starter does any work, so the task is writing it rather than repairing it."""
    return all(PLUMBING.match(line.strip()) for line in starter.splitlines() if line.strip())


def coding_spec(tech: str, lab: dict, old: dict) -> dict:
    if tech in FRAMEWORK_TECHS:
        return framework_spec(tech, lab, old)
    spec = dict(old)
    every = tests(tech, lab)
    visible = 2 if tech == "html" else 1
    spec["kind"] = "impl" if tech == "html" or is_stub(lab["starter"]) else "fix"
    spec["instructions"] = lab["task"].strip() + "\nClick Run to try it, then Check Solution to grade.\n"
    spec["visible_tests"], spec["hidden_tests"] = every[:visible], every[visible:]
    if tech == "html":
        page = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8" /><title>Lab</title><link rel="stylesheet" '
                f'href="styles.css" /></head><body>\n{lab["starter_html"].rstrip()}\n</body></html>\n')
        spec["files"] = [{"path": "index.html", "content": page, "readonly": False},
                         {"path": "styles.css", "content": "body { font-family: system-ui, sans-serif; }\n",
                          "readonly": False},
                         *[f for f in old.get("files", []) if f.get("readonly")]]
    else:
        spec["files"] = [{"path": entrypoint(tech), "content": lab["starter"].rstrip() + "\n", "readonly": False}]
        spec["entrypoint"] = entrypoint(tech)
    spec.pop("starter_note", None)
    if tech in JS_TECHS:
        spec["language"] = "javascript"      # a converted lab may still say python
        spec.pop("runtime", None)
    if tech == "java":
        spec["starter_note"] = ("No Java compiler or JVM ships with this app. You write this ex"
                                "ercise in JavaScript and it is graded as JavaScript: it practises the idea behind the Java task, not Java syntax or the Java libraries.")
    return spec


def framework_spec(tech: str, lab: dict, old: dict) -> dict:
    runtime, file, note = FRAMEWORK_TECHS[tech]
    every = tests(tech, lab)
    spec = {k: v for k, v in old.items() if k not in ("starter_note", "api_client")}
    spec.update(language="javascript", runtime=runtime, entrypoint=file, timeout=15,
                kind="fix" if lab["fix"] else "impl",
                instructions=f"{lab['task'].strip()}\n\n{note}\nClick Run to try it, then Check Solution to grade.\n",
                files=[{"path": file, "content": lab["starter"], "readonly": False}],
                visible_tests=every[:1], hidden_tests=every[1:])
    return spec


def framework_start(tech: str, lab: dict) -> str:
    file = entrypoint(tech)
    state = (f"{file} has code that runs but breaks the rules of the task" if lab["fix"]
             else f"{file} has the outline with parts marked TODO")
    return f"{state}. The Run check is '{lab['tests'][0]['name']}'; Check Solution runs the rest."


def framework_hints(tech: str, lab: dict) -> list[str]:
    file = entrypoint(tech)
    lines = lab["starter"].splitlines()
    todo = [n for n, line in enumerate(lines, 1) if "TODO" in line]
    checks = ", ".join(f"'{t['name']}'" for t in lab["tests"])
    # Quote the lab's own code and check names: a bare "line 5" is the same text in many labs (templated-hints gate).
    if todo:
        around = "\n".join(lines[max(todo[0] - 2, 0):todo[0]])
        where = (f"Fill in the TODO on line {', '.join(map(str, todo))} of {file}, starting here:\n{around}\n"
                 f"The checks to satisfy are {checks}.")
    else:
        where = (f"Compare each line of {file} with the rules in the task: nothing is missing, something is wrong. "
                 f"The checks to satisfy are {checks}.")
    return [f"Read the task closely:\n{lab['task'].strip()}",
            f"The Run check '{lab['tests'][0]['name']}' does this:\n{lab['tests'][0]['code']}",
            where,
            f"Reference solution ({file}):\n{lab['ref'].strip()}"]


def lab_path(tech: str, lab: dict) -> Path:
    return ROOT / "scenarios" / tech / lab["slug"] / "scenario.yaml"


def validate(tech: str) -> list[str]:
    sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts")]
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")
    import django
    django.setup()
    from coding_lab_audit import run, starter_files

    labs, bad = load(tech), []
    for key in ("slug", "title", "task", "fn", "ref"):
        seen = collections.Counter(str(x[key]).strip().lower() for x in labs if x.get(key))
        bad += [f"repeated {key}: {v[:60]}" for v, n in seen.items() if n > 1]
    others = set()
    mine = {x["slug"] for x in labs}
    for p in (ROOT / "scenarios" / tech).glob("*/scenario.yaml"):
        if p.parent.name not in mine:
            d = yaml.load(p.read_text(encoding="utf-8"), Loader=yaml.CSafeLoader)
            if d.get("is_active", True) is not False:
                others |= set(re.findall(r"(?:def|function|class)\s+(\w+)",
                                         str([f.get("content") for f in (d.get("coding_spec") or {}).get("files", [])])))
    for lab in labs:
        slug = lab.get("slug")
        try:
            if not lab_path(tech, lab).exists():
                bad.append(f"{slug}: no such lab")
                continue
            need = 3 if tech == "sqlite" else 4 if tech == "html" else 2 if tech in FRAMEWORK_TECHS else 5
            if len(tests(tech, lab)) < need:
                bad.append(f"{slug}: needs {need} cases")
            if lab.get("fn") in others:
                bad.append(f"{slug}: {lab['fn']} is already the task of another {tech} lab")
            if tech not in ("html", "sqlite", *FRAMEWORK_TECHS):
                if len({c[1] for c in lab["cases"]}) < 2:
                    bad.append(f"{slug}: every expected value is the same, a constant answer passes")
            old = yaml.load(lab_path(tech, lab).read_text(encoding="utf-8"), Loader=yaml.CSafeLoader)["coding_spec"]
            spec = coding_spec(tech, lab, old)
            start = starter_files(spec)
            solved = {**start, **reference_files(tech, lab)}
            good = run(spec, solved)
            if not good.all_passed:
                failed = [r for r in good.outcomes if not r.passed]
                bad.append(f"{slug}: reference fails: {str(failed[:1] or good)[:300]}")
            empty = run(spec, start)
            if empty.all_passed:
                bad.append(f"{slug}: the starter already passes")
            elif tech in FRAMEWORK_TECHS and not empty.ran:
                bad.append(f"{slug}: the starter does not compile: {str(empty)[:300]}")
        except Exception as exc:  # noqa: BLE001 - report every broken entry, not only the first
            bad.append(f"{slug}: {type(exc).__name__}: {exc}"[:300])
    print(f"{tech}: {len(labs)} labs, {len(bad)} problems")
    return bad


def hand_written_hints(tech: str, slug: str) -> list[str]:
    """scripts/coding_specs/_<tech>_hints.py, keyed by the lab number in the slug."""
    path = SPECS / f"_{tech.replace('-', '_')}_hints.py"
    number = re.match(rf"academy-{tech}-(\d+)-", slug)
    if not path.exists() or not number:
        return []
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.HINTS.get(int(number.group(1)), [])


def write(tech: str) -> None:
    for lab in load(tech):
        path = lab_path(tech, lab)
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.CSafeLoader)
        # No JDK ships with the app, so the Java track says what the learner really writes.
        suffix = {"java": " (in JavaScript)"}.get(tech, "")
        task, title = lab["task"].strip(), lab["title"] + suffix
        data["title"] = title
        data["coding_spec"] = coding_spec(tech, lab, data["coding_spec"])
        file = entrypoint(tech)
        start = framework_start(tech, lab) if tech in FRAMEWORK_TECHS else symptom(file, data["coding_spec"])
        data["initial_state"] = start
        data["description"] = (f"CONTEXT: Ticket: {title}.\n\nENVIRONMENT: FixitLab code editor. Edit {file}, press Run for "
                               f"the visible checks, then Check Solution.\n\nSYMPTOM / STARTING STATE: {start}\n\n"
                               f"OBJECTIVE: {task}\n\nVERIFY: Check Solution passes all hidden tests.")
        data["objectives"] = [task.splitlines()[0], "Pass the visible tests with Run",
                              "Pass the hidden tests with Check Solution"]
        data["what_you_will_learn"] = list(data["objectives"])
        data["summary"] = f"{title}: write {lab.get('fn') or file} so every check passes."
        if tech in FRAMEWORK_TECHS:
            hints = framework_hints(tech, lab)
        else:
            hints = hand_written_hints(tech, lab["slug"]) or [f"Read the task closely:\n{task}"]
        data["hints"] = [{"order": i + 1, "cost": cost, "content": text}
                         for i, (cost, text) in enumerate(zip((0, 10, 25, 45), hints))]
        data["solution"] = {"summary": "", "files_changed": [file], "commands_run": [],
                            "reference_docs": f"{tech}-fundamentals"}
        # The app shows this after the lab is solved; the same text scripts/author_lab_content.py writes.
        data["solution_explanation"] = "\n\n".join(f"Reference solution ({name}):\n{text.rstrip()}"
                                                   for name, text in reference_files(tech, lab).items())
        for t in data.get("tasks") or []:
            t["title"], t["description"] = title, task.splitlines()[0]
            t.pop("background", None)
        data.pop("guided_mode", None)
        if data.get("is_active", True) is False:      # a retired lab becomes a scored one
            for key in ("is_active", "retired_reason", "practice"):
                data.pop(key, None)
            data["simulation_type"] = tech
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("tech", nargs="*")
    args = ap.parse_args()
    names = args.tech or techs()
    if args.write:
        for tech in names:
            write(tech)
        return 0
    bad = [b for tech in names for b in validate(tech)]
    print("\n".join(bad[:60]))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
