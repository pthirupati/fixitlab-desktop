"""Graded vSphere labs composed from independent faults (see `practice_combo`).

Each fault owns its own VM, account, alarm, port group or host setting, so any three can be combined. Fixes go through
the same operations the vSphere console sends.
"""

from __future__ import annotations

from . import practice_combo as pc
from . import vmware_labs as vl
from .vmware_labs_hosts import drs_cfg, ensure_services, ha_cfg, ntp_synced

POOL: dict[str, pc.Fault] = {}
H1, H2 = "esxi-01.fixitlab.local", "esxi-02.fixitlab.local"
PROD_NET = "net-02"
LIMITATIONS = [
    "A training model of vSphere, not a real vCenter or ESXi host: only the operations of this console exist, a task completes "
    "at once and nothing was measured on real hardware.",
    "Guest operating systems are not modelled inside these virtual machines; what is graded is the vSphere inventory.",
]


def F(key, short, symptom, task, look, cause, diag, fix, say, why, topics, seed, pred, keep=None, res=()):
    POOL[key] = pc.Fault(key=key, short=short, symptom=symptom, task=task, look=look, cause=cause, diag=diag, fix=fix,
                         solution=say, why=why, seed=seed, pred=pred, keep=keep, topics=topics, res=tuple(res) or (key,))


def yes(ok: bool, why: str):
    return (True, "") if ok else (False, why)


def add_vm(state: dict, name: str, power: str = "poweredOn", net: str = PROD_NET, connected: bool = True, **extra) -> dict:
    netname = next(n["name"] for n in state["networks"] if n["id"] == net)
    vm = {"id": f"vm-{name}", "name": name, "host_id": "host-01", "datastore_id": "ds-01", "network_id": net,
          "resource_pool_id": "rp-prod", "power": power, "cpu": 2, "memory_mb": 4096, "disk_gb": 40,
          "guest_os": "Ubuntu Linux (64-bit)", "guest_os_version": "Ubuntu 22.04 LTS", "ip": f"10.20.30.{60 + len(state['vms'])}",
          "hostname": f"{name}.fixitlab.local", "tools": "ok" if power == "poweredOn" else "notRunning", "tools_version": "11333",
          "hardware_version": "vmx-19", "annotation": "", "snapshots": [], "cpu_pct": 4 if power == "poweredOn" else 0,
          "mem_pct": 30 if power == "poweredOn" else 0, "disk_io_mbps": 1, "net_mbps": 1,
          "nics": [{"id": f"nic-{name}", "label": "Network adapter 1", "adapter_type": "VMXNET3", "network_id": net,
                    "network_name": netname, "connected": connected, "cable_connected": connected}]}
    vm.update(extra)
    state["vms"].append(vm)
    next(h for h in state["hosts"] if h["id"] == "host-01").setdefault("vms", []).append(vm["id"])
    return vm


def vm_of(state: dict, name: str) -> dict:
    return next((v for v in state.get("vms", []) if v["name"] == name), {})


def host_of(state: dict, name: str) -> dict:
    return next(h for h in state["hosts"] if h["name"] == name)


def base(state: dict) -> None:
    state["physics"] = True
    state["cluster_model"] = True
    for h in state["hosts"]:
        ensure_services(h)


def finish(state: dict, mods: list) -> None:
    ha_cfg(state)
    drs_cfg(state)
    state["practice_base"] = {
        "vms": {v["name"]: v["power"] for v in state["vms"]},
        "permissions": sorted(p["id"] for p in state.get("permissions", [])),
        "may_delete": [],
        "may_power_off": [],
    }
    for m in mods:
        if m.key == "vm-stale":
            state["practice_base"]["may_delete"].append("retired-build-01")


def base_keep(state: dict):
    b = state.get("practice_base") or {}
    for name, power in (b.get("vms") or {}).items():
        vm = vm_of(state, name)
        if not vm:
            if name in b.get("may_delete", []):
                continue
            return False, f"the VM {name} was deleted"
        if power == "poweredOn" and vm.get("power") != "poweredOn":
            return False, f"the VM {name} was running and is now powered off"
    if not ha_cfg(state)["enabled"] and not state.get("practice_ha_off"):
        return False, "vSphere HA was switched off"
    extra = {p["id"] for p in state.get("permissions", [])} - set(b.get("permissions", []))
    return yes(not extra, "a new permission was granted on the inventory")


