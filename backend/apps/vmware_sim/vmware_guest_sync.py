"""Engine-backed guests for VMs whose storage lives on a real array session (NetApp, PowerMax).

In a storage-linked lab the learner can log in to a VM and see what vCenter provisioned: every extra VMDK
appears as a block device in the guest (hidden until a SCSI rescan when it was hot-added), and each one inherits
the health of the datastore it sits on — which the NetApp / Dell fabric derives from the array on every read.
So a volume going offline, a revoked export rule or a write-disabled device is visible from inside the VM as
I/O errors or a read-only file system, not only as an alarm in vCenter.

Modelled simplifications (not compared with a real guest): one filesystem per extra disk, no LVM on the new
disk, device names assigned in the order disks were added, and guest-visible capacity follows the VMDK size
immediately. Windows guests keep the browser shell.
"""

from __future__ import annotations

from . import vmware_guest_model as gm

LETTERS = "bcdefghijklmnopqrstuvwxyz"


def _is_windows(vm: dict) -> bool:
    return "windows" in f"{vm.get('guest_os', '')} {vm.get('guest_os_version', '')}".lower()


def _io(vm_state_ds: dict | None) -> tuple[str, str]:
    """('ok'|'readonly'|'error', reason) for the datastore a disk lives on."""
    if not vm_state_ds or "accessible" not in vm_state_ds:
        return "ok", ""
    if not vm_state_ds.get("accessible"):
        return "error", vm_state_ds.get("inaccessible_reason") or "datastore is not accessible"
    if vm_state_ds.get("read_only"):
        return "readonly", vm_state_ds.get("inaccessible_reason") or "datastore is read-only"
    return "ok", ""


def sync(vm_state: dict) -> None:
    """Create/refresh the guest of every Linux VM from its VMDKs. Idempotent; mutates `vm_state`."""
    datastores = {d["id"]: d for d in vm_state.get("datastores", [])}
    if not any(d.get("backing") for d in datastores.values()):
        return
    for vm in vm_state.get("vms", []):
        if _is_windows(vm):
            continue
        g = vm.get("guest")
        first = g is None
        if first:
            if vm.get("guest_engine"):
                continue  # a lab-owned guest model; leave it alone
            g = gm.new_guest(hostname=vm.get("hostname") or vm.get("name", "vm"), synced_from_vmdks=True)
            vm["guest"], vm["guest_engine"] = g, True
        elif not g.get("synced_from_vmdks"):
            continue
        extra = [d for d in vm.get("disks") or [] if (d.get("scsi_controller", 0), d.get("scsi_unit", 0)) != (0, 0)]
        known = {d["vmdk"]: d for d in g["disks"] if d.get("vmdk")}
        for vd in sorted(extra, key=lambda d: (d.get("scsi_controller", 0), d.get("scsi_unit", 0))):
            gd = known.get(vd["id"])
            if gd is None:
                used = {d["dev"] for d in g["disks"]}
                dev = next((f"sd{c}" for c in LETTERS if f"sd{c}" not in used), None)
                if dev is None:
                    continue
                hot = vm.get("power") == "poweredOn" and not first
                gd = {"dev": dev, "vmdk": vd["id"], "size_gb": int(vd.get("capacity_gb") or 0), "visible": not hot,
                      "partitioned": False, "fs": None, "uuid": None, "mounted_on": None}
                g["disks"].append(gd)
            gd["size_gb"] = int(vd.get("capacity_gb") or gd["size_gb"])
            gd["io"], gd["io_reason"] = _io(datastores.get(vd.get("datastore_id")))
        live = {d["id"] for d in extra}
        for gd in [d for d in g["disks"] if d.get("vmdk") and d["vmdk"] not in live]:
            g["disks"].remove(gd)
            g["mounts"] = {m: dev for m, dev in g["mounts"].items() if not dev.startswith(f"/dev/{gd['dev']}")}
        if vm.get("guest_disk_visible"):  # the browser shell's "rescan SCSI bus" button
            for gd in g["disks"]:
                gd["visible"] = True
        g["root_io"], g["root_io_reason"] = _io(datastores.get(vm.get("datastore_id")))
