"""Operations/security model for the NetApp simulator: RAID failure, RBAC, replication schedules,
space efficiency, user quotas and Autonomous Ransomware Protection (ARP).

SIMULATED state with ONTAP-shaped behaviour from general knowledge of ONTAP 9.x (not compared with a live
cluster). Simplifications that matter:
- RAID: a failed disk is replaced by a spare on the same node (reconstruction takes simulated hours that pass
  only through `advance_time`); an aggregate survives as many outstanding failures as it has parity disks
  (RAID-DP 2, RAID-TEC 3, RAID4 1) and goes `failed` beyond that — it never recovers (restore from backup).
  RAID-group layout, rebuild bandwidth and media-error handling are not modelled.
- RBAC: three roles. `admin` can do everything; `vsadmin` cannot run cluster-level actions; `readonly` can only
  look and run client-side checks. Real ONTAP uses fine-grained command directories per role.
- Replication: a schedule fires on simulated-hour ticks; lag is hours since the last transfer. No bandwidth,
  throttling or transfer duration.
- Efficiency: each volume has a fixed `dedupe_ratio`; one scan removes that share of used space once. The
  ratios are invented teaching numbers, not measurements of real data.
- ARP: a simulated attack encrypts a volume's data. With ARP active an alert and an automatic snapshot are
  produced; restoring a snapshot taken BEFORE the attack makes the data clean again and deletes newer snapshots
  (as ONTAP does). Detection learning, entropy thresholds and file-extension analysis are not modelled.
"""

from __future__ import annotations

import time
from typing import Any

from .netapp_dr import find_any_volume
from .netapp_storage import RAID_PARITY, SIM_HOURS_KEY, ems, node, volume_unavailable_reason  # noqa: F401

ROLES = ("admin", "vsadmin", "readonly")
RECONSTRUCT_HOURS = 4
SCHEDULE_INTERVAL = {"hourly": 1, "daily": 24}
ARP_MODES = ("disabled", "dry_run", "enabled")

# Everything a read-only login may still do: sign in/out, client-side checks and simulator controls.
READONLY_OK = {"login", "switch_user", "test_mount", "test_share_access", "simulate_write", "advance_time"}
# Cluster-level actions a vsadmin (SVM administrator) may not run.
CLUSTER_ONLY = {
    "create_aggregate", "add_disks", "halt_node", "boot_node", "reboot_node", "takeover", "giveback", "create_svm_peer",
    "delete_svm_peer", "migrate_lif", "revert_lif", "set_lif_autorevert", "set_lif_status", "set_port_link", "move_volume",
    "create_login", "delete_login", "modify_login", "lock_login", "unlock_login", "assign_disk", "fail_disk",
}
# Simulator controls that stand in for hardware/attacker events; allowed for any signed-in role.
SIM_CONTROLS = {"fail_disk", "inject_ransomware"}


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


# ── seeding / migration ──────────────────────────────────────────────────────

def ensure_ops(state: dict) -> None:
    state.setdefault("logins", [
        {"name": "admin", "role": "admin", "locked": False, "applications": "ssh,http,console"},
        {"name": "svmadmin", "role": "vsadmin", "locked": False, "applications": "ssh,http", "svm": "svm-prod"},
        {"name": "monitor", "role": "readonly", "locked": False, "applications": "http"},
    ])
    state.setdefault("auth_denials", [])
    state.setdefault("arp_alerts", [])
    state.setdefault("user_usage", {})
    sess = state.setdefault("session", {"logged_in": False, "user": ""})
    if sess.get("logged_in") and not sess.get("role"):
        sess["role"] = _role_of(state, sess.get("user") or "admin")
    if not any(d["name"] == "3.0.0" for d in state.get("disks", [])):
        state.setdefault("disks", []).extend(
            {"name": f"3.0.{i}", "node": "", "type": "SSD", "size_gb": 625, "container": "unassigned", "state": "present"}
            for i in range(2))
    for aggr in state.get("aggregates", []):
        aggr.setdefault("raid_status", "normal")
        aggr.setdefault("failed_disks", [])
        aggr.setdefault("reconstruct_remaining_h", 0)
    ratios = {"vol_web_data": 0.30, "vol_db_data": 0.15}
    for vol in state.get("volumes", []):
        vol.setdefault("dedupe_ratio", ratios.get(vol["name"], 0.10))
        vol.setdefault("efficiency_saved_gb", 0)
        vol.setdefault("arp", "disabled")
        vol.setdefault("data_state", "clean")


