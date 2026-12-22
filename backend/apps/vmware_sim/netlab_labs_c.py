"""Graded networking labs, family C: static routing, addressing, layer-3 switching and layer-2 protection (EtherChannel, BPDU guard,
port security). Each plants one network with its fault in the configuration and is graded on what the model computes."""

from __future__ import annotations

from . import netlab_model as nm
from .netlab_labs import (LABS, NET_LIMITS, Net, all_of, baseline_same, finish, layout, ospf_full, ospf_setup, ping_ok, tcp_ok)
from .netlab_model import add_host, add_router, add_switch, link, static_route


def _no_default(state: dict, *devs: str):
    for d in devs:
        if any(r["prefix"] == "0.0.0.0/0" for r in state["devices"][d]["routes"]):
            return False, f"{d} has a default route: a catch-all route hides the real fault instead of fixing it"
    return True, ""


# =============================================================================
# 1. static route: next-hop typo + missing return route
# =============================================================================

def _setup_typo(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.1.1", 24), "Gi0/1": ("10.0.12.1", 30)})
    add_router(s, "R2", {"Gi0/0": ("10.0.12.2", 30), "Gi0/1": ("10.0.23.1", 30)})
    add_router(s, "R3", {"Gi0/0": ("10.0.23.2", 30), "Gi0/1": ("10.3.3.1", 24)})
    add_host(s, "PC1", "10.1.1.10", 24, "10.1.1.1", role="Head-office PC")
    add_host(s, "SRV3", "10.3.3.10", 24, "10.3.3.1", kind="server", services=[80, 443], role="Warehouse server")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "R3", "Gi0/0")
    link(s, "R3", "Gi0/1", "SRV3", "eth0")
    static_route(s["devices"]["R1"], "10.3.3.0/24", via="10.0.12.3")
    static_route(s["devices"]["R2"], "10.3.3.0/24", via="10.0.23.2")
    static_route(s["devices"]["R3"], "0.0.0.0/0", via="10.0.23.1")
    layout(s, PC1=(80, 200), R1=(290, 200), R2=(520, 200), R3=(750, 200), SRV3=(960, 200))
    finish(s, "R1")


def _typo_keep(state):
    if not baseline_same(state, "R3", "ifaces", "routes"):
        return False, "R3 was changed: its configuration is correct (default route toward R2)"
    return _no_default(state, "R1", "R2")


LABS.register(
    "net-static-route-typo", title="Head office cannot reach the warehouse server: a mistyped next hop and a missing return route",
    ticket="PC1 (10.1.1.10) cannot reach the warehouse server 10.3.3.10 behind R3. R1 has a static route for the warehouse LAN; R3 sends everything back to R2. "
           "Find which static route is wrong and which router never learned the way back. No default routes: the head office must keep specific routes.",
    setup=_setup_typo,
    tasks=[("r1", "R1 reaches the warehouse router at 10.3.3.1", "`show ip route 10.3.3.0` on R1, then `show arp`: does anybody own the next hop?",
            ping_ok("R1", "10.3.3.1", "R1 -> 10.3.3.1")),
           ("pc", "PC1 reaches the warehouse server 10.3.3.10", "A ping from a router works with its link address as source; PC1's source is 10.1.1.10. Who knows how to reach 10.1.1.0/24?",
            ping_ok("PC1", "10.3.3.10", "PC1 -> 10.3.3.10")),
           ("clean", "PC1 opens tcp/443 on the server with specific routes only (no default route on R1 or R2)", "Both fixes are one `ip route` each; a catch-all would pass a ping and fail this check.",
            all_of(tcp_ok("PC1", "10.3.3.10", 443), _typo_keep))],
    constraints=[_typo_keep], limitations=NET_LIMITS)


# =============================================================================
# 2. default route missing at the branch, no route to the branch at the ISP
# =============================================================================

def _setup_default(s: dict) -> None:
    add_router(s, "BR", {"Gi0/0": ("10.50.0.1", 24), "Gi0/1": ("198.51.100.2", 30)})
    add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("203.0.113.1", 24)}, locked=True, role="Provider edge (not yours)")
    add_host(s, "LAPTOP", "10.50.0.20", 24, "10.50.0.254", role="Branch laptop")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[80, 443], role="Internet web server")
    link(s, "LAPTOP", "eth0", "BR", "Gi0/0")
    static_route(s["devices"]["ISP"], "10.50.0.0/24", via="198.51.100.2")
    link(s, "BR", "Gi0/1", "ISP", "Gi0/0")
    link(s, "ISP", "Gi0/1", "WEB", "eth0")
    layout(s, LAPTOP=(90, 200), BR=(330, 200), ISP=(580, 200), WEB=(820, 200))
    finish(s, "BR")


