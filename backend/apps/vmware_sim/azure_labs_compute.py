"""Azure compute labs: sizing, managed disks (zone, attach, grow) and stopped vs deallocated billing."""

from __future__ import annotations

from . import azure_labs as al
from . import azure_ops as ops


def _world(st: dict, *, nsg: bool = True) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-web", [al.rule("AllowSSH", 110, "Allow", "22", source="203.0.113.0/24")])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-web", "10.10.1.0/24", "nsg-web")])


# ── azure-vm-undersized-resize ────────────────────────────────────────────────────────────────────────────────────
def _setup_undersized(st: dict) -> None:
    _world(st)
    al.add_vm(st, "vm-web01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web", size="Standard_B1s", pip=("pip-web01", "Static"),
              workload={"cpu_demand_vcpus": 1.3, "mem_demand_gb": 3.2})


def _cpu_ok(st: dict) -> tuple[bool, str]:
    v = ops.vm_metric(st, ops.vm_of(st, "vm-web01"), "Percentage CPU")
    return al.ok(v is not None and v < 75, f"CPU is at {v}% (limit 75%): the VM needs more vCPU")


def _mem_ok(st: dict) -> tuple[bool, str]:
    v = ops.vm_metric(st, ops.vm_of(st, "vm-web01"), "Memory Used %")
    return al.ok(v is not None and v < 85, f"Memory is at {v}% (limit 85%): the VM needs more RAM")


def _budget_ok(st: dict) -> tuple[bool, str]:
    m = ops.vm_compute_monthly(st, "vm-web01")
    return al.ok(0 < m <= 100, f"vm-web01 compute estimate is ${m}/month: the budget cap is $100 and the VM must be running")


al.LABS.register(
    "azure-vm-undersized-resize",
    title="Production VM Undersized for Its Workload",
    ticket="vm-web01 is pinned at 100% CPU and swapping on a Standard_B1s. Resize it to a size with the headroom the workload needs, within the $100/month compute budget.",
    setup=_setup_undersized,
    tasks=[
        ("cpu", "Give vm-web01 CPU headroom: average CPU below 75% for the workload (1.3 vCPU of demand)",
         "Check the metrics on the Monitor page, then pick a size with more vCPUs (Size > Resize, or az vm resize).", _cpu_ok),
        ("memory", "Give vm-web01 memory headroom: memory used below 85% for a 3.2 GiB working set",
         "The working set is 3.2 GiB; compare it with the size's RAM.", _mem_ok),
        ("budget", "Stay inside the compute budget ($100/month) and leave the VM running",
         "Larger is not better: D-series sizes cost more than the budget allows. Pick the smallest size that meets both headroom tasks.",
         lambda st: al.ok(_cpu_ok(st)[0] and _mem_ok(st)[0] and _budget_ok(st)[0], _cpu_ok(st)[1] or _mem_ok(st)[1] or _budget_ok(st)[1])),
    ],
    constraints=[al.not_deleted("vm-web01"), lambda st: al.ok(ops.vm_of(st, "vm-web01")["private_ip"] == "10.10.1.4", "The VM's private IP changed")],
    limitations=al.LIMITS + ["CPU and memory are derived from a fixed workload demand divided by the size's vCPU and RAM."],
)


# ── azure-attach-managed-disk ─────────────────────────────────────────────────────────────────────────────────────
def _setup_attach(st: dict) -> None:
    _world(st)
    al.add_vm(st, "vm-web01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web", pip=("pip-web01", "Static"))
    al.add_disk(st, "disk-data-unattached", 128, tags={"purpose": "app-data", "owner": "app-team", "workload": "read-heavy reports"})
    al.add_disk(st, "disk-scratch-old", 256, tags={"purpose": "scratch-old", "status": "decommission, do not attach"})


def _attached_right(st: dict) -> tuple[bool, str]:
    d = ops.disk_of(st, "disk-data-unattached")
    vm = ops.vm_of(st, "vm-web01")
    return al.ok(bool(d) and d["state"] == "Attached" and d["attached_to"] == "vm-web01" and "disk-data-unattached" in vm["data_disks"],
                 "disk-data-unattached is not attached to vm-web01 yet")


