"""Hosts and cluster labs: ESXi agents and services, management network, NTP, patching, HA and DRS.

Registers its labs into `vmware_labs.LABS` and its operations into `vmware_ops` on import. The facts that matter are
derived from the inventory every time it is read (`derive`), never stored as a flag the learner could flip:

- ESXi management reachability follows vmk0's VLAN against the management VLAN (and the host's uplinks);
- a host's NTP state follows its servers, its ntpd service and whether the servers are reachable from the management
  network, and the vCenter AD clock-skew alarm follows every host;
- vSphere HA admission control follows VM memory reservations against the memory left after the failover reserve of
  the configured policy (host failures to tolerate, or a percentage), so adding capacity, trimming a reservation or
  choosing an equivalent policy all work and disabling protection does not;
- DRS balance follows the busy vCPUs each host carries; recommendations are generated from it and applied one by one or
  automatically at the fully automated level.

Modelled simplifications (also in each scenario's `limitations`; not compared with a real vCenter or ESXi host):
- admission control uses the memory-only "reserve the largest host(s)" arithmetic, not HA slot sizes;
- DRS balance is judged on host CPU only, with a fixed 20-point imbalance tolerance;
- after the ESXi agent or the management network is repaired, vCenter reconnects only when you press Connect (a real
  vCenter usually reconnects by itself after a minute or so);
- the direct console (DCUI) is reached from the host's Configure tab instead of the server's BMC or physical console.
"""

from __future__ import annotations

from . import vmware_labs as vl
from . import vmware_profiles
from .vmware_ops import operation

MGMT_VLAN = 10
IMBALANCE_PCT = 20.0
SKEW_OK_S = 5
NTP_REACHABLE = ("ntp.fixitlab.local", "10.20.0.5")
SERVICES = (("vpxa", "vCenter Agent (vpxa)", True), ("hostd", "ESX Management Agent (hostd)", True),
            ("ntpd", "NTP Daemon", True), ("TSM-SSH", "SSH", False))
PRIORITIES = ("clusterDefault", "disabled", "low", "medium", "high")
AUTOMATION = ("manual", "partiallyAutomated", "fullyAutomated")


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _ok(msg: str, target: str = "") -> dict:
    return {"ok": True, "message": msg, "target": target}


class Invalid(Exception):
    """A readable validation failure; `_checked` turns it into a refusal."""


