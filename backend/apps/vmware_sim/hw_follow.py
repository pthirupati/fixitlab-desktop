"""How each technology of an environment shows the hardware faults recorded in ``hw_faults``.

The data center floor, vCenter and the Kubernetes cluster each call their function here when their state is read.
Every function does nothing, and returns False, for an environment with no recorded fault.
"""
from __future__ import annotations

import re
import time

from apps.labs.provisioner.simulation import company_env, hw_faults, hw_shell, sim_store
from apps.labs.provisioner.simulation.sim_graph import short_name

_CRITICAL = ("motherboard", "cpu")


# ── the data center floor ────────────────────────────────────────────────

def _units(server: dict, component: str) -> list[dict]:
    hardware = server.get("hardware") or {}
    key = {"fan": "fans", "gpu": "gpus", "nic": "nics", "disk": "storage", "dimm": "dimms", "power": "psus"}[component]
    return hardware.get(key) or []


def _set_part(server: dict, fault: dict, status: str) -> None:
    component = fault["component"]
    units = _units(server, component)
    if units:
        index = min(fault.get("gpu") or 0, len(units) - 1) if component == "gpu" else 0
        units[index]["status"] = status
    server["components"][component] = "failed" if status == "failed" or any(
        u.get("status") == "failed" for u in units) else "healthy"


def floor(session_id: str, state: dict) -> bool:
    """Mark the failed parts, sensors and BMC event log of the floor's servers, and clear what was repaired."""
    ledger = hw_faults.load(session_id)
    if ledger is None:
        return _lab_node_floor(session_id, state)
    applied = state.setdefault("hw_applied", {})
    faults = {f["id"]: f for f in hw_faults.active(session_id)}
    servers = {s.get("hostname"): s for s in state.get("servers") or []}
    before = (dict(applied), state.get("hardware_faults"))
    for fault_id, (host, component) in list(applied.items()):
        fault = faults.get(fault_id)
        if fault and not fault["replaced"]:
            continue
        server = servers.get(host)
        if server:
            _set_part(server, {"component": component, "gpu": next(
                (f.get("gpu") for f in ledger["faults"] if f["id"] == fault_id), 0)}, "healthy")
        del applied[fault_id]
    for fault in faults.values():
        server = servers.get(fault["host"])
        if not server:
            continue
        if fault["component"] and not fault["replaced"]:
            _set_part(server, fault, "failed")
            applied[fault["id"]] = [fault["host"], fault["component"]]
        if "gpu" in fault and fault["vendor"] == "amd":  # the cards of this machine are AMD ones
            hardware = server.get("hardware") or {}
            for part in [*(hardware.get("gpus") or []), *(hardware.get("pcie") or [])]:
                if str(part.get("model", "")).startswith("NVIDIA H100"):
                    part["model"] = "AMD Instinct MI300X"
        sensors = server.setdefault("bmc", {}).setdefault("sensors", {})
        if fault["kind"] == "gpu_overheat":
            sensors["gpu_c"] = fault["temp_c"]
        sel = server["bmc"].setdefault("sel", [])
        message = hw_faults.KINDS[fault["kind"]]["sel"]
        if not any(e.get("hw_fault") == fault["id"] for e in sel):
            sel.insert(0, {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(fault["raised_at"])),
                           "severity": fault["severity"], "message": message, "hw_fault": fault["id"]})
    for host, server in servers.items():
        if not any(f["host"] == host and f["kind"] == "gpu_overheat" for f in faults.values()):
            (server.get("bmc") or {}).get("sensors", {}).pop("gpu_c", None)
    powered = _floor_hypervisors(ledger, servers)
    state["hardware_faults"] = [
        {k: f.get(k) for k in ("id", "host", "kind", "title", "severity", "stage", "gpu", "temp_c", "vendor", "xid",
                              "component", "replaced", "reset", "next")}
        for f in faults.values()]
    return _lab_node_floor(session_id, state) or powered or before != (applied, state["hardware_faults"])


