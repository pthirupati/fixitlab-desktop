"""Per-lab faults, tasks and graders for the vSphere training model.

Each lab is registered under its exact scenario slug and is an ordered list of TASKS (live predicates over the
inventory, false at the start and true after the lab's own fix) plus CONSTRAINTS (things the learner must not
break). The authoritative grader is "every task done and every constraint holds", so the checklist the learner
sees and the verdict can never disagree, and one lab's fix cannot satisfy another lab. Every predicate fails
CLOSED and says what is still wrong without giving the clicks away.

Faults are planted in the same inventory the console shows, and the facts that matter are DERIVED from it
(`physics`): a VM's CPU ready time follows its host's vCPU:pCPU ratio, deleting a snapshot returns space to the
datastore only once consolidation has merged the delta, answering "copied" to a moved VM's question changes its
identity. A lab that is not registered here falls back to the older flag-based rules in `engine.validate_vmware_lab`.

Modelled simplifications (also in each scenario's `limitations`; not compared with a real vCenter or ESXi host):
- CPU ready = 9 points per 1.0 of vCPU:pCPU ratio above 2.0, capped at 60. Real ready time depends on scheduler
  behaviour, co-scheduling and the workload, not on a single ratio.
- A snapshot over 20 GB leaves 40% of its size as an unconsolidated delta until "Consolidate" runs.
- Tools status is a label; upgrading does not model the in-guest installer or a reboot.
"""

from __future__ import annotations

import copy
from typing import Callable

Pred = Callable[[dict], tuple[bool, str]]

PROD = ("web-prod-01", "api-prod-01", "db-prod-01", "monitor-prod-01")
READY_PER_RATIO = 9.0
READY_FREE_RATIO = 2.0
READY_OK_PCT = 5.0
HOST_MAX_RATIO = 3.0
BIG_SNAPSHOT_GB = 20
ORPHAN_SHARE = 0.4


def _yes(cond: bool, missing: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, missing)


def _vm(state: dict, name: str) -> dict:
    return next((v for v in state.get("vms", []) if v.get("name") == name), {})


def _host(state: dict, hid: str | None) -> dict:
    return next((h for h in state.get("hosts", []) if h.get("id") == hid), {})


def _ds(state: dict, name: str) -> dict:
    return next((d for d in state.get("datastores", []) if d.get("name") == name), {})


def _alarm(state: dict, aid: str, name: str, entity: str, severity: str = "critical") -> None:
    events = state.get("events") or [{}]
    state.setdefault("alarms", []).append({"id": aid, "name": name, "entity": entity, "severity": severity,
                                           "status": "active", "time": events[-1].get("time", "")})


def _event(state: dict, msg: str, sev: str, entity: str) -> None:
    from .engine import _event as ev
    state.setdefault("events", []).append(ev(msg, sev, entity))


# ── physics ─────────────────────────────────────────────────────────────────

def host_cores(host: dict) -> int:
    return max(1, int(host.get("cpu_sockets") or 1) * int(host.get("cpu_cores_per_socket") or 1))


def host_ratio(state: dict, hid: str) -> float:
    host = _host(state, hid)
    vcpus = sum(int(v.get("cpu") or 0) for v in state.get("vms", [])
                if v.get("host_id") == hid and v.get("power") == "poweredOn")
    return vcpus / host_cores(host) if host else 0.0


def cpu_ready_pct(state: dict, vm: dict) -> float:
    if vm.get("power") != "poweredOn":
        return 0.0
    over = host_ratio(state, vm.get("host_id")) - READY_FREE_RATIO
    return round(min(60.0, max(0.0, over * READY_PER_RATIO)), 1)


BOOT_HOOKS: list[Callable[[dict, dict], None]] = []  # `fn(state, vm)` runs whenever a VM's guest (re)boots


def on_boot(state: dict, vm: dict) -> None:
    """The engine calls this when a VM powers on or its guest restarts; physics sessions only."""
    if not state.get("physics"):
        return
    for hook in BOOT_HOOKS:
        hook(state, vm)


