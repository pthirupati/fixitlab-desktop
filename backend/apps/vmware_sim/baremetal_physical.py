"""Physical layer under the MAAS console, used by graded bare-metal labs.

The legacy bare-metal engine is a lifecycle animation: a `broken` map is cleared by whatever action starts the fix, and
`maas_commission` even marks every BMC reachable. A graded lab (`state["graded"]`) runs on this model instead, so a
machine only moves through its lifecycle when the things a real MAAS needs are actually true:

* power control (MAAS power parameters vs the BMC: power type, address, driver, account, password, privilege),
* the PXE path (NIC link, VLAN, DHCP on that VLAN or a relay, dynamic range, rack dhcpd/tftp, boot image),
* the hardware (DIMMs, disks, fans, airflow) that hardware tests and the BMC sensors read,
* storage layout and network configuration that a deployment has to satisfy,
* a disk-erase policy on release.

Everything is a MODEL of MAAS 3.x, IPMI 2.0 and a rack of servers, not measurements from real hardware; each lab states
its simplifications. The module has no Django imports and keeps all state in the JSON-serialisable session state.
"""

from __future__ import annotations

import copy
import ipaddress
import shlex
from typing import Any

PRIV = {"CALLBACK": 1, "USER": 2, "OPERATOR": 3, "ADMINISTRATOR": 4, "ADMIN": 4}
PRIV_NAME = {0: "NO ACCESS", 1: "CALLBACK", 2: "USER", 3: "OPERATOR", 4: "ADMINISTRATOR", 15: "NO ACCESS"}
POWER_TYPES = ("ipmi", "redfish", "amt", "manual", "virsh", "webhook")
RAID_MIN = {0: 2, 1: 2, 5: 3, 6: 4, 10: 4}
GRADED_SHORTCUTS = {
    "fix_pxe_vlan": "Correct the VLAN or DHCP configuration itself (Subnets / DHCP); there is no one-click PXE fix.",
    "ipmi_power_on": "Restore BMC access by fixing the account, address or power parameters; there is no one-click BMC fix.",
    "clear_thermal_alert": "A thermal alert clears when the cause is repaired and the BMC event log is cleared, not on request.",
    "reset_commission": "Abort the stuck run, fix the cause and commission again; there is no one-click reset.",
}

TEST_SCRIPTS = ("smartctl-validate", "memtester", "stress-ng-cpu-short", "fio", "internet-connectivity", "gpu-sanity")
GPU_SLOTS = tuple(f"GPU{i}" for i in range(8))
DEFAULT_TESTS = ("smartctl-validate", "memtester", "stress-ng-cpu-short")
COMMISSION_SCRIPTS = (
    "20-maas-01-install-lldpd", "maas-lshw", "maas-get-fruid-api-data", "maas-list-modaliases",
    "30-maas-01-bmc-config", "50-maas-01-commissioning", "maas-kernel-cmdline",
)


# ── small state helpers ──────────────────────────────────────────────────────

def next_seq(state: dict) -> int:
    state["bm_seq"] = int(state.get("bm_seq") or 0) + 1
    return state["bm_seq"]


def machine(state: dict, mid_or_name) -> dict | None:
    for m in (state.get("maas") or {}).get("machines", []):
        if m.get("id") == mid_or_name or m.get("hostname") == mid_or_name:
            return m
    return None


def vlan(state: dict, name: str) -> dict | None:
    return next((v for v in state["maas"].get("vlans", []) if v.get("name") == name), None)


def subnet_for_vlan(state: dict, vlan_name: str) -> dict | None:
    return next((s for s in state["maas"].get("subnets", []) if s.get("vlan") == vlan_name), None)


def controller(state: dict, name: str) -> dict | None:
    return next((c for c in state["maas"].get("controllers", []) if c.get("name") == name), None)


def service_ok(ctrl: dict | None, svc: str) -> bool:
    return bool(ctrl) and (ctrl.get("services") or {}).get(svc) in ("ok", "running", "degraded")


def _range_size(r: dict) -> int:
    try:
        return int(ipaddress.ip_address(r["end"])) - int(ipaddress.ip_address(r["start"])) + 1
    except Exception:
        return 0


def dynamic_capacity(sn: dict | None) -> int:
    """Free dynamic addresses on a subnet: range size minus live leases."""
    if not sn:
        return 0
    size = sum(_range_size(r) for r in sn.get("ranges", []) if r.get("type") == "dynamic")
    return max(0, size - int(sn.get("leases") or 0))


# ── world and machine builders (labs call these from their setup) ────────────

def init_world(state: dict) -> None:
    """Replace the default three-machine world with a clean, healthy network plane for a graded lab."""
    from .baremetal_v2_facades import ensure_v2
    ensure_v2(state)
    maas = state["maas"]
    maas["machines"] = []
    state["ipmi"] = {"bmc_hosts": []}
    state["broken"] = {}
    maas["fabrics"] = [{"name": "fabric-0", "vlans": ["mgmt", "pxe", "storage", "rack-b"]}]
    maas["vlans"] = [
        {"id": 5001, "name": "mgmt", "vid": 10, "fabric": "fabric-0", "dhcp_on": True, "primary_rack": "rack-1",
         "relay_vlan": None, "mtu": 1500, "note": "BMC management network"},
        {"id": 5002, "name": "pxe", "vid": 20, "fabric": "fabric-0", "dhcp_on": True, "primary_rack": "rack-1",
         "relay_vlan": None, "mtu": 1500, "note": "provisioning / PXE"},
        {"id": 5003, "name": "storage", "vid": 30, "fabric": "fabric-0", "dhcp_on": False, "primary_rack": None,
         "relay_vlan": None, "mtu": 9000, "note": "storage network (static addresses)"},
        {"id": 5004, "name": "rack-b", "vid": 40, "fabric": "fabric-0", "dhcp_on": False, "primary_rack": None,
         "relay_vlan": None, "mtu": 1500, "note": "remote room, no rack controller"},
    ]
    maas["subnets"] = [
        {"cidr": "10.20.0.0/24", "name": "bmc-mgmt", "vlan": "mgmt", "gateway": "10.20.0.1",
         "ranges": [{"type": "dynamic", "start": "10.20.0.200", "end": "10.20.0.240"}], "leases": 4},
        {"cidr": "10.10.20.0/24", "name": "pxe", "vlan": "pxe", "gateway": "10.10.20.1",
         "ranges": [{"type": "dynamic", "start": "10.10.20.100", "end": "10.10.20.199"}], "leases": 6},
        {"cidr": "10.30.0.0/24", "name": "storage", "vlan": "storage", "gateway": "10.30.0.1", "ranges": [], "leases": 0},
        {"cidr": "10.10.40.0/24", "name": "rack-b", "vlan": "rack-b", "gateway": "10.10.40.1", "ranges": [], "leases": 0},
    ]
    for c in maas.get("controllers", []):
        if c.get("type") == "rack":
            c["vlans"] = ["mgmt", "pxe", "storage"]
            c["services"] = {k: "ok" for k in ("rackd", "dhcpd", "tftp", "http", "ntp", "proxy", "syslog", "bind9")}
        else:
            c["services"] = {k: "ok" for k in c.get("services", {})}
    series = maas.setdefault("settings", {}).get("commissioning_distro_series") or "jammy"
    maas["settings"]["commissioning_distro_series"] = series
    maas["settings"].setdefault("disk_erase_with_secure_erase", False)
    maas["settings"].setdefault("disk_erase_with_quick_erase", False)
    maas["settings"]["enable_disk_erasing_on_release"] = False
    maas["rack_inventory"] = []
    state["bm_seq"] = 0
    state["work_log"] = []