def _floor_hypervisors(ledger: dict, servers: dict) -> bool:
    """An ESXi host shut down or rebooted from vCenter or its own shell is that server on the floor."""
    off, boots = set(ledger.get("powered_off") or []), ledger.get("boots") or {}
    changed = False
    for name, server in servers.items():
        if not str(name).startswith("esxi-"):
            continue
        message = ""
        if name in off and server.get("power_state") == "on":
            server["ledger_off"], server["power_state"], message = True, "off", "System power off"
        elif name not in off and server.pop("ledger_off", False):
            server["power_state"], message = "on", "System power on"
        if boots.get(name, 0) > server.get("ledger_boots", 0):
            server["ledger_boots"] = boots[name]
            server["boots"] = server.get("boots", 0) + 1
            server["booted_at"], message = time.time(), message or "System boot"
        if message:
            server.setdefault("bmc", {})["power"] = server["power_state"]
            server["bmc"].setdefault("sel", []).insert(0, {
                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "severity": "info", "message": message})
            changed = True
    return changed


# ── the GPU server of a GPU lab ──────────────────────────────────────────
# Its own node model is what its shell and its single-node Kubernetes read (``gpu_stack``). The floor racks that server
# (``datacenter_engine._rack_cluster_hosts``), so a fault recorded for it reaches the node, and what the node reports,
# including a fault the lab planted, shows on the floor.

def _amd_cards(node: dict) -> list[dict]:
    return (node.get("fleet") or {}).get("gpus") or []


def lost_gpus(node: dict) -> list[int]:
    """The GPUs the node itself no longer reaches."""
    if node.get("fleet"):
        return [i for i, g in enumerate(_amd_cards(node)) if not g.get("present", True)]
    return [g["idx"] for g in node.get("gpus") or [] if g["off_bus"]]


def gpu_node(session_id: str, node: dict) -> bool:
    """Put the recorded hardware faults of this server into the node model, and take out the ones that were repaired."""
    from . import gpu_stack

    if hw_faults.load(session_id) is None:
        return False
    host = (node.get("host") or {}).get("name") or ""
    faults = hw_faults.active(session_id, host)
    lost = {f["gpu"] for f in faults if f.get("off_bus")}
    hot = {f["gpu"]: f["temp_c"] for f in faults if f["kind"] == "gpu_overheat" and not f["replaced"]}
    amd = bool(node.get("fleet"))
    changed = False
    for index, card in enumerate(_amd_cards(node) if amd else node.get("gpus") or []):
        if index in lost and "floor_failed" not in card:
            if not amd:
                gpu_stack.assign_devices(node)
            if amd:
                card["floor_failed"], card["present"] = card.get("present", True), False
            else:  # sticky: a warm reboot does not bring a failed card back
                card["floor_failed"] = [card["off_bus"], card.get("sticky_off_bus", False)]
                card["off_bus"] = card["sticky_off_bus"] = True
            changed = True
        elif index in lost:
            if not amd and not card["off_bus"]:  # a power cycle re-enumerated it, but the part is still bad
                card["off_bus"] = changed = True
        elif "floor_failed" in card:
            if amd:
                card["present"] = card.pop("floor_failed")
            else:
                card["off_bus"], card["sticky_off_bus"] = card.pop("floor_failed")
            changed = True
        temp = hot.get(index)
        if temp != card.get("floor_temp"):
            if temp is None:
                card.pop("floor_temp", None)
            else:
                card["floor_temp"] = temp
            if amd:
                card["hot"] = temp is not None and temp >= hw_faults.THROTTLE_C
            changed = True
    if changed and not amd and node.get("k8s", {}).get("pods"):
        gpu_stack.follow_lost_cards(node)
    logged = node.setdefault("floor_logged", [])
    for line in hw_shell.kernel_lines(session_id, host):
        key = re.sub(r"^\[[^\]]*\] |\d+ C\b", "", line)
        if key not in logged:
            logged.append(key)
            node.setdefault("kernlog", []).append(line)
            changed = True
    for fault in faults:
        if fault["id"] not in logged:
            logged.append(fault["id"])
            rows = node.setdefault("sel", [])
            stamp = time.strftime("%m/%d/%Y | %H:%M:%S", time.gmtime(fault["raised_at"]))
            rows.append(f"{len(rows) + 1} | {stamp} | {hw_faults.KINDS[fault['kind']]['sel']} | Asserted")
            changed = True
    return changed