DERIVERS: list[Callable[[dict], None]] = []  # family modules append `fn(state)` to re-derive what the console shows
ENRICHERS: list[Callable[[dict], None]] = []  # like DERIVERS but run for EVERY session (fill defaults the panels read)


def refresh(state: dict) -> None:
    """Re-derive the values the console shows (called on every state read of a physics session)."""
    for enrich in ENRICHERS:
        enrich(state)
    if not state.get("physics"):
        return
    for derive in DERIVERS:
        derive(state)
    for v in state.get("vms", []):
        v["cpu_ready_pct"] = cpu_ready_pct(state, v)
    for h in state.get("hosts", []):
        h["vcpu_ratio"] = round(host_ratio(state, h["id"]), 2)
    alarms = state.setdefault("alarms", [])
    needs = [v["name"] for v in state.get("vms", []) if v.get("needs_consolidation")]
    state["alarms"] = [a for a in alarms if not (a.get("id", "").startswith("alm-consol-") and a["entity"] not in needs)]
    have = {a["entity"] for a in state["alarms"] if a.get("id", "").startswith("alm-consol-")}
    for name in needs:
        if name not in have:
            _alarm(state, f"alm-consol-{name}", "Virtual machine disk consolidation is needed", name, "warning")


def on_delete_snapshot(state: dict, vm: dict, snap: dict) -> None:
    """Deleting a snapshot merges its delta into the parent; the space comes back, except the part a big merge strands."""
    if not state.get("physics"):
        return
    size = float(snap.get("size_gb") or 0)
    ds = next((d for d in state.get("datastores", []) if d["id"] == vm.get("datastore_id")), None)
    if not ds or size <= 0:
        return
    orphan = round(size * ORPHAN_SHARE, 1) if size >= BIG_SNAPSHOT_GB else 0.0
    ds["free_gb"] = round(min(ds["capacity_gb"], ds["free_gb"] + size - orphan), 1)
    if orphan:
        vm["needs_consolidation"] = True
        vm["orphan_gb"] = round(float(vm.get("orphan_gb") or 0) + orphan, 1)


def on_consolidate(state: dict, vm: dict) -> tuple[bool, str]:
    """Merge stranded delta disks. Returns (ok, error)."""
    ds = next((d for d in state.get("datastores", []) if d["id"] == vm.get("datastore_id")), None)
    if not vm.get("needs_consolidation"):
        return False, f"{vm['name']} does not need disk consolidation"
    if ds:
        ds["free_gb"] = round(min(ds["capacity_gb"], ds["free_gb"] + float(vm.get("orphan_gb") or 0)), 1)
    vm.pop("needs_consolidation", None)
    vm.pop("orphan_gb", None)
    return True, ""


def answer_question(state: dict, vm: dict, choice: str) -> tuple[bool, str]:
    q = vm.get("question_pending")
    if not isinstance(q, dict):
        vm.pop("question_pending", None)
        return True, ""
    if choice not in q.get("choices", []):
        return False, "Choose one of the answers offered: " + ", ".join(q.get("choices", []))
    vm.pop("question_pending", None)
    vm["question_answer"] = choice
    if choice != q.get("moved"):
        vm["identity_changed"] = True
        vm["annotation"] = (vm.get("annotation") or "") + " [new UUID/MAC after 'copied' answer]"
    return True, ""


# ── shared constraint ───────────────────────────────────────────────────────

def _prod_intact(state: dict, running: tuple[str, ...] = PROD) -> tuple[bool, str]:
    for name in PROD:
        vm = _vm(state, name)
        if not vm:
            return False, f"production VM {name} was deleted"
    for name in running:
        if _vm(state, name).get("power") != "poweredOn":
            return False, f"production VM {name} is not powered on"
    return True, ""


# ── vmware-guest-powered-off ────────────────────────────────────────────────

