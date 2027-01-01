"""In-memory NetApp ONTAP System Manager simulator for storage training labs.

Server-authoritative, session-cached (Django cache / Redis) mirror of ONTAP
System Manager: clusters, SVMs (storage virtual machines), aggregates, volumes,
LUNs, SnapMirror relationships, and NFS/CIFS exports.
"""

from __future__ import annotations

import copy
import json
import logging
import time

from apps.labs.provisioner.simulation import sim_store

from .netapp_v2_facades import apply_v2_action, ensure_v2, seed_v2
from .netapp_compliance import apply_compliance_action, commitment, ensure_compliance, snaplock_delete_blocker
from . import fabric, netapp_nvme_mav
from .netapp_dr import REMOTE_NAME, apply_dr_action, ensure_dr, find_any_volume, is_remote_svm
from .netapp_ops import apply_ops_action, authorize, df_rows, ensure_ops, record_denial, refresh_lags
from .netapp_storage import (
    apply_storage_action, ensure_storage, lif_usable, performance_series, storage_alerts, volume_unavailable_reason,
)
from .netapp_objects import (
    apply_object_action, dashboard as _dashboard, ensure_objects, evaluate_export, performance as _performance,
    seed_objects, sync_exports_view,
)

SESSION_TTL = 7200


def _load(session_id: str) -> dict | None:
    return sim_store.load(session_id, "netapp")


def _save(session_id: str, entry: dict) -> None:
    sim_store.save(session_id, "netapp", entry)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _event(state: dict, message: str, severity: str = "info") -> None:
    entry = {"time": _now_iso(), "message": message, "severity": severity}
    state.setdefault("events", []).insert(0, entry)
    state.setdefault("activity_log", []).insert(0, entry)
    state["activity_log"] = state["activity_log"][:200]
    if severity in ("success", "warning") and not message.startswith(("mount ", "Signed in")):
        jobs = state.setdefault("jobs", [])
        jobs.insert(0, {"id": 1000 + len(jobs), "name": message, "state": "success",
                        "node": "node-01", "start": entry["time"], "duration": "00:00:01"})
        state["jobs"] = jobs[:100]


def _base_state() -> dict:
    state = _base_state_core()
    ensure_objects(state)
    ensure_storage(state)
    ensure_ops(state)
    ensure_dr(state)
    ensure_compliance(state)
    return state


def _base_state_core() -> dict:
    return {
        "session": {"logged_in": False, "user": ""},
        "summary": {"version": "ONTAP 9.14.1", "cluster": "fixitlab-cluster"},
        "clusters": [
            {"name": "fixitlab-cluster", "nodes": 2, "health": "ok", "ha_partner": "node-02"},
        ],
        "nodes": [
            {"name": "node-01", "model": "AFF-A400", "uptime": "42d", "state": "up"},
            {"name": "node-02", "model": "AFF-A400", "uptime": "42d", "state": "up"},
        ],
        "svms": [
            {"name": "svm-prod", "state": "running", "protocols": ["nfs", "cifs", "iscsi"]},
            {"name": "svm-dr", "state": "running", "protocols": ["nfs"]},
        ],
        "aggregates": [
            {"name": "aggr1", "size_gb": 5000, "used_gb": 1800, "state": "online", "svm": "svm-prod", "raid": "raid_dp"},
            {"name": "aggr2", "size_gb": 5000, "used_gb": 500, "state": "online", "svm": "svm-dr", "raid": "raid_dp"},
        ],
        "volumes": [
            {"name": "vol_web_data", "svm": "svm-prod", "aggregate": "aggr1", "size_gb": 100, "used_gb": 95, "state": "online", "type": "rw"},
            {"name": "vol_db_data", "svm": "svm-prod", "aggregate": "aggr1", "size_gb": 200, "used_gb": 120, "state": "online", "type": "rw"},
            {"name": "vol_dr_copy", "svm": "svm-dr", "aggregate": "aggr2", "size_gb": 100, "used_gb": 40, "state": "online", "type": "dp"},
        ],
        "luns": [
            {"path": "/vol/vol_db_data/lun0", "size_gb": 150, "svm": "svm-prod", "mapped": False, "os_type": "linux"},
        ],
        "snapshots": [
            {"name": "vol_web_data.daily.20260719", "volume": "vol_web_data", "size_gb": 2.1, "created": _now_iso()},
        ],
        "qtrees": [
            {"name": "qt_users", "volume": "vol_web_data", "security_style": "unix", "oplocks": True},
        ],
        "network_interfaces": [
            {"name": "svm-prod-data", "svm": "svm-prod", "address": "10.0.10.50", "home_port": "e0a", "status": "up"},
            {"name": "svm-dr-data", "svm": "svm-dr", "address": "10.0.20.50", "home_port": "e0a", "status": "up"},
        ],
        "snapmirrors": [
            {"id": "sm1", "source": "svm-prod:vol_web_data", "destination": "svm-dr:vol_dr_copy", "state": "snapmirrored", "lag": "00:05:00"},
        ],
        "exports": [
            {"volume": "vol_web_data", "policy": "default", "clients": ["10.0.0.0/24"], "rules": "rw"},
        ],
        "hosts": [
            {"name": "app01", "ip": "10.0.20.15", "role": "NFS/iSCSI client"},
        ],
        "mount_tests": [],
        "activity_log": [],
        "goal": {"title": "NetApp storage lab", "objective": "Grow vol_web_data before it runs out of space."},
        "broken": {"volume_near_full": "vol_web_data"},
        "events": [],
        **seed_v2(),
        **seed_objects(),
    }


def _apply_preset(state: dict, slug: str) -> None:
    slug = (slug or "").lower()
    from .netapp_labs import setup_lab
    if setup_lab(state, slug):
        ensure_objects(state)
        ensure_storage(state)
        ensure_ops(state)
        ensure_dr(state)
        ensure_compliance(state)
        return
    if "snapmirror" in slug and ("break" in slug or "failover" in slug):
        state["goal"] = {"title": "Break SnapMirror", "objective": "Break the SnapMirror relationship to promote the DR copy."}
        state["broken"] = {"needs_break_mirror": "sm1"}
    elif "snapmirror" in slug or "replicat" in slug:
        state["goal"] = {"title": "Create SnapMirror", "objective": "Create a SnapMirror relationship from vol_db_data to the DR SVM."}
        state["broken"] = {"needs_snapmirror": "vol_db_data"}
    elif "lun" in slug or "iscsi" in slug:
        state["goal"] = {"title": "Mount LUN", "objective": "Map the unmapped LUN to an initiator host."}
        state["broken"] = {"lun_unmapped": "/vol/vol_db_data/lun0"}
    elif "export" in slug or "nfs" in slug:
        state["goal"] = {"title": "Create NFS export", "objective": "Create an export policy rule so vol_db_data is reachable via NFS."}
        state["broken"] = {"needs_export": "vol_db_data"}
    elif "resize" in slug or "grow" in slug or "expand" in slug:
        state["goal"] = {"title": "Resize volume", "objective": "Grow vol_web_data before it runs out of space."}
        state["broken"] = {"volume_near_full": "vol_web_data"}
    elif "volume" in slug and "create" in slug:
        state["goal"] = {"title": "Create volume", "objective": "Create a new volume on aggr1 for the application team."}
        state["broken"] = {"needs_volume": True}
    elif "svm" in slug or "vserver" in slug or "learn-svm" in slug:
        # Academy SVM labs grade on svm-prod running + NFS (state_assertions).
        state["goal"] = {
            "title": "Bring SVM online",
            "objective": "Start svm-prod and restore the NFS protocol.",
        }
        state["broken"] = {"svm_stopped": "svm-prod", "needs_nfs": "svm-prod"}
        for svm in state.get("svms") or []:
            if svm.get("name") == "svm-prod":
                svm["state"] = "stopped"
                svm["protocols"] = [p for p in (svm.get("protocols") or []) if p != "nfs"] or ["cifs"]


def _ensure(session_id: str, slug: str = "") -> dict:
    entry = _load(session_id)
    if entry is None:
        state = _base_state()
        _apply_preset(state, slug)
        entry = {"session_id": str(session_id), "scenario_slug": slug, "state": state}
        _save(session_id, entry)
        near_full = state.get("broken", {}).get("volume_near_full")
        if near_full:
            try:
                from apps.labs.provisioner.simulation.chaos_engine import inject as _chaos_inject
                _chaos_inject(session_id, "fill_disk", near_full, detail={"console": "netapp"})
            except Exception:  # pragma: no cover
                pass
    return entry


_ensure_session = _ensure


@sim_store.locked
def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure(session_id, scenario_slug)
    keys_before = set(entry["state"].keys())
    ensure_v2(entry["state"])
    ensure_objects(entry["state"])
    ensure_storage(entry["state"])
    ensure_ops(entry["state"])
    ensure_dr(entry["state"])
    ensure_compliance(entry["state"])
    refresh_lags(entry["state"])
    if set(entry["state"].keys()) != keys_before:
        _save(session_id, entry)
    live = None
    if fabric.linked(entry.get("scenario_slug") or scenario_slug, session_id):
        live = fabric.attach_view(session_id, entry)  # seeds the ESXi objects and reconciles the VMware session
        entry["state"] = _load(str(session_id))["state"]
    state = copy.deepcopy(entry["state"])
    if live is not None:
        state["vmware"] = live["vmware"]
        consumers = fabric.consumers(live["vmware"]["inventory"], state)
        for vol in state.get("volumes", []):
            vol["consumers"] = consumers.get(vol["name"], [])
        for lun in state.get("luns", []):
            lun["consumers"] = consumers.get(lun["path"], [])
    state["dashboard"] = _dashboard(state)
    state["performance"] = state["dashboard"]["performance"]
    state["performance_series"] = performance_series(state["performance"])
    from .netapp_copy import goal_for
    from .netapp_tasks import task_results
    ticket = goal_for(entry.get("scenario_slug") or scenario_slug)
    if ticket:
        state["goal"] = ticket  # the ticket the learner reads: title + outcome, never a diagnosis or a fix step
    tasks = task_results(live if live is not None else state, entry.get("scenario_slug") or scenario_slug)
    if tasks is not None:
        state["lab"] = {"tasks": tasks, "done": sum(1 for t in tasks if t["done"]), "total": len(tasks)}
    if "vmware" in state:
        state["vmware"] = {k: v for k, v in state["vmware"].items() if k != "inventory"}  # the console never needs the raw vCenter inventory
    try:
        from apps.labs.provisioner.simulation.server_identity import sync_netapp_storage
        sync_netapp_storage(session_id, state)
    except Exception:
        pass
    return {
        "session_id": str(session_id),
        "scenario_slug": entry.get("scenario_slug") or scenario_slug,
        "state": state,
        "goal": state.get("goal", {}),
        "events": state.get("events", []),
    }


@sim_store.locked
def drop_session(session_id: str) -> None:
    sim_store.delete(session_id, "netapp")


def _find_volume(state: dict, name: str) -> dict | None:
    return next((v for v in state.get("volumes", []) if v.get("name") == name), None)


def _find_aggregate(state: dict, name: str) -> dict | None:
    return next((a for a in state.get("aggregates", []) if a.get("name") == name), None)


def _aggr_free_gb(aggr: dict) -> int:
    """Free space on an aggregate, floored at 0.

    used_gb is the aggregate's own allocated figure (aggr1 ships 1800GB used
    against 5000GB with only 300GB of that from the seeded volumes), not a
    derived sum — so provisioning has to add to it rather than recompute it.
    """
    return max(0, int(aggr.get("size_gb", 0)) - int(aggr.get("used_gb", 0)))


def _lun_volume(lun: dict) -> str:
    """Containing volume for a LUN.

    Seeded LUNs carry it only inside the path (`/vol/vol_db_data/lun0`); LUNs
    created through the engine record it explicitly.
    """
    if lun.get("volume"):
        return lun["volume"]
    parts = (lun.get("path") or "").split("/")
    return parts[2] if len(parts) > 3 and parts[1] == "vol" else ""


def _volume_free_for_luns_gb(state: dict, vol: dict) -> int:
    """Space left in a volume once its existing LUNs are subtracted.

    LUNs are space-reserved against the volume they live in, so provisioning
    has to charge the full LUN size rather than its consumed bytes.
    """
    allocated = sum(
        int(l.get("size_gb", 0))
        for l in state.get("luns", [])
        if _lun_volume(l) == vol.get("name")
    )
    return max(0, int(vol.get("size_gb", 0)) - allocated)


