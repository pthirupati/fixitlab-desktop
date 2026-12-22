"""Compliance and operations model for the NetApp simulator: SnapLock (WORM), AutoSupport, snapshot
autodelete and aggregate over-commitment.

SIMULATED, ONTAP-shaped behaviour from general knowledge of ONTAP 9.x (not compared with a live system):
- SnapLock volumes are created as such (never converted) and start empty. Retention is measured against the
  simulated clock (`advance_time`), standing in for the compliance clock. A file committed to WORM cannot be
  deleted or changed until its retention expires. `compliance` mode has no override at all; `enterprise` mode
  allows a privileged delete, but only after the volume's privileged-delete capability is enabled.
  Legal hold, event-based retention, append-only files and autocommit are not modelled.
- AutoSupport: delivery needs the service enabled, a transport (https or smtp), for smtp a resolvable mail
  host and at least one recipient. Hostnames resolve only if they are in the lab's small simulated DNS.
- Snapshot autodelete: when a write would fail for lack of space, the oldest deletable snapshots are removed
  until it fits. Snapshots marked `busy` (for example the base snapshot of a SnapMirror relationship) are kept
  under the `try` commitment and may be removed under `disrupt`.
- Aggregate commitment is the sum of its volumes' provisioned sizes against its physical size.
"""

from __future__ import annotations

import time
from typing import Any

SNAPLOCK_TYPES = ("compliance", "enterprise")
SIM_HOURS_KEY = "sim_hours"
# SIMULATED DNS: the only hostnames a mail relay / support endpoint can resolve to in the lab.
RESOLVABLE_HOSTS = {"mail.lab.local", "smtp.lab.local", "support.lab.local"}
COMMIT_WARN_PCT = 120
COMMIT_ERROR_PCT = 200


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _err(message: str) -> dict:
    return {"ok": False, "error": message}


def _num(v: Any) -> float:
    return float(v or 0)


def _tidy(x: float) -> int | float:
    return int(x) if abs(x - round(x)) < 1e-9 else round(x, 2)


def _vol(state: dict, name: str) -> dict | None:
    return next((v for v in state.get("volumes", []) if v["name"] == name), None)


def ensure_compliance(state: dict) -> None:
    state.setdefault("autosupport", {"enabled": False, "transport": "smtp", "mail_hosts": [],
                                     "from": "cluster@lab.local", "to": []})
    state.setdefault("asup_messages", [])
    for vol in state.get("volumes", []):
        vol.setdefault("autodelete", {"enabled": False, "commitment": "try"})
        vol.setdefault("manual_snapshot_deletes", 0)


# ── SnapLock ─────────────────────────────────────────────────────────────────

def worm_expired(state: dict, f: dict) -> bool:
    return _num(state.get(SIM_HOURS_KEY)) >= _num(f["retention_until_h"])


def unexpired_worm(state: dict, vol: dict) -> list[dict]:
    return [f for f in vol.get("worm_files", []) if not worm_expired(state, f)]


def snaplock_delete_blocker(state: dict, vol: dict) -> str | None:
    """Reason a SnapLock volume cannot be deleted, or None."""
    if not vol.get("snaplock"):
        return None
    open_files = unexpired_worm(state, vol)
    if not open_files:
        return None
    if vol["snaplock"]["type"] == "enterprise" and vol["snaplock"].get("privileged_delete") == "enabled":
        return None
    return (f"volume {vol['name']} holds {len(open_files)} WORM file(s) with unexpired retention"
            + (" — a compliance volume cannot be deleted until they expire" if vol["snaplock"]["type"] == "compliance"
               else " — enable privileged delete first"))


# ── AutoSupport ──────────────────────────────────────────────────────────────

def asup_blocker(cfg: dict) -> str | None:
    if not cfg.get("enabled"):
        return "AutoSupport is disabled"
    if cfg.get("transport") == "https":
        return None
    hosts = cfg.get("mail_hosts") or []
    if not hosts:
        return "SMTP transport selected but no mail host is configured"
    bad = next((h for h in hosts if h not in RESOLVABLE_HOSTS), None)
    if bad:
        return f"SMTP: cannot resolve mail host {bad!r}"
    if not cfg.get("to"):
        return "no recipients configured (set at least one -to address)"
    return None


# ── autodelete / commitment ──────────────────────────────────────────────────

