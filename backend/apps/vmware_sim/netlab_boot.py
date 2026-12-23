"""Boot epochs, startup-config and reload for the network lab.

A device has TWO configurations, as real gear does: the running one (what the model computes behaviour from) and the
startup one (what it boots from). A graded lab plants its network as already saved, so `startup == running` at the
start. `copy running-config startup-config` / `write memory` (IOS) or `nmcli` profile edits (Linux hosts) copy running
into startup. `reload` / `reboot` throws the running state away and boots from startup:

  * unsaved running-config changes are LOST, saved ones survive;
  * runtime-only state resets: err-disabled ports (and are disabled again if the cause is still there), interface
    counters, the log buffer, console modes, HSRP/VRRP election history, and the uptime clock restarts (a new boot epoch);
  * everything derived (ARP, MAC learning, OSPF/BGP adjacencies, STP roles, DHCP) is recomputed from the booted config,
    so it re-converges by itself;
  * the VLAN database (vlan.dat) lives in flash and survives a reload even when the config was not saved.

Nothing here sleeps: convergence time after a reload is not modelled, only the final state.
"""

from __future__ import annotations

import copy
import hashlib
import time

clock = time.time  # patched by tests for deterministic uptimes

RUNTIME_IFACE_FIELDS = ("errdisabled", "crc", "collisions")
RUNTIME_DEVICE_KEYS = ("unsaved", "hsrp_runtime", "psec_runtime")
PERSISTENT_ALWAYS = ("vlans", "mac", "name", "kind", "os", "role", "locked")


def _config_of(d: dict) -> dict:
    out = copy.deepcopy({k: v for k, v in d.items() if k not in RUNTIME_DEVICE_KEYS})
    for ifc in out.get("ifaces", {}).values():
        for f in RUNTIME_IFACE_FIELDS:
            ifc.pop(f, None)
    return out


def _comparable(cfg: dict) -> dict:
    return {k: v for k, v in cfg.items() if k not in PERSISTENT_ALWAYS}


def snapshot_startup(state: dict, dev: str) -> None:
    state.setdefault("startup", {})[dev] = _config_of(state["devices"][dev])


def snapshot_all(state: dict) -> None:
    for dev in state["devices"]:
        snapshot_startup(state, dev)
    state.setdefault("boot", {})
    state["t_start"] = clock()


def config_dirty(state: dict, dev: str) -> bool:
    """True when the running configuration differs from the startup configuration (the `*` a careful engineer looks for)."""
    st = state.get("startup", {}).get(dev)
    if st is None:
        return False
    return _comparable(_config_of(state["devices"][dev])) != _comparable(st)


def startup_view(state: dict, dev: str) -> dict:
    """A device dict as it will be after the next boot (used to render `show startup-config`)."""
    d = copy.deepcopy(state["devices"][dev])
    st = state.get("startup", {}).get(dev)
    if st is not None:
        keep = {k: d[k] for k in PERSISTENT_ALWAYS if k in d}
        d.clear()
        d.update(copy.deepcopy(st))
        d.update(keep)
    return d


def _base_uptime(dev: str) -> int:
    h = int(hashlib.blake2b(dev.encode(), digest_size=2).hexdigest(), 16)
    return 2 * 86400 + (h % 5) * 86400 + (h % 17) * 3600 + (h % 53) * 60


def uptime_seconds(state: dict, dev: str, now: float | None = None) -> int:
    now = clock() if now is None else now
    b = state.get("boot", {}).get(dev)
    if b:
        return max(0, int(now - b["t0"]))
    return _base_uptime(dev) + max(0, int(now - state.get("t_start", now)))


def epoch(state: dict, dev: str) -> int:
    return int(state.get("boot", {}).get(dev, {}).get("epoch", 0))


def uptime_text(seconds: int) -> str:
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours or days:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
    return ", ".join(parts)


def reload_device(state: dict, dev: str, now: float | None = None) -> list[str]:
    """Boot `dev` from its startup configuration. Returns the log lines the new boot produced."""
    from . import netlab_model as nm

    now = clock() if now is None else now
    _hsrp_hand_over(state, dev)
    d = state["devices"][dev]
    st = state.get("startup", {}).get(dev)
    if st is not None:
        keep = {k: d[k] for k in PERSISTENT_ALWAYS if k in d}
        new = copy.deepcopy(st)
        new.update(keep)
        d.clear()
        d.update(new)
    for ifc in d["ifaces"].values():
        ifc["errdisabled"] = False
        ifc["crc"] = 0
        ifc["collisions"] = 0
    d["unsaved"] = False
    for k in RUNTIME_DEVICE_KEYS:
        d.pop(k, None)
    state.get("log", {}).pop(dev, None)
    state.get("counters", {}) and [state["counters"].pop(k) for k in list(state["counters"]) if k.startswith(f"{dev}:")]
    state.get("hsrp", {}).pop(dev, None)
    state.get("cli", {}).pop(dev, None)
    boot = state.setdefault("boot", {})
    boot[dev] = {"epoch": epoch(state, dev) + 1, "t0": now, "reason": "reload"}
    msgs = [f"%SYS-5-RESTART: System restarted ({dev})"]
    if d["os"] == "linux":
        _dhcp_on_boot(state, dev)
    for m in nm.converge(state):
        msgs.append(m)
        state.setdefault("log", {}).setdefault(dev, []).append(m)
    return msgs


def _hsrp_hand_over(state: dict, dev: str) -> None:
    """While `dev` is down its peers take over the groups it was active for; without preemption they keep them."""
    from .netlab_model import Net

    history = state.get("hsrp_last") or {}
    held = [pid for pid, active in history.items() if active == dev]
    if not held:
        return
    down = copy.deepcopy(state)
    for ifc in down["devices"][dev]["ifaces"].values():
        ifc["admin_up"] = False
    takeover = {st["pid"]: st["active"] for st in Net(down).hsrp_state().values()}
    for pid in held:
        if takeover.get(pid) not in (None, dev):
            history[pid] = takeover[pid]
        else:
            history.pop(pid)


def _dhcp_on_boot(state: dict, dev: str) -> None:
    from .netlab_model import Net

    d = state["devices"][dev]
    for name, ifc in d["ifaces"].items():
        if not ifc.get("dhcp"):
            continue
        off = Net(state).dhcp_offer(dev, name)
        if off["ok"] and off["lease"]["ip"]:
            lease = off["lease"]
            ifc["ip"], ifc["plen"] = lease["ip"], lease["plen"]
            d["routes"] = [r for r in d["routes"] if not r.get("dhcp")]
            if lease["gw"]:
                d["routes"].append({"prefix": "0.0.0.0/0", "via": lease["gw"], "dev": None, "ad": 0, "metric": 100, "dhcp": True})
            state.setdefault("leases", {})[dev] = {"ip": lease["ip"], "server": lease["server"], "server_dev": lease.get("server_dev")}
        else:
            ifc["ip"] = None
            d["routes"] = [r for r in d["routes"] if not r.get("dhcp")]
            state.get("leases", {}).pop(dev, None)
