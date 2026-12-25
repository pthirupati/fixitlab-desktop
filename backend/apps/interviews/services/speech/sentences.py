"""Sentence splitting for speech: "node.js", "3.5" and "e.g. this" stay in one piece."""
from __future__ import annotations

import re

_ABBREVIATION = re.compile(r"(?:^|[\s(])(?:e\.g|i\.e|etc|vs|mr|mrs|ms|dr|approx|fig|inc)\.$", re.I)


def sentences(text: str) -> list[str]:
    out: list[str] = []
    for part in re.split(r"(?<=[.?!\u0964])\s+", (text or "").strip()):
        if out and _ABBREVIATION.search(out[-1]):
            out[-1] = f"{out[-1]} {part}"
        elif part:
            out.append(part)
    return out
