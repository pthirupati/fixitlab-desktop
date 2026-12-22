"""Server-hardware labs: failed parts, RAID, BMC/firmware, cabling. Graded on the DCIM twin's component state."""

from __future__ import annotations

from . import datacenter_labs as dl

WEB2 = "srv-r01-u14"


def _psu_setup(state: dict) -> None:
    _clean_floor(state)
    srv = dl.server(state, WEB2)
    hw = srv.setdefault("hardware", {})
    for p in hw.get("psus") or []:
        if p.get("id") == "PSU1":
            p["status"] = "failed"
    srv["components"]["power"] = "failed"
    srv["power_state"] = "off"
    srv["bmc"]["power"] = "off"
    from . import datacenter_engine as eng
    eng._recompute_facility(state)  # the dark server stops drawing load


def _psu_swapped(state: dict) -> tuple[bool, str]:
    srv = dl.server(state, WEB2)
    bad = [p["id"] for p in (srv.get("hardware") or {}).get("psus") or [] if p.get("status") != "healthy"]
    if bad or srv.get("components", {}).get("power") != "healthy":
        return False, f"power supply {', '.join(bad) or 'unit'} in {srv.get('hostname', WEB2)} is still failed — hot-swap it from service mode"
    return True, ""


def _psu_chassis_closed(state: dict) -> tuple[bool, str]:
    if not _psu_swapped(state)[0]:
        return False, "swap the failed power supply first, then close the chassis"
    sm = dl.server(state, WEB2).get("service_mode") or {}
    if sm.get("cover_open") or sm.get("rails_extended"):
        return False, "the chassis is still open or on extended rails — close the cover and retract the rails"
    return True, ""


def _psu_on(state: dict) -> tuple[bool, str]:
    srv = dl.server(state, WEB2)
    if srv.get("power_state") != "on" or (srv.get("bmc") or {}).get("power") != "on":
        return False, f"{srv.get('hostname', WEB2)} is still powered off — power it on from the BMC"
    return True, ""


def _psu_others(state: dict) -> tuple[bool, str]:
    return dl.all_other_servers_up(state, {WEB2})


dl.register(
    "dc-power-supply-replace",
    title="web-prod-02 Is Down After a Power Supply Failure",
    ticket="web-prod-02 (R01-U14) went dark. Its BMC shows PSU1 failed. Replace the power supply and bring the server back without disturbing its neighbours.",
    setup=_psu_setup,
    tasks=[
        ("swap", "Hot-swap the failed power supply PSU1 in web-prod-02",
         "Select web-prod-02 in rack R01, open service mode, extend the rails, open the cover and hot-swap PSU1.", _psu_swapped),
        ("close", "Close the chassis and retract the rails",
         "Service mode: close the cover, then retract the rails. A server cannot run with the cover open.", _psu_chassis_closed),
        ("power", "Power web-prod-02 on from the BMC",
         "Open the BMC tab of web-prod-02, sign in (root / calvin) and press the on power control; confirm the power state is on.", _psu_on),
    ],
    constraints=[_psu_others],
    limitations=["A model of a rack server's power path, not measurements from real hardware; PSU wattage, inrush and firmware negotiation are not modelled.",
                 "Redundancy is simplified: one failed supply takes this server down, and the service panel hot-swaps PSU1 only."],
)


# ── shared helpers for the labs below ───────────────────────────────────────

_POWER_DOWN_MARKS = ("BMC off issued for {i}", "BMC reset issued for {i}", "BMC cycle issued for {i}",
                     "Power cycled {i}", "Service mode disconnect_power on {i}")


def _clean_floor(state: dict) -> None:
    """Start from a healthy hall: the default world has a dead PSU and a dead GPU planted for the legacy lab."""
    from . import datacenter_engine as eng
    for srv in state.get("servers", []):
        for k in srv["components"]:
            srv["components"][k] = "healthy"
        srv["power_state"] = "on"
        srv["bmc"]["power"] = "on"
        hw = srv.get("hardware") or {}
        for key in ("psus", "fans", "storage"):
            for part in hw.get(key) or []:
                part["status"] = "healthy"
        for cable in hw.get("cables") or []:
            cable["status"] = "seated"
    eng._recompute_facility(state)