def _caching_ro(st: dict) -> tuple[bool, str]:
    lun = (ops.vm_of(st, "vm-web01").get("data_disk_luns") or {}).get("disk-data-unattached")
    return al.ok(bool(lun) and lun["caching"] == "ReadOnly", "The disk is not attached with ReadOnly host caching (the workload is read-heavy)" if not lun else f"Host caching is {lun['caching']}; use ReadOnly for a read-heavy data disk")


al.LABS.register(
    "azure-attach-managed-disk",
    title="Attach the Pending Data Disk to the Web VM",
    ticket="The app team's data disk (tags purpose=app-data, read-heavy reports) is created but not attached to vm-web01. Attach the right disk without stopping the VM; the old scratch disk is being decommissioned.",
    setup=_setup_attach,
    tasks=[
        ("attach", "Attach disk-data-unattached (the app-data disk, not the old scratch disk) to vm-web01",
         "Disks lists two unattached disks: read their tags. Attach the one tagged purpose=app-data.", _attached_right),
        ("caching", "Attach it with ReadOnly host caching, as the workload is read-heavy",
         "Host caching is chosen when the disk is attached. If you attached it with another setting, detach and attach again.",
         lambda st: al.ok(_attached_right(st)[0] and _caching_ro(st)[0], _attached_right(st)[1] or _caching_ro(st)[1])),
        ("online", "Finish with vm-web01 still running and the scratch disk untouched",
         "A data disk can be hot-added: there is no need to stop the VM.",
         lambda st: al.ok(_attached_right(st)[0] and _caching_ro(st)[0] and ops.vm_of(st, "vm-web01")["power_state"] == "running"
                          and ops.disk_of(st, "disk-scratch-old")["state"] == "Unattached",
                          "vm-web01 must be running and disk-scratch-old must stay unattached")),
    ],
    constraints=[al.not_deleted("vm-web01"), al.disks_kept("disk-data-unattached", "disk-scratch-old")],
    limitations=al.LIMITS + ["Mounting the disk inside the guest is not graded here."],
)


# ── az-disk-zone-mismatch ─────────────────────────────────────────────────────────────────────────────────────────
def _setup_zone(st: dict) -> None:
    _world(st)
    al.add_vm(st, "vm-app01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web", zone="1", pip=("pip-app01", "Static"))
    al.add_disk(st, "disk-app-data", 128, tags={"purpose": "app-data"}, zone="2")
    al.add_disk(st, "disk-archive-2023", 512, "Premium_SSD_LRS", tags={"purpose": "archive", "status": "do not attach"}, zone="1")


def _copy_disk(st: dict) -> dict | None:
    snaps = {s["name"] for s in st.get("snapshots") or [] if s.get("source_disk") == "disk-app-data"}
    return next((d for d in st["disks"] if d.get("source_snapshot") in snaps and str(d.get("zone")) == "1"), None)


def _snapshot_taken(st: dict) -> tuple[bool, str]:
    return al.ok(any(s.get("source_disk") == "disk-app-data" for s in st.get("snapshots") or []), "No snapshot of disk-app-data exists yet: snapshot before touching the data")


def _zonal_copy(st: dict) -> tuple[bool, str]:
    return al.ok(_copy_disk(st) is not None, "No disk in zone 1 was created from a snapshot of disk-app-data (a blank disk loses the data)")


def _copy_attached(st: dict) -> tuple[bool, str]:
    d = _copy_disk(st)
    vm = ops.vm_of(st, "vm-app01")
    return al.ok(bool(d) and d["attached_to"] == "vm-app01" and d["name"] in vm["data_disks"], "The zone 1 copy is not attached to vm-app01")


