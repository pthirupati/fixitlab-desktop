"""Live NetApp ⇄ VMware fabric for one lab session.

The two consoles keep separate per-session state. This module is the only place that joins them, so a
change in either console shows up in the other the next time it is read:

- ESXi hosts have a vmkernel IP (NFS) and an iSCSI IQN. They are the *clients* NetApp export policies and
  igroups are evaluated against.
- A VMware datastore may carry a `backing`: an NFS export (`svm:/volume` through a data LIF) or an iSCSI
  LUN. Its accessibility, per-host mount state, capacity and read-only flag are DERIVED from the NetApp
  session on every read (SVM/volume/aggregate/node/LIF health, export-policy rules, LUN mapping), never
  stored, so there is no second copy that could drift.
- NFS datastore capacity follows the NetApp volume size. VMFS capacity only grows when the LUN was grown on
  the array AND the host rescanned AND the learner ran "Increase Datastore Capacity" — three separate
  steps, as on a real cluster.
- VMware space accounting (provisioned VMDKs) is pushed back into the NetApp volume's used space, so
  provisioning in vCenter is visible in ONTAP.

SIMULATED, vSphere/ONTAP-shaped behaviour from general knowledge (not compared with a live system). Not
modelled: multipathing policies, NFS 4.1 session trunking, VAAI, vVols, Storage I/O Control, SIOC/SDRS,
iSCSI CHAP, and routing between the ESXi and storage subnets (reachability is judged only by the data LIF
state). Only labs whose slug starts with `na-` or `ontap-` link the two consoles; every other VMware lab
keeps its standalone datastores unchanged.
"""

from __future__ import annotations

import copy
import ipaddress
import json
import time
from typing import Any

NFS_VOLUME = "vol_vmware_nfs"
SAN_VOLUME = "vol_vmware_san"
ESXI_IGROUP = "ig_esxi"
ESXI_POLICY = "pol_vmware"
SAN_LUN = f"/vol/{SAN_VOLUME}/ds01"
NFS_DATASTORE_ID = "ds-02"
VMFS_DATASTORE_ID = "ds-01"

# Seeded sizes: small enough that the two volumes never push aggr1 into an over-commitment alert.
NFS_SIZE_GB, NFS_USED_GB = 800, 520
LUN_SIZE_GB, LUN_USED_GB, SAN_VOLUME_GB = 600, 380, 700

ESXI_HOSTS = [
    {"id": "host-01", "name": "esxi-01.fixitlab.local", "vmk_ip": "192.168.10.11", "iqn": "iqn.1998-01.com.vmware:esxi-01"},
    {"id": "host-02", "name": "esxi-02.fixitlab.local", "vmk_ip": "192.168.10.12", "iqn": "iqn.1998-01.com.vmware:esxi-02"},
]


ARRAY_ID = "netapp-01"  # the company's NetApp array, as the CMDB names it


def linked(slug: str | None, session_id=None) -> bool:
    """True when the datastores of this environment's vCenter are backed by its NetApp session: the NetApp lab series,
    which declare it, and any ungraded environment whose datastores name the array they are on."""
    if (slug or "").lower().startswith(("na-", "ontap-")):
        return True
    return bool(session_id) and backed_by_array(session_id)


def backed_by_array(session_id) -> bool:
    """Both consoles exist here, the lab is not a scored one and a datastore names the array. Nothing is created by
    asking."""
    from apps.itsm.change import is_scored
    from apps.labs.provisioner.simulation import sim_store

    if is_scored(session_id):
        return False
    sim_store._load_engines()  # noqa: SLF001
    vm = (sim_store.load(str(session_id), "vmware") or {}).get("state") or {}
    na = (sim_store.load(str(session_id), "netapp") or {}).get("state")
    if not vm or not na:
        return False
    return any(ds.get("array") == ARRAY_ID for ds in (vm.get("inventory") or {}).get("datastores", []))


def _err(message: str) -> dict:
    return {"ok": False, "error": message}


def _iqns() -> list[str]:
    return [h["iqn"] for h in ESXI_HOSTS]


# ── NetApp side: seed the objects the datastores sit on ─────────────────────

