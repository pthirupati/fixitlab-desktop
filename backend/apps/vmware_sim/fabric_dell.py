"""Live Dell EMC PowerMax ⇄ VMware fabric for one lab session (the Dell counterpart of `fabric.py`).

ESXi hosts are registered on the array as hosts (initiator groups) with their HBA WWPNs, zoned to front-end ports,
and given a VMFS datastore through the normal provisioning chain (volume → storage group → masking view → port
group). A datastore's per-host state is DERIVED from the array on every read:

- the volume must be presented to the host (masking view, port group ports online, an initiator logged in via an
  active zone) AND the host must have rescanned since it was presented;
- the VMFS capacity only grows after the volume is expanded on the array, the hosts rescan, and "Increase datastore
  capacity" is run in vCenter;
- a write-disabled volume (SRDF failed over) makes the datastore read-only.

SIMULATED, vSphere/PowerMax-shaped behaviour from general knowledge (not compared with live systems). Only labs
whose slug starts with `dellemc-vmware-` link the two consoles; every other lab is unchanged. Not modelled: PowerPath
or NMP path policies, VAAI, vVols, RDMs, SRDF/Metro, datastore clusters.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from . import dellemc_model as dm
from . import fabric as nf

VOLUME = "0E01"
SG = "SG_esxi_prod"
PG = "PG_esx"
VOL_SIZE_GB, VOL_ALLOC_GB = 600, 380
VMFS_DATASTORE_ID = "ds-01"

ESXI_HOSTS = [
    {"id": "host-01", "name": "esxi-01.fixitlab.local", "dell": "esxi-01", "wwn": "21:00:00:24:ff:aa:00:01"},
    {"id": "host-02", "name": "esxi-02.fixitlab.local", "dell": "esxi-02", "wwn": "21:00:00:24:ff:aa:00:02"},
]


def linked(slug: str | None) -> bool:
    return (slug or "").lower().startswith("dellemc-vmware-")


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


# ── array side ──────────────────────────────────────────────────────────────

def seed_dell(st: dict) -> bool:
    """Add the ESXi hosts, their zones, ports, the datastore volume and its masking views — ONCE per session, so an
    object the learner deletes is never silently re-created."""
    if st.get("fabric_seeded"):
        return False
    st["fabric_seeded"] = True
    changed = True
    for p in ("FA-1D:6", "FA-2D:6"):
        if not dm.find(st["ports"], "id", p):
            st["ports"].append({"id": p, "director": p.split(":")[0], "status": "online", "speed": "32Gb/s"})
            changed = True
    if not dm.find(st["port_groups"], "name", PG):
        st["port_groups"].append({"name": PG, "ports": ["FA-1D:6", "FA-2D:6"]})
        changed = True
    for h in ESXI_HOSTS:
        if not dm.host(st, h["dell"]):
            st["hosts"].append({"name": h["dell"], "initiators": [h["wwn"]], "host_type": "VMware"})
            changed = True
        for port in ("FA-1D:6", "FA-2D:6"):
            zname = f"z_{h['dell']}_{port.replace('FA-', '').replace(':', '')}"
            if not dm.find(st["zones"], "name", zname):
                st["zones"].append({"name": zname, "initiator": h["wwn"], "port": port, "active": True})
                changed = True
    if not dm.sg(st, SG):
        st["storage_groups"].append({"name": SG, "array": dm.ARRAY_ID, "volumes": [VOLUME], "slo": "Silver", "compression": False, "host_io_limit": None, "parent": None})
        changed = True
    if not dm.volume(st, VOLUME):
        st["volumes"].append({"id": VOLUME, "size_gb": VOL_SIZE_GB, "allocated_gb": VOL_ALLOC_GB, "storage_group": SG, "status": "Ready", "emulation": "FBA"})
        changed = True
    for h in ESXI_HOSTS:
        mv = f"MV_{h['dell']}"
        if not dm.find(st["masking_views"], "name", mv):
            st["masking_views"].append({"name": mv, "storage_group": SG, "host": h["dell"], "port_group": PG})
            changed = True
        st.setdefault("host_scans", {}).setdefault(h["dell"], [VOLUME])
    return changed


# ── VMware side ─────────────────────────────────────────────────────────────

def _fab(vm: dict) -> dict:
    fab = vm.setdefault("fabric", {})
    fab.setdefault("lun_sizes_seen", {VOLUME: VOL_SIZE_GB})
    fab.setdefault("setup_done", False)
    fab.setdefault("baseline", {})
    return fab


def _ensure_backing(vm: dict) -> None:
    for ds in vm.get("datastores", []):
        if ds["id"] == VMFS_DATASTORE_ID and not ds.get("backing"):
            ds["backing"] = {"kind": "powermax", "array": dm.ARRAY_ID, "lun": VOLUME, "svm": f"array {dm.ARRAY_ID}"}
            ds["capacity_gb"], ds["free_gb"] = VOL_SIZE_GB, VOL_SIZE_GB - VOL_ALLOC_GB


def esxi_hosts(vm: dict) -> list[dict]:
    out = []
    for h in ESXI_HOSTS:
        override = next((x for x in vm.get("hosts", []) if x["id"] == h["id"]), {})
        out.append({**h, "name": override.get("name") or h["name"], "iqn": h["wwn"], "vmk_ip": ""})
    return out


def host_status(dell: dict, h: dict, vid: str) -> dict:
    view = dm.host_view(dell, h["dell"])
    lun = next((x for x in view["luns"] if x["volume"] == vid), None)
    if not lun:
        return {"state": "inaccessible", "reason": (view["blockers"][0] if view["blockers"] else f"volume {vid} is not presented to {h['dell']}") + " — all paths down"}
    if not lun["discovered"]:
        return {"state": "inaccessible", "reason": f"{h['dell']} has not discovered the LUN — rescan storage adapters"}
    if not lun["write_enabled"]:
        return {"state": "readonly", "reason": f"volume {vid} is write disabled on the array (SRDF failed over)"}
    return {"state": "ok", "reason": ""}


def reconcile(vm: dict, dell: dict) -> None:
    fab = _fab(vm)
    _ensure_backing(vm)
    hosts = esxi_hosts(vm)
    for h in vm.get("hosts", []):
        for e in hosts:
            if e["id"] == h["id"]:
                h["iqn"] = e["wwn"]
    for ds in vm.get("datastores", []):
        b = ds.get("backing")
        if not b or b.get("kind") != "powermax":
            continue
        status = {h["id"]: host_status(dell, h, b["lun"]) for h in hosts}
        vol = dm.volume(dell, b["lun"])
        ds["lun_size_gb"] = int(vol["size_gb"]) if vol else 0
        seen = int(fab["lun_sizes_seen"].get(b["lun"], ds.get("capacity_gb") or 0))
        ds["expandable_gb"] = max(0, seen - int(ds.get("capacity_gb") or 0))
        mounted = [hid for hid, s in status.items() if s["state"] in ("ok", "readonly")]
        ds["host_status"], ds["mounted_hosts"] = status, mounted
        ds["hosts"] = mounted
        ds["accessible"] = bool(mounted)
        ds["read_only"] = bool(mounted) and all(status[x]["state"] == "readonly" for x in mounted)
        ds["inaccessible_reason"] = "; ".join(sorted({s["reason"] for s in status.values() if s["reason"]}))
        for v in vm.get("vms", []):
            if v.get("datastore_id") != ds["id"]:
                continue
            if not mounted:
                v["storage_state"], v["storage_note"] = "inaccessible", ds["inaccessible_reason"]
            elif ds["read_only"]:
                v["storage_state"], v["storage_note"] = "readonly", ds["inaccessible_reason"]
            else:
                v.pop("storage_state", None)
                v.pop("storage_note", None)
    nf._sync_alarms(vm)
    from . import vmware_guest_sync
    vmware_guest_sync.sync(vm)


def devices(vm: dict, dell: dict) -> list[dict]:
    """Volumes presented to each ESXi host (visible = the host has rescanned since)."""
    used = {(d.get("backing") or {}).get("lun"): d["name"] for d in vm.get("datastores", []) if (d.get("backing") or {}).get("kind") == "powermax"}
    out = []
    for h in esxi_hosts(vm):
        for lun in dm.host_view(dell, h["dell"])["luns"]:
            out.append({"host_id": h["id"], "path": lun["volume"], "size_gb": int(lun["size_gb"]), "visible": bool(lun["discovered"]),
                        "datastore": used.get(lun["volume"]), "naa": f"naa.60000970000297900123{lun['volume'].lower()}"})
    return out


def public_view(vm: dict, dell: dict) -> dict:
    return {"linked": True, "kind": "powermax", "hosts": esxi_hosts(vm), "devices": devices(vm, dell), "exports": [], "cluster": dm.ARRAY_ID}


def dell_view(vm: dict, dell: dict) -> dict:
    """What the Unisphere console shows under 'VMware connections' (live; nothing here is stored)."""
    hosts = []
    for h in esxi_hosts(vm):
        v = dm.host_view(dell, h["dell"])
        hosts.append({"id": h["id"], "name": h["name"], "dell_host": h["dell"], "wwn": h["wwn"], "paths": v["paths"], "blockers": v["blockers"],
                      "volumes": [x["volume"] for x in v["luns"]], "discovered": [x["volume"] for x in v["luns"] if x["discovered"]]})
    stores = []
    for ds in vm.get("datastores", []):
        b = ds.get("backing")
        if not b or b.get("kind") != "powermax":
            continue
        vms = [{"name": v["name"], "power": v.get("power"), "storage_state": v.get("storage_state") or "ok"} for v in vm.get("vms", []) if v.get("datastore_id") == ds["id"]]
        stores.append({"name": ds["name"], "type": ds["type"], "backing": b, "accessible": ds.get("accessible"), "read_only": ds.get("read_only"),
                       "capacity_gb": ds.get("capacity_gb"), "free_gb": ds.get("free_gb"), "reason": ds.get("inaccessible_reason", ""), "vms": vms,
                       "mounted_hosts": ds.get("mounted_hosts", []), "host_status": ds.get("host_status", {})})
    return {"hosts": hosts, "datastores": stores}


def consumers(vm: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for ds in vm.get("datastores", []):
        b = ds.get("backing")
        if b and b.get("kind") == "powermax":
            n = sum(1 for v in vm.get("vms", []) if v.get("datastore_id") == ds["id"])
            out.setdefault(b["lun"], []).append(f"VMware datastore {ds['name']} ({n} VM{'s' if n != 1 else ''})")
    return out


def finish_view(vm: dict, dell: dict) -> None:
    fab = vm.setdefault("fabric", {})
    fab.update(public_view(vm, dell))
    fab["netapp"] = dell_view(vm, dell)


# ── pair refresh ────────────────────────────────────────────────────────────

def _dump(x: Any) -> str:
    return json.dumps(x, sort_keys=True, default=str)


def refresh(session_id: str, *, vm_entry: dict | None = None, na_entry: dict | None = None) -> tuple[dict, dict]:
    """Reconcile the VMware and Dell sessions of one lab and persist whichever changed (`na_entry` is the Dell entry)."""
    from . import dellemc_engine as de
    from . import engine as vmw
    sid = str(session_id)
    de_entry = na_entry or de._ensure(sid, (vm_entry or {}).get("scenario_slug") or "")
    vm_entry = vm_entry or vmw._ensure_session(sid, de_entry.get("scenario_slug") or "")
    vb, db = _dump(vm_entry["state"]), _dump(de_entry["state"])
    slug = de_entry.get("scenario_slug") or vm_entry.get("scenario_slug") or ""
    seed_dell(de_entry["state"])
    fab = _fab(vm_entry["state"])
    if not fab["setup_done"]:
        fab["setup_done"] = True
        _ensure_backing(vm_entry["state"])  # first, or the array's figures would overwrite the planted fault
        from .dellemc_xt_labs import setup_vmware
        setup_vmware(slug, vm_entry["state"], de_entry["state"])
    reconcile(vm_entry["state"], de_entry["state"])
    dm.sync_array_totals(de_entry["state"])
    if _dump(vm_entry["state"]) != vb:
        vmw._save_session(sid, vm_entry)
    if _dump(de_entry["state"]) != db:
        de._save(sid, de_entry)
    return vm_entry, de_entry


def attach_view(session_id: str, de_entry: dict, *, with_inventory: bool = True) -> dict:
    vm_entry, de_entry = refresh(session_id, na_entry=de_entry)
    vm = copy.deepcopy(vm_entry["state"])
    out = dict(copy.deepcopy(de_entry["state"]))
    view = dell_view(vm, out)
    if with_inventory:
        view["inventory"] = vm
    out["vmware"] = view
    return out


# ── VMware actions that depend on the array ─────────────────────────────────

def _vm(vm: dict, p: dict) -> dict | None:
    return next((v for v in vm.get("vms", []) if v["id"] == p.get("vm_id") or v["name"] == p.get("vm_name")), None)


def handle_vmware_action(entry: dict, action: str, payload: dict, dell: dict) -> dict | None:
    from . import dellemc_engine as de
    vm = entry["state"]
    fab = _fab(vm)

    if action in ("rescan_hba", "rescan_storage"):
        de_entry = de._ensure(str(entry["session_id"]), entry.get("scenario_slug") or "")
        for h in esxi_hosts(vm):
            if (payload.get("host_id") or payload.get("host_name")) and h["id"] != payload.get("host_id") and h["name"] != payload.get("host_name"):
                continue
            seen = [x["volume"] for x in dm.host_view(de_entry["state"], h["dell"])["luns"]]
            de_entry["state"].setdefault("host_scans", {})[h["dell"]] = seen
            for vid in seen:
                v = dm.volume(de_entry["state"], vid)
                if v:
                    fab["lun_sizes_seen"][vid] = int(v["size_gb"])
        de._save(str(entry["session_id"]), de_entry)
        reconcile(vm, de_entry["state"])
        return None

    if action == "power_on":
        v = _vm(vm, payload)
        return nf._writable_check(vm, v.get("datastore_id")) if v else None

    if action == "add_disk":
        v = _vm(vm, payload)
        ds_id = payload.get("datastore_id") or (v or {}).get("datastore_id")
        blocked = nf._writable_check(vm, ds_id)
        if blocked:
            return blocked
        ds = nf._ds(vm, ds_id)
        if ds and ds.get("backing"):
            size = max(10, int(payload.get("size_gb") or 100))
            thin = payload.get("thin")
            if thin is None:
                thin = str(payload.get("provisioning", "thin")).lower() != "thick"
            if not thin and size > int(ds["free_gb"]):
                return _err(f"Insufficient space on datastore {ds['name']}: a {size} GB thick disk needs {size} GB but only {ds['free_gb']} GB is free")
        return None

    if action in ("create_vm", "deploy_from_template", "clone_vm"):
        return nf._writable_check(vm, payload.get("datastore_id"))

    if action == "expand_datastore":
        ds = nf._ds(vm, name=payload.get("datastore") or "") or nf._ds(vm, ds_id=payload.get("datastore_id"))
        if not ds or not ds.get("backing") or ds["backing"].get("kind") != "powermax":
            return None
        if not ds.get("accessible"):
            return _err(f"Datastore {ds['name']} is inaccessible: {ds.get('inaccessible_reason')}")
        grow = int(ds.get("expandable_gb") or 0)
        if grow <= 0:
            return _err(f"No expandable capacity for {ds['name']}: the backing volume is {ds.get('lun_size_gb')} GB and the datastore already uses "
                        f"{ds['capacity_gb']} GB. Expand the volume on the array, then rescan storage adapters.")
        ds["capacity_gb"] = int(ds["capacity_gb"]) + grow
        ds["free_gb"] = int(ds["free_gb"]) + grow
        ds["expandable_gb"] = 0
        vm["alarms"] = [a for a in vm.get("alarms", []) if a.get("entity") != ds["name"]]
        return {"ok": True, "message": f"{ds['name']} extended by {grow} GB to {ds['capacity_gb']} GB", "_save": True}

    if action == "create_datastore":
        ds_type = str(payload.get("type") or "VMFS").upper()
        if ds_type == "VMFS" and payload.get("device"):
            return _create_vmfs(vm, payload, dell)
        if ds_type in ("NFS", "VMFS"):
            return _err("Select the storage first: pick a device that the hosts discovered after a storage rescan.")
        return None
    return None


def _create_vmfs(vm: dict, p: dict, dell: dict) -> dict:
    name, vid = (p.get("name") or "").strip(), p.get("device") or ""
    if not name:
        return _err("Datastore name is required")
    if nf._ds(vm, name=name):
        return _err(f"Datastore '{name}' already exists")
    hosts = [h for h in esxi_hosts(vm) if not p.get("hosts") or h["id"] in p["hosts"]]
    vol = dm.volume(dell, vid)
    for h in hosts:
        st = host_status(dell, h, vid)
        if not vol or st["state"] == "inaccessible":
            return _err(f"No VMFS-capable device {vid} is visible on {h['name']}: {st['reason'] if vol else 'volume does not exist'}")
    if any((d.get("backing") or {}).get("lun") == vid for d in vm["datastores"]):
        return _err(f"Device {vid} already hosts a VMFS datastore")
    ds = nf._new_ds(name, "VMFS", int(vol["size_gb"]), [h["id"] for h in hosts], {"kind": "powermax", "array": dm.ARRAY_ID, "lun": vid, "svm": f"array {dm.ARRAY_ID}"})
    ds["lun_size_gb"] = int(vol["size_gb"])
    ds["expandable_gb"] = 0
    vm["datastores"].append(ds)
    return {"ok": True, "message": f"VMFS datastore '{name}' created on volume {vid}", "datastore_id": ds["id"], "_save": True}

