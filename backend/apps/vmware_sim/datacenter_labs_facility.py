"""Facility labs: rack power, cooling, utility/generator, containment and leak response.

Graded on the DCIM twin's own state. Where the engine models a consequence (breaker overcurrent, feed loss, the
cooling-capacity thermal baseline) the check re-runs that engine code on a scratch copy instead of trusting a flag, so a
fix only counts if the cause is gone. `restore_pdu`, `restore_crac`, `clear_leak` and `silence` clear a symptom without
looking at the cause, so no task here is graded on "that action was called" alone.
"""

from __future__ import annotations

import copy

from . import datacenter_engine as dc
from . import datacenter_labs as dl

NOTE = ("A training model of a facility, not measurements from a real one: loads, temperatures and battery figures are "
        "simplified and no time passes between your actions.")


# ── shared setup and check helpers ───────────────────────────────────────────

def _heal_floor(state: dict) -> None:
    """The base world carries a failed PSU and GPU of its own; a facility lab starts from a healthy fleet."""
    for s in state["servers"]:
        for key in s["components"]:
            s["components"][key] = "healthy"
        s["power_state"] = "on"
        s["bmc"]["power"] = "on"
        s["power_feeds"] = ["A"]


def _settle(state: dict) -> None:
    dc._recompute_facility(state)
    dc._sync_rack_pdus(state)


def _pdus(state: dict) -> list[dict]:
    return (state.get("power_chain") or {}).get("rack_pdus") or []


def _pdu(state: dict, pdu_id: str) -> dict:
    return next((p for p in _pdus(state) if p.get("id") == pdu_id), {})


def _pdu_closed(p: dict) -> bool:
    return p.get("status") == "online" and p.get("breaker") == "closed"


def _trip(state: dict, pdu_id: str, reason: str) -> None:
    p = _pdu(state, pdu_id)
    p["status"], p["breaker"], p["trip_reason"] = "tripped", "open", reason
    dc._apply_feed_loss(state, p)
    _settle(state)


def _rack_servers(state: dict, rack: str) -> list[dict]:
    return [s for s in state.get("servers", []) if s.get("rack") == rack]


def _cording(state: dict, server_id: str) -> list[str]:
    return sorted(set(dc._server_feeds(dl.server(state, server_id))))


def _projected(state: dict, rack: str) -> tuple[dict[str, float], dict[str, float]] | None:
    """Per-feed kW if every server in the rack were powered on and every breaker closed, from the cording alone."""
    feeds = {p["feed"]: p for p in _pdus(state) if p.get("rack") == rack}
    load = {f: 0.0 for f in feeds}
    servers = _rack_servers(state, rack)
    for s in servers:
        draw = dc._ROLE_DRAW_KW.get(s.get("role"), dc._ROLE_DRAW_KW[None])
        wired = [f for f in dc._server_feeds(s) if f in feeds]
        if not wired:
            return None
        for f in wired:
            load[f] += draw / len(wired)
    if servers and load:
        load["A" if "A" in load else next(iter(load))] += dc._RACK_OVERHEAD_KW
    return load, {f: float(p.get("rating_kw") or dc.RACK_BREAKER_KW) for f, p in feeds.items()}


def _scratch_rack(state: dict, rack: str) -> dict:
    """A minimal state holding one rack, powered and closed, so the real engine code can be run on it."""
    servers = [{"id": s["id"], "rack": rack, "role": s.get("role"), "power_state": "on",
                "power_feeds": list(dc._server_feeds(s)), "bmc": {"power": "on"}}
               for s in _rack_servers(state, rack)]
    pdus = copy.deepcopy([p for p in _pdus(state) if p.get("rack") == rack])
    for p in pdus:
        p.update(status="online", breaker="closed", load_kw=0.0)
    return {"servers": servers, "power_chain": {"rack_pdus": pdus, "floor_pdus": []}, "cooling": [],
            "facility": {}, "events": []}


