"""Hands-on rack work: install or remove a server, remove or fit a part, add or remove a cable -- and the CMDB view.

Every change is written to the CMDB history. In graded labs only hardware the learner installed can be taken apart:
the seeded servers are what the grader reads, and their faults have their own replace / repair actions.
"""
from __future__ import annotations

import re

RACK_UNITS = 42

ACTIONS = ("install_server", "remove_server", "remove_part", "install_part", "add_cable", "remove_cable")

# part kind -> (hardware list, id key, needs the server powered off, health class)
PARTS = {
    "dimm": ("dimms", "slot", True, "dimm"),
    "pcie": ("pcie", "slot", True, "pcie"),
    "nic": ("nics", "id", True, "nic"),
    "gpu": ("gpus", "id", True, "gpu"),
    "disk": ("storage", "id", False, "disk"),
    "psu": ("psus", "id", False, "power"),
    "fan": ("fans", "id", False, "fan"),
}
CABLE_TYPES = ("DAC", "fiber", "RJ45")
_HOSTNAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$")


def _refuse(message: str) -> dict:
    return {"ok": False, "error": message}


def _log(state: dict, srv: dict, action: str, detail: str) -> None:
    from . import datacenter_engine as eng
    user = (state.get("session") or {}).get("user") or "tech"
    state.setdefault("cmdb_changes", []).insert(0, {
        "time": eng._now_iso(), "asset_id": srv.get("id"), "hostname": srv.get("hostname"),
        "action": action, "detail": detail, "by": user,
    })
    del state["cmdb_changes"][200:]
    eng._event(state, f"CMDB: {srv.get('hostname')} {detail}", "info")


def _height(item: dict) -> int:
    return max(1, int(item.get("u_height") or 1))


def occupied_units(state: dict, rack_id: str) -> set:
    switches = (state.get("network") or {}).get("switches") or []
    used: set = set()
    for item in [*state.get("servers", []), *switches]:
        if item.get("rack") == rack_id and item.get("u_slot"):
            used.update(range(int(item["u_slot"]), int(item["u_slot"]) + _height(item)))
    return used


def _graded(state: dict) -> bool:
    return bool(state.get("graded") or state.get("support_graded"))


def _protected(state: dict, srv: dict) -> str | None:
    if srv.get("field_installed"):
        return None
    if _graded(state):
        return ("This server is part of the graded ticket. Use the replace and repair actions on it; "
                "only hardware you installed yourself can be taken apart.")
    return None


def _install_server(state: dict, payload: dict) -> dict:
    from . import datacenter_engine as eng
    rack_id = str(payload.get("rack_id") or "")
    if rack_id not in {r.get("id") for r in state.get("racks") or []}:
        return _refuse(f"Rack {rack_id or '?'} not found")
    try:
        u_slot = int(payload.get("u_slot"))
    except (TypeError, ValueError):
        return _refuse("Choose a rack unit between 1 and 42")
    hostname = str(payload.get("hostname") or "").strip().lower()
    if not _HOSTNAME.match(hostname):
        return _refuse("Hostname: lower-case letters, digits and hyphens")
    if any(s.get("hostname") == hostname for s in state.get("servers", [])):
        return _refuse(f"{hostname} is already in the CMDB")
    if not 1 <= u_slot <= RACK_UNITS:
        return _refuse("Choose a rack unit between 1 and 42")
    if u_slot in occupied_units(state, rack_id):
        return _refuse(f"{rack_id} U{u_slot} is already occupied")
    asset_id = f"srv-{rack_id.lower()}-u{u_slot}"
    if any(s.get("id") == asset_id for s in state.get("servers", [])):
        return _refuse(f"{rack_id} U{u_slot} is already occupied")
    srv = eng._server(asset_id, rack_id, u_slot, hostname, power_state="off")
    srv["field_installed"] = True
    for cable in srv["hardware"].get("cables") or []:
        cable["status"] = "unseated"  # a freshly racked server still has to be patched
    state["servers"].append(srv)
    state["retired_assets"] = [a for a in state.get("retired_assets") or [] if a.get("hostname") != hostname]
    _log(state, srv, "install_server", f"racked in {rack_id} U{u_slot}")
    return {"ok": True, "message": f"{hostname} racked in {rack_id} U{u_slot}. Patch its cables, then power it on.",
            "asset": srv}