def autodelete_for_write(state: dict, vol: dict, needed_gb: float) -> int:
    """Delete oldest snapshots until `needed_gb` more fits; returns how many were removed."""
    cfg = vol.get("autodelete") or {}
    if not cfg.get("enabled"):
        return 0
    removed = 0
    snaps = state.get("snapshots", [])
    while _num(vol["used_gb"]) + needed_gb > _num(vol["size_gb"]):
        mine = [s for s in snaps if s["volume"] == vol["name"] and (cfg.get("commitment") == "disrupt" or not s.get("busy"))]
        if not mine:
            break
        oldest = mine[-1]  # snapshots are stored newest first
        snaps.remove(oldest)
        vol["used_gb"] = _tidy(max(0.0, _num(vol["used_gb"]) - _num(oldest["size_gb"])))
        removed += 1
        state.setdefault("ems", []).insert(0, {"time": _now(), "node": "node-01", "severity": "notice", "name": "wafl.snap.autoDelete",
                                              "message": f"Snapshot {oldest['name']} deleted on {vol['name']} by autodelete"})
    return removed


def commitment(state: dict, aggr: dict) -> dict:
    sized = sum(_num(v["size_gb"]) for v in state.get("volumes", []) if v.get("aggregate") == aggr["name"])
    size = _num(aggr.get("size_gb"))
    return {"provisioned_gb": _tidy(sized), "percent": round(sized / size * 100) if size else 0}


def compliance_alerts(state: dict) -> list[dict]:
    out = []
    for a in state.get("aggregates", []):
        pct = commitment(state, a)["percent"]
        if pct >= COMMIT_ERROR_PCT:
            out.append({"severity": "error", "message": f"Aggregate {a['name']} is {pct}% over-committed ({commitment(state, a)['provisioned_gb']} GB provisioned on {a['size_gb']} GB)"})
        elif pct > COMMIT_WARN_PCT:
            out.append({"severity": "warning", "message": f"Aggregate {a['name']} is {pct}% committed"})
    asup = state.get("autosupport", {})
    if asup.get("enabled") and asup_blocker(asup):
        out.append({"severity": "warning", "message": f"AutoSupport cannot deliver: {asup_blocker(asup)}"})
    for v in state.get("volumes", []):
        if (v.get("snaplock") or {}).get("privileged_delete") == "enabled":
            out.append({"severity": "warning", "message": f"Privileged delete is enabled on SnapLock volume {v['name']}"})
    return out


# ── actions ──────────────────────────────────────────────────────────────────

