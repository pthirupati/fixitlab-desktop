"""Shared shape of the scripted situation rounds (customer discovery role-play, decomposition)."""

from __future__ import annotations

from ..types import Question
from ._common import Ctx, entry, make_question

# (slug, difficulty, opener, signals, anti, shallow probe, strong probe, very strong probe)
Item = tuple


def question(kind: str, item: Item, clarification: str) -> Question:
    slug, difficulty, text, signals, anti, p1, p2, p3 = item
    return make_question(f"{kind}.{slug}", text, kind, kind, difficulty, signals=signals, anti=anti,
                         probes=[("shallow", p1), ("strong", p2), ("very_strong", p3)],
                         clarifications={"scope": clarification})


def build_round(ctx: Ctx, kind: str, items: list[Item], clarification: str) -> list[dict]:
    """The first item always opens; the rest are ordered by closeness to the candidate's level, seeded."""
    rng = ctx.rng(kind, "order")
    rest = sorted(items[1:], key=lambda i: (abs(i[1] - ctx.level), rng.random()))
    ordered = [items[0], *rest]
    return [entry(question(kind, item, clarification), 1 if n < 2 else 2 if n < 4 else 3, 5.0) for n, item in enumerate(ordered)]
