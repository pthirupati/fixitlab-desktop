"""Graded networking labs, family A: addressing, VLAN trunks, spanning tree, OSPF adjacency, BGP peering, static routes, ACL order."""

from __future__ import annotations

from . import netlab_model as nm
from .netlab_labs import (LABS, NET_LIMITS, Net, all_of, baseline_same, default_via, finish, has_route, layout, no_static_routes, not_reachable,
                          path_avoids, path_uses, ping_ok, shadowed, tcp_ok)
from .netlab_model import (acl_entry, add_host, add_router, add_switch, link, set_acl, static_route)


# =============================================================================
# 1. addressing: wrong gateway, wrong mask
# =============================================================================

def _setup_subnet(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.20.4.1", 24), "Gi0/1": ("10.30.0.1", 24)})
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3", "Gi0/4"])
    add_host(s, "PC-A", "10.20.4.50", 24, "10.20.4.254", role="Sales desk PC")
    add_host(s, "PC-B", "10.20.4.60", 28, "10.20.4.1", role="Sales desk PC")
    add_host(s, "PC-C", "10.20.4.200", 24, "10.20.4.1", role="Reference PC (works)")
    add_host(s, "FILESRV", "10.30.0.10", 24, "10.30.0.1", kind="server", services=[445, 80], role="File server")
    link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
    link(s, "PC-A", "eth0", "SW1", "Gi0/2")
    link(s, "PC-B", "eth0", "SW1", "Gi0/3")
    link(s, "PC-C", "eth0", "SW1", "Gi0/4")
    link(s, "R1", "Gi0/1", "FILESRV", "eth0")
    layout(s, **{"PC-A": (110, 80), "PC-B": (110, 200), "PC-C": (110, 320), "SW1": (330, 200), "R1": (560, 200), "FILESRV": (800, 200)})
    finish(s, "PC-A")


def _subnet_t1(state):
    return ping_ok("PC-A", "10.30.0.10", "PC-A -> file server 10.30.0.10")(state)


def _subnet_t2(state):
    return all_of(ping_ok("PC-B", "10.20.4.200", "PC-B -> PC-C 10.20.4.200"), ping_ok("PC-B", "10.30.0.10", "PC-B -> file server 10.30.0.10"))(state)


def _subnet_t3(state):
    ok, why = all_of(_subnet_t1, _subnet_t2)(state)
    if not ok:
        return False, why
    for h in ("PC-A", "PC-B"):
        i = state["devices"][h]["ifaces"]["eth0"]
        if i["plen"] != 24:
            return False, f"{h} is configured /{i['plen']} but the sales LAN is 10.20.4.0/24"
        if default_via(state, h) != "10.20.4.1":
            return False, f"{h} has no default route via the router 10.20.4.1 (it reaches the server only by a workaround)"
    return all_of(tcp_ok("PC-A", "10.30.0.10", 445), tcp_ok("PC-B", "10.30.0.10", 445))(state)


def _subnet_keep(state):
    n = Net(state)
    if n.duplicate_ips():
        return False, "two interfaces share an address: " + ", ".join(f"{k} on {v}" for k, v in n.duplicate_ips().items())
    if not (baseline_same(state, "R1", "ifaces", "routes", "acls") and baseline_same(state, "PC-C", "ifaces", "routes")):
        return False, "the router or PC-C (which already worked) was changed; the faults are on the two broken PCs"
    for h in ("PC-A", "PC-B"):
        ip = state["devices"][h]["ifaces"]["eth0"]["ip"]
        if not nm.ip_in(ip or "", "10.20.4.0/24"):
            return False, f"{h} must keep an address inside 10.20.4.0/24 (it was moved out of its LAN)"
    return True, ""


LABS.register(
    "net-subnet-mask-gateway", title="Two sales PCs cannot reach the file server: wrong gateway and wrong mask",
    ticket="PC-A and PC-B on the sales LAN (10.20.4.0/24) cannot reach the file server at 10.30.0.10, while PC-C on the same switch can. "
           "Find what is different about the two broken PCs and fix them on the PCs; the router is correct.",
    setup=_setup_subnet,
    tasks=[("pca", "PC-A reaches the file server at 10.30.0.10", "Compare `ip route` and `ip addr` on PC-A with PC-C. Does the gateway answer ARP?", _subnet_t1),
           ("pcb", "PC-B reaches PC-C (10.20.4.200) and the file server", "Work out which addresses a /28 puts on-link for PC-B, and whether the router is one of them.", _subnet_t2),
           ("clean", "Both PCs use the LAN's real mask and the router as default gateway, and open tcp/445 on the server",
            "A static route to the server would pass a ping; the checklist wants the same configuration PC-C has.", _subnet_t3)],
    constraints=[_subnet_keep], limitations=NET_LIMITS)


# =============================================================================
# 2. VLAN trunking: allowed list, missing VLAN, native mismatch
# =============================================================================

def _setup_vlan(s: dict) -> None:
    add_switch(s, "ACC1", ["Gi0/1", "Gi0/2", "Gi0/3"], {10: "USERS", 20: "VOICE"})
    add_switch(s, "DIST", ["Gi0/1", "Gi0/2", "Gi0/3"], {10: "USERS", 99: "MGMT"})
    acc, dist = s["devices"]["ACC1"], s["devices"]["DIST"]
    acc["ifaces"]["Gi0/1"].update(mode="trunk", allowed=[10], native=1)
    acc["ifaces"]["Gi0/2"].update(mode="access", vlan=10)
    acc["ifaces"]["Gi0/3"].update(mode="access", vlan=20)
    dist["ifaces"]["Gi0/1"].update(mode="trunk", allowed=[10, 20, 99], native=1)
    dist["ifaces"]["Gi0/2"].update(mode="trunk", allowed=[10, 20, 99], native=1)
    dist["ifaces"]["Gi0/3"].update(mode="access", vlan=99)
    r = add_router(s, "R1", {"Gi0/0": None})
    r["ifaces"]["Gi0/0"]["admin_up"] = True
    nm.add_iface(r, "Gi0/0.10", ip="10.10.10.1", plen=24, encap=10)
    nm.add_iface(r, "Gi0/0.20", ip="10.10.20.1", plen=24, encap=20)
    nm.add_iface(r, "Gi0/0.99", ip="10.99.0.1", plen=24, encap=99, encap_native=True)
    add_host(s, "PC10", "10.10.10.10", 24, "10.10.10.1", role="User PC (VLAN 10)")
    add_host(s, "PC20", "10.10.20.10", 24, "10.10.20.1", role="IP phone gateway test PC (VLAN 20)")
    add_host(s, "MGMT-PC", "10.99.0.10", 24, "10.99.0.1", role="Management workstation (VLAN 99)")
    link(s, "ACC1", "Gi0/1", "DIST", "Gi0/1")
    link(s, "DIST", "Gi0/2", "R1", "Gi0/0")
    link(s, "PC10", "eth0", "ACC1", "Gi0/2")
    link(s, "PC20", "eth0", "ACC1", "Gi0/3")
    link(s, "MGMT-PC", "eth0", "DIST", "Gi0/3")
    layout(s, PC10=(90, 90), PC20=(90, 270), ACC1=(300, 180), DIST=(520, 180), R1=(740, 180), **{"MGMT-PC": (520, 360)})
    finish(s, "ACC1")


def _vlan_keep(state):
    a = state["devices"]["ACC1"]["ifaces"]["Gi0/1"]
    if a["mode"] != "trunk" or a["allowed"] == "all":
        return False, "the ACC1-DIST uplink must stay an explicit trunk (allowed VLAN list), not 'all VLANs'"
    if 99 in a["allowed"]:
        return False, "the management VLAN 99 must not be carried on the user uplink"
    d2 = state["devices"]["DIST"]["ifaces"]["Gi0/2"]
    if d2["allowed"] == "all" or not {10, 20, 99} <= set(d2["allowed"]):
        return False, "the DIST-R1 trunk must carry VLANs 10, 20 and 99 (explicit list)"
    for host, port, vl in (("PC10", "Gi0/2", 10), ("PC20", "Gi0/3", 20)):
        p = state["devices"]["ACC1"]["ifaces"][port]
        if p["mode"] != "access" or p["vlan"] != vl:
            return False, f"ACC1 {port} (the {host} port) must stay an access port in VLAN {vl}"
    return True, ""


def _vlan99_off_uplink(state):
    al = state["devices"]["ACC1"]["ifaces"]["Gi0/1"]["allowed"]
    if al == "all" or 99 in al:
        return False, "VLAN 99 (management) is carried on the ACC1 user uplink"
    return True, ""


LABS.register(
    "net-vlan-trunk-native", title="VLAN 20 and the management VLAN are dead: trunk list, missing VLAN and native mismatch",
    ticket="After a switch refresh, the VLAN 20 test PC cannot reach its gateway and the management workstation (VLAN 99) cannot reach the router, "
           "while VLAN 10 works. The router uses subinterfaces (router-on-a-stick) and carries the management VLAN as its native VLAN.",
    setup=_setup_vlan,
    tasks=[("v20", "PC20 (VLAN 20) reaches its gateway 10.10.20.1", "Follow VLAN 20 hop by hop: allowed list on each trunk end, and does each switch know the VLAN?",
            ping_ok("PC20", "10.10.20.1", "PC20 -> 10.10.20.1")),
           ("mgmt", "MGMT-PC (VLAN 99) reaches the router at 10.99.0.1", "Compare the native VLAN on the DIST-R1 trunk with the router's native subinterface (`show interfaces trunk`).",
            ping_ok("MGMT-PC", "10.99.0.1", "MGMT-PC -> 10.99.0.1")),
           ("inter", "PC10 and PC20 reach each other through the router, and MGMT-PC still cannot see the user VLANs' uplink",
            "After both fixes, route between VLANs 10 and 20; keep the management VLAN off the user uplink.",
            all_of(ping_ok("PC10", "10.10.20.10", "PC10 -> PC20"), ping_ok("PC20", "10.10.10.10", "PC20 -> PC10"), _vlan99_off_uplink))],
    constraints=[_vlan_keep], limitations=NET_LIMITS)


# =============================================================================
# 3. spanning tree: BPDU filter hides a patch-cable loop; wrong root
# =============================================================================

def _setup_stp(s: dict) -> None:
    for name in ("CORE", "ACC1", "ACC2"):
        add_switch(s, name, [f"Gi0/{i}" for i in range(1, 8)], {10: "USERS"})
    for sw in ("CORE", "ACC1", "ACC2"):
        s["devices"][sw]["ifaces"]["Gi0/1"].update(mode="access", vlan=10)
    core, acc1, acc2 = (s["devices"][x]["ifaces"] for x in ("CORE", "ACC1", "ACC2"))
    core["Gi0/2"].update(mode="trunk")
    core["Gi0/3"].update(mode="trunk")
    acc1["Gi0/1"].update(mode="trunk")
    acc1["Gi0/3"].update(mode="trunk")
    acc2["Gi0/1"].update(mode="trunk")
    acc2["Gi0/3"].update(mode="trunk")
    acc1["Gi0/2"].update(mode="access", vlan=10, portfast=True)
    acc2["Gi0/2"].update(mode="access", vlan=10, portfast=True)
    for p in ("Gi0/5", "Gi0/6"):
        acc1[p].update(mode="access", vlan=10, portfast=True, bpdufilter=True)
    s["devices"]["ACC2"]["stp"]["prio"]["10"] = 4096
    add_router(s, "R1", {"Gi0/0": ("10.50.1.1", 24)})
    add_host(s, "PC1", "10.50.1.10", 24, "10.50.1.1", role="Office PC on ACC1")
    add_host(s, "SRV", "10.50.1.20", 24, "10.50.1.1", kind="server", services=[80], role="Server on ACC2")
    link(s, "R1", "Gi0/0", "CORE", "Gi0/1")
    link(s, "CORE", "Gi0/2", "ACC1", "Gi0/1")
    link(s, "CORE", "Gi0/3", "ACC2", "Gi0/1")
    link(s, "ACC1", "Gi0/3", "ACC2", "Gi0/3")
    link(s, "PC1", "eth0", "ACC1", "Gi0/2")
    link(s, "SRV", "eth0", "ACC2", "Gi0/2")
    link(s, "ACC1", "Gi0/5", "ACC1", "Gi0/6")
    layout(s, R1=(500, 40), CORE=(500, 150), ACC1=(260, 300), ACC2=(740, 300), PC1=(110, 420), SRV=(890, 420))
    finish(s, "ACC1")


def _stp_loopfree(state):
    n = Net(state)
    if n.l2_loop_domains():
        return False, "broadcast storm: a forwarding loop in " + "; ".join(f"VLAN {d['vlan']} across {', '.join(d['switches'])}" for d in n.l2_loop_domains())
    return ping_ok("PC1", "10.50.1.20", "PC1 -> SRV")(state)


def _stp_root(state):
    n = Net(state)
    root = n.stp(10)["root"].get("CORE")
    if root != "CORE":
        return False, f"the root bridge for VLAN 10 is {root}, not CORE: user-facing switches carry the core's traffic"
    return True, ""


def _stp_ports(state):
    for p in ("Gi0/5", "Gi0/6"):
        i = state["devices"]["ACC1"]["ifaces"][p]
        if i["bpdufilter"]:
            return False, f"ACC1 {p} still has BPDU filter enabled: it hides loops from spanning tree"
        if not (i["portfast"] and i["bpduguard"]):
            return False, f"ACC1 {p} is an edge port: it needs portfast and BPDU guard so a loop err-disables it"
    return True, ""


def _stp_keep(state):
    for sw in ("CORE", "ACC1", "ACC2"):
        d = state["devices"][sw]
        if d["stp"]["off"] or d["stp"]["mode"] == "off":
            return False, f"spanning tree was disabled on {sw}"
    for sw, p in (("ACC1", "Gi0/1"), ("ACC1", "Gi0/3"), ("ACC2", "Gi0/1"), ("ACC2", "Gi0/3"), ("CORE", "Gi0/2"), ("CORE", "Gi0/3"), ("CORE", "Gi0/1")):
        i = state["devices"][sw]["ifaces"][p]
        if not i["admin_up"] or i["errdisabled"]:
            return False, f"{sw} {p} (an uplink) is down: the redundant topology must stay intact"
    return True, ""


LABS.register(
    "net-stp-bpdufilter-loop", title="Broadcast storm after two wall jacks were patched together",
    ticket="At 09:10 the whole office lost the network: switch CPUs are pegged and nothing pings. Facilities admit they patched two wall jacks of ACC1 "
           "(Gi0/5 and Gi0/6) together. Someone had also 'fixed' flapping on those ports earlier. Restore service without cutting the redundant uplinks, "
           "and make the core the root bridge for VLAN 10.",
    setup=_setup_stp,
    tasks=[("storm", "The storm is gone: no forwarding loop in VLAN 10 and PC1 reaches the server", "Which per-port STP feature stops a switch from hearing a BPDU that would reveal the loop?", _stp_loopfree),
           ("root", "CORE is the spanning-tree root bridge for VLAN 10", "`show spanning-tree vlan 10` on a switch tells you who the root is and why.", _stp_root),
           ("edge", "The wall-jack ports run portfast with BPDU guard and no BPDU filter", "An edge port should err-disable if it ever hears a BPDU.",
            lambda st: all_of(_stp_loopfree, _stp_ports)(st))],
    constraints=[_stp_keep], limitations=NET_LIMITS)


# =============================================================================
# 4 and 5. OSPF adjacency
# =============================================================================

def _setup_ospf_timers(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("172.16.12.1", 30)})
    add_router(s, "R2", {"Gi0/0": ("172.16.12.2", 30), "Gi0/1": ("172.16.23.1", 30)})
    add_router(s, "R3", {"Gi0/0": ("172.16.23.2", 30), "Gi0/1": ("10.3.0.1", 24)})
    for r, nets in (("R1", [("10.1.0.0/24", 0), ("172.16.12.0/30", 0)]), ("R2", [("172.16.12.0/30", 0), ("172.16.23.0/30", 0)]),
                    ("R3", [("172.16.23.0/30", 1), ("10.3.0.0/24", 1)])):
        s["devices"][r]["ospf"] = {"pid": 1, "router_id": {"R1": "1.1.1.1", "R2": "2.2.2.2", "R3": "3.3.3.3"}[r],
                                    "networks": [{"prefix": p, "area": a} for p, a in nets], "passive": [], "passive_default": False,
                                    "active": [], "area_auth": {}}
    s["devices"]["R1"]["ospf"]["passive"] = ["Gi0/0"]
    s["devices"]["R3"]["ospf"]["passive"] = ["Gi0/1"]
    s["devices"]["R1"]["ifaces"]["Gi0/1"]["ospf"] = {"hello": 5}
    add_host(s, "HA", "10.1.0.10", 24, "10.1.0.1", role="Host on the R1 LAN")
    add_host(s, "HC", "10.3.0.10", 24, "10.3.0.1", role="Host on the R3 LAN", services=[80])
    link(s, "HA", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "R3", "Gi0/0")
    link(s, "R3", "Gi0/1", "HC", "eth0")
    layout(s, HA=(70, 200), R1=(260, 200), R2=(490, 200), R3=(720, 200), HC=(920, 200))
    finish(s, "R1")