# -- virtual machines --------------------------------------------------------------------------------------------------------

F("vm-off", "a service VM left powered off", "The report service is down: report-app-01 is powered off.",
  "report-app-01 is powered on", "Look at the power state of the virtual machines.", "report-app-01 was shut down and never started again.",
  "the Summary tab of report-app-01", [("power_on", {"vm_name": "report-app-01"})], "Power on report-app-01.",
  "A guest that is off serves nothing, whatever the rest of the platform looks like.", ("vm", "lifecycle", "learn", "operate"),
  lambda s: add_vm(s, "report-app-01", power="poweredOff"),
  lambda s: yes(vm_of(s, "report-app-01").get("power") == "poweredOn", "report-app-01 is not powered on"))

F("nic-off", "a disconnected network adapter", "shop-web-02 is running but does not answer on the network at all.",
  "The network adapter of shop-web-02 is connected", "Check the network adapter in the VM's settings.",
  "The adapter is not connected.", "Edit Settings on shop-web-02",
  [("set_nic_connected", {"vm_name": "shop-web-02", "nic_id": "nic-shop-web-02", "connected": True})],
  "Open Edit Settings for shop-web-02 and connect network adapter 1.",
  "A disconnected adapter is the virtual equivalent of an unplugged cable.", ("vm", "network", "vmotion", "troubleshoot", "disconnected"),
  lambda s: add_vm(s, "shop-web-02", connected=False),
  lambda s: yes(bool((vm_of(s, "shop-web-02").get("nics") or [{}])[0].get("connected")), "shop-web-02's adapter is not connected"))

F("nic-net", "a VM attached to the wrong port group", "billing-app-02 has its address in VLAN 120 but cannot reach anything.",
  "billing-app-02 is on the Prod-VLAN-120 network", "Compare the VM's port group with its IP addressing.",
  "The adapter is on 'VM Network' (VLAN 0) instead of Prod-VLAN-120.", "Edit Settings on billing-app-02",
  [("edit_nic", {"vm_name": "billing-app-02", "nic_id": "nic-billing-app-02", "network_id": PROD_NET})],
  "Edit billing-app-02 and move network adapter 1 to Prod-VLAN-120.",
  "The port group decides the VLAN a virtual machine is on.", ("network", "dv", "switch", "security", "vmotion"),
  lambda s: add_vm(s, "billing-app-02", net="net-01"),
  lambda s: yes((vm_of(s, "billing-app-02").get("nics") or [{}])[0].get("network_id") == PROD_NET, "billing-app-02 is not on Prod-VLAN-120"))

_SNAPS = [{"id": f"snap-crm-{i}", "name": n, "description": "left after a change", "created": f"2026-09-0{i}T08:00:00Z", "size_gb": g}
          for i, (n, g) in enumerate((("before-patch", 6.0), ("before-upgrade", 9.0)), 1)]

F("snapshots", "old snapshots that were never removed", "crm-db-02 carries snapshots from changes finished months ago.",
  "crm-db-02 has no snapshots and keeps its current data", "Open the snapshot manager of crm-db-02.",
  "Two old snapshots are still chained to the disk.", "the Snapshots tab of crm-db-02",
  [("delete_snapshot", {"vm_name": "crm-db-02", "snapshot_id": s["id"]}) for s in _SNAPS],
  "Delete both snapshots of crm-db-02 (delete, do not revert).",
  "Snapshots are not backups: they grow and slow the disk; deleting merges the data, reverting throws it away.",
  ("snapshots", "operate", "datastore", "backup"),
  lambda s: add_vm(s, "crm-db-02", snapshots=[dict(x) for x in _SNAPS]),
  lambda s: yes(bool(vm_of(s, "crm-db-02")) and not vm_of(s, "crm-db-02").get("snapshots"), "crm-db-02 still has snapshots"),
  keep=lambda s: yes(not vm_of(s, "crm-db-02").get("reverted_to"), "crm-db-02 was reverted and lost data"))