def seed_netapp(na: dict) -> bool:
    """Add the ESXi export policy, igroup, datastore volumes and the VMFS LUN — ONCE per session, so an object the
    learner deletes is never silently re-created. True if anything was added."""
    if na.get("fabric_seeded"):
        return False
    na["fabric_seeded"] = True
    changed = True
    vols = na.setdefault("volumes", [])
    if not any(v["name"] == NFS_VOLUME for v in vols):
        vols.append({"name": NFS_VOLUME, "svm": "svm-prod", "aggregate": "aggr1", "size_gb": NFS_SIZE_GB, "used_gb": NFS_USED_GB,
                     "state": "online", "type": "rw", "policy": ESXI_POLICY})
        changed = True
    if not any(v["name"] == SAN_VOLUME for v in vols):
        vols.append({"name": SAN_VOLUME, "svm": "svm-prod", "aggregate": "aggr1", "size_gb": SAN_VOLUME_GB, "used_gb": LUN_SIZE_GB,
                     "state": "online", "type": "rw", "policy": "default"})
        changed = True
    pols = na.setdefault("export_policies", [])
    if not any(p["svm"] == "svm-prod" and p["name"] == ESXI_POLICY for p in pols):
        pols.append({"svm": "svm-prod", "name": ESXI_POLICY, "rules": [
            {"index": 1, "clientmatch": [h["vmk_ip"] for h in ESXI_HOSTS], "ro": "sys", "rw": "sys",
             "superuser": "sys", "protocol": "nfs"}]})
        changed = True
    igs = na.setdefault("igroups", [])
    if not any(g["name"] == ESXI_IGROUP for g in igs):
        igs.append({"svm": "svm-prod", "name": ESXI_IGROUP, "protocol": "iscsi", "os_type": "vmware",
                    "initiators": _iqns()})
        changed = True
    luns = na.setdefault("luns", [])
    if not any(l["path"] == SAN_LUN for l in luns):
        luns.append({"path": SAN_LUN, "size_gb": LUN_SIZE_GB, "svm": "svm-prod", "mapped": True, "os_type": "vmware",
                     "volume": SAN_VOLUME, "igroups": [ESXI_IGROUP]})
        changed = True
    return changed


def _vol(na: dict, name: str) -> dict | None:
    return next((v for v in na.get("volumes", []) if v.get("name") == name), None)


def _lun(na: dict, path: str) -> dict | None:
    return next((l for l in na.get("luns", []) if l.get("path") == path), None)


def _svm_of(na: dict, name: str) -> dict:
    return next((s for s in na.get("svms", []) if s.get("name") == name), {})


def _matching_rule(na: dict, volume: str, ip_text: str) -> dict | None:
    from .netapp_objects import volume_policy
    pol = volume_policy(na, volume)
    if not pol:
        return None
    ip = ipaddress.ip_address(ip_text)
    for rule in sorted(pol["rules"], key=lambda r: r["index"]):
        for client in rule["clientmatch"]:
            try:
                if ip in ipaddress.ip_network(str(client), strict=False):
                    return rule
            except ValueError:
                continue
    return None


# ── live status of one host against one backing ─────────────────────────────

def nfs_host_status(na: dict, host: dict, volume: str) -> dict:
    from .netapp_engine import _mount_blocker
    blocker = _mount_blocker(na, {"ip": host["vmk_ip"]}, volume, "rw")
    if blocker:
        return {"state": "inaccessible", "reason": blocker.removeprefix("mount: ")}
    rule = _matching_rule(na, volume, host["vmk_ip"])
    if rule and rule.get("superuser") not in ("sys", "any"):
        return {"state": "readonly", "reason": (
            f"export rule {rule['index']} has superuser={rule.get('superuser')} — ESXi accesses NFS as root, "
            "so the datastore mounts but VMs cannot be written")}
    return {"state": "ok", "reason": ""}