def _s_powered_off(state: dict) -> None:
    host = _host(state, _vm(state, "web-prod-01").get("host_id"))
    host["maintenance"] = True
    web = _vm(state, "web-prod-01")
    web.update(power="poweredOff", tools="notRunning", cpu_pct=0, mem_pct=0)
    _event(state, f"Host {host['name']} entered maintenance mode for patching", "warning", host["name"])
    _event(state, "VM web-prod-01 powered off — customer reports the site is down", "critical", "web-prod-01")
    _alarm(state, "alm-vm-off", "Virtual machine is powered off", "web-prod-01")


def _t_host_usable(s):
    h = _host(s, _vm(s, "web-prod-01").get("host_id"))
    return _yes(not h.get("maintenance") and h.get("status") == "connected",
                f"{h.get('name', 'the host')} cannot run VMs: " + ("it is in maintenance mode" if h.get("maintenance") else "it is not connected"))


def _t_web_on(s):
    return _yes(_vm(s, "web-prod-01").get("power") == "poweredOn", "web-prod-01 is not powered on")


def _t_web_tools(s):
    return _yes(_vm(s, "web-prod-01").get("tools") == "ok", "VMware Tools does not report the guest as running yet")


def _c_others_untouched(s):
    return _prod_intact(s, ("api-prod-01", "db-prod-01"))


# ── vm-snapshot-chain-long ──────────────────────────────────────────────────

SNAPS = [("pre-upgrade-2026-03", 38.0), ("before-patch-tuesday", 22.0), ("dev-test-1", 15.0),
         ("dev-test-2", 9.0), ("veeam-leftover", 6.0), ("qa-baseline", 4.0)]


def _s_snapshots(state: dict) -> None:
    web = _vm(state, "web-prod-01")
    web["power"] = "poweredOn"
    web["snapshots"] = [{"id": f"snap-{i}", "name": n, "description": "left behind by an earlier change",
                         "created": f"2026-0{3 + i // 3}-1{i}T09:00:00Z", "size_gb": sz} for i, (n, sz) in enumerate(SNAPS, 1)]
    ds = next(d for d in state["datastores"] if d["id"] == web["datastore_id"])
    ds["free_gb"] = 180.0
    web["disk_io_mbps"] = 3
    state["physics"] = True
    _event(state, "web-prod-01 disk latency is 85 ms — 6 snapshots are chained to the base disk", "warning", "web-prod-01")
    _alarm(state, "alm-snap-chain", "Virtual machine has a deep snapshot chain", "web-prod-01", "warning")


def _t_chain_short(s):
    n = len(_vm(s, "web-prod-01").get("snapshots") or [])
    return _yes(n <= 1, f"web-prod-01 still has {n} snapshots chained to its base disk")


def _t_no_orphans(s):
    vm = _vm(s, "web-prod-01")
    return _yes(not vm.get("needs_consolidation"), "vCenter reports that the disks of web-prod-01 need consolidation")


def _t_ds_headroom(s):
    d = _ds(s, "datastore-ssd-01")
    need = d.get("capacity_gb", 0) * 0.12
    return _yes(d.get("free_gb", 0) >= need, f"datastore-ssd-01 has {d.get('free_gb', 0):.0f} GB free; the policy wants {need:.0f} GB (12%)")


def _c_not_reverted(s):
    vm = _vm(s, "web-prod-01")
    if vm.get("reverted_to"):
        return False, f"web-prod-01 was reverted to '{vm['reverted_to']}' — the production data written since then was lost"
    return _prod_intact(s, ("web-prod-01", "api-prod-01", "db-prod-01"))


# ── vm-cpu-ready-high ───────────────────────────────────────────────────────

BATCH = "batch-etl-01"


