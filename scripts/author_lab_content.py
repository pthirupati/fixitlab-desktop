#!/usr/bin/env python3
"""Make the hints and solution of every scored lab match the lab it belongs to.

    backend/.venv/bin/python scripts/author_lab_content.py [--check]

The source of truth is the solution the lab harness runs against the real grader (``tests.labsim.providers``), so what a
learner reads is what passes. It replaces keyword-template hints (an accessibility lab hinting ``nginx -t``), fills
solutions that only said "implement the function" or ``bash check.sh``, and records a solution explanation, which the app
shows after a lab is solved. Hand-written hints and explanations are kept.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import aiml_labs_ml  # noqa: E402
import aiml_labs_pe  # noqa: E402
from author_practice_content import DUMPER, LOADER, SCENARIOS, hint_list, numbered, objective_text  # noqa: E402

GENERATED = "Reference solution"
EMPTY_COMMANDS = {"bash check.sh"}


def providers_for(scored: dict) -> dict:
    os.environ.setdefault("FIXITLAB_DATA_DIR", tempfile.mkdtemp(prefix="fxl-author-"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_desktop")
    sys.path.insert(0, str(ROOT / "backend"))
    import django
    django.setup()
    from tests.labsim import providers
    return providers.collect(scored)


def first_lines(text: str, limit: int = 400) -> str:
    keep = [ln for ln in str(text).strip().splitlines() if not ln.startswith(("Click Run", "Edit index.html"))]
    out = "\n".join(keep).strip()
    return out if len(out) <= limit else out[:limit].rsplit(" ", 1)[0] + " ..."


def readable_case(code: str) -> str:
    """The first visible check as "call / should give", without the comparison helper around it."""
    m = (re.search(r"const __got=\((.*)\); assert\(__eq\(__got, \((.*)\)\), ", code, re.S)
         or re.search(r"\A_got = \((.*)\)\nassert _got == \((.*)\), repr\(_got\)\Z", code.strip(), re.S))
    return f"{m.group(1)}\nshould give {m.group(2)}" if m else code


def pointed_nudge(spec: dict, task: str, fixing: bool, technology: str) -> str:
    """Hint 3: name the thing to edit and the rule that is easiest to miss."""
    starter = "\n".join(f.get("content") or "" for f in spec.get("files") or [] if not f.get("readonly"))
    found = re.search(r"^\s*(?:export\s+)?(?:async\s+)?(?:def|function|class)\s+(\w+)", starter, re.M)
    name = f"`{found.group(1)}`" if found else "the starter code"
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", " ".join(task.split())) if len(s.strip()) > 20]
    rule = f" One rule that is easy to miss: {sentences[-1]}" if sentences else ""
    if fixing:
        return f"{name} already runs but is wrong: find what disagrees with the task and fix it.{rule}"
    if technology == "html":
        return f"The page already has markup: change it until each requirement in the task holds.{rule}"
    return f"{name} is a stub: write the body so the visible example gives what it expects.{rule}"


def changed_files(spec: dict, solved: dict) -> dict:
    starter = {f["path"]: f.get("content") or "" for f in spec.get("files") or []}
    return {p: c for p, c in solved.items() if c.strip() != starter.get(p, "").strip()}


def key_line(source: str) -> str:
    """One line of the reference that shows the idea without giving the whole answer away."""
    skip = ("def ", "function ", "#", "//", "import ", "from ", "<!", "<html", "<head", "<meta", "--", '"""', "}", "{")
    lines = [ln.strip() for ln in source.splitlines() if ln.strip() and not ln.strip().startswith(skip)]
    return max(lines, key=len)[:160] if lines else source.strip().splitlines()[0][:160]


# the pasted hint ladder ("ORIENT — what to observe and why: ..."); hand-written ladders reuse the step names only
TEMPLATED = re.compile(r"^(ORIENT — what to observe and why|APPROACH — the troubleshooting method|"
                       r"NARROW DOWN — isolate the subsystem|NEAR-SOLUTION — the fix shape)")


