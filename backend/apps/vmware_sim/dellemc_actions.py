"""Unisphere actions for the PowerMax simulator. Every handler validates like the array does, refuses with a message
an administrator would recognise, and only mutates state when it succeeds (the engine saves only on success)."""

from __future__ import annotations

import re
from typing import Any

from . import dellemc_model as m

_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_WWN = re.compile(r"^([0-9a-f]{2}:){7}[0-9a-f]{2}$")
DRAIN_GB_PER_H = 100.0
COMPRESSION_RATIO = 0.6
SRDF_SYNC_OK = ("Synchronized", "Consistent")


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _ok(msg: str, **extra: Any) -> dict:
    return {"ok": True, "message": msg, **extra}


def _num(v: Any, name: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if x != x or x in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be a finite number")
    return x


def _norm_wwn(raw: Any) -> str | None:
    s = str(raw or "").strip().lower().replace("-", ":")
    if re.fullmatch(r"[0-9a-f]{16}", s):
        s = ":".join(s[i:i + 2] for i in range(0, 16, 2))
    return s if _WWN.match(s) else None


def _as_list(v: Any) -> list:
    if v is None or v == "":
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    raise ValueError("expected a list")


def _srdf_for_volume(state: dict, vid: str) -> dict | None:
    return next((g for g in state["srdf"] if any(p["local_volume"] == vid for p in g["pairs"])), None)


def _srdf_for_sg(state: dict, name: str) -> dict | None:
    return next((g for g in state["srdf"] if g.get("storage_group") == name), None)


def _mvs_using(state: dict, key: str, value: str) -> list[str]:
    return [mv["name"] for mv in state["masking_views"] if mv.get(key) == value]


def _next_volume_id(state: dict) -> str:
    used = {int(v["id"], 16) for v in state["volumes"]}
    n = 1
    while n in used or n >= 0xA00 and n <= 0xAFF:
        n += 1
    return f"{n:04X}"


# ── provisioning ────────────────────────────────────────────────────────────

def apply_provisioning(state: dict, action: str, p: dict) -> dict | None:
    if action == "create_storage_group":
        name = (p.get("name") or "").strip()
        slo = p.get("slo") or "Optimized"
        if not _NAME.match(name):
            return _err("Storage group name may use letters, digits, underscores and hyphens (1-64 characters)")
        if m.sg(state, name):
            return _err(f"Storage group {name} already exists")
        if slo not in m.SLOS:
            return _err(f"Unknown service level {slo!r}; choose one of {', '.join(m.SLOS)}")
        parent = p.get("parent") or None
        if parent and not m.sg(state, parent):
            return _err(f"Parent storage group {parent} does not exist")
        state["storage_groups"].append({"name": name, "array": m.ARRAY_ID, "volumes": [], "slo": slo, "compression": bool(p.get("compression")),
                                        "host_io_limit": None, "parent": parent})
        return _ok(f"Storage group {name} created with service level {slo}")

    if action == "delete_storage_group":
        s = m.sg(state, p.get("name") or "")
        if not s:
            return _err(f"Storage group {p.get('name')} not found")
        mvs = _mvs_using(state, "storage_group", s["name"])
        if mvs:
            return _err(f"Storage group {s['name']} is in masking view {mvs[0]} — delete the masking view first")
        if any(c.get("parent") == s["name"] for c in state["storage_groups"]):
            return _err(f"Storage group {s['name']} is a parent of other storage groups")
        if any(sn["storage_group"] == s["name"] for sn in state["snapshots"]):
            return _err(f"Storage group {s['name']} still has SnapVX snapshots — terminate them first")
        if _srdf_for_sg(state, s["name"]):
            return _err(f"Storage group {s['name']} is SRDF protected")
        state["storage_groups"].remove(s)
        return _ok(f"Storage group {s['name']} deleted (its volumes were kept)")

    if action == "modify_storage_group":
        s = m.sg(state, p.get("name") or "")
        if not s:
            return _err(f"Storage group {p.get('name')} not found")
        if p.get("slo") is not None:
            if p["slo"] not in m.SLOS:
                return _err(f"Unknown service level {p['slo']!r}; choose one of {', '.join(m.SLOS)}")
            s["slo"] = p["slo"]
        if p.get("compression") is not None:
            want = bool(p["compression"])
            if want != s["compression"]:
                vols = m.sg_volumes(state, s["name"])
                if want:
                    for v in vols:
                        v["allocated_gb"] = round(v["allocated_gb"] * COMPRESSION_RATIO, 2)
                else:
                    extra = sum(v["allocated_gb"] / COMPRESSION_RATIO - v["allocated_gb"] for v in vols)
                    if extra > m.srp_stats(state)["free_gb"]:
                        return _err(f"Disabling compression needs {round(extra)} GB more than {m.SRP} has free")
                    for v in vols:
                        v["allocated_gb"] = round(min(v["size_gb"], v["allocated_gb"] / COMPRESSION_RATIO), 2)
                s["compression"] = want
        return _ok(f"Storage group {s['name']} updated")

    if action == "set_host_io_limit":
        s = m.sg(state, p.get("storage_group") or "")
        if not s:
            return _err(f"Storage group {p.get('storage_group')} not found")
        iops = _num(p.get("iops"), "IOPS limit")
        if iops <= 0:
            return _err("The host I/O limit must be greater than 0 IOPS (use Clear to remove it)")
        s["host_io_limit"] = int(iops)
        return _ok(f"Host I/O limit of {s['name']} set to {int(iops)} IOPS")

    if action == "clear_host_io_limit":
        s = m.sg(state, p.get("storage_group") or "")
        if not s:
            return _err(f"Storage group {p.get('storage_group')} not found")
        s["host_io_limit"] = None
        return _ok(f"Host I/O limit of {s['name']} removed")

    if action in ("map_volume", "add_volumes_to_sg"):
        sg_name = p.get("storage_group") or ""
        ids = _as_list(p.get("volume_ids")) or _as_list(p.get("volume_id"))
        s = m.sg(state, sg_name)
        if not s:
            return _err(f"Storage group {sg_name or '(none)'} not found")
        if not ids:
            return _err("Select at least one volume")
        for vid in ids:
            v = m.volume(state, vid)
            if not v:
                return _err(f"Volume {vid} not found")
            if vid in s["volumes"]:
                return _err(f"Volume {vid} is already in storage group {sg_name}")
        for vid in ids:
            s["volumes"].append(vid)
            v = m.volume(state, vid)
            v["storage_group"] = v["storage_group"] or sg_name
        mvs = _mvs_using(state, "storage_group", sg_name)
        tail = f"; hosts of {', '.join(mvs)} must rescan to see it" if mvs else ""
        return _ok(f"Added {', '.join(ids)} to {sg_name}{tail}")

    if action == "remove_volumes_from_sg":
        s = m.sg(state, p.get("storage_group") or "")
        ids = _as_list(p.get("volume_ids")) or _as_list(p.get("volume_id"))
        if not s:
            return _err(f"Storage group {p.get('storage_group')} not found")
        for vid in ids:
            if vid not in s["volumes"]:
                return _err(f"Volume {vid} is not in storage group {s['name']}")
            if _srdf_for_volume(state, vid) and s.get("name") == (_srdf_for_volume(state, vid) or {}).get("storage_group"):
                return _err(f"Volume {vid} is an SRDF pair member — remove it from the SRDF group first")
        for vid in ids:
            s["volumes"].remove(vid)
            v = m.volume(state, vid)
            v["storage_group"] = next((g["name"] for g in state["storage_groups"] if vid in g["volumes"]), None)
        return _ok(f"Removed {', '.join(ids)} from {s['name']}")

    if action == "create_volume":
        size = _num(p.get("size_gb"), "size")
        count = int(_num(p.get("count") or 1, "count"))
        if size <= 0 or size > 16384:
            return _err("Volume size must be between 1 GB and 16384 GB")
        if not 1 <= count <= 64:
            return _err("Create between 1 and 64 volumes at a time")
        sg_name = p.get("storage_group") or None
        if sg_name and not m.sg(state, sg_name):
            return _err(f"Storage group {sg_name} not found")
        st = m.srp_stats(state)
        limit = st["usable_gb"] * st["subscription_limit_pct"] / 100
        if st["subscribed_gb"] + size * count > limit:
            return _err(f"{m.SRP} subscription limit exceeded: {round(st['subscribed_gb'] + size * count)} GB would be subscribed against a limit of "
                        f"{round(limit)} GB ({st['subscription_limit_pct']}% of {round(st['usable_gb'])} GB usable)")
        made = []
        for _ in range(count):
            vid = _next_volume_id(state)
            state["volumes"].append({"id": vid, "size_gb": size, "allocated_gb": 0, "storage_group": sg_name,
                                     "status": "Ready", "emulation": "FBA"})
            if sg_name:
                m.sg(state, sg_name)["volumes"].append(vid)
            made.append(vid)
        return _ok(f"Created {', '.join(made)} ({size:g} GB thin{', in ' + sg_name if sg_name else ''})", volume_id=made[0], volume_ids=made)

    if action == "delete_volume":
        v = m.volume(state, p.get("volume_id") or "")
        if not v:
            return _err(f"Volume {p.get('volume_id')} not found")
        groups = [g["name"] for g in state["storage_groups"] if v["id"] in g["volumes"]]
        if groups:
            return _err(f"Volume {v['id']} is in storage group {groups[0]} — remove it from the group first")
        if _srdf_for_volume(state, v["id"]):
            return _err(f"Volume {v['id']} is an SRDF pair member")
        state["volumes"].remove(v)
        return _ok(f"Volume {v['id']} deleted; {v['allocated_gb']:g} GB returned to {m.SRP}")

    if action == "expand_volume":
        v = m.volume(state, p.get("volume_id") or "")
        if not v:
            return _err(f"Volume {p.get('volume_id')} not found")
        new = _num(p.get("size_gb"), "size")
        if new <= v["size_gb"]:
            return _err("New size must be larger than the current size (volumes cannot be shrunk)")
        if new > 16384:
            return _err("Volume size cannot exceed 16384 GB")
        st = m.srp_stats(state)
        limit = st["usable_gb"] * st["subscription_limit_pct"] / 100
        pair_group = _srdf_for_volume(state, v["id"])
        extra = new - v["size_gb"]
        if st["subscribed_gb"] + extra > limit:
            return _err(f"{m.SRP} subscription limit exceeded by this expansion")
        if pair_group:
            if pair_group["link"] != "online":
                return _err(f"Volume {v['id']} is SRDF protected and the link of {pair_group['name']} is {pair_group['link']} — both sides must be expanded together")
            if pair_group["state"] not in SRDF_SYNC_OK:
                return _err(f"SRDF group {pair_group['name']} is {pair_group['state']}: expansion needs it Synchronized or Consistent")
            for pr in pair_group["pairs"]:
                if pr["local_volume"] == v["id"]:
                    rv = next((x for x in state["remote"]["volumes"] if x["id"] == pr["remote_volume"]), None)
                    if rv:
                        rv["size_gb"] = new
        v["size_gb"] = new
        return _ok(f"Volume {v['id']} expanded to {new:g} GB" + (" (and its SRDF remote)" if pair_group else ""))

    # ── hosts / initiators ──
    if action in ("create_host", "add_host"):
        name = (p.get("name") or "").strip()
        inits = [_norm_wwn(x) for x in (_as_list(p.get("initiators")) or [p.get("initiator")])]
        if not _NAME.match(name):
            return _err("Host name may use letters, digits, underscores and hyphens (1-64 characters)")
        if m.host(state, name):
            return _err(f"Host {name} already exists")
        if not inits or None in inits:
            return _err("Each initiator must be a WWPN such as 10:00:00:00:c9:aa:bb:01")
        for w in inits:
            owner = next((h["name"] for h in state["hosts"] if w in h["initiators"]), None)
            if owner:
                return _err(f"Initiator {w} already belongs to host {owner}")
        state["hosts"].append({"name": name, "initiators": inits, "host_type": p.get("host_type") or "Linux"})
        return _ok(f"Host {name} registered with {len(inits)} initiator(s)")

    if action in ("add_initiator", "remove_initiator"):
        h = m.host(state, p.get("host") or "")
        w = _norm_wwn(p.get("initiator"))
        if not h:
            return _err(f"Host {p.get('host')} not found")
        if not w:
            return _err("The initiator must be a WWPN such as 10:00:00:00:c9:aa:bb:01")
        if action == "add_initiator":
            owner = next((x["name"] for x in state["hosts"] if w in x["initiators"]), None)
            if owner:
                return _err(f"Initiator {w} already belongs to host {owner}")
            h["initiators"].append(w)
            return _ok(f"Initiator {w} added to {h['name']}")
        if w not in h["initiators"]:
            return _err(f"{w} is not an initiator of {h['name']}")
        if len(h["initiators"]) == 1 and _mvs_using(state, "host", h["name"]):
            return _err(f"{w} is the last initiator of {h['name']}, which is in masking view {_mvs_using(state, 'host', h['name'])[0]}")
        h["initiators"].remove(w)
        return _ok(f"Initiator {w} removed from {h['name']}")

    if action == "delete_host":
        h = m.host(state, p.get("name") or "")
        if not h:
            return _err(f"Host {p.get('name')} not found")
        if _mvs_using(state, "host", h["name"]):
            return _err(f"Host {h['name']} is in masking view {_mvs_using(state, 'host', h['name'])[0]}")
        state["hosts"].remove(h)
        return _ok(f"Host {h['name']} deleted")

    # ── port groups / ports / zoning ──
    if action == "create_port_group":
        name = (p.get("name") or "").strip()
        ports = _as_list(p.get("ports"))
        if not _NAME.match(name):
            return _err("Port group name may use letters, digits, underscores and hyphens (1-64 characters)")
        if m.find(state["port_groups"], "name", name):
            return _err(f"Port group {name} already exists")
        if not ports:
            return _err("A port group needs at least one front-end port")
        for port in ports:
            if not m.find(state["ports"], "id", port):
                return _err(f"Port {port} does not exist")
        if len(set(ports)) != len(ports):
            return _err("A port can appear only once in a port group")
        state["port_groups"].append({"name": name, "ports": ports})
        return _ok(f"Port group {name} created with {len(ports)} port(s)")

    if action in ("add_port", "remove_port"):
        pg = m.find(state["port_groups"], "name", p.get("port_group") or "")
        port = p.get("port") or ""
        if not pg:
            return _err(f"Port group {p.get('port_group')} not found")
        if action == "add_port":
            if not m.find(state["ports"], "id", port):
                return _err(f"Port {port} does not exist")
            if port in pg["ports"]:
                return _err(f"{port} is already in {pg['name']}")
            pg["ports"].append(port)
            return _ok(f"Port {port} added to {pg['name']}")
        if port not in pg["ports"]:
            return _err(f"{port} is not in {pg['name']}")
        if len(pg["ports"]) == 1 and _mvs_using(state, "port_group", pg["name"]):
            return _err(f"{port} is the last port of {pg['name']}, which is in masking view {_mvs_using(state, 'port_group', pg['name'])[0]}")
        pg["ports"].remove(port)
        return _ok(f"Port {port} removed from {pg['name']}")

    if action == "delete_port_group":
        pg = m.find(state["port_groups"], "name", p.get("name") or "")
        if not pg:
            return _err(f"Port group {p.get('name')} not found")
        if _mvs_using(state, "port_group", pg["name"]):
            return _err(f"Port group {pg['name']} is in masking view {_mvs_using(state, 'port_group', pg['name'])[0]}")
        state["port_groups"].remove(pg)
        return _ok(f"Port group {pg['name']} deleted")

    if action == "set_port_status":
        port = m.find(state["ports"], "id", p.get("port") or "")
        status = p.get("status")
        if not port:
            return _err(f"Port {p.get('port')} does not exist")
        if status not in ("online", "offline"):
            return _err("Status must be online or offline")
        port["status"] = status
        return _ok(f"Port {port['id']} is {status}")

    if action == "create_zone":
        w = _norm_wwn(p.get("initiator"))
        port = p.get("port") or ""
        if not w:
            return _err("The initiator must be a WWPN such as 10:00:00:00:c9:aa:bb:01")
        if not m.find(state["ports"], "id", port):
            return _err(f"Port {port} does not exist")
        if any(z["initiator"] == w and z["port"] == port for z in state["zones"]):
            return _err(f"A zone between {w} and {port} already exists")
        name = (p.get("name") or f"z_{w[-5:].replace(':', '')}_{port.replace('FA-', '').replace(':', '')}").strip()
        if not _NAME.match(name) or m.find(state["zones"], "name", name):
            return _err("Zone name is invalid or already used")
        state["zones"].append({"name": name, "initiator": w, "port": port, "active": True})
        return _ok(f"Zone {name} created and activated")

    if action in ("delete_zone", "set_zone_active"):
        z = m.find(state["zones"], "name", p.get("name") or "")
        if not z:
            return _err(f"Zone {p.get('name')} not found")
        if action == "delete_zone":
            state["zones"].remove(z)
            return _ok(f"Zone {z['name']} deleted")
        z["active"] = bool(p.get("active"))
        return _ok(f"Zone {z['name']} {'activated' if z['active'] else 'deactivated'}")

    # ── masking views ──
    if action == "create_masking_view":
        name = (p.get("name") or "").strip()
        sg_name, host_name, pg_name = p.get("storage_group") or "", p.get("host") or "", p.get("port_group") or ""
        if not _NAME.match(name):
            return _err("Masking view name may use letters, digits, underscores and hyphens (1-64 characters)")
        if m.find(state["masking_views"], "name", name):
            return _err(f"Masking view {name} already exists")
        if not m.sg(state, sg_name):
            return _err(f"Storage group {sg_name or '(none)'} not found")
        if not m.host(state, host_name):
            return _err(f"Host {host_name or '(none)'} not found")
        if not m.find(state["port_groups"], "name", pg_name):
            return _err(f"Port group {pg_name or '(none)'} not found")
        if any(x["storage_group"] == sg_name and x["host"] == host_name and x["port_group"] == pg_name for x in state["masking_views"]):
            return _err("A masking view with that storage group, host and port group already exists")
        state["masking_views"].append({"name": name, "storage_group": sg_name, "host": host_name, "port_group": pg_name})
        return _ok(f"Masking view {name} created")

    if action == "delete_masking_view":
        mv = m.find(state["masking_views"], "name", p.get("name") or "")
        if not mv:
            return _err(f"Masking view {p.get('name')} not found")
        state["masking_views"].remove(mv)
        return _ok(f"Masking view {mv['name']} deleted — {mv['host']} no longer sees the LUNs of {mv['storage_group']}")

    return None


# ── SnapVX ──────────────────────────────────────────────────────────────────

def _snap(state: dict, sg_name: str, name: str, gen: Any) -> dict | None:
    try:
        g = int(gen if gen not in (None, "") else 0)
    except (TypeError, ValueError):
        return None
    return next((s for s in state["snapshots"] if s["storage_group"] == sg_name and s["name"] == name and s["generation"] == g), None)


def apply_snapvx(state: dict, action: str, p: dict) -> dict | None:
    if action == "create_snapshot":
        sg_name = p.get("storage_group") or ""
        if not sg_name and p.get("volume_id"):
            v = m.volume(state, p["volume_id"])
            sg_name = (v or {}).get("storage_group") or ""
        s = m.sg(state, sg_name)
        name = (p.get("name") or "").strip()
        if not s:
            return _err(f"Storage group {sg_name or '(none)'} not found")
        if not _NAME.match(name):
            return _err("Snapshot name may use letters, digits, underscores and hyphens (1-64 characters)")
        vols = m.sg_volumes(state, sg_name)
        if not vols:
            return _err(f"Storage group {sg_name} has no volumes to snapshot")
        ttl = p.get("ttl_hours")
        ttl_h = int(_num(ttl, "ttl")) if ttl not in (None, "") else None
        if ttl_h is not None and ttl_h <= 0:
            return _err("A snapshot lifetime must be a positive number of hours")
        for snap in state["snapshots"]:
            if snap["storage_group"] == sg_name and snap["name"] == name:
                snap["generation"] += 1
        alloc = max(1.0, round(sum(v["allocated_gb"] for v in vols) * 0.05, 1))
        if alloc > m.srp_stats(state)["free_gb"]:
            for snap in state["snapshots"]:
                if snap["storage_group"] == sg_name and snap["name"] == name:
                    snap["generation"] -= 1
            return _err(f"{m.SRP} has no room for the snapshot delta")
        state["snapshots"].insert(0, {"name": name, "storage_group": sg_name, "generation": 0, "created": m.now(), "created_h": state["clock_h"],
                                      "allocated_gb": alloc, "links": [], "restored": False,
                                      "expires_h": state["clock_h"] + ttl_h if ttl_h else None})
        return _ok(f"Snapshot {name} generation 0 created for {sg_name}")

    if action in ("link_snapshot", "unlink_snapshot", "restore_snapshot", "terminate_restore", "terminate_snapshot"):
        sg_name = p.get("storage_group") or ""
        snap = _snap(state, sg_name, p.get("name") or "", p.get("generation"))
        if not snap:
            return _err(f"Snapshot {p.get('name')} generation {p.get('generation', 0)} not found on {sg_name or '(none)'}")
        label = f"{snap['name']} gen {snap['generation']}"
        if action == "link_snapshot":
            target = m.sg(state, p.get("target_sg") or "")
            if not target:
                return _err(f"Target storage group {p.get('target_sg')} not found")
            if target["name"] == sg_name:
                return _err("A snapshot cannot be linked to its own source storage group")
            if any(l["target_sg"] == target["name"] for s2 in state["snapshots"] for l in s2["links"]):
                return _err(f"{target['name']} is already the target of a linked snapshot")
            src, dst = sorted(v["size_gb"] for v in m.sg_volumes(state, sg_name)), sorted(v["size_gb"] for v in m.sg_volumes(state, target["name"]))
            if len(src) != len(dst):
                return _err(f"Target storage group {target['name']} has {len(dst)} volume(s) but the source has {len(src)}: they must match")
            if src != dst:
                return _err(f"Target volume sizes {dst} do not match the source volume sizes {src}")
            copy_mode = bool(p.get("copy"))
            if copy_mode:
                need = sum(v["allocated_gb"] for v in m.sg_volumes(state, sg_name))
                if need > m.srp_stats(state)["free_gb"]:
                    return _err(f"A full copy needs {round(need)} GB but {m.SRP} has only {round(m.srp_stats(state)['free_gb'])} GB free")
                for v in m.sg_volumes(state, target["name"]):
                    v["allocated_gb"] = min(v["size_gb"], round(v["allocated_gb"] + need / max(1, len(dst)), 2))
            snap["links"].append({"target_sg": target["name"], "mode": "Copy" if copy_mode else "NoCopy", "linked_h": state["clock_h"]})
            return _ok(f"{label} linked to {target['name']} ({'copy' if copy_mode else 'no-copy'})")
        if action == "unlink_snapshot":
            link = next((l for l in snap["links"] if l["target_sg"] == (p.get("target_sg") or "")), None)
            if not link:
                return _err(f"{label} is not linked to {p.get('target_sg')}")
            snap["links"].remove(link)
            return _ok(f"{label} unlinked from {link['target_sg']}")
        if action == "restore_snapshot":
            if snap["links"]:
                return _err(f"{label} still has linked targets ({snap['links'][0]['target_sg']}) — unlink them before restoring")
            if any(s2.get("restored") for s2 in state["snapshots"] if s2["storage_group"] == sg_name):
                return _err(f"A restore session is already active on {sg_name} — terminate it first")
            snap["restored"] = True
            vols = m.sg_volumes(state, sg_name)
            corrupted_h = state.get("corrupted", {}).get(sg_name)
            if corrupted_h is not None and snap.get("created_h", 0) >= corrupted_h:
                return _ok(f"{label} restored, but it was taken after the corruption — the data is still bad", still_corrupt=True)
            state.get("corrupted", {}).pop(sg_name, None)
            for v in vols:
                v.pop("data_state", None)
            return _ok(f"{label} restored to {sg_name} — terminate the restore session once the data is verified")
        if action == "terminate_restore":
            if not snap["restored"]:
                return _err(f"{label} has no active restore session")
            snap["restored"] = False
            return _ok(f"Restore session of {label} terminated")
        if snap["links"]:
            return _err(f"{label} has linked targets ({snap['links'][0]['target_sg']}) — unlink them first")
        if snap["restored"]:
            return _err(f"{label} has an active restore session — terminate it first")
        state["snapshots"].remove(snap)
        return _ok(f"{label} terminated; {snap['allocated_gb']:g} GB returned to {m.SRP}")

    return None


# ── SRDF ────────────────────────────────────────────────────────────────────

def _group(state: dict, name: Any) -> dict | None:
    return m.find(state["srdf"], "name", name or "")


def _set_remote_write(state: dict, group: dict, enabled: bool) -> None:
    for pr in group["pairs"]:
        rv = next((x for x in state["remote"]["volumes"] if x["id"] == pr["remote_volume"]), None)
        if rv:
            rv["write_enabled"] = enabled


def apply_srdf(state: dict, action: str, p: dict) -> dict | None:
    alias = {"failover_srdf": "srdf_failover"}
    action = alias.get(action, action)
    if action == "srdf_set_mode":
        g = _group(state, p.get("name"))
        if not g:
            return _err(f"SRDF group {p.get('name')} not found")
        if p.get("mode") not in ("Synchronous", "Asynchronous"):
            return _err("Mode must be Synchronous or Asynchronous")
        g["mode"] = p["mode"]
        if g["state"] in SRDF_SYNC_OK:
            g["state"] = "Synchronized" if g["mode"] == "Synchronous" else "Consistent"
        return _ok(f"{g['name']} is now {g['mode']}")

    if action in ("srdf_suspend", "srdf_resume", "srdf_split", "srdf_establish", "srdf_failover", "srdf_failback"):
        g = _group(state, p.get("name"))
        if not g:
            return _err(f"SRDF group {p.get('name')} not found")
        res = _srdf_transition(state, g, action)
        if res.get("ok"):
            rv_ids = [pr["remote_volume"] for pr in g["pairs"]]
            writable = all(x["write_enabled"] for x in state["remote"]["volumes"] if x["id"] in rv_ids)
            state.setdefault("srdf_log", []).append({"name": g["name"], "op": action.replace("srdf_", ""), "clock_h": state["clock_h"],
                                                     "state": g["state"], "r2_writable": writable})
        return res
    return _srdf_other(state, action, p)


def _srdf_transition(state: dict, g: dict, action: str) -> dict:
    s, link = g["state"], g["link"]
    good = "Synchronized" if g["mode"] == "Synchronous" else "Consistent"
    if action == "srdf_suspend":
        if s not in SRDF_SYNC_OK + ("SyncInProg",):
            return _err(f"{g['name']} is {s}; only an active group can be suspended")
        g["state"] = "Suspended"
        return _ok(f"{g['name']} suspended — changes on R1 now accumulate as invalid tracks")
    if action == "srdf_resume":
        if link != "online":
            return _err(f"The RDF link of {g['name']} is {link}; restore the link before resuming")
        if s != "Suspended":
            return _err(f"{g['name']} is {s}; resume applies to a suspended group" + (" (use establish after a split)" if s == "Split" else ""))
        owed = sum(pr["invalids_gb"] for pr in g["pairs"])
        g["state"] = "SyncInProg" if owed > 0 else good
        return _ok(f"{g['name']} resumed" + (f": {owed:g} GB to synchronize" if owed else ""))
    if action == "srdf_split":
        if s not in SRDF_SYNC_OK + ("SyncInProg", "Suspended"):
            return _err(f"{g['name']} is {s}; it cannot be split")
        g["state"] = "Split"
        _set_remote_write(state, g, True)
        return _ok(f"{g['name']} split — R2 is write enabled for independent use")
    if action == "srdf_establish":
        if link != "online":
            return _err(f"The RDF link of {g['name']} is {link}")
        if s != "Split":
            return _err(f"{g['name']} is {s}; establish applies to a split group")
        _set_remote_write(state, g, False)
        for pr in g["pairs"]:
            pr["invalids_gb"] = max(pr["invalids_gb"], 1.0)
        g["state"] = "SyncInProg"
        return _ok(f"{g['name']} re-established — R2 is being overwritten from R1")
    if action == "srdf_failover":
        if s == "Failed Over":
            return _err(f"{g['name']} is already failed over")
        g["state"] = "Failed Over"
        _set_remote_write(state, g, True)
        return _ok(f"{g['name']} failed over — R2 is write enabled and R1 is write disabled")
    if link != "online":
        return _err(f"The RDF link of {g['name']} is {link}; restore it before failing back")
    if s != "Failed Over":
        return _err(f"{g['name']} is {s}; failback applies to a failed-over group")
    _set_remote_write(state, g, False)
    g["state"] = "SyncInProg"
    for pr in g["pairs"]:
        pr["invalids_gb"] = max(pr["invalids_gb"], 1.0)
    return _ok(f"{g['name']} failed back — R2 changes are being synchronized to R1")


def _srdf_other(state: dict, action: str, p: dict) -> dict | None:
    if action == "srdf_link":
        g = _group(state, p.get("name"))
        if not g:
            return _err(f"SRDF group {p.get('name')} not found")
        if p.get("status") not in ("online", "offline"):
            return _err("Link status must be online or offline")
        g["link"] = p["status"]
        if p["status"] == "offline" and g["state"] in SRDF_SYNC_OK + ("SyncInProg",):
            g["state"] = "Partitioned"
        if p["status"] == "online" and g["state"] == "Partitioned":
            g["state"] = "Suspended"
        return _ok(f"Simulator: RDF link of {g['name']} is {p['status']}")
    return None


# ── simulator controls / security ───────────────────────────────────────────

def apply_controls(state: dict, action: str, p: dict) -> dict | None:
    if action == "advance_time":
        hours = int(_num(p.get("hours"), "hours"))
        if not 1 <= hours <= 720:
            return _err("Advance between 1 and 720 hours at a time")
        state["clock_h"] += hours
        from . import dellemc_platforms as pf
        pf.ensure(state)
        pf.vx_tick(state, hours)
        pf.ps_tick(state, hours)
        pf.dd_tick(state, hours)
        drained = 0.0
        for g in state["srdf"]:
            if g["link"] == "online" and g["state"] == "SyncInProg":
                budget = DRAIN_GB_PER_H * hours
                for pr in g["pairs"]:
                    take = min(pr["invalids_gb"], budget)
                    pr["invalids_gb"] = round(pr["invalids_gb"] - take, 3)
                    budget -= take
                    drained += take
                if all(pr["invalids_gb"] <= 0 for pr in g["pairs"]):
                    g["state"] = "Synchronized" if g["mode"] == "Synchronous" else "Consistent"
        expired = [s for s in state["snapshots"] if s.get("expires_h") is not None and s["expires_h"] <= state["clock_h"] and not s["links"] and not s["restored"]]
        for s in expired:
            state["snapshots"].remove(s)
        return _ok(f"Simulator: {hours} h passed; {drained:g} GB synchronized, {len(expired)} snapshot(s) expired")

    if action == "simulate_write":
        s = m.sg(state, p.get("storage_group") or "")
        gb = _num(p.get("gb"), "gb")
        if not s:
            return _err(f"Storage group {p.get('storage_group')} not found")
        if gb <= 0:
            return _err("Enter a positive number of GB")
        vols = [v for v in m.sg_volumes(state, s["name"]) if m.volume_writable(state, v["id"])]
        if not vols:
            return _err(f"Write failed: no volume of {s['name']} is write enabled")
        room = sum(v["size_gb"] - v["allocated_gb"] for v in vols)
        if gb > room:
            return _err(f"Write failed: the volumes of {s['name']} have only {round(room, 1)} GB of unwritten space")
        if gb > m.srp_stats(state)["free_gb"]:
            return _err(f"Write failed: {m.SRP} is full — only {round(m.srp_stats(state)['free_gb'], 1)} GB free")
        state.setdefault("write_tests", []).insert(0, {"storage_group": s["name"], "gb": gb, "ok": True, "clock_h": state["clock_h"]})
        remaining = gb
        for v in vols:
            take = min(remaining, v["size_gb"] - v["allocated_gb"])
            v["allocated_gb"] = round(v["allocated_gb"] + take, 3)
            remaining -= take
            g = _srdf_for_volume(state, v["id"])
            if g and g["state"] not in SRDF_SYNC_OK:
                for pr in g["pairs"]:
                    if pr["local_volume"] == v["id"]:
                        pr["invalids_gb"] = round(pr["invalids_gb"] + take, 3)
            if remaining <= 0:
                break
        return _ok(f"Simulator: {gb:g} GB written to {s['name']}")

    if action == "rescan_host":
        h = m.host(state, p.get("host") or "")
        if not h:
            return _err(f"Host {p.get('host')} not found")
        seen = [x["volume"] for x in m.host_view(state, h["name"])["luns"]]
        state.setdefault("host_scans", {})[h["name"]] = seen
        return _ok(f"Simulator: {h['name']} rescanned its SCSI bus and found {len(seen)} LUN(s)")

    if action == "set_subscription_limit":
        pct = _num(p.get("pct"), "limit")
        if not 100 <= pct <= 300:
            return _err("The subscription limit must be between 100% and 300%")
        m.array(state)["subscription_limit_pct"] = int(pct)
        return _ok(f"{m.SRP} subscription limit set to {int(pct)}%")

    if action == "inject_corruption":
        s = m.sg(state, p.get("storage_group") or "")
        if not s:
            return _err(f"Storage group {p.get('storage_group')} not found")
        state.setdefault("corrupted", {})[s["name"]] = state["clock_h"]
        for v in m.sg_volumes(state, s["name"]):
            v["data_state"] = "corrupted"
        state["clock_h"] += 1
        return _ok(f"Simulator: the data on {s['name']} is now corrupted")
    return None


def apply_security(state: dict, action: str, p: dict) -> dict | None:
    if action not in ("create_user", "modify_user", "lock_user", "unlock_user", "delete_user", "switch_user"):
        return None
    me = state["session"].get("user")
    u = m.find(state["users"], "name", (p.get("name") or "").strip())
    if action == "create_user":
        name = (p.get("name") or "").strip()
        if not _NAME.match(name):
            return _err("User name may use letters, digits, underscores and hyphens (1-64 characters)")
        if u:
            return _err(f"User {name} already exists")
        if p.get("role") not in m.ROLES:
            return _err(f"Role must be one of {', '.join(m.ROLES)}")
        state["users"].append({"name": name, "role": p["role"], "locked": False})
        return _ok(f"User {name} created with role {p['role']}")
    if not u:
        return _err(f"User {p.get('name')} not found")
    if action == "modify_user":
        if p.get("role") not in m.ROLES:
            return _err(f"Role must be one of {', '.join(m.ROLES)}")
        if u["role"] == "Admin" and p["role"] != "Admin" and sum(1 for x in state["users"] if x["role"] == "Admin" and not x["locked"]) <= 1:
            return _err("Cannot demote the last active Admin")
        u["role"] = p["role"]
        return _ok(f"{u['name']} is now {u['role']}")
    if action in ("lock_user", "delete_user") and u["name"] == me:
        return _err(f"You cannot {'lock' if action == 'lock_user' else 'delete'} the account you are signed in with")
    if action == "lock_user":
        u["locked"] = True
        return _ok(f"User {u['name']} locked")
    if action == "unlock_user":
        u["locked"] = False
        return _ok(f"User {u['name']} unlocked")
    if action == "delete_user":
        state["users"].remove(u)
        return _ok(f"User {u['name']} deleted")
    if u["locked"]:
        return _err(f"User {u['name']} is locked")
    state["session"].update(user=u["name"], role=u["role"])
    return _ok(f"Simulator: now signed in as {u['name']} ({u['role']})")


READ_ONLY_ACTIONS = {"login", "switch_user"}
SECURITY_ACTIONS = {"create_user", "modify_user", "lock_user", "unlock_user", "delete_user"}
ADMIN_ONLY = SECURITY_ACTIONS | {"set_port_status", "srdf_link", "set_subscription_limit", "idrac_power", "dd_filesys_restart", "dd_filesys_disable", "dd_filesys_enable", "idrac_fail_component", "vx_lcm_start", "dd_enable_lock"}


def authorize(state: dict, action: str) -> str | None:
    role = state["session"].get("role") or "Admin"
    if action in READ_ONLY_ACTIONS:
        return None
    if role == "Admin":
        return None
    if role == "Monitor":
        return f"Role Monitor is read-only and cannot run {action.replace('_', ' ')}"
    if role == "SecurityAdmin":
        return None if action in SECURITY_ACTIONS else f"Role SecurityAdmin manages users only and cannot run {action.replace('_', ' ')}"
    if action in ADMIN_ONLY:
        return f"Role StorageAdmin cannot run {action.replace('_', ' ')}"
    return None