F("consolidate", "disks that need consolidation", "vCenter warns that the disks of erp-batch-01 need consolidation.",
  "erp-batch-01 no longer needs disk consolidation", "Read the warning on the VM and the Snapshots menu.",
  "A failed snapshot removal left delta disks behind.", "the alarms of erp-batch-01",
  [("consolidate_snapshots", {"vm_name": "erp-batch-01"})], "Run Snapshots > Consolidate on erp-batch-01.",
  "Leftover delta disks keep consuming space although no snapshot is listed.", ("snapshots", "datastore", "troubleshoot"),
  lambda s: add_vm(s, "erp-batch-01", needs_consolidation=True, orphan_gb=12.0),
  lambda s: yes(bool(vm_of(s, "erp-batch-01")) and not vm_of(s, "erp-batch-01").get("needs_consolidation"),
                "erp-batch-01 still needs consolidation"))


def _seed_cd(s):
    add_vm(s, "jump-win-02", cdroms=[{"id": "cd-jump", "label": "CD/DVD drive 1", "iso_path": "[datastore-nfs-01] iso/win2022.iso",
                                      "connected": True, "connect_at_power_on": True}])


F("cdrom", "an install ISO left attached", "vMotion planning flags jump-win-02: an ISO from installation is still attached.",
  "No CD/DVD drive of jump-win-02 has an ISO connected", "Check the CD/DVD drive in the VM's settings.",
  "The installation ISO is still connected.", "Edit Settings on jump-win-02",
  [("remove_cdrom", {"vm_name": "jump-win-02", "cdrom_id": "cd-jump"})], "Remove (or disconnect) the CD/DVD drive of jump-win-02.",
  "Attached media can block migration and ties the VM to that datastore.", ("vmotion", "vm", "automation", "templates"),
  _seed_cd,
  lambda s: yes(bool(vm_of(s, "jump-win-02")) and not any(c.get("connected") and c.get("iso_path")
                                                          for c in vm_of(s, "jump-win-02").get("cdroms") or []),
                "jump-win-02 still has an ISO connected"))

F("tools", "outdated VMware Tools", "Backups of hr-app-02 cannot quiesce the guest: VMware Tools is out of date.",
  "VMware Tools on hr-app-02 is up to date", "Look at the Tools status on the VM summary.", "The installed Tools version is outdated.",
  "the Summary tab of hr-app-02", [("upgrade_vmware_tools", {"vm_name": "hr-app-02"})], "Upgrade VMware Tools on hr-app-02.",
  "Current Tools provide quiescing, clean shutdown and the paravirtual drivers.", ("vm", "tools", "observability", "backup", "patching"),
  lambda s: add_vm(s, "hr-app-02", tools="outOfDate"),
  lambda s: yes(vm_of(s, "hr-app-02").get("tools") == "ok", "VMware Tools on hr-app-02 is not current"))

F("vcpu-oversize", "a grossly oversized VM", "test-runner-01 was created with 24 vCPU although its job needs 4; it cannot be admitted.",
  "test-runner-01 has 4 vCPU and is powered on", "Compare the VM's configured CPUs with what it needs.",
  "It was configured with 24 vCPU.", "the Summary tab of test-runner-01",
  [("edit_vm", {"vm_name": "test-runner-01", "cpu": 4}), ("power_on", {"vm_name": "test-runner-01"})],
  "With test-runner-01 powered off, set 4 vCPU, then power it on.",
  "Extra vCPUs cost scheduling latency for every VM on the host.", ("vm", "resource", "pools", "drs", "production"),
  lambda s: add_vm(s, "test-runner-01", power="poweredOff", cpu=24),
  lambda s: yes(vm_of(s, "test-runner-01").get("cpu") == 4 and vm_of(s, "test-runner-01").get("power") == "poweredOn",
                "test-runner-01 is not running with 4 vCPU"))

F("vmem-small", "a VM given too little memory", "search-idx-01 keeps swapping: it was built with 1 GB instead of 8 GB.",
  "search-idx-01 has 8192 MB of memory and is powered on", "Read the configured memory of the VM.", "It has only 1024 MB.",
  "the Summary tab of search-idx-01",
  [("edit_vm", {"vm_name": "search-idx-01", "memory_mb": 8192}), ("power_on", {"vm_name": "search-idx-01"})],
  "With search-idx-01 powered off, set 8192 MB, then power it on.",
  "Memory can only be changed cold on this VM, so plan the change around a power cycle.", ("vm", "templates", "lifecycle"),
  lambda s: add_vm(s, "search-idx-01", power="poweredOff", memory_mb=1024),
  lambda s: yes(vm_of(s, "search-idx-01").get("memory_mb") == 8192 and vm_of(s, "search-idx-01").get("power") == "poweredOn",
                "search-idx-01 is not running with 8192 MB"))