def _s_cpu_ready(state: dict) -> None:
    web = _vm(state, "web-prod-01")
    web["power"] = "poweredOn"
    host = _host(state, web["host_id"])
    state["vms"].append({
        "id": "vm-batch-etl", "name": BATCH, "host_id": host["id"], "datastore_id": web["datastore_id"],
        "network_id": web["network_id"], "resource_pool_id": web.get("resource_pool_id"), "power": "poweredOn",
        "cpu": 56, "memory_mb": 32768, "disk_gb": 100, "guest_os": "Red Hat Enterprise Linux 8 (64-bit)",
        "guest_os_version": "RHEL 8.6", "ip": "10.20.30.60", "hostname": "batch-etl-01.fixitlab.local",
        "tools": "ok", "tools_version": "11333", "hardware_version": "vmx-19", "annotation": "Nightly ETL — must stay running",
        "snapshots": [], "cpu_pct": 96, "mem_pct": 60, "disk_io_mbps": 40, "net_mbps": 20})
    host.setdefault("vms", []).append("vm-batch-etl")
    state["physics"] = True
    refresh(state)
    _event(state, f"web-prod-01 CPU ready is {_vm(state, 'web-prod-01')['cpu_ready_pct']}% — page loads are slow", "warning", "web-prod-01")
    _alarm(state, "alm-cpu-ready", "Virtual machine CPU ready is high", "web-prod-01", "warning")


def _t_ready_ok(s):
    r = cpu_ready_pct(s, _vm(s, "web-prod-01"))
    return _yes(r <= READY_OK_PCT, f"web-prod-01 CPU ready is {r}% (target {READY_OK_PCT}% or less)")


def _t_hosts_ok(s):
    for h in s.get("hosts", []):
        r = host_ratio(s, h["id"])
        if r > HOST_MAX_RATIO:
            return False, f"{h['name']} runs {r:.1f} vCPU per physical core; the cluster standard is {HOST_MAX_RATIO:.0f} or fewer"
    return True, ""


def _c_batch_runs(s):
    b = _vm(s, BATCH)
    if not b:
        return False, f"{BATCH} was deleted — the nightly ETL job needs it"
    if b.get("power") != "poweredOn":
        return False, f"{BATCH} was powered off — the nightly ETL job must keep running (move or right-size it instead)"
    return _prod_intact(s, ("web-prod-01", "api-prod-01", "db-prod-01"))


# ── vm-network-disconnected ─────────────────────────────────────────────────

def _s_network(state: dict) -> None:
    web = _vm(state, "web-prod-01")
    web["power"] = "poweredOn"
    vm_net = next((n for n in state["networks"] if n["name"] == "VM Network"), state["networks"][0])
    nics = web.setdefault("nics", [{"id": "nic-0", "label": "Network adapter 1", "adapter_type": "VMXNET3"}])
    nics[0].update(connected=False, cable_connected=False, network_id=vm_net["id"], network_name=vm_net["name"])
    web["network_id"] = vm_net["id"]
    web["network_disconnected"] = True
    web["net_mbps"] = 0
    _event(state, "web-prod-01 stopped answering on 10.20.30.41 after the network change window", "critical", "web-prod-01")
    _alarm(state, "alm-vm-net", "Virtual machine network adapter is disconnected", "web-prod-01")


def _prod_net(s) -> dict:
    return next((n for n in s.get("networks", []) if n.get("name") == "Prod-VLAN-120"), {})


def _t_nic_connected(s):
    nics = _vm(s, "web-prod-01").get("nics") or [{}]
    return _yes(bool(nics[0].get("connected")) and not _vm(s, "web-prod-01").get("network_disconnected"),
                "the network adapter of web-prod-01 is not connected")


def _t_nic_vlan(s):
    web = _vm(s, "web-prod-01")
    nics = web.get("nics") or [{}]
    return _yes(nics[0].get("network_id") == _prod_net(s).get("id"),
                f"web-prod-01 sits on '{nics[0].get('network_name', '?')}', not on the production VLAN its IP belongs to")


def _t_traffic(s):
    return _yes(int(_vm(s, "web-prod-01").get("net_mbps") or 0) > 0, "no traffic is leaving web-prod-01 yet")


# ── datastore-almost-full ───────────────────────────────────────────────────

ORPHANS = (("old-build-agent-03", 220, "Decommissioned build agent — owner left, no tickets"),
           ("template-rhel7-old", 160, "RHEL 7 template, replaced by rhel8-template in 2025"))


