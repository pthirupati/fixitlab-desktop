"""The "common mistakes" section added to a lab's solution.

It is only ever added where the solution itself is delivered (after a pass, an ended session, or on the page of a solved
lab), so it never gives a learner help before that.
"""
from __future__ import annotations

import functools
import re

from . import expected_output, shown_solution
from .common_mistakes_data import DATA

HEADING = "Common mistakes and how to fix them"


@functools.lru_cache(maxsize=1)
def catalog() -> dict[str, list[tuple[str, str, list[tuple[str, str]]]]]:
    out: dict = {}
    techs: list[str] = []
    for line in DATA.strip().splitlines():
        if not line.strip():
            continue
        if line.startswith("@"):
            techs = line[1:].split()
            for t in techs:
                out[t] = []
        elif line.startswith("# "):
            title, _, pattern = line[2:].partition("|")
            family = (title.strip(), pattern.strip(), [])
            for t in techs:
                out[t].append(family)
        else:
            mistake, _, fix = line.partition(" => ")
            out[techs[0]][-1][2].append((mistake.strip(), fix.strip()))
    return out


# category words in generated lab names say which shelf the lab is on, not what is broken
_SHELF = re.compile(r"^academy[- ].*?\b\d{3}\b[- ]")


def families_for(technology: str, slug: str, title: str = "", solution: str = "", limit: int = 3):
    """[(family title, [(mistake, fix)], specific)] for the faults of a lab, best first; [] for an unknown technology.

    A lab with several faults gets one family for each it names; `specific` is False only for the technology's general entry.
    """
    tech = (technology or "").lower()
    families = catalog().get(tech)
    if not families:
        return []
    name = f"{'' if _SHELF.match(slug.lower()) else slug} {title}".lower().replace("-", " ").replace("_", " ")
    name = name.replace(tech.replace("-", " "), " ")
    body = (solution or "").lower()[:4000]
    scored = []
    for order, family in enumerate(families):
        if family[1] == "*":
            continue
        rx = re.compile(rf"\b(?:{family[1]})")
        named, said = len(set(rx.findall(name))), len(set(rx.findall(body)))
        score = 5 * named + min(said, 4)
        if score:
            scored.append((-score, order, family, named or said > 1))
    if not scored:
        return [(f[0], f[2], False) for f in families if f[1] == "*"]
    scored.sort(key=lambda x: x[:2])
    best = -scored[0][0]
    picked = [scored[0]] + [x for x in scored[1:] if x[3] and -x[0] >= max(3, best * 0.4)]
    return [(f[0], f[2], True) for _, _, f, _ in picked[:limit]]


def family_for(technology: str, slug: str, title: str = "", solution: str = ""):
    """The main family of a lab, or None for a technology without entries."""
    found = families_for(technology, slug, title, solution, limit=1)
    return found[0] if found else None


def section(technology: str, slug: str, title: str = "", solution: str = "") -> str:
    found = families_for(technology, slug, title, solution)
    blocks = [f"{family}:\n" + "\n".join(f"- Mistake: {m}\n  Fix: {f}" for m, f in pairs) for family, pairs, _ in found]
    return f"{HEADING}\n" + "\n".join(blocks) if blocks else ""


def with_common_mistakes(scenario, explanation: str | None = None) -> str | None:
    """`scenario`'s solution explanation (with its commands set out to be typed), its recorded expected output (terminal
    labs) and its common mistakes.

    Every place a solution is revealed comes through here, so neither section can appear earlier than the solution.
    """
    text = scenario.solution_explanation if explanation is None else explanation
    text = shown_solution.render(scenario, text)
    recorded = expected_output.section(scenario)
    if recorded and expected_output.HEADING not in (text or ""):
        text = f"{text.rstrip()}\n\n{recorded}" if text else recorded
    technology = getattr(getattr(scenario, "technology", None), "slug", "") or ""
    extra = section(technology, scenario.slug, getattr(scenario, "title", ""), text or "")
    if not extra or HEADING in (text or ""):
        return text
    return f"{text.rstrip()}\n\n{extra}" if text else extra
