"""Graded Azure labs composed from `azure_practice_faults`; which faults each lab gets is recorded in `azure_practice_map`."""

from __future__ import annotations

from . import azure_labs as al
from .azure_practice_faults import BY_KEY
from .azure_practice_map import MAP
from .practice_kit import register_all

LIMITS = ["A training model of the Azure portal and CLI: it was never compared with a real subscription, changes apply at once "
          "and only the behaviours this lab needs are modelled."]

register_all(al.LABS, BY_KEY, MAP, al.reset_world, LIMITS, finish=al.refresh)


def start(sid: str, slug: str) -> None:
    """Sign in to the portal, as the learner does first."""
    from . import azure_engine
    azure_engine.apply_action(sid, "login", {})