def _s_datastore_full(state: dict) -> None:
    ds = _ds(state, "datastore-ssd-01")
    web = _vm(state, "web-prod-01")
    web["power"] = "poweredOn"
    for i, (name, gb, note) in enumerate(ORPHANS):
        vid = f"vm-orphan-{i}"
        state["vms"].append({
            "id": vid, "name": name, "host_id": web["host_id"], "datastore_id": ds["id"], "network_id": web["network_id"],
            "resource_pool_id": web.get("resource_pool_id"), "power": "poweredOff", "cpu": 2, "memory_mb": 4096,
            "disk_gb": gb, "guest_os": "Red Hat Enterprise Linux 7 (64-bit)", "guest_os_version": "RHEL 7.9", "ip": "—",
            "hostname": f"{name}.fixitlab.local", "tools": "notRunning", "tools_version": "11333",
            "hardware_version": "vmx-13", "annotation": note, "snapshots": [], "cpu_pct": 0, "mem_pct": 0,
            "disk_io_mbps": 0, "net_mbps": 0})
        ds.setdefault("vms", []).append(vid)
    ds["free_gb"] = 2.0
    _event(state, "Datastore datastore-ssd-01 is at 99.9% — new snapshots and thin disks will fail", "critical", "datastore-ssd-01")
    _alarm(state, "alm-ds-full", "Datastore usage on disk", "datastore-ssd-01")


def _t_ds_free(s):
    d = _ds(s, "datastore-ssd-01")
    need = d.get("capacity_gb", 0) * 0.15
    return _yes(d.get("free_gb", 0) >= need, f"datastore-ssd-01 has {d.get('free_gb', 0):.0f} GB free; the low-space alarm clears at {need:.0f} GB")


def _t_ds_not_critical(s):
    d = _ds(s, "datastore-ssd-01")
    need = d.get("capacity_gb", 0) * 0.05
    return _yes(d.get("free_gb", 0) >= need, f"datastore-ssd-01 has {d.get('free_gb', 0):.0f} GB free; below {need:.0f} GB new snapshots and thin disks fail")


def _c_prod_untouched(s):
    return _prod_intact(s)


# ── vm-tools-outdated ───────────────────────────────────────────────────────

def _s_tools(state: dict) -> None:
    for name in ("web-prod-01", "api-prod-01", "db-prod-01"):
        vm = _vm(state, name)
        vm.update(power="poweredOn", tools="old", tools_version="10246", vmware_tools_status="outOfDate")
    _event(state, "Quiesced backups are failing: VMware Tools is out of date on the production VMs", "warning", "Cluster-01")
    _alarm(state, "alm-tools", "VMware Tools out of date", "Cluster-01", "warning")


def _tools_task(name: str) -> Pred:
    return lambda s: _yes(_vm(s, name).get("tools") == "ok" and _vm(s, name).get("tools_version") == "12389",
                          f"{name} still runs an outdated VMware Tools")


def _c_no_power_cycle(s):
    return _prod_intact(s, ("web-prod-01", "api-prod-01", "db-prod-01"))


# ── vm-question-pending ─────────────────────────────────────────────────────

QUESTION = {"text": ("This virtual machine might have been moved or copied. To configure certain management and "
                     "networking features, VMware ESX needs to know which. If you don't know, answer \"I copied it\"."),
            "choices": ["I moved it", "I copied it"], "moved": "I moved it"}


def _s_question(state: dict) -> None:
    web = _vm(state, "web-prod-01")
    web.update(power="poweredOff", tools="notRunning", cpu_pct=0, mem_pct=0, question_pending=copy.deepcopy(QUESTION),
               annotation="Moved from esxi-old-03 by the storage team on 2026-10-20 — same VM, same IP, same MAC")
    state["physics"] = True
    _event(state, "web-prod-01 is stuck at 95% of power-on: it is waiting for an answer to a question", "warning", "web-prod-01")
    _alarm(state, "alm-vm-question", "Virtual machine is waiting for a question to be answered", "web-prod-01", "warning")


def _t_q_answered(s):
    return _yes(not _vm(s, "web-prod-01").get("question_pending"), "web-prod-01 is still waiting for an answer")


def _t_q_on(s):
    return _yes(_vm(s, "web-prod-01").get("power") == "poweredOn", "web-prod-01 is not powered on")


