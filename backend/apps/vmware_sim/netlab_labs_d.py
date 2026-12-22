"""Graded networking labs, family D: first-hop redundancy (HSRP) and OSPF beyond adjacency basics (DR election, stub areas, cost,
redistribution, passive interfaces, network statements, router-ids)."""

from __future__ import annotations

import copy

from . import netlab_model as nm
from .netlab_labs import (LABS, NET_LIMITS, Net, all_of, baseline_same, finish, layout, no_static_routes, ospf_full, ospf_setup, ping_ok, route_via,
                          shut, tcp_ok, whatif)
from .netlab_model import add_host, add_router, add_switch, link, static_route


# =============================================================================
# 12/13. HSRP
# =============================================================================

def _hsrp_topology(s: dict, r2_vip: str = "10.1.1.1") -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.1.2", 24), "Gi0/1": ("198.51.100.2", 30)})
    add_router(s, "R2", {"Gi0/0": ("10.1.1.3", 24), "Gi0/1": ("198.51.100.6", 30)})
    add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("198.51.100.5", 30), "Gi0/2": ("203.0.113.1", 24)}, locked=True, role="Provider edge (read-only)")
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3", "Gi0/4"])
    add_host(s, "PC1", "10.1.1.10", 24, "10.1.1.1", role="Office PC (gateway = HSRP virtual IP)")
    add_host(s, "PC2", "10.1.1.11", 24, "10.1.1.1", role="Office PC (gateway = HSRP virtual IP)")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443], role="Internet service")
    link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
    link(s, "R2", "Gi0/0", "SW1", "Gi0/2")
    link(s, "PC1", "eth0", "SW1", "Gi0/3")
    link(s, "PC2", "eth0", "SW1", "Gi0/4")
    link(s, "R1", "Gi0/1", "ISP", "Gi0/0")
    link(s, "R2", "Gi0/1", "ISP", "Gi0/1")
    link(s, "ISP", "Gi0/2", "WEB", "eth0")
    static_route(s["devices"]["R1"], "0.0.0.0/0", via="198.51.100.1")
    static_route(s["devices"]["R2"], "0.0.0.0/0", via="198.51.100.5")
    static_route(s["devices"]["ISP"], "10.1.1.0/24", via="198.51.100.2")
    static_route(s["devices"]["ISP"], "10.1.1.0/24", via="198.51.100.6", ad=10)
    layout(s, PC1=(70, 120), PC2=(70, 300), SW1=(280, 210), R1=(500, 120), R2=(500, 300), ISP=(740, 210), WEB=(930, 210))


def _hsrp_pid(vip: str = "10.1.1.1", ver: int = 1) -> str:
    return f"1/{vip}/{ver}/['R1', 'R2']"


def _hsrp_formed(state):
    n = Net(state)
    st = n.hsrp_state()
    a, b = st.get(("R1", "Gi0/0")), st.get(("R2", "Gi0/0"))
    if n.hsrp_vip_conflicts():
        c = n.hsrp_vip_conflicts()[0]
        return False, f"R1 and R2 do not agree on group {c['group']}: virtual IPs {', '.join(c['vips'])} (or HSRP versions differ), so each router believes it is the only one"
    if not a or not b or a["members"] < 2:
        return False, "R1 and R2 are not in the same HSRP group: `show standby` on each shows a group of one (check the virtual IP and `standby version`)"
    if a["state"] != "Active" or b["state"] != "Standby":
        return False, f"R1 should be Active and R2 Standby; they are {a['state']} / {b['state']}"
    return True, ""


def _hsrp_failover(state):
    return whatif(shut("R1", "Gi0/0", "Gi0/1"), ping_ok("PC1", "203.0.113.10", "PC1 -> web server with R1 down"), "with R1 failed")(state)


def _hsrp_keep(state):
    for h in ("PC1", "PC2"):
        if state["devices"][h]["routes"] != state["baseline"][h]["routes"]:
            return False, f"{h}'s gateway was changed: hosts keep the virtual IP 10.1.1.1, the routers are what you fix"
    r1 = state["devices"]["R1"]["ifaces"]["Gi0/0"].get("standby") or {}
    if r1.get("priority", 100) <= (state["devices"]["R2"]["ifaces"]["Gi0/0"].get("standby") or {}).get("priority", 100):
        return False, "R1 must keep the higher HSRP priority (it is the primary router)"
    return True, ""


