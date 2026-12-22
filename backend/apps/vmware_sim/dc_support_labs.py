"""Graded Dell-style field-support labs (dc2-*): support-case lifecycle, firmware compatibility, ePSA triage, iDRAC
management network and CMDB reconciliation. Registered into `datacenter_labs.LABS` and graded on the twin state.

The fault in each lab is planted in the engine's own hardware model; every task is a predicate over that state or over
the support records the workflow writes (cases, ePSA reports, firmware log, probes, CMDB). Shortcuts (one-click replace,
flash, vendor ticket, clear/inject failure) are refused in these labs.

SIMULATED: the servers are Dell-style training models (service tags, iDRAC-shaped BMC, PERC-shaped RAID); versions,
rules and finding codes are model values, not Dell data.
"""

from __future__ import annotations

from . import datacenter_labs as dl
from . import dc_support_actions as act
from . import dc_support_model as m

WEB1, WEB2, DB, GPU, STORE, APP, EDGE = ("srv-r01-u12", "srv-r01-u14", "srv-r02-u10", "srv-r03-u08",
                                          "srv-r04-u06", "srv-r05-u10", "srv-r06-u08")
HOSTS = {WEB1: "web-prod-01", WEB2: "web-prod-02", DB: "db-prod-01", GPU: "gpu-node-01", STORE: "storage-01",
         APP: "app-prod-01", EDGE: "edge-cache-01"}
_ORDER = (WEB1, WEB2, DB, GPU, STORE, APP, EDGE)

LIMITS_COMMON = [
    "A training model of a Dell-style server and its support workflow, not Dell hardware, firmware or process: service tags, part numbers, "
    "finding codes (SIM-...), firmware versions and update-path rules are model values and were never compared with real Dell systems.",
    "Shipping, field-dispatch timing and warranty entitlement are simplified; a part arrives when the case says it is dispatched.",
]


# ── shared setup ────────────────────────────────────────────────────────────

def _dellify(srv: dict, idx: int) -> None:
    from .datacenter_digital_twin import build_bmc, build_inventory_record
    keep_hist = (srv.get("inventory") or {}).get("replacement_history") or []
    srv.update(vendor="Dell", model="PowerEdge R750", service_tag=m.stable_tag(srv["id"]), firmware_version="2.12.0")
    srv.setdefault("hardware", {})["vendor"] = "Dell"
    bmc = build_bmc(srv.get("hostname") or srv["id"], "Dell", srv.get("power_state") or "on")
    bmc["network"].update(ipv4=f"10.90.0.{20 + idx}", netmask="255.255.255.0", gateway="10.90.0.1", vlan=90, mode="Dedicated")
    bmc["sel"] = []
    srv["bmc"] = bmc
    raid = srv.setdefault("raid", {})
    raid["controller"], raid["firmware"] = "Dell PERC H755 (simulated)", "51.16.0-4076"
    for vd in raid.get("virtual_disks") or []:  # the stock twin ships a volume waiting for a spare: start from a healthy array
        vd["status"], vd["rebuild_pct"] = "optimal", None
    srv.setdefault("bios", {}).update(version="2.12.0", post_state="os", flash_in_progress=False, post_log=[])
    srv["inventory"] = {}
    inv = build_inventory_record(srv)
    inv["replacement_history"] = list(keep_hist)
    srv["inventory"] = inv
    srv.pop("support", None)


def _sel(srv: dict, severity: str, *msgs: str) -> None:
    for text in reversed(msgs):
        srv["bmc"]["sel"].insert(0, {"time": "2026-10-26T06:10:00Z", "severity": severity, "message": text})


def _base(state: dict) -> None:
    state["support_graded"] = True
    state.pop("support", None)
    m.state_support(state)
    for i, sid in enumerate(_ORDER):
        _dellify(dl.server(state, sid), i)


def _finish(state: dict) -> None:
    """Rebuild the part registry and CMDB from the planted hardware, derive the pills, recompute the facility."""
    from . import datacenter_engine as eng
    for srv in state["servers"]:
        m.reset_parts(srv)
        m.sync_components(srv)
        m.seed_cmdb(srv)
    eng._recompute_facility(state)
    # reference copy of every iDRAC network, for the "nothing else was reconfigured" constraints
    m.state_support(state)["net_ref"] = {s["id"]: dict(s["bmc"]["network"]) for s in state["servers"]}


def _hw(srv: dict, kind: str, pid: str) -> dict:
    return next(x for x in srv["hardware"][kind] if x["id"] == pid)


# ── shared predicate helpers ────────────────────────────────────────────────

def _case(state: dict, asset: str, symptom: str | None = None) -> dict | None:
    cases = [c for c in m.state_support(state)["cases"] if c["asset_id"] == asset and (symptom is None or c["symptom"] == symptom)]
    return cases[-1] if cases else None


def _factory(state: dict, asset: str, pid: str) -> str:
    return m.part_serial(dl.server(state, asset).get("service_tag"), pid, "factory")


def _part(state: dict, asset: str, pid: str) -> dict:
    return m.ensure_parts(dl.server(state, asset)).get(pid) or {}


def _keep_up(asset: str):
    def pred(state: dict) -> tuple[bool, str]:
        srv = dl.server(state, asset)
        if srv.get("power_state") != "on":
            return False, f"{srv.get('hostname')} is powered off: this repair must be done with the server running"
        from .datacenter_labs_hw import _powered_down
        if _powered_down(state, asset):
            return False, f"{srv.get('hostname')} was shut down, reset or power-cycled: the repair did not need an outage"
        return True, ""
    return pred


def _others_up(*ids: str):
    return lambda state: dl.all_other_servers_up(state, set(ids))