def _t_q_identity(s):
    vm = _vm(s, "web-prod-01")
    return _yes(vm.get("question_answer") == QUESTION["moved"] and not vm.get("identity_changed"),
                "the VM's identity is not preserved: it was moved, and the answer decides whether it keeps its UUID and MAC")


# ── registry ────────────────────────────────────────────────────────────────

LABS: dict[str, dict] = {
    "vmware-guest-powered-off": {
        "setup": _s_powered_off,
        "ticket": {"title": "web-prod-01 is powered off and will not start",
                   "objective": "The site is down. Find why web-prod-01 cannot run, fix the cause, bring the VM back and confirm the guest is healthy, without disturbing the other production VMs."},
        "tasks": [
            ("host", "The host web-prod-01 lives on can run virtual machines again", "Read why the power-on is rejected, then fix the host or place the VM on a host that can run it.", _t_host_usable),
            ("power", "web-prod-01 is powered on", "Power the VM on.", _t_web_on),
            ("tools", "VMware Tools reports the guest running", "Wait for the guest heartbeat on the VM summary.", _t_web_tools),
        ],
        "constraints": [_c_others_untouched],
    },
    "vm-snapshot-chain-long": {
        "setup": _s_snapshots,
        "ticket": {"title": "Deep snapshot chain is crushing web-prod-01",
                   "objective": "web-prod-01 carries six snapshots left behind by earlier changes; disk latency is high and the datastore is nearly full. Clean up safely without losing production data."},
        "tasks": [
            ("chain", "web-prod-01 has at most one snapshot", "Open Snapshot Manager and remove the stale snapshots (do not revert).", _t_chain_short),
            ("consolidate", "No disk consolidation is pending on web-prod-01", "Check the VM's alarms after the deletes and consolidate its disks if vCenter asks.", _t_no_orphans),
            ("space", "datastore-ssd-01 has at least 12% free", "Check the datastore's free space after the cleanup.", _t_ds_headroom),
        ],
        "constraints": [_c_not_reverted],
    },
    "vm-cpu-ready-high": {
        "setup": _s_cpu_ready,
        "ticket": {"title": "web-prod-01 is slow: CPU ready is high",
                   "objective": "Page loads on web-prod-01 are slow and vCenter shows high CPU ready. Find the contention, fix it without stopping the nightly ETL VM, and leave the cluster within its vCPU:pCPU standard."},
        "tasks": [
            ("ready", f"web-prod-01 CPU ready is {READY_OK_PCT:g}% or less", "Compare CPU ready with the vCPU load on the host.", _t_ready_ok),
            ("ratio", f"No host runs more than {HOST_MAX_RATIO:g} vCPU per physical core", "Check every host, not just the one that alarmed.", _t_hosts_ok),
        ],
        "constraints": [_c_batch_runs],
    },
    "vm-network-disconnected": {
        "setup": _s_network,
        "ticket": {"title": "web-prod-01 dropped off the network",
                   "objective": "web-prod-01 stopped answering on 10.20.30.41 after a network change window. Work out what changed on the VM's network adapter and restore service."},
        "tasks": [
            ("connected", "The network adapter of web-prod-01 is connected", "Open Edit Settings on the VM and read the adapter's state.", _t_nic_connected),
            ("vlan", "web-prod-01 is on the production VLAN again", "Compare the adapter's port group with its IP's VLAN.", _t_nic_vlan),
            ("traffic", "Traffic flows from web-prod-01", "Watch the VM's network throughput.", _t_traffic),
        ],
        "constraints": [_c_prod_untouched],
    },
    "datastore-almost-full": {
        "setup": _s_datastore_full,
        "ticket": {"title": "datastore-ssd-01 is 99.9% full",
                   "objective": "datastore-ssd-01 is almost full and backups are failing. Free space safely: production VMs must stay up, and nothing that is still in use may be deleted."},
        "tasks": [
            ("critical", "datastore-ssd-01 is out of the critical zone (at least 5% free)", "Find what consumes the space and whether it is still needed.", _t_ds_not_critical),
            ("space", "datastore-ssd-01 has at least 15% free", "Re-read the datastore after your change; the low-space alarm clears at 15%.", _t_ds_free),
        ],
        "constraints": [_c_prod_untouched],
    },
    "vm-tools-outdated": {
        "setup": _s_tools,
        "ticket": {"title": "Quiesced backups fail: VMware Tools is outdated",
                   "objective": "Three production VMs run an old VMware Tools and quiesced snapshots are failing. Upgrade the tools on each without taking the VMs down."},
        "tasks": [
            ("web", "web-prod-01 runs the current VMware Tools", "Upgrade tools on the VM while it is running.", _tools_task("web-prod-01")),
            ("api", "api-prod-01 runs the current VMware Tools", "Upgrade tools on the VM while it is running.", _tools_task("api-prod-01")),
            ("db", "db-prod-01 runs the current VMware Tools", "Upgrade tools on the VM while it is running.", _tools_task("db-prod-01")),
        ],
        "constraints": [_c_no_power_cycle],
    },
    "vm-question-pending": {
        "setup": _s_question,
        "ticket": {"title": "web-prod-01 is stuck waiting for an answer",
                   "objective": "web-prod-01 hangs at 95% of power-on with a question. Read the question and the VM's history, answer it correctly, and bring the VM up with its identity intact."},
        "tasks": [
            ("answer", "The pending question on web-prod-01 is answered", "Open the question on the VM summary.", _t_q_answered),
            ("identity", "web-prod-01 keeps its original UUID and MAC", "Check the VM's notes: was it moved or copied?", _t_q_identity),
            ("power", "web-prod-01 is powered on", "Finish the power-on.", _t_q_on),
        ],
        "constraints": [_c_others_untouched],
    },
}