def lun_host_status(na: dict, host: dict, path: str, seen: list[str]) -> dict:
    from .netapp_objects import lun_initiators
    from .netapp_storage import lif_usable, volume_unavailable_reason
    lun = _lun(na, path)
    if not lun:
        return {"state": "inaccessible", "reason": f"LUN {path} no longer exists"}
    vol = _vol(na, lun.get("volume") or path.split("/")[2])
    if not vol or vol.get("state") != "online":
        return {"state": "inaccessible", "reason": f"volume {(vol or {}).get('name', '?')} is offline"}
    unavailable = volume_unavailable_reason(na, vol)
    if unavailable:
        return {"state": "inaccessible", "reason": unavailable}
    svm = _svm_of(na, lun.get("svm") or vol.get("svm"))
    if svm.get("state") != "running":
        return {"state": "inaccessible", "reason": f"SVM {svm.get('name')} is {svm.get('state') or 'missing'}"}
    if "iscsi" not in (svm.get("protocols") or []):
        return {"state": "inaccessible", "reason": f"iSCSI is not enabled on SVM {svm.get('name')}"}
    lifs = [n for n in na.get("network_interfaces", []) if n.get("svm") == svm.get("name")]
    if lifs and not any(lif_usable(na, n)[0] for n in lifs):
        return {"state": "inaccessible", "reason": f"no usable iSCSI LIF — {lif_usable(na, lifs[0])[1]}"}
    if host["iqn"] not in set(lun_initiators(na, lun)):
        return {"state": "inaccessible", "reason": (
            f"LUN is not mapped to an initiator group containing {host['iqn']} — all paths down")}
    if path not in seen:
        return {"state": "inaccessible", "reason": "the host has not discovered this LUN — rescan storage adapters"}
    return {"state": "ok", "reason": ""}


# ── VMware side ──────────────────────────────────────────────────────────────

def _fabric(vm_state: dict) -> dict:
    fab = vm_state.setdefault("fabric", {})
    fab.setdefault("seen", {h["id"]: [SAN_LUN] for h in ESXI_HOSTS})
    fab.setdefault("lun_sizes_seen", {SAN_LUN: LUN_SIZE_GB})
    fab.setdefault("setup_done", False)
    fab.setdefault("baseline", {})
    return fab


def _ensure_backing(vm_state: dict) -> None:
    for ds in vm_state.get("datastores", []):
        if ds["id"] == NFS_DATASTORE_ID and not ds.get("backing"):
            ds["backing"] = {"kind": "nfs", "svm": "svm-prod", "volume": NFS_VOLUME, "server": "10.0.10.50",
                             "folder": f"/{NFS_VOLUME}"}
            # Standalone VMware keeps its own numbers; a linked session reports what the array really holds.
            ds["capacity_gb"], ds["free_gb"] = NFS_SIZE_GB, NFS_SIZE_GB - NFS_USED_GB
        elif ds["id"] == VMFS_DATASTORE_ID and not ds.get("backing"):
            ds["backing"] = {"kind": "lun", "svm": "svm-prod", "lun": SAN_LUN}
            ds["capacity_gb"], ds["free_gb"] = LUN_SIZE_GB, LUN_SIZE_GB - LUN_USED_GB


def _host_by_id(hid: str) -> dict | None:
    return next((h for h in ESXI_HOSTS if h["id"] == hid), None)


def esxi_hosts(vm_state: dict) -> list[dict]:
    """The ESXi clients, with any learner-visible override (a reinstalled host has a new IQN)."""
    out = []
    for h in ESXI_HOSTS:
        override = next((x for x in vm_state.get("hosts", []) if x["id"] == h["id"]), {})
        out.append({**h, "iqn": override.get("iqn") or h["iqn"], "name": override.get("name") or h["name"]})
    return out