def _only_part_changed(asset: str, pid: str):
    def pred(state: dict) -> tuple[bool, str]:
        for p in m.ensure_parts(dl.server(state, asset)).values():
            if p["id"] != pid and p["origin"] != "factory":
                return False, f"{p['id']} on {HOSTS[asset]} was replaced: only {pid} is faulted"
        for other in state["servers"]:
            if other["id"] != asset and any(p["origin"] != "factory" for p in m.ensure_parts(other).values()):
                return False, f"a part on {other['hostname']} was replaced: only {HOSTS[asset]} is faulted"
        return True, ""
    return pred


def _only_case_for(asset: str, symptom: str):
    def pred(state: dict) -> tuple[bool, str]:
        cases = m.state_support(state)["cases"]
        stray = [c for c in cases if c["asset_id"] != asset or c["symptom"] != symptom]
        if stray:
            return False, f"a support case was opened for {stray[0]['hostname']} ({stray[0]['symptom']}): only {HOSTS[asset]} has this fault"
        if len(cases) > 1:
            return False, "more than one case was opened for the same fault"
        return True, ""
    return pred


def _case_step(asset: str, symptom: str, status: str, what: str):
    def pred(state: dict) -> tuple[bool, str]:
        c = _case(state, asset, symptom)
        if c is None:
            return False, f"open a {symptom} support case for {HOSTS[asset]} with the chassis service tag"
        if not act.case_at_least(c, status):
            return False, f"case {c['id']} is {c['status']}: {what}"
        return True, ""
    return pred


def _diag_names(asset: str, symptom: str, pid: str):
    def pred(state: dict) -> tuple[bool, str]:
        if not _case_step(asset, symptom, "diagnostics_attached", "attach an ePSA report")(state)[0]:
            return _case_step(asset, symptom, "diagnostics_attached", "attach an ePSA report that covers the symptom")(state)
        d = _case(state, asset, symptom)["diagnostics"]
        if not any(f.get("part") == pid and f["status"] == "FAIL" for f in d["findings"]):
            return False, f"the attached report does not condemn {pid}"
        return True, ""
    return pred


def _case_replaced(asset: str, symptom: str, pid: str):
    def pred(state: dict) -> tuple[bool, str]:
        c = _case(state, asset, symptom)
        if c is None or not act.case_at_least(c, "part_replaced"):
            return False, f"replace {pid} under the support case (dispatch, receive, prechecks, then replace)"
        p = _part(state, asset, pid)
        if p.get("serial") == _factory(state, asset, pid) or not str(p.get("origin", "")).startswith("SR"):
            return False, f"{pid} still carries its original serial"
        if m.part_health(dl.server(state, asset), p)[0] != "healthy":
            return False, f"{pid} still reads faulty"
        return True, ""
    return pred


def _case_tasks(asset: str, symptom: str, pid: str, label: str, replace_hint: str, extra=()):
    """The common six-task spine of a support-case lab; `extra` inserts lab-specific tasks after the replacement."""
    spine = [
        ("open", f"Open a support case for {HOSTS[asset]} with its service tag and the {symptom.replace('_', ' ')} symptom",
         f"Read the chassis service tag from {HOSTS[asset]}'s inventory/identity tab, then open a case (support_open_case) with that tag and the symptom {symptom}.",
         _case_step(asset, symptom, "open", "")),
        ("diag", f"Attach an ePSA report that condemns {pid}",
         f"Run the matching ePSA suite on {HOSTS[asset]} from the BMC diagnostics panel, then attach the report to the case.",
         _diag_names(asset, symptom, pid)),
        ("dispatch", f"Get a replacement dispatched for {pid} and receive it against the packing slip",
         f"Dispatch the part for {pid} (only a FAIL finding qualifies), then receive it by typing the serial printed on the packing slip.",
         _case_step(asset, symptom, "part_received", "dispatch the part and receive it against the packing slip")),
        ("replace", replace_hint,
         f"Run the field-visit prechecks (read the chassis service tag off the server), then replace {pid} recording the serial of the part you pulled.",
         _case_replaced(asset, symptom, pid)),
        *extra,
        ("verify", "Pass the post-checks: POST, ePSA, firmware level, RAID health and a cleared SEL",
         "Run the post-checks and fix whatever it lists: re-run diagnostics after the repair, clear the SEL from an iDRAC session, and so on.",
         _case_step(asset, symptom, "postchecks_passed", "work through the post-check failures")),
        ("close", f"Close the case with the CMDB showing the new {pid} serial",
         "Reconcile the inventory (CMDB sync) so the new serial is recorded, then close the case with a resolution note.",
         _case_step(asset, symptom, "closed", "reconcile the CMDB and close the case")),
    ]
    return spine


# ═══ 1. PSU ═════════════════════════════════════════════════════════════════

def _psu_setup(state: dict) -> None:
    _base(state)
    srv = dl.server(state, WEB2)
    _hw(srv, "psus", "PSU2")["status"] = "failed"
    _sel(srv, "critical", "Power supply PSU2: input lost / no output", "Redundancy lost: server running on PSU1 only")
    _finish(state)


dl.register(
    "dc2-support-psu-case",
    title="web-prod-02: Lost Power-Supply Redundancy, Run the Support Case",
    ticket="web-prod-02 (R01-U14) is up on a single power supply: PSU2 failed. Run the support case end to end: open it with the service tag, "
           "attach diagnostics, get the part dispatched, replace it hot, pass the post-checks and close with the CMDB updated.",
    setup=_psu_setup,
    tasks=_case_tasks(WEB2, "psu_failure", "PSU2", "psu", "Hot-swap PSU2 under the case (the server stays up)"),
    constraints=[_keep_up(WEB2), _others_up(WEB2), _only_part_changed(WEB2, "PSU2"), _only_case_for(WEB2, "psu_failure")],
    limitations=LIMITS_COMMON + ["Power-supply wattage, inrush and redundancy modes (hot spare, grid) are not modelled: a supply is simply healthy or failed."],
)


