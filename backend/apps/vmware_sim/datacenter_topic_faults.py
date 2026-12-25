"""Data-centre fault families for the combined-ticket labs, one group per slug topic (see ``infra_fault_kit``).

They use only the hall model's public state and actions. Each plants two related defects, so each has two tasks.
"""
from __future__ import annotations

from . import datacenter_labs as dl
from .infra_fault_kit import family


def fam(topic, name, variants, keep=(), **kw):
    family("datacenter", topic, name, variants,
           keep=[(lambda s, v: dl.all_other_servers_up(s, set())[0], "a server was powered down; only the faulted equipment may be touched")] + list(keep), **kw)


def V(*rows, keys):
    return [dict(zip(keys.split(), r)) for r in rows]


def one(items, **match) -> dict:
    return next((i for i in items if all(i.get(k) == val for k, val in match.items())), {})


def rack(s, rid):
    """The rack with its furniture built (a new lab session builds it lazily, after the faults are planted)."""
    from .datacenter_physics_ops import build_rack_fru
    r = one(s["racks"], id=rid)
    if not r.get("fru"):
        r["fru"] = build_rack_fru(rid)
    return r


def fru(s, rid):
    from .datacenter_plant_provision import densify_rack_fru
    return densify_rack_fru(rack(s, rid).setdefault("fru", {}), rid)


def server(s, aid):
    return one(s["servers"], id=aid)


def pdu(s, pid):
    return one(s["power_chain"]["rack_pdus"], id=pid)


def both(a_out, a_do, a_pred, a_why, b_out, b_do, b_pred, b_why):
    return [("a", a_out, a_do, a_pred, a_why), ("b", b_out, b_do, b_pred, b_why)]


# ═══ racks ═══════════════════════════════════════════════════════════════════

def _pull_panels(s, v):
    for p in rack(s, v["r"])["fru"]["blanking_panels"]:
        if p["u"] in (v["u1"], v["u2"]):
            p["installed"] = False


def _panel(s, r, u):
    return one(rack(s, r)["fru"]["blanking_panels"], u=u).get("installed") is True


def _neglected(s, v):
    fru(s, v["r"])["grounding_strap"] = {"installed": True, "torque_nm": 0.0, "status": "loose"}
    one(rack(s, v["r"])["fru"]["blanking_panels"], u=v["u"])["installed"] = False


fam("racks", "audit", V(("R07", 3), ("R02", 15), ("R09", 25), ("R10", 35), keys="r u"),
    title="Rack {r} failed its audit: loose ground strap, open U{u}",
    ticket="The rack audit of {r} found the grounding strap lug loose and no blanking panel at U{u}.",
    goal="The strap of {r} is torqued and U{u} is blanked.",
    fix="Rack {r} -> torque the ground lug; install a blanking panel at U{u}.", look="Inspect {r} against the audit sheet.",
    approach="Close both findings.", learn="Audit findings are safety and airflow items, both",
    setup=_neglected,
    checks=both("{r} strap is torqued", "Torque the lug", lambda s, v: _grounded(s, v["r"]), "the {r} strap is loose",
                "U{u} of {r} is blanked", "Install a panel at U{u}", lambda s, v: _panel(s, v["r"], v["u"]), "U{u} is open"),
    steps=lambda v: [("rack_fru_ops", {"rack_id": v["r"], "op": "torque_ground"}), ("install_blanking", {"rack_id": v["r"], "u": v["u"]})])


fam("racks", "blanking", V(("R01", 3, 5), ("R03", 15, 20), ("R05", 7, 25), ("R08", 30, 35), keys="r u1 u2"),
    title="Rack {r} is missing blanking panels at U{u1} and U{u2}",
    ticket="A server was pulled from {r} and the openings at U{u1} and U{u2} were left bare, so hot air recirculates to the intake.",
    goal="Blanking panels are installed at U{u1} and U{u2} of {r}.",
    fix="Rack {r} -> install blanking panel at U{u1} and U{u2}.", look="Inspect the front of {r}.", approach="Close each open U with a panel.",
    learn="Open rack units short-circuit cold and hot air",
    setup=_pull_panels,
    checks=both("U{u1} of {r} is blanked", "Install at U{u1}", lambda s, v: _panel(s, v["r"], v["u1"]), "U{u1} is open",
                "U{u2} of {r} is blanked", "Install at U{u2}", lambda s, v: _panel(s, v["r"], v["u2"]), "U{u2} is open"),
    steps=lambda v: [("install_blanking", {"rack_id": v["r"], "u": v["u1"]}), ("install_blanking", {"rack_id": v["r"], "u": v["u2"]})])


def _loose(s, v):
    for r in (v["x"], v["y"]):
        fru(s, r)["grounding_strap"] = {"installed": True, "torque_nm": 0.0, "status": "loose"}


def _grounded(s, r):
    g = rack(s, r)["fru"]["grounding_strap"]
    return g["status"] == "ok" and g["torque_nm"] >= 5


fam("racks", "grounding", V(("R02", "R03"), ("R04", "R07"), ("R05", "R10"), ("R06", "R08"), keys="x y"),
    title="Grounding straps on {x} and {y} are loose",
    ticket="The electrical audit found the grounding strap lugs on racks {x} and {y} loose (no torque).",
    goal="Both straps are torqued to specification (5 N·m).",
    fix="Rack {x} and {y} -> torque the ground lug.", look="Read the grounding strap state on both racks.", approach="Torque each lug.",
    learn="An untorqued bond is not a bond",
    setup=_loose,
    checks=both("{x} strap is torqued", "Torque {x}", lambda s, v: _grounded(s, v["x"]), "{x} strap is loose",
                "{y} strap is torqued", "Torque {y}", lambda s, v: _grounded(s, v["y"]), "{y} strap is loose"),
    steps=lambda v: [("rack_fru_ops", {"rack_id": v["x"], "op": "torque_ground"}), ("rack_fru_ops", {"rack_id": v["y"], "op": "torque_ground"})])


