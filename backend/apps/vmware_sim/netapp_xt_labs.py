"""Cross-technology labs: NetApp storage serving the VMware cluster, graded on BOTH consoles' live state.

Every fact graded here is derived: datastore accessibility, capacity and mount state come from
`fabric.reconcile` (which reads the NetApp session), so a learner cannot satisfy a task by editing only one
side. The NetApp validators receive `state["vmware"]` (the live VMware view attached by the engine) and fail
CLOSED when it is missing.
"""

from __future__ import annotations

from . import fabric
from .netapp_objects import evaluate_export, lun_initiators, volume_policy, world_open

FIN_VOLUME = "vol_vmware_fin"
NFS_DS = "datastore-nfs-01"
VMFS_DS = "datastore-ssd-01"
OLD_ESXI2_IQN = "iqn.1998-01.com.vmware:esxi-02-old"
NEW_ESXI2_IQN = "iqn.1998-01.com.vmware:esxi-02-r2"


def _vmw(s: dict) -> dict:
    return s.get("vmware") or {}


def _store(s: dict, name: str) -> dict:
    return next((d for d in _vmw(s).get("datastores", []) if d["name"] == name), {})


def _vm_disks(s: dict, vm_name: str) -> list[dict]:
    inv = _vmw(s).get("inventory") or {}
    vm = next((v for v in inv.get("vms", []) if v["name"] == vm_name), {})
    return vm.get("disks") or []


def _vm(s: dict, vm_name: str) -> dict:
    inv = _vmw(s).get("inventory") or {}
    return next((v for v in inv.get("vms", []) if v["name"] == vm_name), {})


def _yes(cond: bool, missing: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, missing)


def _vol(s: dict, name: str) -> dict:
    return next((v for v in s.get("volumes", []) if v["name"] == name), {})


def _lun(s: dict, path: str) -> dict:
    return next((l for l in s.get("luns", []) if l["path"] == path), {})


def _needs_vmware(s: dict) -> tuple[bool, str] | None:
    return None if _vmw(s) else (False, "the VMware side of this lab is not available yet — open the VMware console once")


def _free_pct(ds: dict) -> float:
    cap = float(ds.get("capacity_gb") or 0)
    return float(ds.get("free_gb") or 0) / cap * 100 if cap else 0.0


# ── A. NFS datastore inaccessible after an export-policy cleanup ─────────────

def _setup_nfs_denied(state: dict) -> None:
    fabric.seed_netapp(state)
    pol = volume_policy(state, fabric.NFS_VOLUME)
    pol["rules"] = [{"index": 1, "clientmatch": ["10.0.0.0/24"], "ro": "sys", "rw": "sys", "superuser": "none", "protocol": "nfs"}]
    state["goal"] = {"title": "datastore-nfs-01 inaccessible", "objective": "Make datastore-nfs-01 accessible and writable on both ESXi hosts."}
    state["broken"] = {}


def _esxi_ips() -> list[str]:
    return [h["vmk_ip"] for h in fabric.ESXI_HOSTS]


def _nfs_denied_grant(s: dict) -> tuple[bool, str]:
    pol = volume_policy(s, fabric.NFS_VOLUME) or {"rules": []}
    for ip in _esxi_ips():
        ok, why = evaluate_export(s, fabric.NFS_VOLUME, ip, "rw")
        if not ok:
            return False, f"{ip} is still refused by {fabric.ESXI_POLICY}: {why}"
    if any(world_open(r["clientmatch"]) for r in pol["rules"]):
        return False, "a rule is open to the whole network — scope it to the ESXi hosts"
    return True, ""


def _nfs_denied_root(s: dict) -> tuple[bool, str]:
    for ip in _esxi_ips():
        rule = fabric._matching_rule(s, fabric.NFS_VOLUME, ip)
        if not rule:
            return False, f"no rule matches {ip}"
        if rule.get("superuser") not in ("sys", "any"):
            return False, f"the rule that matches {ip} has superuser={rule.get('superuser')}; ESXi mounts NFS as root"
    return True, ""