# ═══ 2. DIMM ════════════════════════════════════════════════════════════════

def _dimm_setup(state: dict) -> None:
    _base(state)
    srv = dl.server(state, DB)
    for slot in srv["motherboard"]["dimm_slots"]:
        if slot["id"] == "C2":
            slot.update(status="degraded", ecc_corrections_24h=5214)
        elif slot["id"] == "C1":
            slot["ecc_corrections_24h"] = 3
    _sel(srv, "critical", "Correctable ECC error threshold exceeded on DIMM C2 (5214 in 24h)", "DIMM C2 predictive failure asserted")
    _finish(state)


def _dimm_posted(state: dict) -> tuple[bool, str]:
    srv = dl.server(state, DB)
    ok, why = _case_replaced(DB, "memory_ecc", "C2")(state)
    if not ok:
        return False, why
    sm = srv.get("service_mode") or {}
    if sm.get("cover_open") or sm.get("rails_extended"):
        return False, "close the cover and retract the rails"
    if srv.get("power_state") != "on" or (srv.get("bios") or {}).get("post_state") != "os":
        return False, "power db-prod-01 on and run POST: it must reach the OS with the new module"
    return True, ""


dl.register(
    "dc2-support-dimm-case",
    title="db-prod-01: Failing DIMM C2, Support Case With a Planned Outage",
    ticket="db-prod-01 (R02-U10) logs thousands of correctable ECC errors on DIMM C2. A DIMM is not hot-swappable. Open the support case, "
           "prove the fault with diagnostics while the host is up, take the planned outage, replace the module under the case and close it with the CMDB updated.",
    setup=_dimm_setup,
    tasks=_case_tasks(DB, "memory_ecc", "C2", "dimm", "Shut the host down, open the chassis and replace DIMM C2 under the case",
                      extra=[("post", "Close the chassis, power on and reach the OS (POST) with the new module",
                              "Service mode: close the cover and retract the rails; BMC: power on; BIOS tab: run POST.", _dimm_posted)]),
    constraints=[_others_up(DB), _only_part_changed(DB, "C2"), _only_case_for(DB, "memory_ecc")],
    limitations=LIMITS_COMMON + ["Memory is a per-slot error counter: channels, ranks, mirroring and page retirement are not simulated."],
)


# ═══ 3. Drive ═══════════════════════════════════════════════════════════════

def _pd(i: int, status: str = "online", smart: str = "OK") -> dict:
    return {"id": f"PD{i}", "bay": i, "model": "Seagate Exos 7E10", "size_gb": 4000, "bus": "SAS", "status": status, "smart": smart,
            "temp_c": 36 + i % 3, "wear_pct": 6 + i}


def _drive_setup(state: dict) -> None:
    _base(state)
    srv = dl.server(state, STORE)
    disks = [_pd(i) for i in range(6)]
    disks[3].update(status="failed", smart="Media Error: uncorrectable")
    srv["raid"].update(physical_disks=disks, hot_spares=[], operations=[], virtual_disks=[
        {"id": "VD0", "name": "OS", "raid_level": "RAID1", "size_gb": 4000, "members": ["PD0", "PD1"], "status": "optimal",
         "read_policy": "ReadAhead", "write_policy": "WriteBack", "stripe_kb": 64, "rebuild_pct": None},
        {"id": "VD1", "name": "DATA", "raid_level": "RAID5", "size_gb": 8000, "members": ["PD2", "PD3", "PD4"], "status": "degraded",
         "read_policy": "ReadAhead", "write_policy": "WriteThrough", "stripe_kb": 256, "rebuild_pct": 0}])
    _sel(srv, "critical", "Physical drive PD3 (bay 3) failed: uncorrectable media error", "Virtual drive VD1 DATA is DEGRADED")
    _finish(state)


def _vd(state: dict, vd_id: str = "VD1") -> dict:
    return next((v for v in dl.server(state, STORE)["raid"]["virtual_disks"] if v["id"] == vd_id), {})


def _drive_rebuilt(state: dict) -> tuple[bool, str]:
    ok, why = _case_replaced(STORE, "drive_failure", "PD3")(state)
    if not ok:
        return False, why
    vd = _vd(state)
    if vd.get("status") != "optimal":
        return False, f"VD1 is {vd.get('status')} ({vd.get('rebuild_pct')}%): the rebuild onto the new drive advances on the live scrape"
    return True, ""


def _drive_untouched(state: dict) -> tuple[bool, str]:
    raid = dl.server(state, STORE)["raid"]
    if _vd(state, "VD0").get("status") != "optimal" or _vd(state, "VD0").get("members") != ["PD0", "PD1"]:
        return False, "the healthy OS volume VD0 was altered"
    if not _vd(state):
        return False, "the DATA volume VD1 was deleted"
    bad = [o.get("op") for o in raid.get("operations") or [] if o.get("op") in ("delete_vd", "initialize")]
    if bad:
        return False, f"a destructive RAID operation ({bad[0]}) was run"
    return True, ""


