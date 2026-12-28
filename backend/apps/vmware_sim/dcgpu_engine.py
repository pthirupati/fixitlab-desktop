"""Session engine for the graded `dcgpu-*` GPU-hall labs (one session = one modelled hall or site, kept by sim_store).

Actions are the typed operator procedures in `dcgpu_actions`; there is no one-click fix. Grading is `dcgpu_labs.LABS`.
Platform and rack-scale labs use the site model (`dcgpu_site`, state `kind: site`); the eight original labs use the hall.
Twin contract: `twin_snapshot(session_id=None)` returns `dcgpu_model.hall_snapshot` for a session (or a healthy default hall).
Nothing here talks to hardware; every number is modelled.
"""

from __future__ import annotations

import logging

from apps.labs.provisioner.simulation import sim_store

from . import dcgpu_actions as A
from . import dcgpu_model as M
from . import dcgpu_site as D

logger = logging.getLogger(__name__)

SESSION_TTL = 7200


def _load(sid) -> dict | None:
    return sim_store.load(str(sid), "dcgpu")


def _save(sid, entry: dict) -> None:
    sim_store.save(str(sid), "dcgpu", entry)


@sim_store.locked
def drop_session(session_id) -> None:
    sim_store.delete(str(session_id), "dcgpu")


def _is_site(S: dict) -> bool:
    return S.get("kind") == "site"


def _publish(sid: str, S: dict) -> None:
    """Mirror the site's servers and compute trays into the shared server registry (CMDB identity, monitoring, consoles)."""
    if not _is_site(S):
        return
    try:
        from apps.labs.provisioner.simulation.server_identity import _upsert_if_changed

        for a in S["assets"].values():
            if a["type"] not in ("server", "compute_tray"):
                continue
            bad = [kind for _, kind, _ in D.problems(S, a)]
            _upsert_if_changed(sid, {
                "id": f"dcgpu-{a['id']}", "hostname": a["id"], "primary_ip": a["ip"], "power": "on" if D.up(a) else "off",
                "physical_location": {"room": "AI hall", "rack": a["rack"], "u_position": a["u"]},
                "serial": a["serial"], "firmware": {"bmc": a["fw"]["bmc"], "vbios": a["fw"]["gpu"]},
                "gpus": [{"index": g["idx"], "model": g["part"], "serial": g["serial"],
                          "health": "faulty" if g["fault"] else "ok"} for g in a["gpus"]],
                "tags": {"persona": "datacenter", "sched": a["sched"], "problems": ",".join(sorted(set(bad))),
                         "appears_in": ["datacenter", "terminal"]},
            }, source="datacenter")
    except Exception:
        logger.debug("dcgpu: could not publish server records for %s", sid, exc_info=True)


def _ensure(session_id, slug: str = "") -> dict:
    sid = str(session_id)
    entry = _load(sid)
    if entry is None:
        from .dcgpu_labs import LABS
        if not LABS.has_lab(slug):
            raise KeyError(f"unknown GPU hall lab {slug!r}")
        S = M.build_hall(slug.lower())
        LABS.setup_lab(S, slug)
        entry = {"session_id": sid, "scenario_slug": slug, "state": S}
        _save(sid, entry)
        _publish(sid, S)
    return entry


def _snapshot(S: dict) -> dict:
    return D.snapshot(S) if _is_site(S) else M.hall_snapshot(S)


def twin_snapshot(session_id=None, scenario_slug: str = "") -> dict:
    """Snapshot for the datacenter twin: a lab session's hall, or the healthy default hall when there is no session."""
    if session_id is not None:
        entry = _load(str(session_id))
        if entry:
            return _snapshot(entry["state"])
        if scenario_slug:
            return _snapshot(_ensure(session_id, scenario_slug)["state"])
    return M.hall_snapshot(M.build_hall())


@sim_store.locked
def get_state(session_id, scenario_slug: str = "") -> dict:
    entry = _ensure(session_id, scenario_slug)
    S = entry["state"]
    from .dcgpu_labs import LABS
    slug = S.get("lab_slug", scenario_slug)
    return {"session_id": str(session_id), "scenario_slug": slug, "graded": True, "modelled": True, "lab": LABS.lab_block(S, slug),
            "goal": S.get("goal"), "limitations": LABS.labs[slug.lower()]["limitations"], "hall": _snapshot(S),
            "actions": {"mutating": list((D if _is_site(S) else A).MUTATING), "read_only": list((D if _is_site(S) else A).READONLY)}}


@sim_store.locked
def apply_action(session_id, action: str, payload: dict | None = None) -> dict:
    entry = _load(str(session_id))
    if not entry:
        return {"ok": False, "error": "GPU hall lab session not found"}
    S = entry["state"]
    res = (D if _is_site(S) else A).run(S, str(action), dict(payload or {}))
    _save(str(session_id), entry)
    if res.get("ok") and str(action) not in D.READONLY:
        _publish(str(session_id), S)
    return res


def validate_dcgpu_lab(session_id, scenario_slug: str = "") -> tuple[bool, str]:
    from .dcgpu_labs import LABS
    try:
        entry = _load(str(session_id)) or _ensure(session_id, scenario_slug)
    except KeyError:
        return False, "NO_VALIDATION_SCRIPT"
    res = LABS.validate(entry["state"], entry["state"].get("lab_slug", scenario_slug))
    return res if res is not None else (False, "NO_VALIDATION_SCRIPT")


def lab_task_results(session_id, scenario_slug: str = "") -> list[dict] | None:
    from .dcgpu_labs import LABS
    if not LABS.has_lab(scenario_slug):
        return None
    return LABS.task_results(_ensure(session_id, scenario_slug)["state"], scenario_slug)


def validate_dcgpu_task(session_id, scenario_slug: str, task_id: str) -> tuple[bool, str] | None:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return None
    for t in results:
        if t["id"] == task_id:
            return (True, "Task complete") if t["done"] else (False, t["detail"] or "Not done yet")
    return False, f"Unknown task {task_id}"


def _resources(entry: dict) -> list[dict]:
    S = entry["state"]
    rows = []
    if _is_site(S):
        for a in S["assets"].values():
            probs = D.problems(S, a)
            status = ("maintenance" if a["sched"] == "drain" else "down" if not D.up(a)
                      else "degraded" if probs else "up")
            rows.append(sim_store.resource("dcgpu", a["type"], a["id"], status, scope=a["rack"]))
    else:
        for nid, n in S["nodes"].items():
            status = ("maintenance" if n["sched"] == "drain" else "down" if n["power"] != "on"
                      else "degraded" if any(g["fault"] for g in n["gpus"]) else "up")
            rows.append(sim_store.resource("dcgpu", "server", nid, status))
    return rows


sim_store.register("dcgpu", prefix="dcgpu_session", ttl=SESSION_TTL, resources=_resources, drop=drop_session)