def _lab_node_floor(session_id: str, state: dict) -> bool:
    """The floor server of a GPU lab shows what the lab's node reports."""
    server = next((s for s in state.get("servers") or [] if s.get("lab_node")), None)
    entry = sim_store.load(str(session_id), "gpu") if server else None
    if not entry:
        return False
    node = entry["state"]
    if gpu_node(session_id, node):
        sim_store.save(str(session_id), "gpu", entry)
    from . import gpu_model

    want = "off" if node.get("powered_off") else "on"
    switched = server.get("power_state") != want
    if switched:  # switched from the server's own shell
        server["power_state"] = server.setdefault("bmc", {})["power"] = want
        server["bmc"].setdefault("sel", []).insert(0, {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                                       "severity": "info", "message": f"System power {want}"})
    lost = lost_gpus(node)
    temps = [c.get("floor_temp") or (104 if c.get("hot") else 48) for i, c in enumerate(_amd_cards(node)) if i not in lost] \
        if node.get("fleet") else [gpu_model.view(node, g)["temp"] for g in node["gpus"] if not g["off_bus"]]
    units = _units(server, "gpu")
    before = ([u.get("status") for u in units], server["components"].get("gpu"), server.get("bmc", {}).get("sensors", {}).get("gpu_c"))
    for index, unit in enumerate(units):
        unit["status"] = "failed" if index in lost else "healthy"
    server["components"]["gpu"] = "failed" if lost else "healthy"
    sensors = server.setdefault("bmc", {}).setdefault("sensors", {})
    if temps:
        sensors["gpu_c"] = max(temps)
    sel = server["bmc"].setdefault("sel", [])
    for index in lost:
        message = f"Slot GPU{index}: PCI bus error, device not responding"
        if not any(e.get("message") == message for e in sel):
            sel.insert(0, {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "severity": "critical", "message": message})
    return switched or before != ([u.get("status") for u in units], server["components"]["gpu"], sensors.get("gpu_c"))


def after_power(session_id: str, server: dict, cycled: bool) -> None:
    """A floor server was powered or cycled from its BMC."""
    host = server.get("hostname") or ""
    hw_faults.set_power(session_id, host, server.get("power_state") == "on")
    server.pop("ledger_off", None)  # the floor itself switched it
    if cycled and hw_faults.load(session_id) is not None:
        # A server with a failed redundant or add-in part still boots; only its board or CPUs keep it off.
        if not any(server["components"].get(c) == "failed" for c in _CRITICAL):
            server["power_state"] = "on"
            server.setdefault("bmc", {})["power"] = "on"
            hw_faults.set_power(session_id, host, True)
            hw_faults.reset_done(session_id, host)
    if cycled and server.get("power_state") == "on":
        hw_faults.note_boot(session_id, host)
        server["ledger_boots"] = hw_faults.boots(session_id).get(hw_faults.host_of(host), 0)
        server["booted_at"] = time.time()


# ── vCenter ──────────────────────────────────────────────────────────────