def _default_ok(state):
    d = state["devices"]["BR"]["routes"]
    gw = [r for r in d if r["prefix"] == "0.0.0.0/0"]
    if not any(r["via"] == "198.51.100.1" for r in gw):
        return False, "BR needs a default route whose next hop is the provider (198.51.100.1)"
    if len(state["devices"]["BR"]["routes"]) > 1:
        return False, "BR should have exactly one static route (the default): extra routes mean a workaround"
    return True, ""


LABS.register(
    "net-default-route-missing", title="Branch has no internet: no default route and the provider has no way back to the branch",
    ticket="The branch laptop (10.50.0.20) cannot reach anything on the internet. The provider's edge router ISP is managed by the provider (read-only to you) "
           "and the provider confirms it has a static route for the branch /24 pointing at 198.51.100.2. Check the branch router, then check the laptop's own settings.",
    setup=_setup_default,
    tasks=[("gor", "BR reaches the internet web server 203.0.113.10 from its own interface", "`show ip route`: 'Gateway of last resort is not set' says the router has no idea where unknown networks live.",
            ping_ok("BR", "203.0.113.10", "BR -> 203.0.113.10")),
           ("lan", "The branch laptop reaches the web server", "The laptop is on 10.50.0.0/24: does its default gateway address belong to the router? (`ip route`, `show ip interface brief` on BR).",
            ping_ok("LAPTOP", "203.0.113.10", "LAPTOP -> 203.0.113.10")),
           ("clean", "BR holds one default route toward 198.51.100.1 and the laptop can fetch https from the server", "One `ip route 0.0.0.0 0.0.0.0 <next hop>` is the whole fix.",
            all_of(_default_ok, tcp_ok("LAPTOP", "203.0.113.10", 443)))],
    constraints=[lambda st: (baseline_same(st, "ISP", "ifaces", "routes"), "the provider's router was changed (it is read-only)")],
    limitations=NET_LIMITS)


# =============================================================================
# 3. link addressed in two different /30s, and a forgotten shutdown
# =============================================================================

def _setup_link(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("10.0.12.1", 30)})
    add_router(s, "R2", {"Gi0/0": ("10.0.12.5", 30), "Gi0/1": ("10.0.23.1", 30)})
    add_router(s, "R3", {"Gi0/0": ("10.0.23.2", 30), "Gi0/1": ("10.3.0.1", 24)})
    ospf_setup(s["devices"]["R1"], [("10.1.0.0/24", "0"), ("10.0.12.0/30", "0")])
    ospf_setup(s["devices"]["R2"], [("10.0.12.0/30", "0"), ("10.0.23.0/30", "0")])
    ospf_setup(s["devices"]["R3"], [("10.0.23.0/30", "0"), ("10.3.0.0/24", "0")])
    s["devices"]["R2"]["ifaces"]["Gi0/1"]["admin_up"] = False
    add_host(s, "PC1", "10.1.0.10", 24, "10.1.0.1", role="Site A PC")
    add_host(s, "PC3", "10.3.0.10", 24, "10.3.0.1", role="Site C PC")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "R3", "Gi0/0")
    link(s, "R3", "Gi0/1", "PC3", "eth0")
    layout(s, PC1=(80, 200), R1=(290, 200), R2=(520, 200), R3=(750, 200), PC3=(960, 200))
    finish(s, "R2")


def _link_keep(state):
    ok, why = no_static(state, "R1", "R2", "R3")
    if not ok:
        return ok, why
    d = Net(state).duplicate_ips()
    return (not d), f"duplicate addresses: {d}"


def no_static(state, *devs):
    for d in devs:
        if state["devices"][d]["routes"]:
            return False, f"{d} has static routes: OSPF must carry the routes"
    return True, ""


LABS.register(
    "net-link-subnet-mismatch", title="Two routers cannot talk over their link: different /30s on each end, and a shut interface",
    ticket="After a rebuild, R1 and R2 cannot ping each other across 10.0.12.0/30 and OSPF between them never comes up. Later the R2-R3 link is dead too: "
           "someone shut an interface for the change window and never brought it back. Fix addressing and interface state; the routes must come from OSPF.",
    setup=_setup_link,
    tasks=[("ping", "R1 and R2 ping each other across their link", "Compare the two addresses: are they inside the same /30?", ping_ok("R1", "10.0.12.2", "R1 -> R2 10.0.12.2")),
           ("ospf", "OSPF is FULL between R1-R2 and R2-R3",
            "`show ip ospf neighbor`, then `show ip interface brief` on R2: one interface is 'administratively down'.",
            all_of(ospf_full("R1", "R2"), ospf_full("R2", "R3"))),
           ("e2e", "PC1 reaches PC3 over learned routes with no static routes", "Check `show ip route ospf` on R1 for 10.3.0.0/24.",
            all_of(ping_ok("PC1", "10.3.0.10", "PC1 -> PC3"), _link_keep))],
    constraints=[_link_keep], limitations=NET_LIMITS)