def _adj(a: str, b: str):
    def pred(state):
        for x in Net(state).ospf_adjacencies():
            if {x["a"][0], x["b"][0]} == {a, b}:
                if x["state"] == "FULL":
                    return True, ""
                return False, f"{a}-{b} OSPF adjacency is {x['state']}: {x['reason']}"
        return False, f"{a} and {b} do not even see each other as OSPF neighbours (no OSPF-enabled interfaces on a shared segment)"
    return pred


def _ospf_keep(*devs):
    def pred(state):
        ok, why = no_static_routes(state, *devs)
        if not ok:
            return ok, why
        for d in devs:
            for n, i in state["devices"][d]["ifaces"].items():
                if i["ospf"].get("hello") is not None and i["ospf"]["hello"] < 3:
                    return False, f"{d} {n}: hello interval {i['ospf']['hello']}s is absurdly aggressive; use a consistent normal timer"
        return True, ""
    return pred


LABS.register(
    "net-ospf-timers-area", title="OSPF neighbours never form: hello timers on one link, area on the other",
    ticket="Branch hosts on the R1 LAN cannot reach the R3 LAN. R1, R2 and R3 are meant to learn each other's LANs through OSPF; "
           "`show ip ospf neighbor` is empty on R2. Fix the adjacencies; do not paper over them with static routes.",
    setup=_setup_ospf_timers,
    tasks=[("r1r2", "R1 and R2 form a FULL OSPF adjacency", "Compare `show ip ospf interface` on both ends of the R1-R2 link: timers must agree.", _adj("R1", "R2")),
           ("r2r3", "R2 and R3 form a FULL OSPF adjacency", "Compare the area each side puts the 172.16.23.0/30 link in.", _adj("R2", "R3")),
           ("e2e", "HA reaches HC using only OSPF-learned routes", "Once both adjacencies are FULL, `show ip route ospf` on R1 lists the R3 LAN.",
            all_of(_adj("R1", "R2"), _adj("R2", "R3"), ping_ok("HA", "10.3.0.10", "HA -> HC"), ping_ok("HC", "10.1.0.10", "HC -> HA")))],
    constraints=[_ospf_keep("R1", "R2", "R3")], limitations=NET_LIMITS)


