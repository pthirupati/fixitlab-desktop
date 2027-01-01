"""Graded physical-data-centre labs on top of the DCIM digital-twin engine.

A lab is a planted fault in the engine's own world model plus a checklist of tasks. Every task is a predicate over
the engine state (component health, power state, thermal readings, feeds, link state) — never the legacy `broken`
flag, which several engine actions clear as a side effect. The lab passes only when EVERY task holds AND every
constraint holds (collateral damage such as powering down other servers fails the lab). Predicates fail closed.

`clear_failure` and `inject_failure` are training tools that repair or plant faults without the work; they are
refused in graded labs. Everything here is a model of a facility, not measurements from real hardware; each lab
states its simplifications in `limitations`.

Family modules register their labs at import time:
    from . import datacenter_labs as dl
    dl.register("dc-xyz", title=..., ticket=..., setup=fn(state), tasks=[(id, text, hint, pred)], constraints=[pred])
"""

from __future__ import annotations

from typing import Callable

Pred = Callable[[dict], "tuple[bool, str]"]

LABS: dict[str, dict] = {}
CROSS: dict[str, dict] = {}   # hardware sides of cross-technology labs (apps.labs.crosstech)


def _get(slug: str | None) -> dict | None:
    key = (slug or "").lower()
    return LABS.get(key) or CROSS.get(key)


def register(slug: str, *, title: str, ticket: str, setup: Callable[[dict], None],
             tasks: list[tuple[str, str, str, Pred]], constraints: list[Pred] | None = None,
             limitations: list[str] | None = None) -> None:
    if slug in LABS:
        raise ValueError(f"duplicate datacenter lab {slug}")
    ids = [t[0] for t in tasks]
    if len(set(ids)) != len(ids) or len(tasks) < 2:
        raise ValueError(f"{slug}: needs at least two tasks with distinct ids")
    LABS[slug] = {"title": title, "ticket": ticket, "setup": setup, "tasks": tasks,
                  "constraints": list(constraints or []), "limitations": list(limitations or [])}


def _load_families() -> None:
    """Import every family module once so LABS is complete wherever it is read."""
    import importlib
    for name in ("datacenter_labs_hw", "datacenter_labs_facility", "datacenter_labs_net", "dc_support_labs", "datacenter_labs_aiops",
                 "datacenter_labs_aihall", "datacenter_labs_parts"):
        try:
            importlib.import_module(f"apps.vmware_sim.{name}")
        except ModuleNotFoundError as exc:  # a family not written yet; anything else is a real error
            if exc.name != f"apps.vmware_sim.{name}":
                raise
    _load_composites()


_composites_done = False


def _load_composites() -> None:
    global _composites_done
    if not _composites_done:
        _composites_done = True
        from . import practice_composites
        practice_composites.datacenter()


def has_lab(slug: str | None) -> bool:
    _load_families()
    return _get(slug) is not None


def clean_floor(state: dict) -> None:
    """Start from a healthy hall. The default world plants a dead PSU and a dead GPU for the legacy lab; a graded lab
    must show only its OWN fault (and the service-impact view must not blame unrelated outages)."""
    from . import datacenter_engine as eng
    for srv in state.get("servers", []):
        for k in srv["components"]:
            srv["components"][k] = "healthy"
        srv["power_state"] = "on"
        srv["bmc"]["power"] = "on"
        hw = srv.get("hardware") or {}
        for key in ("psus", "fans", "storage"):
            for part in hw.get(key) or []:
                part["status"] = "healthy"
        for cable in hw.get("cables") or []:
            cable["status"] = "seated"
    eng._recompute_facility(state)


def setup_lab(state: dict, slug: str) -> None:
    lab = _get(slug)
    clean_floor(state)
    lab["setup"](state)
    state["graded"] = True
    state["lab_slug"] = slug.lower()
    state["broken"] = {}  # the legacy flag plays no part in grading
    state["goal"] = {"title": lab["title"], "objective": lab["ticket"]}


def _run(pred: Pred, state: dict) -> tuple[bool, str]:
    try:
        ok, why = pred(state)
    except Exception as exc:  # a malformed state fails the task, never the check
        return False, f"could not evaluate this check ({exc.__class__.__name__})"
    return bool(ok), "" if ok else why


def task_results(state: dict, slug: str) -> list[dict] | None:
    _load_families()
    lab = _get(slug)
    if lab is None:
        return None
    out = []
    for tid, text, hint, pred in lab["tasks"]:
        done, why = _run(pred, state)
        out.append({"id": tid, "text": text, "do": hint, "done": done, "detail": why})
    return out


def lab_block(state: dict, slug: str) -> dict | None:
    tasks = task_results(state, slug)
    if tasks is None:
        return None
    return {"tasks": tasks, "done": sum(1 for t in tasks if t["done"]), "total": len(tasks)}


def validate(state: dict, slug: str) -> tuple[bool, str] | None:
    _load_families()
    lab = _get(slug)
    if lab is None:
        return None
    for res in task_results(state, slug) or []:
        if not res["done"]:
            return False, res["detail"] or f"not done yet: {res['text']}"
    for pred in lab["constraints"]:
        ok, why = _run(pred, state)
        if not ok:
            return False, why
    return True, f"{lab['title']}: every task is complete and nothing else was disturbed"


GRADED_REFUSAL = ("This lab is graded on the real state of the facility. The Clear fault and Inject failure training "
                  "tools are disabled here: repair the hardware, power or cooling itself.")


# ── helpers shared by the family modules ────────────────────────────────────

def server(state: dict, asset_id: str) -> dict:
    return next((s for s in state.get("servers", []) if s.get("id") == asset_id), {})


def all_other_servers_up(state: dict, except_ids: set[str]) -> tuple[bool, str]:
    for s in state.get("servers", []):
        if s["id"] in except_ids:
            continue
        if s.get("power_state") != "on":
            return False, f"{s.get('hostname', s['id'])} was powered down — only the faulted equipment may be touched"
    return True, ""


# ── network probes + evidence (family: network / optical / provisioning) ─────
# ping / traceroute / iperf in the base engine are string-driven and ignore the fabric. In a graded lab the network
# family module installs NET_PROBE, which computes the answer from the live switch/trunk/protocol state instead.

NET_PROBE: Callable | None = None


def net_probe(state: dict, kind: str, target: str, **kw):
    """Return the probe result for a graded lab, or None when the lab has no opinion (legacy behaviour applies)."""
    if not state.get("graded"):
        return None
    _load_families()
    if NET_PROBE is None:
        return None
    try:
        return NET_PROBE(state, kind, target, **kw)
    except Exception:  # a probe must never break the action that called it
        return None


def record_evidence(state: dict, kind: str, target: str, **fields) -> None:
    """Remember what the learner looked at (CLI shows, traces, pings, PXE attempts) so a task can require diagnosis."""
    if not state.get("graded"):
        return
    seq = int(state.get("net_evidence_seq") or 0) + 1
    state["net_evidence_seq"] = seq
    ev = state.setdefault("net_evidence", [])
    ev.append({"seq": seq, "kind": kind, "target": target, **fields})
    del ev[:-300]