# =============================================================================
# 4. overlapping subnets on a router
# =============================================================================

def _setup_vlsm(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.10.0.1", 24), "Gi0/1": ("10.10.0.129", 25), "Gi0/2": ("172.16.0.1", 30)})
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3", "Gi0/4"])
    add_host(s, "OFFICE-A", "10.10.0.20", 24, "10.10.0.1", role="Office PC (low addresses)")
    add_host(s, "OFFICE-B", "10.10.0.150", 24, "10.10.0.1", role="Office PC (high addresses)")
    add_host(s, "LABSRV", "10.10.0.200", 25, "10.10.0.129", kind="server", services=[22, 80], role="Lab server")
    add_host(s, "CORE", "172.16.0.2", 30, "172.16.0.1", kind="server", services=[80], role="Core service")
    link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
    link(s, "OFFICE-A", "eth0", "SW1", "Gi0/2")
    link(s, "OFFICE-B", "eth0", "SW1", "Gi0/3")
    link(s, "R1", "Gi0/1", "LABSRV", "eth0")
    link(s, "R1", "Gi0/2", "CORE", "eth0")
    layout(s, **{"OFFICE-A": (90, 100), "OFFICE-B": (90, 300), "SW1": (320, 200), "R1": (540, 200), "LABSRV": (780, 100), "CORE": (780, 320)})
    finish(s, "R1")


def _vlsm_no_overlap(state):
    n = Net(state)
    nets = [(i, nm.net_of(x["ip"], x["plen"])) for i, x in state["devices"]["R1"]["ifaces"].items() if x["ip"]]
    for k, (a, na) in enumerate(nets):
        for b, nb in nets[k + 1:]:
            if na.overlaps(nb):
                return False, f"R1 {a} ({na}) and {b} ({nb}) overlap: the router cannot tell which LAN a host is on"
    return True, ""


def _vlsm_keep(state):
    h = state["devices"]["LABSRV"]["ifaces"]["eth0"]
    if h["ip"] != "10.10.0.200":
        return False, "the lab server keeps 10.10.0.200 (other teams hard-coded it)"
    g = state["devices"]["R1"]["ifaces"]["Gi0/1"]
    if g["ip"] != "10.10.0.129" or g["plen"] != 25:
        return False, "R1 Gi0/1 (lab LAN) must stay 10.10.0.129/25"
    return True, ""


LABS.register(
    "net-vlsm-overlap", title="Half the office cannot reach anything: overlapping subnets on the router",
    ticket="The office LAN was carved as 10.10.0.0/24, then the lab got 10.10.0.128/25 on another router port. OFFICE-A (10.10.0.20) works but OFFICE-B (10.10.0.150) "
           "has no connectivity at all. The lab server must keep 10.10.0.200 and R1's lab port must keep 10.10.0.129/25.",
    setup=_setup_vlsm,
    tasks=[("overlap", "R1's interfaces no longer overlap", "`show ip interface brief` and `show ip route connected`: which two prefixes contain 10.10.0.150?", _vlsm_no_overlap),
           ("office", "Both office PCs reach the core service 172.16.0.2", "OFFICE-B sits at .150, inside the lab /25 once the office LAN is shortened to /25.",
            all_of(ping_ok("OFFICE-A", "172.16.0.2", "OFFICE-A -> core"), ping_ok("OFFICE-B", "172.16.0.2", "OFFICE-B -> core"))),
           ("lab", "Office PCs reach the lab server and the lab server keeps its address", "After renumbering, test OFFICE-A and OFFICE-B against 10.10.0.200.",
            all_of(ping_ok("OFFICE-A", "10.10.0.200", "OFFICE-A -> lab"), ping_ok("OFFICE-B", "10.10.0.200", "OFFICE-B -> lab"), _vlsm_no_overlap, _vlsm_keep))],
    constraints=[_vlsm_keep, _vlsm_no_overlap], limitations=NET_LIMITS)


# =============================================================================
# 5. floating static route: the backup is preferred
# =============================================================================

def _setup_floating(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.1.1", 24), "Gi0/1": ("192.0.2.2", 30), "Gi0/2": ("198.51.100.2", 30)})
    add_router(s, "ISP-A", {"Gi0/0": ("192.0.2.1", 30), "Gi0/1": ("203.0.113.1", 24)}, locked=True, role="Primary fibre provider")
    add_router(s, "ISP-B", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("203.0.113.254", 24)}, locked=True, role="Backup LTE provider")
    add_host(s, "PC1", "10.1.1.10", 24, "10.1.1.1", role="Office PC")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443], role="Internet service")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "ISP-A", "Gi0/0")
    link(s, "R1", "Gi0/2", "ISP-B", "Gi0/0")
    link(s, "ISP-A", "Gi0/1", "WEB", "eth0")
    for isp, via in (("ISP-A", "192.0.2.2"), ("ISP-B", "198.51.100.2")):
        static_route(s["devices"][isp], "10.1.1.0/24", via=via)
    static_route(s["devices"]["R1"], "0.0.0.0/0", via="192.0.2.1", ad=200)
    static_route(s["devices"]["R1"], "0.0.0.0/0", via="198.51.100.1", ad=1)
    layout(s, PC1=(80, 200), R1=(300, 200), **{"ISP-A": (560, 100), "ISP-B": (560, 320), "WEB": (800, 200)})
    finish(s, "R1")