def _setup_ospf_mtu(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("192.168.1.1", 24), "Gi0/1": ("10.0.12.1", 30)})
    add_router(s, "R2", {"Gi0/0": ("10.0.12.2", 30), "Gi0/1": ("10.0.23.1", 30)})
    add_router(s, "R3", {"Gi0/0": ("10.0.23.2", 30), "Gi0/1": ("192.168.3.1", 24)})
    for r, nets in (("R1", [("192.168.1.0/24", 0), ("10.0.12.0/30", 0)]), ("R2", [("10.0.12.0/30", 0), ("10.0.23.0/30", 0)]),
                    ("R3", [("10.0.23.0/30", 0), ("192.168.3.0/24", 0)])):
        s["devices"][r]["ospf"] = {"pid": 1, "router_id": {"R1": "1.1.1.1", "R2": "2.2.2.2", "R3": "3.3.3.3"}[r],
                                    "networks": [{"prefix": p, "area": a} for p, a in nets], "passive": [], "passive_default": False,
                                    "active": [], "area_auth": {}}
    s["devices"]["R1"]["ospf"]["passive"] = ["Gi0/0"]
    s["devices"]["R3"]["ospf"]["passive"] = ["Gi0/1"]
    s["devices"]["R2"]["ifaces"]["Gi0/0"]["mtu"] = 1400
    for r, ifn, key in (("R2", "Gi0/1", "Tr0ub4dor"), ("R3", "Gi0/0", "Tr0ub4d0r")):
        s["devices"][r]["ifaces"][ifn]["ospf"].update(auth="md5", key=key)
    add_host(s, "HOST1", "192.168.1.10", 24, "192.168.1.1", role="Host on the R1 LAN")
    add_host(s, "HOST3", "192.168.3.10", 24, "192.168.3.1", role="Host on the R3 LAN", services=[80])
    link(s, "HOST1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "R3", "Gi0/0")
    link(s, "R3", "Gi0/1", "HOST3", "eth0")
    layout(s, HOST1=(70, 200), R1=(260, 200), R2=(490, 200), R3=(720, 200), HOST3=(920, 200))
    finish(s, "R2")


def _mtu_policy(state):
    ok, why = _ospf_keep("R1", "R2", "R3")(state)
    if not ok:
        return ok, why
    for d in ("R1", "R2", "R3"):
        for n, i in state["devices"][d]["ifaces"].items():
            if i["ospf"].get("mtu_ignore"):
                return False, f"{d} {n} uses 'ip ospf mtu-ignore': that hides the mismatch, big packets would still be dropped"
    a, b = state["devices"]["R2"]["ifaces"]["Gi0/1"], state["devices"]["R3"]["ifaces"]["Gi0/0"]
    if a["ospf"].get("auth") != "md5" or b["ospf"].get("auth") != "md5":
        return False, "the R2-R3 link must keep MD5 authentication (security policy): fix the key, do not remove authentication"
    if state["devices"]["R1"]["ifaces"]["Gi0/1"]["mtu"] != state["devices"]["R2"]["ifaces"]["Gi0/0"]["mtu"]:
        return False, "the R1-R2 interface MTUs differ"
    return True, ""


LABS.register(
    "net-ospf-mtu-auth", title="OSPF stuck in EXSTART on one link and silent on the other: MTU and MD5 key",
    ticket="After a tunnel experiment and a password rotation, R2 shows one neighbour stuck in EXSTART and none at all on the other link. "
           "Restore OSPF between R1, R2 and R3 while keeping authentication on the R2-R3 link, and prove a full-size packet crosses the network.",
    setup=_setup_ospf_mtu,
    tasks=[("exstart", "R1 and R2 reach FULL (not EXSTART)", "What does `show interfaces` say about MTU on each end of the R1-R2 link?", _adj("R1", "R2")),
           ("auth", "R2 and R3 reach FULL with MD5 authentication still enabled", "The two ends hash with different keys; read both configs (`show running-config | section interface`).", _adj("R2", "R3")),
           ("full", "A 1500-byte do-not-fragment ping from HOST1 reaches HOST3 and back",
            "Even a working adjacency does not help if one interface still carries a smaller MTU.",
            all_of(_adj("R1", "R2"), _adj("R2", "R3"), ping_ok("HOST1", "192.168.3.10", "1500-byte DF ping", size=1472, df=True)))],
    constraints=[_mtu_policy], limitations=NET_LIMITS)


# =============================================================================
# 6. BGP peering
# =============================================================================

def _setup_bgp(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("198.51.100.2", 30), "Gi0/1": ("203.0.113.1", 24), "Lo0": ("10.255.0.1", 32)})
    isp = add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("192.0.2.1", 24)}, locked=True, role="Provider edge (read-only)")
    r1["bgp"] = {"asn": 65001, "neighbors": [{"ip": "198.51.100.1", "remote_as": 64501, "password": None, "update_source": "Lo0", "multihop": 1, "shutdown": False}],
                 "networks": []}
    isp["bgp"] = {"asn": 64500, "neighbors": [{"ip": "198.51.100.2", "remote_as": 65001, "password": "lab-bgp-pw", "update_source": None, "multihop": 1, "shutdown": False}],
                  "networks": ["192.0.2.0/24"]}
    static_route(r1, "0.0.0.0/0", "198.51.100.1")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443, 80], role="Public web server (R1 LAN)")
    add_host(s, "INET", "192.0.2.10", 24, "192.0.2.1", kind="server", locked=True, services=[80], role="Internet test host (behind the ISP)")
    link(s, "R1", "Gi0/0", "ISP", "Gi0/0")
    link(s, "R1", "Gi0/1", "WEB", "eth0")
    link(s, "ISP", "Gi0/1", "INET", "eth0")
    layout(s, WEB=(90, 200), R1=(330, 200), ISP=(600, 200), INET=(850, 200))
    finish(s, "R1")