def _lose_feed(state: dict, rack: str, feed: str) -> dict:
    scratch = _scratch_rack(state, rack)
    p = next((x for x in scratch["power_chain"]["rack_pdus"] if x.get("feed") == feed), None)
    if p:
        p.update(status="tripped", breaker="open")
        dc._apply_feed_loss(scratch, p)
        dc._recompute_facility(scratch)
    return scratch


def _collateral(skip_pdus=(), skip_servers=(), cooling=True, utility=True):
    def pred(state: dict) -> tuple[bool, str]:
        for p in _pdus(state):
            if p["id"] not in skip_pdus and not _pdu_closed(p):
                return False, f"{p['id']} was tripped — only the faulted equipment may be touched"
        ok, why = dl.all_other_servers_up(state, set(skip_servers))
        if not ok:
            return False, why
        if cooling and any(c.get("status") != "running" for c in state.get("cooling", [])):
            return False, "a cooling unit is not running — cooling must stay up while you work"
        pc = state.get("power_chain") or {}
        if utility and ((pc.get("utility") or {}).get("status") != "online"
                        or any(u.get("on_battery") for u in pc.get("ups") or [])):
            return False, "the utility feed or UPS was disturbed — only the faulted equipment may be touched"
        return True, ""
    return pred


def _event_index(events: list[dict], needle: str) -> int | None:
    """Position of the newest matching entry (0 is the newest); None when absent."""
    for i, e in enumerate(events or []):
        if needle in (e.get("message") or ""):
            return i
    return None


# ── Lab 1: a new GPU node trips the rack breaker ─────────────────────────────

R5, R5_APP, R5_GPU2 = "R05", "srv-r05-u10", "srv-r05-u16"
R5_PDUS = ("PDU-R05", "PDU-R05-B")


def _overload_setup(state: dict) -> None:
    _heal_floor(state)
    gpu = dc._server(R5_GPU2, R5, 16, "gpu-node-02", role="gpu_node", vendor="Supermicro")
    gpu["power_feeds"] = ["A"]
    state["servers"].append(gpu)
    next(r for r in state["racks"] if r["id"] == R5)["servers"].append(R5_GPU2)
    _settle(state)  # 6.7 kW on one 5.8 kW feed: the engine's own overcurrent protection trips PDU-R05


def _ov_cording(state: dict) -> tuple[bool, str]:
    got = _projected(state, R5)
    if got is None:
        return False, "a server in R05 has no power feed"
    load, rating = got
    over = [f"feed {f} would carry {kw:.1f} kW on a {rating[f]:.1f} kW breaker" for f, kw in load.items() if kw > rating[f]]
    if over:
        return False, "the cording still overloads a circuit: " + "; ".join(over) + " — spread the servers across feeds A and B"
    return True, ""


def _ov_breaker(state: dict) -> tuple[bool, str]:
    ok, why = _ov_cording(state)
    if not ok:
        return False, "fix the cording first, otherwise the breaker trips again: " + why
    for pid in R5_PDUS:
        if not _pdu_closed(_pdu(state, pid)):
            return False, f"{pid} is still open — close the breaker once the cause is fixed"
    return True, ""


def _ov_servers(state: dict) -> tuple[bool, str]:
    ok, why = _ov_breaker(state)
    if not ok:
        return False, why
    off = [s["hostname"] for s in _rack_servers(state, R5) if s.get("power_state") != "on"]
    if off:
        return False, f"{', '.join(off)} still powered off — power the servers on from their BMC"
    return True, ""


def _ov_margin(state: dict) -> tuple[bool, str]:
    ok, why = _ov_servers(state)
    if not ok:
        return False, why
    load, _ = _projected(state, R5)
    hot = [f"feed {f} {kw:.2f} kW" for f, kw in load.items() if kw > dc.RACK_BREAKER_CONTINUOUS_KW]
    if hot:
        return False, (f"{', '.join(hot)} is above the {dc.RACK_BREAKER_CONTINUOUS_KW} kW continuous limit "
                       "(80% of the breaker) — balance the load so neither feed runs near its limit")
    return True, ""


