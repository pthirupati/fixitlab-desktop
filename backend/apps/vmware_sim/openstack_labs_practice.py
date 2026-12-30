"""Graded OpenStack labs composed from `openstack_practice_faults`; each lab's faults are recorded in `openstack_practice_map`."""

from __future__ import annotations

from . import openstack_world as W
from .openstack_labs import LABS
from .openstack_practice_faults import BY_KEY
from .openstack_practice_map import MAP
from .practice_kit import register_all

LIMITS = ["A training model of OpenStack 2024.1 in memory: no hypervisor, message bus or real network path, and it was "
          "never compared with a live deployment. Build and migration times are seconds."]


register_all(LABS, BY_KEY, MAP, W.base_world, LIMITS, finish=W.refresh)


def start(sid: str, slug: str) -> None:
    from . import openstack_engine
    openstack_engine.apply_action(sid, "login", {})


def settle(sid: str) -> None:
    """Finish pending server state changes now instead of after the simulated delay (harness and tests only)."""
    from . import openstack_engine
    entry = openstack_engine._load(sid)
    for inst in entry["state"]["instances"]:
        if inst.get("_transition"):
            inst["_transition"]["started_ts"] = 0
    openstack_engine._save(sid, entry)
    openstack_engine.get_state(sid)


def run_step(sid: str, slug: str, step) -> dict:
    from . import openstack_engine
    action, payload = step[0], dict(step[1])
    if action == "__new_fip__":   # associate the address the previous step allocated
        payload["address"] = openstack_engine._load(sid)["state"]["floating_ips"][-1]["address"]
        action = "associate_floating_ip"
    if action == "delete_security_group_rule" and "sg" in payload:
        state = openstack_engine._load(sid)["state"]
        name, port = payload.pop("sg"), payload.pop("port")
        group = next(g for g in state["security_groups"] if g["name"] == name)
        payload["rule_id"] = next(r["id"] for r in group["rules"] if r["direction"] == "ingress" and r["port_min"] == port)
    return openstack_engine.apply_action(sid, action, payload)