def _bgp_est(state):
    for x in Net(state).bgp_sessions():
        if x["dev"] == "R1" and x["neighbor"] == "198.51.100.1":
            return (x["state"] == "Established"), f"BGP R1-ISP is {x['state']}: {x['reason']}"
    return False, "R1 has no neighbor statement for the ISP (198.51.100.1)"


def _bgp_isp_learns(state):
    ok, why = _bgp_est(state)
    if not ok:
        return False, why
    n = Net(state)
    for r in n.rib("ISP"):
        if str(r["prefix"]) == "203.0.113.0/24" and r["src"] == "B":
            return True, ""
    return False, "the ISP has no BGP route for 203.0.113.0/24: R1 is not advertising its LAN"


def _bgp_keep(state):
    r1 = state["devices"]["R1"]
    if any(r["prefix"] in ("192.0.2.0/24",) for r in r1["routes"]):
        return False, "R1 has a static route to the ISP's 192.0.2.0/24: it must be learned from BGP"
    for nb in r1["bgp"]["neighbors"]:
        if nb["shutdown"]:
            return False, "the neighbor is administratively shut down"
        if nb["multihop"] > 1:
            return False, "ebgp-multihop is not needed for a directly connected peer and hides a source-address problem"
    if not nm.ip_ok(r1["ifaces"]["Gi0/0"]["ip"] or "") or r1["ifaces"]["Gi0/0"]["ip"] != "198.51.100.2":
        return False, "the point-to-point address on R1 Gi0/0 must not change (the ISP's neighbor statement uses it)"
    return True, ""