def _ov_intact(state: dict) -> tuple[bool, str]:
    for sid in (R5_APP, R5_GPU2):
        s = dl.server(state, sid)
        if s.get("rack") != R5 or not dc._server_feeds(s):
            return False, f"{sid} was moved or left without power — keep both servers in R05 and corded"
    return _collateral(skip_pdus=R5_PDUS, skip_servers={R5_APP, R5_GPU2})(state)


dl.register(
    "dc-fac-pdu-overload-trip",
    title="R05 Breaker Tripped After gpu-node-02 Was Racked",
    ticket=("PDU-R05 tripped and app-prod-01 plus the new gpu-node-02 are dark. The GPU node was racked on feed A only. "
            "Find why it tripped, fix it so it does not trip again, and bring both servers back."),
    setup=_overload_setup,
    tasks=[
        ("cording", "Re-cord R05 so no feed is over its breaker rating",
         "Open each R05 server in the data hall and change its power cording so the load is split across feeds A and B.", _ov_cording),
        ("breaker", "Close the PDU-R05 breaker and have it hold",
         "Electrical room: close the tripped breaker. If the cording is still wrong it opens straight away again.", _ov_breaker),
        ("power", "Power app-prod-01 and gpu-node-02 on",
         "Open each server's BMC panel and issue Power on; both must stay on.", _ov_servers),
        ("margin", "Keep every feed under the 80% continuous limit",
         "Compare each feed's kW with 4.64 kW (80% of the 5.8 kW breaker) and rebalance if one feed runs close to its limit.", _ov_margin),
    ],
    constraints=[_ov_intact],
    limitations=[NOTE, "Draw is a fixed figure per server role; inrush current, PSU efficiency curves and phase balance are not modelled."],
)


# ── Lab 2: chilled-water loss takes out both CRACs ───────────────────────────

GPU1 = "srv-r03-u08"


def _crac_setup(state: dict) -> None:
    _heal_floor(state)
    chillers = state["campus"]["chillers"]
    chillers[0].update(status="tripped", cop=None)
    chillers[1].update(status="standby", cop=None)
    for c in state["cooling"]:
        c.update(status="failed", temp_c=38.4, ashrae_ok=False, load_kw=0.0)
    gpu = dl.server(state, GPU1)
    gpu["power_state"] = "off"
    gpu["bmc"]["power"] = "off"
    gpu["bmc"].setdefault("sel", []).insert(0, {"time": "", "message": "Thermal shutdown: inlet over-temperature"})
    _settle(state)


def _chiller_ok(state: dict) -> bool:
    return any(c.get("status") == "running" for c in (state.get("campus") or {}).get("chillers") or [])


def _cr_water(state: dict) -> tuple[bool, str]:
    if not _chiller_ok(state):
        return False, "no chiller is running, so the CRACs have no chilled water — restart a chiller from the Chillers room"
    return True, ""


def _cr_units(state: dict) -> tuple[bool, str]:
    ok, why = _cr_water(state)
    if not ok:
        return False, "restore chilled water first: " + why
    down = [c["id"] for c in state.get("cooling", []) if c.get("status") != "running"]
    if down:
        return False, f"{', '.join(down)} not running — restore each unit from the mechanical room"
    return True, ""


def _cr_envelope(state: dict) -> tuple[bool, str]:
    ok, why = _cr_units(state)
    if not ok:
        return False, why
    from .datacenter_facility_ops import thermal_baseline
    th = thermal_baseline(state)
    if th["deficit_kw"] > 0 or th["cold_aisle_c"] > 27.0:
        return False, (f"cold aisle would settle at {th['cold_aisle_c']} C with {th['deficit_kw']} kW of heat "
                       "that cooling cannot reject — the hall is not back inside the ASHRAE range")
    if not (state.get("facility") or {}).get("ashrae_ok", False):
        return False, "a cooling unit still reports out of range"
    return True, ""