def apply_compliance_action(state: dict, action: str, p: dict) -> dict | None:
    ensure_compliance(state)

    if action == "snaplock_create":
        name, svm = (p.get("name") or "").strip(), p.get("svm") or "svm-prod"
        typ, aggr_name = p.get("type") or "enterprise", p.get("aggregate") or "aggr2"
        size = int(_num(p.get("size_gb")) or 50)
        if not name or _vol(state, name):
            return _err("Volume name is required and must be unique")
        if typ not in SNAPLOCK_TYPES:
            return _err("SnapLock type must be compliance or enterprise")
        aggr = next((a for a in state["aggregates"] if a["name"] == aggr_name), None)
        if not aggr:
            return _err(f"Aggregate {aggr_name} not found")
        if size > max(0, int(aggr["size_gb"]) - int(aggr["used_gb"])):
            return _err(f"Aggregate {aggr_name} has only {max(0, int(aggr['size_gb']) - int(aggr['used_gb']))}GB free")
        mn, mx, df = int(_num(p.get("min_days")) or 1), int(_num(p.get("max_days")) or 3650), int(_num(p.get("default_days")) or 30)
        if not mn <= df <= mx:
            return _err("Retention must satisfy minimum <= default <= maximum")
        state["volumes"].append({"name": name, "svm": svm, "aggregate": aggr_name, "size_gb": size, "used_gb": 0, "state": "online",
                                 "type": "rw", "guarantee": "volume", "policy": "default", "worm_files": [],
                                 "snaplock": {"type": typ, "min_days": mn, "max_days": mx, "default_days": df, "privileged_delete": "disabled"}})
        aggr["used_gb"] = int(aggr["used_gb"]) + size
        return {"ok": True, "message": f"SnapLock {typ} volume {name} created (retention {mn}-{mx} days, default {df})"}

    if action in ("snaplock_commit", "snaplock_delete", "snaplock_modify"):
        vol = _vol(state, p.get("volume") or "")
        if not vol or not vol.get("snaplock"):
            return _err(f"{p.get('volume') or '(none)'} is not a SnapLock volume")
        lock = vol["snaplock"]
        if action == "snaplock_modify":
            if p.get("privileged_delete") not in ("enabled", "disabled"):
                return _err("privileged_delete must be enabled or disabled")
            if lock["type"] == "compliance":
                return _err("Privileged delete does not exist on a SnapLock Compliance volume")
            lock["privileged_delete"] = p["privileged_delete"]
            return {"ok": True, "message": f"Privileged delete {p['privileged_delete']} on {vol['name']}"}
        path = (p.get("path") or "").strip()
        if not path:
            return _err("File path is required")
        files = vol["worm_files"]
        if action == "snaplock_commit":
            if any(f["path"] == path for f in files):
                return _err(f"{path} is already committed")
            days = int(_num(p.get("retention_days")) or lock["default_days"])
            if not lock["min_days"] <= days <= lock["max_days"]:
                return _err(f"Retention of {days} days is outside the volume's {lock['min_days']}-{lock['max_days']} day range")
            size = round(_num(p.get("size_gb")) or 0.1, 2)
            files.append({"path": path, "committed_h": state.get(SIM_HOURS_KEY, 0), "retention_until_h": state.get(SIM_HOURS_KEY, 0) + days * 24,
                          "size_gb": size})
            vol["used_gb"] = _tidy(_num(vol["used_gb"]) + size)
            return {"ok": True, "message": f"{path} committed to WORM for {days} days"}
        f = next((x for x in files if x["path"] == path), None)
        if not f:
            return _err(f"{path} does not exist on {vol['name']}")
        if not worm_expired(state, f):
            if lock["type"] == "compliance":
                return _err(f"{path}: retention has not expired and a SnapLock Compliance file cannot be deleted or overridden")
            if not p.get("privileged"):
                return _err(f"{path}: retention has not expired — a regular delete is refused on a WORM file")
            if lock.get("privileged_delete") != "enabled":
                return _err(f"{path}: privileged delete is disabled on {vol['name']} — enable it on the volume first")
        files.remove(f)
        vol["used_gb"] = _tidy(max(0.0, _num(vol["used_gb"]) - _num(f["size_gb"])))
        return {"ok": True, "message": f"{path} deleted from {vol['name']}"}

    if action == "autosupport_modify":
        cfg = state["autosupport"]
        if p.get("transport") is not None:
            if p["transport"] not in ("smtp", "https"):
                return _err("transport must be smtp or https")
            cfg["transport"] = p["transport"]
        if p.get("enabled") is not None:
            cfg["enabled"] = bool(p["enabled"])
        for key in ("mail_hosts", "to"):
            if p.get(key) is not None:
                v = p[key]
                if isinstance(v, str):
                    v = [x.strip() for x in v.split(",") if x.strip()]
                cfg[key] = v
        if p.get("from") is not None:
            cfg["from"] = p["from"]
        return {"ok": True, "message": "AutoSupport configuration updated"}

    if action == "autosupport_invoke":
        cfg = state["autosupport"]
        reason = asup_blocker(cfg)
        msg = {"id": 1 + len(state["asup_messages"]), "type": p.get("type") or "test", "time": _now(), "transport": cfg["transport"],
               "status": "failed" if reason else "delivered", "detail": reason or f"delivered via {cfg['transport']}"}
        state["asup_messages"].insert(0, msg)
        state["asup_messages"] = state["asup_messages"][:30]
        if reason:
            return _err(f"AutoSupport message not delivered: {reason}")
        return {"ok": True, "message": f"AutoSupport {msg['type']} message {msg['id']} delivered"}

    if action == "modify_autodelete":
        vol = _vol(state, p.get("volume") or "")
        if not vol:
            return _err(f"Volume {p.get('volume')} not found")
        if p.get("commitment") not in (None, "try", "disrupt"):
            return _err("commitment must be try or disrupt")
        if p.get("enabled") is not None:
            vol["autodelete"]["enabled"] = bool(p["enabled"])
        if p.get("commitment"):
            vol["autodelete"]["commitment"] = p["commitment"]
        return {"ok": True, "message": f"Snapshot autodelete on {vol['name']}: {'on' if vol['autodelete']['enabled'] else 'off'} ({vol['autodelete']['commitment']})"}

    return None