def _floating_cfg(state):
    rs = [r for r in state["devices"]["R1"]["routes"] if r["prefix"] == "0.0.0.0/0"]
    vias = {r["via"]: r.get("ad", 1) for r in rs}
    if set(vias) != {"192.0.2.1", "198.51.100.1"}:
        return False, "R1 must keep both default routes (primary via ISP-A, backup via ISP-B): deleting the backup removes the failover"
    return True, ""


def _floating_primary(state):
    n = Net(state)
    rt = n.lookup("R1", "203.0.113.10")
    if rt is None or rt["via"] != "192.0.2.1":
        return False, f"traffic to the internet leaves via {rt['via'] if rt else 'nowhere'}, not the primary provider ISP-A (192.0.2.1)"
    return ping_ok("PC1", "203.0.113.10", "PC1 -> 203.0.113.10")(state)


def _floating_failover(state):
    ok, why = _floating_primary(state)
    if not ok:
        return False, why
    s2 = __import__("copy").deepcopy(state)
    s2["devices"]["R1"]["ifaces"]["Gi0/1"]["admin_up"] = False
    n = Net(s2)
    rt = n.lookup("R1", "203.0.113.10")
    if rt is None or rt["via"] != "198.51.100.1":
        return False, "with the ISP-A link down, R1 has no default route via the backup provider ISP-B (198.51.100.1)"
    return True, ""


LABS.register(
    "net-floating-static-backup", title="The expensive LTE backup carries all the traffic: swapped administrative distances on the default routes",
    ticket="The finance team notices the LTE data bill spiking. R1 has a default route to the fibre provider ISP-A and another to the LTE provider ISP-B, "
           "but all internet traffic leaves via ISP-B. ISP-A must be primary; ISP-B must take over only when the fibre link fails. Keep both routes.",
    setup=_setup_floating,
    tasks=[("primary", "Internet traffic leaves via ISP-A (192.0.2.1) while both links are up", "`show ip route 0.0.0.0` lists the winning route; lower administrative distance wins.", _floating_primary),
           ("failover", "With Gi0/1 (the fibre link) down, the default route via ISP-B (198.51.100.1) takes over, and ISP-A is primary when it is up", "A floating static route has a HIGHER administrative distance than the route it backs up.", _floating_failover),
           ("clean", "Both default routes are present with primary preferred over backup", "Primary keeps the default distance (1); the backup gets a larger number such as 200.",
            all_of(_floating_cfg, _floating_primary, _floating_failover))],
    constraints=[_floating_cfg], limitations=NET_LIMITS)


# =============================================================================
# 6. two routers each default to the other: a loop
# =============================================================================

def _setup_loop(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("10.0.12.1", 30)})
    add_router(s, "R2", {"Gi0/0": ("10.0.12.2", 30), "Gi0/1": ("10.0.23.1", 30), "Gi0/2": ("198.51.100.2", 30)})
    add_router(s, "R3", {"Gi0/0": ("10.0.23.2", 30), "Gi0/1": ("10.9.0.1", 24)})
    add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("203.0.113.1", 24)}, locked=True, role="Provider")
    add_host(s, "PC1", "10.1.0.10", 24, "10.1.0.1", role="Office PC")
    add_host(s, "FILES", "10.9.0.10", 24, "10.9.0.1", kind="server", services=[445], role="Data-centre files")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443], role="Internet service")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "R3", "Gi0/0")
    link(s, "R3", "Gi0/1", "FILES", "eth0")
    link(s, "R2", "Gi0/2", "ISP", "Gi0/0")
    link(s, "ISP", "Gi0/1", "WEB", "eth0")
    static_route(s["devices"]["R1"], "0.0.0.0/0", via="10.0.12.2")
    static_route(s["devices"]["R2"], "0.0.0.0/0", via="10.0.12.1")
    static_route(s["devices"]["R2"], "10.1.0.0/24", via="10.0.12.1")
    static_route(s["devices"]["R3"], "0.0.0.0/0", via="10.0.23.1")
    static_route(s["devices"]["ISP"], "0.0.0.0/0", via="198.51.100.2")
    layout(s, PC1=(70, 200), R1=(250, 200), R2=(470, 200), R3=(700, 200), FILES=(900, 200), ISP=(470, 40), WEB=(700, 40))
    finish(s, "R2")