def _setup_hsrp_vip(s: dict) -> None:
    _hsrp_topology(s)
    r1, r2 = s["devices"]["R1"]["ifaces"]["Gi0/0"], s["devices"]["R2"]["ifaces"]["Gi0/0"]
    r1["standby"] = {"group": 1, "ip": "10.1.1.1", "priority": 110, "preempt": True, "version": 2, "track": []}
    r2["standby"] = {"group": 1, "ip": "10.1.1.254", "priority": 100, "preempt": False, "version": 1, "track": []}
    finish(s, "R2")


LABS.register(
    "net-hsrp-vip-mismatch", title="The standby router never joins: HSRP virtual IP typo and a version mismatch",
    ticket="Two routers, R1 (priority 110) and R2, were meant to share the gateway 10.1.1.1 with HSRP group 1. Last night R1 failed and the whole office lost internet, "
           "although R2 was up. `show standby` on R2 says it is the only router in its group. Hosts use 10.1.1.1 and must not change.",
    setup=_setup_hsrp_vip,
    tasks=[("group", "R1 and R2 form one HSRP group: R1 Active, R2 Standby", "`show standby` on both routers: compare the virtual IP and `standby version`.", _hsrp_formed),
           ("web", "PC1 reaches the web server through the virtual gateway", "This worked even before the fix because R1 was the only router in the group. Keep it working.",
            ping_ok("PC1", "203.0.113.10", "PC1 -> web server")),
           ("failover", "With R1 completely down PC1 and PC2 still reach the web server through R2", "The standby takes the virtual IP when the active router disappears: it has to be in the same group first.",
            all_of(_hsrp_formed, _hsrp_failover, whatif(shut("R1", "Gi0/0", "Gi0/1"), ping_ok("PC2", "203.0.113.10", "PC2 -> web server with R1 down"), "with R1 failed")))],
    constraints=[_hsrp_keep], limitations=NET_LIMITS)


def _setup_hsrp_pre(s: dict) -> None:
    _hsrp_topology(s)
    r1, r2 = s["devices"]["R1"]["ifaces"]["Gi0/0"], s["devices"]["R2"]["ifaces"]["Gi0/0"]
    r1["standby"] = {"group": 1, "ip": "10.1.1.1", "priority": 110, "preempt": False, "version": 1, "track": []}
    r2["standby"] = {"group": 1, "ip": "10.1.1.1", "priority": 100, "preempt": False, "version": 1, "track": []}
    s["hsrp_last"] = {_hsrp_pid(): "R2"}
    finish(s, "R1")


def _pre_r1_active(state):
    st = Net(state).hsrp_state().get(("R1", "Gi0/0"))
    if not st or st["state"] != "Active":
        return False, f"R1 (priority 110) is {st['state'] if st else 'not in the group'}: R2 holds the virtual IP and R1 never took it back (no preemption)"
    return True, ""


def _pre_failover(state):
    return whatif(shut("R1", "Gi0/1"), all_of(ping_ok("PC1", "203.0.113.10", "PC1 -> web server"), ping_ok("PC2", "203.0.113.10", "PC2 -> web server")),
                  "with R1's uplink Gi0/1 down")(state)


def _pre_failback(state):
    s2 = copy.deepcopy(state)
    s2["devices"]["R1"]["ifaces"]["Gi0/1"]["admin_up"] = False
    nm.converge(s2)
    s2["devices"]["R1"]["ifaces"]["Gi0/1"]["admin_up"] = True
    nm.converge(s2)
    return _pre_r1_active(s2)[0], "after R1's uplink fails and comes back, R1 does not take the active role back (preemption)"


def _pre_keep(state):
    for r, p in (("R1", 110), ("R2", 100)):
        sb = state["devices"][r]["ifaces"]["Gi0/0"].get("standby") or {}
        if sb.get("priority") != p or sb.get("ip") != "10.1.1.1":
            return False, f"{r}'s HSRP priority ({p}) and virtual IP (10.1.1.1) must stay as designed"
    return True, ""