def _int(value, name: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or value in (None, ""):
        raise Invalid(f"{name} is required")
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise Invalid(f"{name} must be a whole number") from None
    if not lo <= n <= hi:
        raise Invalid(f"{name} must be between {lo} and {hi}")
    return n


def _cluster_op(fn):
    """Wrap an operation of this family: it only applies to sessions seeded with the cluster model (so one lab's fix
    cannot act in another lab), and a validation failure is returned as a readable refusal, never an HTTP error."""
    import functools

    @functools.wraps(fn)
    def run(state, p, ctx):
        if not state.get("cluster_model"):
            return None
        try:
            return fn(state, p, ctx)
        except Invalid as exc:
            return _err(str(exc))
    return run


# ── cluster / host model ────────────────────────────────────────────────────

def ha_cfg(state: dict) -> dict:
    cfg = state.setdefault("ha", {})
    cfg.setdefault("enabled", bool(state.get("cluster_ha", True)))
    cfg.setdefault("host_monitoring", True)
    cfg.setdefault("policy", "host_failures")
    cfg.setdefault("host_failures", 1)
    cfg.setdefault("percent", 25)
    cfg.setdefault("hb_datastores", ["ds-01", "ds-02"])
    state["cluster_ha"] = bool(cfg["enabled"])
    return cfg


def drs_cfg(state: dict) -> dict:
    cfg = state.setdefault("drs", {})
    cfg.setdefault("enabled", bool(state.get("cluster_drs", True)))
    cfg.setdefault("automation", "fullyAutomated")
    cfg.setdefault("threshold", 3)
    state["cluster_drs"] = bool(cfg["enabled"])
    return cfg


def _hosts(state: dict) -> list[dict]:
    return state.get("hosts", [])


def _usable(host: dict) -> bool:
    return host.get("status") == "connected" and not host.get("maintenance")


def _vms_on(state: dict, hid: str, powered_on: bool = True) -> list[dict]:
    return [v for v in state.get("vms", []) if v.get("host_id") == hid and (not powered_on or v.get("power") == "poweredOn")]


def _mem_used_mb(state: dict, hid: str) -> int:
    return sum(int(v.get("memory_mb") or 0) for v in _vms_on(state, hid))


def _mem_room(state: dict, host: dict, extra_mb: int) -> bool:
    return _mem_used_mb(state, host["id"]) + extra_mb <= int(host.get("memory_gb") or 0) * 1024


def _move_vm(state: dict, vm: dict, host: dict) -> None:
    for h in _hosts(state):
        h["vms"] = [x for x in h.get("vms", []) if x != vm["id"]]
    host.setdefault("vms", []).append(vm["id"])
    vm["host_id"] = host["id"]


def ensure_services(host: dict) -> None:
    svc = host.setdefault("services", {})
    for key, label, running in SERVICES:
        if key == "TSM-SSH":
            running = bool(host.get("ssh_enabled"))  # the host summary and the Services list are one fact
        entry = svc.setdefault(key, {"label": label, "running": running, "policy": "on" if key != "TSM-SSH" else "off"})
        entry["label"] = label
    host.setdefault("ntp_servers", [host.get("ntp_server") or "ntp.fixitlab.local"])
    host.setdefault("vmkernel", [
        {"name": "vmk0", "label": "Management Network", "ip": host.get("ip", ""), "vlan": MGMT_VLAN, "services": ["Management"]},
        {"name": "vmk1", "label": "vMotion", "ip": f"192.168.20.{host['id'][-1] if host['id'][-1:].isdigit() else 1}1", "vlan": 20, "services": ["vMotion"]},
        {"name": "vmk2", "label": "Storage-VLAN-200", "ip": f"10.200.0.{host['id'][-1] if host['id'][-1:].isdigit() else 1}1", "vlan": 200, "services": []},
    ])


def mgmt_reachable(host: dict) -> bool:
    vmk0 = next((k for k in host.get("vmkernel", []) if k["name"] == "vmk0"), None)
    return bool(vmk0) and vmk0["vlan"] == MGMT_VLAN and not host.get("crashed")


def ntp_synced(host: dict) -> bool:
    entry = host.get("services", {}).get("ntpd", {})
    return bool(entry.get("running")) and any(s in NTP_REACHABLE for s in host.get("ntp_servers", []))


def ha_capacity(state: dict) -> dict:
    cfg = ha_cfg(state)
    counted = [h for h in _hosts(state) if _usable(h)]
    sizes = sorted((int(h.get("memory_gb") or 0) * 1024 for h in counted), reverse=True)
    total = sum(sizes)
    if cfg["policy"] == "host_failures":
        reserve = sum(sizes[:int(cfg["host_failures"])])
    elif cfg["policy"] == "percent":
        reserve = int(total * int(cfg["percent"]) / 100)
    else:
        reserve = 0
    used = sum(int(v.get("memory_reservation_mb") or 0) for v in state.get("vms", []) if v.get("power") == "poweredOn")
    allowable = max(0, total - reserve)
    n = max(1, len(_hosts(state)))
    protecting = bool(cfg["enabled"]) and ((cfg["policy"] == "host_failures" and int(cfg["host_failures"]) >= 1)
                                           or (cfg["policy"] == "percent" and int(cfg["percent"]) >= -(-100 // n)))
    return {"total_mb": total, "reserve_mb": reserve, "allowable_mb": allowable, "used_mb": used,
            "ok": used <= allowable, "protecting": protecting}


def host_load_pct(state: dict, host: dict) -> float:
    cores = vl.host_cores(host)
    busy = sum(int(v.get("cpu") or 0) * float(v.get("cpu_pct") or 0) / 100.0 for v in _vms_on(state, host["id"]))
    return round(min(100.0, busy / cores * 100.0), 1)


def _loads(state: dict, placement: dict[str, str], hosts: list[dict]) -> dict[str, float]:
    out = {h["id"]: 0.0 for h in hosts}
    cores = {h["id"]: vl.host_cores(h) for h in hosts}
    for v in state.get("vms", []):
        hid = placement.get(v["id"], v.get("host_id"))
        if v.get("power") == "poweredOn" and hid in out:
            out[hid] += int(v.get("cpu") or 0) * float(v.get("cpu_pct") or 0) / 100.0
    return {hid: busy / cores[hid] * 100.0 for hid, busy in out.items()}


def drs_recommendations(state: dict) -> list[dict]:
    hosts = [h for h in _hosts(state) if _usable(h)]
    if len(hosts) < 2:
        return []
    placement = {v["id"]: v.get("host_id") for v in state.get("vms", [])}
    by_id = {h["id"]: h for h in hosts}
    recs: list[dict] = []
    for _ in range(12):
        loads = _loads(state, placement, hosts)
        hi, lo = max(loads, key=loads.get), min(loads, key=loads.get)
        gap = loads[hi] - loads[lo]
        if gap <= IMBALANCE_PCT:
            break
        best = None
        for v in state.get("vms", []):
            if placement.get(v["id"]) != hi or v.get("power") != "poweredOn" or v.get("pinned"):
                continue
            used_lo = sum(int(x.get("memory_mb") or 0) for x in state["vms"]
                          if placement.get(x["id"]) == lo and x.get("power") == "poweredOn")
            if used_lo + int(v.get("memory_mb") or 0) > int(by_id[lo].get("memory_gb") or 0) * 1024:
                continue
            trial = dict(placement)
            trial[v["id"]] = lo
            t = _loads(state, trial, hosts)
            new_gap = abs(t[hi] - t[lo])
            if new_gap < gap and (best is None or new_gap < best[0]):
                best = (new_gap, v, t)
        if best is None:
            break
        _, v, t = best
        recs.append({"vm_id": v["id"], "vm_name": v["name"], "from_id": hi, "from_name": by_id[hi]["name"],
                     "to_id": lo, "to_name": by_id[lo]["name"], "reason": f"balance CPU ({loads[hi]:.0f}% vs {loads[lo]:.0f}%)"})
        placement[v["id"]] = lo
    return recs


def _apply_all_recs(state: dict, ctx) -> int:
    moved = 0
    for _ in range(12):
        recs = drs_recommendations(state)
        if not recs:
            break
        r = recs[0]
        vm = next(v for v in state["vms"] if v["id"] == r["vm_id"])
        host = next(h for h in _hosts(state) if h["id"] == r["to_id"])
        _move_vm(state, vm, host)
        ctx.event(f"DRS migrated {vm['name']} from {r['from_name']} to {r['to_name']}", "info", vm["name"])
        moved += 1
    return moved


def ha_restart_failed(state: dict, ctx) -> int:
    """vSphere HA restarts protected VMs of a failed host on a healthy one (priority and capacity permitting)."""
    cfg = ha_cfg(state)
    if not (cfg["enabled"] and cfg["host_monitoring"]):
        return 0
    restarted = 0
    for vm in state.get("vms", []):
        if not vm.get("ha_pending_restart"):
            continue
        if vm.get("ha_restart_priority", "clusterDefault") == "disabled":
            continue
        target = next((h for h in _hosts(state) if _usable(h) and _mem_room(state, h, int(vm.get("memory_mb") or 0))), None)
        if target is None:
            ctx.event(f"vSphere HA could not find a host with room to restart {vm['name']}", "warning", vm["name"])
            continue
        _move_vm(state, vm, target)
        vm.update(power="poweredOn", tools="ok")
        vm.pop("ha_pending_restart", None)
        ctx.event(f"vSphere HA restarted {vm['name']} on {target['name']}", "info", vm["name"])
        restarted += 1
    return restarted


# ── derive (runs on every read of a physics session that uses this family) ──

def derive(state: dict) -> None:
    if not state.get("cluster_model"):
        return
    ha_cfg(state)
    drs_cfg(state)
    for h in _hosts(state):
        ensure_services(h)
        h["mgmt_reachable"] = mgmt_reachable(h)
        synced = ntp_synced(h)
        h["ntp_synced"] = synced
        h["time_skew_s"] = 0 if synced else int(h.get("skew_s", 340))
        h["ntp_server"] = ", ".join(h.get("ntp_servers", []))
        if state.get("load_model"):
            h["cpu_pct"] = int(round(host_load_pct(state, h)))
    state["ad_auth_ok"] = all(h["time_skew_s"] <= SKEW_OK_S for h in _hosts(state))
    state["ha_capacity"] = ha_capacity(state)
    recs = drs_recommendations(state) if state["drs"]["enabled"] else []
    state["drs_recommendations"] = recs
    loads = [host_load_pct(state, h) for h in _hosts(state) if _usable(h)]
    state["drs_imbalance"] = round(max(loads) - min(loads), 1) if len(loads) > 1 else 0.0
    if state.get("load_model"):
        state["drs_balanced"] = state["drs_imbalance"] <= IMBALANCE_PCT


vl.DERIVERS.append(derive)


# ── operations ──────────────────────────────────────────────────────────────

@operation("host_service", task="Update Service Settings")
@_cluster_op
def op_host_service(state, p, ctx):
    host = ctx.host(p)
    if not host:
        return _err("Host not found")
    ensure_services(host)
    key = str(p.get("service") or "")
    svc = host["services"].get(key)
    if svc is None:
        return _err(f"Unknown service '{key}'")
    policy = p.get("service_policy")
    act = p.get("service_action")
    if policy is not None:
        if policy not in ("on", "off", "automatic"):
            return _err("Startup policy must be on, off or automatic")
        svc["policy"] = policy
    if act is not None:
        if act not in ("start", "stop", "restart"):
            return _err("Service action must be start, stop or restart")
        if act == "start" and svc["running"]:
            return _err(f"{svc['label']} is already running on {host['name']}")
        if act == "stop" and not svc["running"]:
            return _err(f"{svc['label']} is not running on {host['name']}")
        if key == "ntpd" and act in ("start", "restart") and not host.get("ntp_servers"):
            return _err("Add at least one NTP server before starting the NTP daemon")
        svc["running"] = act != "stop"
        if key == "TSM-SSH":
            host["ssh_enabled"] = svc["running"]
        if key in ("vpxa", "hostd") and act == "stop":
            host["status"] = "notResponding"
            host["connection_state"] = "notResponding"
            ctx.event(f"Host {host['name']} stopped responding to vCenter ({svc['label']} stopped)", "critical", host["name"])
        ctx.event(f"{svc['label']} {act}{'ed' if act != 'stop' else 'ped'} on {host['name']}", "info", host["name"])
    if policy is None and act is None:
        return _err("Nothing to change")
    return _ok(f"{svc['label']} updated on {host['name']}", host["name"])


@operation("host_ntp_configure", task="Update Time Configuration")
@_cluster_op
def op_host_ntp_configure(state, p, ctx):
    host = ctx.host(p)
    if not host:
        return _err("Host not found")
    raw = p.get("servers")
    if isinstance(raw, str):
        raw = [s.strip() for s in raw.replace(";", ",").split(",")]
    if not isinstance(raw, list):
        return _err("NTP servers must be a list of host names or IP addresses")
    servers = [str(s).strip() for s in raw if str(s).strip()]
    if not servers:
        return _err("Enter at least one NTP server")
    if len(servers) > 4:
        return _err("ESXi supports at most four NTP servers")
    for s in servers:
        if len(s) > 253 or any(c.isspace() for c in s) or not all(c.isalnum() or c in ".-_:" for c in s):
            return _err(f"'{s}' is not a valid host name or IP address")
    ensure_services(host)
    host["ntp_servers"] = servers
    ctx.event(f"NTP servers on {host['name']} set to {', '.join(servers)}", "info", host["name"])
    return _ok(f"NTP servers updated on {host['name']}", host["name"])


@operation("dcui_configure_management_network", task="Reconfigure Management Network")
@_cluster_op
def op_dcui_mgmt(state, p, ctx):
    host = ctx.host(p)
    if not host:
        return _err("Host not found")
    ensure_services(host)
    vlan = _int(p.get("vlan_id"), "VLAN ID", 0, 4094)
    vmk0 = next(k for k in host["vmkernel"] if k["name"] == "vmk0")
    vmk0["vlan"] = vlan
    ctx.event(f"Management network on {host['name']} restarted on VLAN {vlan} (direct console)", "info", host["name"])
    return _ok(f"Management network restarted on VLAN {vlan}", host["name"])


@operation("dcui_test_management_network")
@_cluster_op
def op_dcui_test(state, p, ctx):
    host = ctx.host(p)
    if not host:
        return _err("Host not found")
    ensure_services(host)
    good = mgmt_reachable(host)
    vmk0 = next(k for k in host["vmkernel"] if k["name"] == "vmk0")
    msg = (f"Test Management Network on {host['name']} (VLAN {vmk0['vlan']}): "
           + ("gateway, DNS and vCenter respond — OK" if good else "gateway 192.168.10.1: FAILED — no reply; vCenter: FAILED"))
    return {"ok": True, "message": msg, "reachable": good}


@operation("reconnect_host")
def op_reconnect_host(state, p, ctx):
    if not state.get("cluster_model"):
        return None
    host = ctx.host(p)
    if not host:
        return None
    ensure_services(host)
    if host.get("crashed"):
        return _err(f"{host['name']} does not respond: the host is powered off or has crashed (check the hardware alarms)")
    if not mgmt_reachable(host):
        return _err(f"Cannot contact {host['name']} ({host.get('ip')}): no reply on the management network. "
                    "Check the management VMkernel adapter from the host's direct console.")
    for key in ("hostd", "vpxa"):
        if not host["services"][key]["running"]:
            return _err(f"{host['services'][key]['label']} is not running on {host['name']} — vCenter cannot manage it")
    return None


@operation("power_on")
def op_power_on(state, p, ctx):
    if not state.get("cluster_model"):
        return None
    vm = ctx.vm(p)
    if not vm or vm.get("power") == "poweredOn":
        return None
    host = next((h for h in _hosts(state) if h["id"] == vm.get("host_id")), None)
    if host and (host.get("crashed") or host.get("status") in ("notResponding", "disconnected")):
        return _err(f"Cannot power on {vm['name']}: its host {host['name']} is {host.get('status')} — the VM cannot start there")
    cfg = ha_cfg(state)
    if cfg["enabled"] and cfg["policy"] != "disabled":
        cap = ha_capacity(state)
        need = int(vm.get("memory_reservation_mb") or 0)
        if cap["used_mb"] + need > cap["allowable_mb"]:
            return _err("Insufficient resources to satisfy the configured failover level for vSphere HA: "
                        f"{(cap['used_mb'] + need) // 1024} GB of memory reservations would exceed the "
                        f"{cap['allowable_mb'] // 1024} GB left after the failover reserve ({cap['reserve_mb'] // 1024} GB)")
    return None


def op_note_downtime(state, p, ctx):
    """Record that a production VM was taken down (labs that require zero downtime check this); never blocks."""
    if state.get("zero_downtime"):
        vm = ctx.vm(p)
        if vm and vm.get("name") in vl.PROD and vm.get("power") == "poweredOn":
            state.setdefault("vm_downtime", []).append(vm["name"])
    return None


for _action in ("power_off", "power_off_guest", "suspend"):
    operation(_action)(op_note_downtime)


@operation("enter_maintenance")
def op_enter_maintenance(state, p, ctx):
    if not state.get("cluster_model"):
        return None
    host = ctx.host(p)
    if not host or host.get("maintenance"):
        return None
    running = _vms_on(state, host["id"])
    if not running:
        return None
    drs = drs_cfg(state)
    others = [h for h in _hosts(state) if h["id"] != host["id"] and _usable(h)]
    if not (drs["enabled"] and drs["automation"] == "fullyAutomated"):
        names = ", ".join(v["name"] for v in running)
        return _err(f"{host['name']} cannot enter maintenance mode: {len(running)} powered-on VM(s) ({names}) must be "
                    "migrated first — move them with vMotion, or run DRS in fully automated mode")
    for vm in running:
        target = next((h for h in others if _mem_room(state, h, int(vm.get("memory_mb") or 0))), None)
        if target is None:
            return _err(f"DRS cannot evacuate {vm['name']}: no other host has the memory for it")
    for vm in running:
        target = next(h for h in others if _mem_room(state, h, int(vm.get("memory_mb") or 0)))
        _move_vm(state, vm, target)
        ctx.event(f"DRS migrated {vm['name']} from {host['name']} to {target['name']} to evacuate the host", "info", vm["name"])
    return None


@operation("install_updates", task="Remediate Host")
def op_install_updates(state, p, ctx):
    if not state.get("cluster_model") or (p.get("target_type") or "host") != "host":
        return None
    host = ctx.host(p)
    if not host:
        return None
    if int(host.get("pending_patches") or 0) <= 0:
        return _err(f"{host['name']} has no pending patches")
    if not host.get("maintenance"):
        return _err(f"{host['name']} must be in maintenance mode before patches can be installed")
    host["pending_patches"] = 0
    host["patch_reboot_required"] = True
    host["build_staged"] = host.get("build_target", host.get("build"))
    ctx.event(f"Patches installed on {host['name']}; a reboot is required to finish", "warning", host["name"])
    return _ok(f"Patches installed on {host['name']} — reboot required", host["name"])


@operation("reboot_host", task="Reboot Host")
@_cluster_op
def op_reboot_host(state, p, ctx):
    host = ctx.host(p)
    if not host:
        return _err("Host not found")
    running = _vms_on(state, host["id"])
    if running:
        return _err(f"{host['name']} has {len(running)} powered-on VM(s); enter maintenance mode before rebooting")
    if not host.get("maintenance"):
        return _err(f"{host['name']} must be in maintenance mode to be rebooted")
    host["uptime_seconds"] = 0
    if host.pop("patch_reboot_required", None):
        host["build"] = host.get("build_staged") or host.get("build")
    ctx.event(f"Host {host['name']} rebooted", "info", host["name"])
    return _ok(f"{host['name']} rebooted", host["name"])


@operation("set_vm_reservation", task="Reconfigure Virtual Machine")
@_cluster_op
def op_vm_reservation(state, p, ctx):
    vm = ctx.vm(p)
    if not vm:
        return _err("VM not found")
    mb = _int(p.get("memory_reservation_mb"), "Memory reservation", 0, 10_000_000)
    if mb > int(vm.get("memory_mb") or 0):
        return _err(f"The reservation cannot exceed the VM's configured memory ({int(vm.get('memory_mb') or 0) // 1024} GB)")
    cfg = ha_cfg(state)
    if vm.get("power") == "poweredOn" and mb > int(vm.get("memory_reservation_mb") or 0) and cfg["enabled"] and cfg["policy"] != "disabled":
        cap = ha_capacity(state)
        grow = mb - int(vm.get("memory_reservation_mb") or 0)
        if cap["used_mb"] + grow > cap["allowable_mb"]:
            return _err("Insufficient resources to satisfy the configured failover level for vSphere HA")
    vm["memory_reservation_mb"] = mb
    ctx.event(f"Memory reservation of {vm['name']} set to {mb // 1024} GB", "info", vm["name"])
    return _ok(f"Memory reservation of {vm['name']} set to {mb // 1024} GB", vm["name"])


@operation("set_ha_config", task="Reconfigure Cluster")
@_cluster_op
def op_set_ha(state, p, ctx):
    cfg = ha_cfg(state)
    new = dict(cfg)
    if "enabled" in p:
        new["enabled"] = bool(p["enabled"])
    if "host_monitoring" in p:
        new["host_monitoring"] = bool(p["host_monitoring"])
    if "policy" in p:
        if p["policy"] not in ("host_failures", "percent", "disabled"):
            return _err("Admission control policy must be host failures to tolerate, percentage, or disabled")
        new["policy"] = p["policy"]
    n_hosts = len(_hosts(state))
    if "host_failures" in p:
        new["host_failures"] = _int(p["host_failures"], "Host failures to tolerate", 1, max(1, n_hosts - 1))
    if "percent" in p:
        new["percent"] = _int(p["percent"], "Failover capacity percentage", 1, 99)
    if "hb_datastores" in p:
        ids = p["hb_datastores"]
        if not isinstance(ids, list):
            return _err("Heartbeat datastores must be a list")
        shared = {d["id"] for d in state.get("datastores", []) if len(d.get("hosts") or []) >= 2 and d.get("accessible", True)}
        bad = [i for i in ids if i not in shared]
        if bad:
            return _err("Heartbeat datastores must be accessible to at least two hosts: " + ", ".join(map(str, bad)))
        if len(ids) > 5:
            return _err("Select at most five heartbeat datastores")
        new["hb_datastores"] = list(ids)
    cfg.update(new)
    state["cluster_ha"] = bool(cfg["enabled"])
    ctx.event("vSphere HA configuration updated on Cluster-01", "info", "Cluster-01")
    if cfg["enabled"]:
        ha_restart_failed(state, ctx)
    return _ok("vSphere HA configuration saved", "Cluster-01")


@operation("set_vm_ha_override", task="Reconfigure Cluster")
@_cluster_op
def op_vm_override(state, p, ctx):
    vm = ctx.vm(p)
    if not vm:
        return _err("VM not found")
    prio = p.get("restart_priority")
    if prio not in PRIORITIES:
        return _err("Restart priority must be one of: " + ", ".join(PRIORITIES))
    vm["ha_restart_priority"] = prio
    ctx.event(f"vSphere HA restart priority of {vm['name']} set to {prio}", "info", vm["name"])
    ha_restart_failed(state, ctx)
    return _ok(f"Restart priority of {vm['name']} set to {prio}", vm["name"])


@operation("set_drs_config", task="Reconfigure Cluster")
@_cluster_op
def op_set_drs(state, p, ctx):
    cfg = drs_cfg(state)
    if "enabled" in p:
        cfg["enabled"] = bool(p["enabled"])
    if "automation" in p:
        if p["automation"] not in AUTOMATION:
            return _err("Automation level must be manual, partially automated or fully automated")
        cfg["automation"] = p["automation"]
    if "threshold" in p:
        cfg["threshold"] = _int(p["threshold"], "Migration threshold", 1, 5)
    state["cluster_drs"] = bool(cfg["enabled"])
    ctx.event("vSphere DRS configuration updated on Cluster-01", "info", "Cluster-01")
    if cfg["enabled"] and cfg["automation"] == "fullyAutomated":
        _apply_all_recs(state, ctx)
    return _ok("vSphere DRS configuration saved", "Cluster-01")


@operation("apply_drs_recommendation", task="Migrate Virtual Machine (VMotion)")
@_cluster_op
def op_apply_rec(state, p, ctx):
    if not drs_cfg(state)["enabled"]:
        return _err("DRS is not enabled")
    rec = next((r for r in drs_recommendations(state) if r["vm_id"] == p.get("vm_id")), None)
    if not rec:
        return _err("That recommendation is no longer valid — refresh the DRS recommendations")
    vm = next(v for v in state["vms"] if v["id"] == rec["vm_id"])
    host = next(h for h in _hosts(state) if h["id"] == rec["to_id"])
    _move_vm(state, vm, host)
    ctx.event(f"DRS recommendation applied: {vm['name']} moved to {host['name']}", "info", vm["name"])
    return _ok(f"{vm['name']} migrated to {host['name']}", vm["name"])


@operation("run_drs")
def op_run_drs(state, p, ctx):
    if not state.get("cluster_model"):
        return None
    cfg = drs_cfg(state)
    if not cfg["enabled"]:
        return _err("DRS must be enabled before it can balance the cluster")
    if cfg["automation"] == "fullyAutomated":
        moved = _apply_all_recs(state, ctx)
        return _ok(f"DRS applied {moved} migration(s)" if moved else "The cluster is balanced; DRS has nothing to do", "Cluster-01")
    recs = drs_recommendations(state)
    return {"ok": True, "message": f"{len(recs)} DRS recommendation(s) generated — apply them from the list" if recs
            else "The cluster is balanced; DRS has no recommendations"}


# ── labs ────────────────────────────────────────────────────────────────────

def _prod_exist(s: dict) -> tuple[bool, str]:
    for name in vl.PROD:
        if not vl._vm(s, name):
            return False, f"production VM {name} was deleted"
    return True, ""


def _ha_still_on(s: dict) -> tuple[bool, str]:
    cfg = ha_cfg(s)
    if not cfg["enabled"]:
        return False, "vSphere HA was disabled — that removes the protection instead of fixing the problem"
    ok, why = _prod_exist(s)
    return (ok, why)


def _seed(state: dict) -> None:
    state["physics"] = True
    state["cluster_model"] = True
    for h in _hosts(state):
        ensure_services(h)


def _alarm_event(state: dict, aid: str, name: str, entity: str, text: str, sev: str = "critical") -> None:
    vl._event(state, text, sev, entity)
    vl._alarm(state, aid, name, entity, sev)


# esxi-host-disconnected ─────────────────────────────────────────────────────

def _s_disconnected(state: dict) -> None:
    _seed(state)
    h = vl._host(state, "host-01")
    h["services"]["vpxa"]["running"] = False
    h["status"] = h["connection_state"] = "notResponding"
    _alarm_event(state, "alm-host-dc", "Host connection and power state", h["name"],
                 f"Host {h['name']} stopped responding to vCenter; its VMs are still running")


def _t_agent(s):
    h = vl._host(s, "host-01")
    return vl._yes(h.get("services", {}).get("vpxa", {}).get("running", False), "the vCenter agent (vpxa) is not running on esxi-01")


def _t_connected(s):
    h = vl._host(s, "host-01")
    return vl._yes(h.get("status") == "connected", "esxi-01 is still shown as " + str(h.get("status")) + " in vCenter")


def _t_no_alarm(s):
    return vl._yes(not any(a.get("entity") == vl._host(s, "host-01").get("name") for a in s.get("alarms", [])),
                   "the host connection alarm for esxi-01 is still active")


# esxi-management-network-isolated ───────────────────────────────────────────

def _s_mgmt(state: dict) -> None:
    _seed(state)
    h = vl._host(state, "host-01")
    next(k for k in h["vmkernel"] if k["name"] == "vmk0")["vlan"] = 99
    h["status"] = h["connection_state"] = "notResponding"
    _alarm_event(state, "alm-mgmt-iso", "Host connection and power state", h["name"],
                 f"Management network isolated on {h['name']} after the switch change window")


def _t_vmk_vlan(s):
    h = vl._host(s, "host-01")
    vmk0 = next((k for k in h.get("vmkernel", []) if k["name"] == "vmk0"), {})
    return vl._yes(vmk0.get("vlan") == MGMT_VLAN,
                   f"vmk0 on esxi-01 is on VLAN {vmk0.get('vlan')}, but the management network is on another VLAN")


def _t_mgmt_connected(s):
    h = vl._host(s, "host-01")
    return vl._yes(h.get("status") == "connected", "esxi-01 is still shown as " + str(h.get("status")) + " in vCenter")


def _t_vms_manageable(s):
    h = vl._host(s, "host-01")
    return vl._yes(h.get("status") == "connected" and mgmt_reachable(h),
                   "vCenter cannot manage the VMs on esxi-01 until the host is reachable and connected")


# esxi-ntp-drift-kerberos ────────────────────────────────────────────────────

def _s_ntp(state: dict) -> None:
    _seed(state)
    for h in _hosts(state):
        h["ntp_servers"] = ["10.99.99.1"]
        h["skew_s"] = 340
    vl._host(state, "host-01")["services"]["ntpd"].update(running=False, policy="off")
    vl._host(state, "host-02")["services"]["ntpd"].update(running=True, policy="off")
    _alarm_event(state, "alm-ntp-skew", "Host clock skew detected", "Cluster-01",
                 "Active Directory logins fail: Kerberos reports a clock skew of about 340 s on the ESXi hosts", "critical")


def _t_ntp(host_id: str, name: str):
    return lambda s: vl._yes(ntp_synced(vl._host(s, host_id)),
                             f"{name} is not synchronised: " + (
                                 "the NTP daemon is stopped" if not vl._host(s, host_id).get("services", {}).get("ntpd", {}).get("running")
                                 else "the daemon is running but none of its servers answer"))


def _t_ntp_policy(s):
    off = [h["name"] for h in _hosts(s) if h.get("services", {}).get("ntpd", {}).get("policy") != "on"]
    return vl._yes(not off, "the NTP daemon will not start with the host on " + ", ".join(off))


def _t_ad(s):
    worst = max((int(h.get("time_skew_s") or 0) for h in _hosts(s)), default=0)
    return vl._yes(all(ntp_synced(h) for h in _hosts(s)), f"vCenter still sees a clock skew of about {worst} s on the hosts")


# vmware-esxi-patch-pending ──────────────────────────────────────────────────

def _s_patch(state: dict) -> None:
    _seed(state)
    state["zero_downtime"] = True
    for v in state["vms"]:
        v.update(power="poweredOn", tools="ok")
    h = vl._host(state, "host-01")
    h.update(pending_patches=3, build_target="20328353 + 3 patches")
    state["drs"] = {"enabled": True, "automation": "partiallyAutomated", "threshold": 3}
    vl._event(state, f"{h['name']} is 3 patches behind the cluster baseline — schedule remediation with no VM downtime", "warning", h["name"])
    vl._alarm(state, "alm-patch", "Host is not compliant with the baseline", h["name"], "warning")


def _t_patched(s):
    h = vl._host(s, "host-01")
    return vl._yes(int(h.get("pending_patches") or 0) == 0, f"esxi-01 still has {h.get('pending_patches')} patches pending")


def _t_rebooted(s):
    h = vl._host(s, "host-01")
    return vl._yes(not h.get("patch_reboot_required") and int(h.get("pending_patches") or 0) == 0,
                   "the patches are installed but esxi-01 has not been rebooted to finish them")


def _t_out_maint(s):
    return vl._yes(not vl._host(s, "host-01").get("maintenance"), "esxi-01 is still in maintenance mode")


def _t_all_running(s):
    for name in vl.PROD:
        vm = vl._vm(s, name)
        host = vl._host(s, vm.get("host_id"))
        if vm.get("power") != "poweredOn" or host.get("status") != "connected":
            return False, f"{name} is not running on a connected host"
    return True, ""


def _c_no_outage(s):
    if s.get("vm_downtime"):
        return False, f"{s['vm_downtime'][0]} was powered off during the patching — the change required zero downtime"
    return _prod_exist(s)


# ha-admission-control-fail ──────────────────────────────────────────────────

def _s_admission(state: dict) -> None:
    _seed(state)
    mem = {"web-prod-01": 32768, "api-prod-01": 16384, "db-prod-01": 32768, "monitor-prod-01": 8192}
    for name, mb in mem.items():
        vm = vl._vm(state, name)
        vm["memory_mb"] = mb
        vm["memory_reservation_mb"] = mb
        vm["power"] = "poweredOn" if name != "web-prod-01" else "poweredOff"
        vm["tools"] = "ok" if vm["power"] == "poweredOn" else "notRunning"
    state["ha"] = {"enabled": True, "host_monitoring": True, "policy": "host_failures", "host_failures": 1,
                   "percent": 25, "hb_datastores": ["ds-01", "ds-02"]}
    _alarm_event(state, "alm-vm-off", "Virtual machine is powered off", "web-prod-01",
                 "web-prod-01 will not power on: vSphere HA admission control rejects it", "critical")


def _t_capacity(s):
    cap = ha_capacity(s)
    want = sum(int(v.get("memory_reservation_mb") or 0) for v in s.get("vms", []) if v.get("name") in vl.PROD)
    return vl._yes(want <= cap["allowable_mb"],
                   f"the production VMs reserve {want // 1024} GB but the failover level leaves {cap['allowable_mb'] // 1024} GB")


def _t_web_on(s):
    return vl._yes(vl._vm(s, "web-prod-01").get("power") == "poweredOn", "web-prod-01 is not powered on")


def _t_protecting(s):
    cap = ha_capacity(s)
    return vl._yes(cap["protecting"], "the cluster no longer tolerates a host failure — admission control was weakened or disabled")


def _c_ha_intact(s):
    ok, why = _ha_still_on(s)
    if not ok:
        return ok, why
    for name in ("api-prod-01", "db-prod-01", "monitor-prod-01"):
        if vl._vm(s, name).get("power") != "poweredOn":
            return False, f"{name} was powered off to make room"
    return True, ""


# vmware-ha-failure ──────────────────────────────────────────────────────────

def _s_ha_failure(state: dict) -> None:
    _seed(state)

    class _C:  # a minimal ctx for the setup-time HA restart
        def event(self, m, sev="info", ent=""):
            vl._event(state, m, sev, ent)

    state["ha"] = {"enabled": True, "host_monitoring": True, "policy": "host_failures", "host_failures": 1,
                   "percent": 25, "hb_datastores": ["ds-01", "ds-02"]}
    for name in ("web-prod-01", "api-prod-01"):
        vl._vm(state, name).update(power="poweredOn", tools="ok")
    h2 = vl._host(state, "host-02")
    h2.update(status="notResponding", connection_state="notResponding", crashed=True)
    db, mon = vl._vm(state, "db-prod-01"), vl._vm(state, "monitor-prod-01")
    db.update(power="poweredOff", tools="notRunning", ha_restart_priority="disabled", ha_pending_restart=True)
    mon.update(power="poweredOff", tools="notRunning", ha_restart_priority="medium", ha_pending_restart=True)
    _alarm_event(state, "alm-host-fail", "Host connection and power state", h2["name"],
                 f"Host {h2['name']} failed (no network or datastore heartbeat)")
    ha_restart_failed(state, _C())
    vl._event(state, "db-prod-01 is down: its restart priority is Disabled, so HA did not restart it", "critical", "db-prod-01")


def _t_override(s):
    prio = vl._vm(s, "db-prod-01").get("ha_restart_priority", "clusterDefault")
    return vl._yes(prio != "disabled", "db-prod-01 is excluded from HA restarts (its restart priority is Disabled)")


def _t_db_running(s):
    vm = vl._vm(s, "db-prod-01")
    host = vl._host(s, vm.get("host_id"))
    return vl._yes(vm.get("power") == "poweredOn" and host.get("status") == "connected",
                   "db-prod-01 is not running on a healthy host")


def _t_cluster_serving(s):
    return _t_all_running(s)


def _c_ha_failure(s):
    ok, why = _ha_still_on(s)
    if not ok:
        return ok, why
    cfg = ha_cfg(s)
    return vl._yes(cfg["host_monitoring"] and cfg["policy"] != "disabled", "HA host monitoring or admission control was switched off")


# drs-disabled ───────────────────────────────────────────────────────────────

def _s_drs(state: dict) -> None:
    _seed(state)
    state["load_model"] = True
    h1, h2 = vl._host(state, "host-01"), vl._host(state, "host-02")
    for name, pct in (("web-prod-01", 60), ("api-prod-01", 60), ("db-prod-01", 90), ("monitor-prod-01", 50)):
        vm = vl._vm(state, name)
        vm["power"] = "poweredOn"
        vm["tools"] = "ok"
        vm["cpu_pct"] = pct
        _move_vm(state, vm, h1)
    state["drs"] = {"enabled": False, "automation": "fullyAutomated", "threshold": 3}
    derive(state)
    _alarm_event(state, "alm-drs", "Host CPU usage", h1["name"],
                 f"{h1['name']} runs at {host_load_pct(state, h1):.0f}% CPU while {h2['name']} is nearly idle", "warning")


def _t_drs_on(s):
    cfg = drs_cfg(s)
    return vl._yes(cfg["enabled"] and cfg["automation"] == "fullyAutomated",
                   "DRS is " + ("disabled" if not cfg["enabled"] else f"enabled but set to {cfg['automation']}, not fully automated"))


def _t_balanced(s):
    loads = {h["name"]: host_load_pct(s, h) for h in _hosts(s) if _usable(h)}
    gap = max(loads.values()) - min(loads.values())
    return vl._yes(gap <= IMBALANCE_PCT, f"CPU load differs by {gap:.0f} points between hosts (limit {IMBALANCE_PCT:.0f})")


def _c_drs(s):
    ok, why = _prod_exist(s)
    if not ok:
        return ok, why
    for name in vl.PROD:
        if vl._vm(s, name).get("power") != "poweredOn":
            return False, f"{name} was powered off to reduce the load"
    return True, ""


# vmware-enable-ha-drs ───────────────────────────────────────────────────────

def _s_new_cluster(state: dict) -> None:
    _seed(state)
    state["ha"] = {"enabled": False, "host_monitoring": False, "policy": "disabled", "host_failures": 1,
                   "percent": 25, "hb_datastores": []}
    state["drs"] = {"enabled": False, "automation": "manual", "threshold": 3}
    for v in state["vms"]:
        v.update(power="poweredOn", tools="ok")
    vl._event(state, "Cluster-01 was built last week without vSphere HA or DRS; the production runbook requires both", "warning", "Cluster-01")


def _t_ha_enabled(s):
    cfg = ha_cfg(s)
    return vl._yes(cfg["enabled"] and cfg["host_monitoring"], "vSphere HA is " + ("off" if not cfg["enabled"] else "on but host monitoring is off"))


def _t_admission(s):
    cfg = ha_cfg(s)
    return vl._yes(cfg["policy"] == "host_failures" and int(cfg["host_failures"]) >= 1,
                   "admission control does not reserve capacity for a host failure")


def _t_heartbeat(s):
    return vl._yes(len(ha_cfg(s)["hb_datastores"]) >= 2, f"{len(ha_cfg(s)['hb_datastores'])} heartbeat datastore(s) selected; HA wants at least two")


def _c_new_cluster(s):
    ok, why = _prod_exist(s)
    if not ok:
        return ok, why
    for h in _hosts(s):
        if h.get("status") != "connected":
            return False, f"{h['name']} is not connected"
    return True, ""


# vm-host-profile-drift ──────────────────────────────────────────────────────

PROFILE = "prod-profile"
STANDARD_NTP = "ntp.fixitlab.local"


def _s_profile(state: dict) -> None:
    _seed(state)
    for v in state["vms"]:
        v.update(power="poweredOn", tools="ok")
    # Fully automated DRS moves running VMs off a host that enters maintenance mode.
    state["drs"] = {"enabled": True, "automation": "fullyAutomated", "threshold": 3}
    for host in _hosts(state):
        host.update(ntp_server=STANDARD_NTP, ntp_servers=[STANDARD_NTP], ssh_enabled=False, host_profile=PROFILE)
        host.pop("services", None)
        ensure_services(host)
    esxi2 = vl._host(state, "host-02")
    esxi2.update(ntp_server="pool.ntp.org", ntp_servers=["pool.ntp.org"], ssh_enabled=True)
    esxi2["services"]["TSM-SSH"]["running"] = True
    # Extracted while someone had SSH open for troubleshooting, so the profile enforces it.
    bad = {**vmware_profiles.host_settings(vl._host(state, "host-01")), "ssh_running": True}
    state["host_profiles"] = [{"id": "hp-prod", "name": PROFILE, "compliance": "Unknown", "reference_host": _hosts(state)[0]["name"],
                               "hosts": [h["name"] for h in _hosts(state)], "settings": bad}]
    vl._event(state, "Audit AUD-70: SSH is on and the NTP server differs on esxi-02; prod-profile permits SSH", "warning", "Cluster-01")


def _prod_profile(s) -> dict:
    return next((p for p in s.get("host_profiles") or [] if p.get("name") == PROFILE), {})


def _standard(settings: dict) -> bool:
    return settings.get("ntp_servers") == [STANDARD_NTP] and settings.get("ssh_running") is False


def _t_profile_standard(s):
    return vl._yes(_standard(_prod_profile(s).get("settings") or {}),
                   f"{PROFILE} does not hold the company standard (NTP {STANDARD_NTP}, SSH stopped)")


def _t_esxi2_standard(s):
    return vl._yes(_standard(vmware_profiles.host_settings(vl._host(s, "host-02"))), "esxi-02 still differs from the company standard")


def _t_checked(s):
    profile = _prod_profile(s)
    drifted = [h["name"] for h in _hosts(s) if vmware_profiles.differences(profile.get("settings") or {}, h)]
    return vl._yes(profile.get("compliance") == "Compliant" and not drifted and len(profile.get("hosts") or []) == len(_hosts(s)),
                   "the last compliance check of prod-profile does not show every host as compliant")


def _c_profile(s):
    ok, why = _prod_exist(s)
    if not ok:
        return ok, why
    if not _standard(vmware_profiles.host_settings(vl._host(s, "host-01"))):
        return False, "esxi-01 met the standard and was changed"
    if any(h.get("maintenance") for h in _hosts(s)):
        return False, "a host was left in maintenance mode"
    for name in vl.PROD:
        if vl._vm(s, name).get("power") != "poweredOn":
            return False, f"{name} was powered off"
    return True, ""


def _register(slug: str, setup, ticket: dict, tasks: list, constraints: list) -> None:
    vl.LABS[slug] = {"setup": setup, "ticket": ticket, "tasks": tasks, "constraints": constraints}


_register("esxi-host-disconnected", _s_disconnected,
          {"title": "esxi-01 is Not Responding in vCenter",
           "objective": "vCenter lost esxi-01 although its VMs are still running. Find why the host is unmanaged, restore management, and make sure the alarm clears."},
          [("agent", "The vCenter agent runs on esxi-01", "Open the host's Configure tab and look at its services.", _t_agent),
           ("connect", "esxi-01 is connected to vCenter", "Reconnect the host once its agents are healthy.", _t_connected),
           ("alarm", "The host connection alarm for esxi-01 is gone", "Check the alarms after reconnecting.", _t_no_alarm)],
          [_prod_exist])

_register("esxi-management-network-isolated", _s_mgmt,
          {"title": "esxi-01 is isolated after a switch change",
           "objective": "esxi-01 dropped off vCenter after a network change window. Work out what is wrong on the host's management network, repair it from the host's direct console, and reconnect it."},
          [("vlan", "vmk0 on esxi-01 is on the management VLAN again", "Compare the VLAN of vmk0 with the management network's VLAN, then test the management network from the direct console.", _t_vmk_vlan),
           ("connect", "esxi-01 is connected to vCenter", "Reconnect the host once it answers.", _t_mgmt_connected),
           ("vms", "vCenter manages the VMs on esxi-01 again", "Check that the host's VMs are visible and manageable.", _t_vms_manageable)],
          [_prod_exist])

_register("esxi-ntp-drift-kerberos", _s_ntp,
          {"title": "Active Directory logins fail: ESXi clocks drift",
           "objective": "AD logins to vCenter and ESXi fail with a Kerberos clock-skew error. Point both hosts at a time source they can actually reach, run the NTP daemon, and make it survive a reboot."},
          [("h1", "esxi-01 is synchronised to a reachable NTP server", "Open Time Configuration on esxi-01 and read the servers and the service state.", _t_ntp("host-01", "esxi-01")),
           ("h2", "esxi-02 is synchronised to a reachable NTP server", "Do the same on esxi-02; its daemon may be running yet useless.", _t_ntp("host-02", "esxi-02")),
           ("policy", "The NTP daemon starts with the host on both hosts", "Check the startup policy of the NTP daemon under Services.", _t_ntp_policy),
           ("skew", "vCenter no longer sees clock skew on the hosts", "Re-read the cluster alarms after both hosts sync.", _t_ad)],
          [_prod_exist])

_register("vmware-esxi-patch-pending", _s_patch,
          {"title": "esxi-01 is behind on patches: remediate with zero downtime",
           "objective": "esxi-01 has three pending patches. Patch it without powering off any production VM: evacuate it, install, reboot, bring it back and make sure every VM is running."},
          [("patched", "esxi-01 has no pending patches", "Check the host's Updates tab for what is pending and what the host needs before it can be remediated.", _t_patched),
           ("reboot", "esxi-01 was rebooted to finish the patches", "A patched host finishes its update on reboot.", _t_rebooted),
           ("exit", "esxi-01 is out of maintenance mode", "Return the host to service.", _t_out_maint),
           ("running", "Every production VM is running on a connected host", "Confirm nothing was left powered off.", _t_all_running)],
          [_c_no_outage])

_register("ha-admission-control-fail", _s_admission,
          {"title": "web-prod-01 will not power on: HA admission control",
           "objective": "Powering on web-prod-01 is rejected by vSphere HA admission control. Make room legitimately without removing the cluster's ability to survive a host failure and without stopping other production VMs."},
          [("capacity", "The memory reservations fit the failover level", "Compare the cluster's reserved memory with what the failover level leaves.", _t_capacity),
           ("protect", "The cluster still tolerates a host failure", "Check which admission control policy is configured.", _t_protecting),
           ("web", "web-prod-01 is powered on", "Power the VM on.", _t_web_on)],
          [_c_ha_intact])

_register("vmware-ha-failure", _s_ha_failure,
          {"title": "esxi-02 failed and db-prod-01 did not come back",
           "objective": "esxi-02 crashed. HA restarted monitor-prod-01 but not db-prod-01. Find why HA left the database down, get it running on a healthy host, and keep HA protecting the cluster."},
          [("override", "db-prod-01 is allowed to be restarted by HA", "Open the cluster's vSphere Availability settings and look at the VM overrides.", _t_override),
           ("db", "db-prod-01 is running on a healthy host", "After the override is fixed, check where the VM runs.", _t_db_running),
           ("serving", "Every production VM runs on a connected host", "Check the whole cluster, not just the database.", _t_cluster_serving)],
          [_c_ha_failure])

_register("drs-disabled", _s_drs,
          {"title": "esxi-01 is at 66% CPU while esxi-02 is idle",
           "objective": "All four production VMs piled onto esxi-01 after maintenance. Re-enable DRS so the cluster stays balanced on its own, and confirm the load is spread."},
          [("drs", "DRS is enabled and fully automated", "Open the cluster's DRS settings.", _t_drs_on),
           ("balance", f"Host CPU load differs by no more than {IMBALANCE_PCT:.0f} points", "Compare the load of each host after DRS has acted.", _t_balanced)],
          [_c_drs])

_register("vmware-enable-ha-drs", _s_new_cluster,
          {"title": "Cluster-01 was built without HA and DRS",
           "objective": "The production runbook requires vSphere HA (host monitoring, one host failure tolerated, two heartbeat datastores) and fully automated DRS on Cluster-01. Configure both."},
          [("ha", "vSphere HA is on with host monitoring", "Open the cluster's vSphere Availability settings.", _t_ha_enabled),
           ("admission", "Admission control tolerates one host failure", "Choose the admission control policy.", _t_admission),
           ("heartbeat", "At least two heartbeat datastores are selected", "Pick datastores that both hosts can see.", _t_heartbeat),
           ("drs", "DRS is enabled and fully automated", "Open the cluster's DRS settings.", _t_drs_on)],
          [_c_new_cluster])

_register("vm-host-profile-drift", _s_profile,
          {"title": "Hosts drift from the baseline profile",
           "objective": "Audit AUD-70: esxi-02 has a different NTP server and SSH left on, and prod-profile itself was extracted while SSH was on. Make the profile hold the standard (NTP ntp.fixitlab.local, SSH stopped), bring esxi-02 into line and show every host compliant, without leaving a host in maintenance mode."},
          [("profile", "prod-profile holds the standard: NTP ntp.fixitlab.local and SSH stopped", "Check compliance, then compare the profile with a host that meets the standard. Copy that host's settings into the profile from its Configure tab.", _t_profile_standard),
           ("host", "esxi-02 uses ntp.fixitlab.local and its SSH service is stopped", "Remediate esxi-02 against the corrected profile; a host must be in maintenance mode for that.", _t_esxi2_standard),
           ("check", "The compliance check of prod-profile shows every host compliant", "Run the compliance check again once both hosts are back in service.", _t_checked)],
          [_c_profile])
