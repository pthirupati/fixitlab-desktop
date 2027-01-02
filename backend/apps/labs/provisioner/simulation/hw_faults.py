"""Hardware faults of the physical machines of one environment: one record that every technology reads.

A physical machine is the floor's server (``gpu-node-01``, ``esxi-01``). The Kubernetes node, the ESXi host, the CMDB
record and the monitoring target on it are the same hardware, so a fault is kept once, here, and each of them asks.

A fault changes over time (a GPU without airflow heats up, throttles, then drops off the bus) and is cleared only by
the real repair: the workload moved off, an approved change, the part replaced and, for most parts, a reset.

Nothing here exists until a fault is raised or a hardware lab is opened (``ensure_seed``), so a session without one
behaves exactly as it did: a fault of one lab never reaches another lab.
"""
from __future__ import annotations

import time

from . import company_env, event_bus, sim_store
from .sim_graph import short_name

ENGINE = "hwfault"
GPUS_PER_NODE = 8
SLOW_C, THROTTLE_C, SHUTDOWN_C = 80, 85, 92
NORMAL_C, MAX_C = 41, 96
HEAT_PER_SECOND = 0.15
START_C = 70

# kind -> what failed on the floor server, what the repair needs and what the system logs.
KINDS = {
    "gpu_overheat": {"title": "GPU overheating", "component": "fan", "replace": True, "reset": True, "gpu": True,
                     "severity": "critical", "sel": "Fan: FAN4 lower critical going low (0 RPM)"},
    "gpu_missing": {"title": "GPU fallen off the bus", "component": "gpu", "replace": True, "reset": True, "gpu": True,
                    "severity": "critical", "xid": 79, "sel": "Slot GPU: PCI bus error, device not responding"},
    "gpu_ecc": {"title": "GPU uncorrectable ECC error", "component": "gpu", "replace": True, "reset": True, "gpu": True,
                "severity": "critical", "xid": 48, "sel": "Memory: GPU uncorrectable ECC"},
    "gpu_xid": {"title": "GPU Xid error", "component": "", "replace": False, "reset": True, "gpu": True,
                "severity": "warning", "xid": 63, "sel": "GPU row remap pending"},
    "fan": {"title": "Fan failure", "component": "fan", "replace": True, "reset": False, "severity": "warning",
            "sel": "Fan: FAN4 lower critical going low (0 RPM)"},
    "psu": {"title": "Power supply failure", "component": "power", "replace": True, "reset": False, "severity": "warning",
            "sel": "Power Supply: PSU1 input lost, redundancy lost"},
    "dimm": {"title": "DIMM errors", "component": "dimm", "replace": True, "reset": True, "severity": "critical",
             "sel": "Memory: DIMM_A1 uncorrectable ECC"},
    "disk": {"title": "Disk failure", "component": "disk", "replace": True, "reset": False, "severity": "warning",
             "sel": "Drive Slot: Bay 0 drive fault"},
    "nic": {"title": "Network adapter failure", "component": "nic", "replace": True, "reset": False,
            "severity": "critical", "sel": "NIC1: link down, adapter fault"},
    "link": {"title": "Network cable or link failure", "component": "nic", "replace": True, "reset": False,
             "severity": "critical", "sel": "NIC1: link down (no carrier)"},
}

# Lab slug -> (vendor by host, faults). Each fault is (host, kind, gpu index, seconds it has been going on).
SEEDS: dict[str, dict] = {
    "xt-hw-gpu-xid79-node": {"vendor": "nvidia", "faults": [("gpu-node-01", "gpu_missing", 3, 900)]},
    "xt-hw-amd-gpu-overheat": {"vendor": "amd", "faults": [("gpu-node-01", "gpu_overheat", 2, 100)]},
    "xt-hw-esxi-dimm": {"vendor": "", "faults": [("esxi-01", "dimm", None, 1800)]},
}

# Cluster node names that are not in company_env.PLACEMENT but run on a floor server.


def now() -> float:
    return time.time()


def _blank() -> dict:
    return {"state": {"faults": [], "seq": 0, "vendors": {}, "powered_off": []}}


