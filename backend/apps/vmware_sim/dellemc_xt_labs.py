"""Cross-technology labs: PowerMax storage serving the VMware cluster, graded on BOTH consoles' live state.

Every fact graded is derived (datastore accessibility, capacity and mount state come from `fabric_dell.reconcile`,
which reads the Dell session), so a learner cannot satisfy a task by editing only one side. Predicates receive
`state["vmware"]` (the live VMware view attached by the engine) and fail CLOSED when it is missing.
"""

from __future__ import annotations

from . import dellemc_model as dm
from . import fabric_dell as fd

DS = "datastore-ssd-01"
GROW_TO_GB = 900
NEW_VOL_GB = 500
GUEST_DISK_GB = 100


def _vmw(s: dict) -> dict:
    return s.get("vmware") or {}


def _inv(s: dict) -> dict:
    return _vmw(s).get("inventory") or {}


def _store(s: dict, name: str = DS) -> dict:
    return next((d for d in _inv(s).get("datastores", []) if d["name"] == name), {})


def _yes(cond: bool, missing: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, missing)


def _need_vmware(s: dict) -> tuple[bool, str] | None:
    return None if _vmw(s) else (False, "the VMware side of this lab is not available yet — open the VMware console once")


def _esxi_names() -> set[str]:
    return {h["dell"] for h in fd.ESXI_HOSTS}


# ── A. one ESXi host lost its masking view ──────────────────────────────────

def _s_partial(st):
    fd.seed_dell(st)
    st["masking_views"] = [x for x in st["masking_views"] if x["name"] != "MV_esxi-02"]
    st["host_scans"]["esxi-02"] = []


def _t_view(s):
    return _yes(any(x["host"] == "esxi-02" and x["storage_group"] == fd.SG for x in s["masking_views"]), "esxi-02 is in no masking view for SG_esxi_prod")


def _t_online(s):
    blocked = _need_vmware(s)
    if blocked:
        return blocked
    ds = _store(s)
    bad = [h for h, st in ds.get("host_status", {}).items() if st["state"] != "ok"]
    return _yes(bool(ds) and not bad, f"{DS} is not fully available: {ds.get('inaccessible_reason') or 'unknown'}")


# ── B. extend a VMFS datastore ──────────────────────────────────────────────

def _s_extend(st):
    fd.seed_dell(st)
    dm.volume(st, fd.VOLUME)["allocated_gb"] = 564


def _t_volume(s):
    size = int((dm.volume(s, fd.VOLUME) or {}).get("size_gb") or 0)
    return _yes(size >= GROW_TO_GB, f"volume {fd.VOLUME} is {size} GB; the datastore needs it at {GROW_TO_GB} GB")


def _t_extend(s):
    blocked = _need_vmware(s)
    if blocked:
        return blocked
    ds = _store(s)
    cap = int(ds.get("capacity_gb") or 0)
    if cap >= GROW_TO_GB:
        return True, ""
    exp = int(ds.get("expandable_gb") or 0)
    if exp:
        return False, f"vCenter sees {exp} GB of expandable space on the device but the datastore still has {cap} GB — extend it"
    return False, f"{DS} still has {cap} GB; the hosts must rediscover the larger volume and the datastore must be extended"


# ── C. brand-new datastore end to end ───────────────────────────────────────

def _new_volume(s: dict) -> dict | None:
    seeded = {"0001", "0002", "0003", "0004", fd.VOLUME}
    return next((v for v in s["volumes"] if v["id"] not in seeded and v["size_gb"] == NEW_VOL_GB and any(v["id"] in g["volumes"] for g in s["storage_groups"] if g["name"] != fd.SG)), None)


def _s_new(st):
    fd.seed_dell(st)


def _t_new_vol(s):
    return _yes(_new_volume(s) is not None, f"no new {NEW_VOL_GB} GB volume exists in its own storage group yet")


def _t_mask(s):
    v = _new_volume(s)
    if not v:
        return False, "create the volume first"
    for h in fd.ESXI_HOSTS:
        if not any(x["volume"] == v["id"] for x in dm.host_view(s, h["dell"])["luns"]):
            return False, f"{h['dell']} does not see volume {v['id']}: {(dm.host_view(s, h['dell'])['blockers'] or ['no masking view'])[0]}"
    for h in s["hosts"]:
        if h["name"] not in _esxi_names() and any(x["volume"] == v["id"] for x in dm.host_view(s, h["name"])["luns"]):
            return False, f"{h['name']} must not see the datastore volume"
    return True, ""


def _new_store(s: dict) -> dict:
    v = _new_volume(s)
    return next((d for d in _inv(s).get("datastores", []) if v and (d.get("backing") or {}).get("lun") == v["id"]), {})