def _cr_gpu(state: dict) -> tuple[bool, str]:
    ok, why = _cr_envelope(state)
    if not ok:
        return False, "the hall must be cool before the GPU node can be brought back: " + why
    gpu = dl.server(state, GPU1)
    if gpu.get("power_state") != "on" or (gpu.get("bmc") or {}).get("power") != "on":
        return False, "gpu-node-01 is still down from its thermal shutdown — power it on from the BMC"
    return True, ""


def _cr_intact(state: dict) -> tuple[bool, str]:
    return _collateral(skip_servers={GPU1}, cooling=False)(state)


dl.register(
    "dc-fac-crac-chilled-water-loss",
    title="Hall A Is Overheating: Both CRACs Are Down",
    ticket=("Both CRAC units in Data Hall A have stopped and the GPU node shut itself down on over-temperature. "
            "Find what the CRACs depend on, restore cooling and bring the hall back inside its temperature range."),
    setup=_crac_setup,
    tasks=[
        ("water", "Restore chilled water to the plant",
         "Open the Chillers / Towers room: CH-1 has tripped and CH-2 is on standby. Start a chiller.", _cr_water),
        ("cracs", "Restore both CRAC units",
         "Open the Mechanical room and restore each CRAC that is not running.", _cr_units),
        ("thermal", "Bring the hall back inside the ASHRAE range",
         "Check that cooling capacity covers the IT heat load and the cold aisle is at or below 27 C.", _cr_envelope),
        ("gpu", "Power the thermally shut-down GPU node back on",
         "Once the hall is cool, open gpu-node-01's BMC panel and issue Power on.", _cr_gpu),
    ],
    constraints=[_cr_intact],
    limitations=[NOTE, "Cold-aisle temperature comes from a capacity-versus-heat balance (running CRAC kW against IT kW), not airflow or CFD; "
                       "server thermal protection is represented only by the shutdown that the lab starts with."],
)


# ── Lab 3: a single-corded database dies with its feed ───────────────────────

DB = "srv-r02-u10"
R2_PDUS = ("PDU-R02", "PDU-R02-B")


def _single_setup(state: dict) -> None:
    _heal_floor(state)
    _trip(state, "PDU-R02", "upstream_fault")  # feed A trips; db-prod-01 only has a cord on A


def _sc_feed_a(state: dict) -> tuple[bool, str]:
    if not _pdu_closed(_pdu(state, "PDU-R02")):
        return False, "PDU-R02 (feed A) is still open — close its breaker from the electrical room"
    return True, ""


def _sc_up(state: dict) -> tuple[bool, str]:
    ok, why = _sc_feed_a(state)
    if not ok:
        return False, why
    if dl.server(state, DB).get("power_state") != "on":
        return False, "db-prod-01 is still down — power it on from its BMC"
    return True, ""


def _sc_cords(state: dict) -> tuple[bool, str]:
    if _cording(state, DB) != ["A", "B"]:
        return False, f"db-prod-01 is corded to {'+'.join(_cording(state, DB))} only — give it a cord on both feed A and feed B"
    if not _pdu_closed(_pdu(state, "PDU-R02-B")):
        return False, "feed B (PDU-R02-B) is not live, so a second cord would add no redundancy"
    return True, ""


def _sc_survives(state: dict) -> tuple[bool, str]:
    for check in (_sc_up, _sc_cords):
        ok, why = check(state)
        if not ok:
            return False, why
    for feed in ("A", "B"):
        sim = _lose_feed(state, "R02", feed)
        if next(s for s in sim["servers"] if s["id"] == DB)["power_state"] != "on":
            return False, f"if feed {feed} tripped now, db-prod-01 would go down"
        if any(p["breaker"] == "open" and p["feed"] != feed for p in sim["power_chain"]["rack_pdus"]):
            return False, f"losing feed {feed} would overload the other feed and trip it as well"
    return True, ""