LABS.register(
    "net-hsrp-preempt-track", title="All traffic crosses the weak backup router: HSRP without preempt, and no interface tracking",
    ticket="R1 (priority 110, 1 Gb uplink) is the intended gateway; R2 has a slow backup uplink. After a maintenance flap R2 became active and never gave the role back, so "
           "the whole office uses the backup link. Worse, when R1's uplink alone fails, R1 stays active and black-holes everything. Make R1 the active router when healthy, "
           "make R2 take over when R1 loses its uplink, and give R1 the role back when it recovers. Priorities and the virtual IP stay as they are.",
    setup=_setup_hsrp_pre,
    tasks=[("active", "R1 is the Active router", "`show standby brief`: R1's priority is higher but without `preempt` it never takes the role from a running router.", _pre_r1_active),
           ("failover", "With only R1's uplink Gi0/1 down, R2 becomes active and the office still reaches the internet",
            "HSRP does not look at the uplink by itself. Track it: `standby 1 track <interface> <decrement>`, with a decrement big enough to drop below R2's priority. R2 then needs `preempt` to take over.",
            all_of(_pre_r1_active, _pre_failover)),
           ("failback", "When R1's uplink returns, R1 takes the active role back", "Preemption on R1 again. Check with `show standby`.",
            all_of(_pre_r1_active, _pre_failover, _pre_failback))],
    constraints=[_pre_keep], limitations=NET_LIMITS)


# =============================================================================
# 14. OSPF DR election
# =============================================================================

def _setup_dr(s: dict) -> None:
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3"])
    for i, (name, rid) in enumerate((("R1", "1.1.1.1"), ("R2", "2.2.2.2"), ("R3", "3.3.3.3")), 1):
        add_router(s, name, {"Gi0/0": (f"10.0.0.{i}", 24), "Gi0/1": (f"10.{i}.0.1", 24)})
        ospf_setup(s["devices"][name], [("10.0.0.0/24", "0"), (f"10.{i}.0.0/24", "0")], router_id=rid, passive=["Gi0/1"])
        link(s, name, "Gi0/0", "SW1", f"Gi0/{i}")
        add_host(s, f"PC{i}", f"10.{i}.0.10", 24, f"10.{i}.0.1", role=f"Site {i} PC")
        link(s, f"PC{i}", "eth0", name, "Gi0/1")
    layout(s, SW1=(420, 200), R1=(420, 40), R2=(200, 330), R3=(640, 330), PC1=(600, 40), PC2=(60, 330), PC3=(860, 330))
    n = Net(s)
    key = next(repr(r["seg"]) for r in n.ospf_adjacencies() if r["state"] == "FULL")
    s["ospf_dr_last"] = {key: {"dr": "R3", "bdr": "R2"}}
    finish(s, "R1")


def _dr_info(state):
    n = Net(state)
    n.ospf_adjacencies()
    infos = list(getattr(n, "_dr_info", {}).values())
    return infos[0] if infos else {"dr": None, "bdr": None, "members": []}


def _dr_is_r1(state):
    i = _dr_info(state)
    if i["dr"] != "R1":
        return False, f"the DR on the 10.0.0.0/24 segment is {i['dr']}, not R1 (OSPF elections are not pre-emptive: a new priority only counts after the process is cleared)"
    s2 = copy.deepcopy(state)
    s2["ospf_dr_last"] = {}
    if _dr_info(s2)["dr"] != "R1":
        return False, "R1 is DR today only by accident of history: it would not win a fresh election (give R1 the highest OSPF priority so the design survives a restart)"
    return True, ""


def _dr_r3_never(state):
    i = _dr_info(state)
    p = state["devices"]["R3"]["ifaces"]["Gi0/0"]["ospf"].get("priority", 1)
    if p != 0:
        return False, f"R3's OSPF priority on Gi0/0 is {p}: a priority of 0 makes a router ineligible"
    if "R3" in (i["dr"], i["bdr"]):
        return False, f"R3 is still {'DR' if i['dr'] == 'R3' else 'BDR'}"
    return True, ""