def _mount_blocker(state: dict, host: dict, volume: str, mode: str = "rw") -> str | None:
    """Why an NFS mount of `volume` from `host` would fail, or None if it would succeed."""
    vol = _find_volume(state, volume)
    if not vol:
        return f"mount: volume {volume or '(none)'} does not exist"
    if vol.get("state") != "online":
        return f"mount: volume {volume} is offline"
    svm = next((s for s in state.get("svms", []) if s.get("name") == vol.get("svm")), None) or {}
    if svm.get("state") != "running":
        return f"mount: no response from {svm.get('name')} — the SVM is {svm.get('state') or 'missing'}"
    unavailable = volume_unavailable_reason(state, vol)
    if unavailable:
        return f"mount: volume {volume} is unavailable — {unavailable}"
    if "nfs" not in (svm.get("protocols") or []):
        return f"mount: NFS is not enabled on SVM {svm.get('name')}"
    lifs = [n for n in state.get("network_interfaces", []) if n.get("svm") == svm.get("name")]
    if lifs and not any(lif_usable(state, n)[0] for n in lifs):
        return f"mount: no route to host — {lif_usable(state, lifs[0])[1]}"
    ok, why = evaluate_export(state, volume, host.get("ip", ""), mode)
    return None if ok else f"mount: {why}"


PERSIST_ON_FAIL = {"mount_remote", "autosupport_invoke"}

logger = logging.getLogger(__name__)


@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    """Run one console action. A malformed request (wrong types, junk values) is refused with an error the learner
    can read instead of crashing the request: nothing is saved unless a handler completes, so a refused call leaves
    the cluster exactly as it was."""
    if not isinstance(action, str) or not action:
        return {"ok": False, "error": "Missing action"}
    if payload is not None and not isinstance(payload, dict):
        return {"ok": False, "error": "Invalid request: the payload must be an object"}
    try:
        result = _apply_action(session_id, action, payload)
        if result.get("ok"):
            _reflect_in_vmware(session_id)
            _sync_guest_luns(session_id)
        return result
    except (TypeError, ValueError, AttributeError, KeyError, IndexError, OverflowError, ArithmeticError) as exc:
        logger.warning("netapp action %s refused for malformed input: %s: %s", action, type(exc).__name__, exc)
        return {"ok": False, "error": f"Invalid request: one of the values for {action.replace('_', ' ')} has the wrong type or format"}


def _sync_guest_luns(session_id: str) -> None:
    """Tell the lab terminal which of the LUNs it was given the array still serves."""
    from apps.labs.provisioner.simulation import netapp_bridge
    entry = _load(session_id)
    if not entry or not netapp_bridge.tracked_paths(str(session_id)):
        return
    state = entry["state"]
    stopped = {s.get("name") for s in state.get("svms", []) if s.get("state", "running") != "running"}
    served = set()
    for lun in state.get("luns", []):
        vol = _find_volume(state, _lun_volume(lun))
        if (lun.get("igroups") or lun.get("mapped")) and lun.get("svm") not in stopped and lun.get("state", "online") == "online" \
                and (not vol or (vol.get("state") == "online" and not volume_unavailable_reason(state, vol))):
            served.add(lun.get("path"))
    netapp_bridge.sync_luns(str(session_id), served)


def _reflect_in_vmware(session_id: str) -> None:
    """Bring vCenter up to date at once, so the resource index and its events do not wait for the next console read."""
    entry = _load(session_id)
    if not entry or not fabric.linked(entry.get("scenario_slug"), session_id):
        return
    try:
        fabric.refresh(session_id, na_entry=entry)
    except Exception:  # the array change is already saved; the next read of either console retries
        logger.warning("netapp: could not reflect a change in vCenter for %s", session_id, exc_info=True)


def _resources(entry: dict) -> list[dict]:
    """Nodes, aggregates, volumes and LUNs for the shared resource index (see sim_store)."""
    state = entry.get("state") or {}
    out, nodes, aggrs, vols = [], {}, {}, {}
    svms = {s.get("name"): s.get("state") for s in state.get("svms", [])}
    for n in state.get("nodes", []):
        row = sim_store.resource("netapp", "storage_node", n["name"], "up" if n.get("state", "up") == "up" else "down")
        nodes[n["name"]] = row["id"]
        out.append(row)
    for a in state.get("aggregates", []):
        served = volume_unavailable_reason(state, {"aggregate": a["name"]}) is None
        row = sim_store.resource("netapp", "aggregate", a["name"], "up" if served else "down",
                                 depends_on=[nodes[a["node"]]] if a.get("node") in nodes else [])
        aggrs[a["name"]] = row["id"]
        out.append(row)
    for v in state.get("volumes", []):
        if v.get("state") != "online" or svms.get(v.get("svm"), "running") != "running" or volume_unavailable_reason(state, v):
            status = "down"
        elif float(v.get("used_gb") or 0) >= float(v.get("size_gb") or 0):
            status = "degraded"
        else:
            status = "up"
        row = sim_store.resource("netapp", "volume", v["name"], status,
                                 depends_on=[aggrs[v["aggregate"]]] if v.get("aggregate") in aggrs else [],
                                 attrs={"svm": v.get("svm"), "size_gb": v.get("size_gb"), "used_gb": v.get("used_gb")})
        vols[v["name"]] = row
        out.append(row)
    for lun in state.get("luns", []):
        vol = vols.get(_lun_volume(lun))
        out.append(sim_store.resource("netapp", "lun", lun["path"], "down" if vol and vol["status"] == "down" else "up",
                                      depends_on=[vol["id"]] if vol else []))
    return out