def _sc_intact(state: dict) -> tuple[bool, str]:
    if dl.server(state, DB).get("rack") != "R02":
        return False, "db-prod-01 was moved out of R02"
    return _collateral(skip_pdus=R2_PDUS, skip_servers={DB})(state)


dl.register(
    "dc-fac-single-corded-feed-loss",
    title="db-prod-01 Went Down When One Power Feed Tripped",
    ticket=("Feed A to rack R02 tripped overnight and db-prod-01 went down with it. Restore it, then make sure one feed failing "
            "can never take it down again."),
    setup=_single_setup,
    tasks=[
        ("feed", "Close the PDU-R02 (feed A) breaker",
         "Electrical room: close the open breaker on PDU-R02.", _sc_feed_a),
        ("up", "Power db-prod-01 back on",
         "Open the BMC panel of db-prod-01 and issue Power on.", _sc_up),
        ("dual", "Cord db-prod-01 to both feed A and feed B",
         "In the server's power-cording control, choose the dual A + B option.", _sc_cords),
        ("survive", "Prove it survives losing either feed",
         "The check removes feed A, then feed B, from a copy of the rack: db-prod-01 must stay on both times.", _sc_survives),
    ],
    constraints=[_sc_intact],
    limitations=[NOTE, "A dual-corded server splits its draw evenly across live feeds; power-supply failover timing and hold-up time are not modelled."],
)


# ── Lab 4: hotspot from open containment and missing blanking panels ─────────

HOT_RACK, GAPS = "R03", (11, 17, 22)
ORIGINAL_PANELS = (3, 5, 7, 15, 20, 25, 30, 35)


def _hotspot_setup(state: dict) -> None:
    _heal_floor(state)
    from .datacenter_phase12 import build_containment
    from .datacenter_physics_ops import build_rack_fru
    from .datacenter_facility_ops import build_environmental, environmental_op
    ct = build_containment()
    ca = next(a for a in ct["aisles"] if a["id"] == "CA-A")
    ca.update(doors_closed=False, curtains_ok=False, dp_pa=2.0)
    ct["blanking_compliance_pct"] = 61
    state["containment"] = ct
    rack = next(r for r in state["racks"] if r["id"] == HOT_RACK)
    fru = build_rack_fru(HOT_RACK)
    fru["blanking_panels"] = ([{"u": u, "size_u": 1, "installed": True} for u in ORIGINAL_PANELS]
                              + [{"u": u, "size_u": 1, "installed": False} for u in GAPS])
    rack["fru"] = fru
    env = build_environmental(state["servers"])
    _, _, env = environmental_op(env, "hotspot")
    state["environmental"] = env
    _settle(state)


def _panel_map(state: dict) -> dict[int, bool]:
    rack = next((r for r in state.get("racks", []) if r.get("id") == HOT_RACK), {})
    return {p.get("u"): bool(p.get("installed")) for p in (rack.get("fru") or {}).get("blanking_panels") or []}


def _ho_doors(state: dict) -> tuple[bool, str]:
    for a in (state.get("containment") or {}).get("aisles") or []:
        if not a.get("doors_closed", True):
            return False, f"{a['id']} containment doors are open — cold air is bypassing the racks; close them"
        if float(a.get("dp_pa") or 0) < 5 and a["id"].startswith("CA"):
            return False, f"{a['id']} differential pressure is only {a.get('dp_pa')} Pa — the aisle is not sealed"
    return True, ""


def _ho_curtains(state: dict) -> tuple[bool, str]:
    gaps = [a["id"] for a in (state.get("containment") or {}).get("aisles") or [] if not a.get("curtains_ok", True)]
    if gaps:
        return False, f"curtains on {', '.join(gaps)} have a gap — hot exhaust is recirculating; repair them"
    return True, ""


def _ho_panels(state: dict) -> tuple[bool, str]:
    panels = _panel_map(state)
    open_u = [u for u in GAPS if not panels.get(u)]
    if open_u:
        return False, f"R03 still has open rack units at U{', U'.join(str(u) for u in open_u)} — fit blanking panels (the compliance % is not the evidence)"
    return True, ""