def _role_of(state: dict, user: str) -> str:
    login = next((l for l in state.get("logins", []) if l["name"] == user), None)
    return login["role"] if login else "admin"


# ── authorization (called by the engine for every action) ───────────────────

def authorize(state: dict, action: str) -> str | None:
    """None when the signed-in user may run `action`, else the ONTAP-style refusal."""
    sess = state.get("session") or {}
    role = sess.get("role") or _role_of(state, sess.get("user") or "admin")
    if action in ("login", "switch_user"):
        return None
    if role == "readonly" and action not in READONLY_OK:
        return f"Error: user '{sess.get('user')}' (role readonly) is not authorized for this command"
    if role == "vsadmin" and action in CLUSTER_ONLY and action not in SIM_CONTROLS:
        return f"Error: user '{sess.get('user')}' (role vsadmin) is not authorized for cluster-level command '{action}'"
    return None


def record_denial(state: dict, action: str, message: str) -> None:
    sess = state.get("session") or {}
    state.setdefault("auth_denials", []).insert(0, {"user": sess.get("user"), "role": sess.get("role"),
                                                    "action": action, "time": _now(), "message": message})
    state["auth_denials"] = state["auth_denials"][:50]


# ── replication lag over simulated time ──────────────────────────────────────

def lag_hours(state: dict, sm: dict) -> float | None:
    if sm.get("state") != "snapmirrored" or "last_transfer_h" not in sm:
        return None
    return max(0.0, _num(state.get(SIM_HOURS_KEY)) - _num(sm["last_transfer_h"]))


def _fmt_lag(hours: float) -> str:
    total = int(round(hours * 3600))
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def refresh_lags(state: dict) -> None:
    for sm in state.get("snapmirrors", []):
        h = lag_hours(state, sm)
        if h is not None:
            sm["lag"] = _fmt_lag(h)


def mark_transfer(state: dict, sm: dict) -> None:
    """Called by the engine/storage when a transfer completes now."""
    sm["last_transfer_h"] = state.get(SIM_HOURS_KEY, 0)


def tick_time(state: dict, old_hours: int, new_hours: int) -> None:
    """advance_time hook: reconstruction progress and scheduled SnapMirror transfers."""
    elapsed = new_hours - old_hours
    for aggr in state.get("aggregates", []):
        if aggr.get("raid_status") == "reconstructing" and aggr.get("state") == "online":
            aggr["reconstruct_remaining_h"] = max(0, aggr["reconstruct_remaining_h"] - elapsed)
            if aggr["reconstruct_remaining_h"] == 0:
                if aggr["failed_disks"]:
                    aggr["failed_disks"].pop(0)
                if aggr["failed_disks"]:
                    _start_reconstruction(state, aggr)
                else:
                    aggr["raid_status"] = "normal"
                    ems(state, "raid.rg.recons.done", f"Aggregate {aggr['name']} reconstruction finished", "notice", aggr.get("node", "node-01"))
    for sm in state.get("snapmirrors", []):
        if sm.get("state") != "snapmirrored":
            continue
        sm.setdefault("last_transfer_h", old_hours)
        interval = SCHEDULE_INTERVAL.get(sm.get("schedule"))
        if not interval:
            continue
        if sm.get("remote") and not state.get("remote", {}).get("reachable", True):
            continue  # the peer cluster is unreachable: no transfers, lag keeps growing
        for tick in range(old_hours + 1, new_hours + 1):
            if tick % interval == 0:
                sm["last_transfer_h"] = tick
                src = _vol(state, sm["source"].split(":")[-1])
                dst = find_any_volume(state, sm["destination"].split(":")[-1])
                if src and dst:
                    dst["used_gb"] = _tidy(_num(src["used_gb"]))
    refresh_lags(state)


# ── RAID helpers ─────────────────────────────────────────────────────────────