def reconcile(vm_state: dict, na: dict) -> None:
    """Derive every NetApp-backed datastore (and its VMs) from `na`. Mutates `vm_state`; idempotent."""
    fab = _fabric(vm_state)
    _ensure_backing(vm_state)
    hosts = esxi_hosts(vm_state)
    for h in vm_state.get("hosts", []):
        for e in hosts:
            if e["id"] == h["id"]:
                h["iqn"], h["vmk_ip"] = e["iqn"], e["vmk_ip"]
    for ds in vm_state.get("datastores", []):
        b = ds.get("backing")
        if not b:
            continue
        status: dict[str, dict] = {}
        if b["kind"] == "nfs":
            vol = _vol(na, b["volume"])
            for h in hosts:
                if not vol:
                    status[h["id"]] = {"state": "inaccessible", "reason": f"volume {b['volume']} does not exist"}
                else:
                    status[h["id"]] = nfs_host_status(na, h, b["volume"])
            if vol:
                new_cap = int(vol["size_gb"])
                delta = new_cap - int(ds.get("capacity_gb") or 0)
                if delta:
                    ds["capacity_gb"] = new_cap
                    ds["free_gb"] = max(0, (ds.get("free_gb") or 0) + delta)
                _absorb_array_use(ds, vol)
                b["svm"] = vol.get("svm", b.get("svm"))
        else:
            lun = _lun(na, b["lun"])
            for h in hosts:
                status[h["id"]] = lun_host_status(na, h, b["lun"], fab["seen"].get(h["id"], []))
            ds["lun_size_gb"] = int((lun or {}).get("size_gb") or 0)
            seen_size = int(fab["lun_sizes_seen"].get(b["lun"], ds.get("capacity_gb") or 0))
            ds["expandable_gb"] = max(0, seen_size - int(ds.get("capacity_gb") or 0))
        mounted = [hid for hid, s in status.items() if s["state"] in ("ok", "readonly")]
        ds["host_status"] = status
        ds["mounted_hosts"] = mounted
        ds["hosts"] = mounted if ds["id"] in (NFS_DATASTORE_ID, VMFS_DATASTORE_ID) or ds.get("created_by_fabric") else ds.get("hosts", [])
        ds["accessible"] = bool(mounted)
        ds["read_only"] = bool(mounted) and all(status[h]["state"] == "readonly" for h in mounted)
        reasons = sorted({s["reason"] for s in status.values() if s["reason"]})
        ds["inaccessible_reason"] = "; ".join(reasons)
        full = bool(mounted) and float(ds.get("free_gb") or 0) <= 0
        for vm in vm_state.get("vms", []):
            if vm.get("datastore_id") != ds["id"]:
                continue
            if not mounted:
                vm["storage_state"], vm["storage_note"] = "inaccessible", ds["inaccessible_reason"]
            elif ds["read_only"]:
                vm["storage_state"], vm["storage_note"] = "readonly", ds["inaccessible_reason"]
            elif full and vm.get("power") == "poweredOn":
                vm["storage_state"], vm["storage_note"] = "full", _full_reason(ds)
            else:
                vm.pop("storage_state", None)
                vm.pop("storage_note", None)
    _sync_alarms(vm_state)
    from . import vmware_guest_sync
    vmware_guest_sync.sync(vm_state)


def _absorb_array_use(ds: dict, vol: dict) -> None:
    """Space the array consumed or released since the last read (writes, snapshots, snapshot deletes) changes what
    vCenter reports free. `push_usage` records the figure both sides last agreed on."""
    used = vol.get("used_gb") or 0
    known = ds.get("array_used_gb")
    if known is not None and used != known:
        free = round(min(ds["capacity_gb"], max(0, (ds.get("free_gb") or 0) - (used - known))), 2)
        ds["free_gb"] = int(free) if free == int(free) else free
    ds["array_used_gb"] = used


def _full_reason(ds: dict) -> str:
    return (f"There is no more space on datastore {ds['name']}: the VM is stunned at its next write until space is freed "
            f"or {(ds.get('backing') or {}).get('volume') or 'the backing storage'} is grown")


def _sync_alarms(vm_state: dict) -> None:
    alarms = [a for a in vm_state.get("alarms", []) if not str(a.get("id", "")).startswith("fabric-")]
    for ds in vm_state.get("datastores", []):
        if ds.get("backing") and (not ds.get("accessible") or ds.get("read_only") or len(ds.get("mounted_hosts", [])) < len(ds.get("host_status", {}))):
            alarms.append({
                "id": f"fabric-{ds['id']}", "entity": ds["name"], "entity_type": "datastore", "status": "active",
                "severity": "critical" if not ds.get("accessible") else "warning",
                "name": "Datastore connectivity", "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "message": f"{ds['name']}: {ds.get('inaccessible_reason') or 'degraded'}",
            })
        elif ds.get("backing") and float(ds.get("free_gb") or 0) <= 0:
            alarms.append({
                "id": f"fabric-{ds['id']}", "entity": ds["name"], "entity_type": "datastore", "status": "active",
                "severity": "critical", "name": "Datastore usage on disk",
                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "message": _full_reason(ds),
            })
    vm_state["alarms"] = alarms


def push_usage(vm_state: dict, na: dict) -> None:
    """VMware provisioning → NetApp used space for the NFS volume (VMDKs are files in the volume)."""
    for ds in vm_state.get("datastores", []):
        b = ds.get("backing")
        if b and b["kind"] == "nfs":
            vol = _vol(na, b["volume"])
            if vol:
                used = round(max(0, ds["capacity_gb"] - ds["free_gb"]), 2)
                vol["used_gb"] = ds["array_used_gb"] = int(used) if used == int(used) else used


