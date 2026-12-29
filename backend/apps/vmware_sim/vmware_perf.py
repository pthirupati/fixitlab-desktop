"""Performance graphs of the vCenter console, derived from the load on the inventory.

A powered-on VM's demand is what the inventory records for it (cpu, memory, disk and network use). A host shows its own
background load plus what its powered-on VMs ask of its cores and memory, so powering off, migrating or resizing a VM
moves the host's graph. When a host is asked for more CPU than it has, its VMs get proportionally less.

Samples are taken every 20 seconds (vSphere's real-time interval) and kept with the object, so a change shows as a step
in its history. A small repeatable variation stands for the workload changing over time. Nothing here changes the values
labs are graded on: only the sample history and the calibration of each host's background load are stored.
"""
from __future__ import annotations

import math
import time
import zlib

INTERVAL_S = 20
SAMPLES = 20
HOST_METRICS = ("cpu", "mem", "net")
VM_METRICS = ("cpu", "mem", "disk", "net")
FIELDS = {"cpu": "cpu_pct", "mem": "mem_pct", "disk": "disk_io_mbps", "net": "net_mbps"}
HOST_FIELDS = {"cpu": "cpu_pct", "mem": "mem_pct", "net": "network_mbps"}
SWING = {"cpu": 0.05, "mem": 0.015, "disk": 0.12, "net": 0.12}


def _cores(host: dict) -> int:
    return max(1, int(host.get("cpu_sockets") or 1) * int(host.get("cpu_cores_per_socket") or 8))


def _link_down(vm: dict) -> bool:
    nics = vm.get("nics") or []
    return bool(vm.get("network_disconnected")) or (bool(nics) and not any(n.get("connected", True) for n in nics))


def _vm_demand(vm: dict) -> dict:
    if vm.get("power") != "poweredOn":
        return dict.fromkeys(VM_METRICS, 0.0)
    out = {m: float(vm.get(FIELDS[m]) or 0) for m in VM_METRICS}
    if _link_down(vm):
        out["net"] = 0.0
    return out


def _contributions(state: dict, host: dict) -> dict:
    """What the powered-on VMs of this host add to it: percent of its cores and memory, and network traffic."""
    total = dict.fromkeys(HOST_METRICS, 0.0)
    for vm in state.get("vms", []):
        if vm.get("host_id") != host.get("id") or vm.get("power") != "poweredOn":
            continue
        demand = _vm_demand(vm)
        total["cpu"] += demand["cpu"] * int(vm.get("cpu") or 1) / _cores(host)
        total["mem"] += demand["mem"] * (float(vm.get("memory_mb") or 0) / 1024) / max(1.0, float(host.get("memory_gb") or 1))
        total["net"] += demand["net"]
    return total


def calibrate(state: dict) -> bool:
    """Split each host's recorded load into background and VM share. Done when the world is new, and again for a
    value something else has since written (a lab fault, a DRS run)."""
    changed = False
    for host in state.get("hosts", []):
        load = host.setdefault("_load", {})
        share = None
        for metric in HOST_METRICS:
            recorded = float(host.get(HOST_FIELDS[metric]) or 0)
            if load.get(f"set_{metric}") == recorded:
                continue
            share = share or _contributions(state, host)
            load[f"set_{metric}"] = recorded
            load[f"base_{metric}"] = max(2.0 if recorded else 0.0, recorded - share[metric])
            changed = True
    return changed


def _wobble(value: float, metric: str, key: str, bucket: int) -> int:
    phase = (zlib.crc32(f"{key}:{metric}".encode()) % 628) / 100
    swing = SWING[metric] * (math.sin(bucket * 0.7 + phase) + math.sin(bucket * 0.23 + phase * 2)) / 2
    shown = int(round(value * (1 + swing)))
    if value > 0:
        shown = max(1, shown)
    return min(100, shown) if metric in ("cpu", "mem") else shown


def _record(obj: dict, key: str, metrics: tuple, levels: dict, bucket: int, steady: bool) -> bool:
    """Bring this object's history up to the current interval. Returns True when it changed."""
    history = obj.get("perf_history") or {}
    before = history.get("bucket")
    old = history.get("level") or levels
    if before == bucket and old == levels:
        return False
    for metric in metrics:
        value = (lambda b, level: int(round(level))) if steady else (lambda b, level, m=metric: _wobble(level, m, key, b))
        samples = list(history.get(metric) or [])
        if before is None or not samples:
            samples = [value(b, levels[metric]) for b in range(bucket - SAMPLES + 1, bucket)]
        elif before == bucket:
            samples = samples[:-1]
        else:  # intervals nobody looked at ran under the old load
            samples += [value(b, old[metric]) for b in range(max(before + 1, bucket - SAMPLES + 1), bucket)]
        history[metric] = (samples + [value(bucket, levels[metric])])[-SAMPLES:]
    history.update(bucket=bucket, level=levels, interval_s=INTERVAL_S)
    obj["perf_history"] = history
    return True


def derive(state: dict, view: dict, now: float | None = None) -> bool:
    """Put the derived load on `view` (the copy being shown) and record samples in `state` (what is stored).
    Returns True when `state` changed and should be saved."""
    bucket = int((time.time() if now is None else now) // INTERVAL_S)
    changed = calibrate(state)
    hosts = {h.get("id"): h for h in state.get("hosts", [])}
    vms = {v.get("id"): v for v in state.get("vms", [])}
    # A lab with its own load model has already worked the host CPU out on the view; it is shown as it is.
    modelled = bool(state.get("load_model"))
    granted: dict = {}
    for shown in view.get("hosts", []):
        host = hosts.get(shown.get("id"))
        if host is None:
            continue
        if host.get("user_disconnected"):
            levels = dict.fromkeys(HOST_METRICS, 0.0)
        elif shown.get("status") != "connected":
            levels = {m: float(shown.get(HOST_FIELDS[m]) or 0) for m in HOST_METRICS}
        else:
            share = _contributions(view, shown)
            load = host.get("_load") or {}
            levels = {m: load.get(f"base_{m}", 0.0) + share[m] for m in HOST_METRICS}
            if levels["cpu"] > 100 and not modelled:
                granted[shown.get("id")] = 100 / levels["cpu"]
            levels = {m: (min(100.0, levels[m]) if m != "net" else levels[m]) for m in HOST_METRICS}
            if modelled:
                levels["cpu"] = float(shown.get("cpu_pct") or 0)
        levels = {m: round(v, 2) for m, v in levels.items()}
        changed = _record(host, str(host.get("id")), HOST_METRICS, levels, bucket, modelled or shown.get("status") != "connected") or changed
        history = host["perf_history"]
        for metric in HOST_METRICS:
            shown[HOST_FIELDS[metric]] = history[metric][-1]
        shown["perf_history"] = dict(history)  # not the stored object: the next sample rewrites that
        shown.pop("_load", None)
    for shown in view.get("vms", []):
        vm = vms.get(shown.get("id"))
        if vm is None:
            continue
        levels = _vm_demand(shown)
        levels["cpu"] *= granted.get(shown.get("host_id"), 1.0)
        levels = {m: round(v, 2) for m, v in levels.items()}
        changed = _record(vm, str(vm.get("id")), VM_METRICS, levels, bucket, modelled) or changed
        history = vm["perf_history"]
        for metric in VM_METRICS:
            shown[FIELDS[metric]] = history[metric][-1]
        shown["perf_history"] = dict(history)  # not the stored object: the next sample rewrites that
    return changed
