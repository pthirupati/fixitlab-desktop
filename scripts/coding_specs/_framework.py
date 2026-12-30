"""Shared by the React and Node tables: one marked source file gives both the solution and the starter.

    ⟦answer⟧          the starter has ``/* TODO */`` here
    ⟦answer¦broken⟧   the starter has ``broken`` here (the learner repairs it)
"""
from __future__ import annotations

import re
from pathlib import Path

_MARK = re.compile(r"⟦([^⟧¦]*)(?:¦([^⟧]*))?⟧", re.S)
_ROOT = Path(__file__).resolve().parents[2] / "scenarios"


def slug_for(tech: str, key) -> str:
    """A lab number of the academy series, or a full slug."""
    if isinstance(key, str):
        return key
    found = sorted((_ROOT / tech).glob(f"academy-{tech}-{key:03d}-*"))
    if len(found) != 1:
        raise ValueError(f"no single {tech} academy lab numbered {key}")
    return found[0].name


def table(tech: str, labs: list):
    """Return ``lab(key, title, task, source, *tests)``, which appends to ``labs``; a test is (name, js)."""
    def lab(key, title, task, source, *tests):
        source = source.strip() + "\n"
        marks = _MARK.findall(source)
        if not marks:
            raise ValueError(f"{key}: nothing marked for the learner")
        labs.append({
            "slug": slug_for(tech, key), "title": title, "task": task.strip(),
            "ref": _MARK.sub(lambda m: m.group(1), source),
            "starter": _MARK.sub(lambda m: "/* TODO */" if m.group(2) is None else m.group(2), source),
            "fix": any(m[1] for m in marks),
            "tests": [{"name": n, "code": c.strip()} for n, c in tests],
        })
    return lab
