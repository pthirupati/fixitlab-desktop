"""Dell EMC Unisphere for PowerMax simulator engine.

Server-authoritative, session-cached (Django cache / Redis) mirror of the Unisphere console for one lab session.
The model and its derived facts live in `dellemc_model.py`, the handlers in `dellemc_actions.py`, the per-lab faults
and graders in `dellemc_labs.py`. SIMULATED PowerMax-shaped behaviour, not compared with a live array.
"""

from __future__ import annotations

import copy
import json
import logging

from apps.labs.provisioner.simulation import sim_store

from . import dellemc_model as m
from . import dellemc_platforms as pf
from . import fabric_dell
from .dellemc_actions import (
    apply_controls, apply_provisioning, apply_security, apply_snapvx, apply_srdf, authorize,
)

SESSION_TTL = 7200
logger = logging.getLogger(__name__)


def _load(session_id: str) -> dict | None:
    return sim_store.load(session_id, "dellemc")


def _save(session_id: str, entry: dict) -> None:
    sim_store.save(session_id, "dellemc", entry)


def _event(state: dict, message: str, severity: str = "info") -> None:
    entry = {"time": m.now(), "message": message, "severity": severity}
    state.setdefault("events", []).insert(0, entry)
    state.setdefault("activity_log", []).insert(0, entry)
    state["activity_log"] = state["activity_log"][:200]


def _ensure(session_id: str, slug: str = "") -> dict:
    entry = _load(session_id)
    if entry is None:
        state = m.seed_state()
        pf.ensure(state)
        from .dellemc_labs import setup_lab
        setup_lab(state, slug)
        entry = {"session_id": str(session_id), "scenario_slug": slug, "state": state}
        _save(session_id, entry)
    return entry


_ensure_session = _ensure


@sim_store.locked
def drop_session(session_id: str) -> None:
    sim_store.delete(session_id, "dellemc")


def _derived(state: dict) -> dict:
    return {
        "srp": m.srp_stats(state),
        "alerts": m.alerts(state),
        "hosts": {h["name"]: m.host_view(state, h["name"]) for h in state["hosts"]},
        "logins": {h["name"]: {w: m.initiator_logins(state, w) for w in h["initiators"]} for h in state["hosts"]},
        "performance": m.performance(state),
    }


@sim_store.locked
def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure(session_id, scenario_slug)
    live = None
    if fabric_dell.linked(entry.get("scenario_slug") or scenario_slug):
        live = fabric_dell.attach_view(session_id, entry)  # seeds the ESXi objects and reconciles the VMware session
        entry["state"] = _load(str(session_id))["state"]
    if "dd" not in entry["state"]:
        pf.ensure(entry["state"])
        _save(session_id, entry)
    m.sync_array_totals(entry["state"])
    state = copy.deepcopy(entry["state"])
    state["derived"] = _derived(state)
    state["derived"]["platforms"] = pf.derived(state)
    if live is not None:
        state["vmware"] = {k: v for k, v in live["vmware"].items() if k != "inventory"}  # the console never needs the raw vCenter inventory
        cons = fabric_dell.consumers(live["vmware"]["inventory"])
        for v in state["volumes"]:
            v["consumers"] = cons.get(v["id"], [])
    slug = entry.get("scenario_slug") or scenario_slug
    try:
        from .dellemc_copy import goal_for
        ticket = goal_for(slug)
        if ticket:
            state["goal"] = ticket
        from .dellemc_tasks import task_results
        tasks = task_results(live if live is not None else state, slug)
        if tasks is not None:
            state["lab"] = {"tasks": tasks, "done": sum(1 for t in tasks if t["done"]), "total": len(tasks)}
    except ImportError:
        pass
    try:
        from apps.labs.provisioner.simulation.server_identity import sync_dellemc_storage
        sync_dellemc_storage(session_id, state)
    except Exception:
        pass
    return {"session_id": str(session_id), "scenario_slug": slug, "state": state, "goal": state.get("goal", {}), "events": state.get("events", [])}


@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    """Run one console action. Malformed input is refused with a readable error and leaves the array unchanged."""
    if not isinstance(action, str) or not action:
        return {"ok": False, "error": "Missing action"}
    if payload is not None and not isinstance(payload, dict):
        return {"ok": False, "error": "Invalid request: the payload must be an object"}
    try:
        result = _apply_action(session_id, action, payload or {})
        if result.get("ok"):
            _reflect_in_vmware(session_id)
        return result
    except (TypeError, ValueError, AttributeError, KeyError, IndexError, OverflowError, ArithmeticError) as exc:
        logger.warning("dellemc action %s refused for malformed input: %s: %s", action, type(exc).__name__, exc)
        if isinstance(exc, ValueError) and str(exc).endswith(("must be a number", "must be a finite number")):
            return {"ok": False, "error": f"Invalid request: {exc}"}
        return {"ok": False, "error": f"Invalid request: one of the values for {action.replace('_', ' ')} has the wrong type or format"}


