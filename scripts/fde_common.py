"""Shared shape of the Forward Deployed Engineering coding labs (scripts/fde_labs_*.py, written by fde_lab_author.py).

A lab is one stage of a customer engagement. The learner edits exactly one file; every other file is read-only.
Graders run the learner's code (or SQL) and assert on behaviour and data. Free prose is never graded.
"""
from __future__ import annotations

import textwrap

LABS: list[dict] = []

KEYS = ("slug", "engagement", "stage", "title", "language", "difficulty", "minutes", "xp", "summary", "ticket", "objectives",
        "hints", "edit", "files", "visible", "hidden", "solution", "explanation", "learn", "limits", "shortcuts")


def _clean(text: str) -> str:
    return textwrap.dedent(text).strip("\n") + "\n"


def add(*, prelude: str = "", **lab) -> None:
    lab.setdefault("shortcuts", [])
    missing = [k for k in KEYS if k not in lab]
    if missing:
        raise ValueError(f"{lab.get('slug')}: missing {missing}")
    if len(lab["hints"]) != 5:
        raise ValueError(f"{lab['slug']}: needs 5 hints")
    head = _clean(prelude) if prelude else ""
    lab["files"] = {path: _clean(body) if body.strip() else "" for path, body in lab["files"].items()}
    lab["solution"] = _clean(lab["solution"])
    for key in ("visible", "hidden"):
        lab[key] = [(name, head + _clean(code)) for name, code in lab[key]]
    lab["shortcuts"] = [(name, _clean(code)) for name, code in lab["shortcuts"]]
    if lab["edit"] not in lab["files"]:
        raise ValueError(f"{lab['slug']}: the edited file must be listed in files")
    LABS.append(lab)


def entrypoint(lab: dict) -> str:
    """Projects run run.py; SQL labs and single-file Python labs run the edited file."""
    return "run.py" if "run.py" in lab["files"] else lab["edit"]


def reference_files(lab: dict) -> dict[str, str]:
    files = dict(lab["files"])
    files[lab["edit"]] = lab["solution"]
    return files


def load() -> list[dict]:
    import fde_labs_bank  # noqa: F401
    import fde_labs_clinic  # noqa: F401
    import fde_labs_field  # noqa: F401
    import fde_labs_harbor  # noqa: F401
    import fde_labs_northwind  # noqa: F401
    import fde_labs_tidewater  # noqa: F401

    return LABS