def _powered_down(state: dict, srv_id: str) -> bool:
    """True when the event log shows the server was shut down, reset or cycled (the log is append-only)."""
    marks = [m.format(i=srv_id) for m in _POWER_DOWN_MARKS]
    return any(any(e.get("message", "").startswith(m) for m in marks) for e in state.get("events") or [])


def _keep_running(srv_id: str):
    def pred(state: dict) -> tuple[bool, str]:
        srv = dl.server(state, srv_id)
        if _powered_down(state, srv_id):
            return False, f"{srv.get('hostname', srv_id)} was shut down, reset or power-cycled — the repair did not need an outage"
        if srv.get("power_state") != "on":
            return False, f"{srv.get('hostname', srv_id)} is powered off — this repair must be done with the server running"
        return True, ""
    return pred


def _others_up(srv_id: str):
    return lambda state: dl.all_other_servers_up(state, {srv_id})


def _sel(srv: dict, *messages: str) -> None:
    sel = srv["bmc"].setdefault("sel", [])
    for m in reversed(messages):
        sel.insert(0, {"time": "2026-10-26T08:00:00Z", "severity": "warning", "message": m})


# ── dc-disk-replacement: degraded RAID5 on db-prod-01 ────────────────────────

DB = "srv-r02-u10"
_ORIG_DATA = ("PD2", "PD3", "PD4")
_SPARE_CANDIDATES = ("PD5", "PD6")


def _pd(i: int, status: str = "online", smart: str = "OK") -> dict:
    return {"id": f"PD{i}", "bay": i, "model": "Seagate Exos 7E10", "size_gb": 4000, "bus": "SAS", "status": status,
            "smart": smart, "temp_c": 36 + i % 3, "wear_pct": 6 + i}


def _disk_setup(state: dict) -> None:
    _clean_floor(state)
    srv = dl.server(state, DB)
    raid = srv["raid"]
    disks = [_pd(i) for i in range(7)]
    disks[3].update(status="failed", smart="Media Error: uncorrectable")
    raid["physical_disks"] = disks
    raid["hot_spares"] = []
    raid["operations"] = []
    raid["virtual_disks"] = [
        {"id": "VD0", "name": "OS", "raid_level": "RAID1", "size_gb": 4000, "members": ["PD0", "PD1"], "status": "optimal",
         "read_policy": "ReadAhead", "write_policy": "WriteBack", "stripe_kb": 64, "rebuild_pct": None},
        {"id": "VD1", "name": "DATA", "raid_level": "RAID5", "size_gb": 8000, "members": list(_ORIG_DATA), "status": "degraded",
         "read_policy": "ReadAhead", "write_policy": "WriteThrough", "stripe_kb": 256, "rebuild_pct": 0},
    ]
    srv["components"]["disk"] = "failed"
    _sel(srv, "Physical drive PD3 (bay 3) failed: uncorrectable media error",
         "Virtual drive VD1 DATA is DEGRADED - no redundancy left", "Unconfigured good drives PD5 and PD6 are present, no hot spare is defined")


def _vd(state: dict, vd_id: str = "VD1") -> dict:
    raid = dl.server(state, DB).get("raid") or {}
    return next((v for v in raid.get("virtual_disks") or [] if v.get("id") == vd_id), {})


def _pds(state: dict) -> dict:
    return {d["id"]: d for d in (dl.server(state, DB).get("raid") or {}).get("physical_disks") or []}


def _disk_spare(state: dict) -> tuple[bool, str]:
    vd, pds = _vd(state), _pds(state)
    for cid in _SPARE_CANDIDATES:
        if pds.get(cid, {}).get("status") in ("hotspare", "rebuilding") or cid in (vd.get("members") or []):
            return True, ""
    return False, "VD1 has no replacement drive: make one of the unconfigured good drives (PD5 or PD6) a hot spare"