def load(env_id) -> dict | None:
    """The ledger of this environment, or None when nothing was ever raised in it."""
    if not env_id:
        return None
    entry = sim_store.load(str(env_id), ENGINE)
    return entry["state"] if entry else None


def _save(env_id, state: dict) -> None:
    sim_store.save(str(env_id), ENGINE, {"state": state})


def host_of(ref: str) -> str:
    """The floor server a name stands for: the server itself, or the one a cluster node or a FQDN is."""
    name = short_name(str(ref or "")).lower()
    return company_env.PLACEMENT.get(name, name)


def ensure_seed(env_id, slug: str) -> None:
    """Plant the faults of a hardware lab, once. Whichever console of the lab is opened first does it."""
    seed = SEEDS.get(str(slug or "").lower())
    if not seed or not env_id:
        return
    with sim_store.lock(env_id):
        if load(env_id) is not None:
            return
        state = _blank()["state"]
        for host, kind, gpu, age in seed["faults"]:
            _append(state, host, kind, gpu, seed["vendor"], now() - age, "lab")
        _save(env_id, state)
    from apps.itsm import hardware_incidents

    for fault in state["faults"]:  # a hardware lab starts with its incident already on the queue
        hardware_incidents.open_for(env_id, fault["host"], fault)


def _append(state: dict, host: str, kind: str, gpu, vendor: str, raised_at: float, source: str) -> dict:
    state["seq"] += 1
    fault = {"id": f"HW-{state['seq']:03d}", "host": host, "kind": kind, "raised_at": raised_at, "source": source,
             "replaced": False, "reset": False, "cleared_at": None, "dropped": False}
    if KINDS[kind].get("gpu"):
        fault["gpu"] = int(gpu or 0)
    if vendor:
        state["vendors"][host] = vendor
    state["faults"].append(fault)
    return fault


def raise_fault(env_id, host: str, kind: str, *, gpu=None, vendor: str = "", source: str = "console") -> tuple[bool, str, dict | None]:
    if kind not in KINDS:
        return False, f"unknown hardware fault: {kind} (one of {', '.join(sorted(KINDS))})", None
    if gpu not in (None, ""):
        try:
            gpu = int(gpu)
        except (TypeError, ValueError):
            return False, "gpu must be a number", None
        if not 0 <= gpu < GPUS_PER_NODE:
            return False, f"gpu must be 0-{GPUS_PER_NODE - 1}", None
    else:
        gpu = 0
    if vendor and vendor not in ("nvidia", "amd"):
        return False, "vendor must be nvidia or amd", None
    host = host_of(host)
    with sim_store.lock(env_id):
        state = load(env_id) or _blank()["state"]
        if any(f["host"] == host and f["kind"] == kind and f.get("gpu") == (gpu if KINDS[kind].get("gpu") else None)
               and not f["cleared_at"] for f in state["faults"]):
            return False, f"{host} already has an open {KINDS[kind]['title'].lower()} fault", None
        fault = _append(state, host, kind, gpu, vendor or state["vendors"].get(host, ""), now(), source)
        _save(env_id, state)
    event_bus.emit(env_id, host, "degraded", source=ENGINE, kind="hardware",
                   reason=f"{KINDS[kind]['title']} on {host}: {KINDS[kind]['sel']}")
    return True, f"{fault['id']}: {KINDS[kind]['title']} on {host}", fault


def active(env_id, host: str = "") -> list[dict]:
    """Open faults (of one machine), each with what it reads like right now."""
    state = load(env_id)
    if not state:
        return []
    wanted = host_of(host) if host else ""
    return [describe(state, f) for f in state["faults"]
            if not f["cleared_at"] and (not wanted or f["host"] == wanted)]


def vendor_of(env_id, host: str) -> str:
    return ((load(env_id) or {}).get("vendors") or {}).get(host_of(host), "") or "nvidia"


def temperature(fault: dict, at: float | None = None) -> int:
    """The hottest sensor the fault affects. It climbs while the fan is dead and falls once it is replaced."""
    if fault["kind"] != "gpu_overheat" or fault["replaced"]:
        return NORMAL_C
    return int(min(MAX_C, START_C + max(0.0, (at or now()) - fault["raised_at"]) * HEAT_PER_SECOND))