def _dr_full(state):
    n = Net(state)
    for a, b in (("R1", "R2"), ("R1", "R3")):
        ok, why = ospf_full(a, b)(state)
        if not ok:
            return False, why
    return all_of(ping_ok("PC2", "10.3.0.10", "PC2 -> PC3"), ping_ok("PC3", "10.1.0.10", "PC3 -> PC1"), lambda st: no_static_routes(st, "R1", "R2", "R3"))(state)


LABS.register(
    "net-ospf-dr-priority", title="The branch router with the weakest CPU is the OSPF DR: priorities and a non-preemptive election",
    ticket="Three routers share one Ethernet segment (10.0.0.0/24). R3 is a small branch box that was powered on last and became the Designated Router; it struggles under the flooding load. "
           "Design: R1 (core) must be DR, R2 BDR, and R3 must never hold either role. Adjacencies must stay up and there must be no static routes.",
    setup=_setup_dr,
    tasks=[("prio", "R3 has OSPF priority 0 on its segment interface and is neither DR nor BDR", "`show ip ospf neighbor` shows DR/BDR/DROTHER per neighbour; `ip ospf priority` is set per interface.", _dr_r3_never),
           ("dr", "R1 is the DR on the segment and would also win a fresh election (highest priority)", "A DR keeps its role until it goes away. After changing priorities, clear the OSPF process on the routers that currently hold DR and BDR (`clear ip ospf process`).", _dr_is_r1),
           ("full", "All adjacencies are FULL and PC2, PC3 and PC1 reach each other with learned routes only", "After the elections settle, `show ip ospf neighbor` on R1 should list R2 and R3 as FULL.",
            all_of(_dr_is_r1, _dr_r3_never, _dr_full))],
    constraints=[lambda st: no_static_routes(st, "R1", "R2", "R3")], limitations=NET_LIMITS + [
        "OSPF DR/BDR election is modelled per segment with election history; hello timers, wait timers and database exchange are not simulated, so the election settles instantly."])


# =============================================================================
# 15. OSPF stub area mismatch
# =============================================================================

def _setup_stub(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("10.0.12.1", 30)})
    add_router(s, "R2", {"Gi0/0": ("10.0.12.2", 30), "Gi0/1": ("10.0.23.1", 30)})
    add_router(s, "R3", {"Gi0/0": ("10.0.23.2", 30), "Gi0/1": ("10.3.0.1", 24)})
    ospf_setup(s["devices"]["R1"], [("10.1.0.0/24", "0"), ("10.0.12.0/30", "0")], passive=["Gi0/0"])
    ospf_setup(s["devices"]["R2"], [("10.0.12.0/30", "0"), ("10.0.23.0/30", "1")], stub_areas=["1"])
    ospf_setup(s["devices"]["R3"], [("10.0.23.0/30", "1"), ("10.3.0.0/24", "1")], passive=["Gi0/1"])
    add_host(s, "PC1", "10.1.0.10", 24, "10.1.0.1", role="Core-site PC")
    add_host(s, "PC3", "10.3.0.10", 24, "10.3.0.1", role="Branch PC (area 1)")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "R3", "Gi0/0")
    link(s, "R3", "Gi0/1", "PC3", "eth0")
    layout(s, PC1=(70, 200), R1=(280, 200), R2=(520, 200), R3=(760, 200), PC3=(960, 200))
    finish(s, "R3")


def _stub_both(state):
    for r in ("R2", "R3"):
        if "1" not in (state["devices"][r]["ospf"] or {}).get("stub_areas", []):
            return False, f"area 1 is not a stub on {r}: the design says area 1 is a stub area (it must be configured on every router in the area)"
    return True, ""