dl.register(
    "dc2-support-drive-case",
    title="storage-01: Failed Drive PD3, Replace Under a Support Case and Rebuild",
    ticket="storage-01 (R04-U06) lost drive PD3 and its DATA volume VD1 is degraded. Run the support case: diagnose, dispatch, replace the drive hot, "
           "let the array rebuild onto it, pass the post-checks (RAID must be optimal) and close with the CMDB updated.",
    setup=_drive_setup,
    tasks=_case_tasks(STORE, "drive_failure", "PD3", "disk", "Hot-swap drive PD3 under the case (the volume starts rebuilding)",
                      extra=[("rebuild", "Let VD1 finish rebuilding onto the new drive: optimal, every member online",
                              "Keep the RAID tab open; the rebuild advances with the live scrape until VD1 reads optimal.", _drive_rebuilt)]),
    constraints=[_keep_up(STORE), _others_up(STORE), _only_part_changed(STORE, "PD3"), _only_case_for(STORE, "drive_failure"), _drive_untouched],
    limitations=LIMITS_COMMON + ["Rebuild progress is stepped by the live scrape, not by data volume or controller speed; drive wear and SMART thresholds beyond OK/failed are not modelled."],
)


# ═══ 4. Fan (decoy: a WARN on memory that the Thermal suite does not see) ════════════════════════════

def _fan_setup(state: dict) -> None:
    from .datacenter_facility_ops import apply_fan_thermal
    _base(state)
    srv = dl.server(state, APP)
    srv["bmc"]["sensors"]["inlet_c"] = 27.0
    f3 = _hw(srv, "fans", "FAN3")
    f3["status"], f3["rpm"] = "failed", 0
    for slot in srv["motherboard"]["dimm_slots"]:
        if slot["id"] == "A1":
            slot["ecc_corrections_24h"] = 150  # a WARN on memory, outside the thermal suite
    apply_fan_thermal(srv)
    _sel(srv, "critical", "Fan FAN3 failed: 0 RPM", "CPU1 temperature above upper non-critical threshold")
    _finish(state)
    apply_fan_thermal(srv)


def _fan_cool(state: dict) -> tuple[bool, str]:
    ok, why = _case_replaced(APP, "fan_failure", "FAN3")(state)
    if not ok:
        return False, why
    s = dl.server(state, APP)["bmc"]["sensors"]
    if max(s.get("cpu1_c", 99), s.get("cpu2_c", 99)) >= 60 or s.get("exhaust_c", 99) >= 42:
        return False, f"app-prod-01 still runs hot (CPU {max(s.get('cpu1_c'), s.get('cpu2_c'))} C, exhaust {s.get('exhaust_c')} C)"
    return True, ""


dl.register(
    "dc2-support-fan-case",
    title="app-prod-01: Dead Fan FAN3 Beside a Memory Warning",
    ticket="app-prod-01 (R05-U10) runs hot. The quick ePSA run shows a failed fan and, separately, a memory warning. Dispatch only what the diagnostics condemn, "
           "hot-swap it under the case, confirm the thermals recover, pass the post-checks and close with the CMDB updated.",
    setup=_fan_setup,
    tasks=_case_tasks(APP, "fan_failure", "FAN3", "fan", "Hot-swap FAN3 under the case (the server stays up)",
                      extra=[("cool", "Confirm the thermals recover: CPUs under 60 C and exhaust under 42 C",
                              "After the swap, re-read the BMC sensors on the next live scrape.", _fan_cool)]),
    constraints=[_keep_up(APP), _others_up(APP), _only_part_changed(APP, "FAN3"), _only_case_for(APP, "fan_failure")],
    limitations=LIMITS_COMMON + ["Thermals are a fixed-offset model (each dead fan adds a rise); airflow, fan curves and throttling are not simulated."],
)


# ═══ 5. Firmware: prerequisite chain ════════════════════════════════════════

def _chain_setup(state: dict) -> None:
    _base(state)
    srv = dl.server(state, EDGE)
    srv["bmc"]["firmware"] = "5.10.50.00"
    srv["inventory"]["firmware"]["bmc"] = "5.10.50.00"
    _sel(srv, "warning", "Security advisory SA-SIM-2026-14: BIOS below 2.14.0 is affected", "BIOS 2.14.0 requires iDRAC 6.10.30.00 or newer")
    _finish(state)


def _chain_bmc(state: dict) -> tuple[bool, str]:
    cur = dl.server(state, EDGE)["bmc"].get("firmware")
    if m.vtuple(cur) < m.vtuple("6.10.30.00"):
        return False, f"the iDRAC is at {cur}: BIOS 2.14.0 needs 6.10.30.00 or newer, update it through iDRAC or the Lifecycle Controller"
    return True, ""


def _chain_bios(state: dict) -> tuple[bool, str]:
    if not _chain_bmc(state)[0]:
        return False, "update the iDRAC first: the BIOS image requires it"
    cur = dl.server(state, EDGE)["bios"].get("version")
    if cur != "2.14.0":
        return False, f"BIOS is {cur}: update it to 2.14.0 (sign in to the iDRAC again after its restart)"
    return True, ""


def _chain_post(state: dict) -> tuple[bool, str]:
    if not _chain_bios(state)[0]:
        return False, "update the BIOS first"
    srv = dl.server(state, EDGE)
    if srv.get("power_state") != "on" or srv["bios"].get("post_state") != "os":
        return False, "the host rebooted for the update: run POST and confirm it reaches the OS"
    inv = srv["inventory"]["firmware"]
    if inv.get("bios") != "2.14.0" or m.vtuple(inv.get("bmc")) < m.vtuple("6.10.30.00"):
        return False, "the firmware inventory does not show the new BIOS and iDRAC levels"
    return True, ""


def _chain_clean(state: dict) -> tuple[bool, str]:
    srv = dl.server(state, EDGE)
    log = m.srv_support(srv)["fw_log"]
    if srv["bmc"].get("firmware") not in ("5.10.50.00", "6.10.30.00"):
        return False, "the iDRAC was taken past the validated 6.10.30.00 release: the advisory does not ask for that"
    if any(e["component"] in ("RAID", "NIC") for e in log):
        return False, "RAID or NIC firmware was changed: the advisory covers BIOS and iDRAC only"
    if srv["bios"].get("cmos_cleared"):
        return False, "CMOS was cleared: that wipes the BIOS configuration and is not part of an update"
    return True, ""