def _disk_rebuild(state: dict) -> tuple[bool, str]:
    if not _disk_spare(state)[0]:
        return False, "define a hot spare first, then start the rebuild"
    vd = _vd(state)
    if "PD3" in (vd.get("members") or []) or vd.get("status") not in ("rebuilding", "optimal"):
        return False, "VD1 is still degraded on the failed drive PD3 - rebuild it onto the hot spare from the RAID tab"
    return True, ""


def _disk_optimal(state: dict) -> tuple[bool, str]:
    if not _disk_rebuild(state)[0]:
        return False, "start the rebuild onto the spare first"
    vd, pds = _vd(state), _pds(state)
    if vd.get("status") != "optimal" or any(pds.get(m, {}).get("status") != "online" for m in vd.get("members") or []):
        return False, f"VD1 is {vd.get('status')} ({vd.get('rebuild_pct')}%) - let the rebuild finish; it advances on the live scrape"
    if dl.server(state, DB)["components"].get("disk") != "healthy":
        return False, "the disk component still reads failed"
    return True, ""


def _disk_redundancy(state: dict) -> tuple[bool, str]:
    if not _disk_optimal(state)[0]:
        return False, "finish the rebuild first"
    vd, pds = _vd(state), _pds(state)
    if not any(d.get("status") == "hotspare" and d["id"] not in (vd.get("members") or []) for d in pds.values()):
        return False, "the spare was consumed: define another unconfigured good drive as the new hot spare so the next failure is covered"
    return True, ""


def _disk_untouched(state: dict) -> tuple[bool, str]:
    srv = dl.server(state, DB)
    raid = srv.get("raid") or {}
    vd0 = _vd(state, "VD0")
    if vd0.get("status") != "optimal" or vd0.get("members") != ["PD0", "PD1"]:
        return False, "the healthy OS volume VD0 was altered - only the DATA volume is faulted"
    if not _vd(state):
        return False, "the DATA volume VD1 was deleted - it must be rebuilt, not recreated"
    bad = [o.get("op") for o in raid.get("operations") or [] if o.get("op") in ("delete_vd", "initialize")]
    if bad:
        return False, f"a destructive RAID operation ({bad[0]}) was run - data on the volume would be lost"
    return True, ""


dl.register(
    "dc-disk-replacement",
    title="db-prod-01: DATA Volume Degraded After a Disk Failure",
    ticket="db-prod-01 (R02-U10) lost drive PD3 and its DATA volume VD1 has no redundancy left. Restore redundancy online - the database must keep serving.",
    setup=_disk_setup,
    tasks=[
        ("spare", "Give VD1 a replacement drive: make PD5 or PD6 a hot spare",
         "Select db-prod-01, open the RAID tab and press Hot spare on an unconfigured good drive that is not a member of any volume.", _disk_spare),
        ("rebuild", "Start the rebuild of VD1 onto the spare",
         "RAID tab: on the DATA volume press Rebuild / promote hotspare. The failed member PD3 is swapped for the spare.", _disk_rebuild),
        ("optimal", "Let the rebuild finish: VD1 optimal on healthy members",
         "Keep the RAID tab open; the rebuild advances on the live scrape. VD1 must read optimal with every member online.", _disk_optimal),
        ("coverage", "Restore spare coverage with another hot spare",
         "The first spare is now an array member. Press Hot spare on the other unconfigured good drive.", _disk_redundancy),
    ],
    constraints=[_keep_running(DB), _disk_untouched, _others_up(DB)],
    limitations=["A model of a RAID5 set: rebuild progress is stepped by the live scrape, not by data volume or controller speed, and a physical drive swap is represented by promoting a spare.",
                 "Drive wear, SMART thresholds and rebuild priority are not modelled."],
)


# ── dc-failed-nic-reseat: link down after maintenance on web-prod-01 ────────