def _loop_free(state):
    n = Net(state)
    for dst in ("10.9.0.10", "203.0.113.10"):
        r = n.ping("PC1", dst)
        if r["fwd"]["kind"] == "loop":
            return False, f"PC1 -> {dst}: routing loop ({' > '.join(['PC1'] + [h['dev'] for h in r['fwd']['hops'][:6]])} ...)"
    return True, ""


def _loop_cfg(state):
    r2 = state["devices"]["R2"]["routes"]
    if any(r["prefix"] == "0.0.0.0/0" and r["via"] == "10.0.12.1" for r in r2):
        return False, "R2 still has a default route back to R1: R1 and R2 each point their default at the other"
    return True, ""


LABS.register(
    "net-routing-loop-static", title="Traffic ping-pongs between R1 and R2: both routers use the other as their default gateway",
    ticket="PC1 cannot reach the data-centre file server (10.9.0.10) or the internet; traceroute shows the same two hops repeating. R1 sends unknown traffic to R2; R2's "
           "'default route' points back at R1. R2 is the router with the provider uplink (198.51.100.1) and the path to the data centre via R3.",
    setup=_setup_loop,
    tasks=[("loop", "Traceroutes from PC1 no longer loop", "Follow `traceroute 10.9.0.10` hop by hop; whose route table sends it back?", _loop_free),
           ("dc", "PC1 reaches the file server 10.9.0.10 (tcp/445)", "R2 needs a specific route toward the data centre via R3, and its default must face the provider, not R1.",
            all_of(_loop_free, tcp_ok("PC1", "10.9.0.10", 445))),
           ("inet", "PC1 reaches the internet web server and R2's default points at the provider", "R2's default route belongs on the uplink to 198.51.100.1.",
            all_of(_loop_free, _loop_cfg, ping_ok("PC1", "203.0.113.10", "PC1 -> 203.0.113.10")))],
    constraints=[_loop_cfg, lambda st: (baseline_same(st, "R1", "routes") and baseline_same(st, "ISP", "routes"), "R1 and the provider router are correct and must not change")],
    limitations=NET_LIMITS)


# =============================================================================
# 7. layer-3 switch: no ip routing, SVI shut
# =============================================================================

def _setup_svi(s: dict) -> None:
    add_switch(s, "DS1", ["Gi0/1", "Gi0/2", "Gi0/3"], {10: "USERS", 20: "SERVERS"})
    add_switch(s, "ACC1", ["Gi0/1", "Gi0/2", "Gi0/3"], {10: "USERS", 20: "SERVERS"})
    ds, acc = s["devices"]["DS1"], s["devices"]["ACC1"]
    ds["ip_routing"] = False
    nm.add_iface(ds, "Vl10", ip="10.10.10.1", plen=24, mode="routed")
    nm.add_iface(ds, "Vl20", ip="10.10.20.1", plen=24, mode="routed", up=False)
    ds["ifaces"]["Gi0/1"].update(mode="trunk", allowed=[10, 20])
    acc["ifaces"]["Gi0/1"].update(mode="trunk", allowed=[10, 20])
    acc["ifaces"]["Gi0/2"].update(mode="access", vlan=10)
    acc["ifaces"]["Gi0/3"].update(mode="access", vlan=20)
    add_host(s, "USER", "10.10.10.50", 24, "10.10.10.1", role="User PC (VLAN 10)")
    add_host(s, "APP", "10.10.20.50", 24, "10.10.20.1", kind="server", services=[443], role="Application server (VLAN 20)")
    link(s, "DS1", "Gi0/1", "ACC1", "Gi0/1")
    link(s, "USER", "eth0", "ACC1", "Gi0/2")
    link(s, "APP", "eth0", "ACC1", "Gi0/3")
    layout(s, USER=(90, 100), APP=(90, 320), ACC1=(320, 200), DS1=(560, 200))
    finish(s, "DS1")


def _svi_keep(state):
    ds = state["devices"]["DS1"]
    if "Vl10" not in ds["ifaces"] or "Vl20" not in ds["ifaces"] or ds["ifaces"]["Vl10"]["ip"] != "10.10.10.1" or ds["ifaces"]["Vl20"]["ip"] != "10.10.20.1":
        return False, "the SVIs must keep their addresses 10.10.10.1 and 10.10.20.1 (hosts use them as gateways)"
    for h in ("USER", "APP"):
        if state["devices"][h]["routes"] != state["baseline"][h]["routes"]:
            return False, f"{h}'s routes were changed: fix the switch, not the hosts"
    return True, ""