dl.register(
    "dc2-fw-bios-prereq-chain",
    title="edge-cache-01: BIOS Security Advisory Needs the iDRAC Updated First",
    ticket="A security advisory requires BIOS 2.14.0 on edge-cache-01 (R06-U08). The iDRAC is at 5.10.50.00 and the BIOS image has a prerequisite. "
           "Update both in a supported order through iDRAC, confirm the host boots and leave everything else alone.",
    setup=_chain_setup,
    tasks=[
        ("bmc", "Update the iDRAC firmware to 6.10.30.00",
         "Sign in to the iDRAC (root / calvin) and run support_update_firmware for BMC 6.10.30.00 with method idrac; read the refusals: they name the prerequisite.", _chain_bmc),
        ("bios", "Update the BIOS to 2.14.0",
         "The iDRAC restart ended your session: sign in again, then update BIOS to 2.14.0 with method idrac.", _chain_bios),
        ("post", "Run POST and confirm the host reaches the OS with the new levels in the inventory",
         "BIOS tab: run POST after the reboot; check the firmware inventory shows BIOS 2.14.0 and the new iDRAC level.", _chain_post),
    ],
    constraints=[_chain_clean, _others_up(EDGE)],
    limitations=LIMITS_COMMON + ["Firmware images are not verified and no staged reboot or power-loss-mid-flash failure is modelled; update paths are training rules."],
)


# ═══ 6. Firmware after a part swap (NIC) ════════════════════════════════════

def _nicfw_setup(state: dict) -> None:
    _base(state)
    srv = dl.server(state, WEB1)
    for srv2 in state["servers"]:
        m.reset_parts(srv2)
    nic = m.ensure_parts(srv)["NIC1"]
    nic.update(serial=m.part_serial(srv["service_tag"], "NIC1", "SR-PREV-SHIFT"), origin="SR-PREV-SHIFT", fw="20.28.2", installed_seq=0)
    _sel(srv, "warning", "NIC1 port 1: link flapping (3 events in 10 minutes)", "NIC1 replaced by the previous shift: new adapter installed")
    _finish(state)
    nic = m.ensure_parts(srv)["NIC1"]
    nic.update(serial=m.part_serial(srv["service_tag"], "NIC1", "SR-PREV-SHIFT"), origin="SR-PREV-SHIFT", fw="20.28.2")
    m.seed_cmdb(srv)  # the previous shift did record this swap


def _nicfw_diag(state: dict) -> tuple[bool, str]:
    runs = m.srv_support(dl.server(state, WEB1))["epsa_runs"]
    if not any(f["code"] == "SIM-NIC-FW" for r in runs for f in r["findings"]):
        return False, "run the Network ePSA suite on web-prod-01 and read the finding on NIC1"
    return True, ""


def _nicfw_update(state: dict) -> tuple[bool, str]:
    cur = m.current_fw(dl.server(state, WEB1), "NIC")
    if m.vtuple(cur) < m.vtuple(m.BASELINE["NIC"]):
        return False, f"NIC1 firmware is {cur}: bring it up to the supported {m.BASELINE['NIC']} or newer"
    return True, ""


def _nicfw_epsa(state: dict) -> tuple[bool, str]:
    if not _nicfw_update(state)[0]:
        return False, "update the NIC firmware first"
    srv = dl.server(state, WEB1)
    ssup = m.srv_support(srv)
    upd = max((e["seq"] for e in ssup["fw_log"] if e["component"] == "NIC"), default=0)
    ok = [r for r in ssup["epsa_runs"] if r["suite"] in ("Network", "PCIe", "Quick") and r["seq"] > upd and r["result"] == "PASS"]
    if not ok:
        return False, "re-run the Network ePSA suite after the update and get a PASS"
    return True, ""


def _nicfw_cmdb(state: dict) -> tuple[bool, str]:
    if not _nicfw_epsa(state)[0]:
        return False, "update the firmware and re-run diagnostics first"
    drift = m.cmdb_drift(state, dl.server(state, WEB1))
    if drift:
        return False, f"the CMDB still disagrees with the iDRAC inventory for {drift[0]['part_id']} ({drift[0]['type']}): run the CMDB sync"
    return True, ""


def _nicfw_clean(state: dict) -> tuple[bool, str]:
    srv = dl.server(state, WEB1)
    if m.vtuple(m.current_fw(srv, "BMC")) < m.vtuple("6.10.30.00") or any(e["component"] in ("RAID",) for e in m.srv_support(srv)["fw_log"]):
        return False, "iDRAC or RAID firmware was changed: only the NIC firmware is behind"
    if m.state_support(state)["cases"]:
        return False, "a support case was opened: the part is already replaced and healthy, this is a firmware fix"
    return True, ""


dl.register(
    "dc2-fw-nic-after-swap",
    title="web-prod-01: Link Flaps After a NIC Swap, the New Adapter Ships Old Firmware",
    ticket="The previous shift replaced the NIC in web-prod-01 (R01-U12) and the port still flaps. The CMDB was updated for the swap. Find out why with diagnostics, "
           "update the adapter firmware through iDRAC, prove the diagnostics now pass and leave the CMDB matching the inventory.",
    setup=_nicfw_setup,
    tasks=[
        ("diag", "Run the Network ePSA suite and read the finding on NIC1",
         "BMC diagnostics: run the Network suite on web-prod-01. The finding names the firmware level.", _nicfw_diag),
        ("update", "Update the NIC firmware to the supported baseline or newer",
         "Sign in to the iDRAC (root / calvin) and run support_update_firmware for NIC with method idrac. Some versions have a prerequisite: read any refusal.", _nicfw_update),
        ("epsa", "Re-run the Network ePSA suite after the update: PASS",
         "Run Network diagnostics again; an old report does not count.", _nicfw_epsa),
        ("cmdb", "Leave the CMDB matching the iDRAC inventory",
         "The CMDB still records the old firmware level for NIC1: run the CMDB sync for web-prod-01.", _nicfw_cmdb),
    ],
    constraints=[_nicfw_clean, _others_up(WEB1)],
    limitations=LIMITS_COMMON + ["Link flapping is inferred from the firmware level in the model; optics, cabling and switch-side counters are not part of this lab."],
)