def _ho_alarm(state: dict) -> tuple[bool, str]:
    for check in (_ho_doors, _ho_curtains, _ho_panels):
        ok, why = check(state)
        if not ok:
            return False, "fix the cause before expecting the alarm to clear: " + why
    hot = next((s for s in (state.get("environmental") or {}).get("sensors") or [] if "Hot" in (s.get("location") or "")), {})
    if hot.get("status") != "ok":
        return False, "the hot-aisle sensor is still in alarm — let the monitoring scrape run (NOC) or re-check it"
    return True, ""


def _ho_intact(state: dict) -> tuple[bool, str]:
    panels = _panel_map(state)
    if any(not panels.get(u) for u in ORIGINAL_PANELS):
        return False, "a blanking panel that was already fitted was removed"
    ha = next((a for a in (state.get("containment") or {}).get("aisles") or [] if a["id"] == "HA-A"), {})
    if not ha.get("doors_closed", True):
        return False, "the hot-aisle doors were opened"
    return _collateral()(state)


dl.register(
    "dc-fac-hotspot-containment-gaps",
    title="Hot Spot at the GPU Rack: Open Containment and Missing Blanking Panels",
    ticket=("The NOC shows a hot-aisle alarm around rack R03. The cold-aisle doors were left open after a delivery and the rack "
            "has gaps between servers. Find every air leak and seal it."),
    setup=_hotspot_setup,
    tasks=[
        ("doors", "Close the cold-aisle containment doors",
         "Mechanical room, Containment panel: the CA-A doors read OPEN; toggle them closed.", _ho_doors),
        ("curtains", "Repair the containment curtain gap",
         "Same panel: the CA-A curtains read GAP; toggle them back to OK.", _ho_curtains),
        ("panels", "Fit blanking panels in every open U of rack R03",
         "Open rack R03's physics panel and fit a blanking panel in each open unit it lists as missing.", _ho_panels),
        ("alarm", "Confirm the hot-aisle alarm clears",
         "Once the air paths are sealed, the next monitoring scrape in the NOC clears the sensor.", _ho_alarm),
    ],
    constraints=[_ho_intact],
    limitations=[NOTE, "Air leaks are graded on their cause (door, curtain, panel flags); there is no airflow simulation, and the "
                       "blanking-compliance percentage is a display value that is deliberately not trusted."],
)


# ── Lab 5: utility loss, generator ride-through and clean retransfer ─────────

LOSS, GEN_ON, UTIL_BACK = "Utility feed lost", "Generator online", "Utility restored"
REQUIRED_STEPS = 5  # the sixth runbook step is optional (site failover)


def _outage_setup(state: dict) -> None:
    from .datacenter_ops_platform import build_dr_platform, dr_op
    _heal_floor(state)
    dr = build_dr_platform()
    _, _, dr, pc = dr_op(dr, state["power_chain"], state["campus"], "utility_fail")
    for u in pc["ups"]:
        u.update(battery_pct=72, runtime_min=9)
    state["dr"], state["power_chain"] = dr, pc
    _settle(state)


def _dr_events(state: dict) -> list[dict]:
    return (state.get("dr") or {}).get("events") or []


def _ou_generator(state: dict) -> tuple[bool, str]:
    ev = _dr_events(state)
    gen, loss = _event_index(ev, GEN_ON), _event_index(ev, LOSS)
    if gen is None or loss is None or gen > loss:
        return False, "the generator was never started after the utility loss — the batteries last minutes, the outage hours"
    return True, ""


def _ou_load(state: dict) -> tuple[bool, str]:
    ok, why = _ou_generator(state)
    if not ok:
        return False, why
    return dl.all_other_servers_up(state, set())