_MEM_SLOTS = ("A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2")


def _default_disks() -> list[dict]:
    disks = [{"name": f"sd{c}", "size_gb": 480, "type": "SSD", "model": "Samsung PM893", "smart": "PASSED",
              "wiped": None} for c in "ab"]
    disks += [{"name": f"nvme{i}n1", "size_gb": 1920, "type": "NVMe", "model": "Samsung PM9A3", "smart": "PASSED",
               "wiped": None} for i in range(4)]
    return disks


def make_machine(state: dict, mid: int, hostname: str, *, status: str = "New", power: str = "off", vlan_name: str = "pxe",
                 power_type: str = "ipmi", power_address: str | None = None, power_user: str = "maas",
                 power_pass: str = "", power_driver: str = "LAN_2_0", privilege_level: str = "OPERATOR",
                 bmc_overrides: dict | None = None, pool: str = "default", gpu: bool = False,
                 switch: dict | None = None, nic_kernel: str = "") -> dict:
    """A MAAS machine plus its physical side (`hw`, `bmc`, `power_params`). Nothing here is lab-specific."""
    from . import baremetal_engine as bm
    m = bm._machine(mid, hostname, status, power, "")
    addr = f"10.20.0.{100 + mid}"
    m["pool"] = pool
    m["pci_devices"], m["commissioning_results"] = [], []
    sn = subnet_for_vlan(state, vlan_name) or {}
    m["interfaces"] = [
        {"name": "eth0", "mac": f"52:54:00:aa:bb:{mid:02d}", "link": "up", "vlan": vlan_name, "fabric": "fabric-0",
         "subnet": sn.get("cidr", ""), "ip_mode": "auto", "link_speed": 25000, "is_boot": True, "driver": "mlx5_core",
         "needs_kernel": nic_kernel},
        {"name": "eth1", "mac": f"52:54:00:cc:dd:{mid:02d}", "link": "up", "vlan": vlan_name, "fabric": "fabric-0",
         "subnet": sn.get("cidr", ""), "ip_mode": "unconfigured", "link_speed": 25000, "is_boot": False,
         "driver": "mlx5_core", "needs_kernel": nic_kernel},
    ]
    m["hw"] = {
        "dimms": [{"slot": s, "size_gb": 32, "status": "ok", "part": "Samsung M393A4K40EB3"} for s in _MEM_SLOTS],
        "disks": _default_disks(),
        "fans": [{"id": f"FAN{i}", "rpm": 9100, "status": "ok"} for i in range(1, 5)],
        "airflow_blocked": False, "inlet_c": 24, "boot_mode": "uefi", "gpu": gpu,
        "switch": switch or {"eth0": {"port": f"sw-a1 Eth1/{10 + mid}", "mode": "access", "vlans": [20]},
                             "eth1": {"port": f"sw-a2 Eth1/{10 + mid}", "mode": "access", "vlans": [20]}},
        "replaced": [],
    }
    m["bmc"] = {
        "address": addr, "net": "up", "protocols": ["ipmi"], "ipmi_version": "2.0", "lan_enabled": True,
        "boot_flag": "disk", "sel": [], "vendor": "Generic",
        "users": [
            {"id": 1, "name": "", "pw": "", "priv": 15, "enabled": False, "ipmi": False, "callin": False},
            {"id": 2, "name": "admin", "pw": "Rack-A-admin-26", "priv": 4, "enabled": True, "ipmi": True, "callin": True},
            {"id": 3, "name": "maas", "pw": power_pass or "Maas-Rotated-0426", "priv": 3, "enabled": True, "ipmi": True,
             "callin": True},
        ],
        "cmdlog": [],
    }
    if bmc_overrides:
        for k, v in bmc_overrides.items():
            m["bmc"][k] = v
    m["power_params"] = {
        "power_type": power_type, "power_address": addr if power_address is None else power_address,
        "power_user": power_user, "power_pass": power_pass, "power_driver": power_driver,
        "privilege_level": privilege_level,
    }
    m["storage_cfg"] = {"layout": "flat", "boot_disk": "sda", "efi": True, "raids": [], "mounts": {"/": "sda", "/boot/efi": "sda"}}
    m["marks"] = {}
    m["work_orders"] = []
    m["probes"] = []
    sync_views(m)
    state["maas"]["machines"].append(m)
    state["ipmi"]["bmc_hosts"].append({"name": hostname, "reachable": True, "power": power or "off", "address": addr})
    return m


def sync_views(m: dict) -> None:
    """Keep the legacy fields the console renders in step with the physical model."""
    pp = m.get("power_params") or {}
    m["power_type"] = pp.get("power_type") or ""
    m["bmc_address"] = pp.get("power_address") or ""
    m["bmc_user"] = pp.get("power_user") or ""
    hw = m.get("hw")
    if not hw:
        return
    cfg = m.get("storage_cfg") or {}
    raid_members = {d for r in cfg.get("raids", []) for d in r.get("devices", [])}
    mounts_by_dev = {}
    for mp, dev in (cfg.get("mounts") or {}).items():
        mounts_by_dev.setdefault(dev, []).append(mp)
    rows = []
    for d in hw["disks"]:
        role = "unused"
        if d["name"] == cfg.get("boot_disk"):
            role = "root"
        elif d["name"] in raid_members:
            role = "raid-member"
        elif d["name"] in mounts_by_dev:
            role = "mounted " + ",".join(mounts_by_dev[d["name"]])
        rows.append({"name": d["name"], "size_gb": d["size_gb"], "type": d["type"], "role": role, "model": d.get("model"),
                     "smart": d.get("smart"), "wiped": d.get("wiped")})
    for r in cfg.get("raids", []):
        rows.append({"name": r["name"], "size_gb": r.get("size_gb", 0), "type": f"RAID {r['level']}",
                     "role": "mounted " + ",".join(mp for mp, dev in cfg.get("mounts", {}).items() if dev == r["name"])
                     if r["name"] in cfg.get("mounts", {}).values() else "unused",
                     "model": "md", "smart": "", "wiped": None})
    m["storage"] = rows
    m["disk_count"] = len(hw["disks"])
    m["storage_gb"] = sum(d["size_gb"] for d in hw["disks"])
    m["ram_gb"] = sum(d["size_gb"] for d in hw["dimms"])
    m["storage_layout"] = cfg.get("layout", "flat")


def add_sel(m: dict, sensor: str, event: str, direction: str = "Asserted", severity: str = "critical") -> None:
    sel = m["bmc"].setdefault("sel", [])
    sel.append({"id": (sel[-1]["id"] + 1) if sel else 1, "date": "10/25/2026",
                "time": f"03:{12 + len(sel):02d}:44", "sensor": sensor, "event": event, "direction": direction,
                "severity": severity})


def public_state(state: dict) -> dict:
    """Strip stored passwords before the state leaves the server."""
    for m in (state.get("maas") or {}).get("machines", []):
        pp = m.get("power_params")
        if pp:
            pp["power_pass_set"] = bool(pp.get("power_pass"))
            pp["power_pass"] = ""
        bmc = m.get("bmc")
        if bmc:
            for u in bmc.get("users", []):
                u.pop("pw", None)
            bmc.pop("cmdlog", None)
    return state


