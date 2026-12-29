"""Cross-technology bridge: NetApp ONTAP ⇄ Linux lab terminal.

LUN map / NFS export actions in the NetApp console register pending guest
block/export events so the same lab session's RHEL terminal can reveal them.
Fail-closed: with nothing pending the terminal sees no new devices.
"""

from __future__ import annotations

import json

from . import sim_store

BRIDGE_TTL = 7200


def _load(session_id: str) -> dict:
    raw = sim_store.load_or_remember(str(session_id), "netapp_bridge", {})
    if raw is None:
        return {"pending_luns": [], "pending_exports": []}
    data = json.loads(raw) if isinstance(raw, str) else raw
    data.setdefault("pending_luns", [])
    data.setdefault("pending_exports", [])
    return data


def _save(session_id: str, data: dict) -> None:
    sim_store.save(str(session_id), "netapp_bridge", data)


def record_lun_mapped(session_id: str, path: str, size_gb: int) -> None:
    data = _load(session_id)
    tracked = data.setdefault("tracked", {})
    row = tracked.get(path or "")
    if row and row["visible"]:
        return
    used = {t["device"] for t in tracked.values()}
    device = row["device"] if row else next(f"/dev/mapper/netapp{n}" for n in range(len(used) + 1) if f"/dev/mapper/netapp{n}" not in used)
    tracked[path or ""] = {"device": device, "size_gb": int(size_gb), "visible": True}
    data["removed"] = [d for d in data.get("removed", []) if d != device]
    data["pending_luns"].append({"path": path or "", "size_gb": int(size_gb), "device": device})
    _save(session_id, data)


def tracked_paths(session_id: str) -> list[str]:
    return list(_load(session_id).get("tracked", {}))


def sync_luns(session_id: str, served: set[str]) -> None:
    """A LUN the host had and the array stops serving (unmapped, offline, deleted) goes at the next rescan; one that
    is served again comes back."""
    data = _load(session_id)
    changed = False
    for path, row in data.get("tracked", {}).items():
        if (path in served) == row["visible"]:
            continue
        row["visible"], changed = path in served, True
        device = row["device"]
        data["removed"] = [d for d in data.get("removed", []) if d != device]
        data["pending_luns"] = [e for e in data["pending_luns"] if e["device"] != device]
        if row["visible"]:
            data["pending_luns"].append({"path": path, "size_gb": row["size_gb"], "device": device})
        else:
            data["removed"].append(device)
    if changed:
        _save(session_id, data)


def consume_removed_luns(session_id: str) -> list[str]:
    data = _load(session_id)
    removed = data.pop("removed", [])
    if removed:
        _save(session_id, data)
    return removed


def consume_lun_mapped(session_id: str) -> list:
    data = _load(session_id)
    pending = data.get("pending_luns", [])
    if not pending:
        return []
    data["pending_luns"] = []
    _save(session_id, data)
    return pending


def record_export_ready(session_id: str, volume: str, export_path: str) -> None:
    """ONTAP NFS export → queue an export the guest can mount."""
    data = _load(session_id)
    data["pending_exports"].append({
        "volume": volume or "",
        "export_path": export_path or "",
    })
    _save(session_id, data)


def consume_export_ready(session_id: str) -> list:
    data = _load(session_id)
    pending = data.get("pending_exports", [])
    if not pending:
        return []
    data["pending_exports"] = []
    _save(session_id, data)
    return pending


def clear(session_id: str) -> None:
    sim_store.delete(str(session_id), "netapp_bridge")


# Kept with the lab, so a change in flight survives a restart and an app update.
sim_store.register("netapp_bridge", prefix="netapp_bridge", ttl=BRIDGE_TTL)