def devices(vm_state: dict, na: dict) -> list[dict]:
    """Block devices (mapped LUNs) each ESXi host has discovered, with which datastore uses them."""
    fab = _fabric(vm_state)
    used = {(d.get("backing") or {}).get("lun"): d["name"] for d in vm_state.get("datastores", []) if (d.get("backing") or {}).get("kind") == "lun"}
    from .netapp_objects import lun_initiators
    out = []
    for h in esxi_hosts(vm_state):
        for lun in na.get("luns", []):
            if lun.get("os_type") not in ("vmware",) and h["iqn"] not in set(lun_initiators(na, lun)):
                continue
            if h["iqn"] not in set(lun_initiators(na, lun)):
                continue
            seen = lun["path"] in fab["seen"].get(h["id"], [])
            out.append({"host_id": h["id"], "path": lun["path"], "size_gb": int(lun.get("size_gb") or 0),
                        "visible": seen, "datastore": used.get(lun["path"]),
                        "naa": f"naa.600a0980{abs(hash(lun['path'])) & 0xFFFFFFFF:08x}"})
    return out


def exports(na: dict) -> list[dict]:
    """The NFS exports an admin could be told to mount (server = a data LIF of the volume's SVM)."""
    out = []
    for v in na.get("volumes", []):
        if v.get("type") != "rw" or v.get("name") in ("vol_dr_copy",):
            continue
        lifs = [n for n in na.get("network_interfaces", []) if n.get("svm") == v.get("svm")]
        if not lifs:
            continue
        out.append({"server": lifs[0]["address"], "folder": f"/{v['name']}", "volume": v["name"], "svm": v["svm"],
                    "size_gb": v.get("size_gb")})
    return out


def public_view(vm_state: dict, na: dict) -> dict:
    return {"linked": True, "hosts": esxi_hosts(vm_state), "devices": devices(vm_state, na), "exports": exports(na),
            "cluster": (na.get("summary") or {}).get("cluster", "")}


# ── pair refresh (the only place both sessions are loaded together) ──────────

def _dump(x: Any) -> str:
    return json.dumps(x, sort_keys=True, default=str)


def refresh(session_id: str, *, vm_entry: dict | None = None, na_entry: dict | None = None) -> tuple[dict, dict]:
    """Reconcile the VMware and NetApp sessions of one lab and persist whichever changed."""
    from . import engine as vmw
    from . import netapp_engine as nae
    sid = str(session_id)
    na_entry = na_entry or nae._ensure(sid, (vm_entry or {}).get("scenario_slug") or "")
    vm_entry = vm_entry or vmw._ensure_session(sid, na_entry.get("scenario_slug") or "")
    vm_before, na_before = _dump(vm_entry["state"]), _dump(na_entry["state"])
    slug = na_entry.get("scenario_slug") or vm_entry.get("scenario_slug") or ""
    seed_netapp(na_entry["state"])
    _lab_setup(slug, vm_entry["state"], na_entry["state"])
    reconcile(vm_entry["state"], na_entry["state"])
    push_usage(vm_entry["state"], na_entry["state"])
    if _dump(vm_entry["state"]) != vm_before:
        vmw._save_session(sid, vm_entry)
    if _dump(na_entry["state"]) != na_before:
        nae._save(sid, na_entry)
    return vm_entry, na_entry


def _lab_setup(slug: str, vm_state: dict, na: dict) -> None:
    """One-time VMware-side planting for a cross-technology lab (the NetApp side is planted by setup_lab)."""
    fab = _fabric(vm_state)
    if fab["setup_done"]:
        return
    fab["setup_done"] = True
    _ensure_backing(vm_state)
    from .netapp_xt_labs import setup_vmware
    setup_vmware(slug, vm_state, na)


# ── VMware actions that depend on the array ──────────────────────────────────

def _ds(vm_state: dict, ds_id: str | None = None, name: str | None = None) -> dict | None:
    return next((d for d in vm_state.get("datastores", []) if (ds_id and d["id"] == ds_id) or (name and d["name"] == name)), None)


def _writable_check(vm_state: dict, ds_id: str | None) -> dict | None:
    ds = _ds(vm_state, ds_id)
    if not ds or not ds.get("backing"):
        return None
    if not ds.get("accessible"):
        return _err(f"Datastore {ds['name']} is inaccessible: {ds.get('inaccessible_reason')}")
    if ds.get("read_only"):
        return _err(f"Datastore {ds['name']} is read-only: {ds.get('inaccessible_reason')}")
    if float(ds.get("free_gb") or 0) <= 0:
        return _err(_full_reason(ds))
    return None