LABS.register(
    "net-svi-inter-vlan", title="Inter-VLAN routing on a layer-3 switch is dead: routing disabled and a shut SVI",
    ticket="Users in VLAN 10 cannot reach the application server in VLAN 20. DS1 is a layer-3 switch with a switch virtual interface (SVI) per VLAN acting as the "
           "gateway. Both VLANs exist on both switches and the trunk is fine. Find why DS1 will not route.",
    setup=_setup_svi,
    tasks=[("svi", "USER (VLAN 10) and APP (VLAN 20) each reach their own gateway", "`show ip interface brief` on DS1: one SVI is 'administratively down'.",
            all_of(ping_ok("USER", "10.10.10.1", "USER -> 10.10.10.1"), ping_ok("APP", "10.10.20.1", "APP -> 10.10.20.1"))),
           ("routing", "USER reaches APP through DS1", "Both gateways answer yet traffic between them dies: check whether the switch routes at all (`show running-config | include routing`).",
            ping_ok("USER", "10.10.20.50", "USER -> APP")),
           ("clean", "USER opens tcp/443 on APP and nothing else changed (SVI addresses, host routes)", "Two lines on DS1: `ip routing` and `no shutdown` on the SVI.",
            all_of(tcp_ok("USER", "10.10.20.50", 443), _svi_keep))],
    constraints=[_svi_keep], limitations=NET_LIMITS)


# =============================================================================
# 9. EtherChannel: LACP active against static "on"
# =============================================================================

def _setup_ec(s: dict) -> None:
    add_switch(s, "CORE", ["Gi0/1", "Gi0/2", "Gi0/3", "Gi0/4"], {10: "USERS"})
    add_switch(s, "ACC1", ["Gi0/1", "Gi0/2", "Gi0/3"], {10: "USERS"})
    core, acc = s["devices"]["CORE"]["ifaces"], s["devices"]["ACC1"]["ifaces"]
    for sw in (core, acc):
        for p in ("Gi0/1", "Gi0/2"):
            sw[p].update(mode="trunk", allowed=[10])
    for p in ("Gi0/1", "Gi0/2"):
        core[p].update(channel=1, chmode="active")
        acc[p].update(channel=1, chmode="on")
    acc["Gi0/3"].update(mode="access", vlan=10)
    core["Gi0/3"].update(mode="access", vlan=10)
    add_host(s, "PC1", "10.5.0.10", 24, "10.5.0.1", role="Floor PC on ACC1")
    add_host(s, "FS1", "10.5.0.20", 24, "10.5.0.1", kind="server", services=[445], role="File server on CORE")
    add_router(s, "GW", {"Gi0/0": ("10.5.0.1", 24)}, role="Gateway")
    link(s, "CORE", "Gi0/1", "ACC1", "Gi0/1")
    link(s, "CORE", "Gi0/2", "ACC1", "Gi0/2")
    link(s, "PC1", "eth0", "ACC1", "Gi0/3")
    link(s, "FS1", "eth0", "CORE", "Gi0/3")
    core["Gi0/4"].update(mode="access", vlan=10)
    link(s, "GW", "Gi0/0", "CORE", "Gi0/4")
    layout(s, PC1=(90, 200), ACC1=(310, 200), CORE=(560, 200), FS1=(780, 320), GW=(780, 90))
    finish(s, "ACC1")


def _ec_formed(state):
    n = Net(state)
    rows = {g["group"]: g for g in n.channel_summary("ACC1")}
    g = rows.get(1)
    if not g or not g["formed"]:
        return False, "Po1 on ACC1 is not bundled: " + "; ".join(f"{p}={f}" for p, f in (g["ports"] if g else []))
    if len(g["ports"]) != 2 or any(f != "P" for _, f in g["ports"]):
        return False, "both uplinks must be bundled members (P) of Po1: " + ", ".join(f"{p}({f})" for p, f in g["ports"])
    return True, ""


def _ec_keep(state):
    for sw, ports in (("CORE", ("Gi0/1", "Gi0/2")), ("ACC1", ("Gi0/1", "Gi0/2"))):
        for p in ports:
            i = state["devices"][sw]["ifaces"][p]
            if i["mode"] != "trunk" or i["allowed"] == "all" or not i.get("channel"):
                return False, f"{sw} {p} must remain a trunk member of the channel with an explicit allowed list (no single-link workaround)"
    return True, ""