# ── thermals, sensors, SEL ───────────────────────────────────────────────────

def thermals(m: dict) -> dict:
    hw = m["hw"]
    failed = sum(1 for f in hw["fans"] if f["status"] != "ok")
    inlet = hw.get("inlet_c", 24) + (14 if hw.get("airflow_blocked") else 0)
    idle = inlet + 16 + 14 * failed
    return {"inlet": inlet, "cpu_idle": idle, "cpu_load": idle + 38, "failed_fans": failed}


def thermal_ok(m: dict) -> bool:
    t = thermals(m)
    return t["cpu_load"] < 90 and not t["failed_fans"]


def critical_sel(m: dict) -> list[dict]:
    return [e for e in m["bmc"].get("sel", []) if e.get("severity") == "critical"]


def sdr_lines(m: dict, kind: str = "") -> list[str]:
    t, hw = thermals(m), m["hw"]
    lines = []
    if not kind or kind.lower().startswith("temp"):
        lines += [f"Inlet Temp       | 01h | {'ok ' if t['inlet'] < 35 else 'cr '} |  7.1 | {t['inlet']} degrees C",
                  f"CPU1 Temp        | 02h | {'ok ' if t['cpu_idle'] < 80 else 'cr '} |  3.1 | {t['cpu_idle']} degrees C",
                  f"CPU2 Temp        | 03h | {'ok ' if t['cpu_idle'] < 80 else 'cr '} |  3.2 | {t['cpu_idle'] - 2} degrees C"]
    if not kind or kind.lower().startswith("fan"):
        for f in hw["fans"]:
            n = int(f["id"][3:])
            ok = f["status"] == "ok"
            lines.append(f"{f['id']:<16} | {0x2f + n:02x}h | {'ok ' if ok else 'cr '} | 29.{n} | {f['rpm'] if ok else 0} RPM")
    return lines


# ── power control ────────────────────────────────────────────────────────────

def bmc_user(bmc: dict, name: str) -> dict | None:
    return next((u for u in bmc.get("users", []) if u.get("name") == name and name), None)


def _auth(bmc: dict, user: str, pw: str, level: int, *, protocol: str) -> tuple[bool, str]:
    """Open an IPMI/Redfish session at `level` as `user`. Returns (ok, why)."""
    if bmc.get("net") != "up":
        return False, "no route to host (BMC management link is down)"
    if protocol == "ipmi":
        if "ipmi" not in bmc.get("protocols", []) or not bmc.get("lan_enabled", True):
            return False, "Unable to establish IPMI v2 / RMCP+ session (IPMI over LAN is disabled on this BMC)"
    elif protocol not in bmc.get("protocols", []):
        return False, f"connection refused: {protocol} service is not available on this BMC"
    u = bmc_user(bmc, user)
    if not u or not u.get("enabled") or not u.get("callin"):
        return False, "RMCP+ status: unauthorized name" if protocol == "ipmi" else "401 Unauthorized"
    if u.get("pw") != pw:
        return False, "RMCP+ status: unauthorized password" if protocol == "ipmi" else "401 Unauthorized"
    if not u.get("ipmi"):
        return False, "Insufficient privilege level: IPMI messaging is disabled for this account on channel 1"
    if u.get("priv", 0) < level:
        return False, ("Insufficient privilege level: the account's maximum privilege is "
                       f"{PRIV_NAME.get(u.get('priv', 0), 'NONE')} but {PRIV_NAME.get(level, level)} was requested")
    return True, ""


def power_check(state: dict, m: dict) -> tuple[bool, str]:
    """What MAAS's own power query would say with the machine's stored power parameters."""
    pp, bmc = m.get("power_params") or {}, m.get("bmc") or {}
    ptype = (pp.get("power_type") or "").lower()
    if ptype in ("", "manual"):
        return False, ("power type is " + ("'manual'" if ptype else "not set")
                       + ": MAAS cannot power this machine on or off; configure the BMC's power type")
    if ptype not in POWER_TYPES:
        return False, f"unknown power type {ptype!r}"
    if (pp.get("power_address") or "") != bmc.get("address"):
        return False, f"power query to {pp.get('power_address') or '(none)'} failed: connection timed out (no BMC answers at that address)"
    if bmc.get("net") != "up":
        return False, f"BMC {bmc.get('address')} unreachable: the management link is down"
    if ptype == "ipmi":
        if bmc.get("ipmi_version") == "1.5" and pp.get("power_driver") == "LAN_2_0":
            return False, "RMCP+ not supported: this BMC is IPMI 1.5, use the LAN power driver"
        level = PRIV.get((pp.get("privilege_level") or "ADMIN").upper(), 4)
        ok, why = _auth(bmc, pp.get("power_user", ""), pp.get("power_pass", ""), level, protocol="ipmi")
    elif ptype == "redfish":
        ok, why = _auth(bmc, pp.get("power_user", ""), pp.get("power_pass", ""), 3, protocol="redfish")
    else:
        ok, why = False, f"power type {ptype} has no driver in this lab"
    if not ok:
        return False, why
    return True, f"power state: {m.get('power', 'off')}"


# ── PXE path ─────────────────────────────────────────────────────────────────

def boot_image_ok(state: dict, m: dict, resource: str | None = None) -> tuple[bool, str]:
    maas = state["maas"]
    if resource is None:
        resource = "ubuntu/" + (maas.get("settings", {}).get("commissioning_distro_series") or "jammy")
    res = next((r for r in maas.get("boot_resources", []) if r.get("name") == resource and r.get("status") == "Synced"), None)
    if not res:
        return False, f"boot image {resource} is not available on the rack controller (kernel/initrd 404)"
    arch = (m.get("arch") or "amd64/generic").split("/")[0]
    if not (res.get("architecture") or "amd64/generic").startswith(arch):
        return False, f"boot image {resource} is {res.get('architecture')}, the machine is {m.get('arch')}"
    return True, ""


def pxe_check(state: dict, m: dict, *, resource: str | None = None) -> dict:
    """Walk the network-boot path stage by stage; the first stage that fails is what the console shows."""
    ifaces = m.get("interfaces") or []
    nic = next((i for i in ifaces if i.get("is_boot")), ifaces[0] if ifaces else {})
    out = {"ok": False, "stage": "link", "reason": "", "mac": nic.get("mac", ""), "nic": nic.get("name", "eth0")}
    if nic.get("link") != "up":
        out["reason"] = f"no link on {nic.get('name')}: cable or switch port is down"
        return out
    if (m.get("hw") or {}).get("has_os") and (m.get("bmc") or {}).get("boot_flag") == "disk":
        out.update(stage="boot-order", reason="the BIOS boot order tries the local disk first and the previous tenant's OS boots instead of PXE "
                                              "(set the next boot device to pxe through the BMC)")
        return out
    v = vlan(state, nic.get("vlan", ""))
    if not v:
        out.update(stage="dhcp", reason=f"VLAN {nic.get('vlan')} is not defined in MAAS")
        return out
    serving = v if v.get("dhcp_on") else None
    if not serving and v.get("relay_vlan"):
        target = vlan(state, v["relay_vlan"])
        if target and target.get("dhcp_on"):
            serving = target
        else:
            out.update(stage="dhcp", reason=f"VLAN {v['name']} relays DHCP to {v['relay_vlan']}, which has DHCP disabled")
            return out
    if not serving:
        out.update(stage="dhcp", reason=f"no DHCP service answers on VLAN {v['name']} (vid {v['vid']}): DHCP is off and no relay is set")
        return out
    sn = subnet_for_vlan(state, v["name"])
    if dynamic_capacity(sn) <= 0:
        out.update(stage="dhcp", reason=f"DHCP offered no address: subnet {sn['cidr'] if sn else v['name']} has no free dynamic range")
        return out
    rack = controller(state, serving.get("primary_rack") or "")
    if not rack or not service_ok(rack, "dhcpd"):
        out.update(stage="dhcp", reason=f"dhcpd is not running on rack controller {serving.get('primary_rack')}")
        return out
    if not service_ok(rack, "tftp"):
        out.update(stage="tftp", reason=f"TFTP timeout: tftpd is not running on rack controller {rack.get('name')}")
        return out
    ok, why = boot_image_ok(state, m, resource)
    if not ok:
        out.update(stage="image", reason=why)
        return out
    out.update(ok=True, stage="boot", reason="", via=serving["name"], rack=rack.get("name"))
    return out