LABS.register(
    "net-ospf-stub-mismatch", title="The branch area will not form an adjacency: stub flag set on one router only",
    ticket="Area 1 (the branch) was converted into a stub area to keep external routes out. Since the change R2 and R3 are not neighbours any more and the branch is isolated. "
           "The design decision stands: area 1 stays a stub. R2 is the area border router.",
    setup=_setup_stub,
    tasks=[("adj", "R2 and R3 reach FULL", "`show logging` / `show ip ospf neighbor`: the stub flag travels in the hello options and both ends must agree.", ospf_full("R2", "R3")),
           ("design", "Area 1 is configured as a stub on both R2 and R3", "Deleting the stub on R2 would pass the first task and break the design.", _stub_both),
           ("e2e", "PC1 and PC3 reach each other over OSPF routes", "R1's LAN and the branch LAN are in different areas; the area border router R2 carries the inter-area routes.",
            all_of(_stub_both, ospf_full("R2", "R3"), ping_ok("PC1", "10.3.0.10", "PC1 -> PC3"), ping_ok("PC3", "10.1.0.10", "PC3 -> PC1")))],
    constraints=[lambda st: no_static_routes(st, "R1", "R2", "R3")], limitations=NET_LIMITS)


# =============================================================================
# 16. OSPF reference bandwidth
# =============================================================================

def _setup_cost(s: dict) -> None:
    fast = {"cap": 100}
    add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("10.0.12.1", 30), "Gi0/2": ("10.0.13.1", 30, fast)})
    add_router(s, "R2", {"Gi0/0": ("10.0.12.2", 30), "Gi0/1": ("10.0.23.1", 30)})
    add_router(s, "R3", {"Gi0/0": ("10.0.23.2", 30), "Gi0/1": ("10.3.0.1", 24), "Gi0/2": ("10.0.13.2", 30, fast)})
    ospf_setup(s["devices"]["R1"], [("10.1.0.0/24", "0"), ("10.0.12.0/30", "0"), ("10.0.13.0/30", "0")], passive=["Gi0/0"])
    ospf_setup(s["devices"]["R2"], [("10.0.12.0/30", "0"), ("10.0.23.0/30", "0")])
    ospf_setup(s["devices"]["R3"], [("10.0.23.0/30", "0"), ("10.3.0.0/24", "0"), ("10.0.13.0/30", "0")], passive=["Gi0/1"])
    add_host(s, "PC1", "10.1.0.10", 24, "10.1.0.1", role="HQ PC")
    add_host(s, "PC3", "10.3.0.10", 24, "10.3.0.1", role="Branch PC")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "R3", "Gi0/0")
    link(s, "R1", "Gi0/2", "R3", "Gi0/2")
    link(s, "R3", "Gi0/1", "PC3", "eth0")
    layout(s, PC1=(70, 200), R1=(280, 200), R2=(520, 90), R3=(760, 200), PC3=(960, 200))
    finish(s, "R1")


def _path_dev(state, src, dst, which="fwd"):
    r = Net(state).ping(src, dst)
    if not r["ok"]:
        return None, f"{src} -> {dst}: {r['reason'] or r['kind']}"
    tr = r["fwd"] if which == "fwd" else r["rev"]
    start = src if which == "fwd" else r["fwd"]["dst_dev"]
    return [start] + [h["dev"] for h in tr["hops"]], ""


def _cost_fwd(state):
    p, why = _path_dev(state, "PC1", "10.3.0.10")
    if p is None:
        return False, why
    return ("R2" in p), f"PC1 -> PC3 takes {' > '.join(p)}: the 100 Mb direct link R1-R3 wins on cost although two 1 Gb hops are better"


def _cost_rev(state):
    p, why = _path_dev(state, "PC1", "10.3.0.10", "rev")
    if p is None:
        return False, why
    return ("R2" in p), f"the return path PC3 -> PC1 takes {' > '.join(p)}: R3 still prefers the 100 Mb link (every router in the area needs the same reference bandwidth)"


def _cost_backup(state):
    return whatif(shut("R2", "Gi0/0", "Gi0/1"), all_of(ping_ok("PC1", "10.3.0.10", "PC1 -> PC3")), "with R2 failed")(state)