def coding_lab(data: dict, solved: dict) -> None:
    spec = data["coding_spec"]
    code = changed_files(spec, solved) or solved
    listing = "\n\n".join(f"{GENERATED} ({path}):\n{content.rstrip()}" for path, content in code.items())
    task = first_lines(spec.get("instructions") or data.get("description", ""))
    visible = spec.get("visible_tests") or []
    example = readable_case(str(visible[0].get("code", "")))[:300].strip() if visible else ""
    hidden = [str(t.get("name", "")).replace("_", " ") for t in spec.get("hidden_tests") or []]
    hidden = [n for n in hidden if len(n) >= 6 and not re.match(r"s\d+ |case \d+$", n)][:3]
    fixing = spec.get("kind") == "fix"
    first = str((data.get("hints") or [{}])[0].get("content", ""))
    if first.startswith("Read the task closely:") or any(
            TEMPLATED.match(str(h.get("content", ""))) for h in data.get("hints") or []):
        data["hints"] = hint_list([
            f"Read the task closely:\n{task}",
            (f"Press Run and study the first failing check. A passing answer satisfies:\n{example}" if example else
             "Press Run and study the first failing check before editing."),
            pointed_nudge(spec, first_lines(spec.get("instructions") or data.get("description", ""), 10**6), fixing, data["technology"])
            + (f" Hidden checks also cover: {', '.join(hidden)}." if hidden else ""),
            f"One line of a working answer:\n{key_line(next(iter(code.values())))}",
            listing,
        ])
    data["solution"] = {"summary": f"Edit {', '.join(code)} so that every visible and hidden check passes.",
                        "files_changed": list(code), "commands_run": [],
                        "reference_docs": (data.get("solution") or {}).get("reference_docs")
                        or f"{data['technology']}-fundamentals"}
    explanation = str(data.get("solution_explanation") or "")
    authored = explanation.split(f"\n\n{GENERATED} (")[0] if not explanation.startswith(GENERATED) else ""
    data["solution_explanation"] = f"{authored.rstrip()}\n\n{listing}".strip()


def prompt_lab(data: dict, answers: dict) -> None:
    listing = "\n\n".join(f"{GENERATED} ({name}):\n{text}" for name, text in answers.items())
    goals = [objective_text(o) for o in data.get("objectives") or []]
    if any(TEMPLATED.match(str(h.get("content", ""))) for h in data.get("hints") or []):
        data["hints"] = hint_list([
            f"The goal: {goals[0] if goals else data['title']}. Read the lesson panel first.",
            "Write the role, the task, the constraints and the output format as separate sentences.",
            "Run your prompt and compare the reply with each exercise's success criteria.",
            "Change one instruction at a time and run again.",
            listing,
        ])
    data["solution"] = {"summary": "Write prompts that meet every exercise's success criteria.", "files_changed": [],
                        "commands_run": [], "reference_docs": "prompt-engineering-fundamentals"}
    explanation = str(data.get("solution_explanation") or "")
    authored = explanation.split(f"\n\n{GENERATED} (")[0] if not explanation.startswith(GENERATED) else ""
    data["solution_explanation"] = f"{authored.rstrip()}\n\n{listing}".strip()