def _remove_server(state: dict, srv: dict) -> dict:
    if (state.get("broken") or {}).get("server") == srv["id"]:
        return _refuse("This server has the open fault. Repair it before decommissioning anything.")
    if srv.get("power_state") != "off":
        return _refuse("Power the server off before removing it from the rack")
    if any(c.get("status") == "seated" for c in (srv.get("hardware") or {}).get("cables") or []):
        return _refuse("Unplug every network and storage cable first")
    state["servers"] = [s for s in state["servers"] if s is not srv]
    state.setdefault("retired_assets", []).insert(0, {
        "asset_id": srv["id"], "hostname": srv.get("hostname"), "serial": srv.get("service_tag"),
        "model": srv.get("model"), "rack": srv.get("rack"), "u_slot": srv.get("u_slot"),
    })
    if state.get("selected_asset") == srv["id"]:
        state["selected_asset"] = None
    _log(state, srv, "remove_server", f"removed from {srv.get('rack')} U{srv.get('u_slot')}")
    return {"ok": True, "message": f"{srv.get('hostname')} removed from the rack and retired in the CMDB"}


def _part_units(srv: dict, kind: str) -> list:
    from .datacenter_units import ensure_units
    return ensure_units(srv).setdefault(PARTS[kind][0], [])


def _remove_part(state: dict, srv: dict, kind: str, unit_id: str) -> dict:
    _, key, cold, comp = PARTS[kind]
    units = _part_units(srv, kind)
    unit = next((u for u in units if str(u.get(key)) == unit_id), None)
    if unit is None:
        return _refuse(f"{srv.get('hostname')} has no {kind} {unit_id}")
    if cold and srv.get("power_state") != "off":
        return _refuse(f"Power the server off before removing a {kind}")
    if kind == "psu" and len(units) == 1 and srv.get("power_state") != "off":
        return _refuse("That is the only power supply of a running server")
    units.remove(unit)
    srv.setdefault("removed_parts", []).append({"kind": kind, "id": unit_id, "unit": unit})
    _log(state, srv, "remove_part", f"{kind} {unit_id} removed")
    return {"ok": True, "message": f"{kind} {unit_id} removed from {srv.get('hostname')}"}


def _install_part(state: dict, srv: dict, kind: str, unit_id: str) -> dict:
    list_key, key, cold, comp = PARTS[kind]
    if cold and srv.get("power_state") != "off":
        return _refuse(f"Power the server off before fitting a {kind}")
    units = _part_units(srv, kind)
    removed = srv.get("removed_parts") or []
    old = next((r for r in removed if r["kind"] == kind and (not unit_id or r["id"] == unit_id)), None)
    if old:
        unit = {**old["unit"], "status": "healthy"}
        removed.remove(old)
        unit_id = old["id"]
    elif kind == "dimm" and len(units) < 16:
        taken = {u.get("slot") for u in units}
        unit_id = next(f"{bank}{i}" for bank in "AB" for i in range(1, 9) if f"{bank}{i}" not in taken)
        unit = {"slot": unit_id, "size_gb": 32, "type": "DDR4-3200 ECC", "status": "healthy"}
    elif kind == "disk" and len(units) < 12:
        taken = {u.get("bay") for u in units}
        bay = next(i for i in range(12) if i not in taken)
        unit_id = f"BAY{bay}"
        unit = {"id": unit_id, "bay": bay, "model": "Samsung PM9A3", "size_gb": 1920, "bus": "NVMe", "status": "healthy"}
    else:
        return _refuse(f"No free slot for another {kind}")
    units.append(unit)
    units.sort(key=lambda u: str(u.get(key)))
    if srv.get("components", {}).get(comp) == "failed" and not any(u.get("status") == "failed" for u in units):
        srv["components"][comp] = "healthy"
    _log(state, srv, "install_part", f"{kind} {unit_id} fitted")
    return {"ok": True, "message": f"{kind} {unit_id} fitted in {srv.get('hostname')}"}