LABS.register(
    "net-ospf-reference-bandwidth", title="OSPF prefers the 100 Mb link: the default reference bandwidth cannot tell Fast from Gigabit Ethernet",
    ticket="HQ (R1) and the branch (R3) are joined by a 100 Mb leased line and, in parallel, by two 1 Gb hops through R2. The 100 Mb line carries everything and is saturated. "
           "Make OSPF prefer the gigabit path through R2 in BOTH directions and keep the 100 Mb line as a backup. No static routes, no shutting interfaces.",
    setup=_setup_cost,
    tasks=[("fwd", "PC1 -> PC3 crosses R2", "`show ip ospf interface` lists the cost per interface. With the default reference bandwidth of 100 Mb/s, FastEthernet and GigabitEthernet both cost 1.", _cost_fwd),
           ("rev", "PC3 -> PC1 also crosses R2 (no asymmetric routing)", "Costs are calculated per router: set the same `auto-cost reference-bandwidth` on all three.", all_of(_cost_fwd, _cost_rev)),
           ("backup", "With R2 failed PC1 still reaches PC3 over the 100 Mb line", "Do not shut or remove the direct link: it is the backup.",
            all_of(_cost_fwd, _cost_rev, _cost_backup))],
    constraints=[lambda st: no_static_routes(st, "R1", "R2", "R3")], limitations=NET_LIMITS)


# =============================================================================
# 17. OSPF redistribution + default-information originate
# =============================================================================

def _setup_redist(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.0.12.1", 30), "Gi0/1": ("198.51.100.2", 30)})
    add_router(s, "R2", {"Gi0/0": ("10.0.12.2", 30), "Gi0/1": ("10.0.23.1", 30), "Gi0/2": ("10.2.0.1", 24)})
    add_router(s, "R3", {"Gi0/0": ("10.0.23.2", 30), "Gi0/1": ("10.0.34.1", 30)})
    add_router(s, "DCR", {"Gi0/0": ("10.0.34.2", 30), "Gi0/1": ("10.200.0.1", 24)}, locked=True, role="Data-centre router (static only)")
    add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("203.0.113.1", 24)}, locked=True, role="Provider (read-only)")
    ospf_setup(s["devices"]["R1"], [("10.0.12.0/30", "0")])
    ospf_setup(s["devices"]["R2"], [("10.0.12.0/30", "0"), ("10.0.23.0/30", "0"), ("10.2.0.0/24", "0")], passive=["Gi0/2"])
    ospf_setup(s["devices"]["R3"], [("10.0.23.0/30", "0")], redistribute=[{"proto": "static", "subnets": False}])
    static_route(s["devices"]["R1"], "0.0.0.0/0", via="198.51.100.1")
    static_route(s["devices"]["R3"], "10.200.0.0/24", via="10.0.34.2")
    static_route(s["devices"]["DCR"], "0.0.0.0/0", via="10.0.34.1")
    static_route(s["devices"]["ISP"], "10.0.0.0/8", via="198.51.100.2")
    add_host(s, "PC2", "10.2.0.10", 24, "10.2.0.1", role="Office PC on R2")
    add_host(s, "DCSRV", "10.200.0.10", 24, "10.200.0.1", kind="server", services=[443], role="Data-centre app")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443], role="Internet service")
    link(s, "R1", "Gi0/0", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "R3", "Gi0/0")
    link(s, "R3", "Gi0/1", "DCR", "Gi0/0")
    link(s, "R1", "Gi0/1", "ISP", "Gi0/0")
    link(s, "PC2", "eth0", "R2", "Gi0/2")
    link(s, "DCR", "Gi0/1", "DCSRV", "eth0")
    link(s, "ISP", "Gi0/1", "WEB", "eth0")
    layout(s, PC2=(250, 340), R2=(250, 200), R1=(70, 200), ISP=(70, 60), WEB=(260, 60), R3=(470, 200), DCR=(680, 200), DCSRV=(880, 200))
    finish(s, "R1")


def _redist_default(state):
    n = Net(state)
    for r in ("R2", "R3"):
        if not any(x["prefix"].prefixlen == 0 and x["src"] == "O" for x in n.rib(r)):
            return False, f"{r} has no default route learned from OSPF (the edge router R1 never originates one)"
    return True, ""