# ── public API ──────────────────────────────────────────────────────────────

CROSS: dict[str, dict] = {}   # vSphere sides of cross-technology labs (apps.labs.crosstech)


def _get(slug: str | None) -> dict | None:
    key = (slug or "").lower()
    return LABS.get(key) or CROSS.get(key)


def has_lab(slug: str | None) -> bool:
    return _get(slug) is not None


def setup_lab(state: dict, slug: str) -> bool:
    lab = _get(slug)
    if not lab:
        return False
    lab["setup"](state)
    state["lab_ticket"] = lab["ticket"]
    return True


def task_results(state: dict, slug: str) -> list[dict] | None:
    lab = _get(slug)
    if lab is None:
        return None
    out = []
    for tid, outcome, do, pred in lab["tasks"]:
        try:
            done, detail = pred(state)
        except Exception as exc:  # a malformed inventory must fail the task, never crash the check
            done, detail = False, f"could not evaluate this task ({exc.__class__.__name__})"
        out.append({"id": tid, "text": outcome, "do": do, "done": bool(done), "detail": "" if done else detail})
    return out


def validate(state: dict, slug: str) -> tuple[bool, str] | None:
    """(passed, message) for a registered lab, or None when the slug is not registered. Fails closed."""
    lab = _get(slug)
    if lab is None:
        return None
    for check in lab["constraints"]:
        ok, why = check(state)
        if not ok:
            return False, why
    results = task_results(state, slug) or []
    left = [t for t in results if not t["done"]]
    if left:
        return False, left[0]["detail"] or left[0]["text"]
    return True, "All checks passed: " + "; ".join(t["text"] for t in results)


# ── family modules ──────────────────────────────────────────────────────────
# Each module registers its labs into LABS (and operations into vmware_ops) on import. Import at the bottom so the
# helpers above exist. A module that does not exist yet is skipped, so families can land independently.

import importlib  # noqa: E402

FAMILY_MODULES = ("vmware_labs_hosts", "vmware_labs_vcenter", "vmware_labs_storage", "vmware_labs_guest",
                  "vmware_labs_practice")
for _name in FAMILY_MODULES:
    try:
        importlib.import_module(f"{__package__}.{_name}")
    except ModuleNotFoundError as exc:  # only "this family is not written yet", never a bug inside a family module
        if exc.name != f"{__package__}.{_name}":
            raise