# ═══ 7. ePSA triage ═════════════════════════════════════════════════════════

def _triage_setup(state: dict) -> None:
    _base(state)
    app, web1 = dl.server(state, APP), dl.server(state, WEB1)
    for slot in app["motherboard"]["dimm_slots"]:
        if slot["id"] == "A1":
            slot.update(status="degraded", ecc_corrections_24h=2310)
    _hw(web1, "fans", "FAN2")["rpm"] = 2600  # slow, WARN only
    for sid in (APP, WEB1, EDGE):
        _sel(dl.server(state, sid), "warning", "Monitoring: host health degraded (generic alert)")
    _finish(state)


def _triage_all(state: dict) -> tuple[bool, str]:
    for sid in (APP, WEB1, EDGE):
        runs = m.srv_support(dl.server(state, sid))["epsa_runs"]
        if not any(r["suite"] in ("Quick", "Burn-In") for r in runs):
            return False, f"run the Quick ePSA suite on {HOSTS[sid]}: the alert alone does not say what is wrong"
    return True, ""


def _triage_case(state: dict) -> tuple[bool, str]:
    if not _triage_all(state)[0]:
        return False, "diagnose all three servers first"
    return _case_step(APP, "memory_ecc", "diagnostics_attached", "attach the Quick report that shows the DIMM fault")(state)


def _triage_dispatch(state: dict) -> tuple[bool, str]:
    if not _triage_case(state)[0]:
        return False, "open the case on the server that really has a fault"
    c = _case(state, APP, "memory_ecc")
    if not c.get("dispatch") or c["dispatch"]["part_id"] != "A1":
        return False, "dispatch the memory module the report condemns (DIMM A1)"
    return True, ""


def _triage_nothing_replaced(state: dict) -> tuple[bool, str]:
    for s in state["servers"]:
        if any(p["origin"] != "factory" for p in m.ensure_parts(s).values()):
            return False, f"a part on {s['hostname']} was replaced: this lab is about telling the servers apart"
    return True, ""


dl.register(
    "dc2-epsa-triage",
    title="Three Servers Alert 'Degraded': Only One Has a Failed Part",
    ticket="Monitoring flagged web-prod-01, app-prod-01 and edge-cache-01 as degraded with the same generic alert. Run diagnostics on all three, "
           "open a support case only for the server whose diagnostics show a failed part, and have the right module dispatched.",
    setup=_triage_setup,
    tasks=[
        ("diagnose", "Run the Quick ePSA suite on web-prod-01, app-prod-01 and edge-cache-01",
         "From each server's BMC diagnostics panel run the Quick suite (the host must be on). Read FAIL versus WARN.", _triage_all),
        ("case", "Open a memory case on the server with a failing DIMM and attach its report",
         "Only one report shows a FAIL. Open the case with that server's service tag and symptom memory_ecc, then attach the Quick report.", _triage_case),
        ("dispatch", "Have the failing DIMM dispatched",
         "Dispatch the part named in the FAIL finding. A WARN is not enough, and a healthy part is refused.", _triage_dispatch),
    ],
    constraints=[_only_case_for(APP, "memory_ecc"), _triage_nothing_replaced, _others_up()],
    limitations=LIMITS_COMMON + ["Only three servers carry findings; fleet-wide alert correlation and monitoring thresholds are not modelled."],
)


# ═══ 8. iDRAC IP at the crash cart ══════════════════════════════════════════

IPAM_STORE = {"ipv4": "10.90.0.57", "netmask": "255.255.255.0", "gateway": "10.90.0.1", "vlan": 90}


def _cart_setup(state: dict) -> None:
    _base(state)
    srv = dl.server(state, STORE)
    srv["bmc"]["network"].update(ipv4="192.168.0.120", netmask="255.255.255.0", gateway="192.168.0.1", vlan=1)
    _sel(srv, "warning", "Motherboard replaced last week: iDRAC settings reset to factory defaults")
    _finish(state)


def _cart_used(state: dict) -> tuple[bool, str]:
    if not m.state_support(state).get("crash_cart_seq"):
        return False, "the iDRAC is unreachable: connect the crash cart to storage-01 and open the iDRAC settings screen"
    return True, ""


def _cart_config(state: dict) -> tuple[bool, str]:
    if not _cart_used(state)[0]:
        return False, "connect the crash cart first"
    net = dl.server(state, STORE)["bmc"]["network"]
    for k, want in IPAM_STORE.items():
        if str(net.get(k)) != str(want):
            return False, f"iDRAC {k} is {net.get(k)}, the IPAM reservation for storage-01 says {want}"
    return True, ""


def _cart_verify(state: dict) -> tuple[bool, str]:
    if not _cart_config(state)[0]:
        return False, "set the iDRAC network from the IPAM reservation first"
    ssup = m.srv_support(dl.server(state, STORE))
    probes = ssup["probes"]
    if not probes or probes[0]["seq"] < ssup.get("net_changed_seq", 0) or not probes[0]["reachable"]:
        return False, "probe the iDRAC from the NOC jump host after the change and confirm it is reachable"
    return True, ""