WEB1 = "srv-r01-u12"
WEB1_HOST = "web-prod-01"
WEB1_IP = "10.20.1.12"


def _nic_setup(state: dict) -> None:
    _clean_floor(state)
    srv = dl.server(state, WEB1)
    srv["data_ip"] = WEB1_IP
    for c in srv["hardware"]["cables"]:
        if c["id"] in ("NIC1-rear", "FC0"):
            c["status"] = "unseated"
    srv["components"]["nic"] = "failed"
    _sel(srv, "Network adapter port eth1: link down", "Fibre Channel port fc0: loss of signal",
         "Chassis cable-management arm was serviced at 07:40")


def _cables(state: dict) -> list[dict]:
    return (dl.server(state, WEB1).get("hardware") or {}).get("cables") or []


def _nic_data_cable(state: dict) -> tuple[bool, str]:
    bad = [c["id"] for c in _cables(state) if str(c.get("port", "")).startswith("eth") and c.get("status") != "seated"]
    if bad:
        return False, f"the network cable {', '.join(bad)} on web-prod-01 is not seated - plug it back in"
    return True, ""


def _nic_all(state: dict) -> tuple[bool, str]:
    bad = [c["id"] for c in _cables(state) if c.get("status") != "seated"]
    if bad:
        return False, f"cable {', '.join(bad)} on web-prod-01 is still unseated"
    if dl.server(state, WEB1)["components"].get("nic") != "healthy":
        return False, "the NIC component still reads failed"
    return True, ""


def _nic_ping(state: dict) -> tuple[bool, str]:
    if not (_nic_data_cable(state)[0] and _nic_all(state)[0]):
        return False, "reseat every unseated cable first, then verify from the NOC"
    last = ((state.get("network") or {}).get("tools") or {}).get("last_ping") or {}
    if last.get("host") not in (WEB1_HOST, WEB1_IP):
        return False, f"from the MDF network tools, ping web-prod-01 ({WEB1_IP}) and confirm 0% loss"
    if "0% packet loss" not in "\n".join(last.get("lines") or []):
        return False, "the last ping to web-prod-01 lost packets - check the cabling again"
    return True, ""


def _nic_others(state: dict) -> tuple[bool, str]:
    for s in state.get("servers", []):
        if s["id"] == WEB1:
            continue
        if s["components"].get("nic") != "healthy" or any(c.get("status") != "seated" for c in (s.get("hardware") or {}).get("cables") or []):
            return False, f"a cable or NIC on {s.get('hostname')} was disturbed - only web-prod-01 is faulted"
    return True, ""


dl.register(
    "dc-failed-nic-reseat",
    title="web-prod-01 Unreachable After Cable Maintenance",
    ticket="web-prod-01 (R01-U12) dropped off the network after the cable-management arm was serviced. Restore its links without rebooting it.",
    setup=_nic_setup,
    tasks=[
        ("data-link", "Plug the loose network cable back into web-prod-01",
         "Select web-prod-01, open the overview and use the Plug button for the unseated Ethernet cable (NIC1-rear).", _nic_data_cable),
        ("all-links", "Seat every cable and bring the NIC component back to healthy",
         "A second cable (FC0, Fibre Channel) also came loose. Plug it too, or use Reseat cable; the NIC component turns healthy once nothing is unseated.", _nic_all),
        ("verify", "Prove it from the NOC: ping web-prod-01 with 0% loss",
         "Go to the MDF network room, open the ping tool, enter web-prod-01 (or 10.20.1.12) and run ping.", _nic_ping),
    ],
    constraints=[_keep_running(WEB1), _nic_others, _others_up(WEB1)],
    limitations=["Reachability is modelled as power on plus seated Ethernet cables; switch port state, VLANs, LACP and ARP are not modelled in this lab."],
)


# ── dc-fan-thermal-replace: dead fans and CPU throttling on app-prod-01 ──────

APP = "srv-r05-u10"