def _t_ds(s):
    blocked = _need_vmware(s)
    if blocked:
        return blocked
    ds = _new_store(s)
    if not ds:
        return False, "no VMFS datastore uses the new volume yet (mask it, rescan the hosts, then create the datastore)"
    return _yes(bool(ds.get("accessible")) and len(ds.get("mounted_hosts", [])) == len(fd.ESXI_HOSTS), "the new datastore is not mounted on both hosts")


def _api(s: dict) -> dict:
    return next((v for v in _inv(s).get("vms", []) if v["name"] == "api-prod-01"), {})


def _t_disk(s):
    ds = _new_store(s)
    if not ds:
        return False, "create the datastore first"
    ok = any(d.get("datastore_id") == ds["id"] and int(d.get("capacity_gb") or 0) >= GUEST_DISK_GB for d in _api(s).get("disks") or [])
    return _yes(ok, f"api-prod-01 has no {GUEST_DISK_GB} GB disk on {ds['name']}")


def _t_guest(s):
    ok, why = _t_disk(s)
    if not ok:
        return False, why
    return _yes(bool(_api(s).get("guest_disk_visible")), "the guest has not discovered the new disk yet — rescan the SCSI bus inside api-prod-01")


def _intact(s: dict) -> tuple[bool, str]:
    web = dm.host_view(s, "web01")
    return _yes(bool(web["luns"]) and dm.find(s["masking_views"], "name", "MV_web01") is not None, "web01 lost its LUNs")


LABS = {
    "dellemc-vmware-datastore-partial": {"setup": _s_partial, "tasks": [
        ("view", "esxi-02 is in a masking view for SG_esxi_prod", "Recreate the masking view that presents SG_esxi_prod to esxi-02", _t_view),
        ("online", "datastore-ssd-01 is accessible from both ESXi hosts", "Rescan the host in vCenter and confirm the datastore is back on both hosts", _t_online),
    ], "constraints": [_intact]},
    "dellemc-vmware-extend-datastore": {"setup": _s_extend, "tasks": [
        ("volume", "Volume 0E01 is 900 GB", "Expand volume 0E01 on the array to 900 GB", _t_volume),
        ("extend", "datastore-ssd-01 is 900 GB in vCenter", "Rescan the hosts and extend datastore-ssd-01 onto the larger volume", _t_extend),
    ], "constraints": [_intact]},
    "dellemc-vmware-new-datastore": {"setup": _s_new, "tasks": [
        ("volume", "A 500 GB volume exists in its own storage group", "Create a storage group and a 500 GB volume for the finance datastore", _t_new_vol),
        ("mask", "Both ESXi hosts see the volume and nothing else does", "Present the storage group to both ESXi hosts with masking views", _t_mask),
        ("datastore", "A VMFS datastore on the volume is mounted on both hosts", "Rescan the hosts and create a VMFS datastore on the new volume", _t_ds),
        ("disk", "api-prod-01 has a 100 GB disk on the new datastore", "Give api-prod-01 a 100 GB disk on the new datastore", _t_disk),
        ("guest", "The guest of api-prod-01 can see the new disk", "Make the guest discover the new disk", _t_guest),
    ], "constraints": [_intact]},
}


def setup_vmware(slug: str, vm: dict, dell: dict) -> None:
    slug = (slug or "").lower()
    ds = {d["id"]: d for d in vm.get("datastores", [])}
    if slug == "dellemc-vmware-extend-datastore" and "ds-01" in ds:
        ds["ds-01"]["free_gb"] = 36
    elif slug == "dellemc-vmware-new-datastore":
        api = next((v for v in vm.get("vms", []) if v["name"] == "api-prod-01"), None)
        if api:
            api["power"], api["tools"] = "poweredOn", "ok"


TITLES = {
    "dellemc-vmware-datastore-partial": "datastore-ssd-01 Is Only Partly Accessible After a Cleanup",
    "dellemc-vmware-extend-datastore": "datastore-ssd-01 Is Almost Full and Needs 300 GB More",
    "dellemc-vmware-new-datastore": "Provision a New PowerMax Datastore for the Finance VM",
}
SYMPTOMS = {
    "dellemc-vmware-datastore-partial": "vCenter shows datastore-ssd-01 connected to esxi-01 only, and VMs on esxi-02 cannot use it. The storage team cleaned up masking views yesterday.",
    "dellemc-vmware-extend-datastore": "datastore-ssd-01 is 94% full and vCenter raises a capacity alarm. The VMs on it must keep running while it grows by at least 300 GB.",
    "dellemc-vmware-new-datastore": "The finance team needs a 100 GB disk for api-prod-01 on its own datastore. The ESXi hosts are zoned to the array's PG_esx ports, and there is no volume yet.",
}
OBJECTIVES = {
    "dellemc-vmware-datastore-partial": "datastore-ssd-01 is accessible from both ESXi hosts again.",
    "dellemc-vmware-extend-datastore": "datastore-ssd-01 has grown by at least 300 GB with every host still connected.",
    "dellemc-vmware-new-datastore": "api-prod-01 uses a new 100 GB disk from a new datastore and its guest can see it.",
}