def boot_console(state: dict, m: dict) -> list[str]:
    """What the serial-over-LAN console shows when the machine network boots."""
    p = pxe_check(state, m)
    mac = p["mac"].upper()
    lines = [f"Network boot from {p['nic']}  CLIENT MAC ADDR: {mac}  GUID: 00000000-0000-0000-0000-{mac.replace(':', '').lower()}"]
    if p["stage"] == "boot-order":
        lines = [f"Boot device: Hard Disk (BIOS boot order)", "Booting Ubuntu 20.04.6 LTS (previous tenant) ... login: ",
                 f"(rack: {p['reason']})"]
    elif p["stage"] == "link":
        lines += [f"PXE-E61: Media test failure, check cable", "PXE-M0F: Exiting PXE ROM."]
    elif p["stage"] == "dhcp":
        lines += ["CLIENT IP: ", "DHCP.", "PXE-E51: No DHCP or proxyDHCP offers were received.", "PXE-M0F: Exiting PXE ROM.",
                  f"(rack: {p['reason']})"]
    elif p["stage"] == "tftp":
        lines += ["DHCP OFFER received", "TFTP prefix: /", "Trying to load: pxelinux.0",
                  "PXE-E32: TFTP open timeout", "PXE-M0F: Exiting PXE ROM."]
    elif p["stage"] == "image":
        lines += ["DHCP OFFER received", "Trying to load: grubx64.efi ... ok", "Loading kernel ... error: file not found (404)",
                  "Loading initrd ... error: file not found (404)", f"(rack: {p['reason']})"]
    else:
        lines += [f"DHCP OFFER from {p.get('rack')} via VLAN {p.get('via')}", "Trying to load: grubx64.efi ... ok",
                  "Loading kernel ... ok", "Loading initrd ... ok", "MAAS ephemeral environment booted"]
    return lines


# ── storage and network checks (deployment) ──────────────────────────────────

def storage_issues(m: dict) -> list[str]:
    hw, cfg = m["hw"], m.get("storage_cfg") or {}
    issues = []
    if "/" not in (cfg.get("mounts") or {}):
        issues.append("no root filesystem is defined (nothing is mounted at /)")
    if hw.get("boot_mode") == "uefi" and not cfg.get("efi"):
        issues.append("the machine boots UEFI but the boot disk has no EFI system partition (/boot/efi)")
    names = {d["name"] for d in hw["disks"]}
    for r in cfg.get("raids", []):
        if len(r["devices"]) < RAID_MIN.get(r["level"], 2):
            issues.append(f"{r['name']}: RAID {r['level']} needs at least {RAID_MIN[r['level']]} devices")
        if not set(r["devices"]) <= names:
            issues.append(f"{r['name']}: a member disk is not present in the inventory")
    return issues


def _vlan_by_vid(state: dict, vid: int) -> dict | None:
    return next((v for v in state["maas"].get("vlans", []) if v.get("vid") == vid), None)


def deployed_network(state: dict, m: dict) -> list[dict]:
    """For every statically addressed interface, would the deployed OS reach the storage network?"""
    out = []
    ifaces = {i["name"]: i for i in m.get("interfaces", [])}
    sw = m["hw"].get("switch") or {}
    for i in m.get("interfaces", []):
        if i.get("ip_mode") != "static" or not i.get("ip"):
            continue
        parent = ifaces.get(i.get("parent") or i["name"], i)
        members = [ifaces[n] for n in parent.get("bond_members", []) if n in ifaces] or [parent]
        reason = ""
        modes = {(sw.get(x["name"]) or {}).get("mode", "access") for x in members}
        if parent.get("bond_members"):
            bm = parent.get("bond_mode", "balance-rr")
            if modes == {"lacp"} and bm != "802.3ad":
                reason = (f"{parent['name']} is mode {bm} but its switch ports are in an LACP port-channel: "
                          "MAC flapping, traffic blackholes")
            elif "lacp" not in modes and bm == "802.3ad":
                reason = f"{parent['name']} is 802.3ad but the switch ports are not in a port-channel: no LACPDUs from the partner, the bond never aggregates"
            elif len(modes) > 1:
                reason = "the bond members land on switch ports with different port modes"
        if not reason and any(x.get("link") != "up" for x in members):
            reason = "a bond member has no link"
        vid = i.get("vid")
        if not reason and vid:
            if any(vid not in ((sw.get(x["name"]) or {}).get("vlans") or []) for x in members):
                reason = f"the switch ports do not carry VLAN {vid}"
            else:
                v = _vlan_by_vid(state, vid)
                sn = subnet_for_vlan(state, v["name"]) if v else None
                if not sn:
                    reason = f"VLAN {vid} has no subnet in MAAS"
                else:
                    try:
                        ip = ipaddress.ip_address(i["ip"])
                        net = ipaddress.ip_network(sn["cidr"])
                        if ip not in net:
                            reason = f"{i['ip']} is not inside {sn['cidr']}"
                        elif str(ip) == sn.get("gateway"):
                            reason = f"{i['ip']} is the gateway address"
                        elif any(int(ipaddress.ip_address(r["start"])) <= int(ip) <= int(ipaddress.ip_address(r["end"]))
                                 for r in sn.get("ranges", []) if r.get("type") == "dynamic"):
                            reason = f"{i['ip']} is inside the dynamic range and will be handed out to another host"
                    except ValueError:
                        reason = f"{i.get('ip')} is not a valid IP address"
        out.append({"iface": i["name"], "ip": i["ip"], "reachable": not reason, "reason": reason})
    return out


def kernel_issue(m: dict, kernel: str) -> str:
    for i in m.get("interfaces", []):
        need = i.get("needs_kernel")
        if need and kernel != need:
            return (f"the deployed OS booted without network: the {i.get('name')} NIC driver needs the {need} "
                    f"kernel, the machine got {kernel}")
    return ""


# ── plans: what a lifecycle phase will do, decided when it starts ────────────

def _steps_fail(prefix: list[tuple[int, str]], last: str) -> list[tuple[int, str]]:
    return prefix + [(100, last)]