F("vm-stale", "a retired VM still holding storage", "retired-build-01 was decommissioned (change approved) but still occupies 200 GB.",
  "retired-build-01 is deleted from the inventory and disk", "Find the decommissioned VM and its power state.",
  "The retired VM was powered off but never deleted.", "the VM list", [("delete_vm", {"vm_name": "retired-build-01"})],
  "Delete retired-build-01 from disk.", "Powered-off machines still consume datastore capacity.", ("datastore", "resource", "lifecycle"),
  lambda s: add_vm(s, "retired-build-01", power="poweredOff", disk_gb=200, annotation="DECOMMISSIONED - delete approved"),
  lambda s: yes(not vm_of(s, "retired-build-01"), "retired-build-01 is still in the inventory"))

F("mem-reservation", "an unnecessary full memory reservation", "cache-node-01 reserves all of its 16 GB and starves HA admission control.",
  "cache-node-01 has no memory reservation", "Check the resource settings of cache-node-01.", "16384 MB are reserved for it.",
  "the resource settings of cache-node-01", [("set_vm_reservation", {"vm_name": "cache-node-01", "memory_reservation_mb": 0})],
  "Set the memory reservation of cache-node-01 to 0.", "Reserved memory is held back from every other VM and from failover capacity.",
  ("ha", "drs", "resource", "pools", "production"),
  lambda s: add_vm(s, "cache-node-01", memory_mb=16384, memory_reservation_mb=16384),
  lambda s: yes(bool(vm_of(s, "cache-node-01")) and int(vm_of(s, "cache-node-01").get("memory_reservation_mb") or 0) == 0,
                "cache-node-01 still reserves memory"), res=("mem-reservation", "capacity"))

F("ha-priority", "a critical VM excluded from HA restarts", "queue-broker-01 did not come back after the last host test: HA skips it.",
  "queue-broker-01 has HA restart priority high", "Check the VM override in the cluster's HA settings.",
  "Its restart priority is Disabled.", "the cluster's VM overrides",
  [("set_vm_ha_override", {"vm_name": "queue-broker-01", "restart_priority": "high"})],
  "Set the HA restart priority of queue-broker-01 to High.", "An override can silently remove one VM from cluster protection.",
  ("ha", "drs", "production"),
  lambda s: add_vm(s, "queue-broker-01", ha_restart_priority="disabled"),
  lambda s: yes(vm_of(s, "queue-broker-01").get("ha_restart_priority") == "high", "queue-broker-01 does not restart with high priority"))

F("firmware", "a UEFI image booting with BIOS firmware", "uefi-app-01 was deployed from a UEFI image and stops at 'no operating system'.",
  "uefi-app-01 uses EFI firmware and is powered on", "Look at the VM options, boot section.", "The firmware is set to BIOS.",
  "VM Options of uefi-app-01",
  [("edit_vm_options", {"vm_name": "uefi-app-01", "boot_firmware": "EFI"}), ("power_on", {"vm_name": "uefi-app-01"})],
  "In VM Options set the firmware of uefi-app-01 to EFI, then power it on.",
  "Firmware type must match how the guest's disk was partitioned.", ("vm", "templates", "automation", "lifecycle"),
  lambda s: add_vm(s, "uefi-app-01", power="poweredOff", boot_firmware="BIOS"),
  lambda s: yes(vm_of(s, "uefi-app-01").get("boot_firmware") == "EFI" and vm_of(s, "uefi-app-01").get("power") == "poweredOn",
                "uefi-app-01 is not running with EFI firmware"))

# -- hosts and cluster ---------------------------------------------------------------------------------------------------------


def _ssh_seed(s):
    host_of(s, H2)["services"]["TSM-SSH"].update(running=True, policy="on")


