"""Graded Google Cloud labs composed from `gcp_practice_faults`; each lab's faults are recorded in `gcp_practice_map`."""

from __future__ import annotations

from . import gcp_labs as gl
from . import gcp_model as gm
from .gcp_practice_faults import BY_KEY
from .gcp_practice_map import MAP
from .practice_kit import register_all

LIMITS = ["A training model of the Google Cloud console and gcloud: it was never compared with a real project, changes apply "
          "in seconds and only the behaviours this lab needs are modelled."]


def reset(state: dict) -> None:
    """Drop the demo firewall rules and buckets so only the lab's own resources decide the outcome."""
    state["firewall_rules"] = [r for r in state.get("firewall_rules") or [] if r.get("system")]
    state["buckets"], state["snapshots"], state["forwarding_rules"] = [], [], []
    gm.normalize(state)


register_all(gl.LABS, BY_KEY, MAP, reset, LIMITS, finish=gm.normalize)


def start(sid: str, slug: str) -> None:
    from . import gcp_engine
    gcp_engine.apply_action(sid, "login", {})


def settle(sid: str) -> None:
    """Finish pending instance state changes now instead of after the simulated delay (harness and tests only)."""
    from . import gcp_engine
    entry = gcp_engine._load(sid)
    for inst in entry["state"]["instances"]:
        if inst.get("_transition"):
            inst["_transition"]["started_ts"] = 0
    gcp_engine._save(sid, entry)
    gcp_engine.get_state(sid)


def run_step(sid: str, slug: str, step) -> dict:
    from . import gcp_engine
    if step[0] == "__settle__":
        settle(sid)
        return {"ok": True}
    return gcp_engine.apply_action(sid, step[0], dict(step[1]))