def _reflect_in_vmware(session_id: str) -> None:
    """Bring vCenter up to date at once, so the resource index and its events do not wait for the next console read."""
    entry = _load(session_id)
    if not entry or not fabric_dell.linked(entry.get("scenario_slug")):
        return
    try:
        fabric_dell.refresh(session_id, na_entry=entry)
    except Exception:  # the array change is already saved; the next read of either console retries
        logger.warning("dellemc: could not reflect a change in vCenter for %s", session_id, exc_info=True)


def _resources(entry: dict) -> list[dict]:
    """Arrays and volumes for the shared resource index (see sim_store)."""
    state = entry.get("state") or {}
    out, arrays = [], {}
    for a in state.get("arrays", []):
        row = sim_store.resource("dellemc", "storage_array", a["id"], "up" if a.get("health", "normal") == "normal" else "degraded")
        arrays[a["id"]] = row["id"]
        out.append(row)
    groups = {g["name"]: g.get("array") for g in state.get("storage_groups", [])}
    for v in state.get("volumes", []):
        parent = arrays.get(groups.get(v.get("storage_group"))) or next(iter(arrays.values()), None)
        out.append(sim_store.resource("dellemc", "volume", v["id"], "up" if v.get("status", "Ready") == "Ready" else "down",
                                      depends_on=[parent] if parent else [], attrs={"size_gb": v.get("size_gb")}))
    return out


def _apply_action(session_id: str, action: str, payload: dict) -> dict:
    entry = _load(session_id)
    if not entry:
        return {"ok": False, "error": "Dell EMC session not found"}
    state = entry["state"]

    if action == "login":
        user = u if (u := m.find(state["users"], "name", payload.get("user") or "admin")) else None
        state["session"] = {"logged_in": True, "user": (user or {}).get("name") or "admin", "role": (user or {}).get("role") or "Admin"}
        _event(state, "Signed in to Unisphere", "info")
        _save(session_id, entry)
        return {"ok": True, "message": "Logged in"}
    if not state.get("session", {}).get("logged_in"):
        return {"ok": False, "error": "Sign in to Unisphere first"}

    denied = authorize(state, action)
    if denied:
        state.setdefault("auth_denials", []).insert(0, {"time": m.now(), "user": state["session"].get("user"), "role": state["session"].get("role"),
                                                         "action": action, "message": denied})
        state["auth_denials"] = state["auth_denials"][:50]
        _save(session_id, entry)
        return {"ok": False, "error": denied}

    before = {h["name"]: {x["volume"] for x in m.host_view(state, h["name"])["luns"]} for h in state["hosts"]}
    srdf_before = {g["name"]: g["state"] for g in state["srdf"]}
    for handler in (apply_provisioning, apply_snapvx, apply_srdf, apply_controls, apply_security, pf.apply):
        res = handler(state, action, payload)
        if res is None:
            continue
        if res.get("ok"):
            _event(state, res.get("message") or action, "success")
            m.sync_array_totals(state)
            _save(session_id, entry)
            _bridge(session_id, state, before, srdf_before)
        return res
    return {"ok": False, "error": f"Unknown action: {action}"}


def _bridge(session_id: str, state: dict, before: dict, srdf_before: dict) -> None:
    """A LUN that a host newly sees surfaces as a block device in the same lab's Linux terminal after a rescan."""
    try:
        from apps.labs.provisioner.simulation import dellemc_bridge
        served: set[str] = set()
        for h in state["hosts"]:
            now = {x["volume"]: x for x in m.host_view(state, h["name"])["luns"]}
            served |= set(now)
            for vid in set(now) - before.get(h["name"], set()):
                dellemc_bridge.record_volume_mapped(str(session_id), vid, now[vid]["size_gb"])
        dellemc_bridge.sync_volumes(str(session_id), served)
        for g in state["srdf"]:
            if g["state"] == "Failed Over" and srdf_before.get(g["name"]) != "Failed Over":
                dellemc_bridge.record_srdf_failover(str(session_id), g["name"])
    except Exception:  # pragma: no cover - the bridge is optional
        pass


def validate_dellemc_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    entry = _load(session_id)
    if not entry:
        return False, "No Dell EMC session"
    from .dellemc_labs import validate_lab
    slug = scenario_slug or entry.get("scenario_slug") or ""
    verdict = validate_lab(fabric_dell.attach_view(session_id, entry) if fabric_dell.linked(slug) else entry["state"], slug)
    if verdict is not None:
        return verdict
    return False, f"No grader is registered for {slug or 'this scenario'} — it cannot be completed"


def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    from .dellemc_tasks import task_results
    entry = _load(session_id)
    if not entry:
        return None
    slug = scenario_slug or entry.get("scenario_slug") or ""
    return task_results(fabric_dell.attach_view(session_id, entry) if fabric_dell.linked(slug) else entry["state"], slug)


def validate_dellemc_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return False, "This lab has no per-task checks"
    task = next((t for t in results if t["id"] == task_id), None)
    if not task:
        return False, f"Unknown task {task_id}"
    return (True, "Task complete") if task["done"] else (False, task["detail"] or "Not done yet")


sim_store.register("dellemc", prefix="dellemc_session", ttl=SESSION_TTL, resources=_resources, drop=drop_session)