def vcenter(session_id: str, state: dict) -> bool:
    """Hardware alarms on the ESXi hosts, and what a host that lost power does to its VMs (vSphere HA)."""
    ledger = hw_faults.load(session_id)
    if ledger is None:
        return False
    changed = False
    off = set(ledger.get("powered_off") or [])
    events = state.setdefault("events", [])
    alarms = state.setdefault("alarms", [])
    hosts = state.get("hosts") or []
    for host in hosts:
        name = short_name(host.get("name"))
        titles = [f"{f['title']} ({f['stage']})" for f in hw_faults.active(session_id, name)]
        if titles != (host.get("hardware_faults") or []):
            changed = True
            host["hardware_faults"] = titles
            alarms[:] = [a for a in alarms if a.get("id") != f"hw-{name}"]
            if titles:
                alarms.append({"id": f"hw-{name}", "name": "Host hardware sensor status: " + "; ".join(titles),
                               "entity": host.get("name"), "severity": "warning", "status": "active"})
                events.append(_vc_event(f"Hardware sensor alert on {host.get('name')}: {'; '.join(titles)}", "warning",
                                        host.get("name")))
        if titles and host.get("maintenance"):
            if not host.get("hw_was_maintenance"):
                host["hw_was_maintenance"] = changed = True
        boots = (ledger.get("boots") or {}).get(name, 0)
        if boots > host.get("ledger_boots", 0):
            host["ledger_boots"] = boots
            host["boots"] = host.get("boots", 0) + 1
            host["booted_at"], host["uptime_seconds"] = time.time(), 0
            events.append(_vc_event(f"Host {host.get('name')} restarted", "warning", host.get("name")))
            if name not in off:
                _fail_over(state, host, off | {name}, events, restart=True)
            changed = True
        if name in off and host.get("status") == "connected":
            host.update(status="notResponding", connection_state="notResponding", hw_down=True)
            events.append(_vc_event(f"Host {host.get('name')} is not responding (lost power)", "error", host.get("name")))
            _fail_over(state, host, off, events)
            changed = True
        elif name not in off and host.pop("hw_down", False):
            host.update(status="connected", connection_state="connected")
            events.append(_vc_event(f"Host {host.get('name')} reconnected", "info", host.get("name")))
            changed = True
    return changed


def _vc_event(message: str, severity: str, entity: str) -> dict:
    from .engine import _event

    return _event(message, severity, entity or "")


def _fail_over(state: dict, lost: dict, off: set, events: list, restart: bool = False) -> None:
    """The VMs of a host that stopped: HA restarts them on another host. Without one they stay down, except after a
    reboot (``restart``), where they start again with their host."""
    target = next((h for h in state.get("hosts") or [] if h["id"] != lost["id"] and h.get("status") == "connected"
                   and not h.get("maintenance") and short_name(h.get("name")) not in off), None)
    for vm in state.get("vms") or []:
        if vm.get("host_id") != lost["id"] or vm.get("power") != "poweredOn":
            continue
        if state.get("cluster_ha", True) and target:
            vm["host_id"] = target["id"]
            vm["boots"] = (vm.get("boots") or 0) + 1
            if vm["id"] in (lost.get("vms") or []):
                lost["vms"].remove(vm["id"])
                target.setdefault("vms", []).append(vm["id"])
            events.append(_vc_event(f"vSphere HA restarted {vm['name']} on {target.get('name')}", "warning", vm["name"]))
        elif restart:
            vm["boots"] = (vm.get("boots") or 0) + 1
            events.append(_vc_event(f"{vm['name']} restarted with its host", "warning", vm["name"]))
        else:
            vm.update(power="poweredOff", tools="notRunning", cpu_pct=0, mem_pct=0)
            events.append(_vc_event(f"{vm['name']} is down: its host lost power and HA could not restart it", "error",
                                    vm["name"]))


# ── Kubernetes ───────────────────────────────────────────────────────────

def cluster(session_id: str, state: dict) -> bool:
    """A GpuHealthy condition, a warning event and fewer GPUs on the node that runs on a faulted server."""
    ledger = hw_faults.load(session_id)
    if ledger is None or "objs" not in state:
        return False
    from . import k8s_api, k8s_ctl, k8s_hostboot, k8s_world
    from . import k8s_model as M

    changed = False
    for node in M.listing(state, "Node"):
        gpu = (node.get("_host") or {}).get("gpu")
        host = company_env.PLACEMENT.get(short_name(M.name_of(node)))
        if not host:
            continue
        everything = hw_faults.active(session_id, host)
        changed = _server_condition(state, node, [f for f in everything if not (gpu and "gpu" in f)]) or changed
        if not gpu:
            continue
        faults = [f for f in everything if "gpu" in f]
        conditions = node.setdefault("status", {}).setdefault("conditions", [])
        have = next((c for c in conditions if c.get("type") == "GpuHealthy"), None)
        if faults:
            message = "; ".join(f"{f['title']} ({f['stage']})" + (f" GPU {f['gpu']}" if "gpu" in f else "")
                                for f in faults)
            if not have or have.get("message") != message:
                if not have:
                    have = {"type": "GpuHealthy"}
                    conditions.append(have)
                have.update(status="False", reason="HardwareFault", message=message)
                k8s_api.record_event(state, node, "Warning", "GpuHardwareFault", message, source="node-problem-detector")
                changed = True
        elif have and have.get("status") != "True":
            have.update(status="True", reason="HardwareHealthy", message="")
            changed = True
        cards = gpu["record"]["gpus"]
        lost = {f["gpu"] for f in faults if f.get("off_bus")}
        key, bad = ("off_bus", True) if gpu["vendor"] == "nvidia" else ("present", False)
        for index, card in enumerate(cards):
            if index in lost and "floor_failed" not in card:
                card["floor_failed"] = card.get(key, not bad)
                card[key] = bad
                k8s_hostboot.crash_pods_holding(state, M.name_of(node), index)
                changed = True
            elif index not in lost and "floor_failed" in card:
                card[key] = card.pop("floor_failed")
                k8s_hostboot.recover_pods_holding(state, M.name_of(node), index)
                changed = True
    if changed:
        k8s_api.tick(state)
        k8s_ctl.reconcile(state)
        k8s_world.project(state)
    return changed