def _nfs_denied_online(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    ds = _store(s, NFS_DS)
    if not ds:
        return False, f"{NFS_DS} is missing from vCenter"
    if not ds.get("accessible"):
        return False, f"{NFS_DS} is still inaccessible in vCenter: {ds.get('reason')}"
    bad = [h for h, st in ds.get("host_status", {}).items() if st["state"] != "ok"]
    return _yes(not bad, f"{NFS_DS} is not fully available on {', '.join(bad)}: {ds.get('reason')}")


def _validate_nfs_denied(s: dict) -> tuple[bool, str]:
    for fn in (_nfs_denied_grant, _nfs_denied_root, _nfs_denied_online):
        ok, why = fn(s)
        if not ok:
            return False, why
    return True, "datastore-nfs-01 is accessible and writable on both ESXi hosts"


# ── B. NFS datastore full: grow the volume, then use the space ───────────────

GROW_TO_GB = 1200
NEW_DISK_GB = 200


def _setup_nfs_full(state: dict) -> None:
    fabric.seed_netapp(state)
    _vol(state, fabric.NFS_VOLUME)["used_gb"] = 760
    state["goal"] = {"title": "datastore-nfs-01 full", "objective": "Add a 200 GB disk to db-prod-01 with the datastore keeping 20% free."}
    state["broken"] = {}


def _nfs_full_grow(s: dict) -> tuple[bool, str]:
    size = int(_vol(s, fabric.NFS_VOLUME).get("size_gb") or 0)
    return _yes(size >= GROW_TO_GB, f"{fabric.NFS_VOLUME} is {size} GB; a {NEW_DISK_GB} GB disk plus 20% headroom needs about {GROW_TO_GB} GB")


def _nfs_full_disk(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    inv = _vmw(s).get("inventory") or {}
    base = int(((inv.get("fabric") or {}).get("baseline") or {}).get("db_disk_gb") or 0)
    vm = _vm(s, "db-prod-01")
    grown = int(vm.get("disk_gb") or 0) - base
    on_ds = any(d.get("datastore_id") == "ds-02" and int(d.get("capacity_gb") or 0) >= NEW_DISK_GB and d.get("scsi_unit")
                for d in _vm_disks(s, "db-prod-01"))
    return _yes(grown >= NEW_DISK_GB and on_ds, f"db-prod-01 has no new {NEW_DISK_GB} GB disk on {NFS_DS} yet")


def _validate_nfs_full(s: dict) -> tuple[bool, str]:
    ok, why = _nfs_full_grow(s)
    if not ok:
        return False, why
    ok, why = _nfs_full_disk(s)
    if not ok:
        return False, why
    ds = _store(s, NFS_DS)
    if _free_pct(ds) < 20:
        return False, f"{NFS_DS} has only {round(_free_pct(ds))}% free after the new disk — keep at least 20%"
    if not ds.get("accessible"):
        return False, f"{NFS_DS} is not accessible"
    return True, "the new disk exists and datastore-nfs-01 keeps its headroom"


# ── C. VMFS datastore full: grow volume → LUN → rescan → extend ──────────────

LUN_GROW_TO_GB = 900


def _setup_vmfs_extend(state: dict) -> None:
    fabric.seed_netapp(state)
    state["goal"] = {"title": "datastore-ssd-01 almost full", "objective": "datastore-ssd-01 has at least 300 GB more capacity."}
    state["broken"] = {}


def _vmfs_volume(s: dict) -> tuple[bool, str]:
    size = int(_vol(s, fabric.SAN_VOLUME).get("size_gb") or 0)
    return _yes(size >= LUN_GROW_TO_GB, f"{fabric.SAN_VOLUME} is {size} GB and cannot hold a {LUN_GROW_TO_GB} GB LUN")


def _vmfs_lun(s: dict) -> tuple[bool, str]:
    size = int(_lun(s, fabric.SAN_LUN).get("size_gb") or 0)
    return _yes(size >= LUN_GROW_TO_GB, f"the LUN is {size} GB; the datastore needs it at {LUN_GROW_TO_GB} GB")


def _vmfs_capacity(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    ds = _store(s, VMFS_DS)
    cap = int(ds.get("capacity_gb") or 0)
    if cap >= LUN_GROW_TO_GB:
        return True, ""
    exp = int((next((d for d in (_vmw(s).get("inventory") or {}).get("datastores", []) if d["name"] == VMFS_DS), {})).get("expandable_gb") or 0)
    if exp:
        return False, f"vCenter sees {exp} GB of expandable space on the LUN but the datastore still has {cap} GB — extend it"
    return False, f"{VMFS_DS} still has {cap} GB; the hosts must see the larger LUN and the datastore must be extended"


def _validate_vmfs_extend(s: dict) -> tuple[bool, str]:
    for fn in (_vmfs_volume, _vmfs_lun, _vmfs_capacity):
        ok, why = fn(s)
        if not ok:
            return False, why
    if not _store(s, VMFS_DS).get("accessible"):
        return False, f"{VMFS_DS} is not accessible"
    return True, "datastore-ssd-01 grew onto the larger LUN"


# ── D. New SAN datastore, end to end, visible in the guest ───────────────────

NEW_LUN_GB = 500
GUEST_DISK_GB = 100


def _fin_lun(s: dict) -> dict | None:
    return next((l for l in s.get("luns", []) if (l.get("volume") or l["path"].split("/")[2]) == FIN_VOLUME), None)


def _setup_new_datastore(state: dict) -> None:
    fabric.seed_netapp(state)
    state["volumes"].append({"name": FIN_VOLUME, "svm": "svm-prod", "aggregate": "aggr1", "size_gb": 1000, "used_gb": 0,
                             "state": "online", "type": "rw", "policy": "default"})
    state["goal"] = {"title": "New finance datastore", "objective": "api-prod-01 uses a new 100 GB disk from a new datastore and sees it in the guest."}
    state["broken"] = {}


def _new_lun(s: dict) -> tuple[bool, str]:
    lun = _fin_lun(s)
    if not lun:
        return False, f"no LUN exists in {FIN_VOLUME} yet"
    if int(lun.get("size_gb") or 0) < NEW_LUN_GB:
        return False, f"{lun['path']} is {lun.get('size_gb')} GB; the finance datastore needs {NEW_LUN_GB} GB"
    if lun.get("os_type") != "vmware":
        return False, f"{lun['path']} has OS type {lun.get('os_type')}; a VMFS LUN must be type vmware"
    return True, ""


def _new_map(s: dict) -> tuple[bool, str]:
    lun = _fin_lun(s)
    if not lun:
        return False, "create the LUN first"
    inits = lun_initiators(s, lun)
    missing = [h["name"] for h in _esxi_current(s) if h["iqn"] not in inits]
    if missing:
        return False, f"{lun['path']} is not mapped to {', '.join(missing)}"
    extra = [i for i in inits if i not in {h["iqn"] for h in _esxi_current(s)}]
    return _yes(not extra, f"the LUN is also visible to {extra[0] if extra else ''}; only the ESXi hosts may see a VMFS LUN")


def _esxi_current(s: dict) -> list[dict]:
    inv = _vmw(s).get("inventory") or {}
    return fabric.esxi_hosts(inv) if inv else fabric.ESXI_HOSTS


def _new_store(s: dict) -> dict:
    lun = _fin_lun(s)
    if not lun:
        return {}
    inv = _vmw(s).get("inventory") or {}
    return next((d for d in inv.get("datastores", []) if (d.get("backing") or {}).get("lun") == lun["path"]), {})


def _new_datastore(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    ds = _new_store(s)
    if not ds:
        return False, "no VMFS datastore uses the new LUN yet (map it, rescan storage adapters, then create the datastore)"
    return _yes(bool(ds.get("accessible")) and len(ds.get("mounted_hosts", [])) == len(fabric.ESXI_HOSTS), "the new datastore is not mounted on both hosts")


def _new_disk(s: dict) -> tuple[bool, str]:
    ds = _new_store(s)
    if not ds:
        return False, "create the datastore first"
    disks = [d for d in _vm_disks(s, "api-prod-01") if d.get("datastore_id") == ds["id"] and int(d.get("capacity_gb") or 0) >= GUEST_DISK_GB]
    return _yes(bool(disks), f"api-prod-01 has no {GUEST_DISK_GB} GB disk on {ds['name']}")


def _new_guest(s: dict) -> tuple[bool, str]:
    ok, why = _new_disk(s)
    if not ok:
        return False, why
    vm = _vm(s, "api-prod-01")
    return _yes(bool(vm.get("guest_disk_visible")), "the guest has not discovered the new disk yet — rescan the SCSI bus inside api-prod-01")


def _new_use(s: dict) -> tuple[bool, str]:
    ok, why = _new_guest(s)
    if not ok:
        return False, why
    ds = _new_store(s)
    mine = {d["id"] for d in _vm_disks(s, "api-prod-01") if d.get("datastore_id") == ds.get("id")}
    guest = _vm(s, "api-prod-01").get("guest") or {}
    used = [d for d in guest.get("disks", []) if d.get("vmdk") in mine and d.get("fs") and d.get("mounted_on") == "/data"]
    return _yes(bool(used), "the guest sees the new disk but it is not usable — create a filesystem on it and mount it at /data inside api-prod-01")


def _validate_new_datastore(s: dict) -> tuple[bool, str]:
    for fn in (_new_lun, _new_map, _new_datastore, _new_disk, _new_guest, _new_use):
        ok, why = fn(s)
        if not ok:
            return False, why
    return True, "the finance datastore is live and api-prod-01 uses its new disk at /data"


# ── E. A reinstalled ESXi host has a new IQN ─────────────────────────────────

def _setup_initiator_missing(state: dict) -> None:
    fabric.seed_netapp(state)
    ig = next(g for g in state["igroups"] if g["name"] == fabric.ESXI_IGROUP)
    ig["initiators"] = [fabric.ESXI_HOSTS[0]["iqn"], OLD_ESXI2_IQN]
    state["goal"] = {"title": "esxi-02 lost datastore-ssd-01", "objective": "datastore-ssd-01 is accessible from both ESXi hosts and the initiator group holds only live hosts."}
    state["broken"] = {}


def _ig(s: dict) -> dict:
    return next((g for g in s.get("igroups", []) if g["name"] == fabric.ESXI_IGROUP), {})


def _live_iqns(s: dict) -> set[str]:
    return {h["iqn"] for h in _esxi_current(s)}


def _init_added(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    missing = _live_iqns(s) - set(_ig(s).get("initiators", []))
    return _yes(not missing, f"{fabric.ESXI_IGROUP} does not contain {sorted(missing)[0] if missing else ''} — the host cannot log in")


def _init_clean(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    stale = set(_ig(s).get("initiators", [])) - _live_iqns(s)
    return _yes(not stale, f"{fabric.ESXI_IGROUP} still lists {sorted(stale)[0] if stale else ''}, which belongs to no live host")


def _init_online(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    ds = _store(s, VMFS_DS)
    bad = [h for h, st in ds.get("host_status", {}).items() if st["state"] != "ok"]
    return _yes(bool(ds) and not bad, f"{VMFS_DS} is not accessible from {', '.join(bad) or 'both hosts'}: {ds.get('reason')}")


def _validate_initiator_missing(s: dict) -> tuple[bool, str]:
    for fn in (_init_added, _init_clean, _init_online):
        ok, why = fn(s)
        if not ok:
            return False, why
    return True, "both ESXi hosts see datastore-ssd-01 and the initiator group is clean"


# ── F. The array takes a datastore away from a running guest ─────────────────

GIO_VM = "api-prod-01"
GIO_FILE = "/data/recovery-check"


def _setup_guest_io(state: dict) -> None:
    fabric.seed_netapp(state)
    _vol(state, fabric.SAN_VOLUME)["state"] = "offline"
    state["goal"] = {"title": "api-prod-01 reports I/O errors on /data",
                     "objective": "The datastore under api-prod-01 is back and the guest can write to /data again."}
    state["broken"] = {}


def _gio_volume(s: dict) -> tuple[bool, str]:
    st = _vol(s, fabric.SAN_VOLUME).get("state")
    return _yes(st == "online", f"{fabric.SAN_VOLUME} is {st or 'missing'} on the array, so the LUN under datastore-ssd-01 is unavailable")


def _gio_datastore(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    ds = _store(s, VMFS_DS)
    bad = [h for h, st in ds.get("host_status", {}).items() if st["state"] != "ok"]
    return _yes(bool(ds) and not bad and not ds.get("read_only"), f"{VMFS_DS} is not accessible from {', '.join(bad) or 'the hosts'}: {ds.get('reason')}")


def _gio_guest(s: dict) -> tuple[bool, str]:
    ok, why = _gio_datastore(s)
    if not ok:
        return False, why
    guest = _vm(s, GIO_VM).get("guest") or {}
    data = next((d for d in guest.get("disks", []) if d.get("mounted_on") == "/data"), {})
    if data.get("io") != "ok":
        return False, "/data in the guest still reports I/O errors — the guest has not seen the datastore return"
    return _yes(GIO_FILE in (guest.get("files") or {}), f"prove the volume works from the guest: create {GIO_FILE} on /data in {GIO_VM}")


def _validate_guest_io(s: dict) -> tuple[bool, str]:
    for fn in (_gio_volume, _gio_datastore, _gio_guest):
        ok, why = fn(s)
        if not ok:
            return False, why
    return True, "the datastore is back and api-prod-01 can write to /data"


# ── VMware-side planting (applied once by fabric._lab_setup) ─────────────────

def setup_vmware(slug: str, vm: dict, na: dict) -> None:
    slug = (slug or "").lower()
    ds = {d["id"]: d for d in vm.get("datastores", [])}
    fab = vm.setdefault("fabric", {})
    if slug == "na-vmware-nfs-datastore-full" and "ds-02" in ds:
        ds["ds-02"]["free_gb"] = 40
        db = next((v for v in vm.get("vms", []) if v["name"] == "db-prod-01"), None)
        fab.setdefault("baseline", {})["db_disk_gb"] = int((db or {}).get("disk_gb") or 0)
    elif slug == "na-vmware-snapshots-fill-datastore" and "ds-02" in ds:
        ds["ds-02"]["free_gb"] = 0
        for v in vm.get("vms", []):
            if v["name"] == "db-prod-01":
                v["power"], v["tools"] = "poweredOn", "ok"
            elif v["name"] == "monitor-prod-01":
                v["power"], v["tools"] = "poweredOff", "notRunning"
    elif slug == "na-vmware-project-app-datastore":
        api = next((v for v in vm.get("vms", []) if v["name"] == "api-prod-01"), None)
        if api:
            api["power"], api["tools"] = "poweredOn", "ok"
    elif slug == "na-vmware-vmfs-extend-lun" and "ds-01" in ds:
        ds["ds-01"]["free_gb"] = 36
    elif slug == "na-vmware-initiator-missing":
        host2 = next((h for h in vm.get("hosts", []) if h["id"] == "host-02"), None)
        if host2:
            host2["iqn"] = NEW_ESXI2_IQN
        fab.setdefault("seen", {})["host-02"] = []
    elif slug == "na-vmware-new-san-datastore":
        api = next((v for v in vm.get("vms", []) if v["name"] == "api-prod-01"), None)
        if api:
            api["power"], api["tools"] = "poweredOn", "ok"
    elif slug == "na-vmware-guest-io-errors":
        _plant_guest_io(vm)


def _plant_guest_io(vm: dict) -> None:
    """api-prod-01 runs with a 50 GB data disk on datastore-ssd-01, formatted and mounted at /data."""
    from . import engine as vmw
    from . import vmware_guest_sync
    fabric._ensure_backing(vm)
    api = next((v for v in vm.get("vms", []) if v["name"] == GIO_VM), None)
    if not api:
        return
    api["power"], api["tools"] = "poweredOn", "ok"
    vmw._enrich_inventory(vm)
    api.setdefault("disks", []).append(vmw._make_disk(f"{api['id']}-data", 50, fabric.VMFS_DATASTORE_ID, 0, 1, thin=False))
    api["disk_gb"] = sum(int(d.get("capacity_gb") or 0) for d in api["disks"])
    vmware_guest_sync.sync(vm)
    g = api["guest"]
    data = next(d for d in g["disks"] if d.get("vmdk") == f"{api['id']}-data")
    data.update(fs="ext4", uuid="5c1d0f7e-2b3a-4c8d-9e6f-0a1b2c3d4e5f", mounted_on="/data")
    g["mounts"]["/data"] = f"/dev/{data['dev']}"
    g["fstab"].append(f"UUID={data['uuid']} /data ext4 defaults,nofail 0 2")
    g["files"]["/data/nightly-report.csv"] = ""


# ── G. Array snapshots fill the NFS datastore under running VMs ─────────────

FILL_SNAPSHOTS = [("daily.newest", 10), ("pre-upgrade.3", 90), ("pre-upgrade.2", 100), ("pre-upgrade.1", 80)]
KEEP_SNAPSHOT = FILL_SNAPSHOTS[0][0]
FREE_PCT_AFTER = 15


def _setup_snapshots_fill(state: dict) -> None:
    fabric.seed_netapp(state)
    _vol(state, fabric.NFS_VOLUME)["used_gb"] = fabric.NFS_SIZE_GB
    state["snapshots"] = [{"name": name, "volume": fabric.NFS_VOLUME, "size_gb": size, "created": f"2026-10-{19 - i:02d}T01:00:00Z"}
                          for i, (name, size) in enumerate(FILL_SNAPSHOTS)] + state.get("snapshots", [])
    state["goal"] = {"title": "datastore-nfs-01 ran out of space",
                     "objective": "datastore-nfs-01 has free space again, its VMs run normally and it cannot silently fill again."}
    state["broken"] = {}


def _snap_space(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    ds = _store(s, NFS_DS)
    return _yes(bool(ds) and _free_pct(ds) >= FREE_PCT_AFTER,
                f"{NFS_DS} has {round(_free_pct(ds))}% free; it needs at least {FREE_PCT_AFTER}%")


def _snap_vms(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    for name in ("db-prod-01", "monitor-prod-01"):
        vm = _vm(s, name)
        if vm.get("power") != "poweredOn":
            return False, f"{name} is not powered on"
        if vm.get("storage_state"):
            return False, f"{name} is still affected by its storage: {vm.get('storage_note')}"
    return True, ""


def _snap_guard(s: dict) -> tuple[bool, str]:
    vol = _vol(s, fabric.NFS_VOLUME)
    on = (vol.get("autodelete") or {}).get("enabled") or (vol.get("autosize") or {}).get("mode") in ("grow", "grow_shrink")
    return _yes(bool(on), f"{fabric.NFS_VOLUME} has no automatic protection: neither autosize nor snapshot autodelete is on")


def _validate_snapshots_fill(s: dict) -> tuple[bool, str]:
    for fn in (_snap_space, _snap_vms, _snap_guard):
        ok, why = fn(s)
        if not ok:
            return False, why
    if not any(x["name"] == KEEP_SNAPSHOT and x["volume"] == fabric.NFS_VOLUME for x in s.get("snapshots", [])):
        return False, f"the newest snapshot {KEEP_SNAPSHOT} was deleted; it is today's only restore point"
    return True, "datastore-nfs-01 has headroom, both VMs run and the volume protects itself"


# ── H. Project: a new NFS datastore for the application tier ────────────────

APP_VOLUME = "vol_app_nfs"
APP_SIZE_GB, APP_MAX_GB, APP_DISK_GB = 500, 750, 100


def _setup_app_datastore(state: dict) -> None:
    fabric.seed_netapp(state)
    state["goal"] = {"title": "Build the application tier datastore",
                     "objective": "api-prod-01 stores its data on a new, protected NFS datastore."}
    state["broken"] = {}


def _app_volume(s: dict) -> tuple[bool, str]:
    vol = _vol(s, APP_VOLUME)
    if not vol:
        return False, f"{APP_VOLUME} does not exist"
    if vol.get("svm") != "svm-prod" or vol.get("state") != "online":
        return False, f"{APP_VOLUME} must be online on svm-prod"
    return _yes(int(vol.get("size_gb") or 0) >= APP_SIZE_GB, f"{APP_VOLUME} is {vol.get('size_gb')} GB; it needs {APP_SIZE_GB} GB")


def _app_export(s: dict) -> tuple[bool, str]:
    if not _vol(s, APP_VOLUME):
        return False, "create the volume first"
    for ip in _esxi_ips():
        ok, why = evaluate_export(s, APP_VOLUME, ip, "rw")
        if not ok:
            return False, f"{ip} is refused: {why}"
        rule = fabric._matching_rule(s, APP_VOLUME, ip)
        if not rule or rule.get("superuser") not in ("sys", "any"):
            return False, f"{ip} does not get root access, which ESXi needs on NFS"
    pol = volume_policy(s, APP_VOLUME) or {"rules": []}
    return _yes(not any(world_open(r["clientmatch"]) for r in pol["rules"]), "a rule is open to the whole network")


def _app_store(s: dict) -> dict:
    inv = _vmw(s).get("inventory") or {}
    return next((d for d in inv.get("datastores", []) if (d.get("backing") or {}).get("volume") == APP_VOLUME), {})


def _app_datastore(s: dict) -> tuple[bool, str]:
    blocked = _needs_vmware(s)
    if blocked:
        return blocked
    ds = _app_store(s)
    if not ds:
        return False, f"no datastore in vCenter is backed by {APP_VOLUME}"
    return _yes(bool(ds.get("accessible")) and not ds.get("read_only") and len(ds.get("mounted_hosts", [])) == len(fabric.ESXI_HOSTS),
                f"{ds['name']} is not writable from both hosts: {ds.get('inaccessible_reason')}")


def _app_guest_disk(s: dict) -> tuple[bool, str]:
    ds = _app_store(s)
    if not ds:
        return False, "create the datastore first"
    mine = {d["id"] for d in _vm_disks(s, "api-prod-01")
            if d.get("datastore_id") == ds["id"] and int(d.get("capacity_gb") or 0) >= APP_DISK_GB}
    if not mine:
        return False, f"api-prod-01 has no {APP_DISK_GB} GB disk on {ds['name']}"
    guest = _vm(s, "api-prod-01").get("guest") or {}
    used = [d for d in guest.get("disks", []) if d.get("vmdk") in mine and d.get("fs") and d.get("mounted_on") == "/data"]
    return _yes(bool(used), "the new disk is not formatted and mounted at /data inside api-prod-01")


def _app_protect(s: dict) -> tuple[bool, str]:
    vol = _vol(s, APP_VOLUME)
    if not vol:
        return False, "create the volume first"
    auto = vol.get("autosize") or {}
    if auto.get("mode") not in ("grow", "grow_shrink") or float(auto.get("max_gb") or 0) < APP_MAX_GB:
        return False, f"{APP_VOLUME} does not grow by itself up to {APP_MAX_GB} GB"
    return _yes(any(x.get("volume") == APP_VOLUME for x in s.get("snapshots", [])), f"{APP_VOLUME} has no snapshot yet")


def _validate_app_datastore(s: dict) -> tuple[bool, str]:
    for fn in (_app_volume, _app_export, _app_datastore, _app_guest_disk, _app_protect):
        ok, why = fn(s)
        if not ok:
            return False, why
    return True, "api-prod-01 runs its data from a protected NFS datastore"


XT_LABS = {
    "na-vmware-snapshots-fill-datastore": (_setup_snapshots_fill, _validate_snapshots_fill),
    "na-vmware-project-app-datastore": (_setup_app_datastore, _validate_app_datastore),
    "na-vmware-nfs-datastore-denied": (_setup_nfs_denied, _validate_nfs_denied),
    "na-vmware-nfs-datastore-full": (_setup_nfs_full, _validate_nfs_full),
    "na-vmware-vmfs-extend-lun": (_setup_vmfs_extend, _validate_vmfs_extend),
    "na-vmware-new-san-datastore": (_setup_new_datastore, _validate_new_datastore),
    "na-vmware-initiator-missing": (_setup_initiator_missing, _validate_initiator_missing),
    "na-vmware-guest-io-errors": (_setup_guest_io, _validate_guest_io),
}

XT_TASKS = {
    "na-vmware-nfs-datastore-denied": [
        ("grant", "Make the export policy of vol_vmware_nfs allow both ESXi VMkernel addresses read-write, without opening it to everyone", _nfs_denied_grant),
        ("root", "Let ESXi access the export as root (superuser) in the rule that matches it", _nfs_denied_root),
        ("online", "Confirm in vCenter that datastore-nfs-01 is accessible on both hosts", _nfs_denied_online),
    ],
    "na-vmware-nfs-datastore-full": [
        ("grow", "Grow vol_vmware_nfs on the NetApp so the datastore can hold a 200 GB disk and keep headroom", _nfs_full_grow),
        ("disk", "Add a 200 GB disk to db-prod-01 on datastore-nfs-01 in vCenter", _nfs_full_disk),
    ],
    "na-vmware-vmfs-extend-lun": [
        ("volume", "Grow vol_vmware_san so it can hold a 900 GB LUN", _vmfs_volume),
        ("lun", "Grow the LUN behind datastore-ssd-01 to 900 GB", _vmfs_lun),
        ("extend", "Rescan the hosts and extend datastore-ssd-01 onto the larger LUN", _vmfs_capacity),
    ],
    "na-vmware-new-san-datastore": [
        ("lun", "Create a 500 GB LUN of OS type vmware in vol_vmware_fin", _new_lun),
        ("map", "Map the LUN to both ESXi hosts (and nothing else)", _new_map),
        ("datastore", "Rescan the hosts and create a VMFS datastore on the new LUN", _new_datastore),
        ("disk", "Give api-prod-01 a 100 GB disk on the new datastore", _new_disk),
        ("guest", "Make the guest discover the new disk", _new_guest),
        ("use", "Create a filesystem on the disk and mount it at /data inside the guest", _new_use),
    ],
    "na-vmware-initiator-missing": [
        ("add", "Add esxi-02's current iSCSI name to the initiator group ig_esxi", _init_added),
        ("clean", "Remove the initiator that belongs to no live host", _init_clean),
        ("online", "Rescan esxi-02 and confirm datastore-ssd-01 is accessible from both hosts", _init_online),
    ],
    "na-vmware-guest-io-errors": [
        ("volume", "Find why the LUN under datastore-ssd-01 is unavailable and bring vol_vmware_san back online", _gio_volume),
        ("datastore", "Confirm in vCenter that datastore-ssd-01 is accessible from both hosts", _gio_datastore),
        ("guest", "Prove from inside api-prod-01 that /data works again by creating /data/recovery-check", _gio_guest),
    ],
}

XT_TASKS["na-vmware-snapshots-fill-datastore"] = [
    ("space", "Free space on the NetApp until datastore-nfs-01 has at least 15% free, keeping the newest snapshot", _snap_space),
    ("vms", "Get db-prod-01 and monitor-prod-01 running normally", _snap_vms),
    ("guard", "Turn on volume autosize or snapshot autodelete for vol_vmware_nfs", _snap_guard),
]
XT_TASKS["na-vmware-project-app-datastore"] = [
    ("volume", "Create the 500 GB volume vol_app_nfs on svm-prod", _app_volume),
    ("export", "Export it read-write with root access to the two ESXi hosts only", _app_export),
    ("datastore", "Mount it in vCenter as an NFS datastore on both hosts", _app_datastore),
    ("guest", "Give api-prod-01 a 100 GB disk on it, formatted and mounted at /data", _app_guest_disk),
    ("protect", "Let the volume grow to 750 GB by itself and take a snapshot", _app_protect),
]

XT_OUTCOMES = {
    "na-vmware-snapshots-fill-datastore": {
        "space": "datastore-nfs-01 has at least 15% free space",
        "vms": "db-prod-01 and monitor-prod-01 are running without storage errors",
        "guard": "vol_vmware_nfs protects itself against filling up"},
    "na-vmware-project-app-datastore": {
        "volume": "vol_app_nfs is online on svm-prod with at least 500 GB",
        "export": "Only the ESXi hosts have read-write root access to vol_app_nfs",
        "datastore": "An NFS datastore on vol_app_nfs is mounted on both hosts",
        "guest": "api-prod-01 has its new 100 GB disk mounted at /data",
        "protect": "vol_app_nfs can grow to 750 GB and has a snapshot"},
    "na-vmware-nfs-datastore-denied": {
        "grant": "Both ESXi hosts are allowed read-write by a scoped export rule",
        "root": "ESXi can use the export as root, so the datastore is writable",
        "online": "datastore-nfs-01 is accessible on both hosts in vCenter"},
    "na-vmware-nfs-datastore-full": {
        "grow": "vol_vmware_nfs is large enough for the new disk plus headroom",
        "disk": "db-prod-01 has a new 200 GB disk on datastore-nfs-01"},
    "na-vmware-vmfs-extend-lun": {
        "volume": "vol_vmware_san can hold a 900 GB LUN",
        "lun": "The LUN behind datastore-ssd-01 is 900 GB",
        "extend": "datastore-ssd-01 is 900 GB in vCenter"},
    "na-vmware-new-san-datastore": {
        "lun": "A 500 GB vmware-type LUN exists in vol_vmware_fin",
        "map": "The LUN is mapped to both ESXi hosts and no other initiator",
        "datastore": "A VMFS datastore on the new LUN is mounted on both hosts",
        "disk": "api-prod-01 has a 100 GB disk on the new datastore",
        "guest": "The guest of api-prod-01 can see the new disk",
        "use": "The new disk is formatted and mounted at /data in api-prod-01"},
    "na-vmware-initiator-missing": {
        "add": "The initiator group contains esxi-02's current iSCSI name",
        "clean": "The initiator group holds only live ESXi hosts",
        "online": "datastore-ssd-01 is accessible from both hosts"},
    "na-vmware-guest-io-errors": {
        "volume": "vol_vmware_san is online on the array",
        "datastore": "datastore-ssd-01 is accessible from both hosts in vCenter",
        "guest": "api-prod-01 can write to /data again"},
}

XT_TITLES = {
    "na-vmware-snapshots-fill-datastore": "db-prod-01 Stops Writing: datastore-nfs-01 Has No Space Left",
    "na-vmware-project-app-datastore": "Project: Build a Protected NFS Datastore for the Application Tier",
    "na-vmware-nfs-datastore-denied": "datastore-nfs-01 Is Inaccessible on Both ESXi Hosts",
    "na-vmware-nfs-datastore-full": "datastore-nfs-01 Is Full and the New Database Disk Fails",
    "na-vmware-vmfs-extend-lun": "datastore-ssd-01 Is Almost Full and Needs 300 GB More",
    "na-vmware-new-san-datastore": "Provision a New SAN Datastore for the Finance VM",
    "na-vmware-initiator-missing": "esxi-02 Lost datastore-ssd-01 After Its Reinstall",
    "na-vmware-guest-io-errors": "api-prod-01 Throws I/O Errors on /data",
}

XT_SYMPTOMS = {
    "na-vmware-snapshots-fill-datastore": "db-prod-01 has stopped responding and vCenter reports no space left on datastore-nfs-01. The powered-off monitor-prod-01 refuses to power on. No VM disk was added recently.",
    "na-vmware-project-app-datastore": "api-prod-01 keeps its data on the shared VMFS datastore. The application team wants its own NFS datastore from the NetApp, able to grow and to be rolled back.",
    "na-vmware-nfs-datastore-denied": "vCenter shows datastore-nfs-01 as inaccessible on esxi-01 and esxi-02, and db-prod-01 and monitor-prod-01 are flagged inaccessible. Nothing was changed in vCenter; the storage team cleaned up export policies yesterday.",
    "na-vmware-nfs-datastore-full": "datastore-nfs-01 reports 95% used. Adding the 200 GB disk the database team requested to db-prod-01 fails.",
    "na-vmware-vmfs-extend-lun": "datastore-ssd-01 is 94% full and vCenter raises a capacity alarm. The VMs on it must keep running while it grows by at least 300 GB.",
    "na-vmware-new-san-datastore": "The finance team needs a 100 GB disk for api-prod-01 on its own datastore. There is empty capacity in vol_vmware_fin on the NetApp, and no LUN yet.",
    "na-vmware-initiator-missing": "esxi-02 was reinstalled this morning. Since then vCenter shows datastore-ssd-01 as only partly accessible and VMs on esxi-02 cannot use it.",
    "na-vmware-guest-io-errors": "The application on api-prod-01 stopped writing its nightly report. Logging in to the VM, writes to /data fail with Input/output error and dmesg shows failed block I/O on the data disk.",
}

XT_OBJECTIVES = {
    "na-vmware-snapshots-fill-datastore": "datastore-nfs-01 has at least 15% free, both of its VMs run, and the volume cannot silently fill again.",
    "na-vmware-project-app-datastore": "api-prod-01 uses a 100 GB disk at /data on a new NFS datastore that can grow and has a snapshot.",
    "na-vmware-nfs-datastore-denied": "datastore-nfs-01 is accessible and writable on both ESXi hosts.",
    "na-vmware-nfs-datastore-full": "db-prod-01 has the new 200 GB disk and datastore-nfs-01 keeps at least 20% free.",
    "na-vmware-vmfs-extend-lun": "datastore-ssd-01 has grown by at least 300 GB with every host still connected.",
    "na-vmware-new-san-datastore": "api-prod-01 uses a new 100 GB disk from a new datastore, mounted at /data inside the guest.",
    "na-vmware-initiator-missing": "datastore-ssd-01 is accessible from both ESXi hosts and the initiator group holds only live hosts.",
    "na-vmware-guest-io-errors": "datastore-ssd-01 is accessible again and api-prod-01 can write to /data.",
}