def plan_commission(state: dict, m: dict) -> dict:
    ok, why = power_check(state, m)
    if not ok:
        return {"kind": "commission", "outcome": "fail", "duration": 6, "reason": f"failed to power on the node: {why}",
                "steps": _steps_fail([(30, f"Powering on via {m['power_params'].get('power_type') or 'unset'} power driver")],
                                     f"Failed to power on node: {why}"), "powered": False}
    p = pxe_check(state, m)
    if not p["ok"]:
        return {"kind": "commission", "outcome": "fail", "duration": 10,
                "reason": f"the node never network booted ({p['stage']}): {p['reason']}",
                "steps": _steps_fail([(20, "Powered on via BMC, waiting for PXE"), (60, f"Waiting for the node to contact MAAS ({p['stage']} stage)")],
                                     f"Commissioning timed out: node did not boot the ephemeral environment ({p['reason']})"),
                "powered": True}
    return {"kind": "commission", "outcome": "ok", "duration": 18, "reason": "", "powered": True,
            "steps": [(10, f"PXE boot via {p.get('via')} - loading MAAS ephemeral environment"),
                      (35, "Running commissioning scripts (lshw, lldpd, bmc-config)"),
                      (70, "Probing storage devices and NICs"),
                      (100, "Commissioning scripts passed - machine Ready")]}


def plan_test(m: dict, tests: list[str]) -> dict:
    hw, results = m["hw"], []
    t = thermals(m)
    for name in tests:
        status, detail = "passed", ""
        if name == "memtester":
            bad = [d for d in hw["dimms"] if d["status"] in ("failed",)]
            if bad:
                status, detail = "failed", ("FAILURE: 0x00000000a5a5a5a5 != 0x00000000a5a5a5a4 at offset 0x2f1c8000; "
                                            "uncorrectable memory error - the BMC event log names the module")
        elif name == "smartctl-validate":
            bad = [d for d in hw["disks"] if d["smart"] != "PASSED"]
            if bad:
                status, detail = "failed", (f"/dev/{bad[0]['name']}: SMART overall-health FAILED; "
                                            "Reallocated_Sector_Ct 2040 (threshold 10)")
        elif name == "fio":
            bad = [d for d in hw["disks"] if d["smart"] != "PASSED"]
            if bad:
                status, detail = "failed", f"/dev/{bad[0]['name']}: I/O error during verify pass"
        elif name == "stress-ng-cpu-short":
            if t["cpu_load"] >= 90:
                status, detail = "failed", (f"CPU temperature reached {t['cpu_load']} C (limit 90 C): thermal throttling, "
                                            "run aborted - check fans and airflow")
        elif name == "gpu-sanity":
            missing = hw.get("gpu_missing") or []
            if not hw.get("gpu"):
                status, detail = "skipped", "no GPU in this machine"
            elif missing:
                status, detail = "failed", (f"expected {len(GPU_SLOTS)} GPUs, found {len(GPU_SLOTS) - len(missing)}: "
                                            f"{', '.join(missing)} not on the PCI bus")
            else:
                detail = f"{len(GPU_SLOTS)} of {len(GPU_SLOTS)} GPUs present (modelled presence check, no GPU workload was run)"
        results.append({"name": name, "status": status, "detail": detail})
    failed = [r for r in results if r["status"] == "failed"]
    return {"kind": "test", "outcome": "fail" if failed else "ok", "duration": 6, "results": results, "reason": "",
            "steps": [(40, "Running selected hardware tests"), (100, "Hardware testing complete" if not failed
                                                                    else f"Hardware testing failed: {failed[0]['name']}")]}


def plan_deploy(state: dict, m: dict, resource: dict, kernel: str) -> dict:
    ok, why = power_check(state, m)
    if not ok:
        return {"kind": "deploy", "outcome": "fail", "duration": 6, "reason": f"failed to power on the node: {why}",
                "steps": _steps_fail([(20, "Machine allocated")], f"Failed to power on node: {why}")}
    p = pxe_check(state, m, resource=resource.get("name"))
    if not p["ok"]:
        return {"kind": "deploy", "outcome": "fail", "duration": 10, "reason": f"the node never network booted ({p['stage']}): {p['reason']}",
                "steps": _steps_fail([(30, "Powered on, waiting for PXE")], f"Deployment timed out: {p['reason']}")}
    issues = storage_issues(m)
    if issues:
        return {"kind": "deploy", "outcome": "fail", "duration": 12, "reason": "curtin could not apply the storage configuration: " + issues[0],
                "steps": _steps_fail([(40, "Curtin: partitioning disks")], f"Curtin failed: {issues[0]}")}
    k = kernel_issue(m, kernel)
    if k:
        return {"kind": "deploy", "outcome": "fail", "duration": 20, "reason": k,
                "steps": _steps_fail([(60, "Curtin: writing OS image"), (90, "Rebooting into deployed OS")],
                                     f"Deployment failed: node never signalled MAAS ({k})")}
    return {"kind": "deploy", "outcome": "ok", "duration": 22, "reason": "", "kernel": kernel,
            "net": deployed_network(state, m),
            "steps": [(15, "Machine allocated - powered on"), (40, "DHCP/TFTP: loading kernel and initrd"),
                      (70, "Curtin: partitioning disks and writing OS image"), (95, "Rebooting into deployed OS"),
                      (100, "Deployment complete")]}


# ── phase completion (called by the engine's wall-clock tick) ────────────────

def finish_phase(m: dict, status: str, state: dict | None = None) -> bool:
    """Apply a planned phase's outcome. Returns True when it handled the transition."""
    plan = m.get("plan") or {}
    if not plan:
        return False
    marks = m.setdefault("marks", {})
    from . import baremetal_engine as bm
    seqn = int(plan.get("seq") or marks.get("seq") or 0) + (0 if plan.get("seq") else 1)
    ok = plan.get("outcome") == "ok"
    if status == "Commissioning":
        if ok:
            _fill_inventory(m)
            m["status"], m["power"] = "Ready", "off"
            m["commissioning_results"] = commissioning_rows(m)
            marks["commissioned"] = marks["seq"] = seqn
            marks["hw_changed"] = False
            bm._machine_event(m, "Node changed status - Ready")
        else:
            m["status"] = "Failed commissioning"
            m["power"] = "on" if plan.get("powered") else "off"
            m["commissioning_results"] = [{"name": "30-maas-01-bmc-config", "status": "failed", "runtime": 0.0,
                                           "detail": plan.get("reason", "")}]
            bm._machine_event(m, "Node changed status - Failed commissioning")
        marks["last_commission_ok"] = ok
    elif status == "Testing":
        m["test_results"] = plan.get("results", [])
        marks["seq"] = seqn
        marks["tested"] = seqn
        marks["last_test"] = {"seq": seqn, "ok": ok, "tests": [r["name"] for r in m["test_results"]],
                              "failed": [r["name"] for r in m["test_results"] if r["status"] == "failed"],
                              "after_repair": int(marks.get("repaired") or 0) > 0 and seqn > int(marks.get("repaired") or 0),
                              "thermal": thermals(m)["cpu_load"]}
        prev = m.pop("status_before_test", None) or "Ready"
        m["power"] = "off" if prev == "Ready" else m.get("power", "on")
        m["status"] = prev if ok else "Failed testing"
        bm._machine_event(m, f"Node changed status - {m['status']}")
    elif status == "Deploying":
        if ok:
            m["status"], m["power"] = "Deployed", "on"
            m["os"] = m.pop("pending_os", None) or "Ubuntu 22.04 LTS"
            m["owner"] = m.get("owner") or "admin"
            marks["seq"] = seqn
            marks["deployed"] = seqn
            m["deployed"] = {
                "os": m["os"], "image": m.get("boot_resource"), "kernel": plan.get("kernel", "ga-22.04"),
                "source": m.get("deploy_source", ""),
                "storage": copy.deepcopy(m.get("storage_cfg") or {}),
                "net": plan.get("net", []), "seq": seqn,
            }
            bm._machine_event(m, "Node changed status - Deployed")
        else:
            m["status"] = "Failed deployment"
            m["power"] = "on"
            m.pop("pending_os", None)
            bm._machine_event(m, "Node changed status - Failed deployment")
    elif status == "Releasing":
        mode = plan.get("erase")
        m["status"], m["power"], m["os"], m["owner"] = "Ready", "off", "", ""
        m.pop("deployed", None)
        m.pop("boot_resource", None)
        m.pop("pending_os", None)
        marks["seq"] = marks["released"] = seqn
        marks["last_erase"] = mode
        if mode:
            for d in m["hw"]["disks"]:
                d["wiped"] = mode
            if mode in ("secure", "full"):
                m["tenant_data"] = None
            bm._log(m, f"Disks erased on release ({mode})")
        sync_views(m)
        bm._machine_event(m, "Node changed status - Ready")
    else:
        return False
    m["plan_result"] = {"kind": plan.get("kind"), "outcome": plan.get("outcome"), "reason": plan.get("reason", "")}
    m.pop("plan", None)
    return True


