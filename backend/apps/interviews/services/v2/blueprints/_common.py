"""Shared helpers for round blueprints: deterministic seeding, level mapping, question builders.

Pure Python (no Django, no I/O).  All randomness goes through :func:`rng_for`, which seeds ``random.Random`` from a
blake2b digest, never from ``hash()`` (that is salted per process by PYTHONHASHSEED).

Probe ``when`` values (consumed by ``plan.pick_probe``):
  ``shallow``                 answer was generic or thin: ask for mechanism / specifics (the first rung)
  ``strong``                  answer was solid: harder probe
  ``very_strong``             answer was excellent: edge case
  ``star_missing:<part>``     behavioural answer lacks situation/task/action/result
  ``always``                  usable after any answer
"""

from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass, field
from typing import Any

from ..types import Question

LEVEL_NAMES = {1: "junior", 2: "mid", 3: "senior", 4: "principal"}
_LEVELS = {
    "intern": 1, "entry": 1, "fresher": 1, "graduate": 1, "junior": 1, "associate": 1, "l1": 1,
    "mid": 2, "intermediate": 2, "middle": 2, "l2": 2,
    "senior": 3, "sr": 3, "l3": 3,
    "lead": 4, "staff": 4, "principal": 4, "architect": 4, "manager": 4, "l4": 4,
}


def seed_int(*parts: Any) -> int:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return int.from_bytes(hashlib.blake2b(raw, digest_size=8).digest(), "big")


def rng_for(seed: Any, *parts: Any) -> random.Random:
    return random.Random(seed_int(seed, *parts))


def short_hash(*parts: Any, n: int = 6) -> str:
    return hashlib.blake2b("|".join(str(p) for p in parts).encode("utf-8"), digest_size=8).hexdigest()[:n]


def level_of(profile: dict | None) -> int:
    """Experience level 1 (junior) .. 4 (principal) from a profile snapshot."""
    p = profile or {}
    raw = str(p.get("experience_level") or p.get("level") or "").strip().lower()
    if raw in _LEVELS:
        return _LEVELS[raw]
    if raw.isdigit():
        return max(1, min(4, int(raw)))
    m = re.search(r"\d+", str(p.get("years_experience") or (p.get("resume_parsed") or {}).get("years_experience_hint") or ""))
    if m:
        years = int(m.group())
        return 1 if years <= 2 else 2 if years <= 5 else 3 if years <= 9 else 4
    return 2


def parse_signals(specs: list[str]) -> dict[str, list[str]]:
    """``"name=kw1/kw2"`` -> {name: [kw1, kw2]}."""
    out: dict[str, list[str]] = {}
    for spec in specs:
        name, _, kws = spec.partition("=")
        out[name.strip()] = [k.strip() for k in kws.split("/") if k.strip()]
    return out


def build_probes(qid: str, base_difficulty: int, probes: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """Depth ladder: first rung at the opener's difficulty, later rungs one harder (capped at 4)."""
    out = []
    for i, (when, text) in enumerate(probes, 1):
        out.append({"id": f"{qid}.p{i}", "when": when, "text": text,
                    "difficulty": min(4, base_difficulty + (1 if i >= 2 else 0))})
    return out


def make_question(qid: str, text: str, kind: str, topic: str, difficulty: int, *, signals: list[str] | None = None,
                  anti: list[str] | None = None, probes: list[tuple[str, str]] | None = None,
                  clarifications: dict[str, str] | None = None, extra_rubric: dict[str, Any] | None = None) -> Question:
    rubric: dict[str, Any] = {}
    if signals:
        rubric["signals"] = parse_signals(signals)
    if anti:
        rubric["anti_signals"] = list(anti)
    if extra_rubric:
        rubric.update(extra_rubric)
    return Question(id=qid, text=text, kind=kind, topic=topic, difficulty=difficulty, rubric=rubric,
                    probes=build_probes(qid, difficulty, probes or []), clarifications=dict(clarifications or {}))


def entry(q: Question, tier: int = 1, est: float = 3.0, *, flex: bool = False, dynamic: str = "",
          coverable: bool = False) -> dict[str, Any]:
    """A core-list slot.  tier 1 = must ask, 2 = should, 3 = nice to have (trimmed first when short of time)."""
    return {"q": q, "tier": tier, "est": est, "flex": flex, "dynamic": dynamic, "coverable": coverable}


@dataclass
class Ctx:
    kind: str
    level: int
    duration_min: int
    core_minutes: float
    seed: Any
    profile: dict = field(default_factory=dict)
    persona: dict = field(default_factory=dict)

    def rng(self, *parts: Any) -> random.Random:
        return rng_for(self.seed, self.kind, *parts)


def spoken_ok(text: str, limit: int = 35) -> bool:
    return len(text.split()) <= limit


def safe_fragment(value: Any, max_words: int = 6) -> str:
    """A short candidate-supplied fragment safe to splice into a sentence ('' when unusable)."""
    s = re.sub(r"\s+", " ", str(value or "")).strip().strip("\"'`.,;:!?()[]{}")
    s = re.sub(r"[^A-Za-z0-9 .+#/&_-]", "", s)
    if not s or len(s.split()) > max_words or len(s) > 48:
        return ""
    return s
