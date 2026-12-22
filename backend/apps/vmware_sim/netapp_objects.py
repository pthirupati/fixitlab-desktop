"""ONTAP object model for the NetApp simulator: export policies, igroups/LUN maps, CIFS, QoS, performance.

Everything here is SIMULATED state with ONTAP-shaped semantics (names, fields and evaluation order follow
ONTAP documentation from general knowledge; nothing was compared against a live cluster):
- Export policies hold ordered rules; the FIRST rule whose client match covers the client decides access.
- A LUN is presented to hosts through igroups (a set of initiators); `lun map` binds LUN <-> igroup.
- A CIFS share needs a running SVM with CIFS allowed and a CIFS server; its ACL decides user access.
- QoS policy groups cap IOPS for the volumes they are assigned to. Latency comes from a simple utilization
  curve against a node IOPS budget; it is a teaching model, not a performance model of real hardware.
"""

from __future__ import annotations

import ipaddress
import time
from typing import Any

from .netapp_compliance import compliance_alerts
from .netapp_dr import dr_alerts
from .netapp_ops import ops_alerts, performance_penalty
from .netapp_storage import storage_alerts, volume_unavailable_reason

NODE_IOPS_BUDGET = 30000
SYSTEM_VOLUMES: set[str] = set()

DIRECTORY = {
    "LAB\\alice": ["LAB\\finance-users"],
    "LAB\\bob": ["LAB\\web-admins"],
    "LAB\\carol": ["LAB\\finance-users", "LAB\\web-admins"],
}
_PERM_RANK = {"No Access": 0, "Read": 1, "Change": 2, "Full Control": 3}
_ACCESS_OK = {"sys", "any"}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def seed_objects() -> dict[str, Any]:
    disks = []
    for node, aggr_map in (("node-01", "aggr1"), ("node-02", "aggr2")):
        for i in range(12):
            disks.append({"name": f"{'1' if node == 'node-01' else '2'}.0.{i}", "node": node, "type": "SSD",
                          "size_gb": 625, "container": aggr_map if i < 10 else "spare",
                          "state": "present"})
    return {
        "export_policies": [
            {"svm": "svm-prod", "name": "default", "rules": [
                {"index": 1, "clientmatch": ["10.0.0.0/24"], "ro": "sys", "rw": "sys", "superuser": "none", "protocol": "nfs"}]},
            {"svm": "svm-prod", "name": "pol_db_data", "rules": [
                {"index": 1, "clientmatch": ["10.0.0.0/24"], "ro": "sys", "rw": "sys", "superuser": "none", "protocol": "nfs"}]},
            {"svm": "svm-dr", "name": "default", "rules": []},
        ],
        "igroups": [
            {"svm": "svm-prod", "name": "ig_web", "protocol": "iscsi", "os_type": "linux",
             "initiators": ["iqn.1994-05.com.redhat:client1"]},
        ],
        "cifs_servers": [{"svm": "svm-prod", "name": "SVMPROD", "domain": "lab.local", "state": "up"}],
        "cifs_shares": [
            {"svm": "svm-prod", "name": "web", "volume": "vol_web_data", "path": "/vol_web_data",
             "acl": [{"principal": "LAB\\web-admins", "permission": "Full Control"}]},
        ],
        "share_tests": [],
        "qos_policies": [],
        "workloads": {"vol_web_data": 2000, "vol_db_data": 5000, "vol_dr_copy": 100},
        "disks": disks,
        "ports": [
            {"node": n, "name": p, "type": "physical", "speed_mbps": 10000, "link": "up", "mtu": 1500}
            for n in ("node-01", "node-02") for p in ("e0a", "e0b", "e0c")
        ],
        "jobs": [],
        "mount_tests": [],
    }


def ensure_objects(state: dict) -> None:
    for k, v in seed_objects().items():
        if k not in state or state.get(k) is None:
            state[k] = v
    for vol in state.get("volumes", []):
        vol.setdefault("policy", "pol_db_data" if vol.get("name") == "vol_db_data" else "default")
    for lun in state.get("luns", []):
        lun.setdefault("igroups", [])
    sync_exports_view(state)


# ── export policies ─────────────────────────────────────────────────────────

def find_policy(state: dict, svm: str, name: str) -> dict | None:
    return next((p for p in state.get("export_policies", []) if p.get("svm") == svm and p.get("name") == name), None)