def _nuts(s, v):
    for u in (v["u"], v["w"]):
        one(fru(s, v["r"])["cage_nuts"], u=u)["front_left"] = False


def _nut(s, r, u):
    return one(rack(s, r)["fru"]["cage_nuts"], u=u)["front_left"]


fam("racks", "cagenut", V(("R07", 2, 5), ("R08", 3, 6), ("R09", 4, 7), ("R10", 1, 8), keys="r u w"),
    title="Rack {r} has no front-left cage nuts at U{u} and U{w}",
    ticket="Rail kits cannot be mounted at U{u} and U{w} of {r}: the front-left cage nuts are missing.",
    goal="Front-left cage nuts are fitted at U{u} and U{w} of {r}.",
    fix="Rack {r} -> cage nuts -> fit U{u} FL and U{w} FL.", look="Look at the cage nut map of {r}.", approach="Fit both missing nuts.",
    learn="A rail needs its nuts before it can carry load",
    setup=_nuts,
    checks=both("Front-left nut at U{u}", "Fit U{u}", lambda s, v: _nut(s, v["r"], v["u"]), "the U{u} nut is missing",
                "Front-left nut at U{w}", "Fit U{w}", lambda s, v: _nut(s, v["r"], v["w"]), "the U{w} nut is missing"),
    steps=lambda v: [("rack_fru_ops", {"rack_id": v["r"], "op": "install_cage_nut", "u": v[k], "side": "front_left"}) for k in ("u", "w")])


def _baffles(s, v):
    for r in (v["x"], v["y"]):
        one(fru(s, r)["airflow_baffles"], id="BAF-TOP")["status"] = "removed"


def _baffle(s, r):
    return one(rack(s, r)["fru"]["airflow_baffles"], id="BAF-TOP")["status"] == "installed"


fam("racks", "baffle", V(("R01", "R02"), ("R03", "R05"), ("R04", "R08"), ("R06", "R07"), keys="x y"),
    title="The top airflow baffle is out of racks {x} and {y}",
    ticket="Racks {x} and {y} were serviced and their top airflow baffles are still on the cart.",
    goal="BAF-TOP is installed in {x} and {y}.",
    fix="Rack {x} and {y} -> refit BAF-TOP.", look="Read the baffle state of both racks.", approach="Refit each baffle.",
    learn="Baffles stop exhaust wrapping around the equipment",
    setup=_baffles,
    checks=both("BAF-TOP of {x} is installed", "Refit in {x}", lambda s, v: _baffle(s, v["x"]), "the {x} top baffle is out",
                "BAF-TOP of {y} is installed", "Refit in {y}", lambda s, v: _baffle(s, v["y"]), "the {y} top baffle is out"),
    steps=lambda v: [("rack_fru_ops", {"rack_id": v[k], "op": "toggle_baffle", "baffle_id": "BAF-TOP"}) for k in ("x", "y")])

# ═══ cooling ═════════════════════════════════════════════════════════════════


def loop(s):
    from .datacenter_plant_provision import build_liquid_cooling
    if not s.get("liquid_cooling"):
        s["liquid_cooling"] = build_liquid_cooling(s.get("servers") or [])
    return s["liquid_cooling"]


def cdu(s, cid):
    return one(loop(s)["cdus"], id=cid)


def _stop_cdu(s, v):
    cdu(s, "CDU-1").update(status="stopped", flow_lpm=0, pump_rpm=0, load_kw=0, supply_setpoint_c=v["bad"])
    loop(s)["loop_status"] = "degraded"


fam("cooling", "cdu", V((28, 18), (30, 18), (32, 18), (34, 18), keys="bad good"),
    title="CDU-1 is stopped and its setpoint drifted to {bad} C",
    ticket="The liquid loop is degraded: CDU-1 is not pumping, and its supply setpoint reads {bad} C instead of {good} C.",
    goal="CDU-1 runs with a {good} C supply setpoint.",
    fix="Liquid cooling -> start CDU-1; set its setpoint to {good} C.", look="Read the CDU states and setpoints.", approach="Restart the pump, then correct the setpoint.",
    learn="A warm supply setpoint throttles liquid-cooled GPUs",
    setup=_stop_cdu,
    checks=both("CDU-1 is running", "Start CDU-1", lambda s, v: cdu(s, "CDU-1")["status"] == "running", "CDU-1 is stopped",
                "CDU-1 setpoint is {good} C", "Set {good} C", lambda s, v: cdu(s, "CDU-1")["supply_setpoint_c"] == v["good"], "the setpoint is wrong"),
    steps=lambda v: [("liquid_cooling_ops", {"op": "start_cdu", "cdu_id": "CDU-1"}), ("liquid_cooling_ops", {"op": "set_setpoint", "cdu_id": "CDU-1", "temp_c": v["good"]})])


def _setpoints(s, v):
    for c in ("CDU-1", "CDU-2"):
        cdu(s, c)["supply_setpoint_c"] = v["bad"]


fam("cooling", "setpoint", V((12, 18), (13, 18), (27, 18), (29, 18), keys="bad good"),
    title="Both CDU setpoints are at {bad} C",
    ticket="Both CDUs were set to {bad} C during commissioning. The loop design supply temperature is {good} C.",
    goal="CDU-1 and CDU-2 use a {good} C setpoint.",
    fix="Liquid cooling -> set CDU-1 and CDU-2 to {good} C.", look="Compare the setpoints with the design value.", approach="Set both, so a failover keeps the same temperature.",
    learn="Too cold condenses, too warm throttles",
    setup=_setpoints,
    checks=both("CDU-1 is at {good} C", "Set CDU-1", lambda s, v: cdu(s, "CDU-1")["supply_setpoint_c"] == v["good"], "CDU-1 setpoint is wrong",
                "CDU-2 is at {good} C", "Set CDU-2", lambda s, v: cdu(s, "CDU-2")["supply_setpoint_c"] == v["good"], "CDU-2 setpoint is wrong"),
    steps=lambda v: [("liquid_cooling_ops", {"op": "set_setpoint", "cdu_id": c, "temp_c": v["good"]}) for c in ("CDU-1", "CDU-2")])


