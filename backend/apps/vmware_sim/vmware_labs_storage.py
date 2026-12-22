"""Storage, network and vMotion labs for the vSphere training model.

Eight labs, each a task list plus constraints over the live inventory (see `vmware_labs` for the framework):
thin-provisioned overcommit with a stunned VM, a stalled Storage vMotion, a vMotion that fails its compatibility
checks for real reasons, vSAN disks that were never claimed, a distributed switch / vMotion MTU mismatch, a port
group that has to be created and used, a failed snapshot delete that leaves disks needing consolidation, and a
hard disk that has to be added, placed and made usable in the guest.

The operations registered here replace the one-click fixes the console used to have with real vSphere behaviour:
Storage vMotion moves disks and the datastore accounting with them (and can be cancelled or resumed), vMotion
compatibility checks read the inventory (networks, datastores, connected media, vMotion MTU), vSAN disks are claimed
into disk groups by tier, and a datastore that is out of space refuses what needs space. Every operation declines
(returns None) outside a `physics` session, so the older labs keep their original behaviour.

Modelled simplifications (also in each scenario's `limitations`; not compared with a real vCenter or ESXi host):
- A thin disk's consumed space is a stored number (`used_gb`); it does not grow by itself.
- Storage vMotion copies in 25% steps driven by the wizard; datastore space is consumed as the copy proceeds.
- Merging snapshot deltas needs 25% of the delta size free on the datastore (real needs depend on the disk layout).
- vMotion path MTU is the smallest of the vMotion vmkernel adapter, the distributed switch and the uplinks.
- vSAN: one cache device plus 1-7 capacity devices per disk group, FTT=1 doubles the raw capacity required.
"""

from __future__ import annotations

import copy

from . import vmware_ops
from .vmware_labs import DERIVERS, LABS, _alarm, _ds, _event, _host, _prod_intact, _vm, _yes

DS_SSD = "datastore-ssd-01"
DS_NFS = "datastore-nfs-01"
DS_LOCAL = "datastore-local-esxi01"
ESXI1 = "esxi-01.fixitlab.local"
ESXI2 = "esxi-02.fixitlab.local"
MERGE_HEADROOM = 0.25
STORAGE_ALARM_PCT = 15.0
CRITICAL_PCT = 5.0
VSAN_FTT_FACTOR = 2.0


def _engine():
    from . import engine  # lazy: engine imports vmware_labs, which imports this module
    return engine


def _physics(state: dict) -> bool:
    return bool(state.get("physics"))


# ── disk / datastore accounting ─────────────────────────────────────────────

def _disk_ds(vm: dict, disk: dict) -> str | None:
    return disk.get("datastore_id") or vm.get("datastore_id")


def disk_used(disk: dict) -> float:
    """Space a disk really takes on its datastore: thin disks take what was written, thick ones their size."""
    cap = float(disk.get("capacity_gb") or 0)
    return float(disk.get("used_gb", cap)) if disk.get("thin_provisioned") else cap


def _vm_disks(vm: dict) -> list[dict]:
    disks = vm.get("disks")
    if disks:
        return disks
    return [{"capacity_gb": vm.get("disk_gb") or 0, "datastore_id": vm.get("datastore_id"), "thin_provisioned": False}]


def vm_used_on(vm: dict, ds_id: str) -> float:
    return round(sum(disk_used(d) for d in _vm_disks(vm) if _disk_ds(vm, d) == ds_id), 1)


def ds_provisioned(state: dict, ds: dict) -> float:
    return round(sum(float(d.get("capacity_gb") or 0) for v in state.get("vms", []) for d in _vm_disks(v)
                     if _disk_ds(v, d) == ds["id"]), 1)


def overcommit_pct(state: dict, ds: dict) -> float:
    cap = float(ds.get("capacity_gb") or 0)
    return round(ds_provisioned(state, ds) / cap * 100, 1) if cap else 0.0


def free_pct(ds: dict) -> float:
    cap = float(ds.get("capacity_gb") or 0)
    return round(float(ds.get("free_gb") or 0) / cap * 100, 1) if cap else 100.0


def _mounted(ds: dict, host_id: str | None) -> bool:
    hosts = ds.get("hosts")
    return True if hosts is None else host_id in hosts


def _ds_by_id(state: dict, ds_id: str | None) -> dict:
    return next((d for d in state.get("datastores", []) if d.get("id") == ds_id), {})


def _new_vm(state: dict, name: str, host_id: str, ds_id: str, *, cpu: int = 2, mem_mb: int = 4096,
            disks: list[tuple[int, float]], power: str = "poweredOn", note: str = "", ip: str = "—") -> dict:
    """Add a VM with thin disks (capacity, used) to the inventory, registered on its host and datastore."""
    eng = _engine()
    base = copy.deepcopy(_vm(state, "web-prod-01"))
    for key in ("nics", "disks", "cdroms", "scsi_controllers", "snapshots", "question_pending", "guest_hung"):
        base.pop(key, None)
    vid = f"vm-{name}"
    base.update(id=vid, name=name, host_id=host_id, datastore_id=ds_id, power=power, cpu=cpu, memory_mb=mem_mb,
                hostname=f"{name}.fixitlab.local", ip=ip, annotation=note, snapshots=[],
                tools="ok" if power == "poweredOn" else "notRunning", cpu_pct=10 if power == "poweredOn" else 0,
                mem_pct=30 if power == "poweredOn" else 0)
    base["disks"] = []
    for unit, (cap, used) in enumerate(disks):
        disk = eng._make_disk(f"{vid}-disk{unit}", cap, ds_id, 0, unit, thin=True)
        disk["used_gb"] = used
        base["disks"].append(disk)
    base["disk_gb"] = sum(c for c, _u in disks)
    state["vms"].append(base)
    _host(state, host_id).setdefault("vms", []).append(vid)
    _ds_by_id(state, ds_id).setdefault("vms", []).append(vid)
    return base


def _set_thin_usage(state: dict, name: str, used: float) -> None:
    for d in _vm(state, name)["disks"]:
        d["thin_provisioned"] = True
        d["used_gb"] = min(used, float(d["capacity_gb"]))


def _prepare(state: dict) -> None:
    """Give the seeded VMs their disks and mark the session as one whose facts are derived."""
    _engine()._enrich_inventory(state)
    state["physics"] = True
    _vm(state, "web-prod-01")["power"] = "poweredOn"  # production VMs are all running at the start of these labs


# ═══════════════════════════ operations (declining outside physics) ═══════════════════════════

def _find_job(state: dict, payload: dict, live_only: bool = True) -> dict | None:
    jobs = state.get("storage_vmotion_jobs") or []
    jid = payload.get("job_id")
    if jid:
        return next((j for j in jobs if j["id"] == jid), None)
    vm_id = payload.get("vm_id")
    vm_name = payload.get("vm_name")
    for j in jobs:
        if (vm_id and j["vm_id"] == vm_id) or (vm_name and j["vm_name"] == vm_name):
            if not live_only or j.get("status") in ("running", "stalled"):
                return j
    return None if payload.get("vm_id") or payload.get("vm_name") else next(
        (j for j in jobs if j.get("status") in ("running", "stalled")), None)