LABS.register(
    "net-bgp-peering-down", title="eBGP to the provider is down: remote AS, MD5 password and update source",
    ticket="The provider says 'we see nothing from you'. The web server at 203.0.113.10 is unreachable from the internet test host, although R1 itself can ping "
           "the provider and has a default route. You can only log in to R1; the provider edge is read-only. The contract: your AS is 65001, the provider is "
           "AS 64500, sessions use the shared MD5 password lab-bgp-pw and you advertise 203.0.113.0/24.",
    setup=_setup_bgp,
    tasks=[("session", "The eBGP session R1 - ISP is Established", "`show ip bgp neighbors 198.51.100.1` and `show ip bgp summary` explain the state; there are three separate reasons.", _bgp_est),
           ("adv", "The ISP learns 203.0.113.0/24 from R1 over BGP", "A session alone advertises nothing: BGP only announces prefixes you ask it to, and they must be in the routing table.", _bgp_isp_learns),
           ("web", "The internet host reaches the web server on tcp/443", "Return traffic needs the ISP to know the way back.",
            all_of(_bgp_isp_learns, tcp_ok("INET", "203.0.113.10", 443, bulk=True, label="INET -> WEB:443")))],
    constraints=[_bgp_keep], limitations=NET_LIMITS)


# =============================================================================
# 7. static routes: missing return route, default route over the wrong link
# =============================================================================