def aisle(s, aid):
    from .datacenter_phase12 import build_containment
    if not s.get("containment"):
        s["containment"] = build_containment()
    return one(s["containment"]["aisles"], id=aid)


_AISLE_ITEM = {"doors": "doors_closed", "curtain": "curtains_ok"}


def _breach(s, v):
    aisle(s, v["x"])[_AISLE_ITEM[v["p"]]] = False
    aisle(s, v["y"])[_AISLE_ITEM[v["q"]]] = False


def _aisle_action(a, part):
    return ("containment_ops", {"op": "toggle_door" if part == "doors" else "toggle_curtain", "aisle_id": a})


fam("cooling", "containment", V(("CA-A", "doors", "HA-A", "doors"), ("CA-A", "curtain", "HA-A", "curtain"), ("CA-A", "doors", "HA-A", "curtain"), ("CA-A", "curtain", "HA-A", "doors"), keys="x p y q"),
    title="Containment is breached: {x} {p} and {y} {q}",
    ticket="Intake temperatures are creeping up. Containment shows a problem with the {p} of {x} and the {q} of {y}.",
    goal="The {p} of {x} and the {q} of {y} are closed and intact.",
    fix="Containment -> restore {x} {p} and {y} {q}.", look="Open the containment panel.", approach="Close or re-hang each breached element.",
    learn="Containment only works when it is complete",
    setup=_breach,
    checks=both("{x} {p} restored", "Fix {x}", lambda s, v: aisle(s, v["x"])[_AISLE_ITEM[v["p"]]], "{x} {p} is still breached",
                "{y} {q} restored", "Fix {y}", lambda s, v: aisle(s, v["y"])[_AISLE_ITEM[v["q"]]], "{y} {q} is still breached"),
    steps=lambda v: [_aisle_action(v["x"], v["p"]), _aisle_action(v["y"], v["q"])])

# ═══ pdu ═════════════════════════════════════════════════════════════════════


def _trip(s, v):
    for p in (v["x"], v["y"]):
        pdu(s, p).update(status="tripped", breaker="open")


def _live(s, p):
    return pdu(s, p)["status"] == "online" and pdu(s, p)["breaker"] == "closed"


fam("pdu", "breaker", V(("PDU-R07", "PDU-R08"), ("PDU-R09", "PDU-R10"), ("PDU-R02-B", "PDU-R04-B"), ("PDU-R05-B", "PDU-R01-B"), keys="x y"),
    title="Breakers on {x} and {y} are tripped",
    ticket="Monitoring shows {x} and {y} open after an overnight transient. The load check is done; re-close them.",
    goal="{x} and {y} are online with their breakers closed.",
    fix="Power -> restore {x} and {y}.", look="Read the rack PDU table.", approach="Re-close each breaker.",
    learn="A tripped strip silently removes redundancy",
    setup=_trip,
    checks=both("{x} is online", "Restore {x}", lambda s, v: _live(s, v["x"]), "{x} is tripped",
                "{y} is online", "Restore {y}", lambda s, v: _live(s, v["y"]), "{y} is tripped"),
    steps=lambda v: [("restore_pdu", {"pdu_id": v["x"]}), ("restore_pdu", {"pdu_id": v["y"]})])


def outlet(s, r, n):
    return one(rack(s, r)["fru"]["pdu_outlets"], id=f"{r}-OUT-{n:02d}")


def _outlets(s, v):
    for n in (v["m"], v["n"]):
        outlet(s, v["r"], n).update(breaker="open", energized=False, led="off", load_w=0)


fam("pdu", "outlet", V(("R01", 1, 2), ("R03", 3, 4), ("R06", 2, 4), ("R08", 1, 3), keys="r m n"),
    title="Two outlets of the {r} PDU are switched off",
    ticket="Outlets {m} and {n} on the rack {r} PDU show open breakers and dark LEDs; equipment is waiting to be powered from them.",
    goal="Outlets {m} and {n} of {r} are energised.",
    fix="Rack {r} -> PDU outlets -> close {r}-OUT-0{m} and {r}-OUT-0{n}.", look="Read the outlet LEDs of {r}.", approach="Close each outlet breaker.",
    learn="Outlet-level breakers isolate single devices",
    setup=_outlets,
    checks=both("Outlet {m} is live", "Close outlet {m}", lambda s, v: outlet(s, v["r"], v["m"])["energized"], "outlet {m} is off",
                "Outlet {n} is live", "Close outlet {n}", lambda s, v: outlet(s, v["r"], v["n"])["energized"], "outlet {n} is off"),
    steps=lambda v: [("pdu_outlet_toggle", {"rack_id": v["r"], "outlet_id": f"{v['r']}-OUT-{v[k]:02d}"}) for k in ("m", "n")])


def _feeds(s, aid):
    return server(s, aid).get("power_feeds") or []


def _cords(s, v):
    for aid, out in ((v["x"], v["fx"]), (v["y"], v["fy"])):
        server(s, aid)["power_feeds"] = ["B" if out == "A" else "A"]  # one cord out, still powered by the other feed