def _fan_setup(state: dict) -> None:
    from .datacenter_facility_ops import apply_fan_thermal
    _clean_floor(state)
    srv = dl.server(state, APP)
    for f in srv["hardware"]["fans"]:
        if f["id"] in ("FAN2", "FAN5"):
            f["status"], f["rpm"] = "failed", 0
    srv["components"]["fan"] = "failed"
    apply_fan_thermal(srv)
    _sel(srv, "Fan FAN2 failed: 0 RPM", "Fan FAN5 failed: 0 RPM", "CPU1 temperature above upper critical: processor throttling")


def _fan_diag(state: dict) -> tuple[bool, str]:
    if not ((dl.server(state, APP).get("bmc") or {}).get("diagnostics") or {}).get("last_run"):
        return False, "run a hardware diagnostic from the BMC of app-prod-01 to document the fault"
    return True, ""


def _fans_ok(state: dict) -> tuple[bool, str]:
    srv = dl.server(state, APP)
    bad = [f["id"] for f in srv["hardware"]["fans"] if f.get("status") != "healthy"]
    if bad or srv["components"].get("fan") != "healthy":
        return False, f"fan {', '.join(bad) or 'bank'} in app-prod-01 is still failed - replace it"
    return True, ""


def _fan_cool(state: dict) -> tuple[bool, str]:
    if not _fans_ok(state)[0]:
        return False, "replace the failed fans first - the temperatures cannot recover while airflow is missing"
    sensors = dl.server(state, APP)["bmc"]["sensors"]
    if sensors.get("cpu1_c", 99) >= 70 or sensors.get("cpu2_c", 99) >= 70 or sensors.get("exhaust_c", 99) >= 42:
        return False, (f"app-prod-01 still runs hot (CPU1 {sensors.get('cpu1_c')} C, exhaust {sensors.get('exhaust_c')} C) "
                       "- wait for the next live scrape and re-read the BMC sensors")
    return True, ""


def _fan_others_cool(state: dict) -> tuple[bool, str]:
    for s in state.get("servers", []):
        if s["id"] == APP:
            continue
        if any(f.get("status") != "healthy" for f in (s.get("hardware") or {}).get("fans") or []):
            return False, f"a fan on {s.get('hostname')} was disturbed - only app-prod-01 is faulted"
        if s["bmc"]["sensors"].get("cpu1_c", 0) >= 70:
            return False, f"{s.get('hostname')} is running hot - cooling elsewhere in the hall was disturbed"
    return True, ""


dl.register(
    "dc-fan-thermal-replace",
    title="app-prod-01 Is Throttling: Two Chassis Fans Are Dead",
    ticket="app-prod-01 (R05-U10) reports CPU1 over temperature and is throttling. The BMC shows fans at 0 RPM. Fix the cooling without taking the production server down.",
    setup=_fan_setup,
    tasks=[
        ("diagnose", "Run a BMC hardware diagnostic on app-prod-01",
         "Select app-prod-01, open its BMC tab, sign in (root / calvin) and run a diagnostic suite. Read the fan and temperature sensors while you are there.", _fan_diag),
        ("replace", "Replace the failed fans (FAN2 and FAN5)",
         "Overview tab: the Fan component is flagged. Use Replace Fan - fan modules are hot-swap, the server stays up.", _fans_ok),
        ("recover", "Confirm the thermals recover: CPUs under 70 C and exhaust under 42 C",
         "Re-read the BMC sensors after the next live scrape. Airflow is restored once the fan bank is healthy.", _fan_cool),
    ],
    constraints=[_keep_running(APP), _fan_others_cool, _others_up(APP)],
    limitations=["Thermals are a simple offset model (each dead fan adds a fixed rise); airflow, fan curves, throttling and CPU thermal mass are not simulated."],
)


# ── dc-dimm-ecc-replace: failing DIMM in db-prod-01 ──────────────────────────

BAD_SLOT = "C2"