def _setup_static(s: dict) -> None:
    ra = add_router(s, "RA", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("172.31.0.1", 30), "Gi0/2": ("203.0.113.2", 30)})
    rb = add_router(s, "RB", {"Gi0/0": ("10.2.0.1", 24), "Gi0/1": ("172.31.0.2", 30), "Gi0/2": ("198.51.100.2", 30)})
    isp = add_router(s, "ISP", {"Gi0/0": ("203.0.113.1", 30), "Gi0/1": ("198.51.100.1", 30), "Gi0/2": ("8.8.8.1", 24)}, locked=True,
                     role="Provider (read-only): carries public addresses only")
    static_route(ra, "0.0.0.0/0", "203.0.113.1")
    static_route(ra, "10.2.0.0/24", "203.0.113.1")
    static_route(rb, "0.0.0.0/0", "198.51.100.1")
    add_host(s, "HA", "10.1.0.10", 24, "10.1.0.1", role="Site A host")
    add_host(s, "HB", "10.2.0.10", 24, "10.2.0.1", kind="server", services=[445, 80], role="Site B file server")
    add_host(s, "INET", "8.8.8.8", 24, "8.8.8.1", kind="server", locked=True, services=[443, 53], role="Internet host (behind the ISP)")
    link(s, "HA", "eth0", "RA", "Gi0/0")
    link(s, "RA", "Gi0/1", "RB", "Gi0/1")
    link(s, "RA", "Gi0/2", "ISP", "Gi0/0")
    link(s, "RB", "Gi0/2", "ISP", "Gi0/1")
    link(s, "RB", "Gi0/0", "HB", "eth0")
    link(s, "ISP", "Gi0/2", "INET", "eth0")
    layout(s, HA=(70, 260), RA=(280, 260), RB=(640, 260), HB=(880, 260), ISP=(460, 110), INET=(700, 60))
    finish(s, "RA")