def _cord_fam(topic, name, variants, title, ticket, learn):
    fam(topic, name, variants, title=title, ticket=ticket,
        goal="{x} and {y} are corded to both feed A and feed B again.",
        fix="Server {x} -> plug the feed {fx} cord; server {y} -> plug the feed {fy} cord.", look="Check the power cords of both servers.",
        approach="Reconnect each cord; the server stays up meanwhile.", learn=learn, setup=_cords,
        checks=both("{x} is dual-corded", "Plug {x}", lambda s, v: {"A", "B"} <= set(_feeds(s, v["x"])), "{x} feed {fx} is unplugged",
                    "{y} is dual-corded", "Plug {y}", lambda s, v: {"A", "B"} <= set(_feeds(s, v["y"])), "{y} feed {fy} is unplugged"),
        steps=lambda v: [("set_server_power_feeds", {"asset_id": v[k], "power_feeds": ["A", "B"]}) for k in ("x", "y")])


_CORD = "x fx y fy"
_cord_fam("pdu", "cord", V(("srv-r01-u12", "A", "srv-r02-u10", "B"), ("srv-r03-u08", "B", "srv-r04-u06", "B"), ("srv-r05-u10", "A", "srv-r06-u08", "B"), ("srv-r01-u14", "B", "srv-r03-u08", "A"), keys=_CORD),
          "PDU cords are out on {x} and {y}", "The PDU audit found the feed {fx} cord of {x} and the feed {fy} cord of {y} unplugged at the strip.",
          "A dual-corded server with one cord out has no redundancy")

# ═══ ups ═════════════════════════════════════════════════════════════════════


def strings(s):
    from .datacenter_facility_ops import ensure_campus_plant
    return ensure_campus_plant(s.setdefault("campus", {}), s.get("power_chain"))["battery_strings"]


def _stale(s, v):
    for row in strings(s):
        row.update(soc_pct=v["soc"], status=v["status"])


def _fresh(s, sid):
    row = one(strings(s), id=sid)
    return row["status"] == "float" and row["soc_pct"] == 100


fam("ups", "telemetry", V((0, "unknown"), (41, "stale"), (12, "offline"), (63, "fault"), keys="soc status"),
    title="UPS battery strings report {status} at {soc}%",
    ticket="The UPS units are on utility with full batteries, but the battery room shows both strings '{status}' at {soc}%.",
    goal="STR-A and STR-B report float at the UPS charge level.",
    fix="Campus plant -> sync battery telemetry.", look="Compare the UPS battery charge with the string readings.", approach="Resynchronise the string telemetry.",
    learn="Check the reading against a second source before replacing batteries",
    setup=_stale,
    checks=both("STR-A reads correctly", "Sync telemetry", lambda s, v: _fresh(s, "STR-A"), "STR-A is still {status}",
                "STR-B reads correctly", "Sync telemetry", lambda s, v: _fresh(s, "STR-B"), "STR-B is still {status}"),
    steps=lambda v: [("campus_plant_ops", {"op": "sync_battery"})])

fam("ups", "bfeed", V(("PDU-R01-B", "PDU-R02-B"), ("PDU-R03-B", "PDU-R04-B"), ("PDU-R05-B", "PDU-R06-B"), ("PDU-R07-B", "PDU-R08-B"), keys="x y"),
    title="B-feed breakers left open after UPS maintenance ({x}, {y})",
    ticket="The UPS-B maintenance is closed, but {x} and {y} on the B feed were never re-closed.",
    goal="{x} and {y} are back on line.",
    fix="Power -> restore {x} and {y}.", look="Check every B-feed strip after UPS work.", approach="Re-close the breakers that were opened for the work.",
    learn="Maintenance is not finished until redundancy is back",
    setup=_trip,
    checks=both("{x} is online", "Restore {x}", lambda s, v: _live(s, v["x"]), "{x} is open",
                "{y} is online", "Restore {y}", lambda s, v: _live(s, v["y"]), "{y} is open"),
    steps=lambda v: [("restore_pdu", {"pdu_id": v["x"]}), ("restore_pdu", {"pdu_id": v["y"]})])

_cord_fam("ups", "cord", V(("srv-r02-u10", "A", "srv-r04-u06", "A"), ("srv-r06-u08", "A", "srv-r01-u14", "A"), ("srv-r05-u10", "B", "srv-r02-u10", "A"), ("srv-r04-u06", "B", "srv-r01-u12", "B"), keys=_CORD),
          "UPS-fed cords of {x} and {y} were not reconnected", "After the UPS bypass work, the feed {fx} cord of {x} and the feed {fy} cord of {y} are still disconnected.",
          "After UPS work, verify both power paths of every server")

# ═══ fiber ═══════════════════════════════════════════════════════════════════


def opt(s):
    from .datacenter_facility_ops import build_optical
    if not s.get("optical"):
        s["optical"] = build_optical()
    return s["optical"]


def trunk(s, t):
    return one(opt(s)["trunks"], id=t)


def carrier(s, c):
    return one(opt(s)["fef"]["carriers"], id=c)


def xc(s, x):
    return one(opt(s)["mmr"]["cross_connects"], id=x)


def _cut(s, v):
    for t in (v["x"], v["y"]):
        trunk(s, t).update(status="cut", loss_db=99.0)


fam("fiber", "twocuts", V(("TRK-MPO-01", "TRK-MPO-02"), ("TRK-MPO-02", "TRK-MPO-03"), ("TRK-MPO-01", "TRK-MPO-03"), ("TRK-MPO-03", "TRK-MPO-01"), keys="x y"),
    title="Trunks {x} and {y} are cut",
    ticket="Contractors damaged the overhead tray: {x} and {y} both show no light.",
    goal="Both trunks are repaired.",
    fix="Optical -> repair {x} and {y}.", look="Read the trunk loss figures (OTDR locates the break).", approach="Repair each trunk.",
    learn="A cut trunk takes every fibre in it",
    setup=_cut,
    checks=both("{x} is repaired", "Repair {x}", lambda s, v: trunk(s, v["x"])["status"] == "ok", "{x} is cut",
                "{y} is repaired", "Repair {y}", lambda s, v: trunk(s, v["y"])["status"] == "ok", "{y} is cut"),
    steps=lambda v: [("optical_ops", {"op": "repair_fiber", "trunk_id": v["x"]}), ("optical_ops", {"op": "repair_fiber", "trunk_id": v["y"]})])