LABS.register(
    "net-etherchannel-lacp-mismatch", title="The access switch lost both uplinks: EtherChannel LACP against static 'on'",
    ticket="A new two-link EtherChannel (channel-group 1) was built between CORE and ACC1. Since then both uplink ports on ACC1 are err-disabled and the floor has no network. "
           "CORE runs LACP (mode active). The standard is LACP everywhere; both links must stay in the bundle.",
    setup=_setup_ec,
    tasks=[("why", "ACC1's uplink ports are no longer err-disabled or suspended", "`show etherchannel summary` and `show logging`: look for 'channel-misconfig'. One side is 'on', the other negotiates.",
            lambda st: (not any(st["devices"]["ACC1"]["ifaces"][p]["errdisabled"] for p in ("Gi0/1", "Gi0/2")), "an uplink port on ACC1 is still err-disabled: after fixing the mode, bounce it (shutdown / no shutdown)")),
           ("bundle", "Po1 is bundled with both links (SU, ports P)", "Both ends must agree on the protocol: LACP uses active/passive, `on` is static. Then `shutdown` / `no shutdown` the members.", _ec_formed),
           ("floor", "PC1 reaches the file server FS1 and the gateway over the bundle", "Traffic should flow with both uplinks bundled (a single remaining link is not the fix).",
            all_of(_ec_formed, ping_ok("PC1", "10.5.0.20", "PC1 -> FS1"), ping_ok("PC1", "10.5.0.1", "PC1 -> gateway"), _ec_keep))],
    constraints=[_ec_keep], limitations=NET_LIMITS)


# =============================================================================
# 10. BPDU guard on a port that must carry an approved downstream switch
# =============================================================================

def _setup_bg(s: dict) -> None:
    add_switch(s, "ACC1", ["Gi0/1", "Gi0/2", "Gi0/3", "Gi0/5"], {10: "USERS"})
    add_switch(s, "MEET", ["Gi0/1", "Gi0/2", "Gi0/3"], {10: "USERS"}, locked=True)
    acc, meet = s["devices"]["ACC1"]["ifaces"], s["devices"]["MEET"]["ifaces"]
    acc["Gi0/1"].update(mode="access", vlan=10)
    for p in ("Gi0/2", "Gi0/3", "Gi0/5"):
        acc[p].update(mode="access", vlan=10, portfast=True, bpduguard=True)
    meet["Gi0/1"].update(mode="access", vlan=10)
    meet["Gi0/2"].update(mode="access", vlan=10)
    meet["Gi0/3"].update(mode="access", vlan=10)
    add_router(s, "R1", {"Gi0/0": ("10.8.0.1", 24)})
    add_host(s, "PC1", "10.8.0.10", 24, "10.8.0.1", role="Desk PC")
    add_host(s, "PC2", "10.8.0.11", 24, "10.8.0.1", role="Desk PC")
    add_host(s, "PROJ", "10.8.0.30", 24, "10.8.0.1", role="Meeting-room PC behind MEET")
    link(s, "R1", "Gi0/0", "ACC1", "Gi0/1")
    link(s, "PC1", "eth0", "ACC1", "Gi0/2")
    link(s, "PC2", "eth0", "ACC1", "Gi0/3")
    link(s, "ACC1", "Gi0/5", "MEET", "Gi0/1")
    link(s, "PROJ", "eth0", "MEET", "Gi0/2")
    layout(s, R1=(500, 40), ACC1=(500, 170), PC1=(250, 330), PC2=(420, 330), MEET=(700, 330), PROJ=(880, 330))
    finish(s, "ACC1")


def _bg_ok(state):
    p = state["devices"]["ACC1"]["ifaces"]["Gi0/5"]
    if p["errdisabled"]:
        return False, "ACC1 Gi0/5 is still err-disabled (shutdown, then no shutdown, after the cause is fixed)"
    return ping_ok("PROJ", "10.8.0.1", "PROJ -> gateway")(state)


def _bg_policy(state):
    for p in ("Gi0/2", "Gi0/3"):
        i = state["devices"]["ACC1"]["ifaces"][p]
        if not (i["bpduguard"] and i["portfast"]):
            return False, f"ACC1 {p} is a desk port and must keep portfast + BPDU guard"
        if i["bpdufilter"]:
            return False, f"ACC1 {p}: BPDU filter hides loops and must not be used"
    g = state["devices"]["ACC1"]["ifaces"]["Gi0/5"]
    if g["bpdufilter"]:
        return False, "Gi0/5: BPDU filter is not the answer, the port must hear the switch's BPDUs"
    return True, ""


LABS.register(
    "net-bpduguard-approved-switch", title="The meeting-room switch is cut off: BPDU guard err-disabled the port it is plugged into",
    ticket="Facilities installed an approved 8-port switch (MEET, managed by the AV contractor, read-only for you) in the meeting room and plugged it into ACC1 Gi0/5. "
           "The port went err-disabled the moment it was connected. Desk ports Gi0/2-3 are protected by portfast + BPDU guard, and that policy stays. "
           "Make the approved switch work without weakening the desk ports.",
    setup=_setup_bg,
    tasks=[("why", "`show spanning-tree` / the log identify BPDU guard as the reason, and Gi0/5 is up again", "`show logging`: 'bpduguard error detected on Gi0/5'. A guarded edge port err-disables when a switch speaks BPDUs to it.", _bg_ok),
           ("port", "Gi0/5 is no longer an edge port (no portfast, no BPDU guard)", "An uplink to another switch is not an edge port: remove `spanning-tree portfast` and BPDU guard from Gi0/5 only.",
            lambda st: ((not st["devices"]["ACC1"]["ifaces"]["Gi0/5"]["bpduguard"] and not st["devices"]["ACC1"]["ifaces"]["Gi0/5"]["portfast"]), "Gi0/5 still has portfast or BPDU guard")),
           ("policy", "The meeting-room PC works and the desk-port policy is intact", "Do not touch Gi0/2-3 and do not use BPDU filter.",
            all_of(_bg_ok, _bg_policy))],
    constraints=[_bg_policy], limitations=NET_LIMITS)