def _static_vpn(src, dst_ip, rev_src, rev_dst_ip):
    def pred(state):
        n = Net(state)
        r = n.ping(src, dst_ip)
        if not r["ok"]:
            return False, f"{src} -> {dst_ip}: {r['reason'] or r['kind']}"
        for label, tr in (("forward", r["fwd"]), ("return", r["rev"])):
            if not path_uses(tr, src if label == "forward" else rev_src, "RA", "RB") or not path_avoids(tr, src if label == "forward" else rev_src, "ISP"):
                return False, f"the {label} path does not use the site-to-site link between RA and RB (it goes through the ISP instead)"
        return True, ""
    return pred


def _inet_leaves(state, h: str):
    """Internet-bound packets from `h` still leave through the ISP on the default route (NAT is out of scope for this lab)."""
    tr = Net(state).trace(h, "8.8.8.8")
    if not tr["ok"] or not path_uses(tr, h, "ISP") or not path_avoids(tr, h, "RA" if h == "HB" else "RB"):
        return False, f"{h} no longer reaches the internet host through the ISP default route ({tr['reason'] or 'path changed'})"
    return True, ""


def _static_keep(state):
    if default_via(state, "RA") != "203.0.113.1" or default_via(state, "RB") != "198.51.100.1":
        return False, "the default routes (internet access via the ISP) were changed; the inter-site traffic needs specific routes, not a new default"
    for h in ("HA", "HB"):
        ok, why = _inet_leaves(state, h)
        if not ok:
            return False, why
    return True, ""