def _carrier(s, v):
    carrier(s, v["c"])["status"] = "down"
    trunk(s, v["t"]).update(status="cut", loss_db=99.0)


fam("fiber", "carrier", V(("CARRIER-A", "TRK-MPO-01"), ("CARRIER-B", "TRK-MPO-02"), ("CARRIER-A", "TRK-MPO-03"), ("CARRIER-B", "TRK-MPO-01"), keys="c t"),
    title="{c} is down and {t} is broken",
    ticket="The DWDM circuit on {c} is down, and the MPO trunk {t} shows a break. Both must carry light again.",
    goal="{c} is up and {t} is repaired.",
    fix="Optical -> carrier up {c}; repair {t}.", look="Read carrier and trunk state.", approach="Restore the circuit and repair the trunk.",
    learn="Carrier and premises faults are separate and need separate fixes",
    setup=_carrier,
    checks=both("{c} is up", "Bring up {c}", lambda s, v: carrier(s, v["c"])["status"] == "up", "{c} is down",
                "{t} is repaired", "Repair {t}", lambda s, v: trunk(s, v["t"])["status"] == "ok", "{t} is cut"),
    steps=lambda v: [("optical_ops", {"op": "carrier_up", "carrier_id": v["c"]}), ("optical_ops", {"op": "repair_fiber", "trunk_id": v["t"]})])


def _dark(s, v):
    xc(s, v["x"]).update(status="dark", z="none")
    trunk(s, v["t"]).pop("otdr", None)


fam("fiber", "crossconnect", V(("XC-01", "TRK-MPO-01"), ("XC-02", "TRK-MPO-02"), ("XC-03", "TRK-MPO-03"), ("XC-01", "TRK-MPO-02"), keys="x t"),
    title="Cross-connect {x} is dark",
    ticket="{x} in the meet-me room is dark. Activate it to cust-spine and prove the span on {t} with an OTDR trace.",
    goal="{x} is active and {t} has a clean OTDR result.",
    fix="Optical -> activate {x}; OTDR {t}.", look="Read the meet-me room cross-connects.", approach="Patch the cross-connect, then certify the span.",
    learn="A circuit is handed over with a measurement, not a lit LED",
    setup=_dark,
    checks=both("{x} is active", "Activate {x}", lambda s, v: xc(s, v["x"])["status"] == "active" and xc(s, v["x"])["z"] == "cust-spine", "{x} is dark",
                "{t} has a clean OTDR trace", "Run OTDR on {t}", lambda s, v: trunk(s, v["t"])["otdr"]["clean"], "no clean OTDR trace for {t}"),
    steps=lambda v: [("optical_ops", {"op": "activate_xc", "xc_id": v["x"]}), ("optical_ops", {"op": "otdr", "trunk_id": v["t"]})])


def uplink(s):
    return one(opt(s)["idf"]["uplinks"], id="UL-IDF-MDF")


def _idf(s, v):
    uplink(s)["status"] = "down"
    opt(s)["idf"]["access_switch"]["status"] = "degraded"
    carrier(s, v["c"])["status"] = "down"


fam("fiber", "idf", V(("CARRIER-A",), ("CARRIER-B",), keys="c"),
    title="The IDF fibre uplink and {c} are both down",
    ticket="Floor L2 lost its uplink to the MDF, and {c} is down at the same time.",
    goal="UL-IDF-MDF and {c} are up.",
    fix="Optical -> bring up UL-IDF-MDF and {c}.", look="Read the IDF panel and carriers.", approach="Restore both links.",
    learn="An access closet is only as alive as its uplink",
    setup=_idf,
    checks=both("The IDF uplink is up", "Restore UL-IDF-MDF", lambda s, v: uplink(s)["status"] == "up", "the IDF uplink is down",
                "{c} is up", "Bring up {c}", lambda s, v: carrier(s, v["c"])["status"] == "up", "{c} is down"),
    steps=lambda v: [("optical_ops", {"op": "idf_uplink_toggle", "uplink_id": "UL-IDF-MDF"}), ("optical_ops", {"op": "carrier_up", "carrier_id": v["c"]})])

# ═══ inventory ═══════════════════════════════════════════════════════════════


def plant(s):
    from .datacenter_facility_ops import ensure_campus_plant
    return ensure_campus_plant(s.setdefault("campus", {}), s.get("power_chain"))


def bin_(s, b):
    return one(plant(s)["spares"]["bins"], id=b)


def _empty(s, v):
    bin_(s, v["x"])["qty"] = 0
    bin_(s, v["y"])["qty"] = 0


def _stocked(s, b):
    return bin_(s, b)["qty"] >= bin_(s, b)["min_qty"]


fam("inventory", "restock", V(("BIN-PSU", "BIN-DIMM", 2, 2), ("BIN-SSD", "BIN-DAC", 2, 4), ("BIN-PSU", "BIN-SSD", 2, 2), ("BIN-DIMM", "BIN-DAC", 2, 4), keys="x y qx qy"),
    title="Spare bins {x} and {y} are empty",
    ticket="The cycle count found {x} and {y} empty. The delivery is on your bench; book stock in until each bin is back at its minimum.",
    goal="{x} holds at least {qx} and {y} at least {qy}.",
    fix="Spares -> restock {x} to {qx} or more and {y} to {qy} or more.", look="Read the bin quantities and minimums.", approach="Book units in until the minimum is reached.",
    learn="A bin below its minimum cannot cover the next failure",
    setup=_empty,
    checks=both("{x} is at its minimum or above", "Restock {x}", lambda s, v: _stocked(s, v["x"]), "{x} is below its minimum",
                "{y} is at its minimum or above", "Restock {y}", lambda s, v: _stocked(s, v["y"]), "{y} is below its minimum"),
    steps=lambda v: [("campus_plant_ops", {"op": "restock_spare", "bin_id": v[b], "qty": v[q]}) for b, q in (("x", "qx"), ("y", "qy"))])


