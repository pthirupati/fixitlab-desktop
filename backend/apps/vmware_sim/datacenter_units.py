"""Unit-addressable FRUs for the datacenter twin: one fan / drive bay / NIC / GPU / PSU cord / PCIe card at a time.

The engine keeps a class-level health flag per server (``components[comp]``) because graded labs and the legacy
``replace_*`` actions are written against it. This module adds the unit layer underneath and keeps both in step:

* ``components[comp]`` is "failed" while ANY unit of that class is failed (derived, never set independently by a
  unit action), and returns to "healthy" only when the last failed unit is replaced.
* A class-level fault with no unit-level evidence (a lab that set ``components["gpu"] = "failed"`` directly) is
  attributed to the FIRST unit of the class the first time a unit-addressed action touches that class, so
  replacing a different unit does not silently clear it.
* Class-level replace actions (no ``unit_id``) keep working and refresh every unit of the class.

Unit ids: fan ``FAN1``..; drive ``BAY0``..(or the integer bay); NIC ``NIC1``..; GPU ``GPU0``..; PSU ``PSU1``..
"""

from __future__ import annotations

import re

# class -> (hardware list key, id key)
UNIT_CLASSES = {
    "fan": ("fans", "id"),
    "disk": ("storage", "id"),
    "nic": ("nics", "id"),
    "gpu": ("gpus", "id"),
}

# PCIe link capacity per lane (GB/s, one direction, after encoding overhead).
_GBS_PER_LANE = {1: 0.25, 2: 0.5, 3: 0.985, 4: 1.969, 5: 3.938, 6: 7.563}


def ensure_units(srv: dict) -> dict:
    """Make sure ``srv['hardware']`` carries unit lists (older sessions and lab setups predate them). Idempotent."""
    hw = srv.setdefault("hardware", {})
    for d in hw.get("storage") or []:
        d.setdefault("id", f"BAY{d.get('bay')}")
        d.setdefault("status", "healthy")
    if "nics" not in hw:
        hw["nics"] = [
            {"id": "NIC1", "slot": "PCIe-1", "model": "Mellanox ConnectX-6 25GbE", "status": "healthy"},
            {"id": "NIC2", "slot": "OCP-3.0", "model": "Broadcom 57504 25GbE OCP", "status": "healthy"},
        ]
    if "gpus" not in hw:
        pcie_gpu = next((p for p in hw.get("pcie") or [] if str(p.get("device")).upper() == "GPU"), None)
        model = (pcie_gpu or {}).get("model") or "NVIDIA A40"
        count = 4 if "H100" in model else 1
        hw["gpus"] = [
            {"id": f"GPU{i}", "slot": (pcie_gpu or {}).get("slot") or "PCIe-4", "model": model, "status": "healthy"}
            for i in range(count)
        ]
    for p in hw.get("psus") or []:
        p.setdefault("cord_connected", True)
    return hw


def _units(srv: dict, comp: str) -> list[dict]:
    key = UNIT_CLASSES[comp][0]
    return ensure_units(srv).get(key) or []


def find_unit(srv: dict, comp: str, unit_id) -> dict | None:
    """Look a unit up by id; drives also match the bare bay number ("2", 2, "bay2")."""
    want = str(unit_id).strip().upper()
    for u in _units(srv, comp):
        if str(u.get("id", "")).upper() == want:
            return u
        if comp == "disk" and (str(u.get("bay")) == want or f"BAY{u.get('bay')}" == want):
            return u
    return None


def unit_ids(srv: dict, comp: str) -> list[str]:
    return [u.get("id") for u in _units(srv, comp)]


def _attribute_class_fault(srv: dict, comp: str) -> None:
    units = _units(srv, comp)
    if units and srv["components"].get(comp) == "failed" and not any(u.get("status") == "failed" for u in units):
        units[0]["status"] = "failed"