def volume_policy(state: dict, volume: str) -> dict | None:
    vol = next((v for v in state.get("volumes", []) if v.get("name") == volume), None)
    if not vol:
        return None
    return find_policy(state, vol.get("svm", ""), vol.get("policy") or "default")


def sync_exports_view(state: dict) -> None:
    """Flat per-volume view of the policy rules (kept for older consumers of state['exports'])."""
    view = []
    for vol in state.get("volumes", []):
        pol = find_policy(state, vol.get("svm", ""), vol.get("policy") or "default")
        for rule in (pol or {}).get("rules", []):
            view.append({"volume": vol["name"], "policy": pol["name"], "index": rule["index"],
                         "clients": list(rule["clientmatch"]), "rules": "rw" if rule["rw"] in _ACCESS_OK else "ro"})
    state["exports"] = view


def evaluate_export(state: dict, volume: str, ip_text: str, want: str = "rw") -> tuple[bool, str]:
    """ONTAP-style evaluation: first matching rule (lowest index) decides."""
    pol = volume_policy(state, volume)
    vol = next((v for v in state.get("volumes", []) if v.get("name") == volume), {})
    if not pol:
        return False, f"export policy {vol.get('policy') or 'default'} does not exist on {vol.get('svm')}"
    try:
        ip = ipaddress.ip_address(ip_text)
    except ValueError:
        return False, f"client address {ip_text!r} is invalid"
    for rule in sorted(pol["rules"], key=lambda r: r["index"]):
        for client in rule["clientmatch"]:
            try:
                if ip in ipaddress.ip_network(str(client), strict=False):
                    mode = rule["rw"] if want == "rw" else rule["ro"]
                    if mode in _ACCESS_OK:
                        return True, f"rule {rule['index']} of {pol['name']} allows {want}"
                    return False, (f"permission denied by rule {rule['index']} of {pol['name']} "
                                   f"({'rwrule' if want == 'rw' else 'rorule'} is {mode}; rules are evaluated in index order)")
            except ValueError:
                continue
    return False, f"access denied by server — no rule in export policy {pol['name']} matches {ip_text}"


def world_open(clients: list[str]) -> bool:
    for c in clients:
        try:
            if ipaddress.ip_network(str(c), strict=False).prefixlen < 16:
                return True
        except ValueError:
            continue
    return False


# ── igroups / LUN maps ──────────────────────────────────────────────────────

def find_igroup(state: dict, name: str, svm: str = "") -> dict | None:
    return next((g for g in state.get("igroups", []) if g["name"] == name and (not svm or g["svm"] == svm)), None)


def lun_initiators(state: dict, lun: dict) -> set[str]:
    out: set[str] = set()
    for name in lun.get("igroups", []):
        g = find_igroup(state, name)
        if g:
            out.update(g["initiators"])
    return out


def _refresh_lun(state: dict, lun: dict) -> None:
    inits = sorted(lun_initiators(state, lun))
    lun["mapped"] = bool(lun.get("igroups"))
    if inits:
        lun["initiator"] = inits[0]
    else:
        lun.pop("initiator", None)


# ── CIFS ────────────────────────────────────────────────────────────────────

def cifs_blocker(state: dict, share_name: str, svm: str, user: str, want: str) -> str | None:
    share = next((s for s in state.get("cifs_shares", []) if s["name"] == share_name and s["svm"] == svm), None)
    if not share:
        return f"share \\\\{svm}\\{share_name} does not exist"
    s = next((x for x in state.get("svms", []) if x["name"] == svm), {})
    if s.get("state") != "running":
        return f"no response from {svm} — the SVM is {s.get('state') or 'missing'}"
    if "cifs" not in (s.get("protocols") or []):
        return f"CIFS is not allowed on SVM {svm}"
    if not any(c["svm"] == svm for c in state.get("cifs_servers", [])):
        return f"SVM {svm} has no CIFS server"
    vol = next((v for v in state.get("volumes", []) if v["name"] == share.get("volume")), None)
    if not vol or vol.get("state") != "online":
        return f"the share's volume {share.get('volume')} is not online"
    unavailable = volume_unavailable_reason(state, vol)
    if unavailable:
        return f"the share's volume {share.get('volume')} is unavailable — {unavailable}"
    groups = DIRECTORY.get(user)
    if groups is None:
        return f"user {user} is not in the directory"
    best = -1
    for entry in share["acl"]:
        p = entry["principal"]
        if p.lower() == "everyone" or p == user or p in groups:
            best = max(best, _PERM_RANK.get(entry["permission"], 0))
    if best < _PERM_RANK[want]:
        return f"access denied: share ACL grants {user} {'nothing' if best <= 0 else list(_PERM_RANK)[best]}, {want} needed"
    return None