def commissioning_rows(m: dict) -> list[dict]:
    rows = [{"name": s, "status": "passed", "runtime": 1.5} for s in COMMISSION_SCRIPTS]
    if (m.get("hw") or {}).get("gpu"):
        # The inventory script passes with whatever it finds: MAAS does not know how many GPUs the server should have.
        found = sum(1 for d in m.get("pci_devices", []) if d.get("type") == "gpu")
        rows.append({"name": "50-fixitlab-gpu-check", "status": "passed", "runtime": 6.0, "detail": f"{found} GPU(s) enumerated"})
    return rows


def _fill_inventory(m: dict) -> None:
    from . import baremetal_engine as bm
    host = m.get("hostname") or ""
    pci = bm._build_pci_inventory(host, m.get("gpu_key", ""))
    gone = {f"0000:{0x10 + GPU_SLOTS.index(g):02x}:00.0" for g in (m.get("hw") or {}).get("gpu_missing", [])}
    m["pci_devices"] = [d for d in pci if d["slot"] not in gone]
    m["usb_devices"] = bm._build_usb_inventory(host)
    m["inventory"] = {"dimms": [d["slot"] for d in m["hw"]["dimms"]], "disks": [d["name"] for d in m["hw"]["disks"]]}
    if not m.get("ip"):
        m["ip"] = f"10.10.20.{10 + int(m.get('id') or 0)}"
    cfg = m.get("storage_cfg") or {}
    if cfg.get("layout") in (None, "", "blank"):
        pass
    sync_views(m)


# ── ipmitool ─────────────────────────────────────────────────────────────────

def _fmt_user_list(bmc: dict) -> str:
    rows = ["ID  Name\t     Callin  Link Auth\tIPMI Msg   Channel Priv Limit"]
    for u in bmc["users"]:
        rows.append(f"{u['id']:<3} {u['name']:<16} {'true' if u['callin'] else 'false':<7} {'true' if u['callin'] else 'false':<4} "
                    f"{'true' if u['ipmi'] else 'false':<7}  {PRIV_NAME.get(u['priv'], 'NO ACCESS')}")
    return "\n".join(rows)


def ipmitool(state: dict, m: dict, command: str) -> tuple[int, str]:
    """A small ipmitool: `ipmitool -I lanplus -H <bmc> -U <user> -P <pw> [-L <level>] <subcommand>`."""
    try:
        argv = shlex.split(command)
    except ValueError:
        return 1, "ipmitool: unbalanced quotes"
    if not argv or argv[0] != "ipmitool":
        return 127, f"{argv[0] if argv else ''}: command not found (this console runs ipmitool)"
    argv = argv[1:]
    opts = {"-I": "open", "-H": "", "-U": "", "-P": "", "-L": "ADMINISTRATOR"}
    i = 0
    while i < len(argv) and argv[i].startswith("-"):
        flag = argv[i]
        if flag in opts and i + 1 < len(argv):
            opts[flag] = argv[i + 1]
            i += 2
        else:
            i += 1
    sub = argv[i:]
    bmc = m["bmc"]
    if opts["-I"] == "open" or not opts["-H"]:
        return 1, ("Could not open device at /dev/ipmi0 or /dev/ipmi/0 or /dev/ipmidev/0: No such file or directory\n"
                   "(this console is the MAAS region host: reach the BMC with -I lanplus -H <bmc address> -U <user> -P <password>)")
    if opts["-I"] not in ("lan", "lanplus"):
        return 1, f"Invalid interface: {opts['-I']}"
    if opts["-H"] != bmc.get("address"):
        return 1, f"Error: Unable to establish IPMI v2 / RMCP+ session ({opts['-H']}: no route to host)"
    level = PRIV.get(opts["-L"].upper())
    if level is None:
        return 1, f"Invalid privilege level: {opts['-L']}"
    ok, why = _auth(bmc, opts["-U"], opts["-P"], level, protocol="ipmi")
    if not ok:
        return 1, "Error: " + (why if "Unable" in why or "RMCP+" in why else f"Unable to establish IPMI v2 / RMCP+ session ({why})")
    me = bmc_user(bmc, opts["-U"])
    session_priv = min(level, me["priv"])
    if not sub:
        return 0, "ipmitool: no command given"
    cmd = " ".join(sub).lower()
    bmc.setdefault("cmdlog", []).append({"cmd": " ".join(sub), "user": opts["-U"], "priv": session_priv})
    del bmc["cmdlog"][:-100]
    if sub[0].lower() == "chassis":
        if len(sub) >= 3 and sub[1].lower() == "power":
            verb = sub[2].lower()
            if verb == "status":
                return 0, f"Chassis Power is {m.get('power', 'off')}"
            if verb not in ("on", "off", "cycle", "reset", "soft"):
                return 1, f"Invalid chassis power command: {verb}"
            if session_priv < 3:
                return 1, "Error: Insufficient privilege level for chassis power control"
            if verb in ("on", "cycle", "reset"):
                m["power"] = "on"
            else:
                m["power"] = "off"
            return 0, f"Chassis Power Control: {verb.capitalize()}" if verb != "cycle" else "Chassis Power Control: Cycle"
        if len(sub) >= 3 and sub[1].lower() == "bootdev":
            if session_priv < 3:
                return 1, "Error: Insufficient privilege level"
            dev = sub[2].lower()
            if dev not in ("pxe", "disk", "cdrom", "bios"):
                return 1, f"Invalid bootdev: {dev}"
            bmc["boot_flag"] = dev
            return 0, f"Set Boot Device to {dev}"
        if cmd == "chassis bootparam get 5":
            label = {"pxe": "Force PXE", "disk": "Force Boot from default Hard-Drive", "cdrom": "Force Boot from CD/DVD",
                     "bios": "Force Boot into BIOS Setup"}.get(bmc.get("boot_flag"), "No override")
            return 0, f"Boot parameter version: 1\nBoot parameter 5 is valid/unlocked\n Boot Flags :\n   - Boot Device Selector : {label}"
        if len(sub) >= 2 and sub[1].lower() == "status":
            return 0, f"System Power         : {m.get('power', 'off')}\nPower Overload       : false\nPower Control Fault  : false"
        return 1, "Usage: chassis power|bootdev|bootparam get 5|status"
    if sub[0].lower() == "lan" and len(sub) >= 2 and sub[1].lower() == "print":
        return 0, (f"Set in Progress         : Set Complete\nIP Address Source       : Static Address\nIP Address              : {bmc['address']}\n"
                   f"Subnet Mask             : 255.255.255.0\nDefault Gateway IP      : 10.20.0.1\nAuth Type Enable        : Callback : MD5\n"
                   f"                        : User     : MD5\n                        : Operator : MD5\n                        : Admin    : MD5\n"
                   f"RMCP+ Cipher Suites     : 3,17")
    if sub[0].lower() == "mc" and len(sub) >= 2 and sub[1].lower() == "info":
        return 0, (f"Device ID                 : 32\nIPMI Version              : {bmc['ipmi_version']}\nManufacturer Name         : {bmc.get('vendor', 'Generic')}\n"
                   f"Additional Device Support :\n    Sensor Device\n    SDR Repository Device\n    SEL Device\n    FRU Inventory Device")
    if sub[0].lower() == "user":
        return _ipmi_user(bmc, sub[1:], session_priv)
    if sub[0].lower() == "channel":
        return _ipmi_channel(bmc, sub[1:], session_priv)
    if sub[0].lower() == "sel":
        if len(sub) >= 2 and sub[1].lower() in ("list", "elist"):
            sel = bmc.get("sel", [])
            if not sel:
                return 0, "SEL has no entries"
            return 0, "\n".join(f"{e['id']:>4} | {e['date']} | {e['time']} UTC | {e['sensor']} | {e['event']} | {e['direction']}"
                                for e in sel)
        if len(sub) >= 2 and sub[1].lower() == "clear":
            if session_priv < 3:
                return 1, "Error: Insufficient privilege level"
            bmc["sel"] = []
            m["marks"]["sel_cleared"] = next_seq(state)
            # A fault that is still present is asserted again straight away.
            for f in m["hw"]["fans"]:
                if f["status"] != "ok":
                    add_sel(m, f"Fan #{0x2f + int(f['id'][3:]):#04x}", "Lower Critical going low", "Asserted")
            for d in m["hw"]["dimms"]:
                if d["status"] == "failed":
                    add_sel(m, f"Memory DIMM_{d['slot']}", "Uncorrectable ECC", "Asserted")
            return 0, "Clearing SEL.  Please allow a few seconds to erase."
        return 1, "Usage: sel list|elist|clear"
    if sub[0].lower() in ("sdr", "sensor"):
        kind = sub[2] if len(sub) >= 3 and sub[1].lower() == "type" else ""
        lines = sdr_lines(m, kind)
        return 0, "\n".join(lines) if lines else f"Invalid sensor type: {kind}"
    return 1, f"Invalid command: {' '.join(sub)}"