def _dimm_setup(state: dict) -> None:
    _clean_floor(state)
    srv = dl.server(state, DB)
    for slot in srv["motherboard"]["dimm_slots"]:
        if slot["id"] == BAD_SLOT:
            slot.update(status="degraded", ecc_corrections_24h=5214)
        elif slot["id"] == "C1":
            slot["ecc_corrections_24h"] = 3
    srv["components"]["dimm"] = "degraded"
    _sel(srv, "Correctable ECC error threshold exceeded on DIMM C2 (5214 in 24h)",
         "Memory page retirement: 41 pages retired on DIMM C2", "DIMM C2 predictive failure asserted")


def _slot(state: dict, slot_id: str) -> dict:
    return next((d for d in dl.server(state, DB)["motherboard"]["dimm_slots"] if d["id"] == slot_id), {})


def _dimm_replaced(state: dict) -> tuple[bool, str]:
    slot = _slot(state, BAD_SLOT)
    if not slot.get("replacements") or slot.get("status") != "healthy" or slot.get("ecc_corrections_24h"):
        return False, f"DIMM {BAD_SLOT} still shows ECC errors - replace the module (reseating does not cure a failing DIMM)"
    if dl.server(state, DB)["components"].get("dimm") != "healthy":
        return False, "the memory component still reads degraded"
    return True, ""


def _dimm_closed(state: dict) -> tuple[bool, str]:
    if not _dimm_replaced(state)[0]:
        return False, "replace DIMM C2 first, then close the chassis"
    srv = dl.server(state, DB)
    sm = srv.get("service_mode") or {}
    if sm.get("cover_open") or srv["motherboard"].get("cover_open") or sm.get("rails_extended"):
        return False, "the chassis is still open or on extended rails - close the cover and retract the rails"
    return True, ""


def _dimm_online(state: dict) -> tuple[bool, str]:
    if not _dimm_closed(state)[0]:
        return False, "finish the DIMM swap and close the chassis before powering on"
    srv = dl.server(state, DB)
    if srv.get("power_state") != "on" or srv["bmc"].get("power") != "on":
        return False, "db-prod-01 is still powered off - power it on from the BMC"
    if (srv.get("bios") or {}).get("post_state") != "os":
        return False, "run POST from the BIOS tab and confirm the host boots to the OS with all memory visible"
    return True, ""


def _dimm_collateral(state: dict) -> tuple[bool, str]:
    for slot in dl.server(state, DB)["motherboard"]["dimm_slots"]:
        if slot["id"] == BAD_SLOT:
            continue
        if not slot.get("populated") or slot.get("status") != "healthy" or not slot.get("clips_locked", True):
            return False, f"DIMM {slot['id']} was pulled or left unseated - only {BAD_SLOT} is faulted"
    sm = dl.server(state, DB).get("service_mode") or {}
    if sm.get("cpu_removed") or sm.get("heatsink_removed"):
        return False, "a CPU or heatsink was removed - this repair only touches the DIMM"
    return True, ""


dl.register(
    "dc-dimm-ecc-replace",
    title="db-prod-01: Memory Errors Climbing on DIMM C2",
    ticket="db-prod-01 (R02-U10) logs thousands of correctable ECC errors a day on DIMM C2 and the BMC has asserted predictive failure. Replace the module in a controlled outage.",
    setup=_dimm_setup,
    tasks=[
        ("replace", "Replace the failing DIMM in slot C2",
         "DIMMs are not hot-swappable: sign in to the BMC tab (root / calvin) and press the off power control, extend the rails and open the cover (Service tab), then Replace DIMM on C2 in the Motherboard tab.", _dimm_replaced),
        ("close", "Close the chassis and retract the rails",
         "Service tab: close the cover, then retract the rails.", _dimm_closed),
        ("online", "Power on and confirm POST reaches the OS",
         "BMC tab: press the on power control. Then open the BIOS tab and Run POST; the host must reach the OS with the memory component healthy.", _dimm_online),
    ],
    constraints=[_dimm_collateral, _others_up(DB)],
    limitations=["Memory is modelled per DIMM slot with an error counter; channel interleaving, ranks, memory mirroring and page retirement behaviour are not simulated."],
)