def _nets_unchanged(*skip: str):
    def pred(state: dict) -> tuple[bool, str]:
        ref = m.state_support(state)["net_ref"]
        for s in state["servers"]:
            if s["id"] in skip:
                continue
            if s["bmc"]["network"] != ref[s["id"]]:
                return False, f"the iDRAC network of {s['hostname']} was changed: only the faulted server may be reconfigured"
        return True, ""
    return pred


dl.register(
    "dc2-idrac-crash-cart-ip",
    title="storage-01: iDRAC Unreachable After a Motherboard Swap, Fix It at the Crash Cart",
    ticket="storage-01 (R04-U06) lost its iDRAC settings with the motherboard. IPAM reserves 10.90.0.57/24, gateway 10.90.0.1, VLAN 90 for it. "
           "The iDRAC is not on the network, so go to the crash cart, set the address and prove the NOC can reach it.",
    setup=_cart_setup,
    tasks=[
        ("cart", "Connect the crash cart to storage-01",
         "Use the crash-cart control for storage-01 (the host must be up to reach the iDRAC settings screen).", _cart_used),
        ("configure", "Set the iDRAC network to the IPAM reservation",
         "At the iDRAC settings screen set IP 10.90.0.57, netmask 255.255.255.0, gateway 10.90.0.1 and VLAN 90 (dedicated NIC).", _cart_config),
        ("verify", "Probe the iDRAC from the NOC jump host: reachable",
         "Run the iDRAC reachability probe after the change; each failed check tells you what is still wrong.", _cart_verify),
    ],
    constraints=[_nets_unchanged(STORE), _keep_up(STORE), _others_up(STORE)],
    limitations=LIMITS_COMMON + ["Reachability is computed from the iDRAC IP, mask, gateway, VLAN, cable and IP-conflict state; DHCP, DNS, certificates and firewalls are not modelled."],
)


# ═══ 9. iDRAC management network audit ══════════════════════════════════════

IPAM9 = {WEB1: ("10.90.0.31", 90), APP: ("10.90.0.42", 90), EDGE: ("10.90.0.41", 90)}


def _audit_setup(state: dict) -> None:
    _base(state)
    web1, app, edge, db = (dl.server(state, i) for i in (WEB1, APP, EDGE, DB))
    web1["bmc"]["network"].update(ipv4="10.90.0.31", vlan=100)
    app["bmc"]["network"].update(ipv4="10.90.0.41")
    edge["bmc"]["network"].update(ipv4="10.90.0.41")
    db["bmc"]["network"].update(ipv4="10.90.0.35")
    for s in (web1, app, edge, db):
        _sel(s, "warning", "NOC: iDRAC not answering on the management network")
    _finish(state)
    m.srv_support(db)["bmc_state"] = "hung"


def _audit_vlan(state: dict) -> tuple[bool, str]:
    n = dl.server(state, WEB1)["bmc"]["network"]
    if str(n.get("vlan")) != "90" or n.get("ipv4") != "10.90.0.31":
        return False, f"web-prod-01's iDRAC tags VLAN {n.get('vlan')} (the switch port carries 90): set it to VLAN 90, IP 10.90.0.31"
    return True, ""


def _audit_dup(state: dict) -> tuple[bool, str]:
    n = dl.server(state, APP)["bmc"]["network"]
    if n.get("ipv4") != "10.90.0.42":
        return False, f"app-prod-01's iDRAC is {n.get('ipv4')}, the same address as edge-cache-01: IPAM assigns app-prod-01 10.90.0.42"
    return True, ""


def _audit_hung(state: dict) -> tuple[bool, str]:
    if m.srv_support(dl.server(state, DB)).get("bmc_state") == "hung":
        return False, "db-prod-01's iDRAC is hung: reset it (the host keeps running) from the crash cart"
    return True, ""


def _audit_verify(state: dict) -> tuple[bool, str]:
    if not (_audit_vlan(state)[0] and _audit_dup(state)[0] and _audit_hung(state)[0]):
        return False, "fix the VLAN, the duplicate address and the hung iDRAC first"
    for sid in (WEB1, APP, EDGE, DB):
        ssup = m.srv_support(dl.server(state, sid))
        last = max(ssup.get("net_changed_seq", 0), ssup.get("bmc_reset_seq", 0))
        p = ssup["probes"][0] if ssup["probes"] else None
        if not p or p["seq"] < last or not p["reachable"]:
            return False, f"probe {HOSTS[sid]}'s iDRAC after the fix and confirm it is reachable"
    return True, ""


def _audit_clean(state: dict) -> tuple[bool, str]:
    if dl.server(state, EDGE)["bmc"]["network"] != m.state_support(state)["net_ref"][EDGE]:
        return False, "edge-cache-01's address is the one IPAM assigned: it was the other server that had to move"
    return _nets_unchanged(WEB1, APP, EDGE, DB)(state)


dl.register(
    "dc2-idrac-mgmt-audit",
    title="Four iDRACs Silent on the Management Network: VLAN, Duplicate IP, Hung Controller",
    ticket="The NOC lost four iDRACs (web-prod-01, app-prod-01, edge-cache-01, db-prod-01). IPAM: web-prod-01 10.90.0.31 VLAN 90, app-prod-01 10.90.0.42, "
           "edge-cache-01 10.90.0.41, db-prod-01 10.90.0.35. Use the reachability probe to find each cause, fix them at the crash cart and prove all four answer.",
    setup=_audit_setup,
    tasks=[
        ("vlan", "Put web-prod-01's iDRAC on VLAN 90 at 10.90.0.31",
         "Probe it: the VLAN check names the mismatch. Connect the crash cart to web-prod-01 and correct the VLAN.", _audit_vlan),
        ("duplicate", "Give app-prod-01's iDRAC its own address, 10.90.0.42",
         "Two iDRACs claim 10.90.0.41. IPAM says which one owns it: move the other one, at the crash cart.", _audit_dup),
        ("hung", "Recover db-prod-01's hung iDRAC without stopping the host",
         "The network is dead because the controller is hung. Connect the crash cart and reset the iDRAC (not the host).", _audit_hung),
        ("verify", "Probe all four iDRACs after the fixes: every one reachable",
         "Run the reachability probe on each server after its fix; edge-cache-01 recovers once the duplicate is gone.", _audit_verify),
    ],
    constraints=[_audit_clean, _keep_up(DB), _others_up()],
    limitations=LIMITS_COMMON + ["One crash cart serves one server at a time; switch-port configuration is fixed in the model (the lab changes the iDRAC side only)."],
)


