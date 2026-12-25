"""Registers the Java project and web deployment repair labs in the file workbench (graded on the learner's files).

The labs are written in practice_java_code, practice_java_config and practice_java_build; scripts/practice_java_authoring.py
writes their scenario files.
"""

from __future__ import annotations

from .practice_java_build import LABS as BUILD, hcl
from .practice_java_code import LABS as CODE
from .practice_java_config import LABS as CONFIG
from .practice_java_kit import Files, Java, docs, nginx, xml
from .secops_labs import META, register_lab

ALL = {lab.slug: lab for lab in (*CONFIG, *CODE, *BUILD)}
SLUGS = tuple(ALL)
HTML = ("deploy-html-site-do", "sim-html-nginx-root")


def tech_of(slug: str) -> str:
    return "html" if slug in HTML else "terraform" if slug.startswith("terraform-") else "java"


def limitations(tech: str) -> list:
    if tech == "terraform":
        return ["No Terraform or vCenter runs: your configuration is parsed and compared with the inventory in the project.",
                "Only the behaviour named in the tasks is judged; wording, ordering and comments are free."]
    if tech == "html":
        return ["No web server or cloud platform runs: your configuration and pages are parsed and checked.",
                "Only the behaviour named in the tasks is judged; wording, ordering and comments are free."]
    return ["No JVM, compiler or build tool runs here: your configuration and source files are parsed and checked.",
            "Only the behaviour named in the tasks is judged, so an unusual but valid rewrite of Java code may not be recognised."]


def _parses(path: str, text: str) -> str:
    """Why a file is not in a readable state, or ''."""
    try:
        if path.endswith((".yml", ".yaml")):
            docs(text)
        elif path.endswith(".xml") :
            xml(text)
        elif path.endswith((".java", ".gradle")):
            Java(text)
        elif path.endswith(".tf"):
            hcl(text)
        elif path.endswith(".conf"):
            nginx(text)
    except Exception:  # noqa: BLE001
        return f"{path} does not parse"
    return ""


def evaluate(lab, files: dict, fn) -> bool:
    try:
        return bool(fn(Files(files)))
    except Exception:  # noqa: BLE001 - a missing file or section means the requirement is not met
        return False


def damage(lab, files: dict) -> str:
    for path in lab.files:
        if path in lab.fix and lab.fix[path] is None:
            continue
        if path not in files:
            return f"{path} has been removed"
        why = _parses(path, files[path])
        if why:
            return why
    for msg, fn in lab.keep:
        if not evaluate(lab, files, fn):
            return f"collateral damage: {msg}"
    return ""


def _need(lab, task):
    def pred(state: dict) -> tuple:
        files = state["files"]
        why = _parses(task.path, files[task.path]) if task.path in files else ""
        ok = not why and evaluate(lab, files, task.ok)
        return ok, why or f"{task.path}: not met yet: {task.text}"
    return pred


def _constraint(lab):
    def pred(state: dict) -> tuple:
        why = damage(lab, state["files"])
        return not why, why
    return pred


def _review(lab):
    def run(state: dict, args: list) -> tuple:
        rows, bad = [], 0
        for task in lab.tasks:
            ok, _ = _need(lab, task)(state)
            bad += not ok
            rows.append(f"{'PASS' if ok else 'FAIL'}  {task.path}: {task.text}")
        why = damage(lab, state["files"])
        if why:
            rows.append(f"FAIL  {why}")
        rows.append(f"{len(lab.tasks) - bad} of {len(lab.tasks)} requirements met")
        return (1 if bad or why else 0), "\n".join(rows)
    return run


for _lab in ALL.values():
    _tech = tech_of(_lab.slug)
    _readme = (f"# {_lab.title}\n\n{_lab.ticket}\n\n## Required outcome\n" + "".join(f"- {t.text}\n" for t in _lab.tasks)
               + "\nRun `review` in the console to check the files. The logs in this project were captured during the incident.\n")
    _files = {"README.md": _readme, **_lab.evidence, **_lab.files}
    register_lab(
        _lab.slug, tech=_tech, title=_lab.title, ticket=_lab.ticket, files=_files, readonly=("README.md", *_lab.evidence),
        tasks=[(f"t{i}", t.text, f"Edit {t.path}: {t.look}", _need(_lab, t)) for i, t in enumerate(_lab.tasks, 1)],
        constraints=[_constraint(_lab)], limits=limitations(_tech), commands={"review": (_review(_lab), "check the files against the ticket")},
        toolbar=(("Run review", "review"),), open_file=_lab.tasks[0].path,
        grading="Your files are parsed and every requirement must hold; nothing that already worked may be removed.")
    META[_lab.slug]["modular"] = True
