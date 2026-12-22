"""Shared plumbing for the AI/ML + prompt-engineering coding labs (scripts/aiml_labs_ml.py, aiml_labs_pe.py).

A lab spec is a dict (see `LAB_KEYS`). The learner edits ONE file (`solution.py`): the Run button executes only the
entrypoint, so the "lab world" (deterministic dataset generator, stub model, stub LLM) is embedded in that same file under
a marker. Grading never trusts that copy: every test re-creates the pristine world from `world` (a string embedded in
the test itself) as `W`, feeds it the learner's functions/prompt, and asserts on the OUTPUTS. Editing the in-file copy
therefore changes nothing the grader looks at.

Everything is pure standard library: the grading sandbox is python:3.12-alpine (no numpy / sklearn / network).
"""
from __future__ import annotations

import textwrap
import types

LAB_KEYS = ("slug", "tech", "title", "category", "difficulty", "minutes", "xp", "summary", "symptom", "instructions",
            "learner_starter", "learner_ref", "world", "demo", "visible", "hidden", "hints", "explanation", "learn",
            "limits")

WORLD_MARK = "# " + "=" * 74 + "\n# LAB WORLD - deterministic stub (reference copy; the grader uses its own pristine copy)\n# " + "=" * 74 + "\n"
DEMO_MARK = "\n\nif __name__ == \"__main__\":\n"


def compose_file(spec: dict, which: str = "starter") -> str:
    """The single file the learner sees (starter) or the reference file the tests are proven against."""
    learner = spec["learner_starter" if which == "starter" else "learner_ref"].rstrip() + "\n\n\n"
    demo = textwrap.indent(spec["demo"].strip("\n"), "    ")
    return learner + WORLD_MARK + spec["world"].strip("\n") + "\n" + DEMO_MARK + demo + "\n"


def prelude(spec: dict, hidden: bool = True) -> str:
    """Pristine world for a test: the visible world, plus data that only the HIDDEN tests know about. Visible tests are sent
    to the browser, so they must never carry the hidden data."""
    src = spec["world"].strip("\n") + "\n" + ((spec.get("hidden_world") or "").strip("\n") + "\n" if hidden else "")
    return ("import types as _types\nW = _types.SimpleNamespace()\n"
            f"exec({src!r}, W.__dict__)\n")


def build_tests(spec: dict) -> tuple[list[dict], list[dict]]:
    vis = [{"name": n, "code": prelude(spec, hidden=False) + textwrap.dedent(c).strip("\n") + "\n"} for n, c in spec["visible"]]
    hid = [{"name": n, "code": prelude(spec, hidden=True) + textwrap.dedent(c).strip("\n") + "\n"} for n, c in spec["hidden"]]
    return vis, hid


def graded_tests(spec: dict) -> list[dict]:
    vis, hid = build_tests(spec)
    return ([dict(t, hidden=False) for t in vis] + [dict(t, hidden=True) for t in hid])


def check_spec(spec: dict) -> None:
    missing = [k for k in LAB_KEYS if k not in spec]
    if missing:
        raise ValueError(f"{spec.get('slug')}: missing {missing}")
    if len(spec["hints"]) != 5:
        raise ValueError(f"{spec['slug']}: needs 5 hints")
    compile(compose_file(spec, "starter"), spec["slug"] + ":starter", "exec")
    compile(compose_file(spec, "ref"), spec["slug"] + ":ref", "exec")