def describe(state: dict, fault: dict) -> dict:
    spec = KINDS[fault["kind"]]
    out = {**fault, "title": spec["title"], "severity": spec["severity"], "component": spec["component"],
           "vendor": (state.get("vendors") or {}).get(fault["host"]) or "nvidia", "xid": spec.get("xid")}
    stage = "failed"
    if fault["kind"] == "gpu_overheat":
        temp = temperature(fault)
        out["temp_c"] = temp
        off = fault["dropped"] or (not fault["replaced"] and temp >= SHUTDOWN_C)
        stage = ("off the bus" if off else "awaiting reset" if fault["replaced"] else
                 "throttling" if temp >= THROTTLE_C else "warming" if temp >= SLOW_C else "rising")
        out["throttled"] = not fault["replaced"] and temp >= THROTTLE_C
        out["off_bus"] = off
        if off:
            out["xid"] = 79
    else:
        out["off_bus"] = fault["kind"] == "gpu_missing" and not (fault["replaced"] and fault["reset"])
        if fault["replaced"]:
            stage = "awaiting reset"
    out["stage"] = stage
    out["next"] = _next_step(fault, spec)
    return out


def _next_step(fault: dict, spec: dict) -> str:
    if spec["replace"] and not fault["replaced"]:
        return f"drain or evacuate the machine, raise an approved change, replace the {spec['component']}"
    return "reset the GPU or power cycle the machine" if spec["reset"] and not fault["reset"] else "return to service"


# ── repair ───────────────────────────────────────────────────────────────

def _state_of(env_id, engine: str) -> dict:
    sim_store._load_engines()
    return (sim_store.load(str(env_id), engine) or {}).get("state") or {}


def in_service(env_id, host: str) -> str:
    """Why the machine is still carrying work, or "" when it is drained: the cluster node on it cordoned and empty,
    the ESXi host in maintenance mode with no powered-on VM."""
    host = host_of(host)
    node = _state_of(env_id, "gpu")  # the GPU server of a GPU lab, with its own single-node cluster
    if (node.get("host") or {}).get("name") == host and "k8s" in node:
        row = node["k8s"]["nodes"].get(host) or {}
        busy = [p for p in node["k8s"]["pods"] if p.get("phase") == "Running" and not p.get("daemonset") and p.get("ns") != "kube-system"]
        if row and (not row.get("unschedulable") or busy):
            return f"Kubernetes node {host} on this server is not drained (kubectl drain {host} --ignore-daemonsets)"
    cluster = _state_of(env_id, "kubernetes")
    if "objs" in cluster:
        from apps.vmware_sim import k8s_ctl as C
        from apps.vmware_sim import k8s_model as M

        for node in M.listing(cluster, "Node"):
            name = M.name_of(node)
            if not (node.get("_host") or {}).get("gpu") or company_env.PLACEMENT.get(name) != host:
                continue
            busy = [p for p in M.objs(cluster, "Pod").values()
                    if p["spec"].get("nodeName") == name and (C.owner_ref(p) or {}).get("kind") != "DaemonSet"
                    and (p.get("status") or {}).get("phase") not in ("Succeeded", "Failed")]
            if not node["spec"].get("unschedulable") or busy:
                return f"Kubernetes node {name} on this server is not drained (kubectl drain {name} --ignore-daemonsets)"
    vcenter = _state_of(env_id, "vmware")
    for esxi in vcenter.get("hosts") or []:
        if short_name(esxi.get("name")) != host or esxi.get("status") != "connected":
            continue
        running = [v["name"] for v in vcenter.get("vms") or [] if v.get("host_id") == esxi["id"] and v.get("power") == "poweredOn"]
        if running:
            return f"virtual machines still run on {esxi['name']}: {', '.join(running)} (vMotion them)"
        if not esxi.get("maintenance"):
            return f"{esxi['name']} is not in maintenance mode"
    return ""


def approved_change(floor: dict, host: str) -> dict | None:
    """The change of the floor's change calendar that covers work on this machine and is being implemented."""
    changes = ((floor or {}).get("change_calendar") or {}).get("changes") or []
    return next((c for c in changes if c.get("status") == "implementing"
                 and host in f"{c.get('title', '')} {c.get('impact', '')}".lower()), None)