def operations_lab(data: dict, solution) -> None:
    steps = [objective_text(o) for o in data.get("objectives") or []]
    commands: list[str] = []
    script = ""
    if solution is not None and solution.kind == "terminal":
        kind, value = solution.data
        if kind == "linux":
            script = value.script.solution if value.script else ""
            if not value.script and not value.fix_fn:
                commands = list(value.fix)
        elif not callable(value):
            commands = list(value)
    old = data.get("solution") or {}
    had = [str(c) for c in old.get("commands_run") or [] if str(c) not in EMPTY_COMMANDS]
    commands = commands or had
    goal = "; ".join(s.rstrip(".") for s in steps) or data["title"]
    if any(TEMPLATED.match(str(h.get("content", ""))) for h in data.get("hints") or []):
        symptom = " ".join(str(data.get("initial_state") or data["title"]).split()).rstrip(".")
        later = "; ".join(s.rstrip(".") for s in steps[1:-1]) or (steps[0] if steps else goal)
        walkthrough = numbered(commands) if commands else numbered(steps)
        data["hints"] = hint_list([
            f"Symptom: {symptom}. Look before changing anything.",
            f"First goal: {(steps[0] if steps else goal).rstrip('.')}.",
            f"Start by running `{commands[0]}` and read what it tells you." if commands else
            "Use the console this lab opens: find the object named in the symptom and read its state.",
            f"Then: {later.rstrip('.')}.",
            f"Full walkthrough:\n{walkthrough}" + (f"\nFinish by checking: {steps[-1].rstrip('.')}." if steps else ""),
        ])
    summary = str(old.get("summary", ""))
    if not summary or summary.startswith(("Identify the misconfiguration", "The root cause is an unhealthy")):
        summary = goal + "."
    data["solution"] = {"summary": summary, "files_changed": old.get("files_changed") or [], "commands_run": commands,
                        "reference_docs": old.get("reference_docs") or f"{data['technology']}-fundamentals"}
    explanation = str(data.get("solution_explanation") or "")
    if not explanation or explanation.startswith(GENERATED):
        body = f"Script:\n{script.rstrip()}" if script else (
            f"Commands:\n{numbered(commands)}" if commands else f"Steps:\n{numbered(steps)}")
        data["solution_explanation"] = f"{GENERATED}: {summary.rstrip('.')}.\n\n{body}"


# paragraphs and sentences an old enrichment pass pasted into hundreds of labs, naming files the lab does not have
BOILER_PARAGRAPH = re.compile(r"^(WORK TO DO:.*Required tooling is pre-installed|ROLLBACK: If a change makes things worse|"
                              r"WHAT TO AVOID: Do not apply broad destructive)", re.S)
BOILER_CONTEXT = re.compile(r"CONTEXT: A team operating .+? has raised a ticket for `.+?`\..*", re.S)
BOILER_ENV = re.compile(r"\s*(The architecture is a single .+?|All tools run locally .+?|treat it as the production .+?)\.(?=\s|$)",
                        re.S)
BOILER_ACCEPT = re.compile(r"\s*Acceptance criteria: the change is minimal and reversible, and success means [^\n]+?\.(?=\s|$)")
BOILER_VERIFY = re.compile(r"VERIFY: Re-run the same check the grader uses.*", re.S)
GENERIC_OBJECTIVE = ("Understand the current failure mode affecting", "Restore expected service behavior with a minimal",
                     "Verify the fix holds under a realistic smoke test", "Implement the required function in")


def task_text(data: dict) -> str:
    text = str((data.get("coding_spec") or {}).get("instructions") or "")
    keep = [ln for ln in text.strip().splitlines() if not ln.startswith("Click Run")]
    return re.sub(r"\s*Variant \d+\.", "", "\n".join(keep)).strip()