def _ou_retransfer(state: dict) -> tuple[bool, str]:
    ok, why = _ou_generator(state)
    if not ok:
        return False, why
    pc = state.get("power_chain") or {}
    ev = _dr_events(state)
    back, gen = _event_index(ev, UTIL_BACK), _event_index(ev, GEN_ON)
    if (pc.get("utility") or {}).get("status") != "online" or (pc.get("ats") or {}).get("status") != "on_utility":
        return False, "the site is not back on utility power — restore the utility feed so the ATS retransfers"
    if back is None or back > gen:
        return False, "utility was restored before the generator carried the load — ride the outage on the generator first"
    if (pc.get("generator") or {}).get("status") != "standby" or any(u.get("on_battery") for u in pc.get("ups") or []):
        return False, "the generator is still running or a UPS is still on battery"
    return True, ""


def _ou_runbook(state: dict) -> tuple[bool, str]:
    ok, why = _ou_retransfer(state)
    if not ok:
        return False, why
    dr = state.get("dr") or {}
    steps = (dr.get("runbook_steps") or [])[:REQUIRED_STEPS]
    missing = [s for s in steps if s not in (dr.get("completed_steps") or [])]
    if missing:
        return False, f"runbook step not signed off: {missing[0]}"
    if dr.get("mode") in ("utility_loss", "on_generator"):
        return False, f"the DR state is still '{dr.get('mode')}'"
    return True, ""


def _ou_intact(state: dict) -> tuple[bool, str]:
    sites = {s.get("id"): s for s in (state.get("dr") or {}).get("sites") or []}
    if sites.get("dc1-primary", {}).get("role") != "active":
        return False, "the site was failed over to dc2-dr — this outage is handled on site"
    return _collateral(utility=False)(state)


dl.register(
    "dc-fac-utility-loss-generator-ride",
    title="Utility Power Lost: Ride the Outage on the Generator",
    ticket=("The utility feed dropped and the UPS banks are on battery with about nine minutes left. The grid operator says "
            "four hours. Keep IT up on the generator, then return to utility cleanly and close out the DR runbook."),
    setup=_outage_setup,
    tasks=[
        ("generator", "Start the generator while the site is on battery",
         "Electrical room, DR / Failover panel: start the generator and check the ATS moved to it.", _ou_generator),
        ("load", "Keep every server running through the transfer",
         "After the generator takes the load, confirm no server dropped.", _ou_load),
        ("retransfer", "Return to utility and stand the generator down",
         "When the utility is back, restore it so the ATS retransfers and the generator goes to standby.", _ou_retransfer),
        ("runbook", "Sign off the DR runbook steps",
         "In the DR panel, mark each of the first five runbook steps done; the optional site failover is not needed.", _ou_runbook),
    ],
    constraints=[_ou_intact],
    limitations=[NOTE, "Battery runtime is a displayed figure that does not run down while you work, so the ordering of "
                       "generator start before retransfer is checked from the DR event log rather than from a timer."],
)


# ── Lab 6: underfloor leak on the liquid-cooling loop ────────────────────────

CDU_LEAK, CDU_SPARE = "CDU-1", "CDU-2"


def _leak_setup(state: dict) -> None:
    from .datacenter_facility_ops import build_environmental, environmental_op
    from .datacenter_plant_provision import build_liquid_cooling, liquid_cooling_op
    _heal_floor(state)
    env = build_environmental(state["servers"])
    _, _, env = environmental_op(env, "trip_leak", sensor_id="LEAK-02")
    state["environmental"] = env
    loop = build_liquid_cooling(state["servers"])
    _, _, loop = liquid_cooling_op(loop, "inject_leak")
    state["liquid_cooling"] = loop
    _settle(state)


def _cdu(state: dict, cdu_id: str) -> dict:
    return next((c for c in (state.get("liquid_cooling") or {}).get("cdus") or [] if c.get("id") == cdu_id), {})