def handle_vmware_action(entry: dict, action: str, payload: dict, na: dict) -> dict | None:
    """Intercept a VMware action for a linked session. None = let the standalone engine continue."""
    vm_state = entry["state"]
    fab = _fabric(vm_state)

    if action in ("rescan_hba", "rescan_storage"):  # the console's button sends rescan_storage; labs' scripts rescan_hba
        targets = [h for h in esxi_hosts(vm_state) if not (payload.get("host_id") or payload.get("host_name"))
                   or h["id"] == payload.get("host_id") or h["name"] == payload.get("host_name")]
        from .netapp_objects import lun_initiators
        for h in targets:
            mapped = [l["path"] for l in na.get("luns", []) if h["iqn"] in set(lun_initiators(na, l))]
            fab["seen"][h["id"]] = mapped
            for l in na.get("luns", []):
                if l["path"] in mapped:
                    fab["lun_sizes_seen"][l["path"]] = int(l.get("size_gb") or 0)
        reconcile(vm_state, na)
        return None

    if action == "power_on":
        vm = next((v for v in vm_state.get("vms", []) if v["id"] == payload.get("vm_id") or v["name"] == payload.get("vm_name")), None)
        if vm:
            return _writable_check(vm_state, vm.get("datastore_id"))
        return None

    if action == "add_disk":
        vm = next((v for v in vm_state.get("vms", []) if v["id"] == payload.get("vm_id") or v["name"] == payload.get("vm_name")), None)
        ds_id = payload.get("datastore_id") or (vm or {}).get("datastore_id")
        blocked = _writable_check(vm_state, ds_id)
        if blocked:
            return blocked
        ds = _ds(vm_state, ds_id)
        if ds and ds.get("backing"):
            size = max(10, int(payload.get("size_gb") or 100))
            thin = payload.get("thin")
            if thin is None:
                thin = str(payload.get("provisioning", "thin")).lower() != "thick"
            if not thin and size > int(ds["free_gb"]):
                return _err(f"Insufficient space on datastore {ds['name']}: a {size} GB thick disk needs "
                            f"{size} GB but only {ds['free_gb']} GB is free")
        return None

    if action in ("create_vm", "deploy_from_template", "clone_vm"):
        return _writable_check(vm_state, payload.get("datastore_id"))

    if action == "expand_datastore":
        ds = _ds(vm_state, name=payload.get("datastore") or "") or _ds(vm_state, ds_id=payload.get("datastore_id"))
        if not ds or not ds.get("backing"):
            return None
        b = ds["backing"]
        if b["kind"] == "nfs":
            return _err(f"{ds['name']} is an NFS datastore — its capacity is the size of {b['svm']}:{b['volume']}. "
                        "Grow the volume on the NetApp; there is nothing to extend in vCenter.")
        if not ds.get("accessible"):
            return _err(f"Datastore {ds['name']} is inaccessible: {ds.get('inaccessible_reason')}")
        grow = int(ds.get("expandable_gb") or 0)
        if grow <= 0:
            return _err(f"No expandable capacity for {ds['name']}: the backing LUN is {ds.get('lun_size_gb')} GB and "
                        f"the datastore already uses {ds['capacity_gb']} GB. Grow the LUN on the array, then rescan storage adapters.")
        ds["capacity_gb"] = int(ds["capacity_gb"]) + grow
        ds["free_gb"] = int(ds["free_gb"]) + grow
        ds["expandable_gb"] = 0
        vm_state["alarms"] = [a for a in vm_state.get("alarms", []) if a.get("entity") != ds["name"]]
        return {"ok": True, "message": f"{ds['name']} extended by {grow} GB to {ds['capacity_gb']} GB", "_save": True}

    if action == "create_datastore":
        ds_type = str(payload.get("type") or "VMFS").upper()
        if ds_type == "NFS" and (payload.get("server") or payload.get("folder")):
            return _create_nfs(vm_state, payload, na)
        if ds_type == "VMFS" and payload.get("device"):
            return _create_vmfs(vm_state, payload, na)
        if ds_type in ("NFS", "VMFS"):
            return _err("Select the storage first: for NFS give the server and folder, for VMFS pick a device "
                        "that the hosts discovered after a storage rescan.")
        return None

    return None