# ── performance model ───────────────────────────────────────────────────────

def _qos_for(state: dict, vol: dict) -> dict | None:
    name = vol.get("qos_policy")
    return next((q for q in state.get("qos_policies", []) if q["name"] == name and q["svm"] == vol.get("svm")), None)


def performance(state: dict) -> dict:
    vols = {}
    total = 0.0
    for vol in state.get("volumes", []):
        demand = float(state.get("workloads", {}).get(vol["name"], 0)) if vol.get("state") == "online" else 0.0
        svm = next((s for s in state.get("svms", []) if s["name"] == vol.get("svm")), {})
        if svm.get("state") != "running" or volume_unavailable_reason(state, vol):
            demand = 0.0
        q = _qos_for(state, vol)
        served = min(demand, float(q["max_iops"])) if q and q.get("max_iops") else demand
        vols[vol["name"]] = {"demand_iops": int(demand), "iops": int(served),
                             "throttled": served < demand, "qos_policy": vol.get("qos_policy")}
        total += served
    util = total / NODE_IOPS_BUDGET
    latency = round((0.4 + min(util, 1.5) ** 6 * 14.0) * performance_penalty(state), 2)
    for name, v in vols.items():
        v["latency_ms"] = latency if v["iops"] else 0.0
        v["throughput_mbps"] = round(v["iops"] * 8 / 1024, 1)
    return {"cluster_iops": int(total), "utilization_pct": round(util * 100), "latency_ms": latency,
            "throughput_mbps": round(total * 8 / 1024, 1), "node_iops_budget": NODE_IOPS_BUDGET, "volumes": vols}


def dashboard(state: dict) -> dict:
    vols = state.get("volumes", [])
    aggrs = state.get("aggregates", [])
    cap = sum(a.get("size_gb", 0) for a in aggrs)
    used = sum(a.get("used_gb", 0) for a in aggrs)
    alerts = []
    for s in state.get("svms", []):
        if s.get("state") != "running":
            alerts.append({"severity": "error", "message": f"SVM {s['name']} is {s.get('state')}"})
    for v in vols:
        pct = v.get("used_gb", 0) / max(1, v.get("size_gb", 1)) * 100
        if v.get("state") != "online":
            alerts.append({"severity": "error", "message": f"Volume {v['name']} is {v.get('state')}"})
        elif pct >= 85:
            alerts.append({"severity": "warning", "message": f"Volume {v['name']} is {round(pct)}% full"})
    for a in aggrs:
        if a.get("size_gb") and a.get("used_gb", 0) / a["size_gb"] >= 0.9:
            alerts.append({"severity": "warning", "message": f"Aggregate {a['name']} is {round(a['used_gb'] / a['size_gb'] * 100)}% full"})
    for m in state.get("snapmirrors", []):
        if m.get("state") != "snapmirrored":
            alerts.append({"severity": "warning", "message": f"SnapMirror {m['source']} -> {m['destination']} is {m.get('state')}"})
    alerts.extend(storage_alerts(state))
    alerts.extend(ops_alerts(state))
    alerts.extend(dr_alerts(state))
    alerts.extend(compliance_alerts(state))
    perf = performance(state)
    if perf["latency_ms"] >= 2.0:
        alerts.append({"severity": "warning", "message": f"Cluster latency is {perf['latency_ms']} ms ({perf['utilization_pct']}% of the node IOPS budget)"})
    return {"capacity": {"total_gb": cap, "used_gb": used, "free_gb": cap - used},
            "performance": perf, "alerts": alerts,
            "health": "error" if any(a["severity"] == "error" for a in alerts) else ("warning" if alerts else "ok")}


# ── actions ─────────────────────────────────────────────────────────────────

def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _svm_exists(state: dict, name: str) -> bool:
    return any(s["name"] == name for s in state.get("svms", []))