@vmware_ops.operation("start_storage_vmotion", task="Relocate virtual machine")
def _start_svm(state, p, ctx):
    if not _physics(state):
        return None
    vm = ctx.vm(p)
    target = ctx.datastore({"datastore_id": p.get("target_datastore_id"), "datastore": p.get("target_datastore")})
    if not vm:
        return {"ok": False, "error": "VM not found"}
    if not target:
        return {"ok": False, "error": "Target datastore not found"}
    if target.get("accessible") is False:
        return {"ok": False, "error": f"Datastore {target['name']} is not accessible"}
    if target["id"] == vm.get("datastore_id"):
        return {"ok": False, "error": f"{vm['name']} already lives on {target['name']}"}
    if not _mounted(target, vm.get("host_id")):
        host = _host(state, vm.get("host_id"))
        return {"ok": False, "error": f"Datastore {target['name']} is not mounted on {host.get('name', 'the VM host')}; "
                                      "pick a datastore the host can see"}
    if _find_job(state, {"vm_id": vm["id"]}):
        return {"ok": False, "error": f"{vm['name']} already has a relocation in progress"}
    source = vm.get("datastore_id")
    consumed = vm_used_on(vm, source)
    if float(target.get("free_gb") or 0) < consumed:
        return {"ok": False, "error": (f"Insufficient disk space on datastore {target['name']}: {vm['name']} needs "
                                       f"{consumed:g} GB, {float(target.get('free_gb') or 0):g} GB free")}
    job_id = f"svm-{abs(hash((vm['id'], len(state.get('storage_vmotion_jobs') or [])))) % 100000}"
    state.setdefault("storage_vmotion_jobs", []).insert(0, {
        "id": job_id, "vm_id": vm["id"], "vm_name": vm["name"], "source_datastore_id": source,
        "target_datastore_id": target["id"], "progress": 0, "status": "running", "consumed_gb": consumed,
        "copied_gb": 0.0})
    ctx.event(f"Storage vMotion started for {vm['name']} → {target['name']}", "info", vm["name"])
    return {"ok": True, "message": "Storage vMotion started", "job_id": job_id, "progress": 0, "target": vm["name"]}


def _complete_job(state: dict, job: dict, ctx) -> None:
    vm = _vm(state, job["vm_name"])
    src = _ds_by_id(state, job["source_datastore_id"])
    dst = _ds_by_id(state, job["target_datastore_id"])
    if vm:
        for d in _vm_disks(vm):
            if _disk_ds(vm, d) == src.get("id"):
                d["datastore_id"] = dst["id"]
        vm["datastore_id"] = dst["id"]
    src["free_gb"] = round(min(float(src.get("capacity_gb") or 0), float(src.get("free_gb") or 0) + job["consumed_gb"]), 1)
    src["vms"] = [x for x in src.get("vms", []) if x != job["vm_id"]]
    if job["vm_id"] not in dst.setdefault("vms", []):
        dst["vms"].append(job["vm_id"])
    job["status"] = "completed"
    ctx.event(f"Storage vMotion completed for {job['vm_name']}: now on {dst['name']}", "info", job["vm_name"])


@vmware_ops.operation("advance_storage_vmotion")
def _advance_svm(state, p, ctx):
    if not _physics(state):
        return None
    job = _find_job(state, p)
    if not job:
        return {"ok": False, "error": "No storage vMotion job in progress"}
    if job["status"] in ("completed", "cancelled"):
        return {"ok": False, "error": f"The relocation of {job['vm_name']} is already {job['status']}"}
    step = max(1, min(100, int(p.get("step") or 25)))
    new = min(100, int(job["progress"]) + step)
    delta = round(job["consumed_gb"] * (new - job["progress"]) / 100, 1)
    dst = _ds_by_id(state, job["target_datastore_id"])
    if float(dst.get("free_gb") or 0) < delta:
        return {"ok": False, "error": (f"Relocation of {job['vm_name']} is stalled at {job['progress']}%: "
                                       f"datastore {dst.get('name')} has {float(dst.get('free_gb') or 0):g} GB free, "
                                       f"{delta:g} GB more must be copied")}
    dst["free_gb"] = round(float(dst["free_gb"]) - delta, 1)
    job["copied_gb"] = round(job["copied_gb"] + delta, 1)
    job["progress"] = new
    job["status"] = "running"
    job.pop("stalled_reason", None)
    if new >= 100:
        _complete_job(state, job, ctx)
    return {"ok": True, "progress": job["progress"], "status": job["status"]}


@vmware_ops.operation("cancel_storage_vmotion", task="Cancel a task")
def _cancel_svm(state, p, ctx):
    job = _find_job(state, p)
    if not job:
        return {"ok": False, "error": "No storage vMotion task is in progress for this VM"}
    dst = _ds_by_id(state, job["target_datastore_id"])
    dst["free_gb"] = round(min(float(dst.get("capacity_gb") or 0), float(dst.get("free_gb") or 0) + job["copied_gb"]), 1)
    job.update(status="cancelled", copied_gb=0.0)
    job.pop("stalled_reason", None)
    ctx.event(f"Storage vMotion of {job['vm_name']} cancelled; the partial copy on {dst.get('name')} was removed",
              "warning", job["vm_name"])
    return {"ok": True, "message": f"Relocation of {job['vm_name']} cancelled", "target": job["vm_name"]}


# ── vMotion compatibility ───────────────────────────────────────────────────

def _vmk(host: dict, service: str) -> dict:
    return next((k for k in host.get("vmks") or [] if k.get("service") == service), {})


def path_mtu(state: dict, host: dict) -> int | None:
    vmk = _vmk(host, "vmotion")
    if not vmk:
        return None
    sw = next((s for s in state.get("vswitches", []) if s.get("name") == vmk.get("switch")), {})
    return int(min(vmk.get("mtu") or 1500, sw.get("mtu") or vmk.get("mtu") or 1500, state.get("uplink_mtu") or 9000))


def vmotion_checks(state: dict, vm: dict, target: dict) -> list[dict]:
    src = _host(state, vm.get("host_id"))
    live = vm.get("power") == "poweredOn"
    out: list[dict] = []

    def add(name: str, passed: bool, ok: str, bad: str) -> None:
        out.append({"name": name, "passed": bool(passed), "detail": ok if passed else bad})

    add("Compatibility", target.get("status") == "connected" and not target.get("maintenance"),
        "Destination host is connected and available",
        f"{target.get('name')} is " + ("in maintenance mode" if target.get("maintenance") else "not connected"))
    bad_net = next((n for nic in vm.get("nics") or [] for n in state.get("networks", [])
                    if n.get("id") == nic.get("network_id") and target.get("id") not in n.get("hosts", [target.get("id")])), None)
    add("Network", bad_net is None, "All port groups are available on the destination",
        f"Network '{(bad_net or {}).get('name')}' used by the VM is not available on {target.get('name')}")
    bad_ds = next((d for dd in _vm_disks(vm) for d in state.get("datastores", [])
                   if d.get("id") == _disk_ds(vm, dd) and not _mounted(d, target.get("id"))), None)
    add("Storage", bad_ds is None, "Every datastore of the VM is accessible from the destination",
        f"Datastore '{(bad_ds or {}).get('name')}' is not accessible from {target.get('name')}")
    bad_cd = None
    for cd in vm.get("cdroms") or []:
        if not (cd.get("connected") and cd.get("iso_path")):
            continue
        name = cd["iso_path"].split("]")[0].lstrip("[").strip()
        d = next((x for x in state.get("datastores", []) if x.get("name") == name), None)
        if d is not None and not _mounted(d, target.get("id")):
            bad_cd = (cd, d)
    add("Devices", bad_cd is None or not live, "No connected device pins the VM to its host",
        f"{(bad_cd or ({},))[0].get('label', 'CD/DVD drive')} is connected to {(bad_cd or ({}, {}))[1].get('name')}, "
        f"which {target.get('name')} cannot see")
    if _vmk(src, "vmotion") and _vmk(target, "vmotion"):
        a, b = path_mtu(state, src), path_mtu(state, target)
        need = int(state.get("vmotion_policy_mtu") or 0)
        mismatch = a != b or (need and min(a, b) < need)
        add("vMotion network", not mismatch, f"vMotion path MTU is {a} on both hosts",
            f"vMotion path MTU is {a} on {src.get('name')} and {b} on {target.get('name')}"
            + (f" (the cluster standard is {need})" if need else "") + "; jumbo frames are dropped")
    return out


