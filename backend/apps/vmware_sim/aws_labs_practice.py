"""Graded AWS labs composed from `aws_practice_faults`; which faults each lab gets is recorded in `aws_practice_map`."""

from __future__ import annotations

from . import aws_labs as L
from .aws_practice_faults import BY_KEY
from .aws_practice_map import MAP
from .practice_kit import register_all

LIMITS = ["A training model of an AWS account, not the real service: it was never compared with live AWS, state changes complete "
          "in seconds, and only the behaviours this lab needs are modelled."]


def reset(state: dict) -> None:
    L.fresh_world(state)


register_all(L.LABS, BY_KEY, MAP, reset, LIMITS)


def settle(sid: str) -> None:
    """Finish pending instance state changes now instead of after the simulated delay (harness and tests only)."""
    from . import aws_engine
    entry = aws_engine._load(sid)
    for inst in entry["state"]["instances"]:
        if inst.get("_transition"):
            inst["_transition"]["at"] = 0
    aws_engine._save(sid, entry)
    aws_engine.get_state(sid)