def _asns(s, v):
    q = plant(s)["loading_dock"].setdefault("queue", [])
    for a, what in ((v["x"], v["cx"]), (v["y"], v["cy"])):
        q.append({"id": a, "carrier": "Freight", "contents": what, "status": "at_bay"})


def _asn(s, a):
    return one(plant(s)["loading_dock"]["queue"], id=a)["status"] == "received"


fam("inventory", "receive", V(("ASN-2101", "2x R760 PSU FRU", "ASN-2102", "DIMM kit 128GB"), ("ASN-2201", "NVMe 1.92TB", "ASN-2202", "25G DAC 3m"), ("ASN-2301", "DIMM kit 128GB", "ASN-2302", "NVMe 1.92TB"), ("ASN-2401", "25G DAC 3m", "ASN-2402", "2x R760 PSU FRU"), keys="x cx y cy"),
    title="Shipments {x} and {y} are sitting unreceived at the dock",
    ticket="{x} ({cx}) and {y} ({cy}) arrived but were never received, so the stock system does not show them.",
    goal="{x} and {y} are received.",
    fix="Loading dock -> receive {x} and {y}.", look="Read the dock queue.", approach="Receive each shipment against its ASN.",
    learn="Unreceived goods are invisible to whoever needs the part",
    setup=_asns,
    checks=both("{x} is received", "Receive {x}", lambda s, v: _asn(s, v["x"]), "{x} is not received",
                "{y} is received", "Receive {y}", lambda s, v: _asn(s, v["y"]), "{y} is not received"),
    steps=lambda v: [("campus_plant_ops", {"op": "receive_dock", "asn_id": v["x"]}), ("campus_plant_ops", {"op": "receive_dock", "asn_id": v["y"]})])


def _suspects(s, v):
    plant(s)["spares"]["quarantine"] = []


def _held(s, b):
    return sum(1 for q in plant(s)["spares"]["quarantine"] if q["bin_id"] == b)


fam("inventory", "quarantine", V(("BIN-PSU", "BIN-DIMM"), ("BIN-DIMM", "BIN-SSD"), ("BIN-SSD", "BIN-DAC"), ("BIN-DAC", "BIN-PSU"), keys="x y"),
    title="Failed spares are back on the shelf in {x} and {y}",
    ticket="One unit in {x} and one in {y} failed burn-in but were put back as good stock.",
    goal="One unit from {x} and one from {y} are in quarantine.",
    fix="Spares -> quarantine one from {x} and one from {y}.", look="Read the bins and the quarantine list.", approach="Move exactly one suspect unit from each bin.",
    learn="A known-bad spare must never be issued",
    setup=_suspects,
    checks=both("One {x} unit is quarantined", "Quarantine from {x}", lambda s, v: _held(s, v["x"]) == 1, "quarantine must hold exactly one from {x}",
                "One {y} unit is quarantined", "Quarantine from {y}", lambda s, v: _held(s, v["y"]) == 1, "quarantine must hold exactly one from {y}"),
    steps=lambda v: [("campus_plant_ops", {"op": "quarantine_spare", "bin_id": v["x"]}), ("campus_plant_ops", {"op": "quarantine_spare", "bin_id": v["y"]})])

# ═══ cabling ═════════════════════════════════════════════════════════════════


def cables(s, aid):
    from .datacenter_network_storage import enrich_cables
    hw = server(s, aid)["hardware"]
    hw["cables"] = enrich_cables(hw["cables"])
    return hw["cables"]


def cable(s, aid, cid):
    return one(cables(s, aid), id=cid)


def _damaged(s, v):
    for a, c in ((v["x"], v["cx"]), (v["y"], v["cy"])):
        cable(s, a, c).update(status="damaged", damaged=True)


_CB = V(("srv-r01-u12", "NIC0-front", "srv-r02-u10", "FC0"), ("srv-r03-u08", "NIC1-rear", "srv-r04-u06", "NIC0-front"), ("srv-r05-u10", "FC0", "srv-r06-u08", "NIC1-rear"), ("srv-r01-u14", "NIC0-front", "srv-r03-u08", "FC0"), keys="x cx y cy")

fam("cabling", "damaged", _CB,
    title="Damaged cables on {x} and {y}",
    ticket="{cx} on {x} and {cy} on {y} are crushed and must be replaced.",
    goal="Both cables are replaced and seated.",
    fix="Server -> cabling -> replace {cx} on {x} and {cy} on {y}.", look="Inspect the cables of both servers.", approach="Replace the damaged runs, not just reseat.",
    learn="A crushed cable fails intermittently until it is replaced",
    setup=_damaged,
    checks=both("{cx} on {x} is replaced", "Replace it", lambda s, v: cable(s, v["x"], v["cx"])["status"] == "seated" and not cable(s, v["x"], v["cx"])["damaged"], "{x} {cx} is damaged",
                "{cy} on {y} is replaced", "Replace it", lambda s, v: cable(s, v["y"], v["cy"])["status"] == "seated" and not cable(s, v["y"], v["cy"])["damaged"], "{y} {cy} is damaged"),
    steps=lambda v: [("cable_ops", {"asset_id": v["x"], "cable_id": v["cx"], "op": "replace"}), ("cable_ops", {"asset_id": v["y"], "cable_id": v["cy"], "op": "replace"})])


def _labels(s, v):
    cable(s, v["x"], v["cx"])["label"] = "UNLABELLED"
    cable(s, v["y"], v["cy"])["label"] = "UNLABELLED"