def _apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    entry = _load(session_id)
    if not entry:
        return {"ok": False, "error": "NetApp session not found"}
    state = entry["state"]
    broken = state.get("broken") or {}

    if action == "login":
        state["session"] = {"logged_in": True, "user": payload.get("user") or "admin", "role": "admin"}
        _event(state, "Signed in to System Manager", "info")
        _save(session_id, entry)
        return {"ok": True, "message": "Logged in"}

    if not state.get("session", {}).get("logged_in"):
        return {"ok": False, "error": "Sign in to System Manager first"}

    denied = authorize(state, action)
    if denied:
        record_denial(state, action, denied)
        _event(state, f"Denied: {denied}", "warning")
        _save(session_id, entry)
        return {"ok": False, "error": denied}

    held = netapp_nvme_mav.gate(state, action, payload)
    if held:
        _save(session_id, entry)  # the approval request
        return {"ok": False, "error": held}
    done = netapp_nvme_mav.apply(state, action, payload)
    if done is not None:
        if done["ok"]:
            _event(state, done["message"], "info")
            _save(session_id, entry)
        return done

    if action == "create_volume":
        name = (payload.get("name") or "new_vol").strip()
        svm = payload.get("svm") or "svm-prod"
        aggregate = payload.get("aggregate") or "aggr1"
        size_gb = int(payload.get("size_gb") or 50)
        if _find_volume(state, name):
            return {"ok": False, "error": f"Volume {name} already exists"}
        if size_gb <= 0:
            return {"ok": False, "error": "Volume size must be greater than 0GB"}
        aggr = _find_aggregate(state, aggregate)
        if not aggr:
            return {"ok": False, "error": f"Aggregate {aggregate} not found"}
        free_gb = _aggr_free_gb(aggr)
        guarantee = payload.get("guarantee") or "volume"
        if guarantee not in ("volume", "none"):
            return {"ok": False, "error": "guarantee must be volume or none"}
        if guarantee == "volume" and size_gb > free_gb:
            return {
                "ok": False,
                "error": (
                    f"Aggregate {aggregate} has only {free_gb}GB free — "
                    f"cannot provision a {size_gb}GB volume"
                ),
            }
        state.setdefault("volumes", []).append({
            "name": name, "svm": svm, "aggregate": aggregate, "size_gb": size_gb,
            "used_gb": 0, "state": "online", "type": payload.get("type") or "rw", "guarantee": guarantee,
        })
        ensure_storage(state)
        ensure_objects(state)
        # Thick volumes reserve their full size; thin ("none") volumes reserve nothing.
        if guarantee == "volume":
            aggr["used_gb"] = int(aggr.get("used_gb", 0)) + size_gb
        broken.pop("needs_volume", None)
        _event(state, f"Volume {name} created ({size_gb}GB) on {aggregate}", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Volume created"}

    if action == "resize_volume":
        name = payload.get("name") or broken.get("volume_near_full") or ""
        vol = _find_volume(state, name)
        if not vol:
            return {"ok": False, "error": f"Volume {name} not found"}
        new_size = int(payload.get("size_gb") or (vol.get("size_gb", 100) * 2))
        current_size = int(vol.get("size_gb", 0))
        if new_size == current_size:
            return {"ok": False, "error": "New size equals the current size"}
        aggr = _find_aggregate(state, vol.get("aggregate"))
        if not aggr:
            return {"ok": False, "error": f"Aggregate {vol.get('aggregate')} not found"}
        if new_size < current_size:
            floor = float(vol.get("used_gb", 0))
            if new_size < floor:
                return {"ok": False, "error": f"Cannot shrink {name} to {new_size}GB: it holds {floor}GB of data"}
            if vol.get("guarantee", "volume") == "volume":
                aggr["used_gb"] = max(0, int(aggr.get("used_gb", 0)) - (current_size - new_size))
            vol["size_gb"] = new_size
            vol["manual_resizes"] = int(vol.get("manual_resizes", 0)) + 1
            _event(state, f"Volume {name} shrunk to {new_size}GB", "success")
            _save(session_id, entry)
            return {"ok": True, "message": "Volume shrunk"}
        delta_gb = new_size - current_size
        free_gb = _aggr_free_gb(aggr)
        thick = vol.get("guarantee", "volume") == "volume"
        if thick and delta_gb > free_gb:
            return {
                "ok": False,
                "error": (
                    f"Aggregate {aggr['name']} has only {free_gb}GB free — "
                    f"cannot grow {name} by {delta_gb}GB"
                ),
            }
        vol["size_gb"] = new_size
        vol["manual_resizes"] = int(vol.get("manual_resizes", 0)) + 1
        if thick:
            aggr["used_gb"] = int(aggr.get("used_gb", 0)) + delta_gb
        if broken.get("volume_near_full") == name:
            broken.pop("volume_near_full", None)
        _event(state, f"Volume {name} resized to {new_size}GB", "success")
        _save(session_id, entry)
        try:
            from apps.labs.provisioner.simulation.chaos_engine import clear_faults as _chaos_clear
            _chaos_clear(session_id, fault_type="fill_disk", target=name)
        except Exception:  # pragma: no cover
            pass
        return {"ok": True, "message": "Volume resized"}

    if action == "create_snapmirror":
        source = payload.get("source") or "svm-prod:vol_db_data"
        destination = payload.get("destination") or "svm-dr:vol_dr_copy"
        if any(m.get("source") == source and m.get("destination") == destination
               for m in state.get("snapmirrors", [])):
            return {"ok": False, "error": (
                f"A SnapMirror relationship {source} -> {destination} already exists. "
                "Resync it instead of creating another.")}
        src_vol, dst_vol = _find_volume(state, source.split(":")[-1]), _find_volume(state, destination.split(":")[-1])
        if not src_vol:
            return {"ok": False, "error": f"Source volume {source} does not exist"}
        if not dst_vol:
            return {"ok": False, "error": f"Destination volume {destination} does not exist — create a DP volume first"}
        sm_id = f"sm{len(state.get('snapmirrors', [])) + 1}"
        state.setdefault("snapmirrors", []).append({
            "id": sm_id, "source": source, "destination": destination,
            "state": "uninitialized", "lag": "-", "policy": "MirrorAllSnapshots", "schedule": "hourly",
        })
        vol_name = source.split(":")[-1]
        if broken.get("needs_snapmirror") == vol_name:
            broken.pop("needs_snapmirror", None)
        _event(state, f"SnapMirror {source} -> {destination} created (uninitialized)", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "SnapMirror relationship created — initialize it to start the baseline transfer", "id": sm_id}

    if action == "break_mirror":
        sm_id = payload.get("id") or broken.get("needs_break_mirror") or ""
        sm = next((s for s in state.get("snapmirrors", []) if s.get("id") == sm_id), None)
        if not sm:
            return {"ok": False, "error": f"SnapMirror relationship {sm_id} not found"}
        if sm.get("state") == "uninitialized":
            return {"ok": False, "error": f"Relationship {sm_id} is uninitialized — there is nothing to break"}
        sm["state"] = "broken-off"
        dest_vol = find_any_volume(state, (sm.get("destination") or "").split(":")[-1])
        if dest_vol:
            dest_vol["type"] = "rw"
        if broken.get("needs_break_mirror") == sm_id:
            broken.pop("needs_break_mirror", None)
        _event(state, f"SnapMirror {sm_id} broken — destination promoted read-write", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "SnapMirror relationship broken"}

    if action == "create_export":
        volume = payload.get("volume") or broken.get("needs_export") or "vol_web_data"
        vol = _find_volume(state, volume)
        if not vol:
            return {"ok": False, "error": f"Volume {volume} not found"}
        clients = payload.get("clients") or ["0.0.0.0/0"]
        read_write = (payload.get("rules") or "rw") == "rw"
        result = apply_object_action(state, "add_export_rule", {
            "svm": vol["svm"], "policy": payload.get("policy") or vol.get("policy") or "default",
            "clientmatch": clients, "ro": "sys", "rw": "sys" if read_write else "never",
        })
        if not result.get("ok"):
            return result
        if broken.get("needs_export") == volume:
            broken.pop("needs_export", None)
        sync_exports_view(state)
        _event(state, f"Export policy rule added for {volume}", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Export created"}

    if action == "mount_lun":
        path = payload.get("path") or broken.get("lun_unmapped") or ""
        lun = next((l for l in state.get("luns", []) if l.get("path") == path), None)
        if not lun:
            return {"ok": False, "error": f"LUN {path} not found"}
        initiator = payload.get("initiator") or "iqn.1994-05.com.redhat:client1"
        group = next((g for g in state.get("igroups", []) if initiator in g["initiators"] and g["svm"] == lun.get("svm", "svm-prod")), None)
        if group is None:
            name = f"ig_{len(state.get('igroups', [])) + 1}"
            apply_object_action(state, "create_igroup", {"svm": lun.get("svm", "svm-prod"), "name": name, "initiators": [initiator]})
            group = next(g for g in state["igroups"] if g["name"] == name)
        if group["name"] not in lun.get("igroups", []):
            result = apply_object_action(state, "map_lun", {"path": path, "igroup": group["name"]})
            if not result.get("ok"):
                return result
        if broken.get("lun_unmapped") == path:
            broken.pop("lun_unmapped", None)
        _event(state, f"LUN {path} mapped to igroup {group['name']} ({initiator})", "success")
        _save(session_id, entry)
        try:
            from apps.labs.provisioner.simulation import netapp_bridge
            netapp_bridge.record_lun_mapped(
                str(session_id),
                path,
                lun.get("size_gb") or 50,
            )
        except Exception:
            pass
        return {"ok": True, "message": "LUN mapped"}

    if action == "take_snapshot":
        volume = payload.get("volume") or "vol_web_data"
        vol = _find_volume(state, volume)
        if not vol:
            return {"ok": False, "error": f"Volume {volume} not found"}
        name = payload.get("name") or f"{volume}.manual.{int(time.time()) % 100000}"
        state.setdefault("snapshots", []).insert(0, {
            "name": name, "volume": volume, "size_gb": round(float(vol.get("used_gb", 1)) * 0.02, 2),
            "created": _now_iso(),
        })
        _event(state, f"Snapshot {name} created on {volume}", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Snapshot created", "name": name}

    if action == "create_qtree":
        volume = payload.get("volume") or "vol_web_data"
        name = (payload.get("name") or "qt_new").strip()
        if not _find_volume(state, volume):
            return {"ok": False, "error": f"Volume {volume} not found"}
        state.setdefault("qtrees", []).append({
            "name": name, "volume": volume,
            "security_style": payload.get("security_style") or "unix", "oplocks": True, "used_gb": 0,
        })
        _event(state, f"Qtree {name} created on {volume}", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Qtree created"}

    if action == "offline_volume":
        name = payload.get("name") or ""
        vol = _find_volume(state, name)
        if not vol:
            return {"ok": False, "error": f"Volume {name} not found"}
        vol["state"] = "offline"
        _event(state, f"Volume {name} taken offline", "warning")
        _save(session_id, entry)
        return {"ok": True, "message": "Volume offline"}

    if action == "online_volume":
        name = payload.get("name") or ""
        vol = _find_volume(state, name)
        if not vol:
            return {"ok": False, "error": f"Volume {name} not found"}
        vol["state"] = "online"
        _event(state, f"Volume {name} brought online", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Volume online"}

    if action == "create_lun":
        volume = payload.get("volume") or "vol_db_data"
        # `or 50` would swallow an explicit 0, hiding it behind the default and
        # skipping the size guard below.
        raw_size = payload.get("size_gb")
        size_gb = int(raw_size) if raw_size not in (None, "") else 50
        if size_gb <= 0:
            return {"ok": False, "error": "LUN size must be greater than 0GB"}
        vol = _find_volume(state, volume)
        if not vol:
            return {"ok": False, "error": f"Volume {volume} not found"}
        free_gb = _volume_free_for_luns_gb(state, vol)
        if size_gb > free_gb:
            # ONTAP refuses a LUN that cannot fit in its containing volume.
            # Without this the lab would silently over-provision and the
            # capacity objectives below would be ungradeable.
            return {
                "ok": False,
                "error": (
                    f"Volume {volume} has only {free_gb}GB available for LUNs — "
                    f"cannot create a {size_gb}GB LUN. Grow the volume first."
                ),
            }
        path = payload.get("path") or f"/vol/{volume}/lun{len(state.get('luns', []))}"
        state.setdefault("luns", []).append({
            "path": path, "size_gb": size_gb, "svm": payload.get("svm") or "svm-prod",
            "mapped": False, "os_type": payload.get("os_type") or "linux",
            "volume": volume,
        })
        _event(state, f"LUN {path} created ({size_gb}GB)", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "LUN created"}

    if action == "resync_mirror":
        sm_id = payload.get("id") or ""
        sm = next((s for s in state.get("snapmirrors", []) if s.get("id") == sm_id), None)
        if not sm:
            return {"ok": False, "error": f"SnapMirror {sm_id} not found"}
        if sm.get("state") == "uninitialized":
            return {"ok": False, "error": f"Relationship {sm_id} was never initialized — initialize it instead of resyncing"}
        sm["state"] = "snapmirrored"
        sm["lag"] = "00:00:00"
        dest_vol = find_any_volume(state, (sm.get("destination") or "").split(":")[-1])
        if dest_vol:
            dest_vol["type"] = "dp"
        _event(state, f"SnapMirror {sm_id} resynchronized", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "SnapMirror resynced"}

    if action == "start_svm":
        svm = next((x for x in state.get("svms", []) if x.get("name") == payload.get("name")), None)
        if not svm:
            return {"ok": False, "error": f"SVM {payload.get('name')} not found"}
        svm["state"] = "running"
        if broken.get("svm_stopped") == svm["name"]:
            broken.pop("svm_stopped", None)
        _event(state, f"SVM {svm['name']} started", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "SVM started"}

    if action == "enable_protocol":
        svm = next((x for x in state.get("svms", []) if x.get("name") == payload.get("svm")), None)
        protocol = str(payload.get("protocol") or "").lower()
        if not svm:
            return {"ok": False, "error": f"SVM {payload.get('svm')} not found"}
        if protocol not in ("nfs", "cifs", "iscsi", "s3"):
            return {"ok": False, "error": f"Unsupported protocol {protocol or '(none)'}"}
        if protocol not in svm.setdefault("protocols", []):
            svm["protocols"].append(protocol)
        if protocol == "nfs" and broken.get("needs_nfs") == svm["name"]:
            broken.pop("needs_nfs", None)
        _event(state, f"{protocol.upper()} enabled on SVM {svm['name']}", "success")
        _save(session_id, entry)
        return {"ok": True, "message": f"{protocol.upper()} enabled"}

    if action == "delete_snapshot":
        volume, name = payload.get("volume") or "", payload.get("name") or ""
        snaps = state.get("snapshots", [])
        snap = next((x for x in snaps if x.get("volume") == volume and x.get("name") == name), None)
        if not snap:
            return {"ok": False, "error": f"Snapshot {name} not found on volume {volume}"}
        snaps.remove(snap)
        vol = _find_volume(state, volume)
        if vol:
            vol["manual_snapshot_deletes"] = int(vol.get("manual_snapshot_deletes", 0)) + 1
            freed = float(snap.get("size_gb") or 0)
            used = max(0.0, float(vol.get("used_gb", 0)) - freed)
            vol["used_gb"] = int(used) if used == int(used) else round(used, 2)
            if broken.get("volume_near_full") == volume and vol["used_gb"] <= vol.get("size_gb", 0) * 0.85:
                broken.pop("volume_near_full", None)
                try:
                    from apps.labs.provisioner.simulation.chaos_engine import clear_faults as _chaos_clear
                    _chaos_clear(session_id, fault_type="fill_disk", target=volume)
                except Exception:  # pragma: no cover
                    pass
        _event(state, f"Snapshot {name} deleted from {volume}", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Snapshot deleted"}

    if action == "delete_volume":
        name = payload.get("name") or ""
        vol = _find_volume(state, name)
        if not vol:
            return {"ok": False, "error": f"Volume {name} not found"}
        if vol.get("state") == "online":
            return {"ok": False, "error": f"Volume {name} is online — take it offline before deleting it"}
        locked = snaplock_delete_blocker(state, vol)
        if locked:
            return {"ok": False, "error": f"Cannot delete: {locked}"}
        if any(_lun_volume(l) == name for l in state.get("luns", [])):
            return {"ok": False, "error": f"Volume {name} contains LUNs — delete or move them first"}
        if any(name in ((m.get("source") or "").split(":")[-1], (m.get("destination") or "").split(":")[-1])
               for m in state.get("snapmirrors", [])):
            return {"ok": False, "error": f"Volume {name} is part of a SnapMirror relationship — delete the relationship first"}
        state["volumes"].remove(vol)
        state["snapshots"] = [x for x in state.get("snapshots", []) if x.get("volume") != name]
        state["cifs_shares"] = [x for x in state.get("cifs_shares", []) if x.get("volume") != name]
        state.get("workloads", {}).pop(name, None)
        aggr = _find_aggregate(state, vol.get("aggregate"))
        if aggr:
            freed = vol.get("size_gb", 0) if vol.get("guarantee", "volume") == "volume" else vol.get("used_gb", 0)
            aggr["used_gb"] = max(0, int(aggr.get("used_gb", 0)) - int(-(-float(freed) // 1)))
        _event(state, f"Volume {name} deleted ({vol.get('size_gb')}GB returned to {vol.get('aggregate')})", "warning")
        _save(session_id, entry)
        return {"ok": True, "message": "Volume deleted"}

    if action == "test_mount":
        host_name = payload.get("host") or "app01"
        volume = payload.get("volume") or ""
        host = next((h for h in state.get("hosts", []) if h.get("name") == host_name), None)
        if not host:
            return {"ok": False, "error": f"Unknown client host {host_name}"}
        mode = payload.get("mode") or "rw"
        reason = _mount_blocker(state, host, volume, mode)
        record = {"host": host_name, "volume": volume, "mode": mode, "ok": reason is None, "time": _now_iso(),
                  "message": reason or f"{host_name} mounted {volume} ({'read-write' if mode == 'rw' else 'read-only'})"}
        state.setdefault("mount_tests", []).insert(0, record)
        state["mount_tests"] = state["mount_tests"][:20]
        _event(state, f"mount {volume} from {host_name}: {record['message']}",
               "success" if reason is None else "warning")
        _save(session_id, entry)
        if reason:
            return {"ok": False, "error": reason}
        return {"ok": True, "message": record["message"]}

    ensure_v2(state)
    for handler in (apply_dr_action, apply_compliance_action, fabric.apply_fabric_action):
        res = handler(state, action, payload)
        if res is not None:
            if res.get("ok"):
                sync_exports_view(state)
                _event(state, res.get("message") or action, "success")
                _save(session_id, entry)
            elif action in PERSIST_ON_FAIL:
                # A refused attempt is evidence the labs grade on, so it is saved too.
                _event(state, res.get("error") or action, "warning")
                _save(session_id, entry)
            return res
    ops = apply_ops_action(state, action, payload)
    if ops is not None:
        if ops.get("ok"):
            sync_exports_view(state)
            _event(state, ops.get("message") or action, "success")
            _save(session_id, entry)
        return ops
    stor = apply_storage_action(state, action, payload)
    if stor is not None:
        if stor.get("ok"):
            sync_exports_view(state)
            _event(state, stor.get("message") or action, "success")
            _save(session_id, entry)
        elif action == "simulate_write":
            _event(state, stor.get("error") or "write failed", "warning")
            _save(session_id, entry)
        return stor
    obj = apply_object_action(state, action, payload)
    if obj is not None:
        if obj.get("ok"):
            sync_exports_view(state)
            if action == "map_lun" and broken.get("lun_unmapped"):
                # The legacy unmapped-LUN lab is solved by any mapping to an igroup that has an initiator.
                lun = next((l for l in state.get("luns", []) if l.get("path") == broken["lun_unmapped"]), None)
                if lun and any(g["initiators"] for g in state.get("igroups", []) if g["name"] in lun.get("igroups", [])):
                    broken.pop("lun_unmapped", None)
            _event(state, obj.get("message") or action, "success")
            _save(session_id, entry)
        elif action == "test_share_access":
            # A refused access test is evidence the grader needs, so it is persisted too.
            _event(state, f"share access: {obj.get('error')}", "warning")
            _save(session_id, entry)
        return obj
    v2 = apply_v2_action(state, action, payload)
    if v2 is not None:
        if v2.get("ok"):
            _event(state, v2.get("message") or action, "success")
            _save(session_id, entry)
        return v2

    return {"ok": False, "error": f"Unknown action: {action}"}


# Per-key grader feedback. Unlike azure_engine, whose broken dict stores
# human-readable reasons, this engine stores bare targets (a volume name, a
# SnapMirror id) and sometimes just True — so the value cannot be echoed
# directly. Each template names the unmet objective and only interpolates the
# target when there is one worth showing.
_BROKEN_REASONS: dict[str, str] = {
    "volume_near_full": "volume {target} is still near full — grow it",
    "needs_volume": "the requested volume has not been created yet",
    "needs_snapmirror": "no SnapMirror relationship exists for {target} yet",
    "needs_break_mirror": "SnapMirror relationship {target} has not been broken off yet",
    "lun_unmapped": "LUN {target} is not mapped to an initiator yet",
    "needs_export": "volume {target} has no export policy rule yet",
    "svm_stopped": "SVM {target} is stopped — start it",
    "needs_nfs": "NFS is not allowed on SVM {target} — enable it",
}


def _describe_broken(broken: dict) -> str:
    kind = next(iter(broken.keys()))
    target = broken[kind]
    template = _BROKEN_REASONS.get(kind)
    if template is None:
        # Unknown key: still fail CLOSED, and name the key so a missing
        # template shows up as a reportable gap rather than a silent pass.
        return f"unresolved objective ({kind})"
    return template.format(target=target)


def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    """Real per-task results for the objective checklist (None when the lab has no task list)."""
    from .netapp_tasks import task_results
    entry = _load(session_id)
    if not entry:
        return None
    slug = scenario_slug or entry.get("scenario_slug") or ""
    state = fabric.attach_view(session_id, entry) if fabric.linked(slug, session_id) else entry["state"]
    return task_results(state, slug)


def validate_netapp_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return False, "This lab has no per-task checks"
    task = next((t for t in results if t["id"] == task_id), None)
    if not task:
        return False, f"Unknown task {task_id}"
    return (True, "Task complete") if task["done"] else (False, task["detail"] or "Not done yet")


def validate_netapp_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    entry = _load(session_id)
    if not entry:
        return False, "No NetApp session"
    from .netapp_labs import validate_lab
    slug = scenario_slug or entry.get("scenario_slug") or ""
    state = fabric.attach_view(session_id, entry) if fabric.linked(slug, session_id) else entry["state"]
    verdict = validate_lab(state, slug)
    if verdict is not None:
        return verdict
    broken = entry["state"].get("broken") or {}
    if broken:
        return False, f"NetApp lab not complete: {_describe_broken(broken)}"
    if slug.lower() == "ontap-volume-offline":  # the legacy lab keeps its flag grader but also needs its proof task
        from .netapp_tasks import task_results
        left = next((t for t in task_results(state, slug) or [] if not t["done"]), None)
        if left:
            return False, f"NetApp lab not complete: {left['detail']}"
    return True, "NetApp lab objectives met"


# ---------------------------------------------------------------------------
# ONTAP clustershell CLI surface
#
# `volume show`, `snapmirror show` and friends render from the same session
# state System Manager draws, and every write command routes back through
# apply_action so the `broken` flags, capacity arithmetic and the LUN bridge
# behave identically whether the learner clicked or typed. Unknown commands
# return rc!=0 — silently accepting one would leave a lab whose flag never
# cleared looking solved.
# ---------------------------------------------------------------------------

_ONTAP_HINT = "Enter 'help' for the supported command list."


def _ontap_error(message: str, *, rc: int = 1) -> dict:
    return {"ok": False, "rc": rc, "error": message, "stdout": "", "stderr": f"Error: {message}"}


def _ontap_ok(stdout: str, *, message: str = "") -> dict:
    return {"ok": True, "rc": 0, "stdout": stdout, "stderr": "", "message": message or stdout}


def _ontap_run(session_id: str, action: str, payload: dict) -> dict:
    """Delegate a write to apply_action and normalize it to shell shape.

    apply_action returns {ok, message|error} with no rc, but every CLI caller
    (and the grader-facing terminal) keys off rc, so a delegated failure has to
    surface as non-zero rather than a missing key.
    """
    result = apply_action(session_id, action, payload)
    if result.get("ok"):
        message = result.get("message") or ""
        return {**result, "rc": 0, "stdout": message, "stderr": ""}
    error = result.get("error") or "command failed"
    return {**result, "rc": 1, "stdout": "", "stderr": f"Error: {error}"}


def _ontap_parse(tokens: list[str]) -> tuple[list[str], dict[str, str]]:
    """Split ONTAP `-field value` pairs from positional command words.

    ONTAP uses single-dash long options (`-vserver svm-prod -size 200GB`), so
    the parser keys off a leading '-' rather than '--'.
    """
    positionals: list[str] = []
    opts: dict[str, str] = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("-") and len(tok) > 1 and not tok[1].isdigit():
            key = tok.lstrip("-").replace("-", "_")
            if i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
                opts[key] = tokens[i + 1]
                i += 1
            else:
                opts[key] = "true"
        else:
            positionals.append(tok)
        i += 1
    return positionals, opts


def _ontap_size_gb(raw: str) -> int | None:
    """Parse an ONTAP size literal (`200GB`, `1TB`, `500g`, bare `200`)."""
    if not raw:
        return None
    text = str(raw).strip().lower().rstrip("b")
    multiplier = 1
    if text.endswith("t"):
        multiplier, text = 1024, text[:-1]
    elif text.endswith("g"):
        multiplier, text = 1, text[:-1]
    elif text.endswith("m"):
        # Sub-GB requests round down to 0 and are rejected by the size guard.
        multiplier, text = 0, text[:-1]
    try:
        return int(float(text) * multiplier)
    except ValueError:
        return None


def _ontap_table(headers: list[str], rows: list[list[str]]) -> str:
    """ONTAP clustershell listing: header, dashed rule, space-padded columns."""
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(str(cell)))
    lines = [
        " ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip(),
        " ".join("-" * widths[i] for i in range(len(headers))).rstrip(),
    ]
    for row in rows:
        lines.append(" ".join(str(c).ljust(widths[i]) for i, c in enumerate(row)).rstrip())
    lines.append(f"{len(rows)} entries were displayed.")
    return "\n".join(lines)


_ONTAP_HELP = """Supported commands:
  volume show | volume create | volume size | volume offline | volume online | volume delete
  vserver nvme create|show | vserver nvme namespace create|show | vserver nvme subsystem create|show|host add|map add
  security multi-admin-verify approval-group create|show | modify | rule create|show|delete | request show|approve|veto
  lun show | lun create | lun map
  snapmirror show | snapmirror create | snapmirror break | snapmirror resync
  aggr show | storage aggregate show
  snapshot show | snapshot create | snapshot delete
  vserver show | vserver start | vserver nfs create | network interface show | qtree show | qtree create
  export-policy rule create
  cluster show | system node show | version | network port show | storage disk show | job show | event log show
  vserver export-policy create|show | vserver export-policy rule create|modify|delete|show|setindex
  lun igroup create|show|add|remove|delete | lun mapping create|show|delete | lun resize -path <p> -size <n>GB
  qos policy-group create|modify|show | qos statistics volume performance show | volume modify -qos-policy-group|-policy
  vserver cifs show | cifs server create | cifs share create|show|delete | cifs share access-control create|modify|delete|show
  network interface modify -lif <name> -status-admin up|down
  storage aggregate show|create|add-disks | storage failover show|takeover|giveback | system node halt|reboot
  volume show -instance|-fields | volume modify -space-guarantee|-snapshot-policy | volume autosize | volume move start
  volume clone create|split | volume snapshot show|create|delete|policy show|create | volume qtree show | volume quota show|on|off
  volume quota policy rule create|delete | snapmirror initialize|update|quiesce|delete | vserver peer show|create|delete
  network interface migrate|revert | network port modify -up-admin | system health status show
  df | security login show|create|modify|lock|unlock|delete | storage disk assign -disk D -owner N | snapmirror modify -schedule
  security anti-ransomware volume show|enable|dry-run|disable | ... attack clear-suspect -is-false-positive true|false
  volume efficiency start | volume snapshot restore -volume V -snapshot S | volume quota policy rule create -type user -target U
  write-test -volume V [-qtree Q] [-user U] -gb N | advance-time -hours N | sim fail-disk -disk D | sim ransomware -volume V
  cluster peer show|create|delete | network interface create|show -role intercluster | vserver peer create -peer-cluster
  volume create -snaplock-type compliance|enterprise | volume snaplock show|modify -privileged-delete | volume file privileged-delete
  system node autosupport show|modify|invoke|history | volume snapshot autodelete show|modify | mount-test -cluster remote
  worm-commit -volume V -path P -days N | worm-delete | worm-show | sim remote-down|remote-up
  login-as -user U   (simulator helpers, not ONTAP commands)
  mount-test -host <client> -volume <volume> [-mode rw|ro]   (simulator helper: runs the client mount, not an ONTAP command)
"""


def _ontap_volume(state: dict, session_id: str, args: list[str], opts: dict) -> dict:
    verb = args[0] if args else "show"
    name = opts.get("volume") or (args[1] if len(args) > 1 else "")

    if verb == "show":
        rows = []
        for v in state.get("volumes", []):
            if name and v.get("name") != name:
                continue
            size = int(v.get("size_gb", 0))
            used = int(v.get("used_gb", 0))
            pct = f"{round(used / size * 100)}%" if size else "-"
            rows.append([v.get("svm", ""), v.get("name", ""), v.get("aggregate", ""),
                         v.get("state", ""), v.get("type", ""), f"{size}GB", f"{size - used}GB", pct])
        return _ontap_ok(_ontap_table(
            ["Vserver", "Volume", "Aggregate", "State", "Type", "Size", "Available", "Used%"], rows))

    if verb == "create":
        if not name:
            return _ontap_error('Missing required parameter "-volume".')
        size = _ontap_size_gb(opts.get("size", ""))
        if size is None:
            return _ontap_error('Missing required parameter "-size".')
        payload = {"name": name, "size_gb": size}
        if opts.get("aggregate") or opts.get("aggr"):
            payload["aggregate"] = opts.get("aggregate") or opts["aggr"]
        if opts.get("vserver"):
            payload["svm"] = opts["vserver"]
        return _ontap_run(session_id, "create_volume", payload)

    if verb in ("size", "modify", "resize"):
        if not name:
            return _ontap_error('Missing required parameter "-volume".')
        size = _ontap_size_gb(opts.get("new_size") or opts.get("size", ""))
        if size is None:
            return _ontap_error('Missing required parameter "-new-size".')
        return _ontap_run(session_id, "resize_volume", {"name": name, "size_gb": size})

    if verb in ("offline", "online", "delete"):
        if not name:
            return _ontap_error('Missing required parameter "-volume".')
        return _ontap_run(session_id, f"{verb}_volume", {"name": name})

    return _ontap_error(f'"{verb}" is not a recognized volume command. {_ONTAP_HINT}')


def _ontap_lun(state: dict, session_id: str, args: list[str], opts: dict) -> dict:
    verb = args[0] if args else "show"
    path = opts.get("path") or (args[1] if len(args) > 1 else "")

    if verb == "show":
        rows = [[l.get("svm", ""), l.get("path", ""), f"{l.get('size_gb', 0)}GB",
                 "mapped" if l.get("mapped") else "unmapped", l.get("os_type", "")]
                for l in state.get("luns", [])]
        return _ontap_ok(_ontap_table(["Vserver", "Path", "Size", "State", "OS Type"], rows))

    if verb == "create":
        size = _ontap_size_gb(opts.get("size", ""))
        if size is None:
            return _ontap_error('Missing required parameter "-size".')
        payload = {"size_gb": size}
        if path:
            payload["path"] = path
            # `-path /vol/<volume>/<lun>` names the containing volume.
            parts = path.split("/")
            if len(parts) > 3 and parts[1] == "vol":
                payload["volume"] = parts[2]
        if opts.get("volume"):
            payload["volume"] = opts["volume"]
        if opts.get("ostype") or opts.get("os_type"):
            payload["os_type"] = opts.get("ostype") or opts["os_type"]
        return _ontap_run(session_id, "create_lun", payload)

    if verb in ("map", "mapping"):
        # `lun map -path X -igroup Y` and `lun mapping create -path X ...`.
        if not path:
            path = opts.get("path", "")
        if not path:
            return _ontap_error('Missing required parameter "-path".')
        if opts.get("igroup"):  # an existing initiator group: map to it as it is (ESXi hosts share one)
            return _ontap_run(session_id, "map_lun", {"path": path, "igroup": opts["igroup"]})
        payload = {"path": path}
        if opts.get("initiator"):
            payload["initiator"] = opts["initiator"]
        return _ontap_run(session_id, "mount_lun", payload)

    if verb in ("resize", "modify"):
        if not path:
            return _ontap_error('Missing required parameter "-path".')
        size = _ontap_size_gb(opts.get("size", ""))
        if size is None:
            return _ontap_error('Missing required parameter "-size".')
        return _ontap_run(session_id, "resize_lun", {"path": path, "size_gb": size})

    return _ontap_error(f'"{verb}" is not a recognized lun command. {_ONTAP_HINT}')


def _ontap_snapmirror(state: dict, session_id: str, args: list[str], opts: dict) -> dict:
    verb = args[0] if args else "show"

    if verb == "show":
        rows = [[s.get("id", ""), s.get("source", ""), s.get("destination", ""),
                 s.get("state", ""), s.get("lag", "")]
                for s in state.get("snapmirrors", [])]
        return _ontap_ok(_ontap_table(
            ["ID", "Source", "Destination", "Relationship Status", "Lag Time"], rows))

    if verb == "create":
        payload = {}
        if opts.get("source_path") or opts.get("source"):
            payload["source"] = opts.get("source_path") or opts["source"]
        if opts.get("destination_path") or opts.get("destination"):
            payload["destination"] = opts.get("destination_path") or opts["destination"]
        dest_svm = (payload.get("destination") or "").split(":")[0]
        if is_remote_svm(state, dest_svm):
            return _ontap_run(session_id, "create_remote_snapmirror", payload)
        return _ontap_run(session_id, "create_snapmirror", payload)

    if verb in ("break", "break-quiesced"):
        sm_id = opts.get("id") or _sm_id_for(state, opts)
        if not sm_id:
            return _ontap_error('Missing required parameter "-destination-path".')
        return _ontap_run(session_id, "break_mirror", {"id": sm_id})

    if verb == "resync":
        sm_id = opts.get("id") or _sm_id_for(state, opts)
        if not sm_id:
            return _ontap_error('Missing required parameter "-destination-path".')
        return _ontap_run(session_id, "resync_mirror", {"id": sm_id})

    return _ontap_error(f'"{verb}" is not a recognized snapmirror command. {_ONTAP_HINT}')


def _sm_id_for(state: dict, opts: dict) -> str:
    """Resolve a SnapMirror id from a destination path, the way ONTAP does.

    Learners address relationships by `-destination-path svm-dr:vol_dr_copy`,
    never by the internal id the click actions use.
    """
    dest = opts.get("destination_path") or opts.get("destination") or ""
    if not dest:
        mirrors = state.get("snapmirrors", [])
        return mirrors[0].get("id", "") if len(mirrors) == 1 else ""
    match = next((s for s in state.get("snapmirrors", []) if s.get("destination") == dest), None)
    return match.get("id", "") if match else ""


def _split_list(raw: str) -> list[str]:
    return [x.strip() for x in str(raw or "").split(",") if x.strip()]


def _gb_text(v) -> str:
    return f"{v}GB"


def _volume_fields(state: dict, v: dict) -> dict:
    size, used = float(v.get("size_gb", 0)), float(v.get("used_gb", 0))
    auto = v.get("autosize") or {}
    return {
        "vserver": v.get("svm", ""), "volume": v.get("name", ""), "aggregate": v.get("aggregate", ""),
        "state": v.get("state", ""), "type": v.get("type", "").upper(), "size": _gb_text(size),
        "used": _gb_text(used), "available": _gb_text(round(size - used, 2)),
        "percent-used": f"{round(used / size * 100) if size else 0}%",
        "space-guarantee": v.get("guarantee", "volume"), "autosize-mode": auto.get("mode", "off"),
        "max-autosize": _gb_text(auto.get("max_gb")) if auto.get("max_gb") else "-",
        "snapshot-policy": v.get("snapshot_policy", "default"),
        "percent-snapshot-space": f"{v.get('snapshot_reserve_pct', 5)}%",
        "policy": v.get("policy", "default"), "qos-policy-group": v.get("qos_policy") or "-",
        "junction-path": v.get("junction_path", ""), "is-clone": "true" if v.get("clone_of") else "false",
        "quota-state": v.get("quota", "off"),
    }


def _instance_dump(rows: list[dict]) -> str:
    blocks = []
    for r in rows:
        width = max(len(k) for k in r) + 2
        blocks.append("\n".join(f"{(k + ':').rjust(width)} {v}" for k, v in r.items()))
    return ("\n\n".join(blocks) + f"\n\n{len(rows)} entries were displayed.") if rows else "There are no entries matching your query."


def _show(rows: list[dict], opts: dict, default_cols: list[str]) -> dict:
    if opts.get("instance"):
        return _ontap_ok(_instance_dump(rows))
    cols = [c.strip() for c in opts["fields"].split(",")] if opts.get("fields") else default_cols
    known = set(rows[0]) if rows else set(default_cols)
    bad = [c for c in cols if c not in known]
    if bad:
        return _ontap_error(f'"{bad[0]}" is not a valid field. Valid fields: {", ".join(sorted(known))}')
    return _ontap_ok(_ontap_table([c.title() for c in cols], [[str(r.get(c, "")) for c in cols] for r in rows]))


def _days(raw: str) -> int | None:
    """'30days', '30d', '2years', '6months' or a bare number of days."""
    import re
    m = re.fullmatch(r"\s*(\d+)\s*(d|day|days|m|month|months|y|year|years)?\s*", str(raw or ""), re.I)
    if not m:
        return None
    n, unit = int(m.group(1)), (m.group(2) or "d").lower()
    return n * (365 if unit.startswith("y") else 30 if unit.startswith("m") else 1)


def _ontap_dr_cli(state: dict, session_id: str, obj: str, args: list[str], opts: dict) -> dict | None:
    """Clustershell for cluster peering, SnapLock, AutoSupport and snapshot autodelete."""
    verb = args[0] if args else "show"
    sub = args[1] if len(args) > 1 else ""

    if obj == "cluster" and verb == "peer":
        op = sub or "show"
        if op == "show":
            rows = [[p["remote"], ",".join(p["addresses"]), p["state"] if state["remote"]["reachable"] else "unavailable"] for p in state.get("cluster_peers", [])]
            return _ontap_ok(_ontap_table(["Peer Cluster Name", "Peer Addresses", "Availability"], rows))
        if op == "create":
            return _ontap_run(session_id, "create_cluster_peer", {"remote": opts.get("cluster_name") or REMOTE_NAME,
                                                                  "passphrase": opts.get("passphrase", ""), "addresses": opts.get("peer_addrs", "")})
        if op == "delete":
            return _ontap_run(session_id, "delete_cluster_peer", {"remote": opts.get("cluster") or opts.get("cluster_name") or REMOTE_NAME})
        return _ontap_error(f'"{op}" is not a recognized cluster peer command. {_ONTAP_HINT}')

    if obj == "network" and verb == "interface" and (opts.get("role") or "").lower() == "intercluster":
        if sub == "show" or not sub:
            rows = [[l["name"], l["node"], l["port"], l["address"], l["status"]] for l in state.get("intercluster_lifs", [])]
            return _ontap_ok(_ontap_table(["Logical Interface", "Node", "Port", "Address", "Status"], rows))
        if sub == "create":
            return _ontap_run(session_id, "create_intercluster_lif", {"name": opts.get("lif", ""), "node": opts.get("home_node", ""),
                                                                      "port": opts.get("home_port", ""), "address": opts.get("address", "")})

    if obj == "vserver" and verb == "peer" and sub in ("create", "delete") and opts.get("peer_cluster"):
        return _ontap_run(session_id, f"{sub}_svm_peer", {"svm": opts.get("vserver", ""), "peer": opts.get("peer_vserver", ""),
                                                           "applications": _split_list(opts.get("applications", "snapmirror")),
                                                           "peer_cluster": opts["peer_cluster"]})

    if obj == "mount-test" and (opts.get("cluster") or "").lower() == "remote":
        return _ontap_run(session_id, "mount_remote", {"host": opts.get("host") or "app-dr", "volume": opts.get("volume", ""),
                                                       "mode": opts.get("mode") or "rw"})

    if obj == "sim" and verb in ("remote-down", "remote-up"):
        return _ontap_run(session_id, "remote_set_reachable", {"reachable": verb == "remote-up"})

    # SnapLock
    if obj in ("volume", "vol") and verb == "create" and opts.get("snaplock_type"):
        return _ontap_run(session_id, "snaplock_create", {
            "name": opts.get("volume", ""), "svm": opts.get("vserver") or "svm-prod", "aggregate": opts.get("aggregate") or "aggr2",
            "size_gb": _ontap_size_gb(opts.get("size", "")) or 50, "type": opts["snaplock_type"],
            "min_days": _days(opts.get("minimum_retention_period", "1d")), "max_days": _days(opts.get("maximum_retention_period", "3650d")),
            "default_days": _days(opts.get("default_retention_period", "30d"))})
    if obj in ("volume", "vol") and verb == "snaplock":
        if sub == "modify":
            return _ontap_run(session_id, "snaplock_modify", {"volume": opts.get("volume", ""),
                                                              "privileged_delete": "enabled" if str(opts.get("privileged_delete", "")).lower() in ("true", "enabled") else "disabled"})
        rows = [[v["name"], v["snaplock"]["type"], f"{v['snaplock']['min_days']}-{v['snaplock']['max_days']}d", v["snaplock"]["privileged_delete"],
                 str(len(v.get("worm_files", [])))] for v in state.get("volumes", []) if v.get("snaplock")]
        return _ontap_ok(_ontap_table(["Volume", "Type", "Retention", "Privileged Delete", "WORM Files"], rows))
    if obj in ("volume", "vol") and verb == "file" and sub == "privileged-delete":
        return _ontap_run(session_id, "snaplock_delete", {"volume": opts.get("volume", ""), "path": opts.get("file", ""), "privileged": True})
    if obj == "worm-commit":
        return _ontap_run(session_id, "snaplock_commit", {"volume": opts.get("volume", ""), "path": opts.get("path", ""),
                                                          "retention_days": _days(opts.get("days", "")) or 0})
    if obj == "worm-delete":
        return _ontap_run(session_id, "snaplock_delete", {"volume": opts.get("volume", ""), "path": opts.get("path", "")})
    if obj == "worm-show":
        rows = [[v["name"], f["path"], f"{f['retention_until_h'] - state.get('sim_hours', 0)}h left" if f["retention_until_h"] > state.get("sim_hours", 0) else "expired"]
                for v in state.get("volumes", []) if v.get("snaplock") for f in v.get("worm_files", [])]
        return _ontap_ok(_ontap_table(["Volume", "File", "Retention"], rows))

    # AutoSupport
    if obj == "system" and verb == "node" and sub == "autosupport":
        op = args[2] if len(args) > 2 else "show"
        cfg = state.get("autosupport", {})
        if op == "show":
            return _ontap_ok("\n".join(f"{k}: {v}" for k, v in (("State", "enable" if cfg.get("enabled") else "disable"), ("Transport", cfg.get("transport")),
                                                            ("Mail Hosts", ",".join(cfg.get("mail_hosts") or []) or "-"), ("From", cfg.get("from")),
                                                            ("To", ",".join(cfg.get("to") or []) or "-"))))
        if op == "modify":
            payload = {}
            if opts.get("state"):
                payload["enabled"] = opts["state"].lower() == "enable"
            for flag, key in (("transport", "transport"), ("mail_hosts", "mail_hosts"), ("to", "to"), ("from", "from")):
                if opts.get(flag) is not None:
                    payload[key] = opts[flag]
            return _ontap_run(session_id, "autosupport_modify", payload)
        if op == "invoke":
            return _ontap_run(session_id, "autosupport_invoke", {"type": opts.get("type") or "test"})
        if op == "history":
            rows = [[str(m["id"]), m["type"], m["transport"], m["status"], m["detail"][:60]] for m in state.get("asup_messages", [])]
            return _ontap_ok(_ontap_table(["Seq", "Type", "Transport", "Status", "Detail"], rows))
        return _ontap_error(f'"{op}" is not a recognized autosupport command. {_ONTAP_HINT}')

    # snapshot autodelete
    if obj in ("volume", "vol") and verb == "snapshot" and sub == "autodelete":
        op = args[2] if len(args) > 2 else "show"
        if op == "show":
            rows = [[v["svm"], v["name"], "on" if (v.get("autodelete") or {}).get("enabled") else "off", (v.get("autodelete") or {}).get("commitment", "try")]
                    for v in state.get("volumes", [])]
            return _ontap_ok(_ontap_table(["Vserver", "Volume", "Enabled", "Commitment"], rows))
        if op == "modify":
            payload = {"volume": opts.get("volume", "")}
            if opts.get("enabled") is not None:
                payload["enabled"] = str(opts["enabled"]).lower() in ("true", "on", "yes")
            if opts.get("commitment"):
                payload["commitment"] = opts["commitment"]
            return _ontap_run(session_id, "modify_autodelete", payload)

    return None


def _ontap_ops_cli(state: dict, session_id: str, obj: str, args: list[str], opts: dict) -> dict | None:
    """Clustershell for df, security logins, anti-ransomware, disk ownership, SnapMirror schedule, efficiency, restore."""
    verb = args[0] if args else "show"
    sub = args[1] if len(args) > 1 else ""

    if obj == "df":
        return _ontap_ok(_ontap_table(["Filesystem", "Total", "Used", "Avail", "Capacity"], df_rows(state)))

    if obj == "login-as":
        return _ontap_run(session_id, "switch_user", {"name": opts.get("user", "")})

    if obj == "security" and verb == "login":
        op = sub or "show"
        if op == "show":
            rows = [[l["name"], l.get("applications", ""), l["role"], "yes" if l["locked"] else "no"] for l in state.get("logins", [])]
            return _ontap_ok(_ontap_table(["UserName", "Application", "Role Name", "Locked"], rows))
        name = opts.get("user_or_group_name") or opts.get("username") or ""
        if op == "create":
            return _ontap_run(session_id, "create_login", {"name": name, "role": opts.get("role", ""), "applications": opts.get("application", "")})
        if op == "modify":
            return _ontap_run(session_id, "modify_login", {"name": name, "role": opts.get("role", "")})
        if op in ("lock", "unlock", "delete"):
            return _ontap_run(session_id, f"{op}_login", {"name": name})
        return _ontap_error(f'"{op}" is not a recognized security login command. {_ONTAP_HINT}')

    if obj == "security" and verb == "anti-ransomware" and sub == "volume":
        op = args[2] if len(args) > 2 else "show"
        vol = opts.get("volume", "")
        if op == "show":
            rows = [[v["svm"], v["name"], v.get("arp", "disabled").replace("_", "-"), v.get("data_state", "clean")] for v in state.get("volumes", [])]
            return _ontap_ok(_ontap_table(["Vserver", "Volume", "State", "Data"], rows))
        if op in ("enable", "dry-run", "disable"):
            return _ontap_run(session_id, "set_arp_mode", {"volume": vol, "mode": {"enable": "enabled", "dry-run": "dry_run", "disable": "disabled"}[op]})
        if op == "attack" and len(args) > 3 and args[3] == "clear-suspect":
            fp = str(opts.get("is_false_positive", "")).lower()
            if fp not in ("true", "false"):
                return _ontap_error('Missing required parameter "-is-false-positive" (true or false).')
            return _ontap_run(session_id, "arp_resolve", {"volume": vol, "false_positive": fp == "true"})
        return _ontap_error(f'"{op}" is not a recognized anti-ransomware command. {_ONTAP_HINT}')

    if obj == "storage" and verb == "disk" and sub == "assign":
        return _ontap_run(session_id, "assign_disk", {"disk": opts.get("disk", ""), "node": opts.get("owner", "")})

    if obj == "snapmirror" and verb == "modify":
        sm_id = _sm_id_for(state, opts)
        if not sm_id:
            return _ontap_error('Missing or unknown "-destination-path".')
        return _ontap_run(session_id, "modify_snapmirror", {"id": sm_id, "schedule": opts.get("schedule", "")})

    if obj in ("volume", "vol") and verb == "efficiency" and sub == "start":
        return _ontap_run(session_id, "efficiency_start", {"volume": opts.get("volume", "")})

    if obj in ("volume", "vol") and verb == "snapshot" and sub == "restore":
        return _ontap_run(session_id, "restore_snapshot", {"volume": opts.get("volume", ""), "name": opts.get("snapshot", "")})

    if obj in ("volume", "vol") and verb == "quota" and sub == "policy" and (opts.get("type") or "").lower() == "user":
        op = args[3] if len(args) > 3 else ""
        if args[2:3] == ["rule"] and op in ("create", "modify"):
            return _ontap_run(session_id, "set_quota", {"volume": opts.get("volume", ""), "type": "user", "target": opts.get("target", ""),
                                                       "limit_gb": _ontap_size_gb(opts.get("disk_limit", ""))})
        if args[2:3] == ["rule"] and op == "delete":
            return _ontap_run(session_id, "delete_quota", {"volume": opts.get("volume", ""), "type": "user", "target": opts.get("target", "")})

    if obj == "write-test" and opts.get("user"):
        return _ontap_run(session_id, "simulate_write", {"volume": opts.get("volume", ""), "qtree": opts.get("qtree", ""),
                                                         "gb": opts.get("gb", 0), "user": opts["user"]})

    if obj == "sim":
        if verb == "fail-disk":
            return _ontap_run(session_id, "fail_disk", {"disk": opts.get("disk", "")})
        if verb == "ransomware":
            return _ontap_run(session_id, "inject_ransomware", {"volume": opts.get("volume", "")})
        return _ontap_error(f'"{verb}" is not a recognized simulator helper (fail-disk, ransomware). {_ONTAP_HINT}')

    return None


def _ontap_storage_cli(state: dict, session_id: str, obj: str, args: list[str], opts: dict) -> dict | None:
    """Clustershell for aggregates, efficiency, quotas, volume move/clone, SnapMirror lifecycle, HA, LIF moves."""
    verb = args[0] if args else "show"
    sub = args[1] if len(args) > 1 else ""

    if obj == "storage" and verb == "aggregate":
        op = sub or "show"
        if op == "show":
            rows = []
            for a in state.get("aggregates", []):
                size, used = int(a["size_gb"]), int(a["used_gb"])
                disks = sum(1 for d in state.get("disks", []) if d["container"] == a["name"])
                rows.append({"aggregate": a["name"], "node": a.get("node", ""), "size": _gb_text(size),
                             "available": _gb_text(max(0, size - used)), "used": _gb_text(used),
                             "percent-used": f"{round(used / size * 100) if size else 0}%", "state": a.get("state", "online"),
                             "raidtype": a.get("raid", "raid_dp"), "diskcount": str(disks),
                             "provisioned": _gb_text(commitment(state, a)["provisioned_gb"]), "commit-percent": f"{commitment(state, a)['percent']}%",
                             "raid-status": a.get("raid_status", "normal")})
            return _show(rows, opts, ["aggregate", "size", "available", "percent-used", "state", "node", "raidtype"])
        if op == "create":
            return _ontap_run(session_id, "create_aggregate", {"name": opts.get("aggregate", ""), "node": opts.get("node", "node-01"),
                                                              "disks": opts.get("diskcount", 0), "raid_type": opts.get("raidtype") or "raid_dp"})
        if op == "add-disks":
            return _ontap_run(session_id, "add_disks", {"aggregate": opts.get("aggregate", ""), "count": opts.get("diskcount", 0)})
        return _ontap_error(f'"{op}" is not a recognized storage aggregate command. {_ONTAP_HINT}')

    if obj == "storage" and verb == "failover":
        op = sub or "show"
        if op == "show":
            rows = [[n["name"], n.get("ha_partner", ""), "true" if n["state"] == "up" else "false",
                     (f"In takeover by {n['taken_over_by']}" if n.get("taken_over_by") else
                      ("Connected" if n["state"] == "up" else "Unknown"))] for n in state.get("nodes", [])]
            return _ontap_ok(_ontap_table(["Node", "Partner", "Takeover Possible", "State"], rows))
        if op == "takeover":
            return _ontap_run(session_id, "takeover", {"node": opts.get("ofnode") or opts.get("bynode", "")} if opts.get("ofnode") else
                              {"node": next((n["ha_partner"] for n in state["nodes"] if n["name"] == opts.get("bynode")), "")})
        if op == "giveback":
            return _ontap_run(session_id, "giveback", {"node": opts.get("ofnode") or opts.get("fromnode", "")})
        return _ontap_error(f'"{op}" is not a recognized storage failover command. {_ONTAP_HINT}')

    if obj == "system" and verb == "node" and sub in ("halt", "reboot"):
        # The clustershell has no separate boot verb, so rebooting a halted node is what powers it back on.
        down = any(n["name"] == opts.get("node") and n["state"] == "down" for n in state.get("nodes", []))
        action = "halt_node" if sub == "halt" else ("boot_node" if down else "reboot_node")
        return _ontap_run(session_id, action, {"node": opts.get("node", "")})

    if obj == "system" and verb == "health" and sub == "status":
        dash = _dashboard(state)
        return _ontap_ok(f"Status\n---------------\n{'ok' if dash['health'] == 'ok' else 'degraded'}")

    if obj == "network" and verb == "interface" and sub in ("migrate", "revert"):
        if sub == "revert":
            return _ontap_run(session_id, "revert_lif", {"name": opts.get("lif", "")})
        return _ontap_run(session_id, "migrate_lif", {"name": opts.get("lif", ""), "node": opts.get("destination_node", ""),
                                                      "port": opts.get("destination_port", "")})

    if obj == "network" and verb == "port" and sub == "modify":
        up = str(opts.get("up_admin", "")).lower()
        if up not in ("true", "false"):
            return _ontap_error('Missing required parameter "-up-admin" (true or false).')
        return _ontap_run(session_id, "set_port_link", {"node": opts.get("node", ""), "port": opts.get("port", ""),
                                                        "link": "up" if up == "true" else "down"})

    if obj == "vserver" and verb == "peer":
        op = sub or "show"
        if op == "show":
            rows = [[p["svm"], p["peer"], p["state"], ",".join(p["applications"])] for p in state.get("svm_peers", [])]
            return _ontap_ok(_ontap_table(["Vserver", "Peer Vserver", "Peer State", "Peering Applications"], rows))
        if op in ("create", "delete"):
            return _ontap_run(session_id, f"{op}_svm_peer", {"svm": opts.get("vserver", ""), "peer": opts.get("peer_vserver", ""),
                                                           "applications": _split_list(opts.get("applications", "snapmirror"))})
        return _ontap_error(f'"{op}" is not a recognized vserver peer command. {_ONTAP_HINT}')

    if obj == "snapmirror" and verb in ("initialize", "update", "quiesce", "delete"):
        sm_id = _sm_id_for(state, opts)
        if not sm_id:
            return _ontap_error('Missing or unknown "-destination-path".')
        action = {"initialize": "snapmirror_initialize", "update": "snapmirror_update", "quiesce": "snapmirror_quiesce",
                  "delete": "delete_snapmirror"}[verb]
        return _ontap_run(session_id, action, {"id": sm_id})

    if obj in ("volume", "vol"):
        name = opts.get("volume", "")
        if verb == "show" and (opts.get("instance") or opts.get("fields")):
            rows = [_volume_fields(state, v) for v in state.get("volumes", []) if not name or v["name"] == name]
            return _show(rows, opts, ["vserver", "volume", "aggregate", "state", "type", "size", "available", "percent-used"])
        if verb == "modify":
            payload = {"name": name}
            if opts.get("space_guarantee"):
                payload["guarantee"] = opts["space_guarantee"]
            if opts.get("snapshot_policy"):
                payload["snapshot_policy"] = opts["snapshot_policy"]
            if opts.get("percent_snapshot_space"):
                payload["snapshot_reserve_pct"] = opts["percent_snapshot_space"]
            if len(payload) > 1:
                return _ontap_run(session_id, "modify_volume", payload)
        if verb == "autosize":
            payload = {"name": name, "autosize_mode": opts.get("mode")}
            if opts.get("maximum_size"):
                payload["autosize_max_gb"] = _ontap_size_gb(opts["maximum_size"])
            return _ontap_run(session_id, "modify_volume", payload)
        if verb == "efficiency":
            if sub in ("on", "off"):
                return _ontap_run(session_id, "modify_volume", {"name": name, "efficiency": sub == "on"})
        if verb == "move" and sub == "start":
            return _ontap_run(session_id, "move_volume", {"name": name, "aggregate": opts.get("destination_aggregate", "")})
        if verb == "clone":
            if sub == "create":
                return _ontap_run(session_id, "create_clone", {"parent": opts.get("parent_volume", ""), "name": opts.get("flexclone", "")})
            if sub == "split":
                return _ontap_run(session_id, "split_clone", {"name": opts.get("flexclone", "")})
        if verb == "snapshot":
            op = sub or "show"
            if op == "show":
                rows = [[s.get("volume", ""), s.get("name", ""), f"{s.get('size_gb', 0)}GB", s.get("schedule", "manual")]
                        for s in state.get("snapshots", []) if not name or s["volume"] == name]
                return _ontap_ok(_ontap_table(["Volume", "Snapshot", "Size", "Schedule"], rows))
            if op in ("create", "delete"):
                payload = {"volume": name, "name": opts.get("snapshot", "")}
                return _ontap_run(session_id, "take_snapshot" if op == "create" else "delete_snapshot", payload)
            if op == "policy":
                third = args[2] if len(args) > 2 else "show"
                if third == "show":
                    rows = [[p["name"], ", ".join(f"{s['name']}:{s['count']}" for s in p["schedules"]) or "-"]
                            for p in state.get("snapshot_policies", [])]
                    return _ontap_ok(_ontap_table(["Policy", "Schedules (name:count)"], rows))
                if third == "create":
                    scheds = [{"name": opts[f"schedule{i}"], "count": opts.get(f"count{i}", 0)} for i in (1, 2, 3) if opts.get(f"schedule{i}")]
                    return _ontap_run(session_id, "create_snapshot_policy", {"name": opts.get("policy", ""), "schedules": scheds})
        if verb == "qtree" and sub in ("show", ""):
            rows = [[q["volume"], q["name"], q.get("security_style", ""), f"{q.get('used_gb', 0)}GB"] for q in state.get("qtrees", [])]
            return _ontap_ok(_ontap_table(["Volume", "Qtree", "Security Style", "Used"], rows))
        if verb == "quota":
            if sub == "show" or not sub:
                rows = [[q["volume"], q["qtree"], q["type"], f"{q['limit_gb']}GB",
                         next((v.get("quota", "off") for v in state["volumes"] if v["name"] == q["volume"]), "off")]
                        for q in state.get("quotas", [])]
                return _ontap_ok(_ontap_table(["Volume", "Target", "Type", "Disk Limit", "Quota State"], rows))
            if sub in ("on", "off"):
                return _ontap_run(session_id, f"quota_{sub}", {"volume": name})
            if sub == "policy":
                op = args[3] if len(args) > 3 else ""
                if args[2:3] == ["rule"] and op in ("create", "modify"):
                    return _ontap_run(session_id, "set_quota", {"volume": name, "qtree": opts.get("target", ""),
                                                               "limit_gb": _ontap_size_gb(opts.get("disk_limit", ""))})
                if args[2:3] == ["rule"] and op == "delete":
                    return _ontap_run(session_id, "delete_quota", {"volume": name, "qtree": opts.get("target", "")})

    if obj == "storage" and verb == "disk" and sub == "show" and (opts.get("instance") or opts.get("fields")):
        rows = [{"disk": d["name"], "node": d["node"], "type": d["type"], "size": f"{d['size_gb']}GB", "container": d["container"]}
                for d in state.get("disks", [])]
        return _show(rows, opts, ["disk", "node", "type", "size", "container"])

    if obj == "write-test":
        return _ontap_run(session_id, "simulate_write", {"volume": opts.get("volume", ""), "qtree": opts.get("qtree", ""),
                                                         "gb": opts.get("gb", 0)})
    if obj == "advance-time":
        return _ontap_run(session_id, "advance_time", {"hours": opts.get("hours", 0)})

    return None


def _ontap_extended(state: dict, session_id: str, obj: str, args: list[str], opts: dict) -> dict | None:
    """Clustershell commands for the object model (policies, igroups, CIFS, QoS, inventory).

    Returns None when `obj` is not one of them so the caller can fall through to its error.
    """
    verb = args[0] if args else "show"
    sub = args[1] if len(args) > 1 else ""

    if obj == "export-policy" and "volume" in opts:
        return None  # legacy per-volume form handled by the original branch

    if obj in ("volume", "vol") and verb == "modify" and (opts.get("qos_policy_group") or opts.get("policy")):
        vol = opts.get("volume", "")
        if opts.get("qos_policy_group"):
            return _ontap_run(session_id, "assign_qos", {"volume": vol, "policy": opts["qos_policy_group"]})
        return _ontap_run(session_id, "assign_export_policy", {"volume": vol, "policy": opts["policy"]})

    if obj == "version":
        return _ontap_ok("NetApp Release 9.14.1 (simulated): FixitLab ONTAP practice cluster")

    if obj == "cluster" and verb == "show":
        rows = [[n["name"], "true" if n.get("state") == "up" else "false", "true"] for n in state.get("nodes", [])]
        return _ontap_ok(_ontap_table(["Node", "Health", "Eligibility"], rows))

    if obj == "system" and verb == "node" and sub == "show":
        rows = [[n["name"], "healthy" if n.get("state") == "up" else "down", n.get("uptime", ""), n.get("model", "")]
                for n in state.get("nodes", [])]
        return _ontap_ok(_ontap_table(["Node", "Health", "Uptime", "Model"], rows))

    if obj == "network" and verb == "port" and sub == "show":
        rows = [[p["node"], p["name"], p["link"], str(p["mtu"]), f"{p['speed_mbps']}"] for p in state.get("ports", [])]
        return _ontap_ok(_ontap_table(["Node", "Port", "Link", "MTU", "Speed(Mbps)"], rows))

    if obj == "network" and verb == "interface" and sub == "modify":
        name = opts.get("lif") or opts.get("interface") or ""
        if "auto_revert" in opts:
            return _ontap_run(session_id, "set_lif_autorevert", {"name": name, "enabled": str(opts["auto_revert"]).lower() == "true"})
        return _ontap_run(session_id, "set_lif_status", {"name": name, "status": opts.get("status_admin", "")})

    if obj == "storage" and verb == "disk" and sub == "show":
        rows = [[d["name"], d["node"], d["type"], f"{d['size_gb']}GB", d["container"]] for d in state.get("disks", [])]
        return _ontap_ok(_ontap_table(["Disk", "Node", "Type", "Size", "Container"], rows))

    if obj == "job" and verb == "show":
        rows = [[str(j["id"]), j["name"][:60], j["node"], j["state"]] for j in state.get("jobs", [])[:25]]
        return _ontap_ok(_ontap_table(["Job ID", "Name", "Node", "State"], rows))

    if obj == "event" and verb == "log" and sub == "show":
        rows = [[e.get("time", ""), e.get("node", ""), e.get("severity", ""), e.get("name", ""), e.get("message", "")[:70]]
                for e in state.get("ems", [])[:25]]
        return _ontap_ok(_ontap_table(["Time", "Node", "Severity", "Event", "Message"], rows))

    if obj == "qos":
        if verb == "policy-group":
            action = sub or "show"
            if action == "show":
                rows = [[q["svm"], q["name"], str(q.get("max_iops") or "-"),
                         str(sum(1 for v in state["volumes"] if v.get("qos_policy") == q["name"]))]
                        for q in state.get("qos_policies", [])]
                return _ontap_ok(_ontap_table(["Vserver", "Policy Group", "Max IOPS", "Workloads"], rows))
            if action in ("create", "modify"):
                raw = opts.get("max_throughput", "")
                iops = raw.lower().replace("iops", "") if raw else None
                return _ontap_run(session_id, f"{action}_qos_policy", {
                    "svm": opts.get("vserver") or "svm-prod", "name": opts.get("policy_group", ""),
                    "max_iops": iops})
        if verb == "statistics" and "show" in args:
            perf = _performance(state)["volumes"]
            rows = [[n, str(v["iops"]), f"{v['throughput_mbps']}", f"{v['latency_ms']}"] for n, v in perf.items()]
            return _ontap_ok(_ontap_table(["Volume", "IOPS", "Throughput(MB/s)", "Latency(ms)"], rows))
        return _ontap_error(f'"{" ".join(args)}" is not a recognized qos command. {_ONTAP_HINT}')

    if obj == "vserver" and verb in ("nfs", "cifs") and sub == "show":
        if verb == "nfs":
            rows = [[s["name"], "enabled" if "nfs" in s.get("protocols", []) else "disabled"] for s in state["svms"]]
            return _ontap_ok(_ontap_table(["Vserver", "NFS"], rows))
        rows = [[c["svm"], c["name"], c["domain"], c["state"]] for c in state.get("cifs_servers", [])]
        return _ontap_ok(_ontap_table(["Vserver", "CIFS Server", "Domain", "Status"], rows))

    if (obj == "vserver" and verb == "export-policy") or obj == "export-policy":
        rest = args[1:] if obj == "vserver" else args
        head = rest[0] if rest else "show"
        svm = opts.get("vserver") or "svm-prod"
        if head == "show":
            rows = [[p["svm"], p["name"]] for p in state.get("export_policies", [])]
            return _ontap_ok(_ontap_table(["Vserver", "Policy Name"], rows))
        if head == "create":
            return _ontap_run(session_id, "create_export_policy", {"svm": svm, "name": opts.get("policyname", "")})
        if head == "rule":
            op = rest[1] if len(rest) > 1 else "show"
            pol = opts.get("policyname") or opts.get("policy") or "default"
            if op == "show":
                rows = [[p["svm"], p["name"], str(r["index"]), ",".join(r["clientmatch"]), r["ro"], r["rw"], r["superuser"]]
                        for p in state["export_policies"] if not opts.get("policyname") or p["name"] == opts["policyname"]
                        for r in p["rules"]]
                return _ontap_ok(_ontap_table(
                    ["Vserver", "Policy", "Index", "Client Match", "RO Rule", "RW Rule", "Superuser"], rows))
            payload = {"svm": svm, "policy": pol, "index": opts.get("ruleindex"),
                       "ro": opts.get("rorule"), "rw": opts.get("rwrule"), "superuser": opts.get("superuser")}
            if opts.get("clientmatch"):
                payload["clientmatch"] = _split_list(opts["clientmatch"])
            if op == "create":
                return _ontap_run(session_id, "add_export_rule", payload)
            if op == "modify":
                return _ontap_run(session_id, "modify_export_rule", payload)
            if op == "delete":
                return _ontap_run(session_id, "delete_export_rule", payload)
            if op == "setindex":
                return _ontap_run(session_id, "reorder_export_rule", {**payload, "new_index": opts.get("destination_ruleindex")})
        return _ontap_error(f'"{" ".join(rest)}" is not a recognized export-policy command. {_ONTAP_HINT}')

    if obj == "lun" and verb == "igroup":
        svm = opts.get("vserver") or "svm-prod"
        if sub in ("show", ""):
            rows = [[g["svm"], g["name"], g["protocol"], g["os_type"], ",".join(g["initiators"])] for g in state.get("igroups", [])]
            return _ontap_ok(_ontap_table(["Vserver", "Igroup", "Protocol", "OS Type", "Initiators"], rows))
        name = opts.get("igroup", "")
        if sub == "create":
            return _ontap_run(session_id, "create_igroup", {"svm": svm, "name": name, "protocol": opts.get("protocol") or "iscsi",
                                                            "os_type": opts.get("ostype") or "linux",
                                                            "initiators": _split_list(opts.get("initiator", ""))})
        if sub in ("add", "remove"):
            return _ontap_run(session_id, f"{sub}_initiator", {"igroup": name, "initiator": opts.get("initiator", "")})
        if sub == "delete":
            return _ontap_run(session_id, "delete_igroup", {"igroup": name})
        return _ontap_error(f'"{sub}" is not a recognized lun igroup command. {_ONTAP_HINT}')

    if obj == "lun" and verb == "mapping":
        if sub in ("show", ""):
            rows = [[l["path"], g] for l in state.get("luns", []) for g in l.get("igroups", [])]
            return _ontap_ok(_ontap_table(["LUN Path", "Igroup"], rows))
        action = {"create": "map_lun", "delete": "unmap_lun"}.get(sub)
        if action:
            return _ontap_run(session_id, action, {"path": opts.get("path", ""), "igroup": opts.get("igroup", "")})
        return _ontap_error(f'"{sub}" is not a recognized lun mapping command. {_ONTAP_HINT}')

    if obj in ("cifs", "vserver") and (obj == "cifs" or verb == "cifs"):
        rest = args if obj == "cifs" else args[1:]
        head = rest[0] if rest else "show"
        svm = opts.get("vserver") or "svm-prod"
        if head == "server" and len(rest) > 1 and rest[1] == "create":
            return _ontap_run(session_id, "create_cifs_server", {"svm": svm, "name": opts.get("cifs_server", ""), "domain": opts.get("domain", "")})
        if head == "share":
            op = rest[1] if len(rest) > 1 else "show"
            if op == "show":
                rows = [[s["svm"], s["name"], s["path"]] for s in state.get("cifs_shares", [])]
                return _ontap_ok(_ontap_table(["Vserver", "Share", "Path"], rows))
            if op == "create":
                return _ontap_run(session_id, "create_cifs_share", {"svm": svm, "name": opts.get("share_name", ""), "path": opts.get("path", "")})
            if op == "delete":
                return _ontap_run(session_id, "delete_cifs_share", {"svm": svm, "name": opts.get("share_name", "")})
            if op == "access-control":
                act = rest[2] if len(rest) > 2 else "show"
                if act == "show":
                    rows = [[s["svm"], s["name"], e["principal"], e["permission"]]
                            for s in state.get("cifs_shares", []) for e in s["acl"]]
                    return _ontap_ok(_ontap_table(["Vserver", "Share", "User/Group", "Permission"], rows))
                payload = {"svm": svm, "name": opts.get("share", ""), "principal": opts.get("user_or_group", ""),
                           "permission": (opts.get("permission") or "").replace("_", " ").title()}
                if act == "delete":
                    payload["remove"] = True
                return _ontap_run(session_id, "set_share_acl", payload)
        return _ontap_error(f'"{" ".join(rest)}" is not a recognized cifs command. {_ONTAP_HINT}')

    return None


def run_command(session_id: str, command: str) -> dict:
    """Execute one ONTAP clustershell line against the session state.

    Returns a shell-shaped dict ({ok, rc, stdout, stderr}). Unrecognized
    commands always come back rc!=0.
    """
    import shlex

    raw = (command or "").strip()
    if not raw:
        return _ontap_error("No command entered. " + _ONTAP_HINT)

    try:
        tokens = shlex.split(raw)
    except ValueError as exc:
        return _ontap_error(f"Could not parse command ({exc})")

    if not tokens:
        return _ontap_error("No command entered. " + _ONTAP_HINT)

    if tokens[0] in ("help", "?"):
        return _ontap_ok(_ONTAP_HELP)

    entry = _ensure(session_id)
    state = entry["state"]

    if not state.get("session", {}).get("logged_in"):
        return _ontap_error("Access denied — log in to the cluster first.")

    positionals, opts = _ontap_parse(tokens)
    if not positionals:
        return _ontap_error("No command entered. " + _ONTAP_HINT)

    obj = positionals[0]
    args = positionals[1:]

    extra = netapp_nvme_mav.cli(state, obj, args, opts)
    if isinstance(extra, tuple):
        return _ontap_run(session_id, *extra)
    if extra is not None:
        return _ontap_ok(_ontap_table(*extra))

    dr_cli = _ontap_dr_cli(state, session_id, obj, args, opts)
    if dr_cli is not None:
        return dr_cli
    ops_cli = _ontap_ops_cli(state, session_id, obj, args, opts)
    if ops_cli is not None:
        return ops_cli
    storage_cli = _ontap_storage_cli(state, session_id, obj, args, opts)
    if storage_cli is not None:
        return storage_cli
    extended = _ontap_extended(state, session_id, obj, args, opts)
    if extended is not None:
        return extended

    if obj == "volume" or obj == "vol":
        return _ontap_volume(state, session_id, args, opts)
    if obj == "lun":
        return _ontap_lun(state, session_id, args, opts)
    if obj == "snapmirror":
        return _ontap_snapmirror(state, session_id, args, opts)

    if obj in ("aggr", "aggregate") or (obj == "storage" and args and args[0] == "aggregate"):
        if obj == "storage":
            args = args[1:]
        verb = args[0] if args else "show"
        if verb != "show":
            return _ontap_error(f'"{verb}" is not a recognized aggregate command. {_ONTAP_HINT}')
        rows = []
        for a in state.get("aggregates", []):
            size = int(a.get("size_gb", 0))
            used = int(a.get("used_gb", 0))
            pct = f"{round(used / size * 100)}%" if size else "-"
            rows.append([a.get("name", ""), f"{size}GB", f"{_aggr_free_gb(a)}GB",
                         pct, a.get("state", ""), a.get("raid", "")])
        return _ontap_ok(_ontap_table(
            ["Aggregate", "Size", "Available", "Used%", "State", "RAID Type"], rows))

    if obj == "snapshot":
        verb = args[0] if args else "show"
        if verb == "show":
            rows = [[s.get("volume", ""), s.get("name", ""), f"{s.get('size_gb', 0)}GB", s.get("created", "")]
                    for s in state.get("snapshots", [])]
            return _ontap_ok(_ontap_table(["Volume", "Snapshot", "Size", "Created"], rows))
        if verb == "create":
            payload = {}
            if opts.get("volume"):
                payload["volume"] = opts["volume"]
            if opts.get("snapshot") or opts.get("name"):
                payload["name"] = opts.get("snapshot") or opts["name"]
            return _ontap_run(session_id, "take_snapshot", payload)
        if verb == "delete":
            if not (opts.get("volume") and (opts.get("snapshot") or opts.get("name"))):
                return _ontap_error('Missing required parameter "-volume" or "-snapshot".')
            return _ontap_run(session_id, "delete_snapshot",
                              {"volume": opts["volume"], "name": opts.get("snapshot") or opts["name"]})
        return _ontap_error(f'"{verb}" is not a recognized snapshot command. {_ONTAP_HINT}')

    if obj == "qtree":
        verb = args[0] if args else "show"
        if verb == "show":
            rows = [[q.get("volume", ""), q.get("name", ""), q.get("security_style", ""), str(q.get("oplocks", ""))]
                    for q in state.get("qtrees", [])]
            return _ontap_ok(_ontap_table(["Volume", "Qtree", "Security Style", "Oplocks"], rows))
        if verb == "create":
            payload = {}
            for flag, key in (("volume", "volume"), ("qtree", "name"),
                              ("security_style", "security_style")):
                if opts.get(flag):
                    payload[key] = opts[flag]
            return _ontap_run(session_id, "create_qtree", payload)
        return _ontap_error(f'"{verb}" is not a recognized qtree command. {_ONTAP_HINT}')

    if obj == "mount-test":
        if not opts.get("volume"):
            return _ontap_error('Missing required parameter "-volume".')
        return _ontap_run(session_id, "test_mount", {"host": opts.get("host") or "app01", "volume": opts["volume"],
                                                   "mode": opts.get("mode") or "rw"})

    if obj == "vserver":
        verb = args[0] if args else "show"
        if verb == "start":
            name = opts.get("vserver") or (args[1] if len(args) > 1 else "")
            if not name:
                return _ontap_error('Missing required parameter "-vserver".')
            return _ontap_run(session_id, "start_svm", {"name": name})
        if verb == "nfs" and len(args) > 1 and args[1] == "create":
            if not opts.get("vserver"):
                return _ontap_error('Missing required parameter "-vserver".')
            return _ontap_run(session_id, "enable_protocol", {"svm": opts["vserver"], "protocol": "nfs"})
        if verb != "show":
            return _ontap_error(f'"{verb}" is not a recognized vserver command. {_ONTAP_HINT}')
        rows = [[s.get("name", ""), s.get("state", ""), ",".join(s.get("protocols") or [])]
                for s in state.get("svms", [])]
        return _ontap_ok(_ontap_table(["Vserver", "State", "Allowed Protocols"], rows))

    if obj == "network" and args and args[0] == "interface":
        verb = args[1] if len(args) > 1 else "show"
        if verb != "show":
            return _ontap_error(f'"{verb}" is not a recognized interface command. {_ONTAP_HINT}')
        rows = [[n.get("svm", ""), n.get("name", ""), n.get("address", ""),
                 n.get("home_port", ""), n.get("status", "")]
                for n in state.get("network_interfaces", [])]
        return _ontap_ok(_ontap_table(
            ["Vserver", "Logical Interface", "Address", "Current Port", "Status"], rows))

    if obj in ("export-policy", "export"):
        # `export-policy rule create -vserver X -policyname Y -clientmatch Z`
        if args and args[0] == "rule" and len(args) > 1 and args[1] == "create":
            payload = {}
            if opts.get("volume"):
                payload["volume"] = opts["volume"]
            if opts.get("policyname") or opts.get("policy"):
                payload["policy"] = opts.get("policyname") or opts["policy"]
            if opts.get("clientmatch"):
                payload["clients"] = [c for c in opts["clientmatch"].split(",") if c]
            if opts.get("rorule") or opts.get("rwrule"):
                payload["rules"] = opts.get("rwrule") or opts["rorule"]
            return _ontap_run(session_id, "create_export", payload)
        if args and args[0] in ("show", "rule") :
            rows = [[e.get("volume", ""), e.get("policy", ""),
                     ",".join(e.get("clients") or []), e.get("rules", "")]
                    for e in state.get("exports", [])]
            return _ontap_ok(_ontap_table(["Volume", "Policy", "Client Match", "Access"], rows))
        return _ontap_error(f'"{" ".join(args)}" is not a recognized export-policy command. {_ONTAP_HINT}')

    return _ontap_error(f'"{obj}" is not a recognized command. {_ONTAP_HINT}')


sim_store.register("netapp", prefix="netapp_session", ttl=SESSION_TTL, resources=_resources, drop=drop_session)