F("ssh-on", "SSH left enabled on a host", "The hardening scan finds SSH running on esxi-02 and set to start with the host.",
  "SSH on esxi-02 is stopped and does not start with the host", "Check the services of the host.", "TSM-SSH runs with policy 'on'.",
  "Host > Configure > Services on esxi-02",
  [("host_service", {"host_name": H2, "service": "TSM-SSH", "service_action": "stop", "service_policy": "off"})],
  "Stop the SSH service on esxi-02 and set it to start and stop manually.",
  "An always-on remote shell widens the hypervisor's attack surface.", ("security", "rbac", "integration", "harden"),
  _ssh_seed,
  lambda s: yes(not host_of(s, H2)["services"]["TSM-SSH"]["running"] and host_of(s, H2)["services"]["TSM-SSH"]["policy"] == "off",
                "SSH on esxi-02 is still running or starts with the host"))


def _ntp_seed(s):
    h = host_of(s, H1)
    h["ntp_servers"] = ["10.99.99.1"]
    h["skew_s"] = 290


F("ntp-server", "a host with a dead time source", "esxi-01's clock drifts: its configured NTP server never answers.",
  "esxi-01 synchronises its time from a reachable NTP server", "Read the time configuration of esxi-01.",
  "Its only NTP server is 10.99.99.1, which does not exist.", "Host > Configure > Time Configuration on esxi-01",
  [("host_ntp_configure", {"host_name": H1, "servers": ["ntp.fixitlab.local"]})],
  "Set the NTP server of esxi-01 to ntp.fixitlab.local.", "Kerberos, logs and certificates all depend on correct time.",
  ("observability", "integration", "ntp", "esxi"), _ntp_seed,
  lambda s: yes(ntp_synced(host_of(s, H1)), "esxi-01 is not synchronised"))


def _ntpd_seed(s):
    host_of(s, H2)["services"]["ntpd"].update(running=False, policy="off")
    host_of(s, H2)["skew_s"] = 200
    host_of(s, H2)["ntp_servers"] = ["ntp.fixitlab.local"]


F("ntpd-stopped", "a stopped NTP daemon", "esxi-02 shows a growing clock offset although its NTP server is correct.",
  "The NTP daemon on esxi-02 runs and starts with the host", "Check the NTP service of esxi-02.",
  "ntpd is stopped and its start policy is off.", "Host > Configure > Services on esxi-02",
  [("host_service", {"host_name": H2, "service": "ntpd", "service_action": "start", "service_policy": "on"})],
  "Start the NTP daemon on esxi-02 and set it to start with the host.", "A correct server list does nothing while the daemon is stopped.",
  ("observability", "esxi", "operate"), _ntpd_seed,
  lambda s: yes(ntp_synced(host_of(s, H2)) and host_of(s, H2)["services"]["ntpd"]["policy"] == "on",
                "ntpd on esxi-02 is not running with start policy on"))

F("maintenance", "a host left in maintenance mode", "The cluster runs short of capacity: esxi-02 was never taken out of maintenance.",
  "esxi-02 is out of maintenance mode", "Look at the state of the hosts in the cluster.", "esxi-02 is still in maintenance mode.",
  "the cluster's Hosts tab", [("exit_maintenance", {"host_name": H2})], "Exit maintenance mode on esxi-02.",
  "A host in maintenance mode takes no virtual machines, so HA and DRS cannot use it.", ("ha", "drs", "vmotion", "patching"),
  lambda s: host_of(s, H2).update(maintenance=True),
  lambda s: yes(not host_of(s, H2).get("maintenance"), "esxi-02 is still in maintenance mode"), res=("maintenance", "capacity"))

F("drs-manual", "DRS only recommending moves", "Load is never rebalanced: DRS raises recommendations that nobody applies.",
  "DRS is enabled and fully automated", "Open the cluster's vSphere DRS settings.", "The automation level is Manual.",
  "Cluster > Configure > vSphere DRS", [("set_drs_config", {"enabled": True, "automation": "fullyAutomated"})],
  "Set the DRS automation level to Fully Automated.", "Manual DRS only advises; automation is what balances the cluster.",
  ("drs", "ha", "production"), lambda s: drs_cfg(s).update(automation="manual"),
  lambda s: yes(drs_cfg(s)["enabled"] and drs_cfg(s)["automation"] == "fullyAutomated", "DRS is not fully automated"))