def _hosts_for(vm_state: dict, payload: dict) -> list[dict]:
    wanted = payload.get("hosts")
    hosts = esxi_hosts(vm_state)
    return [h for h in hosts if not wanted or h["id"] in wanted]


def _new_ds(name: str, ds_type: str, capacity: int, hosts: list[str], backing: dict) -> dict:
    return {"id": f"ds-{name.lower().replace(' ', '-')}-{int(time.time()) % 100000}", "name": name, "type": ds_type,
            "version": "VMFS 6.82" if ds_type == "VMFS" else "NFS 3", "capacity_gb": capacity, "free_gb": capacity,
            "accessible": True, "hosts": hosts, "vms": [], "backing": backing, "created_by_fabric": True}


def _create_nfs(vm_state: dict, payload: dict, na: dict) -> dict:
    name = (payload.get("name") or "").strip()
    server, folder = (payload.get("server") or "").strip(), (payload.get("folder") or "").strip()
    if not name:
        return _err("Datastore name is required")
    if _ds(vm_state, name=name):
        return _err(f"Datastore '{name}' already exists")
    if not server or not folder:
        return _err("Both the NFS server and the folder are required")
    lif = next((n for n in na.get("network_interfaces", []) if n.get("address") == server), None)
    if not lif:
        return _err(f"NFS mount {server}:{folder} failed: unable to connect to NFS server {server} (no data LIF has that address)")
    vol = _vol(na, folder.strip("/").removeprefix("vol/"))
    if not vol or vol.get("svm") != lif.get("svm"):
        return _err(f"NFS mount {server}:{folder} failed: the mount request was denied by the NFS server — "
                    f"check that {folder} is exported by {lif.get('svm')}")
    if any((d.get("backing") or {}).get("volume") == vol["name"] for d in vm_state["datastores"]):
        return _err(f"{vol['name']} is already mounted as another datastore")
    hosts = _hosts_for(vm_state, payload)
    for h in hosts:
        st = nfs_host_status(na, h, vol["name"])
        if st["state"] == "inaccessible":
            return _err(f"NFS mount {server}:{folder} failed on {h['name']}: {st['reason']}")
    ds = _new_ds(name, "NFS", int(vol["size_gb"]), [h["id"] for h in hosts],
                 {"kind": "nfs", "svm": vol["svm"], "volume": vol["name"], "server": server, "folder": folder})
    ds["free_gb"] = max(0, int(vol["size_gb"]) - int(vol.get("used_gb") or 0))
    vm_state["datastores"].append(ds)
    return {"ok": True, "message": f"NFS datastore '{name}' mounted from {server}:{folder}", "datastore_id": ds["id"], "_save": True}


def _create_vmfs(vm_state: dict, payload: dict, na: dict) -> dict:
    name = (payload.get("name") or "").strip()
    path = payload.get("device") or ""
    if not name:
        return _err("Datastore name is required")
    if _ds(vm_state, name=name):
        return _err(f"Datastore '{name}' already exists")
    fab = _fabric(vm_state)
    lun = _lun(na, path)
    hosts = _hosts_for(vm_state, payload)
    for h in hosts:
        if path not in fab["seen"].get(h["id"], []) or not lun:
            return _err(f"No VMFS-capable device {path} is visible on {h['name']}: map the LUN to the host's "
                        "initiator group on the array, then rescan storage adapters")
    if any((d.get("backing") or {}).get("lun") == path for d in vm_state["datastores"]):
        return _err(f"Device {path} already hosts a VMFS datastore")
    ds = _new_ds(name, "VMFS", int(lun["size_gb"]), [h["id"] for h in hosts], {"kind": "lun", "svm": lun.get("svm", "svm-prod"), "lun": path})
    ds["lun_size_gb"] = int(lun["size_gb"])
    ds["expandable_gb"] = 0
    vm_state["datastores"].append(ds)
    return {"ok": True, "message": f"VMFS datastore '{name}' created on {path}", "datastore_id": ds["id"], "_save": True}


# ── NetApp-side view of what VMware consumes ─────────────────────────────────

