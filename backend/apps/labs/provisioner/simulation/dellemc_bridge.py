"""Cross-technology bridge: Dell EMC Unisphere ⇄ Linux lab terminal.

Volume map / SRDF failover actions in the Unisphere console register pending
guest block/SRDF events so the same lab session's RHEL terminal can reveal them.
Fail-closed: with nothing pending the terminal sees no new devices.
"""

from __future__ import annotations

import json

from . import sim_store

BRIDGE_TTL = 7200


def _load(session_id: str) -> dict:
    raw = sim_store.load_or_remember(str(session_id), "dellemc_bridge", {})
    if raw is None:
        return {"pending_volumes": [], "pending_srdf": []}
    data = json.loads(raw) if isinstance(raw, str) else raw
    data.setdefault("pending_volumes", [])
    data.setdefault("pending_srdf", [])
    return data


def _save(session_id: str, data: dict) -> None:
    sim_store.save(str(session_id), "dellemc_bridge", data)


def record_volume_mapped(session_id: str, volume_id: str, size_gb: int) -> None:
    data = _load(session_id)
    tracked = data.setdefault("tracked", {})
    row = tracked.get(volume_id or "")
    if row and row["visible"]:
        return
    used = {t["device"] for t in tracked.values()}
    names = [f"/dev/sd{c}" for c in "xyz"] + [f"/dev/sda{c}" for c in "abcdefghijklmnopqrstuvwxyz"]
    device = row["device"] if row else next((d for d in names if d not in used), "/dev/sdx")
    tracked[volume_id or ""] = {"device": device, "size_gb": int(size_gb), "visible": True}
    data["removed"] = [d for d in data.get("removed", []) if d != device]
    data["pending_volumes"].append({"volume_id": volume_id or "", "size_gb": int(size_gb), "device": device})
    _save(session_id, data)


def sync_volumes(session_id: str, served: set[str]) -> None:
    """A volume the host had and no longer sees (unmasked, port offline, zone removed) goes at the next rescan; one it
    sees again comes back."""
    data = _load(session_id)
    changed = False
    for volume_id, row in data.get("tracked", {}).items():
        if (volume_id in served) == row["visible"]:
            continue
        row["visible"], changed = volume_id in served, True
        device = row["device"]
        data["removed"] = [d for d in data.get("removed", []) if d != device]
        data["pending_volumes"] = [e for e in data["pending_volumes"] if e["device"] != device]
        if row["visible"]:
            data["pending_volumes"].append({"volume_id": volume_id, "size_gb": row["size_gb"], "device": device})
        else:
            data["removed"].append(device)
    if changed:
        _save(session_id, data)


def consume_removed_volumes(session_id: str) -> list[str]:
    data = _load(session_id)
    removed = data.pop("removed", [])
    if removed:
        _save(session_id, data)
    return removed


def consume_volume_mapped(session_id: str) -> list:
    data = _load(session_id)
    pending = data.get("pending_volumes", [])
    if not pending:
        return []
    data["pending_volumes"] = []
    _save(session_id, data)
    return pending


def record_srdf_failover(session_id: str, name: str) -> None:
    """Unisphere SRDF failover → queue an event the guest/lab can observe."""
    data = _load(session_id)
    data["pending_srdf"].append({"name": name or "", "action": "failover"})
    _save(session_id, data)


def consume_srdf_events(session_id: str) -> list:
    data = _load(session_id)
    pending = data.get("pending_srdf", [])
    if not pending:
        return []
    data["pending_srdf"] = []
    _save(session_id, data)
    return pending


def clear(session_id: str) -> None:
    sim_store.delete(str(session_id), "dellemc_bridge")


# Kept with the lab, so a change in flight survives a restart and an app update.
sim_store.register("dellemc_bridge", prefix="dellemc_bridge", ttl=BRIDGE_TTL)