F("ha-monitoring", "HA host monitoring switched off", "A review shows the cluster would not restart anything if a host failed now.",
  "vSphere HA is enabled with host monitoring on", "Open the cluster's vSphere HA settings.", "Host monitoring is disabled.",
  "Cluster > Configure > vSphere Availability", [("set_ha_config", {"enabled": True, "host_monitoring": True})],
  "Enable host monitoring in the vSphere HA settings.", "With host monitoring off, HA is on in name only.", ("ha", "production", "operate"),
  lambda s: ha_cfg(s).update(host_monitoring=False),
  lambda s: yes(ha_cfg(s)["enabled"] and ha_cfg(s)["host_monitoring"], "HA host monitoring is off"))

# -- storage, networks, inventory --------------------------------------------------------------------------------------------


def _ds_local(s):
    return next(d for d in s["datastores"] if d["name"] == "datastore-local-esxi01")


F("ds-full", "a nearly full datastore", "datastore-local-esxi01 has 12 GB left; it needs at least 20 percent free.",
  "datastore-local-esxi01 has at least 20% free space", "Check capacity and free space of the datastores.",
  "Only 12 of 480 GB are free.", "the Datastores view",
  [("expand_datastore", {"datastore": "datastore-local-esxi01", "gb": 200})], "Increase datastore-local-esxi01 (200 GB or more).",
  "Thin disks and snapshots fail hard when a datastore fills up.", ("datastore", "build", "observability"),
  lambda s: _ds_local(s).update(free_gb=12),
  lambda s: yes(_ds_local(s)["free_gb"] >= 0.2 * _ds_local(s)["capacity_gb"], "datastore-local-esxi01 is still below 20% free"))

F("portgroup", "a missing backup port group", "The new backup VMs need a port group named Backup-VLAN-130 (VLAN 130); it does not exist.",
  "A port group Backup-VLAN-130 with VLAN 130 exists", "List the networks of the datacenter.", "The port group was never created.",
  "the Networking view", [("create_portgroup", {"name": "Backup-VLAN-130", "vlan": 130})],
  "Create the port group Backup-VLAN-130 with VLAN ID 130.", "VMs can only be attached to port groups that exist.",
  ("network", "switch", "dv", "build"), lambda s: None,
  lambda s: yes(any(n["name"] == "Backup-VLAN-130" and int(n.get("vlan", n.get("vlan_id", -1))) == 130 for n in s["networks"]),
                "Backup-VLAN-130 with VLAN 130 does not exist"))

F("resource-pool", "a missing resource pool for test workloads",
  "Test VMs compete equally with production; policy wants a resource pool named Test-Pool with low CPU shares.",
  "A resource pool Test-Pool with low CPU shares exists", "Look at the resource pools of the cluster.", "There is no pool for test VMs.",
  "the cluster's resource pools", [("new_resource_pool", {"name": "Test-Pool", "cpu_shares": "low"})],
  "Create the resource pool Test-Pool with CPU shares Low.", "Shares decide who yields when the cluster is contended.",
  ("resource", "pools", "build"), lambda s: None,
  lambda s: yes(any(p["name"] == "Test-Pool" and p.get("cpu_shares") == "low" for p in s["resource_pools"]),
                "Test-Pool with low CPU shares does not exist"))

F("alarm-disabled", "the host CPU alarm definition disabled", "Nobody was paged during a CPU storm: the CPU usage alarm is disabled.",
  "The 'Virtual machine CPU usage' alarm definition is enabled", "Review the alarm definitions in vCenter.",
  "The definition is disabled.", "vCenter > Configure > Alarm Definitions",
  [("toggle_alarm_definition", {"alarm_def_id": "alarmdef-cpu"})], "Enable the 'Virtual machine CPU usage' alarm definition.",
  "A disabled definition never triggers, however bad things get.", ("observability", "tools", "monitoring"),
  lambda s: next(d for d in s["alarm_definitions"] if d["id"] == "alarmdef-cpu").update(enabled=False),
  lambda s: yes(next(d for d in s["alarm_definitions"] if d["id"] == "alarmdef-cpu")["enabled"], "the CPU alarm is still disabled"))