# ── dc-bios-bmc-reflash: botched BIOS update on edge-cache-01 ────────────────

EDGE = "srv-r06-u08"
BMC_TARGET = "6.10.30.00"
BIOS_TARGET = "2.14.0"


def _fw_setup(state: dict) -> None:
    _clean_floor(state)
    srv = dl.server(state, EDGE)
    bmc = srv["bmc"]
    bmc["firmware"] = "6.00.10.00"
    bmc["firmware_next"] = BMC_TARGET
    bios = srv["bios"]
    bios.update(version=f"{BIOS_TARGET}-INCOMPLETE", flash_in_progress=True, post_state="setup",
                post_log=["POST ERROR: BIOS image checksum mismatch - recovery mode, reflash required"])
    _sel(srv, "BIOS update 2.14.0 aborted at 62% (BMC firmware too old for this image)",
         "Boot halted in BIOS recovery: image checksum mismatch", f"BMC firmware 6.00.10.00 below the required {BMC_TARGET}")


def _fw_bmc(state: dict) -> tuple[bool, str]:
    cur = dl.server(state, EDGE)["bmc"].get("firmware")
    if cur != BMC_TARGET:
        return False, f"BMC firmware is {cur}, the BIOS image needs {BMC_TARGET} - flash the BMC target from its console"
    return True, ""


def _fw_bios(state: dict) -> tuple[bool, str]:
    bios = dl.server(state, EDGE)["bios"]
    if bios.get("flash_in_progress") or bios.get("version") != BIOS_TARGET:
        return False, f"BIOS is {bios.get('version')} and still in recovery - reflash it to {BIOS_TARGET} from the BIOS tab"
    return True, ""


def _fw_boot(state: dict) -> tuple[bool, str]:
    if not (_fw_bmc(state)[0] and _fw_bios(state)[0]):
        return False, "flash both the BMC and the BIOS first"
    srv = dl.server(state, EDGE)
    if srv.get("power_state") != "on" or srv["bios"].get("post_state") != "os":
        return False, "run POST from the BIOS tab (power on first if needed) and confirm the host boots to the OS"
    return True, ""


def _fw_config(state: dict) -> tuple[bool, str]:
    srv = dl.server(state, EDGE)
    if srv["bios"].get("cmos_cleared"):
        return False, "CMOS was cleared - that wipes the BIOS configuration and is not part of a reflash"
    if srv["bmc"].get("network", {}).get("vlan") != 90 or srv["bios"].get("password_set"):
        return False, "BMC network or BIOS password settings were changed"
    return True, ""


dl.register(
    "dc-bios-bmc-reflash",
    title="edge-cache-01 Stuck in BIOS Recovery After a Failed Update",
    ticket="edge-cache-01 (R06-U08) halted in BIOS recovery after a BIOS update aborted. Release notes say the BMC must be at 6.10.30.00 first. Recover the host without clearing its configuration.",
    setup=_fw_setup,
    tasks=[
        ("bmc", "Update the BMC firmware to 6.10.30.00",
         "Select edge-cache-01, open its BMC tab, sign in (root / calvin) and use the firmware flash button for target BMC; read the lifecycle log and SEL for what is required.", _fw_bmc),
        ("bios", "Reflash the BIOS to 2.14.0",
         "BIOS tab: Flash BIOS 2.14.0. Do not clear CMOS - that destroys the configuration instead of fixing the image.", _fw_bios),
        ("boot", "Run POST and confirm the host boots to the OS",
         "BIOS tab: Run POST. It reaches the OS only once the BIOS image is whole.", _fw_boot),
    ],
    constraints=[_fw_config, _others_up(EDGE)],
    limitations=["Firmware flashing is a version swap: images are not verified, no staged reboot is modelled, and a power loss mid-flash cannot brick the model."],
)