def _ipmi_user(bmc: dict, a: list[str], session_priv: int) -> tuple[int, str]:
    if not a:
        return 1, "usage: user summary|list|set|enable|disable|priv|test"
    verb = a[0].lower()
    if verb in ("list", "summary"):
        return 0, _fmt_user_list(bmc)
    if session_priv < 4:
        return 1, "Error: user administration needs an ADMINISTRATOR session (use -L ADMINISTRATOR with an administrator account)"
    try:
        if verb == "set" and a[1].lower() == "password":
            u = next((x for x in bmc["users"] if x["id"] == int(a[2])), None)
            if not u:
                return 1, f"Unknown user id {a[2]}"
            if len(a) < 4 or not a[3]:
                return 1, "Password may not be empty"
            u["pw"] = a[3]
            return 0, f"Set User Password command successful (user {u['id']})"
        if verb == "set" and a[1].lower() == "name":
            u = next((x for x in bmc["users"] if x["id"] == int(a[2])), None)
            if not u:
                return 1, f"Unknown user id {a[2]}"
            u["name"] = a[3]
            return 0, f"Set User Name command successful (user {u['id']}, {a[3]})"
        if verb in ("enable", "disable"):
            u = next((x for x in bmc["users"] if x["id"] == int(a[1])), None)
            if not u:
                return 1, f"Unknown user id {a[1]}"
            u["enabled"] = verb == "enable"
            return 0, ""
        if verb == "priv":
            u = next((x for x in bmc["users"] if x["id"] == int(a[1])), None)
            if not u:
                return 1, f"Unknown user id {a[1]}"
            lvl = int(a[2])
            if lvl not in PRIV_NAME:
                return 1, f"Invalid privilege level {lvl}"
            u["priv"] = lvl
            return 0, f"Set Privilege Level command successful (user {u['id']})"
    except (IndexError, ValueError):
        return 1, "ipmitool: bad arguments"
    return 1, f"Invalid user command: {verb}"


def _ipmi_channel(bmc: dict, a: list[str], session_priv: int) -> tuple[int, str]:
    if len(a) >= 2 and a[0].lower() == "getaccess":
        u = next((x for x in bmc["users"] if str(x["id"]) == a[-1]), None)
        if not u:
            return 1, "Unknown user"
        return 0, (f"Maximum User IDs     : 15\nEnabled User IDs     : 3\n\nUser ID              : {u['id']}\nUser Name            : {u['name']}\n"
                   f"Fixed Name           : No\nAccess Available     : call-in / callback\nLink Authentication  : {'enabled' if u['callin'] else 'disabled'}\n"
                   f"IPMI Messaging       : {'enabled' if u['ipmi'] else 'disabled'}\nPrivilege Level      : {PRIV_NAME.get(u['priv'], 'NO ACCESS')}")
    if len(a) >= 3 and a[0].lower() == "setaccess":
        if session_priv < 4:
            return 1, "Error: needs an ADMINISTRATOR session"
        u = next((x for x in bmc["users"] if str(x["id"]) == a[2]), None)
        if not u:
            return 1, "Unknown user"
        for kv in a[3:]:
            k, _, v = kv.partition("=")
            on = v.lower() == "on"
            if k == "callin":
                u["callin"] = on
            elif k == "ipmi":
                u["ipmi"] = on
            elif k == "privilege":
                try:
                    u["priv"] = int(v)
                except ValueError:
                    return 1, f"Invalid privilege {v}"
        return 0, f"Set Channel Access for user {u['id']}"
    return 1, "usage: channel getaccess <chan> <uid> | setaccess <chan> <uid> callin=on ipmi=on link=on privilege=3"


# ── storage and network operations ───────────────────────────────────────────

def apply_layout(m: dict, layout: str) -> tuple[bool, str]:
    layout = (layout or "flat").lower()
    if layout not in ("flat", "lvm", "bcache", "blank"):
        return False, f"Unknown storage layout {layout!r} (flat|lvm|bcache|blank)"
    boot = m["hw"]["disks"][0]["name"]
    if layout == "blank":
        m["storage_cfg"] = {"layout": "blank", "boot_disk": boot, "efi": False, "raids": [], "mounts": {}}
    else:
        m["storage_cfg"] = {"layout": layout, "boot_disk": boot, "efi": True, "raids": [], "mounts": {"/": boot, "/boot/efi": boot}}
    sync_views(m)
    return True, f"storage layout {layout} applied"