al.LABS.register(
    "az-disk-zone-mismatch",
    title="Data Disk Will Not Attach: Availability Zone Mismatch",
    ticket="disk-app-data holds the app team's data but cannot be attached to vm-app01 (zone 1). Get the data onto the VM without deleting or losing the original.",
    setup=_setup_zone,
    tasks=[
        ("snapshot", "Take a snapshot of disk-app-data before changing anything",
         "Disks > Snapshot (az snapshot create --source disk-app-data).", _snapshot_taken),
        ("zonal-copy", "Create a new managed disk in availability zone 1 from that snapshot",
         "A zonal VM only attaches disks from its own zone. Create the disk from the snapshot with zone 1 (az disk create --source ... --zone 1).", _zonal_copy),
        ("attach", "Attach the zone 1 copy to vm-app01",
         "Attach the new disk, not disk-archive-2023.", _copy_attached),
        ("verify", "Finish with the copy as vm-app01's only data disk, at least as large as the original, VM running",
         "Check the VM's data disks list.",
         lambda st: al.ok(_copy_attached(st)[0] and ops.vm_of(st, "vm-app01")["data_disks"] == [_copy_disk(st)["name"]]
                          and _copy_disk(st)["size_gb"] >= 128 and ops.vm_of(st, "vm-app01")["power_state"] == "running",
                          "vm-app01 must be running with exactly one data disk: the copy of disk-app-data")),
    ],
    constraints=[al.disks_kept("disk-app-data", "disk-archive-2023"), al.not_deleted("vm-app01"),
                 lambda st: al.ok(ops.disk_of(st, "disk-archive-2023")["state"] == "Unattached", "disk-archive-2023 was attached: it must stay unattached")],
    limitations=al.LIMITS,
)


# ── az-disk-grow-os ───────────────────────────────────────────────────────────────────────────────────────────────
def _setup_grow(st: dict) -> None:
    _world(st)
    al.add_vm(st, "vm-app01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web", os_gb=30, os_used_gb=29.0, pip=("pip-app01", "Static"))
    d = al.add_disk(st, "vm-app01_data", 64, attached_to="vm-app01")
    ops.vm_of(st, "vm-app01")["data_disks"].append(d["name"])
    ops.vm_of(st, "vm-app01")["data_disk_luns"][d["name"]] = {"lun": 0, "caching": "None"}


def _os_disk(st: dict) -> dict:
    return ops.disk_of(st, "vm-app01_OsDisk")


def _os_grown(st: dict) -> tuple[bool, str]:
    n = _os_disk(st)["size_gb"]
    return al.ok(64 <= n <= 128, f"The OS disk is {n} GiB: grow it to between 64 and 128 GiB")


def _cycled(st: dict) -> tuple[bool, str]:
    log = " ".join(str(e.get("message")) for e in st.get("events") or [])
    vm = ops.vm_of(st, "vm-app01")
    return al.ok("Deallocated vm-app01" in log and vm["power_state"] == "running",
                 "vm-app01 must have been deallocated for the resize and be running again" if "Deallocated vm-app01" not in log else f"vm-app01 is {vm['power_state']}: start it again")


al.LABS.register(
    "az-disk-grow-os",
    title="OS Disk 97% Full: Grow It Safely",
    ticket="vm-app01's 30 GiB OS disk is at 97%. Grow it to give the OS room (64 to 128 GiB), keep the data disk as it is, and bring the VM back.",
    setup=_setup_grow,
    tasks=[
        ("grow", "Grow the OS disk to between 64 and 128 GiB",
         "An OS disk cannot be resized while its VM is allocated: deallocate first, then az disk update --size-gb.", _os_grown),
        ("cycle", "Deallocate for the resize and start vm-app01 again",
         "Deallocate, resize, then Start. The activity log records the deallocation.", lambda st: al.ok(_os_grown(st)[0] and _cycled(st)[0], _os_grown(st)[1] if not _os_grown(st)[0] else _cycled(st)[1])),
        ("headroom", "Finish with the OS disk under 70% used and the VM running",
         "Used space is 29 GiB: pick a size that leaves it below 70%.",
         lambda st: al.ok(_os_grown(st)[0] and _cycled(st)[0] and _os_disk(st)["size_gb"] and 100 * 29.0 / _os_disk(st)["size_gb"] < 70, "The OS disk still shows 70% or more used")),
    ],
    constraints=[al.not_deleted("vm-app01"), al.disks_kept("vm-app01_data"),
                 lambda st: al.ok(ops.disk_of(st, "vm-app01_data")["size_gb"] == 64 and ops.vm_of(st, "vm-app01")["size"] == "Standard_B2s", "The data disk or the VM size was changed")],
    limitations=al.LIMITS + ["Growing the partition and filesystem inside the guest is not graded; the used-space figure is fixed at 29 GiB."],
)