# ═══ 10. CMDB reconciliation ════════════════════════════════════════════════

def _cmdb_setup(state: dict) -> None:
    _base(state)
    for s in state["servers"]:
        m.reset_parts(s)
    _finish(state)  # CMDB now equals the inventory everywhere
    web2, app, edge, web1 = (dl.server(state, i) for i in (WEB2, APP, EDGE, WEB1))
    swaps = [(web2, "PSU1", True), (app, "A2", False), (edge, "PSU2", True)]
    for srv, pid, recorded in swaps:
        p = m.ensure_parts(srv)[pid]
        old = p["serial"]
        p.update(serial=m.part_serial(srv["service_tag"], pid, "FIELD-SWAP"), origin="FIELD-SWAP")
        if recorded:
            srv["inventory"].setdefault("replacement_history", []).insert(
                0, {"time": "2026-10-19T10:00:00Z", "part": pid, "action": "replace", "old_serial": old, "new_serial": p["serial"], "case": "SR-LEGACY"})
    web1["inventory"]["parts"].append({"part_id": "PD9", "kind": "disk", "serial": "CN00DECOMMD", "part_number": "SIM-HDD-4TB-SAS-12G", "fw": "DA09"})
    edge["bmc"]["network"]["vlan"] = 100  # its iDRAC cannot be reached for inventory collection


def _cm_audit(state: dict) -> tuple[bool, str]:
    if not m.state_support(state).get("cmdb_audit_seq"):
        return False, "run the CMDB audit to list the differences between the iDRAC inventories and the CMDB"
    return True, ""


def _cm_idrac(state: dict) -> tuple[bool, str]:
    if not m.bmc_reachability(state, dl.server(state, EDGE))["reachable"]:
        return False, "edge-cache-01's iDRAC is unreachable, so its inventory cannot be collected: fix it at the crash cart (VLAN 90)"
    return True, ""


def _cm_sync(state: dict) -> tuple[bool, str]:
    if not (_cm_audit(state)[0] and _cm_idrac(state)[0]):
        return False, "audit first and make every iDRAC reachable"
    for s in state["servers"]:
        d = m.cmdb_drift(state, s)
        if d:
            return False, f"the CMDB still differs from {s['hostname']}'s inventory ({d[0]['part_id']}: {d[0]['type']})"
    return True, ""


def _cm_history(state: dict) -> tuple[bool, str]:
    if not _cm_sync(state)[0]:
        return False, "reconcile the CMDB first"
    for sid, pid in ((WEB2, "PSU1"), (APP, "A2"), (EDGE, "PSU2")):
        srv = dl.server(state, sid)
        serial = m.ensure_parts(srv)[pid]["serial"]
        if not any(h.get("new_serial") == serial for h in srv["inventory"].get("replacement_history") or []):
            return False, f"{HOSTS[sid]} has no replacement-history entry for the new {pid} serial"
    return True, ""


def _cm_clean(state: dict) -> tuple[bool, str]:
    for s in state["servers"]:
        inv = s["inventory"]
        if inv.get("warranty", {}).get("status") != "active" or not inv.get("asset_tag"):
            return False, f"the asset record of {s['hostname']} was damaged"
        for p in m.ensure_parts(s).values():
            if p["origin"] not in ("factory", "FIELD-SWAP"):
                return False, f"{p['id']} on {s['hostname']} was physically replaced: this lab is paperwork only"
    if m.state_support(state)["cases"]:
        return False, "a support case was opened: no repair is needed, only the records"
    return _nets_unchanged(EDGE)(state)


dl.register(
    "dc2-cmdb-swap-reconcile",
    title="CMDB Out of Step With the Floor After Field Part Swaps",
    ticket="Three parts were swapped in the field and one disk was retired, but the CMDB was not fully updated. Audit the CMDB against the iDRAC inventories, "
           "make every iDRAC reachable so inventory can be collected, reconcile the differences and make sure every swapped part has a history entry.",
    setup=_cmdb_setup,
    tasks=[
        ("audit", "Run the CMDB audit across the fleet",
         "Run the CMDB audit: it lists serial mismatches and records the CMDB holds for parts the iDRAC no longer sees.", _cm_audit),
        ("reach", "Make edge-cache-01's iDRAC reachable so its inventory can be collected",
         "A sync from an unreachable iDRAC is refused. Probe edge-cache-01, then correct the cause at the crash cart.", _cm_idrac),
        ("sync", "Reconcile the CMDB with every server's inventory",
         "Sync each drifted server. A record for a part the iDRAC does not see is retired only with confirm_removed.", _cm_sync),
        ("history", "Confirm each swapped part has a replacement-history entry with its new serial",
         "web-prod-02 PSU1, app-prod-01 DIMM A2 and edge-cache-01 PSU2: the sync records any swap that nobody logged.", _cm_history),
    ],
    constraints=[_cm_clean, _others_up()],
    limitations=LIMITS_COMMON + ["Inventory collection is modelled as reading the twin's part registry through a reachable iDRAC; discovery agents and CMDB integrations are not simulated."],
)