def repair_refusal(env_id, host: str, component: str, floor: dict) -> str:
    """Why the part must not be touched yet, or "". Machines without a recorded fault are not restricted."""
    host = host_of(host)
    if not any(f["component"] == component for f in active(env_id, host)):
        return ""
    busy = in_service(env_id, host)
    if busy:
        return f"Not safe to replace the {component} yet: {busy}."
    if not approved_change(floor, host):
        return (f"Change control: no approved change for {host}. In the change calendar create a change that names "
                f"{host}, submit it to CAB, get it approved and start implementation.")
    return ""


def part_replaced(env_id, host: str, component: str) -> list[str]:
    return _progress(env_id, host, lambda f: KINDS[f["kind"]]["component"] == component and not f["replaced"], "replaced")


def reset_done(env_id, host: str, gpu: int | None = None) -> list[str]:
    """A GPU reset (one GPU) or a reboot of the machine (``gpu`` None). Only counts once the part was replaced."""
    def wanted(f):
        spec = KINDS[f["kind"]]
        return (spec["reset"] and not f["reset"] and (f["replaced"] or not spec["replace"])
                and (gpu is None or f.get("gpu") == gpu))

    return _progress(env_id, host, wanted, "reset")


def _progress(env_id, host: str, wanted, flag: str) -> list[str]:
    host = host_of(host)
    done = []
    with sim_store.lock(env_id):
        state = load(env_id)
        if not state:
            return done
        for fault in state["faults"]:
            if fault["host"] != host or fault["cleared_at"] or not wanted(fault):
                continue
            if fault["kind"] == "gpu_overheat" and flag == "replaced":
                fault["dropped"] = temperature(fault) >= SHUTDOWN_C
            fault[flag] = True
            spec = KINDS[fault["kind"]]
            if (fault["replaced"] or not spec["replace"]) and (fault["reset"] or not spec["reset"]):
                fault["cleared_at"] = now()
            done.append(fault["id"])
        if done:
            _save(env_id, state)
    if done and not any(f["host"] == host and not f["cleared_at"] for f in state["faults"]):
        event_bus.emit(env_id, host, "up", source=ENGINE)
    return done


def set_power(env_id, host: str, on: bool) -> None:
    """A floor server was switched on or off. Recorded only for hypervisors, whose VMs it takes with it."""
    host = host_of(host)
    if not host.startswith("esxi-"):
        return
    with sim_store.lock(env_id):
        state = load(env_id)
        if state is None:
            if on:
                return
            state = _blank()["state"]
        off = set(state.get("powered_off") or [])
        new = off - {host} if on else off | {host}
        if new != off:
            state["powered_off"] = sorted(new)
            _save(env_id, state)


def note_boot(env_id, host: str) -> None:
    """A hypervisor was rebooted (vCenter, its shell or its BMC): vCenter and the floor each show the new boot once."""
    host = host_of(host)
    if not host.startswith("esxi-"):
        return
    with sim_store.lock(env_id):
        state = load(env_id) or _blank()["state"]
        boots = state.setdefault("boots", {})
        boots[host] = boots.get(host, 0) + 1
        _save(env_id, state)


def boots(env_id) -> dict[str, int]:
    return dict((load(env_id) or {}).get("boots") or {})


def powered_off(env_id) -> list[str]:
    return list((load(env_id) or {}).get("powered_off") or [])


# ── the shared resource index ────────────────────────────────────────────

def _resources(entry: dict) -> list[dict]:
    state = entry.get("state") or {}
    out = {}
    for fault in state.get("faults") or []:
        if fault["cleared_at"]:
            continue
        row = out.setdefault(fault["host"], sim_store.resource(ENGINE, "server", fault["host"], "degraded",
                                                              attrs={"hardware": ""}))
        row["attrs"]["hardware"] = ", ".join(filter(None, [row["attrs"]["hardware"], KINDS[fault["kind"]]["title"]]))
    return list(out.values())


sim_store.register(ENGINE, prefix=ENGINE, resources=_resources)