# ── az-vm-deallocate-billing ──────────────────────────────────────────────────────────────────────────────────────
def _setup_billing(st: dict) -> None:
    _world(st)
    al.add_vm(st, "vm-web01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web", pip=("pip-web01", "Static"), tags={"env": "prod"})
    al.add_vm(st, "vm-batch01", "10.10.1.10", vnet="vnet-prod", subnet="snet-web", size="Standard_D4s_v5", state_power="stopped",
              pip=("pip-batch01", "Dynamic"), tags={"env": "dev", "note": "nightly job finished, shut down from inside the OS"})
    al.add_vm(st, "vm-test02", "10.10.1.11", vnet="vnet-prod", subnet="snet-web", size="Standard_D2s_v5", pip=("pip-test02", "Dynamic"),
              tags={"env": "dev", "note": "idle since the sprint ended"})
    st["az_baseline_total"] = ops.billing(st)["total"]


def _idle_off(name: str):
    def pred(st: dict) -> tuple[bool, str]:
        vm = ops.vm_of(st, name)
        return al.ok(bool(vm) and vm["power_state"] == "deallocated",
                     f"{name} is {vm['power_state'] if vm else 'missing'}: only a deallocated VM stops compute billing" if vm and vm["power_state"] == "stopped" else f"{name} is {vm['power_state'] if vm else 'missing'}, not deallocated")
    return pred


def _prod_untouched(st: dict) -> tuple[bool, str]:
    vm = ops.vm_of(st, "vm-web01")
    pip = ops._by_name(st["public_ips"], "pip-web01")
    return al.ok(bool(vm) and vm["power_state"] == "running" and bool(pip) and pip["ip"] == vm.get("public_ip") and vm["public_ip"],
                 "vm-web01 (production) must keep running with its static public IP")


al.LABS.register(
    "az-vm-deallocate-billing",
    title="Idle Dev VMs Still Billing: Stopped vs Deallocated",
    ticket="FinOps flagged compute spend on two idle dev VMs (vm-batch01 was shut down from inside the OS, vm-test02 is idle). Stop the compute charges without deleting anything and leave production alone.",
    setup=_setup_billing,
    tasks=[
        ("batch", "Make vm-batch01 stop costing compute: its power state must be deallocated, not just stopped",
         "az vm stop and an OS shutdown leave compute allocated and billed. az vm deallocate releases it.", _idle_off("vm-batch01")),
        ("test", "Do the same for the running idle VM vm-test02",
         "Use the portal's Stop (deallocate) or az vm deallocate; az vm stop would still bill.", _idle_off("vm-test02")),
        ("spend", "Finish with dev compute at $0, the monthly estimate down by more than $100, and production still running",
         "Check Cost: disks and static public IPs keep billing; dynamic public IPs are released when a VM is deallocated.",
         lambda st: al.ok(_idle_off("vm-batch01")(st)[0] and _idle_off("vm-test02")(st)[0] and _prod_untouched(st)[0]
                          and ops.billing(st)["total"] < st["az_baseline_total"] - 100, "The estimate has not dropped by more than $100 with production untouched")),
    ],
    constraints=[al.not_deleted("vm-web01", "vm-batch01", "vm-test02"),
                 lambda st: al.ok(len(st["disks"]) == 3, "A managed disk was deleted: disks hold data and must be kept"), _prod_untouched],
    limitations=al.LIMITS + ["Prices are illustrative (a 730-hour month), not Azure rates; reservations and savings plans are not modelled."],
)