def _user(s, name):
    return next((u for u in s["vcenter_users"] if u["username"] == name), None)


def _add_user(s, name, role):
    s["vcenter_users"].append({"id": f"user-{name.split('@')[0]}", "username": name, "role": role, "enabled": True, "builtin": False,
                               "last_login": "97 days ago"})


F("leaver", "a leaver's vCenter account still active", "The account contractor7@vsphere.local belongs to someone who left three months ago.",
  "The account contractor7@vsphere.local is removed", "Review the vCenter single sign-on users.", "The account still exists and can sign in.",
  "Administration > Users", [("delete_vcenter_user", {"username": "contractor7@vsphere.local"})],
  "Remove the user contractor7@vsphere.local.", "Orphaned accounts are unwatched doors.", ("security", "rbac", "vcenter"),
  lambda s: _add_user(s, "contractor7@vsphere.local", "Virtual Machine User"),
  lambda s: yes(_user(s, "contractor7@vsphere.local") is None, "contractor7@vsphere.local still exists"),
  keep=lambda s: yes(_user(s, "administrator@vsphere.local") is not None, "the administrator account was removed"))

F("role-high", "a monitoring account with administrator rights", "monitoring@vsphere.local only reads metrics but holds the Administrator role.",
  "monitoring@vsphere.local has the Read Only role", "Compare each account's role with its job.", "It was given Administrator.",
  "Administration > Users", [("assign_user_role", {"username": "monitoring@vsphere.local", "role": "Read Only"})],
  "Assign the Read Only role to monitoring@vsphere.local.", "A service account should hold only what its job needs.",
  ("security", "rbac", "integration", "vcenter"),
  lambda s: _add_user(s, "monitoring@vsphere.local", "Administrator"),
  lambda s: yes((_user(s, "monitoring@vsphere.local") or {}).get("role") == "Read Only", "monitoring@vsphere.local is not Read Only"),
  keep=lambda s: yes((_user(s, "monitoring@vsphere.local") or {}).get("enabled") is True, "the monitoring account was disabled or deleted"))

F("permission", "an outside group with rights on the whole vCenter", "An audit finds CORP\\Vendors holding Administrator on vCenter.",
  "CORP\\Vendors has no permission on vCenter", "Review the permissions on the vCenter object.",
  "A propagating Administrator permission was left for the vendor group.", "vCenter > Permissions",
  [("revoke_permission", {"permission_id": "perm-vendors"})], "Remove the permission of CORP\\Vendors.",
  "A propagating permission at the root applies to every object below it.", ("security", "rbac", "vcenter"),
  lambda s: s["permissions"].append({"id": "perm-vendors", "entity": "vCenter", "entity_id": "vcenter", "entity_type": "vcenter",
                                     "principal": "CORP\\Vendors", "role": "Administrator", "propagate": True}),
  lambda s: yes(not any(p["principal"] == "CORP\\Vendors" for p in s["permissions"]), "CORP\\Vendors still has a permission"),
  keep=lambda s: yes(any(p["id"] == "perm-root" for p in s["permissions"]), "the built-in administrators permission was removed"))


class _Registry:
    """`practice_combo.register` speaks the LabSet interface; `vmware_labs` keeps a plain dict."""

    def register(self, slug, title, ticket, setup, tasks, constraints, limitations=None):
        vl.LABS[slug] = {"setup": setup, "ticket": {"title": title, "objective": ticket}, "tasks": tasks, "constraints": constraints}


try:
    from .practice_vmware_map import MAP
except ImportError:  # not generated yet
    MAP = {}

# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "vmotion": ("cdrom", "nic-off", "nic-net", "maintenance"),
    "datastore": ("ds-full", "vm-stale", "consolidate", "snapshots"),
    "resource-pools": ("resource-pool", "mem-reservation", "vcpu-oversize"),
    "tools": ("tools",),
    "vcenter-rbac": ("leaver", "role-high", "permission"),
    "dv-switch": ("portgroup", "nic-net"),
    "snapshots": ("snapshots", "consolidate"),
    "ha-drs": ("ha-priority", "drs-manual", "ha-monitoring", "mem-reservation"),
}

pc.register(_Registry(), POOL, MAP, base=base, finish=finish, base_keep=base_keep, limitations=LIMITATIONS)