def _lk_isolate(state: dict) -> tuple[bool, str]:
    c = _cdu(state, CDU_LEAK)
    if c.get("status") == "running" or float(c.get("flow_lpm") or 0) > 0:
        return False, "CDU-1 is still pumping into the leaking loop — stop the leaking CDU first"
    return True, ""


def _lk_cover(state: dict) -> tuple[bool, str]:
    ok, why = _lk_isolate(state)
    if not ok:
        return False, why
    spare = _cdu(state, CDU_SPARE)
    if spare.get("status") != "running":
        return False, "CDU-2 is not running, so the GPU rack has lost its liquid cooling — start the standby CDU"
    loop = state["liquid_cooling"]
    load = sum(float(c.get("load_kw") or 0) for c in loop.get("cdus") or [] if c.get("status") == "running")
    cap = sum(float(c.get("capacity_kw") or 0) for c in loop.get("cdus") or [] if c.get("status") == "running")
    if load > cap:
        return False, "the running CDUs are over capacity"
    ev = loop.get("events") or []
    stopped = _event_index(ev, f"{CDU_LEAK} stopped")
    started = [i for i, e in enumerate(ev) if f"{CDU_SPARE} started" in (e.get("message") or "")]
    if stopped is None or not any(i > stopped for i in started):
        return False, "the standby CDU must be started before the leaking one is stopped, or the GPU rack runs uncooled"
    gpu = dl.server(state, GPU1)
    if gpu.get("power_state") != "on":
        return False, "gpu-node-01 was shut down — keep it running on the standby CDU"
    man = next((m for m in loop.get("manifolds") or [] if m.get("rack") == "R03"), {})
    if any(not q.get("connected") for q in man.get("qd_couplings") or []):
        return False, "a rack manifold coupling was disconnected"
    return True, ""


def _lk_dry(state: dict) -> tuple[bool, str]:
    ok, why = _lk_isolate(state)
    if not ok:
        return False, "the source is not isolated, so the sensors cannot be called dry: " + why
    wet = [s["id"] for s in (state.get("environmental") or {}).get("sensors") or []
           if s.get("type") == "water_leak" and (s.get("wet") or s.get("status") != "ok")]
    if wet:
        return False, f"leak sensor {', '.join(wet)} is still wet or in alarm — acknowledge it in the NOC environmental panel"
    return True, ""


def _lk_loop(state: dict) -> tuple[bool, str]:
    ok, why = _lk_isolate(state)
    if not ok:
        return False, why
    loop = state.get("liquid_cooling") or {}
    if loop.get("leak_detected") or loop.get("loop_status") != "online":
        return False, "the liquid loop still reports a leak or is not online — clear it from the liquid cooling panel"
    return True, ""


def _lk_intact(state: dict) -> tuple[bool, str]:
    return _collateral()(state)


dl.register(
    "dc-fac-underfloor-leak-response",
    title="Water Detected Under the Floor at the CDU Row",
    ticket=("The underfloor leak sensor by the CDU row is wet and the liquid loop is in alarm. Contain it without cooking the "
            "GPU rack that CDU-1 feeds."),
    setup=_leak_setup,
    tasks=[
        ("isolate", "Isolate the leaking CDU",
         "Mechanical room, liquid loop panel: stop CDU-1, the unit feeding the leaking loop.", _lk_isolate),
        ("cover", "Keep the GPU rack cooled by the standby CDU, started first",
         "Start CDU-2 before CDU-1 is stopped; the GPU node and its manifold must stay up.", _lk_cover),
        ("dry", "Acknowledge the underfloor sensors once the source is isolated",
         "NOC environmental panel: clear the leak sensors after the leaking CDU is stopped.", _lk_dry),
        ("loop", "Bring the liquid loop out of alarm",
         "Liquid cooling panel: clear the leak flag and confirm the loop reads online on CDU-2.", _lk_loop),
    ],
    constraints=[_lk_intact],
    limitations=[NOTE, "The leak has no volume and the floor does not flood: containment is graded on isolating the source and "
                       "keeping the GPU rack cooled, not on water spread."],
)