def storage_op(m: dict, op: str, p: dict) -> tuple[bool, str]:
    cfg = m.setdefault("storage_cfg", {"layout": "flat", "boot_disk": "sda", "efi": True, "raids": [], "mounts": {}})
    hw = m["hw"]
    names = {d["name"] for d in hw["disks"]}
    if op == "create_raid":
        level = int(p.get("level") or 0)
        devs = p.get("devices") or []
        if isinstance(devs, str):
            devs = [d.strip() for d in devs.split(",") if d.strip()]
        if level not in RAID_MIN:
            return False, f"RAID level {level} is not supported (0, 1, 5, 6, 10)"
        if not set(devs) <= names:
            return False, "Unknown disk in the member list"
        used = {d for r in cfg["raids"] for d in r["devices"]}
        busy = [d for d in devs if d in used or d == cfg.get("boot_disk")]
        if busy:
            return False, f"{', '.join(busy)} is already in use (boot disk or another RAID)"
        if len(devs) < RAID_MIN[level]:
            return False, f"RAID {level} needs at least {RAID_MIN[level]} devices"
        name = p.get("name") or f"md{len(cfg['raids'])}"
        if any(r["name"] == name for r in cfg["raids"]):
            return False, f"{name} already exists"
        size = {d["name"]: d["size_gb"] for d in hw["disks"]}
        smallest = min(size[d] for d in devs)
        usable = {0: smallest * len(devs), 1: smallest, 5: smallest * (len(devs) - 1), 6: smallest * (len(devs) - 2),
                  10: smallest * len(devs) // 2}[level]
        cfg["raids"].append({"name": name, "level": level, "devices": list(devs), "size_gb": usable})
        cfg["layout"] = "custom"
        sync_views(m)
        return True, f"{name}: RAID {level} created from {', '.join(devs)} ({usable} GB usable)"
    if op == "delete_raid":
        name = p.get("name")
        before = len(cfg["raids"])
        cfg["raids"] = [r for r in cfg["raids"] if r["name"] != name]
        cfg["mounts"] = {mp: d for mp, d in cfg["mounts"].items() if d != name}
        sync_views(m)
        return (before != len(cfg["raids"])), (f"{name} removed" if before != len(cfg["raids"]) else f"{name} not found")
    if op == "format":
        dev, mp, fs = p.get("device"), (p.get("mount") or "").strip(), (p.get("fs") or "ext4").lower()
        raid_names = {r["name"] for r in cfg["raids"]}
        if dev not in names | raid_names:
            return False, f"Unknown device {dev}"
        if fs not in ("ext4", "xfs", "btrfs", "vfat"):
            return False, f"Unsupported filesystem {fs}"
        if not mp.startswith("/"):
            return False, "Mount point must be an absolute path"
        if mp in ("/", "/boot/efi"):
            return False, f"{mp} belongs to the boot disk layout; apply a layout to change it"
        if dev in {r["devices"][i] for r in cfg["raids"] for i in range(len(r["devices"]))}:
            return False, f"{dev} is a RAID member; format the RAID device instead"
        if dev == cfg.get("boot_disk"):
            return False, f"{dev} is the boot disk"
        if mp in cfg["mounts"]:
            return False, f"{mp} is already mounted from {cfg['mounts'][mp]}"
        cfg["mounts"][mp] = dev
        cfg.setdefault("fs", {})[dev] = fs
        sync_views(m)
        return True, f"{dev} formatted {fs} and mounted at {mp}"
    if op == "unmount":
        mp = p.get("mount")
        if mp in ("/", "/boot/efi") or mp not in cfg["mounts"]:
            return False, f"Cannot remove {mp}"
        cfg["mounts"].pop(mp)
        sync_views(m)
        return True, f"{mp} removed"
    return False, f"Unknown storage operation {op!r}"


def iface_edit(state: dict, m: dict, p: dict) -> tuple[bool, str]:
    ifaces = m["interfaces"]
    i = next((x for x in ifaces if x["name"] == p.get("iface")), None)
    if not i:
        return False, f"Interface {p.get('iface')} not found"
    if p.get("vlan"):
        if not vlan(state, p["vlan"]):
            return False, f"VLAN {p['vlan']} not found"
        i["vlan"] = p["vlan"]
        sn = subnet_for_vlan(state, p["vlan"])
        i["subnet"] = sn["cidr"] if sn else ""
    mode = p.get("ip_mode")
    if mode:
        if mode not in ("auto", "static", "dhcp", "unconfigured"):
            return False, "IP mode must be auto, static, dhcp or unconfigured"
        i["ip_mode"] = mode
        if mode == "static":
            ip = (p.get("ip") or "").strip()
            try:
                ipaddress.ip_address(ip)
            except ValueError:
                return False, "A static interface needs a valid IP address"
            i["ip"] = ip
        else:
            i.pop("ip", None)
    return True, f"{i['name']} updated"


def bond_create(m: dict, p: dict) -> tuple[bool, str]:
    names = p.get("interfaces") or ["eth0", "eth1"]
    if isinstance(names, str):
        names = [n.strip() for n in names.split(",") if n.strip()]
    ifaces = m["interfaces"]
    members = [i for i in ifaces if i["name"] in names]
    if len(members) < 2:
        return False, "A bond needs at least two interfaces"
    if any(i.get("bond") for i in members):
        return False, "An interface is already part of a bond"
    mode = (p.get("mode") or "balance-rr").lower()
    if mode not in ("balance-rr", "active-backup", "balance-xor", "broadcast", "802.3ad", "balance-tlb", "balance-alb"):
        return False, f"Unknown bond mode {mode}"
    name = p.get("name") or "bond0"
    if any(i["name"] == name for i in ifaces):
        return False, f"Interface {name} already exists"
    for x in members:
        x["bond"] = name
        x["ip_mode"] = "unconfigured"
        x["is_boot"] = False
    row = {"name": name, "mac": members[0]["mac"], "link": "up", "vlan": members[0]["vlan"], "fabric": "fabric-0",
           "subnet": members[0].get("subnet", ""), "ip_mode": "unconfigured", "link_speed": members[0].get("link_speed", 1000),
           "is_boot": True, "bond_members": [x["name"] for x in members], "bond_mode": mode,
           "bond_lacp_rate": p.get("lacp_rate") or "fast", "bond_xmit_hash": p.get("xmit_hash") or "layer2",
           "driver": "bond"}
    ifaces.append(row)
    return True, f"{name} created ({mode}) from {', '.join(names)}"


def vlan_iface_add(state: dict, m: dict, p: dict) -> tuple[bool, str]:
    parent = next((i for i in m["interfaces"] if i["name"] == p.get("parent")), None)
    if not parent:
        return False, f"Parent interface {p.get('parent')} not found"
    v = vlan(state, p.get("vlan", ""))
    if not v:
        return False, f"VLAN {p.get('vlan')} not found"
    name = f"{parent['name']}.{v['vid']}"
    if any(i["name"] == name for i in m["interfaces"]):
        return False, f"{name} already exists"
    sn = subnet_for_vlan(state, v["name"])
    row = {"name": name, "mac": parent["mac"], "link": "up", "vlan": v["name"], "fabric": "fabric-0",
           "subnet": sn["cidr"] if sn else "", "ip_mode": "unconfigured", "link_speed": parent.get("link_speed", 1000),
           "is_boot": False, "parent": parent["name"], "vid": v["vid"], "driver": "vlan"}
    m["interfaces"].append(row)
    if p.get("ip_mode"):
        ok, why = iface_edit(state, m, {"iface": name, "ip_mode": p["ip_mode"], "ip": p.get("ip", "")})
        if not ok:
            m["interfaces"].remove(row)
            return False, why
    return True, f"{name} created on {parent['name']}"