@vmware_ops.operation("vmotion_precheck")
def _precheck(state, p, ctx):
    if not _physics(state):
        return None
    vm = ctx.vm(p)
    target = ctx.host({"host_name": p.get("target_host"), "host_id": p.get("target_host_id")})
    if not vm or not target:
        return {"ok": False, "error": "VM or target host not found"}
    checks = vmotion_checks(state, vm, target)
    return {"ok": True, "checks": checks, "ready": all(c["passed"] for c in checks)}


@vmware_ops.operation("migrate_vm")
def _migrate(state, p, ctx):
    if not _physics(state):
        return None
    vm = ctx.vm(p)
    target = ctx.host({"host_name": p.get("target_host"), "host_id": p.get("target_host_id")})
    if not vm or not target:
        return None  # the legacy handler reports not-found
    if vm.get("host_id") == target["id"]:
        return {"ok": False, "error": f"{vm['name']} already runs on {target['name']}"}
    failed = [c for c in vmotion_checks(state, vm, target) if not c["passed"]]
    if failed:
        return {"ok": False, "error": f"vMotion of {vm['name']} to {target['name']} is not possible — "
                                      f"{failed[0]['name']}: {failed[0]['detail']}"}
    return None


# ── port groups, distributed switch, vmkernel ──────────────────────────────

@vmware_ops.operation("create_portgroup")
def _create_pg(state, p, ctx):
    if not _physics(state):
        return None
    name = str(p.get("name") or "").strip()
    if not name or len(name) > 80:
        return {"ok": False, "error": "Port group name is required (up to 80 characters)"}
    raw = p.get("vlan", p.get("vlan_id"))
    try:
        vlan = int(raw) if raw not in (None, "") else 0
    except (TypeError, ValueError):
        return {"ok": False, "error": "VLAN ID must be a whole number between 0 and 4094"}
    if not 0 <= vlan <= 4094:
        return {"ok": False, "error": "VLAN ID must be between 0 and 4094"}
    switch = str(p.get("switch") or "dvSwitch-Prod").strip()
    if not any(s.get("name") == switch for s in state.get("vswitches", [])):
        return {"ok": False, "error": f"Switch '{switch}' not found"}
    return None


@vmware_ops.operation("update_dvs")
def _update_dvs(state, p, ctx):
    if not _physics(state):
        return None
    if "mtu" in p:
        try:
            mtu = int(p["mtu"])
        except (TypeError, ValueError):
            return {"ok": False, "error": "MTU must be a whole number"}
        if not 1280 <= mtu <= 9000:
            return {"ok": False, "error": "A distributed switch MTU must be between 1280 and 9000"}
    return None