fam("cabling", "label", _CB,
    title="Unlabelled cables on {x} and {y}",
    ticket="The audit needs {cx} on {x} labelled '{cx}-LAB' and {cy} on {y} labelled '{cy}-LAB'.",
    goal="Both cables carry their '-LAB' audit label.",
    fix="Cabling -> Label {cx} on {x} and {cy} on {y}.", look="Read the current labels.", approach="Apply the site naming standard.",
    learn="Unlabelled cables get the wrong one pulled",
    setup=_labels,
    checks=both("{x} {cx} is labelled", "Label it", lambda s, v: cable(s, v["x"], v["cx"])["label"] == f"{v['cx']}-LAB", "{x} {cx} label is wrong",
                "{y} {cy} is labelled", "Label it", lambda s, v: cable(s, v["y"], v["cy"])["label"] == f"{v['cy']}-LAB", "{y} {cy} label is wrong"),
    steps=lambda v: [("cable_ops", {"asset_id": v["x"], "cable_id": v["cx"], "op": "label", "label": f"{v['cx']}-LAB"}),
                     ("cable_ops", {"asset_id": v["y"], "cable_id": v["cy"], "op": "label", "label": f"{v['cy']}-LAB"})])


def _bent(s, v):
    cable(s, v["x"], v["cx"])["bend_radius_mm"] = 8.0
    cable(s, v["y"], v["cy"])["bend_radius_mm"] = 10.0


fam("cabling", "bend", _CB,
    title="Cables bent too tightly on {x} and {y}",
    ticket="{cx} on {x} and {cy} on {y} are bent far inside the minimum radius. Dress them to at least 30 mm.",
    goal="Both cables have a bend radius of 30 mm or more.",
    fix="Cabling -> bend radius 30 mm or more on both.", look="Read the bend radius of each cable.", approach="Re-dress the run.",
    learn="Tight bends cause loss and damage",
    setup=_bent,
    checks=both("{x} {cx} is at 30 mm or more", "Re-dress it", lambda s, v: cable(s, v["x"], v["cx"])["bend_radius_mm"] >= 30, "{x} {cx} is bent too tightly",
                "{y} {cy} is at 30 mm or more", "Re-dress it", lambda s, v: cable(s, v["y"], v["cy"])["bend_radius_mm"] >= 30, "{y} {cy} is bent too tightly"),
    steps=lambda v: [("cable_ops", {"asset_id": v["x"], "cable_id": v["cx"], "op": "bend", "bend_radius_mm": 35}),
                     ("cable_ops", {"asset_id": v["y"], "cable_id": v["cy"], "op": "bend", "bend_radius_mm": 35})])


def tray(s, t):
    from .datacenter_phase12 import build_cable_plant
    if not s.get("cable_plant"):
        s["cable_plant"] = build_cable_plant()
    return one(s["cable_plant"]["trays"], id=t)


def _overfill(s, v):
    for t in (v["x"], v["y"]):
        tray(s, t).update(fill_pct=v["fill"], status="critical")


fam("cabling", "trays", V(("TRAY-EW-1", "TRAY-EW-2", 94), ("TRAY-NS-1", "UF-A", 96), ("TRAY-EW-2", "TRAY-NS-1", 92), ("TRAY-EW-1", "UF-A", 98), keys="x y fill"),
    title="Trays {x} and {y} are {fill}% full",
    ticket="{x} and {y} are at {fill}% fill. Pull abandoned cable until each is below 70%.",
    goal="Both trays are below 70% fill.",
    fix="Cable plant -> reduce fill on {x} and {y}.", look="Read the tray fill report.", approach="Remove abandoned runs from each tray.",
    learn="Overfilled trays block airflow and crush the bottom layer",
    setup=_overfill,
    checks=both("{x} is below 70%", "Clear {x}", lambda s, v: tray(s, v["x"])["fill_pct"] < 70, "{x} is still too full",
                "{y} is below 70%", "Clear {y}", lambda s, v: tray(s, v["y"])["fill_pct"] < 70, "{y} is still too full"),
    steps=lambda v: [("cable_plant_ops", {"op": "reduce_fill", "tray_id": v["x"], "delta": v["fill"] - 60}),
                     ("cable_plant_ops", {"op": "reduce_fill", "tray_id": v["y"], "delta": v["fill"] - 60})])

# ═══ switches ════════════════════════════════════════════════════════════════


def switch(s, sid):
    from .datacenter_network_storage import enrich_network
    enrich_network(s["network"])
    return one(s["network"]["switches"], id=sid)


def port(s, sid, n):
    return one(switch(s, sid)["ports"], port=n)


def _cli(sid, *cmds):
    return [("switch_cli", {"switch_id": sid, "command": c}) for c in cmds]


def _shut(s, v):
    for n in (v["m"], v["n"]):
        port(s, v["sw"], n)["status"] = "down"


fam("switches", "shutdown", V(("sw-core-01", 1, 3), ("sw-agg-01", 1, 2), ("sw-tor-01", 1, 2), ("sw-spine-01", 1, 2), keys="sw m n"),
    title="Ports {m} and {n} of {sw} are shut down",
    ticket="Ethernet{m} and Ethernet{n} on {sw} were shut for a change and never re-enabled.",
    goal="Both ports are up.",
    fix="On {sw}: interface Ethernet{m} / no shutdown; interface Ethernet{n} / no shutdown.", look="show interfaces on {sw}.", approach="Enter each interface and re-enable it.",
    learn="Shut ports left behind are a common change-window miss",
    setup=_shut,
    checks=both("Ethernet{m} is up", "Re-enable it", lambda s, v: port(s, v["sw"], v["m"])["status"] == "up", "Ethernet{m} is down",
                "Ethernet{n} is up", "Re-enable it", lambda s, v: port(s, v["sw"], v["n"])["status"] == "up", "Ethernet{n} is down"),
    steps=lambda v: _cli(v["sw"], f"interface Ethernet{v['m']}", "no shutdown", f"interface Ethernet{v['n']}", "no shutdown"))


def _vlans(s, v):
    for n in (v["m"], v["n"]):
        port(s, v["sw"], n)["vlan"] = 999