def _redist_dc(state):
    n = Net(state)
    for r in ("R1", "R2"):
        if not any(str(x["prefix"]) == "10.200.0.0/24" and x["src"] == "O" for x in n.rib(r)):
            return False, f"{r} has no OSPF route to 10.200.0.0/24 (R3 redistributes its static route, but OSPF drops subnetted prefixes unless `subnets` is given)"
    return True, ""


def _redist_keep(state):
    for r in ("R2", "R3"):
        if state["devices"][r]["routes"] and r == "R2":
            return False, f"{r} has static routes: it must learn routes from OSPF"
    if any(x["prefix"] == "0.0.0.0/0" for x in state["devices"]["R3"]["routes"]):
        return False, "R3 has a static default route: it must learn the default from OSPF"
    return True, ""


LABS.register(
    "net-ospf-redistribute-default", title="Internal routers have no internet or data-centre route: no default-information originate and redistribute without subnets",
    ticket="R1 is the internet edge (static default to the provider). R3 reaches the data centre (10.200.0.0/24) with a static route and redistributes it into OSPF. "
           "R2's office PC cannot reach the internet or the data-centre application, and R1 cannot reach the data centre either. OSPF carries all routing inside; "
           "do not add static routes on R2 or R3.",
    setup=_setup_redist,
    tasks=[("default", "R2 and R3 learn a default route from OSPF", "An OSPF router only advertises its static default if told: `default-information originate`.", _redist_default),
           ("dc", "R1 and R2 learn 10.200.0.0/24 from OSPF (external type 2)", "`show ip route ospf` on R1: nothing for 10.200.0.0/24. `redistribute static` without `subnets` only carries classful networks.", _redist_dc),
           ("e2e", "PC2 reaches the internet web server and the data-centre application over learned routes", "After both fixes check `show ip route` on R2: `O*E2` for the default and `O E2` for the data centre.",
            all_of(_redist_default, _redist_dc, _redist_keep, ping_ok("PC2", "203.0.113.10", "PC2 -> web server"), tcp_ok("PC2", "10.200.0.10", 443, label="PC2 -> data-centre app")))],
    constraints=[_redist_keep], limitations=NET_LIMITS)


# =============================================================================
# 18. OSPF passive-interface default
# =============================================================================

def _setup_passive(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("10.0.12.1", 30)})
    add_router(s, "R2", {"Gi0/0": ("10.0.12.2", 30), "Gi0/1": ("10.2.0.1", 24)})
    ospf_setup(s["devices"]["R1"], [("10.1.0.0/24", "0"), ("10.0.12.0/30", "0")], passive_default=True)
    ospf_setup(s["devices"]["R2"], [("10.0.12.0/30", "0"), ("10.2.0.0/24", "0")], passive_default=True)
    add_host(s, "PC1", "10.1.0.10", 24, "10.1.0.1", role="Site 1 PC")
    add_host(s, "PC2", "10.2.0.10", 24, "10.2.0.1", role="Site 2 PC")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "PC2", "eth0")
    layout(s, PC1=(80, 200), R1=(320, 200), R2=(580, 200), PC2=(820, 200))
    finish(s, "R1")


def _passive_policy(state):
    n = Net(state)
    for r, lan in (("R1", "Gi0/0"), ("R2", "Gi0/1")):
        o = n.ospf_ifaces(r).get(lan)
        if o is None or not o["passive"]:
            return False, f"{r} {lan} (user LAN) must stay passive: no OSPF hellos toward user PCs"
        t = n.ospf_ifaces(r).get("Gi0/1" if r == "R1" else "Gi0/0")
        if t is None or t["passive"]:
            return False, f"{r}'s transit interface must be active (it is passive)"
        if not state["devices"][r]["ospf"].get("passive_default"):
            return False, f"{r}: `passive-interface default` is the security baseline and must remain"
    return True, ""