def _tolerance(aggr: dict) -> int:
    return RAID_PARITY.get(aggr.get("raid", "raid_dp"), 2)


def _spares(state: dict, node_name: str) -> list[dict]:
    return [d for d in state.get("disks", []) if d["node"] == node_name and d["container"] == "spare"]


def _start_reconstruction(state: dict, aggr: dict) -> bool:
    spares = _spares(state, aggr.get("node", ""))
    if not spares:
        aggr["raid_status"] = "degraded"
        return False
    spares[0]["container"] = aggr["name"]
    aggr["raid_status"] = "reconstructing"
    aggr["reconstruct_remaining_h"] = RECONSTRUCT_HOURS
    ems(state, "raid.rg.recons.start", f"Reconstruction started on {aggr['name']} using spare {spares[0]['name']}", "notice", aggr.get("node", "node-01"))
    return True


def performance_penalty(state: dict) -> float:
    """Latency multiplier while any aggregate is degraded or rebuilding."""
    return 1.5 if any(a.get("raid_status") in ("degraded", "reconstructing") for a in state.get("aggregates", [])) else 1.0


# ── ARP / efficiency / df ────────────────────────────────────────────────────

def df_rows(state: dict) -> list[list[str]]:
    rows = []
    for v in state.get("volumes", []):
        size, used = _num(v["size_gb"]), _num(v["used_gb"])
        snaps = sum(_num(s["size_gb"]) for s in state.get("snapshots", []) if s["volume"] == v["name"])
        reserve = size * _num(v.get("snapshot_reserve_pct", 5)) / 100
        active_total = size - reserve
        active_used = max(0.0, used - snaps)
        rows.append([f"/vol/{v['name']}/", f"{round(active_total, 1)}GB", f"{round(active_used, 1)}GB",
                     f"{round(active_total - active_used, 1)}GB", f"{round(active_used / active_total * 100) if active_total else 0}%"])
        rows.append([f"/vol/{v['name']}/.snapshot", f"{round(reserve, 1)}GB", f"{round(snaps, 1)}GB",
                     f"{round(max(0.0, reserve - snaps), 1)}GB", f"{round(snaps / reserve * 100) if reserve else 0}%"
                     + (" (spilling into active)" if snaps > reserve else "")])
    return rows


def ops_alerts(state: dict) -> list[dict]:
    out = []
    for a in state.get("aggregates", []):
        if a.get("state") == "failed":
            out.append({"severity": "error", "message": f"Aggregate {a['name']} FAILED: more disks lost than its {a.get('raid')} parity tolerates"})
        elif a.get("raid_status") == "degraded":
            out.append({"severity": "error", "message": f"Aggregate {a['name']} is degraded: {len(a['failed_disks'])} failed disk(s), no spare to rebuild onto"})
        elif a.get("raid_status") == "reconstructing":
            out.append({"severity": "warning", "message": f"Aggregate {a['name']} is reconstructing ({a['reconstruct_remaining_h']}h remaining)"})
    for al in state.get("arp_alerts", []):
        if al["state"] == "suspected":
            out.append({"severity": "error", "message": f"ARP: suspected ransomware activity on {al['volume']} — review and respond"})
    for v in state.get("volumes", []):
        if v.get("data_state") == "encrypted":
            out.append({"severity": "error", "message": f"Volume {v['name']} contains encrypted data"})
    for al in state.get("logins", []):
        if al["role"] == "admin" and al["name"] not in ("admin",) and not al["locked"]:
            out.append({"severity": "warning", "message": f"Account {al['name']} has the admin role"})
    for sm in state.get("snapmirrors", []):
        h = lag_hours(state, sm)
        if h is not None and h >= 24:
            out.append({"severity": "warning", "message": f"SnapMirror {sm['destination']} lag is {_fmt_lag(h)}"})
    return out


# ── user / default quotas ────────────────────────────────────────────────────

def _user_rule(state: dict, volume: str, user: str) -> dict | None:
    rules = [q for q in state.get("quotas", []) if q["volume"] == volume and q.get("type") == "user"]
    return next((q for q in rules if q["target"] == user), None) or next((q for q in rules if q["target"] == "*"), None)