def sync_class(srv: dict, comp: str) -> None:
    """Derive the class flag from the units."""
    srv["components"][comp] = "failed" if any(u.get("status") == "failed" for u in _units(srv, comp)) else "healthy"


def fail_unit(srv: dict, comp: str, unit_id=None) -> dict | None:
    """Fault one unit (the first when ``unit_id`` is omitted) and mark the class failed. None if the unit is unknown."""
    units = _units(srv, comp)
    u = find_unit(srv, comp, unit_id) if unit_id not in (None, "") else (units[0] if units else None)
    if u is None:
        return None
    u["status"] = "failed"
    if comp == "fan":
        u["rpm"] = 0
    srv["components"][comp] = "failed"
    return u


def replace_unit(srv: dict, comp: str, unit_id) -> dict | None:
    """Replace one unit with a healthy one and re-derive the class flag. None if the unit is unknown."""
    _attribute_class_fault(srv, comp)
    u = find_unit(srv, comp, unit_id)
    if u is None:
        return None
    u["status"] = "healthy"
    if comp == "fan":
        u["rpm"] = 7200 + (int(re.sub(r"\D", "", u.get("id", "")) or 1)) * 50
    u["replacements"] = int(u.get("replacements") or 0) + 1
    sync_class(srv, comp)
    return u


def refresh_class(srv: dict, comp: str) -> None:
    """Class-level replace: every unit of the class becomes healthy."""
    if comp not in UNIT_CLASSES:
        return
    for u in _units(srv, comp):
        u["status"] = "healthy"
    srv["components"][comp] = "healthy"


# ── PSU power cords ─────────────────────────────────────────────────────────

def psu_feed_map(srv: dict) -> dict[str, str | None]:
    """PSU id -> PDU feed letter. PSU n takes ``power_feeds[n-1]``; a PSU beyond the cording has no cord run (None)."""
    feeds = srv.get("power_feeds")
    feeds = [str(f).upper() for f in feeds] if isinstance(feeds, list) and feeds else ["A"]
    psus = (srv.get("hardware") or {}).get("psus") or []
    return {p.get("id"): (feeds[i] if i < len(feeds) else None) for i, p in enumerate(psus)}


def live_feeds(srv: dict, wanted: list[str]) -> list[str]:
    """``wanted`` minus feeds whose only cords are unplugged. Unchanged when no PSU has an explicit unplugged cord."""
    psus = (srv.get("hardware") or {}).get("psus") or []
    if all(p.get("cord_connected", True) for p in psus):
        return wanted
    fmap = psu_feed_map(srv)
    connected = {fmap.get(p.get("id")) for p in psus if p.get("cord_connected", True)}
    return [f for f in wanted if f in connected]


def set_psu_cord(srv: dict, psu_id: str, connected: bool) -> tuple[dict | None, str]:
    ensure_units(srv)
    want = str(psu_id).strip().upper()
    psu = next((p for p in (srv["hardware"].get("psus") or []) if str(p.get("id", "")).upper() == want), None)
    if psu is None:
        return None, f"PSU {psu_id} not found"
    psu["cord_connected"] = bool(connected)
    psu["feed"] = psu_feed_map(srv).get(psu.get("id"))
    return psu, ""


# ── PCIe cards ──────────────────────────────────────────────────────────────

def link_capacity_gbs(gen, lanes) -> float:
    return round(_GBS_PER_LANE.get(int(gen or 3), 0.985) * int(lanes or 1), 1)


def nominal_bw_gbs(device: str, gen, lanes) -> float:
    """Typical traffic for a freshly installed device, capped at the slot's link capacity.

    A ``100GbE``-style name gives line rate in GB/s (Gb/s / 8); anything else is assumed to move a quarter of the
    link. This is a model value, not a measurement."""
    cap = link_capacity_gbs(gen, lanes)
    m = re.search(r"(\d+)\s*GbE", device or "", re.I)
    nominal = int(m.group(1)) / 8 if m else cap * 0.25
    return round(min(cap, nominal), 1)