def netapp_view(vm_state: dict, na: dict) -> dict:
    """What the NetApp console shows under 'VMware connections' (live; nothing here is stored)."""
    fab = _fabric(vm_state)
    from .netapp_objects import lun_initiators
    hosts = []
    for h in esxi_hosts(vm_state):
        mapped = [l["path"] for l in na.get("luns", []) if h["iqn"] in set(lun_initiators(na, l))]
        hosts.append({"id": h["id"], "name": h["name"], "ip": h["vmk_ip"], "iqn": h["iqn"],
                      "in_igroup": any(h["iqn"] in g.get("initiators", []) for g in na.get("igroups", [])),
                      "luns": mapped, "discovered": fab["seen"].get(h["id"], [])})
    stores = []
    for ds in vm_state.get("datastores", []):
        b = ds.get("backing")
        if not b:
            continue
        vms = [{"name": v["name"], "power": v.get("power"), "storage_state": v.get("storage_state") or "ok"}
               for v in vm_state.get("vms", []) if v.get("datastore_id") == ds["id"]]
        stores.append({"name": ds["name"], "type": ds["type"], "backing": b, "accessible": ds.get("accessible"),
                       "read_only": ds.get("read_only"), "capacity_gb": ds.get("capacity_gb"), "free_gb": ds.get("free_gb"),
                       "reason": ds.get("inaccessible_reason", ""), "vms": vms,
                       "mounted_hosts": ds.get("mounted_hosts", []), "host_status": ds.get("host_status", {})})
    return {"hosts": hosts, "datastores": stores}


def consumers(vm_state: dict, na: dict) -> dict[str, list[str]]:
    """object name (volume or LUN path) → human-readable VMware consumers."""
    out: dict[str, list[str]] = {}
    for ds in vm_state.get("datastores", []):
        b = ds.get("backing")
        if not b:
            continue
        nvm = sum(1 for v in vm_state.get("vms", []) if v.get("datastore_id") == ds["id"])
        text = f"VMware datastore {ds['name']} ({nvm} VM{'s' if nvm != 1 else ''})"
        if b["kind"] == "nfs":
            out.setdefault(b["volume"], []).append(text)
        else:
            out.setdefault(b["lun"], []).append(text)
            lun = _lun(na, b["lun"])
            if lun:
                out.setdefault(lun.get("volume") or b["lun"].split("/")[2], []).append(text)
    return out


def attach_view(session_id: str, na_entry: dict, *, with_inventory: bool = True) -> dict:
    """A copy of the NetApp state carrying `vmware` (the live, reconciled VMware view) for graders and the console."""
    vm_entry, na_entry = refresh(session_id, na_entry=na_entry)
    vm_state = copy.deepcopy(vm_entry["state"])
    out = dict(copy.deepcopy(na_entry["state"]))
    view = netapp_view(vm_state, out)
    if with_inventory:
        view["inventory"] = vm_state
    out["vmware"] = view
    return out


def finish_view(vm_state: dict, na: dict) -> None:
    """Expose the fabric view next to the inventory. (`warning` stays a pure capacity flag; connectivity is `accessible`.)"""
    fab = vm_state.setdefault("fabric", {})
    fab.update(public_view(vm_state, na))
    fab["netapp"] = netapp_view(vm_state, na)


# ── NetApp actions owned by the fabric ───────────────────────────────────────

def apply_fabric_action(na: dict, action: str, p: dict) -> dict | None:
    if action != "resize_lun":
        return None
    path = p.get("path") or ""
    lun = _lun(na, path)
    if not lun:
        return _err(f"LUN {path} not found")
    try:
        new_size = int(p.get("size_gb"))
    except (TypeError, ValueError):
        return _err("A new size in GB is required")
    cur = int(lun.get("size_gb") or 0)
    if new_size == cur:
        return _err("The new size equals the current size")
    vol = _vol(na, lun.get("volume") or path.split("/")[2])
    if not vol:
        return _err("Containing volume not found")
    others = sum(int(l.get("size_gb") or 0) for l in na.get("luns", []) if l is not lun and (l.get("volume") or l["path"].split("/")[2]) == vol["name"])
    if new_size > cur and new_size + others > int(vol["size_gb"]):
        return _err(f"Cannot grow {path} to {new_size}GB: volume {vol['name']} is {vol['size_gb']}GB and cannot hold it — grow the volume first")
    if new_size < cur:
        return _err("Shrinking a LUN that holds a VMFS datastore would destroy data; ONTAP refuses without -force")
    lun["size_gb"] = new_size
    return {"ok": True, "message": f"LUN {path} resized to {new_size}GB — hosts must rescan to see the new size"}