def _server_condition(state: dict, node: dict, faults: list[dict]) -> bool:
    """A part of the node's server other than a GPU: a HardwareHealthy condition, as node-problem-detector adds one. A
    failed network adapter or cable also takes the node off the network; other parts are redundant or leave it running."""
    from . import k8s_api

    conditions = node.setdefault("status", {}).setdefault("conditions", [])
    have = next((c for c in conditions if c.get("type") == "HardwareHealthy"), None)
    host = node.setdefault("_host", {"units": {"kubelet": {"active": True}, "containerd": {"active": True}}})
    cut = any(f["component"] == "nic" and not f["replaced"] for f in faults)
    changed = bool(host.get("link_down")) != cut
    if cut:
        host["link_down"] = True
    else:
        host.pop("link_down", None)
    message = "; ".join(f"{f['title']} ({f['stage']})" for f in faults)
    if faults and (not have or have.get("message") != message):
        if not have:
            have = {"type": "HardwareHealthy"}
            conditions.append(have)
        have.update(status="False", reason="HardwareFault", message=message)
        k8s_api.record_event(state, node, "Warning", "HardwareFault", message, source="node-problem-detector")
        return True
    if not faults and have and have.get("status") != "True":
        have.update(status="True", reason="HardwareHealthy", message="")
        return True
    return changed


def node_command(state: dict, node_name: str, cmd: list[str]) -> tuple[str, int] | None:
    """A hardware command over ssh (or a node debug pod) on a cluster node whose server has a fault record."""
    session_id = state.get("seed")
    host = company_env.PLACEMENT.get(short_name(node_name))
    if not host or hw_faults.load(session_id) is None:
        return None
    return hw_shell.run(session_id, host, cmd)


# ── consoles that list what is wrong ─────────────────────────────────────

def alert_rules(session_id: str) -> list[dict]:
    """Firing hardware alerts, as rows of Prometheus' alerting rules."""
    out = []
    for f in hw_faults.active(session_id):
        name = {"gpu_overheat": "GpuTemperatureHigh", "gpu_missing": "GpuMissing", "gpu_ecc": "GpuUncorrectableEcc",
                "gpu_xid": "GpuXidError", "fan": "FanFailed", "psu": "PowerSupplyFailed", "dimm": "MemoryErrors",
                "disk": "DiskFailed", "nic": "NicFailed", "link": "NetworkLinkDown"}[f["kind"]]
        labels = {"severity": f["severity"], "instance": f"{f['host']}:9100", "host": f["host"],
                  **({"gpu": str(f["gpu"])} if "gpu" in f else {})}
        out.append({"group": "hardware", "name": name, "expr": f'hw_fault{{host="{f["host"]}",id="{f["id"]}"}} == 1',
                    "for": "0s", "labels": labels, "state": "firing", "health": "ok", "active_since": f["raised_at"],
                    "annotations": {"summary": f"{f['title']} on {f['host']} ({f['stage']})", "description": f["next"]}})
    return out
