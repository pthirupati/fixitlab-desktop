"""Dell-style field-support model for the DCIM twin: parts with serials, ePSA-style diagnostics, firmware compatibility,
iDRAC management-network reachability and CMDB reconciliation.

Everything here is a pure function of the live engine state (`state` is the engine's session dict). Nothing is random:
a diagnostic result is computed from the part and sensor state, reachability from the iDRAC network settings, and a CMDB
drift list from the difference between what the iDRAC "discovers" and what the CMDB record says.

SIMULATED. "ePSA", "iDRAC", "Lifecycle Controller" and "ProSupport" name the *workflow shape* only. Version numbers,
update-path rules, finding codes (prefixed SIM-) and part numbers are training-model values, not Dell data, and nothing
here was compared with real Dell hardware or Dell's support process.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re

# ── identity helpers ────────────────────────────────────────────────────────

_B36 = "0123456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def stable_tag(seed: str) -> str:
    """Deterministic 7-character Dell-style service tag (the engine's own tags use hash(), which varies per process)."""
    digest = hashlib.blake2b(f"tag|{seed}".encode(), digest_size=8).digest()
    n = int.from_bytes(digest, "big")
    out = ""
    for _ in range(7):
        n, r = divmod(n, len(_B36))
        out += _B36[r]
    return out


def part_serial(tag: str, part_id: str, generation: str) -> str:
    digest = hashlib.blake2b(f"{tag}|{part_id}|{generation}".encode(), digest_size=6).hexdigest().upper()
    return f"CN{digest[:10]}"


def vtuple(version: str | None) -> tuple:
    nums = re.findall(r"\d+", str(version or ""))
    return tuple(int(n) for n in nums) or (0,)


def next_seq(state: dict) -> int:
    sup = state.setdefault("support", {})
    sup["seq"] = int(sup.get("seq") or 0) + 1
    return sup["seq"]


def state_support(state: dict) -> dict:
    sup = state.setdefault("support", {})
    sup.setdefault("seq", 0)
    sup.setdefault("cases", [])
    sup.setdefault("refusals", [])
    sup.setdefault("epsa_count", 0)
    mgmt = sup.setdefault("mgmt", {})
    mgmt.setdefault("subnet", "10.90.0.0/24")
    mgmt.setdefault("gateway", "10.90.0.1")
    mgmt.setdefault("port_vlan", {})
    mgmt.setdefault("default_vlan", 90)
    mgmt.setdefault("jump_host", "10.10.5.20 (NOC jump host, routed via 10.90.0.1)")
    return sup


def srv_support(srv: dict) -> dict:
    sup = srv.setdefault("support", {})
    sup.setdefault("probes", [])
    sup.setdefault("epsa_runs", [])
    sup.setdefault("fw_log", [])
    sup.setdefault("mgmt_cable", "seated")
    sup.setdefault("bmc_state", "ok")
    return sup


# ── parts registry ──────────────────────────────────────────────────────────

PART_NUMBERS = {"psu": "SIM-PSU-1400W-AC", "fan": "SIM-FAN-HS-6038", "dimm": "SIM-DIMM-32G-DDR5-RDIMM",
                "disk": "SIM-HDD-4TB-SAS-12G", "nic": "SIM-NIC-25G-2P"}
HOT_SWAP = {"psu": True, "fan": True, "disk": True, "dimm": False, "nic": False}
SHIPPED_FW = {"nic": "20.28.2"}  # a replacement NIC ships with firmware older than the fleet baseline
BASELINE = {"BIOS": "2.12.0", "BMC": "6.10.30.00", "RAID": "51.16.0-4076", "NIC": "22.31.6"}
KIND_COMPONENT = {"psu": "power", "fan": "fan", "dimm": "dimm", "disk": "disk", "nic": "nic"}


def _add_part(parts: dict, tag: str, pid: str, kind: str, fw: str | None = None) -> None:
    parts[pid] = {"id": pid, "kind": kind, "serial": part_serial(tag, pid, "factory"), "part_number": PART_NUMBERS[kind],
                  "fw": fw, "hot_swap": HOT_SWAP[kind], "origin": "factory", "installed_seq": 0, "health": "healthy"}


def ensure_parts(srv: dict) -> dict:
    sup = srv_support(srv)
    parts = sup.setdefault("parts", {})
    if parts:
        return parts
    tag = srv.get("service_tag") or srv.get("id") or "UNKNOWN"
    hw = srv.get("hardware") or {}
    for p in hw.get("psus") or []:
        _add_part(parts, tag, p["id"], "psu")
    for f in hw.get("fans") or []:
        _add_part(parts, tag, f["id"], "fan")
    for slot in (srv.get("motherboard") or {}).get("dimm_slots") or []:
        if slot.get("populated"):
            _add_part(parts, tag, slot["id"], "dimm")
    for d in (srv.get("raid") or {}).get("physical_disks") or []:
        _add_part(parts, tag, d["id"], "disk", fw="DA09")
    _add_part(parts, tag, "NIC1", "nic", fw=BASELINE["NIC"])
    return parts


def reset_parts(srv: dict) -> dict:
    srv_support(srv).pop("parts", None)
    return ensure_parts(srv)


def part_health(srv: dict, part: dict) -> tuple[str, str]:
    """('healthy'|'degraded'|'failed', detail) read from the live hardware state, never from a stored verdict."""
    kind, pid = part["kind"], part["id"]
    hw = srv.get("hardware") or {}
    if kind == "psu":
        p = next((x for x in hw.get("psus") or [] if x.get("id") == pid), {})
        if p.get("status") == "failed":
            return "failed", f"{pid}: no output, input power fault"
    elif kind == "fan":
        f = next((x for x in hw.get("fans") or [] if x.get("id") == pid), {})
        if f.get("status") == "failed" or int(f.get("rpm") or 1) == 0:
            return "failed", f"{pid}: 0 RPM"
        if f.get("status") == "degraded" or int(f.get("rpm") or 9999) < 3000:
            return "degraded", f"{pid}: {f.get('rpm')} RPM, below the 3000 RPM floor"
    elif kind == "dimm":
        s = next((x for x in (srv.get("motherboard") or {}).get("dimm_slots") or [] if x.get("id") == pid), {})
        ecc = int(s.get("ecc_corrections_24h") or 0)
        if s.get("status") == "failed":
            return "failed", f"DIMM {pid}: uncorrectable memory error"
        if s.get("status") == "degraded" or ecc >= 1000:
            return "failed", f"DIMM {pid}: {ecc} correctable ECC errors in 24h (threshold 1000)"
        if ecc >= 100:
            return "degraded", f"DIMM {pid}: {ecc} correctable ECC errors in 24h"
    elif kind == "disk":
        d = next((x for x in (srv.get("raid") or {}).get("physical_disks") or [] if x.get("id") == pid), {})
        if d.get("status") == "failed":
            return "failed", f"{pid}: {d.get('smart') or 'drive failed'}"
        if str(d.get("smart") or "OK") not in ("OK", "Replaced"):
            return "degraded", f"{pid}: SMART {d.get('smart')}"
    elif kind == "nic":
        if part.get("health") == "failed":
            return "failed", "NIC1: adapter not responding on PCIe"
    return "healthy", ""


def sync_components(srv: dict) -> None:
    """Keep the legacy per-component pills in step with the per-part health the support workflow reads."""
    comps = srv.setdefault("components", {})
    parts = ensure_parts(srv)
    for kind, comp in KIND_COMPONENT.items():
        states = [part_health(srv, p)[0] for p in parts.values() if p["kind"] == kind]
        if states:
            comps[comp] = "failed" if "failed" in states else "degraded" if "degraded" in states else "healthy"


def mark_part_healthy(srv: dict, part: dict) -> None:
    """Apply a physical swap to the hardware the rest of the engine reads (PSU/fan lists, DIMM slots, RAID members)."""
    kind, pid = part["kind"], part["id"]
    hw = srv.get("hardware") or {}
    if kind == "psu":
        for p in hw.get("psus") or []:
            if p.get("id") == pid:
                p["status"] = "healthy"
    elif kind == "fan":
        for i, f in enumerate(hw.get("fans") or [], 1):
            if f.get("id") == pid:
                f["status"], f["rpm"] = "healthy", 7200 + i * 50
        from .datacenter_facility_ops import apply_fan_thermal
        apply_fan_thermal(srv)
    elif kind == "dimm":
        for s in (srv.get("motherboard") or {}).get("dimm_slots") or []:
            if s.get("id") == pid:
                s["status"], s["ecc_corrections_24h"] = "healthy", 0
                s["replacements"] = int(s.get("replacements") or 0) + 1
                s["clips_locked"] = True
    elif kind == "disk":
        raid = srv.get("raid") or {}
        disk = next((d for d in raid.get("physical_disks") or [] if d.get("id") == pid), None)
        if disk is not None:
            disk.update(status="online", smart="OK", wear_pct=0, temp_c=31)
            vd = next((v for v in raid.get("virtual_disks") or []
                       if pid in (v.get("members") or []) and v.get("status") == "degraded"), None)
            if vd is not None:  # a new member in a degraded set: the controller starts rebuilding onto it
                disk["status"] = "rebuilding"
                vd["status"] = "rebuilding"
                vd["rebuild_pct"] = max(5, int(vd.get("rebuild_pct") or 0) or 8)
                vd.pop("rebuild_target", None)
                raid.setdefault("operations", []).insert(0, {"op": "rebuild_start", "detail": f"{vd['id']} onto new {pid}"})
    elif kind == "nic":
        part["health"] = "healthy"


# ── ePSA-style diagnostics ──────────────────────────────────────────────────

SUITE_KINDS = {
    "Quick": {"psu", "fan", "dimm", "disk", "nic", "raid", "thermal"},
    "Burn-In": {"psu", "fan", "dimm", "disk", "nic", "raid", "thermal"},
    "Memory": {"dimm"}, "Storage": {"disk", "raid"}, "Power": {"psu"}, "Thermal": {"fan", "thermal"},
    "Network": {"nic"}, "PCIe": {"nic", "raid"}, "CPU": {"thermal"},
}


def run_epsa(state: dict, srv: dict, suite: str) -> dict:
    """Compute an ePSA-style report from the real hardware state. The host must be powered on (it is booted into the
    pre-boot test environment). PASS only when nothing in the suite's scope is wrong."""
    kinds = SUITE_KINDS[suite]
    parts = ensure_parts(srv)
    findings: list[dict] = []
    tested: list[dict] = []
    for p in parts.values():
        if p["kind"] not in kinds:
            continue
        tested.append({"part": p["id"], "serial": p["serial"]})
        status, detail = part_health(srv, p)
        if status != "healthy":
            findings.append({"part": p["id"], "serial": p["serial"], "kind": p["kind"],
                             "code": f"SIM-{p['kind'].upper()}-{'FAIL' if status == 'failed' else 'WARN'}",
                             "status": "FAIL" if status == "failed" else "WARN", "detail": detail})
    if "nic" in kinds:
        nic = parts.get("NIC1")
        if nic and nic.get("fw") and vtuple(nic["fw"]) < vtuple(BASELINE["NIC"]):
            findings.append({"part": "NIC1", "serial": nic["serial"], "kind": "nic", "code": "SIM-NIC-FW", "status": "WARN",
                             "detail": f"NIC firmware {nic['fw']} is below the supported level {BASELINE['NIC']}: link may flap"})
        for c in (srv.get("hardware") or {}).get("cables") or []:
            if c.get("port") == "eth0" and c.get("status") != "seated":
                findings.append({"part": None, "serial": None, "kind": "cable", "code": "SIM-LINK-DOWN", "status": "FAIL",
                                 "detail": f"eth0 link down: cable {c.get('id')} is {c.get('status')}"})
    if "raid" in kinds:
        for vd in (srv.get("raid") or {}).get("virtual_disks") or []:
            if vd.get("status") not in ("optimal", None):
                findings.append({"part": None, "serial": None, "kind": "raid", "code": "SIM-VD-DEGRADED", "status": "WARN",
                                 "detail": f"virtual disk {vd.get('id')} is {vd.get('status')}"})
    if "thermal" in kinds:
        s = (srv.get("bmc") or {}).get("sensors") or {}
        hot = max(float(s.get("cpu1_c") or 0), float(s.get("cpu2_c") or 0))
        if hot >= 85:
            findings.append({"part": None, "serial": None, "kind": "thermal", "code": "SIM-THERM-FAIL", "status": "FAIL",
                             "detail": f"CPU at {hot:.0f} C (critical at 85 C)"})
        elif hot >= 70:
            findings.append({"part": None, "serial": None, "kind": "thermal", "code": "SIM-THERM-WARN", "status": "WARN",
                             "detail": f"CPU at {hot:.0f} C (warning at 70 C)"})
    result = "FAIL" if any(f["status"] == "FAIL" for f in findings) else "WARN" if findings else "PASS"
    sup = state_support(state)
    sup["epsa_count"] += 1
    ssup = srv_support(srv)
    report = {"id": f"EPSA-{sup['epsa_count']:04d}", "seq": next_seq(state), "suite": suite, "result": result,
              "findings": findings, "tested": tested, "service_tag": srv.get("service_tag"),
              "note": "Simulated diagnostic computed from the twin's hardware state."}
    ssup["epsa_runs"].insert(0, report)
    del ssup["epsa_runs"][12:]
    return report


# ── firmware catalogue and compatibility ────────────────────────────────────

FW_VERSIONS = {
    "BMC": ["5.10.50.00", "6.00.10.00", "6.10.30.00", "7.00.00.00"],
    "BIOS": ["2.12.0", "2.13.1", "2.14.0"],
    "RAID": ["51.14.0-3900", "51.16.0-4076", "52.22.0-4606"],
    "NIC": ["20.28.2", "22.31.6", "22.38.1"],
}
# component -> version -> (prerequisite component, minimum version)
FW_REQUIRES = {
    "BIOS": {"2.13.1": ("BMC", "6.00.10.00"), "2.14.0": ("BMC", "6.10.30.00")},
    "RAID": {"52.22.0-4606": ("BIOS", "2.13.1")},
    "NIC": {"22.38.1": ("BIOS", "2.13.1")},
}
HOST_SIDE = {"BIOS", "RAID", "NIC"}  # applied through a host reboot; the BMC updates in place


def current_fw(srv: dict, component: str) -> str | None:
    if component == "BIOS":
        return (srv.get("bios") or {}).get("version") or srv.get("firmware_version")
    if component == "BMC":
        return (srv.get("bmc") or {}).get("firmware")
    if component == "RAID":
        return (srv.get("raid") or {}).get("firmware")
    if component == "NIC":
        return (ensure_parts(srv).get("NIC1") or {}).get("fw")
    return None


def below_baseline(srv: dict) -> list[dict]:
    out = []
    for comp, floor in BASELINE.items():
        cur = current_fw(srv, comp)
        if cur is not None and vtuple(cur) < vtuple(floor):
            out.append({"component": comp, "current": cur, "baseline": floor})
    return out


def check_firmware_update(state: dict, srv: dict, component: str, version: str, method: str,
                          allow_downgrade: bool) -> str | None:
    """None when the update may proceed, otherwise the reason it is refused."""
    if (srv.get("vendor") or "") != "Dell":
        return "this firmware catalogue covers the Dell-style servers only"
    if component not in FW_VERSIONS:
        return f"unknown component {component}: choose one of {', '.join(FW_VERSIONS)}"
    if version not in FW_VERSIONS[component]:
        return f"{version} is not in the catalogue for {component}: available {', '.join(FW_VERSIONS[component])}"
    if method not in ("idrac", "lifecycle_controller"):
        return "method must be idrac (web/Redfish, needs a signed-in session) or lifecycle_controller (crash cart, F10)"
    cur = current_fw(srv, component)
    if cur and vtuple(version) == vtuple(cur):
        return f"{component} is already at {cur}"
    if cur and vtuple(version) < vtuple(cur) and not allow_downgrade:
        return f"{version} is older than the installed {cur}: a downgrade needs allow_downgrade and is not part of a normal update"
    if component in HOST_SIDE and srv.get("power_state") != "on":
        return f"{component} updates are applied during a host reboot: power the host on first"
    if component == "RAID":
        bad = [v.get("id") for v in (srv.get("raid") or {}).get("virtual_disks") or [] if v.get("status") != "optimal"]
        if bad:
            return f"do not flash the RAID controller while {', '.join(bad)} is not optimal: finish the rebuild first"
    req = FW_REQUIRES.get(component, {}).get(version)
    if req and vtuple(current_fw(srv, req[0])) < vtuple(req[1]):
        return f"{component} {version} requires {req[0]} {req[1]} or newer (installed {current_fw(srv, req[0])}): update {req[0]} first"
    if component == "BMC" and vtuple(version) >= (7,) and vtuple(cur) < vtuple("6.10.30.00"):
        return "iDRAC firmware 7.x must be reached through the 6.10.30.00 release: update to 6.10.30.00 first"
    if method == "idrac":
        if not ((srv.get("bmc") or {}).get("session") or {}).get("authenticated"):
            return "sign in to the iDRAC first (bmc_login): the idrac method needs an authenticated session"
        if not bmc_reachability(state, srv)["reachable"]:
            return "the iDRAC is not reachable on the management network: update through the Lifecycle Controller at the crash cart"
    else:
        if (state_support(state).get("crash_cart_asset")) != srv.get("id"):
            return "the Lifecycle Controller needs the crash cart connected to this server"
        if srv.get("power_state") != "on":
            return "power the host on to boot into the Lifecycle Controller"
    return None


def apply_firmware_update(state: dict, srv: dict, component: str, version: str, method: str) -> dict:
    prev = current_fw(srv, component)
    if component == "BIOS":
        bios = srv.setdefault("bios", {})
        bios["version"] = version
        bios["flash_in_progress"] = False
        bios["post_state"] = "idle"  # the host rebooted: POST has to be seen again
        srv["firmware_version"] = version
    elif component == "BMC":
        srv.setdefault("bmc", {})["firmware"] = version
        (srv["bmc"].setdefault("session", {}))["authenticated"] = False  # the iDRAC restarted: sessions end
    elif component == "RAID":
        srv.setdefault("raid", {})["firmware"] = version
    elif component == "NIC":
        ensure_parts(srv)["NIC1"]["fw"] = version
    inv = srv.get("inventory")
    if isinstance(inv, dict):
        inv.setdefault("firmware", {})[{"BIOS": "bios", "BMC": "bmc", "RAID": "raid", "NIC": "nic"}[component]] = version
    seq = next_seq(state)
    entry = {"seq": seq, "component": component, "from": prev, "to": version, "method": method}
    srv_support(srv)["fw_log"].insert(0, entry)
    srv.setdefault("bmc", {}).setdefault("lifecycle_log", []).insert(
        0, {"message": f"{method}: {component} {prev} -> {version}"})
    return entry


# ── iDRAC management network ────────────────────────────────────────────────

def port_vlan(state: dict, srv: dict) -> int:
    mg = state_support(state)["mgmt"]
    return int(mg["port_vlan"].get(srv.get("id"), mg["default_vlan"]))


def _ip(value) -> ipaddress.IPv4Address | None:
    try:
        return ipaddress.IPv4Address(str(value))
    except ValueError:
        return None


def validate_net(ipv4, netmask, gateway, vlan, mode) -> str | None:
    ip = _ip(ipv4)
    if ip is None:
        return f"{ipv4!r} is not a valid IPv4 address"
    try:
        net = ipaddress.IPv4Network(f"{ip}/{netmask}", strict=False)
    except ValueError:
        return f"{netmask!r} is not a valid netmask"
    if net.prefixlen < 31 and ip in (net.network_address, net.broadcast_address):
        return f"{ip} is the network or broadcast address of {net}"
    gw = _ip(gateway)
    if gw is None:
        return f"{gateway!r} is not a valid gateway address"
    if gw not in net or gw == ip:
        return f"gateway {gw} is not a usable address on {net}"
    try:
        v = int(vlan)
    except (TypeError, ValueError):
        return "VLAN ID must be a number"
    if not 0 <= v <= 4094:
        return "VLAN ID must be between 0 and 4094"
    if mode not in ("Dedicated", "Shared"):
        return "NIC selection must be Dedicated or Shared"
    return None


def bmc_reachability(state: dict, srv: dict) -> dict:
    """Can the NOC jump host reach this server's iDRAC? Every check reads the settings; none is a stored flag."""
    mg = state_support(state)["mgmt"]
    net = (srv.get("bmc") or {}).get("network") or {}
    ssup = srv_support(srv)
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("iDRAC responding", ssup.get("bmc_state") != "hung",
        "web service answers" if ssup.get("bmc_state") != "hung" else "iDRAC is hung: no response on any port")
    mode = net.get("mode") or "Dedicated"
    if mode == "Dedicated":
        cable_ok = ssup.get("mgmt_cable") == "seated"
        add("management cable", cable_ok, "dedicated iDRAC port linked" if cable_ok else "dedicated iDRAC port: no link")
    else:
        eth = next((c for c in (srv.get("hardware") or {}).get("cables") or [] if c.get("port") == "eth0"), {})
        add("management cable", eth.get("status", "seated") == "seated", "shared LOM1 link")
    want_vlan = port_vlan(state, srv)
    try:
        have_vlan = int(net.get("vlan"))
    except (TypeError, ValueError):
        have_vlan = -1
    add("VLAN", have_vlan == want_vlan, f"iDRAC tags VLAN {net.get('vlan')}, switch port carries VLAN {want_vlan}")
    subnet = ipaddress.IPv4Network(mg["subnet"])
    ip = _ip(net.get("ipv4"))
    mask_ok = str(net.get("netmask")) == str(subnet.netmask)
    in_subnet = bool(ip and ip in subnet and ip not in (subnet.network_address, subnet.broadcast_address, _ip(mg["gateway"])))
    add("IP and netmask", in_subnet and mask_ok,
        f"{net.get('ipv4')}/{net.get('netmask')} vs management network {mg['subnet']}")
    add("default gateway", str(net.get("gateway")) == mg["gateway"],
        f"gateway {net.get('gateway')}, return path for the jump host needs {mg['gateway']}")
    dup = [o.get("hostname") for o in state.get("servers") or []
           if o.get("id") != srv.get("id") and ((o.get("bmc") or {}).get("network") or {}).get("ipv4") == net.get("ipv4")]
    add("unique IP", not dup, "no other iDRAC uses this address" if not dup else f"address also used by {', '.join(dup)}")
    return {"reachable": all(c["ok"] for c in checks), "checks": checks, "from": mg["jump_host"]}


# ── CMDB reconciliation ─────────────────────────────────────────────────────

def cmdb_parts(srv: dict) -> list[dict]:
    inv = srv.setdefault("inventory", {})
    return inv.setdefault("parts", [])


def seed_cmdb(srv: dict) -> None:
    """Record the discovered parts in the CMDB (what a clean inventory collection leaves behind)."""
    inv = srv.setdefault("inventory", {})
    inv["parts"] = [{"part_id": p["id"], "kind": p["kind"], "serial": p["serial"], "part_number": p["part_number"], "fw": p.get("fw")}
                    for p in ensure_parts(srv).values()]
    inv["recorded_service_tag"] = srv.get("service_tag")


def cmdb_drift(state: dict, srv: dict) -> list[dict]:
    parts = ensure_parts(srv)
    rec = {r.get("part_id"): r for r in cmdb_parts(srv)}
    out = []
    for pid, p in parts.items():
        r = rec.get(pid)
        if r is None:
            out.append({"part_id": pid, "type": "missing_in_cmdb", "discovered": p["serial"], "cmdb": None})
        elif r.get("serial") != p["serial"] or (r.get("fw") or None) != (p.get("fw") or None):
            out.append({"part_id": pid, "type": "serial_mismatch" if r.get("serial") != p["serial"] else "firmware_mismatch",
                        "discovered": p["serial"], "cmdb": r.get("serial"),
                        "discovered_fw": p.get("fw"), "cmdb_fw": r.get("fw")})
    for pid, r in rec.items():
        if pid not in parts:
            out.append({"part_id": pid, "type": "not_discovered", "discovered": None, "cmdb": r.get("serial")})
    inv = srv.get("inventory") or {}
    if inv.get("recorded_service_tag") and inv.get("recorded_service_tag") != srv.get("service_tag"):
        out.append({"part_id": "CHASSIS", "type": "service_tag_mismatch", "discovered": srv.get("service_tag"),
                    "cmdb": inv.get("recorded_service_tag")})
    return out