# =============================================================================
# 11. port security: sticky MAC of the old PC; phone + PC on one port
# =============================================================================

def _setup_ps(s: dict) -> None:
    add_switch(s, "ACC1", ["Gi0/1", "Gi0/2", "Gi0/3", "Gi0/4"], {10: "USERS"})
    add_router(s, "R1", {"Gi0/0": ("10.7.0.1", 24)})
    add_host(s, "DESK12", "10.7.0.12", 24, "10.7.0.1", role="Desk 12: PC replaced on Monday")
    add_host(s, "DESK14", "10.7.0.14", 24, "10.7.0.1", role="Desk 14: PC with a softphone adaptor", extra_macs=["00:aa:00:00:14:01"])
    add_host(s, "DESK15", "10.7.0.15", 24, "10.7.0.1", role="Desk 15: single PC (reference, works)")
    acc = s["devices"]["ACC1"]["ifaces"]
    acc["Gi0/1"].update(mode="access", vlan=10)
    old = "00:de:ad:00:00:12"
    acc["Gi0/2"].update(mode="access", vlan=10, portfast=True, psec={"max": 1, "violation": "shutdown", "sticky": True, "macs": [old]})
    acc["Gi0/3"].update(mode="access", vlan=10, portfast=True, psec={"max": 1, "violation": "shutdown", "sticky": False, "macs": []})
    acc["Gi0/4"].update(mode="access", vlan=10, portfast=True, psec={"max": 1, "violation": "shutdown", "sticky": True, "macs": []})
    link(s, "R1", "Gi0/0", "ACC1", "Gi0/1")
    link(s, "DESK12", "eth0", "ACC1", "Gi0/2")
    link(s, "DESK14", "eth0", "ACC1", "Gi0/3")
    link(s, "DESK15", "eth0", "ACC1", "Gi0/4")
    layout(s, R1=(520, 40), ACC1=(520, 170), DESK12=(250, 340), DESK14=(520, 340), DESK15=(790, 340))
    finish(s, "ACC1")


def _ps_policy(state):
    for p, mx in (("Gi0/2", 1), ("Gi0/3", 2), ("Gi0/4", 1)):
        i = state["devices"]["ACC1"]["ifaces"][p]
        ps = i.get("psec")
        if not ps:
            return False, f"ACC1 {p}: port security was removed (it is a security policy: fix it, do not disable it)"
        if ps.get("violation") != "shutdown":
            return False, f"ACC1 {p}: the violation action must stay `shutdown`"
        if ps.get("max") != mx:
            return False, f"ACC1 {p}: maximum should be {mx} (it is {ps.get('max')})"
    old = "00:de:ad:00:00:12"
    if old in state["devices"]["ACC1"]["ifaces"]["Gi0/2"]["psec"]["macs"]:
        return False, "Gi0/2 still holds the old PC's sticky MAC address"
    return True, ""


LABS.register(
    "net-port-security-sticky-swap", title="Two desks are dead after a PC swap and a new softphone: port-security violations",
    ticket="Desk 12 got a new PC on Monday and its port went err-disabled. Desk 14 added a USB softphone adaptor (a second MAC on the same port) and lost the network too. "
           "Port security with `violation shutdown` is company policy and must stay on every desk port. Desk 15 is a control that works.",
    setup=_setup_ps,
    tasks=[("d12", "DESK12 (new PC) reaches the gateway", "`show port-security interface gi0/2`: the stale sticky MAC belongs to the old PC. Remove it, then bounce the port.",
            ping_ok("DESK12", "10.7.0.1", "DESK12 -> gateway")),
           ("d14", "DESK14 (PC + softphone adaptor) reaches the gateway", "Two MAC addresses need `switchport port-security maximum 2` on that port (then bounce it).",
            ping_ok("DESK14", "10.7.0.1", "DESK14 -> gateway")),
           ("policy", "Port security is still on with violation shutdown everywhere, old MAC gone, maximum right per port", "Fixing these ports must not remove port security from any port.",
            all_of(ping_ok("DESK12", "10.7.0.1", "DESK12"), ping_ok("DESK14", "10.7.0.1", "DESK14"), ping_ok("DESK15", "10.7.0.1", "DESK15"), _ps_policy))],
    constraints=[_ps_policy], limitations=NET_LIMITS)