@vmware_ops.operation("set_vmkernel_mtu", task="Update virtual NIC")
def _set_vmk_mtu(state, p, ctx):
    host = ctx.host(p)
    if not host:
        return {"ok": False, "error": "Host not found"}
    vmk = next((k for k in host.get("vmks") or [] if k.get("name") == p.get("vmk")), None)
    if not vmk:
        return {"ok": False, "error": f"VMkernel adapter '{p.get('vmk')}' not found on {host['name']}"}
    try:
        mtu = int(p.get("mtu"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "MTU must be a whole number"}
    if not 576 <= mtu <= 9000:
        return {"ok": False, "error": "A VMkernel MTU must be between 576 and 9000"}
    vmk["mtu"] = mtu
    ctx.event(f"MTU of {vmk['name']} on {host['name']} set to {mtu}", "info", host["name"])
    return {"ok": True, "message": f"{vmk['name']} on {host['name']} now uses MTU {mtu}", "target": host["name"]}


# ── disks and snapshots ────────────────────────────────────────────────────

@vmware_ops.operation("add_disk")
def _add_disk(state, p, ctx):
    if not _physics(state):
        return None
    vm = ctx.vm(p)
    if not vm:
        return None
    try:
        size = int(p.get("size_gb") or 100)
    except (TypeError, ValueError):
        return {"ok": False, "error": "Disk size must be a whole number of GB"}
    if not 1 <= size <= 62000:
        return {"ok": False, "error": "Disk size must be between 1 GB and 62000 GB"}
    ds = _ds_by_id(state, p.get("datastore_id") or vm.get("datastore_id"))
    if not ds:
        return {"ok": False, "error": "Datastore not found"}
    if ds.get("accessible") is False:
        return {"ok": False, "error": f"Datastore {ds['name']} is not accessible"}
    if not _mounted(ds, vm.get("host_id")):
        return {"ok": False, "error": f"Datastore {ds['name']} is not mounted on the host running {vm['name']}"}
    thin = p.get("thin")
    if thin is None:
        thin = str(p.get("provisioning", "thin")).lower() != "thick"
    need = 1.0 if thin else float(size)
    if float(ds.get("free_gb") or 0) < need:
        kind = "thin disk" if thin else f"thick disk of {size} GB"
        return {"ok": False, "error": (f"Cannot add the {kind}: datastore {ds['name']} has only "
                                       f"{float(ds.get('free_gb') or 0):g} GB free")}
    return None


@vmware_ops.operation("delete_snapshot")
def _delete_snapshot(state, p, ctx):
    if not _physics(state):
        return None
    vm = ctx.vm(p)
    if not vm or not vm.get("merge_headroom"):
        return None
    snap = next((s for s in vm.get("snapshots", []) if s["id"] == p.get("snapshot_id")), None)
    ds = _ds_by_id(state, vm.get("datastore_id"))
    if snap and ds:
        need = round(float(snap.get("size_gb") or 0) * float(vm["merge_headroom"]), 1)
        if float(ds.get("free_gb") or 0) < need:
            return {"ok": False, "error": (f"Remove snapshot failed: not enough space on {ds['name']} to merge "
                                           f"'{snap['name']}' ({need:g} GB needed, {float(ds.get('free_gb') or 0):g} GB free)")}
    return None


@vmware_ops.operation("consolidate_snapshots")
def _consolidate(state, p, ctx):
    if not _physics(state):
        return None
    vm = ctx.vm(p)
    if not vm or not vm.get("merge_headroom") or not vm.get("needs_consolidation"):
        return None
    ds = _ds_by_id(state, vm.get("datastore_id"))
    need = round(float(vm.get("orphan_gb") or 0) * float(vm["merge_headroom"]), 1)
    if ds and float(ds.get("free_gb") or 0) < need:
        return {"ok": False, "error": (f"Consolidation failed: {ds['name']} needs {need:g} GB free to merge "
                                       f"{float(vm.get('orphan_gb') or 0):g} GB of delta disks, "
                                       f"{float(ds.get('free_gb') or 0):g} GB free")}
    return None


@vmware_ops.operation("answer_question")
def _answer_question(state, p, ctx):
    if not _physics(state):
        return None
    vm = ctx.vm(p)
    q = (vm or {}).get("question_pending")
    if not isinstance(q, dict) or q.get("kind") != "no_space":
        return None
    choice = p.get("choice") or ""
    if choice not in q.get("choices", []):
        return {"ok": False, "error": "Choose one of the answers offered: " + ", ".join(q.get("choices", []))}
    ds = _ds_by_id(state, vm.get("datastore_id"))
    if choice == "Retry":
        if free_pct(ds) < CRITICAL_PCT:
            return {"ok": False, "error": (f"Retry failed: datastore {ds.get('name')} still has no space for "
                                           f"{vm['name']} to grow ({float(ds.get('free_gb') or 0):g} GB free)")}
        vm.pop("question_pending", None)
        vm.pop("stunned", None)
        state["alarms"] = [a for a in state.get("alarms", []) if a.get("entity") != vm["name"]]
        ctx.event(f"{vm['name']} resumed after space was freed on {ds.get('name')}", "info", vm["name"])
        return {"ok": True, "message": f"{vm['name']} resumed", "target": vm["name"]}
    vm.pop("question_pending", None)
    vm.pop("stunned", None)
    vm.update(power="poweredOff", tools="notRunning", cpu_pct=0, mem_pct=0, ever_powered_off=True,
              cancelled_out_of_space=True)
    ctx.event(f"{vm['name']} was powered off: the out-of-space question was answered Cancel", "warning", vm["name"])
    return {"ok": True, "message": f"{vm['name']} powered off", "target": vm["name"]}


# ── vSAN ───────────────────────────────────────────────────────────────────

def _vsan(state: dict) -> dict:
    return state.setdefault("vsan", {})


def _vsan_host(state: dict, p: dict) -> dict | None:
    name = p.get("host_name") or p.get("host")
    hid = p.get("host_id")
    return next((h for h in state.get("hosts", []) if h.get("name") == name or h.get("id") == hid), None)


def _groups(state: dict, host_name: str) -> list[dict]:
    return [g for g in _vsan(state).get("disk_groups", []) if g.get("host") == host_name]


def _take_disks(state: dict, host: dict, ids: list[str]) -> tuple[list[dict] | None, str]:
    pool = [d for d in _vsan(state).get("unclaimed_disks", []) if d.get("host") == host["name"]]
    taken = []
    for did in ids:
        disk = next((d for d in pool if d["id"] == did), None)
        if not disk:
            return None, f"Disk {did} is not an unclaimed disk of {host['name']}"
        if disk.get("state") == "ineligible":
            return None, f"Disk {did} is not eligible: {disk.get('reason') or 'it is in use'}"
        taken.append(disk)
    return taken, ""


@vmware_ops.operation("vsan_create_disk_group", task="Create disk group")
def _vsan_create_group(state, p, ctx):
    host = _vsan_host(state, p)
    if not host:
        return {"ok": False, "error": "Host not found"}
    if host.get("status") != "connected":
        return {"ok": False, "error": f"{host['name']} is not connected"}
    cache_id = p.get("cache_disk")
    caps = [c for c in (p.get("capacity_disks") or []) if c]
    if not cache_id:
        return {"ok": False, "error": "Select one flash device for the cache tier"}
    if not 1 <= len(caps) <= 7:
        return {"ok": False, "error": "Select between 1 and 7 capacity devices"}
    if cache_id in caps or len(set(caps)) != len(caps):
        return {"ok": False, "error": "A device can only be used once in a disk group"}
    if len(_groups(state, host["name"])) >= 5:
        return {"ok": False, "error": f"{host['name']} already has the maximum of 5 disk groups"}
    disks, err = _take_disks(state, host, [cache_id, *caps])
    if disks is None:
        return {"ok": False, "error": err}
    if disks[0].get("type") != "ssd":
        return {"ok": False, "error": f"Disk {cache_id} is a {disks[0].get('type', 'magnetic')} device: the cache tier requires flash"}
    vsan = _vsan(state)
    taken = {d["id"] for d in disks}
    vsan["unclaimed_disks"] = [d for d in vsan.get("unclaimed_disks", []) if d["id"] not in taken]
    vsan.setdefault("disk_groups", []).append({"host": host["name"], "disks": [
        {**{k: v for k, v in disks[0].items() if k not in ("state", "reason")}, "tier": "cache", "status": "in_use"},
        *[{**{k: v for k, v in d.items() if k not in ("state", "reason")}, "tier": "capacity", "status": "in_use"}
          for d in disks[1:]]]})
    ctx.event(f"vSAN disk group created on {host['name']} (1 cache, {len(caps)} capacity)", "info", host["name"])
    return {"ok": True, "message": f"Disk group created on {host['name']}", "target": host["name"]}


@vmware_ops.operation("vsan_add_capacity_disk", task="Add disk to disk group")
def _vsan_add_disk(state, p, ctx):
    host = _vsan_host(state, p)
    if not host:
        return {"ok": False, "error": "Host not found"}
    groups = _groups(state, host["name"])
    if not groups:
        return {"ok": False, "error": f"{host['name']} has no disk group yet — create one first"}
    group = groups[int(p.get("group") or 0)] if 0 <= int(p.get("group") or 0) < len(groups) else groups[0]
    if sum(1 for d in group["disks"] if d["tier"] == "capacity") >= 7:
        return {"ok": False, "error": "A disk group holds at most 7 capacity devices"}
    disks, err = _take_disks(state, host, [p.get("disk_id")])
    if disks is None:
        return {"ok": False, "error": err}
    vsan = _vsan(state)
    vsan["unclaimed_disks"] = [d for d in vsan["unclaimed_disks"] if d["id"] != disks[0]["id"]]
    group["disks"].append({**{k: v for k, v in disks[0].items() if k not in ("state", "reason")},
                           "tier": "capacity", "status": "in_use"})
    ctx.event(f"Disk {disks[0]['id']} added to the disk group on {host['name']}", "info", host["name"])
    return {"ok": True, "message": f"Disk added to the disk group on {host['name']}", "target": host["name"]}


def vsan_raw_tb(state: dict) -> float:
    return round(sum(float(d.get("size_tb") or 0) for g in _vsan(state).get("disk_groups", [])
                     for d in g.get("disks", []) if d.get("tier") == "capacity"), 2)


def vsan_eligible_left(state: dict) -> list[dict]:
    return [d for d in _vsan(state).get("unclaimed_disks", []) if d.get("state") != "ineligible"]


def vsan_group_ok(state: dict, host_name: str) -> bool:
    return any(sum(1 for d in g["disks"] if d["tier"] == "cache") == 1
               and any(d["tier"] == "capacity" for d in g["disks"]) for g in _groups(state, host_name))


# ── derivers (what the console shows) ──────────────────────────────────────

def _derive(state: dict) -> None:
    for ds in state.get("datastores", []):
        ds["provisioned_gb"] = ds_provisioned(state, ds)
        ds["overcommit_pct"] = overcommit_pct(state, ds)
    for vm in state.get("vms", []):
        job = next((j for j in state.get("storage_vmotion_jobs") or []
                    if j["vm_id"] == vm["id"] and j.get("status") in ("running", "stalled")), None)
        if job:
            dst = _ds_by_id(state, job["target_datastore_id"])
            remaining = round(job["consumed_gb"] * (100 - job["progress"]) / 100, 1)
            stalled = float(dst.get("free_gb") or 0) < min(remaining, job["consumed_gb"] * 25 / 100)
            vm["storage_vmotion"] = {
                "job_id": job["id"], "progress": job["progress"], "status": "stalled" if stalled else "running",
                "target": dst.get("name"), "remaining_gb": remaining, "target_free_gb": dst.get("free_gb"),
                "detail": (f"Waiting for space on {dst.get('name')}: {remaining:g} GB still to copy, "
                           f"{float(dst.get('free_gb') or 0):g} GB free") if stalled else ""}
        else:
            vm.pop("storage_vmotion", None)
    for host in state.get("hosts", []):
        if host.get("vmks"):
            host["vmotion_path_mtu"] = path_mtu(state, host)
    vsan = state.get("vsan") or {}
    if vsan.get("mode") == "disk_groups":
        raw = vsan_raw_tb(state)
        hosts = [h["name"] for h in state.get("hosts", []) if h.get("status") == "connected"]
        healthy = (all(vsan_group_ok(state, h) for h in hosts) and not vsan_eligible_left(state)
                   and raw >= float(vsan.get("min_raw_tb") or 0))
        vsan.update(capacity_raw_tb=raw, health="healthy" if healthy else "warning",
                    cluster_status="online" if healthy else "degraded", components_healthy=healthy)
        state["vsan_disk_unclaimed"] = bool(vsan.get("unclaimed_disks"))


DERIVERS.append(_derive)


# ═══════════════════════════ labs ═══════════════════════════


def _c_prod(state: dict) -> tuple[bool, str]:
    return _prod_intact(state)


# ── datastore-thin-overcommit-full ──────────────────────────────────────────

REPORT = "report-db-02"
ANALYTICS = "analytics-01"
SANDBOX = "dev-sandbox-04"
OVERCOMMIT_LIMIT = 150.0


def _s_thin(state: dict) -> None:
    _prepare(state)
    ds = _ds(state, DS_SSD)
    ds["capacity_gb"] = 1024
    web = _vm(state, "web-prod-01")
    web["power"] = "poweredOn"
    _set_thin_usage(state, "web-prod-01", 60)
    _set_thin_usage(state, "api-prod-01", 30)
    host = web["host_id"]
    _new_vm(state, REPORT, host, ds["id"], cpu=4, mem_mb=16384, disks=[(1200, 600)], ip="10.20.30.71",
            note="Reporting database — thin disk grows during the nightly load; must keep running")
    _new_vm(state, ANALYTICS, host, ds["id"], cpu=4, mem_mb=8192, disks=[(1000, 200)], ip="10.20.30.72",
            note="Analytics workers — can be relocated at any time")
    _new_vm(state, SANDBOX, host, ds["id"], cpu=2, mem_mb=4096, disks=[(600, 100)], ip="10.20.30.73",
            note="Developer sandbox — disposable")
    used = sum(vm_used_on(v, ds["id"]) for v in state["vms"])
    ds["free_gb"] = round(1024 - used - 20, 1)  # 20 GB of swap and logs
    report = _vm(state, REPORT)
    report["stunned"] = True
    report["question_pending"] = {
        "kind": "no_space", "choices": ["Retry", "Cancel"], "moved": "Retry",
        "text": ("There is no more space for virtual disk report-db-02.vmdk. You might be able to continue this session "
                 "by freeing disk space on the relevant volume, and clicking Retry. Cancel powers the VM off.")}
    _event(state, f"{REPORT} is stunned: no space left on {DS_SSD} for its thin disk to grow", "critical", REPORT)
    _alarm(state, "alm-ds-thin", "Datastore usage on disk", DS_SSD)
    _alarm(state, "alm-vm-nospace", "Virtual machine is waiting for a question to be answered", REPORT)


def _t_thin_space(s):
    d = _ds(s, DS_SSD)
    need = d.get("capacity_gb", 0) * STORAGE_ALARM_PCT / 100
    return _yes(float(d.get("free_gb", 0)) >= need,
                f"{DS_SSD} has {float(d.get('free_gb', 0)):.0f} GB free; the policy wants {need:.0f} GB ({STORAGE_ALARM_PCT:g}%)")


def _t_thin_over(s):
    d = _ds(s, DS_SSD)
    pct = overcommit_pct(s, d)
    return _yes(pct <= OVERCOMMIT_LIMIT, f"{DS_SSD} is {pct:.0f}% provisioned; the limit is {OVERCOMMIT_LIMIT:g}%")


def _t_thin_resumed(s):
    r = _vm(s, REPORT)
    return _yes(r and not r.get("question_pending") and not r.get("stunned") and r.get("power") == "poweredOn",
                f"{REPORT} is still stunned, waiting for its out-of-space question to be answered")


def _c_thin(s):
    r = _vm(s, REPORT)
    if not r:
        return False, f"{REPORT} was deleted — it is the reporting database"
    if r.get("cancelled_out_of_space") or r.get("ever_powered_off"):
        return False, f"{REPORT} was powered off (Cancel on the out-of-space question) — the load in flight was lost"
    return _prod_intact(s)


# ── storage-vmotion-stuck ───────────────────────────────────────────────────

def _s_svm_stuck(state: dict) -> None:
    _prepare(state)
    api = _vm(state, "api-prod-01")
    api["power"] = "poweredOn"
    _set_thin_usage(state, "api-prod-01", 38)
    _vm(state, "web-prod-01")["power"] = "poweredOn"
    dst = _ds(state, DS_NFS)
    dst["free_gb"] = 6.0
    consumed, progress = 38.0, 47
    state["storage_vmotion_jobs"] = [{
        "id": "svm-47110", "vm_id": api["id"], "vm_name": api["name"], "source_datastore_id": api["datastore_id"],
        "target_datastore_id": dst["id"], "progress": progress, "status": "stalled", "consumed_gb": consumed,
        "copied_gb": round(consumed * progress / 100, 1)}]
    _event(state, f"Relocate virtual machine api-prod-01 is stuck at 47%: {DS_NFS} has 6 GB free", "warning", "api-prod-01")
    _alarm(state, "alm-svm", "Storage vMotion is not making progress", "api-prod-01", "warning")
    _alarm(state, "alm-ds-nfs", "Datastore usage on disk", DS_NFS)


def _live_job(s, name="api-prod-01"):
    return next((j for j in s.get("storage_vmotion_jobs") or []
                 if j["vm_name"] == name and j.get("status") in ("running", "stalled")), None)


def _t_svm_job(s):
    j = _live_job(s)
    return _yes(j is None, f"the relocation of api-prod-01 is still {j['status'] if j else ''} at {j['progress'] if j else 0}%")


def _t_svm_moved(s):
    api = _vm(s, "api-prod-01")
    ds_ids = {_disk_ds(api, d) for d in _vm_disks(api)}
    ssd = _ds(s, DS_SSD).get("id")
    return _yes(len(ds_ids) == 1 and api.get("datastore_id") not in (ssd, None) and ssd not in ds_ids,
                "api-prod-01 still has files on datastore-ssd-01 (the move to the other tier is not finished)")


def _t_svm_room(s):
    api = _vm(s, "api-prod-01")
    d = _ds_by_id(s, api.get("datastore_id"))
    return _yes(free_pct(d) >= CRITICAL_PCT,
                f"{d.get('name', 'the destination')} is in the critical zone ({free_pct(d):.1f}% free; 5% needed)")


def _c_svm(s):
    api = _vm(s, "api-prod-01")
    if not api:
        return False, "api-prod-01 was deleted"
    if api.get("power") != "poweredOn":
        return False, "api-prod-01 was powered off — Storage vMotion is a live move"
    return _prod_intact(s)


# ── vmotion-failed ──────────────────────────────────────────────────────────

ISO = f"[{DS_LOCAL}] iso/rhel-8.6-dvd.iso"


def _s_vmotion(state: dict) -> None:
    _prepare(state)
    api = _vm(state, "api-prod-01")
    api["power"] = "poweredOn"
    _vm(state, "web-prod-01")["power"] = "poweredOn"
    state.setdefault("networks", []).append({"id": "net-iso", "name": "Isolated-300", "vlan": 300, "vlan_id": 300,
                                              "type": "standard", "switch": "vSwitch0", "hosts": [api["host_id"]]})
    nic = api["nics"][0]
    nic.update(network_id="net-iso", network_name="Isolated-300", vlan_id=300, connected=True, cable_connected=True)
    api["network_id"] = "net-iso"
    cd = _engine()._make_cdrom(f"{api['id']}-cdrom1", iso_path=ISO, connected=True, label="CD/DVD drive 1")
    api["cdroms"] = [cd]
    _event(state, "vMotion of api-prod-01 to esxi-02 failed the compatibility check", "warning", "api-prod-01")
    _alarm(state, "alm-vmotion", "vMotion migration failed", "api-prod-01", "warning")


def _t_vm_media(s):
    api = _vm(s, "api-prod-01")
    for cd in api.get("cdroms") or []:
        if cd.get("connected") and cd.get("iso_path"):
            name = cd["iso_path"].split("]")[0].lstrip("[").strip()
            d = next((x for x in s.get("datastores", []) if x.get("name") == name), None)
            if d is not None and len(d.get("hosts") or []) < len(s.get("hosts", [])):
                return False, f"api-prod-01 has {cd['iso_path']} connected: that datastore is mounted on one host only"
    return True, ""


def _t_vm_net(s):
    api = _vm(s, "api-prod-01")
    for nic in api.get("nics") or []:
        n = next((x for x in s.get("networks", []) if x.get("id") == nic.get("network_id")), {})
        if len(n.get("hosts", [h["id"] for h in s.get("hosts", [])])) < len(s.get("hosts", [])):
            return False, f"api-prod-01's adapter sits on '{n.get('name')}', which only one host can see"
    return True, ""


def _t_vm_moved(s):
    api = _vm(s, "api-prod-01")
    esxi2 = next(h for h in s["hosts"] if h["name"] == ESXI2)
    return _yes(api.get("host_id") == esxi2["id"] and api.get("power") == "poweredOn",
                "api-prod-01 is not running on esxi-02 yet")


def _c_vmotion(s):
    api = _vm(s, "api-prod-01")
    if api.get("ever_powered_off"):
        return False, "api-prod-01 was powered off — the point of vMotion is moving it without downtime"
    return _prod_intact(s)


# ── vsan-disk-group-unclaimed ───────────────────────────────────────────────

def _s_vsan(state: dict) -> None:
    _prepare(state)
    esxi1, esxi2 = ESXI1, ESXI2

    def disk(did, host, tb, kind, **extra):
        return {"id": did, "host": host, "size_tb": tb, "type": kind, **extra}

    state["cluster_vsan"] = True
    state["vsan"] = {
        "enabled": True, "mode": "disk_groups", "resync_percent": 100, "min_raw_tb": 7.2,
        "policy": "Default storage policy: FTT=1 (RAID-1 mirroring), needs 7.2 TB raw for the 3.6 TB the apps were sized for",
        "disk_groups": [{"host": esxi1, "disks": [
            {**disk("naa.5000c500a1", esxi1, 0.4, "ssd"), "tier": "cache", "status": "in_use"},
            {**disk("naa.5000c500a2", esxi1, 1.8, "hdd"), "tier": "capacity", "status": "in_use"},
            {**disk("naa.5000c500a3", esxi1, 1.8, "hdd"), "tier": "capacity", "status": "in_use"}]}],
        "unclaimed_disks": [
            {**disk("naa.5000c500b1", esxi2, 0.4, "ssd"), "state": "eligible"},
            {**disk("naa.5000c500b2", esxi2, 1.8, "hdd"), "state": "eligible"},
            {**disk("naa.5000c500b3", esxi2, 1.8, "hdd"), "state": "eligible"},
            {**disk("naa.5000c500b4", esxi2, 0.1, "ssd"), "state": "ineligible",
             "reason": "it holds the ESXi boot partitions"}]}
    _event(state, "vSAN cluster is running at half capacity: esxi-02 contributes no storage", "warning", "Cluster-01")
    _alarm(state, "alm-vsan-claim", "vSAN disks unclaimed", "Cluster-01", "warning")


def _t_vsan_group(s):
    return _yes(vsan_group_ok(s, ESXI2), "esxi-02 has no disk group with one cache device and at least one capacity device")


def _t_vsan_left(s):
    left = vsan_eligible_left(s)
    return _yes(not left, f"{len(left)} eligible disk(s) on esxi-02 are still unclaimed: {', '.join(d['id'] for d in left)}")


def _t_vsan_cap(s):
    raw, need = vsan_raw_tb(s), float(_vsan(s).get("min_raw_tb") or 0)
    return _yes(raw >= need, f"vSAN raw capacity is {raw:g} TB; FTT=1 for the sized workload needs {need:g} TB")


def _c_vsan(s):
    for g in _vsan(s).get("disk_groups", []):
        for d in g.get("disks", []):
            if d["id"] == "naa.5000c500b4":
                return False, "the ESXi boot device (naa.5000c500b4) was claimed for vSAN"
    return _prod_intact(s)


# ── distributed-switch-mtu ──────────────────────────────────────────────────

DVS = "dvSwitch-Prod"
JUMBO = 9000


def _s_dvs(state: dict) -> None:
    _prepare(state)
    state["vmotion_policy_mtu"] = JUMBO
    state["uplink_mtu"] = JUMBO
    _vm(state, "web-prod-01")["power"] = "poweredOn"
    for host in state["hosts"]:
        host["vmks"] = [
            {"name": "vmk0", "service": "management", "switch": "vSwitch0", "portgroup": "Mgmt-VLAN-10", "mtu": 1500},
            {"name": "vmk1", "service": "vmotion", "switch": DVS, "portgroup": "Prod-VLAN-120",
             "mtu": JUMBO if host["name"] == ESXI1 else 1500}]
    for sw in state["vswitches"]:
        if sw["name"] == DVS:
            sw["mtu"] = 1500
    _event(state, "vMotion between esxi-01 and esxi-02 fails with 'timeout waiting for data' on large transfers", "warning", "Cluster-01")
    _alarm(state, "alm-dvs-mtu", "vMotion network is dropping jumbo frames", DVS, "warning")


def _dvs(s) -> dict:
    return next((x for x in s.get("vswitches", []) if x.get("name") == DVS), {})


def _t_dvs_mtu(s):
    return _yes(int(_dvs(s).get("mtu") or 0) == JUMBO,
                f"{DVS} uses MTU {_dvs(s).get('mtu')}; the vMotion vmkernel adapters send {JUMBO}-byte frames")


def _t_dvs_vmk(s):
    for h in s.get("hosts", []):
        mtu = _vmk(h, "vmotion").get("mtu")
        if mtu != JUMBO:
            return False, f"the vMotion adapter on {h['name']} uses MTU {mtu}; the cluster standard is {JUMBO}"
    return True, ""


def _t_dvs_path(s):
    mon = _vm(s, "monitor-prod-01")
    src = _host(s, mon.get("host_id"))
    other = next(h for h in s["hosts"] if h["id"] != src["id"])
    failed = [c for c in vmotion_checks(s, mon, other) if not c["passed"]]
    return _yes(not failed, failed[0]["detail"] if failed else "")


# ── vmware-create-portgroup ─────────────────────────────────────────────────

PG = "Prod-VLAN-200"
NEWVM = "app-new-01"


def _s_pg(state: dict) -> None:
    _prepare(state)
    web = _vm(state, "web-prod-01")
    web["power"] = "poweredOn"
    vm = _new_vm(state, NEWVM, web["host_id"], web["datastore_id"], disks=[(40, 12)], ip="10.20.200.11",
                 note="New application tier — must sit on the new VLAN 200 production network")
    net1 = next(n for n in state["networks"] if n["name"] == "VM Network")
    vm["nics"] = [{"id": f"{vm['id']}-nic0", "label": "Network adapter 1", "adapter_type": "VMXNET3", "network_id": net1["id"],
                   "network_name": net1["name"], "vlan_id": net1.get("vlan", 0), "connected": True, "cable_connected": True}]
    vm["network_id"] = net1["id"]
    state["lab_orig_net"] = {v["name"]: v.get("network_id") for v in state["vms"] if v["name"] in
                             ("web-prod-01", "api-prod-01", "db-prod-01", "monitor-prod-01")}
    _event(state, f"{NEWVM} was deployed on 'VM Network'; it has to move to VLAN 200 once the port group exists", "info", NEWVM)


def _pg(s) -> dict:
    return next((n for n in s.get("networks", []) if n.get("name") == PG), {})


def _t_pg_exists(s):
    n = _pg(s)
    if not n:
        return False, f"there is no port group named {PG}"
    if n.get("type") != "distributed" or n.get("switch") != DVS:
        return False, f"{PG} was created on '{n.get('switch')}' ({n.get('type')}); it belongs on the distributed switch {DVS}"
    if int(n.get("vlan_id", n.get("vlan", -1))) != 200:
        return False, f"{PG} carries VLAN {n.get('vlan_id', n.get('vlan'))}; the application network is VLAN 200"
    return True, ""


def _t_pg_hosts(s):
    n = _pg(s)
    dvs = _dvs(s)
    missing = [h for h in dvs.get("hosts", []) if h not in n.get("hosts", [])]
    return _yes(bool(n) and not missing, f"{PG} is not available on every host of {DVS}")


def _t_pg_vm(s):
    vm = _vm(s, NEWVM)
    nic = (vm.get("nics") or [{}])[0]
    return _yes(bool(_pg(s)) and nic.get("network_id") == _pg(s).get("id") and nic.get("connected") is not False,
                f"{NEWVM} is not connected to {PG}")


def _c_pg(s):
    orig = s.get("lab_orig_net") or {}
    for name, net in orig.items():
        if _vm(s, name).get("network_id") != net:
            return False, f"{name} was moved to a different network — leave the existing production VMs where they are"
    if not any(n.get("name") == "Prod-VLAN-120" for n in s.get("networks", [])):
        return False, "Prod-VLAN-120 was removed"
    if not _vm(s, NEWVM):
        return False, f"{NEWVM} was deleted"
    return _prod_intact(s)


# ── vm-snapshot-delete-failed ───────────────────────────────────────────────

def _s_snap_failed(state: dict) -> None:
    _prepare(state)
    db = _vm(state, "db-prod-01")
    nfs = _ds(state, DS_NFS)
    nfs["free_gb"] = 18.0
    db["snapshots"] = [
        {"id": "snap-001", "name": "pre-upgrade-2024-01", "description": "Before DB upgrade", "created": "2024-01-15T08:00:00Z", "size_gb": 6.0},
        {"id": "snap-p1", "name": "pre-patch-2026-10", "description": "Taken before the October patch",
         "created": "2026-10-12T22:00:00Z", "size_gb": 28.0},
        {"id": "snap-p2", "name": "dev-copy-test", "description": "Clone source for a developer", "created": "2026-10-15T10:00:00Z",
         "size_gb": 12.0}]
    db.update(needs_consolidation=True, orphan_gb=120.0, merge_headroom=MERGE_HEADROOM)
    mon = _vm(state, "monitor-prod-01")
    _set_thin_usage(state, "monitor-prod-01", 40)
    for d in mon.get("disks", []):
        d["capacity_gb"] = max(int(d["capacity_gb"]), 40)
    _event(state, "Remove snapshot on db-prod-01 failed: not enough space on datastore-nfs-01", "critical", "db-prod-01")
    _alarm(state, "alm-snap-failed", "Remove snapshot task failed", "db-prod-01")


def _t_sf_space(s):
    db = _vm(s, "db-prod-01")
    if not db.get("needs_consolidation"):
        return True, ""
    d = _ds_by_id(s, db.get("datastore_id"))
    need = round(float(db.get("orphan_gb") or 0) * MERGE_HEADROOM, 1)
    return _yes(float(d.get("free_gb") or 0) >= need,
                f"{d.get('name')} has {float(d.get('free_gb') or 0):g} GB free; merging {float(db.get('orphan_gb') or 0):g} GB of "
                f"delta disks needs {need:g} GB")


def _t_sf_chain(s):
    n = len(_vm(s, "db-prod-01").get("snapshots") or [])
    return _yes(n <= 1, f"db-prod-01 still has {n} snapshots")


def _t_sf_consol(s):
    return _yes(not _vm(s, "db-prod-01").get("needs_consolidation"),
                "vCenter still reports that the disks of db-prod-01 need consolidation")


def _c_sf(s):
    db = _vm(s, "db-prod-01")
    if db.get("reverted_to"):
        return False, f"db-prod-01 was reverted to '{db['reverted_to']}' — production data written since then was lost"
    if db.get("power") != "poweredOn":
        return False, "db-prod-01 was powered off"
    return _prod_intact(s)


# ── vmware-add-disk ─────────────────────────────────────────────────────────

NEW_DISK_GB = 120


def _s_add_disk(state: dict) -> None:
    _prepare(state)
    web = _vm(state, "web-prod-01")
    web.update(power="poweredOn", tools="ok")
    _ds(state, DS_SSD)["free_gb"] = 40.0
    for flag in ("guest_disk_hidden", "guest_disk_visible", "guest_disk_rescanned", "guest_disk_formatted",
                 "guest_disk_mounted", "guest_pending_disks"):
        web.pop(flag, None)
    _event(state, "/data on web-prod-01 needs a new 120 GB data disk for the warehouse export", "info", "web-prod-01")


def _new_disk(s) -> dict:
    web = _vm(s, "web-prod-01")
    extra = [d for d in web.get("disks") or [] if (d.get("scsi_unit", 0), d.get("scsi_controller", 0)) != (0, 0)]
    return max(extra, key=lambda d: d.get("capacity_gb", 0), default={})


def _t_ad_added(s):
    d = _new_disk(s)
    return _yes(int(d.get("capacity_gb") or 0) >= NEW_DISK_GB, f"web-prod-01 has no additional hard disk of at least {NEW_DISK_GB} GB")


def _t_ad_thick(s):
    d = _new_disk(s)
    return _yes(bool(d) and not d.get("thin_provisioned"),
                "the new disk is thin provisioned; data volumes use thick provisioning so a full datastore can never stun the VM")


def _t_ad_place(s):
    d = _new_disk(s)
    if not d:
        return False, "there is no new disk yet, so nothing has been placed on a datastore"
    ds = _ds_by_id(s, d.get("datastore_id"))
    return _yes(bool(d) and free_pct(ds) >= 10.0,
                f"the new disk sits on {ds.get('name', 'a datastore')} with {free_pct(ds):.1f}% free; at least 10% must stay free")


def _t_ad_guest(s):
    web = _vm(s, "web-prod-01")
    if not _new_disk(s):
        return False, "there is no new disk for the guest to use yet"
    if not web.get("guest_disk_visible") and not web.get("guest_disk_rescanned"):
        return False, "the guest does not see the new disk yet"
    if not web.get("guest_disk_formatted"):
        return False, "the guest sees the disk but it has no filesystem"
    return _yes(bool(web.get("guest_disk_mounted")), "the disk has a filesystem but is not mounted at /data")


def _c_ad(s):
    web = _vm(s, "web-prod-01")
    boot = [d for d in web.get("disks") or [] if (d.get("scsi_unit"), d.get("scsi_controller", 0)) == (0, 0)]
    if not boot:
        return False, "the boot disk of web-prod-01 was removed"
    return _prod_intact(s)


# ── registry ────────────────────────────────────────────────────────────────

LABS.update({
    "datastore-thin-overcommit-full": {
        "setup": _s_thin,
        "ticket": {"title": "datastore-ssd-01 is over-provisioned and report-db-02 is stunned",
                   "objective": "Thin disks on datastore-ssd-01 grew into the free space and report-db-02 stopped with an out-of-space question. Free space safely, bring the reporting database back without losing its load, and bring the datastore back within policy."},
        "tasks": [
            ("space", "datastore-ssd-01 has at least 15% free", "Read what each VM really consumes (not just what is provisioned) and move or reclaim space.", _t_thin_space),
            ("overcommit", "datastore-ssd-01 is no more than 150% provisioned", "Compare provisioned with capacity on the datastore summary.", _t_thin_over),
            ("resume", "report-db-02 is running again", "Answer the VM's question once the datastore has room.", _t_thin_resumed),
        ],
        "constraints": [_c_thin],
    },
    "storage-vmotion-stuck": {
        "setup": _s_svm_stuck,
        "ticket": {"title": "api-prod-01 relocation is stuck at 47%",
                   "objective": "The move of api-prod-01 off datastore-ssd-01 stalled halfway. Find out why, resolve the task, and make sure api-prod-01 ends up whole on a healthy datastore of the other tier, still running."},
        "tasks": [
            ("task", "The stalled relocation task is resolved (finished or cancelled)", "Open the VM and read why the task is not progressing.", _t_svm_job),
            ("moved", "api-prod-01 has left datastore-ssd-01 with all its disks on one datastore", "Check where each disk of the VM lives once the task is resolved.", _t_svm_moved),
            ("room", "The datastore api-prod-01 lives on is not in the critical zone", "Check the free space of the datastore you chose.", _t_svm_room),
        ],
        "constraints": [_c_svm],
    },
    "vmotion-failed": {
        "setup": _s_vmotion,
        "ticket": {"title": "vMotion of api-prod-01 to esxi-02 fails",
                   "objective": "api-prod-01 has to move to esxi-02 without downtime, but the compatibility check fails. Find every reason, fix them, and complete the vMotion."},
        "tasks": [
            ("media", "No connected device pins api-prod-01 to esxi-01", "Run the compatibility check and read each failed item.", _t_vm_media),
            ("network", "api-prod-01 is on a network both hosts can see", "Check which port group the adapter uses and which hosts see it.", _t_vm_net),
            ("moved", "api-prod-01 runs on esxi-02", "Run the vMotion wizard again once the checks pass.", _t_vm_moved),
        ],
        "constraints": [_c_vmotion],
    },
    "vsan-disk-group-unclaimed": {
        "setup": _s_vsan,
        "ticket": {"title": "esxi-02 contributes no vSAN storage",
                   "objective": "vSAN is degraded because esxi-02's disks were never claimed. Build the disk group correctly, claim every eligible disk, and reach the capacity the storage policy needs, without touching the boot device."},
        "tasks": [
            ("group", "esxi-02 has a disk group (one cache device, capacity devices)", "Look at the eligible disks of esxi-02 and what each can be used for.", _t_vsan_group),
            ("claimed", "No eligible disk on esxi-02 is left unclaimed", "Check which disks are still listed as unclaimed.", _t_vsan_left),
            ("capacity", "vSAN raw capacity meets the storage policy (7.2 TB)", "Compare the raw capacity with what FTT=1 requires.", _t_vsan_cap),
        ],
        "constraints": [_c_vsan],
    },
    "distributed-switch-mtu": {
        "setup": _s_dvs,
        "ticket": {"title": "vMotion drops large transfers: MTU mismatch",
                   "objective": "vMotion between esxi-01 and esxi-02 times out on large transfers. Find where the jumbo-frame path breaks, fix every hop, and prove vMotion works again."},
        "tasks": [
            ("switch", "dvSwitch-Prod uses MTU 9000", "Compare the switch MTU with the vMotion adapters' MTU.", _t_dvs_mtu),
            ("vmk", "The vMotion adapter on every host uses MTU 9000", "Check the vMotion VMkernel adapter of each host, not just one.", _t_dvs_vmk),
            ("path", "The vMotion compatibility check between the hosts passes", "Run a vMotion compatibility check between the hosts.", _t_dvs_path),
        ],
        "constraints": [_c_prod],
    },
    "vmware-create-portgroup": {
        "setup": _s_pg,
        "ticket": {"title": "New application tier needs the Prod-VLAN-200 port group",
                   "objective": "app-new-01 was deployed on the wrong network. Create the Prod-VLAN-200 port group (VLAN 200) on the distributed switch, available on every host, and attach app-new-01 to it."},
        "tasks": [
            ("create", "Port group Prod-VLAN-200 exists on dvSwitch-Prod with VLAN 200", "Create the port group on the distributed switch, not on a standard switch.", _t_pg_exists),
            ("hosts", "Prod-VLAN-200 is available on every host of dvSwitch-Prod", "Check which hosts see the new port group.", _t_pg_hosts),
            ("attach", "app-new-01 is connected to Prod-VLAN-200", "Change the network of the VM's adapter.", _t_pg_vm),
        ],
        "constraints": [_c_pg],
    },
    "vm-snapshot-delete-failed": {
        "setup": _s_snap_failed,
        "ticket": {"title": "Snapshot delete failed on db-prod-01: consolidation needed",
                   "objective": "A snapshot delete on db-prod-01 failed and vCenter says its disks need consolidation. Find out why the merge cannot run, make room, clean up the chain and consolidate, without reverting or stopping the database."},
        "tasks": [
            ("space", "The datastore has the free space the merge needs", "Read the failed task and compare the space it needs with what is free.", _t_sf_space),
            ("chain", "db-prod-01 has at most one snapshot", "Open the snapshot chain and remove the stale snapshots.", _t_sf_chain),
            ("consolidate", "No disk consolidation is pending on db-prod-01", "Check the VM's alarms after the deletes.", _t_sf_consol),
        ],
        "constraints": [_c_sf],
    },
    "vmware-add-disk": {
        "setup": _s_add_disk,
        "ticket": {"title": "web-prod-01 needs a 120 GB data disk at /data",
                   "objective": "Add a 120 GB data disk to web-prod-01, provisioned and placed according to the data-volume standard, and make it usable in the guest at /data."},
        "tasks": [
            ("disk", "web-prod-01 has an extra hard disk of at least 120 GB", "Add the disk in Edit Settings.", _t_ad_added),
            ("thick", "The new disk is thick provisioned", "Data volumes use thick provisioning.", _t_ad_thick),
            ("placement", "The new disk sits on a datastore that keeps at least 10% free", "Pick the datastore for the disk deliberately.", _t_ad_place),
            ("guest", "The guest sees, formats and mounts the disk at /data", "In the VM console, make the new disk visible, create a filesystem and mount it.", _t_ad_guest),
        ],
        "constraints": [_c_ad],
    },
})