LABS.register(
    "net-vpn-return-route", title="Site A and Site B cannot talk over the VPN link: wrong next hop and a missing return route",
    ticket="Site A (10.1.0.0/24) and Site B (10.2.0.0/24) are joined by an encrypted link between RA and RB (172.31.0.0/30). File copies A to B fail. "
           "Policy: site-to-site traffic must use that link, never the ISP, and both sites must keep their internet default route. The ISP only carries public addresses.",
    setup=_setup_static,
    tasks=[("a2b", "HA reaches HB, and the packets cross the RA-RB link, not the ISP", "`show ip route` on RA: where does the 10.2.0.0/24 route point?", _static_vpn("HA", "10.2.0.10", "HB", "10.1.0.10")),
           ("b2a", "HB reaches HA over the RA-RB link as well", "RB only has a default route: that is not an answer for 10.1.0.0/24.", _static_vpn("HB", "10.1.0.10", "HA", "10.2.0.10")),
           ("tcp", "HA opens tcp/445 on HB and both sites' internet-bound packets still leave through the ISP", "Fix with specific routes; replacing a default route would break internet access.",
            all_of(_static_vpn("HA", "10.2.0.10", "HB", "10.1.0.10"), _static_vpn("HB", "10.1.0.10", "HA", "10.2.0.10"), tcp_ok("HA", "10.2.0.10", 445),
                   lambda st: _inet_leaves(st, "HA"), lambda st: _inet_leaves(st, "HB")))],
    constraints=[_static_keep], limitations=NET_LIMITS)
