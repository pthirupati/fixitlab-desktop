"""Cross-technology bridge: Data Center Floor ⇄ Linux lab terminal.

Physical component actions (disk replace, NIC reseat) publish pending guest
changes so the scenario Lab Server OS reflects the same hardware the tech
touched on the floor.
"""

from __future__ import annotations

import json

from . import sim_store

BRIDGE_TTL = 7200


def _load(session_id: str) -> dict:
    raw = sim_store.load_or_remember(str(session_id), "datacenter_bridge", {})
    if raw is None:
        return {"pending_disk": None, "pending_nic": None, "instance_power": None, "power_asset_id": None}
    data = json.loads(raw) if isinstance(raw, str) else raw
    data.setdefault("pending_disk", None)
    data.setdefault("pending_nic", None)
    data.setdefault("instance_power", None)
    data.setdefault("power_asset_id", None)
    return data


def _save(session_id: str, data: dict) -> None:
    sim_store.save(str(session_id), "datacenter_bridge", data)


def record_power(session_id: str, action: str, *, asset_id: str = "") -> None:
    """BMC / chassis power change → Lab Server terminal freeze/thaw."""
    if action not in ("on", "off", "start", "stop", "reset", "cycle"):
        return
    data = _load(session_id)
    # Normalize to consume_power vocabulary used by RHELShell.
    data["instance_power"] = "stop" if action in ("off", "stop") else "start"
    data["power_asset_id"] = asset_id or None
    _save(session_id, data)


def consume_power(session_id: str) -> str | None:
    data = _load(session_id)
    action = data.get("instance_power")
    if not action:
        return None
    data["instance_power"] = None
    _save(session_id, data)
    return action


def record_disk_replaced(session_id: str, asset_id: str, *, size_gb: int = 1920) -> None:
    data = _load(session_id)
    data["pending_disk"] = {"asset_id": asset_id, "size_gb": size_gb, "action": "replaced"}
    _save(session_id, data)
    try:
        from .server_identity import get_primary, set_power
        # Touch primary so consoles refresh; disk inventory sync is best-effort.
        primary = get_primary(session_id)
        if primary and primary.get("power") == "off":
            set_power(session_id, primary["id"], "on", source="datacenter")
    except Exception:
        pass


def record_nic_reseated(session_id: str, asset_id: str) -> None:
    data = _load(session_id)
    data["pending_nic"] = {"asset_id": asset_id, "action": "reseated"}
    _save(session_id, data)


def consume_pending_disk(session_id: str) -> dict | None:
    data = _load(session_id)
    pending = data.get("pending_disk")
    if not pending:
        return None
    data["pending_disk"] = None
    _save(session_id, data)
    return pending


def consume_pending_nic(session_id: str) -> dict | None:
    data = _load(session_id)
    pending = data.get("pending_nic")
    if not pending:
        return None
    data["pending_nic"] = None
    _save(session_id, data)
    return pending


# What the running kernel logs for a failed part. Fans and power supplies are reported by the BMC, not by the
# kernel, so they have no line here.
_KERNEL_LINES = {
    "disk": "blk_update_request: I/O error, dev sda, sector 2048 op 0x0:(READ)",
    "nic": "eno1: Link is Down",
    "gpu": "NVRM: Xid (PCI:0000:3b:00): 79, GPU has fallen off the bus.",
    "dimm": "EDAC MC0: 1 CE memory read error on DIMM_A1",
    "cpu": "mce: [Hardware Error]: Machine check events logged",
}


def failed_parts(session_id: str, hostname: str = "") -> list[str]:
    """The parts failed right now on this lab's server on the data center floor. The server is the one with the
    terminal's host name, or else the one the lab is working on."""
    if not session_id:
        return []
    from . import sim_store

    try:
        state = (sim_store.load(str(session_id), "datacenter") or {}).get("state") or {}
    except KeyError:  # the floor engine was never imported in this process: the lab has no floor state
        return []
    servers = state.get("servers") or []
    wanted = str(hostname or "").lower().split(".")[0]
    broken = (state.get("broken") or {}).get("server")
    server = next((s for s in servers if str(s.get("hostname") or "").lower() == wanted), None) or next(
        (s for s in servers if s.get("id") == broken), None)
    if not server:
        return []
    return sorted(k for k, v in (server.get("components") or {}).items() if v == "failed")


def kernel_lines(session_id: str, hostname: str = "") -> list[str]:
    """Kernel messages for the failed parts, for `dmesg` in this lab's terminal. Read from the floor's state, so
    replacing the part removes the message."""
    failed = [part for part in failed_parts(session_id, hostname) if part in _KERNEL_LINES]
    return [f"[ 1042.{i:06d}] {_KERNEL_LINES[part]}" for i, part in enumerate(failed)]


# Kept with the lab, so a change in flight survives a restart and an app update.
sim_store.register("datacenter_bridge", prefix="datacenter_bridge", ttl=BRIDGE_TTL)
