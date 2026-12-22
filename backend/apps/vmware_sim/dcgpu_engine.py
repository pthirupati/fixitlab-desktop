"""Session engine for the graded `dcgpu-*` GPU-hall labs (one session = one modelled hall in the Django cache).

Actions are the typed operator procedures in `dcgpu_actions`; there is no one-click fix. Grading is `dcgpu_labs.LABS`.
Twin contract: `twin_snapshot(session_id=None)` returns `dcgpu_model.hall_snapshot` for a session (or a healthy default hall).
Nothing here talks to hardware; every number is modelled.
"""

from __future__ import annotations

import json

from django.core.cache import cache

from . import dcgpu_actions as A
from . import dcgpu_model as M

SESSION_TTL = 7200


def _key(sid) -> str:
    return f"dcgpu_session:{sid}"


def _load(sid) -> dict | None:
    raw = cache.get(_key(sid))
    if raw is None:
        return None
    return json.loads(raw) if isinstance(raw, str) else raw


def _save(sid, entry: dict) -> None:
    cache.set(_key(sid), json.dumps(entry, default=str), SESSION_TTL)


def drop_session(session_id) -> None:
    cache.delete(_key(str(session_id)))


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
    return entry


def twin_snapshot(session_id=None, scenario_slug: str = "") -> dict:
    """Snapshot for the datacenter twin: a lab session's hall, or the healthy default hall when there is no session."""
    if session_id is not None:
        entry = _load(str(session_id))
        if entry:
            return M.hall_snapshot(entry["state"])
        if scenario_slug:
            return M.hall_snapshot(_ensure(session_id, scenario_slug)["state"])
    return M.hall_snapshot(M.build_hall())


def get_state(session_id, scenario_slug: str = "") -> dict:
    entry = _ensure(session_id, scenario_slug)
    S = entry["state"]
    from .dcgpu_labs import LABS
    slug = S.get("lab_slug", scenario_slug)
    return {"session_id": str(session_id), "scenario_slug": slug, "graded": True, "modelled": True, "lab": LABS.lab_block(S, slug),
            "goal": S.get("goal"), "limitations": LABS.labs[slug.lower()]["limitations"], "hall": M.hall_snapshot(S),
            "actions": {"mutating": list(A.MUTATING), "read_only": list(A.READONLY)}}


def apply_action(session_id, action: str, payload: dict | None = None) -> dict:
    entry = _load(str(session_id))
    if not entry:
        return {"ok": False, "error": "GPU hall lab session not found"}
    res = A.run(entry["state"], str(action), dict(payload or {}))
    _save(str(session_id), entry)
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