LABS.register(
    "net-ospf-passive-default", title="Hardening broke routing: passive-interface default on the transit link",
    ticket="A security baseline added `passive-interface default` to both OSPF routers so that no hellos go to user LANs. Since then R1 and R2 are no longer neighbours. "
           "The baseline stays (passive by default), user LANs must stay passive, and only the router-to-router link may speak OSPF.",
    setup=_setup_passive,
    tasks=[("adj", "R1 and R2 are OSPF neighbours (FULL)", "`show ip protocols` lists passive interfaces. A passive interface forms no adjacencies.", ospf_full("R1", "R2")),
           ("lan", "PC1 and PC2 reach each other over OSPF routes", "Check `show ip route ospf` on both routers after the adjacency is up.", all_of(ospf_full("R1", "R2"), ping_ok("PC1", "10.2.0.10", "PC1 -> PC2"))),
           ("policy", "User LANs are still passive, `passive-interface default` is still configured, only the transit link is active", "Use `no passive-interface <transit interface>` on both routers, not `no passive-interface default`.",
            all_of(ospf_full("R1", "R2"), _passive_policy, lambda st: no_static_routes(st, "R1", "R2")))],
    constraints=[_passive_policy], limitations=NET_LIMITS)


# =============================================================================
# 19. OSPF network statement and duplicate router-id
# =============================================================================

def _setup_netrid(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("10.0.12.1", 30)})
    add_router(s, "R2", {"Gi0/0": ("10.0.12.2", 30), "Gi0/1": ("10.0.23.1", 30)})
    add_router(s, "R3", {"Gi0/0": ("10.0.23.2", 30), "Gi0/1": ("10.3.0.1", 24)})
    ospf_setup(s["devices"]["R1"], [("10.1.0.0/24", "0"), ("10.0.12.0/30", "0")], router_id="1.1.1.1", passive=["Gi0/0"])
    ospf_setup(s["devices"]["R2"], [("10.0.0.0/24", "0")], router_id="2.2.2.2")
    ospf_setup(s["devices"]["R3"], [("10.0.23.0/30", "0"), ("10.3.0.0/24", "0")], router_id="2.2.2.2", passive=["Gi0/1"])
    add_host(s, "PC1", "10.1.0.10", 24, "10.1.0.1", role="Site 1 PC")
    add_host(s, "PC3", "10.3.0.10", 24, "10.3.0.1", role="Site 3 PC")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "R3", "Gi0/0")
    link(s, "R3", "Gi0/1", "PC3", "eth0")
    layout(s, PC1=(70, 200), R1=(280, 200), R2=(520, 200), R3=(760, 200), PC3=(960, 200))
    finish(s, "R2")


def _rid_unique(state):
    rids = {}
    n = Net(state)
    for r in ("R1", "R2", "R3"):
        rids.setdefault(n.ospf_rid(r), []).append(r)
    dup = {k: v for k, v in rids.items() if len(v) > 1}
    return (not dup), f"duplicate OSPF router-ids: {dup}"


LABS.register(
    "net-ospf-network-routerid", title="A middle router joins nothing and then clashes: wrong network statement and a copied router-id",
    ticket="After the R2 replacement the new router shows no OSPF neighbours at all. Once it does come up, R2 and R3 log duplicate router-id errors. "
           "The R2 config was cloned from a template: check what its `network` statement actually covers, then check router-ids across the three routers.",
    setup=_setup_netrid,
    tasks=[("r1r2", "R1 and R2 are FULL", "`show ip ospf interface` on R2 lists no interfaces. Which interfaces does `network 10.0.0.0 0.0.0.255 area 0` cover?", ospf_full("R1", "R2")),
           ("r2r3", "R2 and R3 are FULL", "Two neighbours with the same router-id never stay adjacent: `show logging` names it. Give R3 its own (3.3.3.3).", ospf_full("R2", "R3")),
           ("e2e", "PC1 and PC3 reach each other, with unique router-ids and no static routes", "Router-ids must be unique across the OSPF domain.",
            all_of(ospf_full("R1", "R2"), ospf_full("R2", "R3"), _rid_unique, ping_ok("PC1", "10.3.0.10", "PC1 -> PC3"), lambda st: no_static_routes(st, "R1", "R2", "R3")))],
    constraints=[_rid_unique], limitations=NET_LIMITS + ["A router-id change takes effect immediately in this model; on real IOS it needs `clear ip ospf process`."])
