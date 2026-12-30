"""Additions to seeded tutorials: material a lesson lacked, appended inside its existing sections.

Every ``*.md`` file in this folder holds blocks of the form::

    @@ <tutorial slug>
    == overview | concepts | walkthrough | pitfalls | takeaways
    ### Sub-heading
    markdown

Nothing is removed and no section is added, so saved read progress does not move. A short guide
without the named section gets overview and concepts text at the end of its first section, and
the rest at the end of its last section before the assessment.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).resolve().parent

# part -> words that mark its home section
PARTS = {"overview": ("overview",), "concepts": ("key concept", "how it works"),
         "walkthrough": ("walkthrough", "worked example"), "pitfalls": ("pitfall", "troubleshoot"),
         "takeaways": ("takeaway", "in production")}


def parse(text: str, name: str = "") -> dict[str, list[tuple[str, str]]]:
    """{slug: [(part, markdown), ...]}."""
    found: dict[str, list[tuple[str, str]]] = {}
    for chunk in re.split(r"(?m)^@@ ", text)[1:]:
        slug, _, rest = chunk.partition("\n")
        slug = slug.strip()
        pieces = re.split(r"(?m)^== (\w+)[ \t]*\n", rest)
        if slug in found or len(pieces) < 3 or pieces[0].strip():
            raise ValueError(f"{name}: {slug}: repeated, empty or has text before its first part")
        parts = []
        for part, body in zip(pieces[1::2], pieces[2::2]):
            body = body.strip()
            if part not in PARTS or not body.startswith("### ") or body.count("```") % 2:
                raise ValueError(f"{name}: {slug}: bad part {part!r}")
            parts.append((part, body))
        found[slug] = parts
    return found


@lru_cache(maxsize=1)
def notes() -> dict[str, list[tuple[str, str]]]:
    merged: dict[str, list[tuple[str, str]]] = {}
    for path in sorted(_DIR.glob("*.md")):
        for slug, parts in parse(path.read_text(encoding="utf-8"), path.name).items():
            merged.setdefault(slug, []).extend(parts)
    return merged


def apply(slug: str, rows: list[dict]) -> list[dict]:
    """``rows`` are section dicts (heading, body, ...) in order; returns them with this tutorial's additions."""
    parts = notes().get(slug)
    if not parts or not rows:
        return rows
    rows = [dict(r) for r in rows]
    closing = [r for r in rows if not any(w in r["heading"].lower() for w in ("assess", "quiz"))] or rows
    for part, body in parts:
        home = next((r for word in PARTS[part] for r in rows if word in r["heading"].lower()), None)
        if home is None:
            home = rows[0] if part in ("overview", "concepts") else closing[-1]
        home["body"] = f"{home['body'].rstrip()}\n\n{body}"
    return rows