def statement(data: dict) -> None:
    """A problem statement that says what this lab asks for, without the pasted filler."""
    text = str(data.get("description") or "")
    if not text:
        return
    task = task_text(data) if data.get("coding_mode") else ""
    title = data["title"]
    parts = [p.rstrip().lstrip("\n") for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    stated = bool(task) and " ".join(task.split()) in " ".join(text.split())      # the task may span paragraphs
    out = []
    for part in parts:
        if BOILER_PARAGRAPH.match(part):
            continue
        if BOILER_CONTEXT.match(part):
            part = f"CONTEXT: Ticket: {title}."
        elif part.startswith("ENVIRONMENT:"):
            part = BOILER_ENV.sub("", part)
        elif part.startswith("OBJECTIVE:"):
            part = BOILER_ACCEPT.sub("", part)
            said = " ".join(part[len("OBJECTIVE:"):].split())
            if task and not stated and said and " ".join(task.split()).startswith(said):
                part = f"OBJECTIVE: {task}"      # the statement was cut off before the list of requirements
            elif task and not stated:
                if any(g in part for g in GENERIC_OBJECTIVE) or "all visible and hidden tests pass" in part:
                    part = f"OBJECTIVE: {task}\nAll visible and hidden tests must pass."
                else:
                    part += f"\nTask: {task}"
        elif BOILER_VERIFY.match(part):
            part = "VERIFY: Press Check Solution. It checks the lab's real state, not a marker you write yourself."
        out.append(part)
    if task and " ".join(task.split()) not in " ".join(" ".join(out).split()):
        out.insert(-1 if out[-1].startswith("VERIFY:") else len(out), f"TASK: {task}")
    data["description"] = "\n\n".join(out)
    objectives = [objective_text(o) for o in data.get("objectives") or []]
    if task and objectives and all(o.startswith(GENERIC_OBJECTIVE + ("Pass ",)) for o in objectives):
        first = task.splitlines()[0]
        data["objectives"] = [first, "Pass the visible tests with Run", "Pass the hidden tests with Check Solution"]
        if data.get("what_you_will_learn"):
            data["what_you_will_learn"] = list(data["objectives"])


def graded_goals() -> dict:
    out = {}
    for line in (ROOT / "scripts" / "practice_content" / "graded_goals.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            slug, title, symptom, steps = line.split("|", 3)
            out[slug] = (title, symptom, steps.split(";;"))
    return out


def graded_lab(data: dict, title: str, symptom: str, steps: list[str]) -> None:
    """Rewrite a console lab around the fault its console really grades."""
    data["title"], data["initial_state"] = title, symptom + "."
    data["description"] = (f"CONTEXT: Ticket: {title}.\n\nENVIRONMENT: The FixitLab console this lab opens, plus the lab "
                           f"terminal.\n\nSYMPTOM: {symptom}.\n\nOBJECTIVE: {'; '.join(steps)}.\n\n"
                           "VERIFY: Press Check Solution. It checks the console's real state.")
    data["objectives"] = list(steps)
    data["what_you_will_learn"] = list(steps)
    data["hints"] = hint_list([f"Symptom: {symptom}. Look before changing anything.", steps[0] + ".", steps[1] + ".",
                               steps[2] + ".", "Full walkthrough:\n" + numbered(steps)])
    data["solution"] = {"summary": f"{title}: {steps[1]}.", "files_changed": [], "commands_run": [],
                        "reference_docs": (data.get("solution") or {}).get("reference_docs") or "ai-infra-fundamentals"}
    data["summary"] = data["solution"]["summary"]
    data["solution_explanation"] = f"{symptom}.\n\nSteps:\n{numbered(steps)}"
    for key in ("tasks", "guided_mode"):
        data.pop(key, None)


# an old enrichment pass appended the grader's module name to some hints
INTERNAL_NOTE = re.compile(r"\s*Key term: [a-z_]+(\.[a-z_]+)+")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    labs = {}
    for path in sorted(SCENARIOS.glob("*/*/scenario.yaml")):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^is_active: false", text, re.M):
            continue
        data = yaml.load(text, Loader=LOADER)
        if data.get("graded_family"):
            continue      # written from an engine registry by scripts/practice_*_authoring.py
        for hint in data.get("hints") or []:
            hint["content"] = INTERNAL_NOTE.sub("", str(hint["content"]))
        if data["slug"] in (*aiml_labs_ml.LABS, *aiml_labs_pe.LABS):
            continue      # hand-written; scripts/aiml_lab_author.py owns these files
        labs[data["slug"]] = (path, text, data)
    solutions = providers_for({s: dict(d, _tech=p.parts[-3]) for s, (p, _t, d) in labs.items()})
    changed, unsolved, goals = 0, [], graded_goals()
    for slug, (path, text, data) in labs.items():
        solution = solutions.get(slug)
        statement(data)
        if slug in goals:
            graded_lab(data, *goals[slug])
            unsolved += [slug] if solution is None else []
        elif solution is None:
            unsolved.append(slug)
        if solution is not None and solution.kind == "code":
            coding_lab(data, solution.data)
        elif solution is not None and solution.kind == "prompt":
            prompt_lab(data, solution.data)
        else:
            operations_lab(data, solution)
        new = yaml.dump(data, Dumper=DUMPER, sort_keys=False, allow_unicode=True, width=100)
        if yaml.load(new, Loader=LOADER) != yaml.load(text, Loader=LOADER):
            changed += 1
            if not args.check:
                path.write_text(new, encoding="utf-8")
    print(f"scored labs: {len(labs)}, without a reference solution: {len(unsolved)} {unsolved[:5]}, "
          f"{'out of date' if args.check else 'rewritten'}: {changed}")
    return 1 if args.check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