def apply_object_action(state: dict, action: str, p: dict) -> dict | None:
    """Return a result dict if `action` is an object action (state mutated in place), else None."""
    ensure_objects(state)

    if action == "create_export_policy":
        svm, name = p.get("svm") or "svm-prod", (p.get("name") or "").strip()
        if not name:
            return _err("Policy name is required")
        if not _svm_exists(state, svm):
            return _err(f"SVM {svm} not found")
        if find_policy(state, svm, name):
            return _err(f"Export policy {name} already exists on {svm}")
        state["export_policies"].append({"svm": svm, "name": name, "rules": []})
        return {"ok": True, "message": f"Export policy {name} created"}

    if action in ("add_export_rule", "modify_export_rule"):
        svm, name = p.get("svm") or "svm-prod", p.get("policy") or "default"
        pol = find_policy(state, svm, name)
        if not pol:
            return _err(f"Export policy {name} not found on {svm}")
        clients = p.get("clientmatch") if p.get("clientmatch") is not None else None
        if isinstance(clients, str):
            clients = [c.strip() for c in clients.split(",") if c.strip()]
        for c in clients or []:
            try:
                ipaddress.ip_network(str(c), strict=False)
            except ValueError:
                return _err(f"Invalid client match {c!r}: use an IP address or CIDR")
        for fld in ("ro", "rw", "superuser"):
            if p.get(fld) not in (None, "any", "none", "never", "sys", "krb5"):
                return _err(f"Invalid {fld} value {p.get(fld)!r}")
        if action == "add_export_rule":
            if not clients:
                return _err("clientmatch is required")
            idx = int(p.get("index") or (max([r["index"] for r in pol["rules"]], default=0) + 1))
            if any(r["index"] == idx for r in pol["rules"]):
                return _err(f"A rule with index {idx} already exists in {name}")
            pol["rules"].append({"index": idx, "clientmatch": clients, "ro": p.get("ro") or "sys",
                                 "rw": p.get("rw") or "sys", "superuser": p.get("superuser") or "none", "protocol": "nfs"})
            pol["rules"].sort(key=lambda r: r["index"])
            return {"ok": True, "message": f"Rule {idx} added to {name}"}
        rule = next((r for r in pol["rules"] if r["index"] == int(p.get("index") or 0)), None)
        if not rule:
            return _err(f"Rule {p.get('index')} not found in {name}")
        if clients:
            rule["clientmatch"] = clients
        for fld in ("ro", "rw", "superuser"):
            if p.get(fld):
                rule[fld] = p[fld]
        return {"ok": True, "message": f"Rule {rule['index']} of {name} modified"}

    if action == "delete_export_rule":
        pol = find_policy(state, p.get("svm") or "svm-prod", p.get("policy") or "default")
        if not pol:
            return _err("Export policy not found")
        rule = next((r for r in pol["rules"] if r["index"] == int(p.get("index") or 0)), None)
        if not rule:
            return _err(f"Rule {p.get('index')} not found")
        pol["rules"].remove(rule)
        return {"ok": True, "message": f"Rule {rule['index']} deleted"}

    if action == "reorder_export_rule":
        pol = find_policy(state, p.get("svm") or "svm-prod", p.get("policy") or "default")
        if not pol:
            return _err("Export policy not found")
        old, new = int(p.get("index") or 0), int(p.get("new_index") or 0)
        rule = next((r for r in pol["rules"] if r["index"] == old), None)
        if not rule or new < 1:
            return _err("Rule not found or new index invalid")
        # ONTAP's `setindex` inserts at the new position and shifts the others.
        others = [r for r in sorted(pol["rules"], key=lambda r: r["index"]) if r is not rule]
        others.insert(min(new - 1, len(others)), rule)
        for i, r in enumerate(others, 1):
            r["index"] = i
        pol["rules"] = others
        return {"ok": True, "message": f"Rule moved to index {rule['index']}"}

    if action == "assign_export_policy":
        vol = next((v for v in state["volumes"] if v["name"] == p.get("volume")), None)
        if not vol:
            return _err(f"Volume {p.get('volume')} not found")
        if not find_policy(state, vol["svm"], p.get("policy") or ""):
            return _err(f"Export policy {p.get('policy')} not found on {vol['svm']}")
        vol["policy"] = p["policy"]
        return {"ok": True, "message": f"{vol['name']} now uses export policy {p['policy']}"}

    if action == "create_igroup":
        svm, name = p.get("svm") or "svm-prod", (p.get("name") or "").strip()
        if not name:
            return _err("Initiator group name is required")
        if find_igroup(state, name, svm):
            return _err(f"Initiator group {name} already exists")
        inits = p.get("initiators") or []
        if isinstance(inits, str):
            inits = [i.strip() for i in inits.split(",") if i.strip()]
        state["igroups"].append({"svm": svm, "name": name, "protocol": p.get("protocol") or "iscsi",
                                 "os_type": p.get("os_type") or "linux", "initiators": inits})
        return {"ok": True, "message": f"Initiator group {name} created"}

    if action in ("add_initiator", "remove_initiator"):
        g = find_igroup(state, p.get("igroup") or "")
        init = (p.get("initiator") or "").strip()
        if not g:
            return _err(f"Initiator group {p.get('igroup')} not found")
        if not init:
            return _err("Initiator name is required")
        if action == "add_initiator":
            if init not in g["initiators"]:
                g["initiators"].append(init)
        else:
            if init not in g["initiators"]:
                return _err(f"{init} is not in {g['name']}")
            g["initiators"].remove(init)
        for lun in state["luns"]:
            _refresh_lun(state, lun)
        return {"ok": True, "message": f"{g['name']} updated"}

    if action == "delete_igroup":
        g = find_igroup(state, p.get("igroup") or "")
        if not g:
            return _err("Initiator group not found")
        if any(g["name"] in l.get("igroups", []) for l in state["luns"]):
            return _err(f"Initiator group {g['name']} has mapped LUNs — unmap them first")
        state["igroups"].remove(g)
        return {"ok": True, "message": "Initiator group deleted"}

    if action in ("map_lun", "unmap_lun"):
        lun = next((l for l in state["luns"] if l["path"] == p.get("path")), None)
        if not lun:
            return _err(f"LUN {p.get('path')} not found")
        g = find_igroup(state, p.get("igroup") or "")
        if not g:
            return _err(f"Initiator group {p.get('igroup')} not found")
        if action == "map_lun":
            vol = next((v for v in state["volumes"] if v["name"] == lun.get("volume") or f"/vol/{v['name']}/" in lun["path"]), None)
            if vol and vol.get("state") != "online":
                return _err(f"Volume {vol['name']} is offline — LUN {lun['path']} cannot be mapped")
            if g["name"] in lun.setdefault("igroups", []):
                return _err(f"LUN {lun['path']} is already mapped to {g['name']}")
            lun["igroups"].append(g["name"])
        else:
            if g["name"] not in lun.get("igroups", []):
                return _err(f"LUN {lun['path']} is not mapped to {g['name']}")
            lun["igroups"].remove(g["name"])
        _refresh_lun(state, lun)
        return {"ok": True, "message": "LUN mapping updated"}

    if action == "create_cifs_server":
        svm = p.get("svm") or "svm-prod"
        if not _svm_exists(state, svm):
            return _err(f"SVM {svm} not found")
        if any(c["svm"] == svm for c in state["cifs_servers"]):
            return _err(f"SVM {svm} already has a CIFS server")
        state["cifs_servers"].append({"svm": svm, "name": (p.get("name") or svm.upper().replace("-", ""))[:15],
                                      "domain": p.get("domain") or "lab.local", "state": "up"})
        s = next(x for x in state["svms"] if x["name"] == svm)
        if "cifs" not in s["protocols"]:
            s["protocols"].append("cifs")
        return {"ok": True, "message": "CIFS server created"}

    if action == "create_cifs_share":
        svm, name = p.get("svm") or "svm-prod", (p.get("name") or "").strip()
        vol_name = p.get("volume") or (p.get("path") or "").strip("/").split("/")[0]
        if not name:
            return _err("Share name is required")
        if not next((v for v in state["volumes"] if v["name"] == vol_name and v["svm"] == svm), None):
            return _err(f"Volume {vol_name or '(none)'} not found on {svm}")
        if any(s["name"] == name and s["svm"] == svm for s in state["cifs_shares"]):
            return _err(f"Share {name} already exists on {svm}")
        # ONTAP creates new shares with Everyone / Full Control.
        state["cifs_shares"].append({"svm": svm, "name": name, "volume": vol_name, "path": f"/{vol_name}",
                                     "acl": [{"principal": "Everyone", "permission": "Full Control"}]})
        return {"ok": True, "message": f"Share {name} created (default ACL: Everyone / Full Control)"}

    if action == "delete_cifs_share":
        share = next((s for s in state["cifs_shares"] if s["name"] == p.get("name") and s["svm"] == (p.get("svm") or "svm-prod")), None)
        if not share:
            return _err("Share not found")
        state["cifs_shares"].remove(share)
        return {"ok": True, "message": "Share deleted"}

    if action == "set_share_acl":
        share = next((s for s in state["cifs_shares"] if s["name"] == p.get("name") and s["svm"] == (p.get("svm") or "svm-prod")), None)
        if not share:
            return _err("Share not found")
        principal = (p.get("principal") or "").strip()
        if not principal:
            return _err("Principal is required")
        if p.get("remove"):
            entry = next((e for e in share["acl"] if e["principal"].lower() == principal.lower()), None)
            if not entry:
                return _err(f"{principal} is not in the ACL")
            share["acl"].remove(entry)
            return {"ok": True, "message": f"{principal} removed from the ACL"}
        perm = p.get("permission") or "Read"
        if perm not in _PERM_RANK:
            return _err(f"Invalid permission {perm!r}")
        entry = next((e for e in share["acl"] if e["principal"].lower() == principal.lower()), None)
        if entry:
            entry["permission"] = perm
        else:
            share["acl"].append({"principal": principal, "permission": perm})
        return {"ok": True, "message": f"{principal}: {perm}"}

    if action == "test_share_access":
        user, name = p.get("user") or "", p.get("name") or ""
        svm, want = p.get("svm") or "svm-prod", p.get("permission") or "Change"
        reason = cifs_blocker(state, name, svm, user, want)
        rec = {"user": user, "share": name, "permission": want, "ok": reason is None, "time": _now(),
               "message": reason or f"{user} has {want} access to \\\\{svm}\\{name}"}
        state["share_tests"].insert(0, rec)
        state["share_tests"] = state["share_tests"][:30]
        return {"ok": reason is None, "message": rec["message"], **({"error": reason} if reason else {})}

    if action in ("create_qos_policy", "modify_qos_policy"):
        svm, name = p.get("svm") or "svm-prod", (p.get("name") or "").strip()
        if not name:
            return _err("Policy group name is required")
        try:
            max_iops = int(p.get("max_iops")) if p.get("max_iops") not in (None, "") else None
        except (TypeError, ValueError):
            return _err("max_iops must be a number")
        if max_iops is not None and max_iops <= 0:
            return _err("max_iops must be greater than 0")
        q = next((x for x in state["qos_policies"] if x["name"] == name and x["svm"] == svm), None)
        if action == "create_qos_policy":
            if q:
                return _err(f"QoS policy group {name} already exists")
            state["qos_policies"].append({"svm": svm, "name": name, "max_iops": max_iops})
            return {"ok": True, "message": f"QoS policy group {name} created"}
        if not q:
            return _err(f"QoS policy group {name} not found")
        q["max_iops"] = max_iops
        return {"ok": True, "message": f"QoS policy group {name} modified"}

    if action == "assign_qos":
        vol = next((v for v in state["volumes"] if v["name"] == p.get("volume")), None)
        if not vol:
            return _err(f"Volume {p.get('volume')} not found")
        name = p.get("policy") or ""
        if name and not any(x["name"] == name and x["svm"] == vol["svm"] for x in state["qos_policies"]):
            return _err(f"QoS policy group {name} not found on {vol['svm']}")
        if name:
            vol["qos_policy"] = name
        else:
            vol.pop("qos_policy", None)
        return {"ok": True, "message": f"{vol['name']} QoS policy group set to {name or '(none)'}"}

    if action == "set_lif_status":
        lif = next((n for n in state["network_interfaces"] if n["name"] == p.get("name")), None)
        if not lif:
            return _err(f"LIF {p.get('name')} not found")
        if p.get("status") not in ("up", "down"):
            return _err("status must be up or down")
        lif["status"] = p["status"]
        return {"ok": True, "message": f"LIF {lif['name']} is {lif['status']}"}

    return None