def _add_cable(state: dict, srv: dict, payload: dict) -> dict:
    cables = srv.setdefault("hardware", {}).setdefault("cables", [])
    port = str(payload.get("port") or "").strip().lower()
    kind = str(payload.get("cable_type") or "DAC")
    if not re.fullmatch(r"(eth|fc|ib|mgmt)\d{0,2}", port):
        return _refuse("Port: eth0-99, fc0-99, ib0-99 or mgmt")
    if kind not in CABLE_TYPES:
        return _refuse(f"Cable type must be one of {', '.join(CABLE_TYPES)}")
    if any(c.get("port") == port for c in cables):
        return _refuse(f"{port} already has a cable")
    number = 1 + max((int(m.group(1)) for m in (re.match(r"CBL(\d+)$", c.get("id", "")) for c in cables) if m), default=0)
    cable = {"id": f"CBL{number}", "type": kind, "port": port, "status": "seated"}
    cables.append(cable)
    _log(state, srv, "add_cable", f"{kind} cable {cable['id']} patched to {port}")
    return {"ok": True, "message": f"{kind} cable patched to {port}"}


def _remove_cable(state: dict, srv: dict, cable_id: str) -> dict:
    cables = (srv.get("hardware") or {}).get("cables") or []
    cable = next((c for c in cables if c.get("id") == cable_id), None)
    if cable is None:
        return _refuse(f"No cable {cable_id} on {srv.get('hostname')}")
    if cable.get("status") == "seated":
        return _refuse("Unplug the cable before pulling it out of the tray")
    cables.remove(cable)
    _log(state, srv, "remove_cable", f"cable {cable_id} ({cable.get('port')}) removed")
    return {"ok": True, "message": f"Cable {cable_id} removed"}


def apply(state: dict, action: str, payload: dict) -> dict:
    """Run one field action on `state`. The caller saves the session when the result is ok."""
    if action == "install_server":
        return _install_server(state, payload)
    asset_id = str(payload.get("asset_id") or "")
    srv = next((s for s in state.get("servers", []) if asset_id in (s.get("id"), s.get("hostname"))), None)
    if srv is None:
        return _refuse(f"Asset {asset_id or '?'} not found")
    refused = _protected(state, srv)
    if refused:
        return _refuse(refused)
    if action == "remove_server":
        return _remove_server(state, srv)
    if action == "add_cable":
        return _add_cable(state, srv, payload)
    if action == "remove_cable":
        return _remove_cable(state, srv, str(payload.get("cable_id") or ""))
    kind = str(payload.get("part") or "")
    if kind not in PARTS:
        return _refuse(f"Unknown part: {kind or '?'}")
    unit_id = str(payload.get("unit_id") or "")
    handler = _remove_part if action == "remove_part" else _install_part
    return handler(state, srv, kind, unit_id)


def cmdb_view(state: dict) -> dict:
    """The fleet as the CMDB records it: every asset, the retired ones and the change history."""
    from .datacenter_units import ensure_units
    assets = []
    for srv in state.get("servers", []):
        hw = ensure_units(srv)
        record = srv.get("inventory") if isinstance(srv.get("inventory"), dict) else {}
        cables = hw.get("cables") or []
        assets.append({
            "asset_id": srv["id"], "hostname": srv.get("hostname"), "role": srv.get("role") or "",
            "vendor": srv.get("vendor"), "model": srv.get("model"),
            "serial": record.get("serial") or srv.get("service_tag"), "asset_tag": record.get("asset_tag"),
            "rack": srv.get("rack"), "u_slot": srv.get("u_slot"), "power": srv.get("power_state"),
            "faults": sorted(k for k, v in (srv.get("components") or {}).items() if v == "failed"),
            "cables": [{"id": c.get("id"), "port": c.get("port"), "type": c.get("type"), "status": c.get("status")}
                       for c in cables],
            "parts": {kind: [str(u.get(key)) for u in hw.get(list_key) or []]
                      for kind, (list_key, key, _, _) in PARTS.items()},
            "removed_parts": [{"part": r["kind"], "id": r["id"]} for r in srv.get("removed_parts") or []],
            "field_installed": bool(srv.get("field_installed")),
            "protected": bool(_graded(state) and not srv.get("field_installed")),
        })
    return {
        "assets": assets,
        "retired": state.get("retired_assets") or [],
        "changes": state.get("cmdb_changes") or [],
        "racks": [{"id": r.get("id"), "free_units": [u for u in range(1, RACK_UNITS + 1)
                                                     if u not in occupied_units(state, r.get("id"))]}
                  for r in state.get("racks") or []],
    }