fam("switches", "vlan", V(("sw-core-01", 1, 2, 110), ("sw-core-01", 3, 5, 120), ("sw-tor-01", 1, 2, 130), ("sw-edge-01", 1, 2, 140), keys="sw m n vlan"),
    title="Ports {m} and {n} of {sw} are in the wrong VLAN",
    ticket="Ethernet{m} and Ethernet{n} on {sw} must be access ports in VLAN {vlan}; they were left in VLAN 999.",
    goal="Both ports are in VLAN {vlan}.",
    fix="On {sw}: interface EthernetN / switchport access vlan {vlan}, for {m} and {n}.", look="show interfaces and read the VLAN column.", approach="Move each port to the service VLAN.",
    learn="A port in the wrong VLAN is up but unreachable",
    setup=_vlans,
    checks=both("Ethernet{m} is in VLAN {vlan}", "Set the VLAN", lambda s, v: port(s, v["sw"], v["m"])["vlan"] == v["vlan"], "Ethernet{m} VLAN is wrong",
                "Ethernet{n} is in VLAN {vlan}", "Set the VLAN", lambda s, v: port(s, v["sw"], v["n"])["vlan"] == v["vlan"], "Ethernet{n} VLAN is wrong"),
    steps=lambda v: _cli(v["sw"], f"interface Ethernet{v['m']}", f"switchport access vlan {v['vlan']}", f"interface Ethernet{v['n']}", f"switchport access vlan {v['vlan']}"))


def proto(s, sid, name):
    return switch(s, sid)["protocols"][name]


def _nompls(s, v):
    for sw in (v["x"], v["y"]):
        proto(s, sw, "mpls").update(enabled=False, status="disabled")


fam("switches", "mpls", V(("sw-core-01", "sw-agg-01"), ("sw-edge-01", "sw-spine-01"), ("sw-tor-01", "sw-core-01"), ("sw-agg-01", "sw-edge-01"), keys="x y"),
    title="MPLS is not enabled on {x} and {y}",
    ticket="The new transport path needs MPLS on {x} and {y}; neither has it.",
    goal="MPLS is enabled on both switches.",
    fix="On {x} and {y}: mpls ip.", look="show mpls on each switch.", approach="Enable MPLS on both ends.",
    learn="A label-switched path needs every hop enabled",
    setup=_nompls,
    checks=both("MPLS is on for {x}", "Enable on {x}", lambda s, v: proto(s, v["x"], "mpls")["enabled"], "MPLS is off on {x}",
                "MPLS is on for {y}", "Enable on {y}", lambda s, v: proto(s, v["y"], "mpls")["enabled"], "MPLS is off on {y}"),
    steps=lambda v: _cli(v["x"], "mpls ip") + _cli(v["y"], "mpls ip"))


def _noevpn(s, v):
    proto(s, v["sw"], "evpn").update(enabled=False, status="disabled")
    proto(s, v["sw"], "vxlan")["vnis"] = []


fam("switches", "evpn", V(("sw-core-01", 10110), ("sw-agg-01", 10220), ("sw-tor-01", 10330), ("sw-spine-01", 10440), keys="sw vni"),
    title="{sw} has no EVPN and no VNI {vni}",
    ticket="The overlay rollout for {sw} is incomplete: EVPN is off and VNI {vni} is missing.",
    goal="{sw} runs EVPN and carries VNI {vni}.",
    fix="On {sw}: nv overlay evpn; vni {vni}.", look="show evpn and show vxlan on {sw}.", approach="Enable EVPN, then add the VNI.",
    learn="The control plane and the segment are configured separately",
    setup=_noevpn,
    checks=both("EVPN is enabled on {sw}", "Enable EVPN", lambda s, v: proto(s, v["sw"], "evpn")["enabled"], "EVPN is off",
                "VNI {vni} is configured", "Add the VNI", lambda s, v: v["vni"] in proto(s, v["sw"], "vxlan")["vnis"], "VNI {vni} is missing"),
    steps=lambda v: _cli(v["sw"], "nv overlay evpn", f"vni {v['vni']}"))

# ═══ hardware replacement ════════════════════════════════════════════════════


def _failed(s, v):
    for aid in (v["x"], v["y"]):
        server(s, aid)["components"][v["c"]] = "failed"


def _hw_fam(name, component, part, variants):
    fam("hardware-replace", name, variants,
        title="Failed " + part + " on {x} and {y}",
        ticket="Monitoring reports a failed " + part + " on {x} and on {y}. Both need the part swapped.",
        goal="The " + part + " of {x} and of {y} is healthy.",
        fix="Server {x} -> replace " + part + "; server {y} -> replace " + part + ".",
        look="Check the " + part + " health of {x} and {y}.", approach="Swap the " + part + " on {x} and on {y}, and nothing else.",
        learn="Replace the part that monitoring names, on the asset it names",
        setup=_failed,
        checks=both("{x} " + part + " is healthy", "Replace it on {x}", lambda s, v: server(s, v["x"])["components"][v["c"]] == "healthy", "{x} " + part + " is failed",
                    "{y} " + part + " is healthy", "Replace it on {y}", lambda s, v: server(s, v["y"])["components"][v["c"]] == "healthy", "{y} " + part + " is failed"),
        steps=lambda v: [("replace_" + component, {"asset_id": v[k]}) for k in ("x", "y")])


for _name, _component, _part in (("psu", "power", "power supply"), ("fan", "fan", "fan module"), ("drive", "disk", "drive"),
                                 ("memory", "dimm", "memory module"), ("nic", "nic", "network card")):
    _hw_fam(_name, _component, _part, V(("srv-r03-u08", "srv-r06-u08", _component), ("srv-r01-u12", "srv-r04-u06", _component),
                                        ("srv-r02-u10", "srv-r05-u10", _component), ("srv-r01-u14", "srv-r06-u08", _component), keys="x y c"))