def user_quota_check(state: dict, vol: dict, user: str, gb: float) -> str | None:
    if vol.get("quota") != "on" or not user:
        return None
    rule = _user_rule(state, vol["name"], user)
    used = _num(state.get("user_usage", {}).get(f"{vol['name']}/{user}"))
    if rule and used + gb > _num(rule["limit_gb"]):
        return (f"write: EDQUOT — user {user} would exceed the {rule['limit_gb']} GB "
                f"{'default ' if rule['target'] == '*' else ''}user quota on {vol['name']} ({_tidy(used)} GB used)")
    return None


def user_quota_commit(state: dict, vol: dict, user: str, gb: float) -> None:
    if user:
        key = f"{vol['name']}/{user}"
        state.setdefault("user_usage", {})[key] = _tidy(_num(state["user_usage"].get(key)) + gb)


# ── actions ──────────────────────────────────────────────────────────────────

def apply_ops_action(state: dict, action: str, p: dict) -> dict | None:
    ensure_ops(state)

    # RBAC
    if action in ("create_login", "delete_login", "modify_login", "lock_login", "unlock_login", "switch_user"):
        logins = state["logins"]
        name = (p.get("name") or "").strip()
        login = next((l for l in logins if l["name"] == name), None)
        if action == "create_login":
            role = p.get("role") or "readonly"
            if not name:
                return _err("User name is required")
            if login:
                return _err(f"Login {name} already exists")
            if role not in ROLES:
                return _err(f"role must be one of {', '.join(ROLES)}")
            logins.append({"name": name, "role": role, "locked": False, "applications": p.get("applications") or "ssh,http",
                           **({"svm": p["svm"]} if p.get("svm") else {})})
            return {"ok": True, "message": f"Login {name} created with role {role}"}
        if not login:
            return _err(f"Login {name or '(none)'} not found")
        current = (state.get("session") or {}).get("user")
        admins = [l for l in logins if l["role"] == "admin" and not l["locked"]]
        if action == "switch_user":
            if login["locked"]:
                return _err(f"Account {name} is locked")
            state["session"] = {"logged_in": True, "user": name, "role": login["role"]}
            return {"ok": True, "message": f"Now signed in as {name} (role {login['role']})"}
        if action == "delete_login":
            if name == current:
                return _err("You cannot delete the account you are signed in with")
            if login["role"] == "admin" and len(admins) <= 1 and not login["locked"]:
                return _err("Cannot delete the last active admin account")
            logins.remove(login)
            return {"ok": True, "message": f"Login {name} deleted"}
        if action == "modify_login":
            role = p.get("role")
            if role not in ROLES:
                return _err(f"role must be one of {', '.join(ROLES)}")
            if login["role"] == "admin" and role != "admin" and len(admins) <= 1 and not login["locked"]:
                return _err("Cannot demote the last active admin account")
            login["role"] = role
            if name == current:
                state["session"]["role"] = role
            return {"ok": True, "message": f"Login {name} role is now {role}"}
        if action == "lock_login":
            if name == current:
                return _err("You cannot lock the account you are signed in with")
            if login["role"] == "admin" and len(admins) <= 1 and not login["locked"]:
                return _err("Cannot lock the last active admin account")
            login["locked"] = True
            return {"ok": True, "message": f"Account {name} locked"}
        login["locked"] = False
        return {"ok": True, "message": f"Account {name} unlocked"}

    # disks / RAID
    if action == "fail_disk":
        disk = next((d for d in state["disks"] if d["name"] == p.get("disk")), None)
        if not disk:
            return _err(f"Disk {p.get('disk')} not found")
        aggr = next((a for a in state["aggregates"] if a["name"] == disk["container"]), None)
        if not aggr:
            return _err(f"Disk {disk['name']} is not part of an aggregate (container {disk['container']})")
        if aggr.get("state") == "failed":
            return _err(f"Aggregate {aggr['name']} has already failed")
        disk["container"], disk["state"] = "failed", "failed"
        aggr["failed_disks"].append(disk["name"])
        ems(state, "raid.disk.failed", f"Disk {disk['name']} in {aggr['name']} failed", "alert", aggr.get("node", "node-01"))
        if len(aggr["failed_disks"]) > _tolerance(aggr):
            aggr["state"], aggr["raid_status"] = "failed", "failed"
            ems(state, "raid.vol.failed", f"Aggregate {aggr['name']} failed: too many disk failures", "alert", aggr.get("node", "node-01"))
            return {"ok": True, "message": f"Disk {disk['name']} failed — aggregate {aggr['name']} is now FAILED"}
        if aggr["raid_status"] != "reconstructing":
            started = _start_reconstruction(state, aggr)
            if not started:
                ems(state, "raid.vol.degraded", f"Aggregate {aggr['name']} is degraded and has no spare", "alert", aggr.get("node", "node-01"))
        return {"ok": True, "message": f"Disk {disk['name']} failed — aggregate {aggr['name']} is {aggr['raid_status']}"}

    if action == "assign_disk":
        disk = next((d for d in state["disks"] if d["name"] == p.get("disk")), None)
        nd = node(state, p.get("node") or "")
        if not disk:
            return _err(f"Disk {p.get('disk')} not found")
        if disk["container"] != "unassigned":
            return _err(f"Disk {disk['name']} is already owned ({disk['container']})")
        if not nd:
            return _err(f"Node {p.get('node')} not found")
        disk["node"], disk["container"] = nd["name"], "spare"
        message = f"Disk {disk['name']} assigned to {nd['name']} as a spare"
        for aggr in state["aggregates"]:
            if aggr.get("node") == nd["name"] and aggr["raid_status"] == "degraded" and aggr["state"] == "online":
                if _start_reconstruction(state, aggr):
                    message += f"; reconstruction of {aggr['name']} started"
                    break
        return {"ok": True, "message": message}

    # SnapMirror schedule
    if action == "modify_snapmirror":
        sm = next((m for m in state["snapmirrors"] if m["id"] == p.get("id")), None)
        if not sm:
            return _err(f"SnapMirror relationship {p.get('id')} not found")
        if p.get("schedule") not in ("none", "hourly", "daily"):
            return _err("schedule must be none, hourly or daily")
        sm["schedule"] = p["schedule"]
        sm.setdefault("last_transfer_h", state.get(SIM_HOURS_KEY, 0))
        refresh_lags(state)
        return {"ok": True, "message": f"Relationship {sm['id']} schedule set to {p['schedule']}"}

    # efficiency
    if action == "efficiency_start":
        vol = _vol(state, p.get("volume") or "")
        if not vol:
            return _err(f"Volume {p.get('volume')} not found")
        eff = vol.get("efficiency") or {}
        if not (eff.get("dedupe") or eff.get("compression")):
            return _err(f"Storage efficiency is not enabled on {vol['name']} — enable it first")
        if vol.get("state") != "online":
            return _err(f"Volume {vol['name']} is offline")
        if vol.get("efficiency_saved_gb"):
            return _err(f"Volume {vol['name']} has already been scanned; there is no new data to deduplicate")
        saved = _tidy(round(_num(vol["used_gb"]) * _num(vol.get("dedupe_ratio")), 2))
        vol["used_gb"] = _tidy(_num(vol["used_gb"]) - saved)
        vol["efficiency_saved_gb"] = saved
        aggr = next((a for a in state["aggregates"] if a["name"] == vol["aggregate"]), None)
        if aggr and vol.get("guarantee") == "none":
            aggr["used_gb"] = max(0, int(aggr["used_gb"]) - int(saved))
        return {"ok": True, "message": f"Efficiency scan on {vol['name']} saved {saved} GB"}

    # user quotas
    if action in ("set_quota", "delete_quota") and p.get("type") in ("user",):
        vol = _vol(state, p.get("volume") or "")
        if not vol:
            return _err(f"Volume {p.get('volume')} not found")
        target = (p.get("target") or "").strip()
        if not target:
            return _err("A user (or * for the default rule) is required")
        rule = next((q for q in state["quotas"] if q["volume"] == vol["name"] and q.get("type") == "user" and q["target"] == target), None)
        if action == "delete_quota":
            if not rule:
                return _err(f"No user quota rule for {target}")
            state["quotas"].remove(rule)
            return {"ok": True, "message": f"User quota rule for {target} deleted"}
        limit = _num(p.get("limit_gb"))
        if limit <= 0:
            return _err("Hard limit must be greater than 0 GB")
        if rule:
            rule["limit_gb"] = _tidy(limit)
        else:
            state["quotas"].append({"svm": vol["svm"], "volume": vol["name"], "qtree": "", "type": "user",
                                    "target": target, "limit_gb": _tidy(limit)})
        return {"ok": True, "message": f"User quota for {'default (*)' if target == '*' else target}: {_tidy(limit)} GB"}

    # ARP
    if action == "set_arp_mode":
        vol = _vol(state, p.get("volume") or "")
        if not vol:
            return _err(f"Volume {p.get('volume')} not found")
        if p.get("mode") not in ARP_MODES:
            return _err(f"mode must be one of {', '.join(ARP_MODES)}")
        vol["arp"] = p["mode"]
        return {"ok": True, "message": f"Anti-ransomware on {vol['name']}: {p['mode']}"}

    if action == "inject_ransomware":
        vol = _vol(state, p.get("volume") or "")
        if not vol:
            return _err(f"Volume {p.get('volume')} not found")
        if vol.get("data_state") == "encrypted":
            return _err(f"Volume {vol['name']} is already encrypted")
        message = f"Simulated attack: data on {vol['name']} is being encrypted"
        if vol.get("arp") in ("dry_run", "enabled"):
            n = 1 + sum(1 for s in state["snapshots"] if s.get("schedule") == "arp")
            for old in state["snapshots"]:
                if old["volume"] == vol["name"]:
                    old["pre_attack"] = True
            snap = {"name": f"Anti_ransomware_backup.{n}", "volume": vol["name"], "size_gb": round(_num(vol["used_gb"]) * 0.01, 2),
                    "created": _now(), "schedule": "arp", "pre_attack": True}
            state["snapshots"].insert(0, snap)
            state["arp_alerts"].insert(0, {"id": f"arp{len(state['arp_alerts']) + 1}", "volume": vol["name"], "time": _now(),
                                           "state": "suspected", "snapshot": snap["name"], "mode": vol["arp"],
                                           "detail": "High-entropy write burst detected"})
            ems(state, "arw.volume.state", f"Suspected ransomware on {vol['name']}; snapshot {snap['name']} taken", "alert")
            message += f"; ARP raised an alert and took {snap['name']}"
        for old in state["snapshots"]:
            if old["volume"] == vol["name"]:
                old["pre_attack"] = True  # everything that exists now predates the encryption
        vol["data_state"] = "encrypted"
        return {"ok": True, "message": message}

    if action == "arp_resolve":
        al = next((a for a in state["arp_alerts"] if a["volume"] == p.get("volume") and a["state"] == "suspected"), None)
        if not al:
            return _err(f"No suspected ARP alert on {p.get('volume')}")
        al["state"] = "false_positive" if p.get("false_positive") else "attack_confirmed"
        return {"ok": True, "message": f"ARP alert on {al['volume']} marked {al['state'].replace('_', ' ')}"}

    if action == "restore_snapshot":
        vol = _vol(state, p.get("volume") or "")
        snaps = state["snapshots"]
        snap = next((s for s in snaps if s["volume"] == p.get("volume") and s["name"] == p.get("name")), None)
        if not vol or not snap:
            return _err(f"Snapshot {p.get('name')} not found on {p.get('volume')}")
        if vol.get("state") != "online":
            return _err(f"Volume {vol['name']} must be online to restore a snapshot")
        index = snaps.index(snap)
        newer = [s for s in snaps[:index] if s["volume"] == vol["name"]]
        for s in newer:
            snaps.remove(s)
        if snap.get("pre_attack") or vol.get("data_state") == "clean":
            vol["data_state"] = "clean"
            note = ""
        else:
            note = " — that snapshot was taken after the attack, so the restored data is still encrypted"
        return {"ok": True, "message": f"Volume {vol['name']} restored to {snap['name']} ({len(newer)} newer snapshot(s) deleted){note}"}

    return None
