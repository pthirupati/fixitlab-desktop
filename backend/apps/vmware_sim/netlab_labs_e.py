"""Graded networking labs, family E: BGP policy (iBGP next-hop-self, local preference, prefix filtering, AS-path prepending), NAT
(static publish, interface roles) and ACL design (direction, wildcard masks, return traffic)."""

from __future__ import annotations

import copy
import ipaddress

from . import netlab_model as nm
from .netlab_labs import (LABS, NET_LIMITS, Net, all_of, baseline_same, bgp_established, bgp_setup, finish, layout, no_static_routes, not_reachable,
                          ping_ok, route_via, shut, tcp_ok, whatif)
from .netlab_model import acl_entry, add_host, add_router, add_switch, link, set_acl, static_route


# =============================================================================
# 20. iBGP: next-hop-self
# =============================================================================

def _setup_nhs(s: dict) -> None:
    add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("192.0.2.1", 24)}, locked=True, role="Provider AS 64500 (read-only)")
    add_router(s, "R1", {"Gi0/0": ("10.0.12.1", 30), "Gi0/1": ("198.51.100.2", 30)}, role="Border router, AS 65001")
    add_router(s, "R2", {"Gi0/0": ("10.0.12.2", 30), "Gi0/1": ("10.2.0.1", 24)}, role="Internal router, AS 65001")
    add_host(s, "SRV", "192.0.2.10", 24, "192.0.2.1", kind="server", services=[443], role="Provider-hosted service")
    add_host(s, "PC2", "10.2.0.10", 24, "10.2.0.1", role="Office PC behind R2")
    link(s, "ISP", "Gi0/0", "R1", "Gi0/1")
    link(s, "R1", "Gi0/0", "R2", "Gi0/0")
    link(s, "ISP", "Gi0/1", "SRV", "eth0")
    link(s, "R2", "Gi0/1", "PC2", "eth0")
    static_route(s["devices"]["R1"], "10.2.0.0/24", via="10.0.12.2")
    bgp_setup(s["devices"]["ISP"], 64500, [{"ip": "198.51.100.2", "remote_as": 65001}], ["192.0.2.0/24"])
    bgp_setup(s["devices"]["R1"], 65001, [{"ip": "198.51.100.1", "remote_as": 64500}, {"ip": "10.0.12.2", "remote_as": 65001}], ["10.2.0.0/24"])
    bgp_setup(s["devices"]["R2"], 65001, [{"ip": "10.0.12.1", "remote_as": 65001}])
    layout(s, SRV=(120, 200), ISP=(300, 200), R1=(520, 200), R2=(740, 200), PC2=(940, 200))
    finish(s, "R2")


def _nhs_route(state):
    n = Net(state)
    t = n.bgp_table().get("R2", {}).get(ipaddress.IPv4Network("192.0.2.0/24"))
    if not t:
        return False, "R2 has no BGP path to 192.0.2.0/24 at all (check the iBGP session to R1)"
    if not t["best"]:
        p = t["paths"][0]
        return False, f"R2's BGP path to 192.0.2.0/24 is inaccessible: its next hop {p['nh']} is not reachable from R2 (iBGP keeps the eBGP next hop unless told otherwise)"
    return True, ""


def _nhs_keep(state):
    for r in ("R2",):
        if any(x["prefix"] in ("0.0.0.0/0", "192.0.2.0/24") for x in state["devices"][r]["routes"]):
            return False, f"{r} has a static default/route toward the provider: BGP must supply it"
    if any(x["prefix"].startswith("198.51.100.") for x in state["devices"]["R2"]["routes"]):
        return False, "R2 has a static route to the provider link network"
    return True, ""


LABS.register(
    "net-bgp-ibgp-next-hop-self", title="R2 learns the provider route but cannot use it: iBGP next hop is the provider's address",
    ticket="R1 (border, AS 65001) peers with the provider (AS 64500) and with the internal router R2 (iBGP). `show ip bgp` on R2 lists 192.0.2.0/24 but without a best-path marker and the route "
           "is not in the routing table. PC2 cannot reach the provider-hosted service 192.0.2.10. Do not add static routes or default routes on R2.",
    setup=_setup_nhs,
    tasks=[("route", "R2 installs a BGP route for 192.0.2.0/24", "`show ip bgp 192.0.2.0` on R2: 'inaccessible'. Is the next hop (the provider's 198.51.100.1) reachable from R2?", _nhs_route),
           ("reach", "PC2 reaches the provider service 192.0.2.10", "R1 should advertise itself as the next hop to its iBGP peer: `neighbor <R2> next-hop-self`.", all_of(_nhs_route, ping_ok("PC2", "192.0.2.10", "PC2 -> 192.0.2.10"))),
           ("clean", "PC2 opens tcp/443 on the service with no static routes on R2, and the provider learns the office prefix", "Replies need the provider to know 10.2.0.0/24: it is announced by R1 over eBGP.",
            all_of(_nhs_route, _nhs_keep, tcp_ok("PC2", "192.0.2.10", 443), route_via("ISP", "10.2.0.0/24", src="B")))],
    constraints=[_nhs_keep, bgp_established("R1", "198.51.100.1")], limitations=NET_LIMITS + ["BGP is modelled with exact-prefix `network` statements, an iBGP full mesh and the main path-selection steps; route reflectors, communities and graceful restart are not."])


# =============================================================================
# 21 / 23. two providers: local preference (outbound) and AS-path prepending (inbound)
# =============================================================================

def _two_isp(s: dict, a_link: tuple[str, str], b_link: tuple[str, str], inet_a: tuple[str, str], inet_b: tuple[str, str]) -> None:
    """R1 (AS 65001) with ISP-A (AS 64500) and ISP-B (AS 64501), both transit toward INET (AS 64999, serves 203.0.113.0/24)."""
    add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": (a_link[0], 30), "Gi0/2": (b_link[0], 30)}, role="Our border router, AS 65001")
    add_router(s, "ISP-A", {"Gi0/0": (a_link[1], 30), "Gi0/1": (inet_a[0], 30)}, locked=True, role="Fibre provider, AS 64500 (read-only)")
    add_router(s, "ISP-B", {"Gi0/0": (b_link[1], 30), "Gi0/1": (inet_b[0], 30)}, locked=True, role="Second provider, AS 64501 (read-only)")
    add_router(s, "INET", {"Gi0/0": (inet_a[1], 30), "Gi0/1": (inet_b[1], 30), "Gi0/2": ("203.0.113.1", 24)}, locked=True, role="Internet, AS 64999 (read-only)")
    add_host(s, "PC1", "10.1.0.10", 24, "10.1.0.1", role="Office PC")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443], role="Internet service")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "ISP-A", "Gi0/0")
    link(s, "R1", "Gi0/2", "ISP-B", "Gi0/0")
    link(s, "ISP-A", "Gi0/1", "INET", "Gi0/0")
    link(s, "ISP-B", "Gi0/1", "INET", "Gi0/1")
    link(s, "INET", "Gi0/2", "WEB", "eth0")
    bgp_setup(s["devices"]["ISP-A"], 64500, [{"ip": a_link[0], "remote_as": 65001}, {"ip": inet_a[1], "remote_as": 64999}])
    bgp_setup(s["devices"]["ISP-B"], 64501, [{"ip": b_link[0], "remote_as": 65001}, {"ip": inet_b[1], "remote_as": 64999}])
    bgp_setup(s["devices"]["INET"], 64999, [{"ip": inet_a[0], "remote_as": 64500}, {"ip": inet_b[0], "remote_as": 64501}], ["203.0.113.0/24"])
    layout(s, PC1=(60, 200), R1=(250, 200), **{"ISP-A": (500, 90), "ISP-B": (500, 320), "INET": (740, 200), "WEB": (940, 200)})


def _best(state, dev, prefix):
    t = Net(state).bgp_table().get(dev, {}).get(ipaddress.IPv4Network(prefix))
    return (t or {}).get("best")


def _lp_setup(s: dict) -> None:
    # ISP-B has the numerically lower address, so with equal attributes it wins the final tie-break
    _two_isp(s, a_link=("198.51.100.6", "198.51.100.5"), b_link=("198.51.100.2", "198.51.100.1"), inet_a=("192.0.2.2", "192.0.2.1"), inet_b=("192.0.2.6", "192.0.2.5"))
    bgp_setup(s["devices"]["R1"], 65001, [{"ip": "198.51.100.5", "remote_as": 64500}, {"ip": "198.51.100.1", "remote_as": 64501}], ["10.1.0.0/24"])
    finish(s, "R1")


def _lp_primary(state):
    b = _best(state, "R1", "203.0.113.0/24")
    if not b:
        return False, "R1 has no valid BGP path to 203.0.113.0/24"
    if b["from"] != "198.51.100.5":
        return False, f"R1's best path to 203.0.113.0/24 is via {b['from']} (ISP-B, the backup); with equal attributes BGP falls back to the lowest neighbour address"
    return True, ""


def _lp_failover(state):
    ok, why = _lp_primary(state)
    if not ok:
        return False, why
    s2 = copy.deepcopy(state)
    s2["devices"]["R1"]["ifaces"]["Gi0/1"]["admin_up"] = False
    nm.converge(s2)
    b = _best(s2, "R1", "203.0.113.0/24")
    if not b or b["from"] != "198.51.100.1":
        return False, "with the ISP-A link down R1 does not fall back to the path via ISP-B"
    return ping_ok("PC1", "203.0.113.10", "PC1 -> web server (ISP-A down)")(s2)


def _lp_keep(state):
    n = Net(state)
    for nb in ("198.51.100.5", "198.51.100.1"):
        s = next((x for x in n.bgp_sessions() if x["dev"] == "R1" and x["neighbor"] == nb), None)
        if not s or s["state"] != "Established":
            return False, f"the BGP session to {nb} must stay up (the backup provider must remain available)"
    got = [p for p in (n.bgp_table().get("R1", {}).get(ipaddress.IPv4Network("203.0.113.0/24"), {}).get("paths", []))]
    if len(got) < 2:
        return False, "R1 must still receive 203.0.113.0/24 from BOTH providers (do not filter the backup out)"
    if no_static_routes(state, "R1")[0] is False:
        return False, "static routes are not the way to steer BGP traffic"
    return True, ""


LABS.register(
    "net-bgp-local-pref-primary", title="The backup provider carries the internet traffic: equal BGP attributes fall back to the lowest neighbour address",
    ticket="R1 learns the internet prefix 203.0.113.0/24 from both providers with the same AS-path length. ISP-A (fibre, 198.51.100.5) is primary and ISP-B (198.51.100.1) is the paid backup, "
           "but `show ip bgp` marks the path via ISP-B as best. Steer outbound traffic to ISP-A with a route-map that raises the local preference of what ISP-A sends. Both sessions must stay up.",
    setup=_lp_setup,
    tasks=[("best", "R1's best path to 203.0.113.0/24 is via ISP-A", "`show ip bgp 203.0.113.0` lists both paths with LocPrf 100. Higher local preference wins before the AS-path length and the neighbour address are looked at.", _lp_primary),
           ("failover", "With the ISP-A link down R1 uses ISP-B and PC1 still reaches the web server", "Local preference only prefers one path: the other must remain available.", _lp_failover),
           ("clean", "Both sessions are Established, both providers' paths are still received, and no static routes steer the traffic", "Apply the route-map inbound on the ISP-A neighbour only (`neighbor 198.51.100.5 route-map PREFER-A in`).",
            all_of(_lp_primary, _lp_failover, _lp_keep))],
    constraints=[_lp_keep], limitations=NET_LIMITS + ["BGP updates are exchanged instantly and policy changes apply without a soft reset."])


def _pre_setup(s: dict) -> None:
    # ISP-A has the lower address on R1's side (so R1 sends via A), INET sees ISP-B at the lower address (so INET returns via B)
    _two_isp(s, a_link=("198.51.100.2", "198.51.100.1"), b_link=("198.51.100.6", "198.51.100.5"), inet_a=("192.0.2.6", "192.0.2.5"), inet_b=("192.0.2.2", "192.0.2.1"))
    bgp_setup(s["devices"]["R1"], 65001, [{"ip": "198.51.100.1", "remote_as": 64500}, {"ip": "198.51.100.5", "remote_as": 64501}], ["10.1.0.0/24"])
    finish(s, "R1")


def _pre_inbound(state):
    b = _best(state, "INET", "10.1.0.0/24")
    if not b:
        return False, "INET has no path to our prefix 10.1.0.0/24"
    if b["peer"] != "ISP-A":
        return False, f"INET's best path to 10.1.0.0/24 is via {b['peer']} (AS path {' '.join(str(x) for x in b['as_path'])}): inbound traffic uses the backup provider"
    return True, ""


def _pre_return(state):
    r = Net(state).ping("PC1", "203.0.113.10")
    if not r["ok"]:
        return False, f"PC1 -> web server: {r['reason'] or r['kind']}"
    back = [r["fwd"]["dst_dev"]] + [h["dev"] for h in r["rev"]["hops"]]
    if "ISP-A" not in back or "ISP-B" in back:
        return False, f"the return path from the web server is {' > '.join(back)}: it must come back through ISP-A"
    return True, ""


def _pre_failover(state):
    ok, why = _pre_inbound(state)
    if not ok:
        return False, why
    s2 = copy.deepcopy(state)
    s2["devices"]["R1"]["ifaces"]["Gi0/1"]["admin_up"] = False
    nm.converge(s2)
    return ping_ok("PC1", "203.0.113.10", "PC1 -> web server (ISP-A down)")(s2)


def _pre_keep(state):
    for nb in ("198.51.100.1", "198.51.100.5"):
        s = next((x for x in Net(state).bgp_sessions() if x["dev"] == "R1" and x["neighbor"] == nb), None)
        if not s or s["state"] != "Established":
            return False, f"the session to {nb} must stay up"
    if no_static_routes(state, "R1")[0] is False:
        return False, "no static routes: steer with BGP attributes"
    for nb in state["devices"]["R1"]["bgp"]["neighbors"]:
        if nb["ip"] == "198.51.100.1" and (nb.get("route_map_out") or nb.get("prefix_list_out")):
            return False, "the policy belongs on the backup provider's session (198.51.100.5): ISP-A is the primary path and stays untouched"
    return True, ""


LABS.register(
    "net-bgp-prepend-inbound", title="Internet traffic to us arrives over the backup link: AS-path prepending on the backup provider",
    ticket="The internet reaches our prefix 10.1.0.0/24 over both providers; INET's tie-break picks ISP-B (the paid backup) because of its lower neighbour address. "
           "We cannot change INET's configuration, but we control what we advertise: make the path through ISP-B look longer so INET prefers ISP-A, and keep ISP-B usable as backup.",
    setup=_pre_setup,
    tasks=[("inbound", "INET's best path to 10.1.0.0/24 is through ISP-A", "`show ip bgp neighbors <ISP-B> advertised-routes` on R1 shows what you tell ISP-B. A longer AS path loses the AS-path-length comparison.", _pre_inbound),
           ("return", "Traffic from the web server back to PC1 returns through ISP-A", "Test the return direction: the return path is what INET chose, not what R1 chose.", all_of(_pre_inbound, _pre_return)),
           ("backup", "With the ISP-A link down PC1 still reaches the web server over ISP-B", "A prepended path is still a valid path: it wins when the shorter one disappears.", all_of(_pre_inbound, _pre_return, _pre_failover))],
    constraints=[_pre_keep], limitations=NET_LIMITS + ["Only the AS-path-length and neighbour-address steps matter here; MED, communities and provider-side policy are not modelled."])


# =============================================================================
# 22. BGP inbound prefix filter (customer leaks a prefix that hijacks internal space)
# =============================================================================

def _setup_leak(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("10.255.0.1", 30), "Gi0/2": ("172.31.0.1", 30)}, role="Provider edge, AS 65001")
    add_router(s, "R2", {"Gi0/0": ("10.255.0.2", 30), "Gi0/1": ("10.20.0.1", 24)}, role="Internal router")
    add_router(s, "CUST", {"Gi0/0": ("172.31.0.2", 30), "Gi0/1": ("203.0.113.1", 24), "Lo1": ("10.20.0.1", 24)}, locked=True, role="Customer router AS 65010 (read-only)")
    add_host(s, "MON", "10.1.0.10", 24, "10.1.0.1", role="Monitoring host")
    add_host(s, "SRV", "10.20.0.10", 24, "10.20.0.1", kind="server", services=[443], role="Internal application server")
    add_host(s, "CPC", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443], role="Customer PC")
    link(s, "MON", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R1", "Gi0/2", "CUST", "Gi0/0")
    link(s, "R2", "Gi0/1", "SRV", "eth0")
    link(s, "CUST", "Gi0/1", "CPC", "eth0")
    from .netlab_labs import ospf_setup
    ospf_setup(s["devices"]["R1"], [("10.1.0.0/24", "0"), ("10.255.0.0/30", "0")], passive=["Gi0/0"])
    ospf_setup(s["devices"]["R2"], [("10.255.0.0/30", "0"), ("10.20.0.0/24", "0")], passive=["Gi0/1"])
    static_route(s["devices"]["CUST"], "0.0.0.0/0", via="172.31.0.1")
    bgp_setup(s["devices"]["R1"], 65001, [{"ip": "172.31.0.2", "remote_as": 65010}])
    bgp_setup(s["devices"]["CUST"], 65010, [{"ip": "172.31.0.1", "remote_as": 65001}], ["203.0.113.0/24", "10.20.0.0/24"])
    layout(s, MON=(60, 200), R1=(260, 200), R2=(480, 90), SRV=(700, 90), CUST=(480, 320), CPC=(700, 320))
    finish(s, "R1")


def _leak_gone(state):
    n = Net(state)
    r = n.lookup("R1", "10.20.0.10")
    if r is None or r["src"] == "B":
        return False, "R1 routes 10.20.0.0/24 toward the customer (BGP, AD 20) instead of the internal OSPF route (AD 110): the customer's leaked announcement hijacks internal space"
    return True, ""


def _leak_customer_ok(state):
    n = Net(state)
    if not any(str(x["prefix"]) == "203.0.113.0/24" and x["src"] == "B" for x in n.rib("R1")):
        return False, "R1 no longer learns the customer's own prefix 203.0.113.0/24: the filter must permit it"
    if any(x["src"] == "B" and x["prefix"] != ipaddress.IPv4Network("203.0.113.0/24") for x in n.rib("R1")):
        return False, "R1 still accepts BGP prefixes from the customer other than 203.0.113.0/24"
    return True, ""


LABS.register(
    "net-bgp-prefix-list-filter", title="A customer announcement hijacks our internal server: no inbound prefix filter on the customer session",
    ticket="Monitoring cannot reach the internal application server 10.20.0.10 since a customer was connected. The customer (AS 65010, read-only for you) announces its own 203.0.113.0/24 "
           "and, by mistake, also 10.20.0.0/24 (its lab uses the same private range). eBGP beats OSPF on administrative distance, so R1 sends 10.20.0.0/24 to the customer. "
           "Accept only the customer's own prefix on that session.",
    setup=_setup_leak,
    tasks=[("hijack", "R1 reaches 10.20.0.0/24 through OSPF again (no BGP route for it)", "`show ip route 10.20.0.10` on R1: 'B' beats 'O'. What is the customer allowed to announce?", _leak_gone),
           ("mon", "MON reaches the internal server 10.20.0.10", "After the filter, the OSPF route is the best one again.", all_of(_leak_gone, ping_ok("MON", "10.20.0.10", "MON -> SRV"))),
           ("customer", "The customer's own prefix is still accepted and MON reaches the customer PC; nothing else is accepted from the customer",
            "Permit exactly 203.0.113.0/24: `ip prefix-list CUST-IN seq 5 permit 203.0.113.0/24`, then `neighbor 172.31.0.2 prefix-list CUST-IN in`. A deny-all filter would also drop the customer's own network.",
            all_of(_leak_gone, _leak_customer_ok, ping_ok("MON", "203.0.113.10", "MON -> customer PC"), bgp_established("R1", "172.31.0.2")))],
    constraints=[bgp_established("R1", "172.31.0.2")], limitations=NET_LIMITS)


# =============================================================================
# 24. static NAT publishing
# =============================================================================

def _setup_snat(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("198.51.100.2", 29, {"nat": "outside"}), "Gi0/1": ("10.0.0.1", 24, {"nat": "inside"})}, role="Edge firewall/NAT")
    add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 29), "Gi0/1": ("203.0.113.1", 24)}, locked=True, role="Provider (read-only)")
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3"])
    add_host(s, "WEBSRV", "10.0.0.80", 24, "10.0.0.1", kind="server", services=[443, 22], role="DMZ web server (to be published)")
    add_host(s, "PC", "10.0.0.20", 24, "10.0.0.1", role="Office PC")
    add_host(s, "CLIENT", "203.0.113.50", 24, "203.0.113.1", role="Customer on the internet")
    link(s, "R1", "Gi0/0", "ISP", "Gi0/0")
    link(s, "ISP", "Gi0/1", "CLIENT", "eth0")
    link(s, "R1", "Gi0/1", "SW1", "Gi0/1")
    link(s, "WEBSRV", "eth0", "SW1", "Gi0/2")
    link(s, "PC", "eth0", "SW1", "Gi0/3")
    static_route(r1, "0.0.0.0/0", via="198.51.100.1")
    set_acl(r1, "1", [acl_entry("permit", "ip", "10.0.0.0/24", "any")])
    r1["nat"] = {"pat": [{"acl": "1", "out_if": "Gi0/0", "overload": True}], "static": [{"local": "10.0.0.80", "global": "198.51.100.5"}]}
    set_acl(r1, "OUTSIDE-IN", [acl_entry("permit", "tcp", "any", "10.0.0.80/32", 443), acl_entry("permit", "tcp", "any", "any", established=True),
                              acl_entry("permit", "icmp", "any", "any", icmp_type="echo-reply")])
    r1["ifaces"]["Gi0/0"]["acl_in"] = "OUTSIDE-IN"
    layout(s, CLIENT=(80, 200), ISP=(300, 200), R1=(520, 200), SW1=(730, 200), WEBSRV=(930, 90), PC=(930, 320))
    finish(s, "R1")


def _snat_ok(state):
    r = Net(state).tcp("CLIENT", "198.51.100.4", 443)
    return r["ok"], f"CLIENT -> 198.51.100.4:443: {r['reason'] or r['kind']}"


def _snat_out(state):
    return all_of(ping_ok("PC", "203.0.113.50", "PC -> internet host (PAT)"), ping_ok("WEBSRV", "203.0.113.50", "WEBSRV -> internet host"))(state)


def _snat_only(state):
    n = Net(state)
    r22 = n.tcp("CLIENT", "198.51.100.4", 22)
    if r22["ok"]:
        return False, "CLIENT reaches the published server on tcp/22: only tcp/443 may be exposed"
    st = state["devices"]["R1"]["nat"].get("static", [])
    if len(st) != 1 or st[0]["local"] != "10.0.0.80":
        return False, "exactly one static mapping (the web server) is allowed: other inside hosts must stay unpublished"
    for e in state["devices"]["R1"]["acls"].get("OUTSIDE-IN", []):
        if e["action"] == "permit" and e["proto"] == "ip":
            return False, "OUTSIDE-IN contains a permit ip entry: that exposes everything"
    return True, ""


LABS.register(
    "net-nat-static-publish", title="The published web server is unreachable from the internet: wrong inside-global address and an ACL that matches the private address",
    ticket="The customer-facing web server (10.0.0.80) must be reachable from the internet at 198.51.100.4 on tcp/443 only. A static NAT entry exists and the inbound ACL on the outside interface "
           "was written the day before, yet customers time out. Inside users must keep browsing out (PAT) and no other inside host may become reachable.",
    setup=_setup_snat,
    tasks=[("static", "CLIENT reaches 198.51.100.4 on tcp/443", "`show running-config | include nat`: compare the inside-global address with the address customers use. Then check the inbound ACL: it is evaluated BEFORE NAT, so it must match the public address.", _snat_ok),
           ("out", "Inside hosts still reach the internet (PAT)", "Do not disturb the existing overload rule or interface roles.", all_of(_snat_ok, _snat_out)),
           ("only", "Only tcp/443 to the web server is exposed (not ssh, not other hosts, no `permit ip`)", "Keep OUTSIDE-IN specific: tcp 443 to host 198.51.100.4, return traffic and echo replies.", all_of(_snat_ok, _snat_out, _snat_only))],
    constraints=[_snat_only], limitations=NET_LIMITS + ["Static NAT is one-to-one or a single port forward; dynamic pools, NAT64 and hairpin NAT are not modelled."])


# =============================================================================
# 25. NAT interface roles swapped, ACL too wide
# =============================================================================

def _setup_roles(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("192.168.10.1", 24, {"nat": "outside"}), "Gi0/1": ("192.168.20.1", 24, {"nat": "outside"}), "Gi0/2": ("198.51.100.2", 30, {"nat": "inside"})}, role="Branch router")
    add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("203.0.113.1", 24)}, locked=True, role="Provider (read-only, no route to private space)")
    add_host(s, "STAFF", "192.168.10.50", 24, "192.168.10.1", role="Staff laptop")
    add_host(s, "GUEST", "192.168.20.50", 24, "192.168.20.1", role="Guest laptop (no internet by policy)")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443], role="Internet service")
    link(s, "STAFF", "eth0", "R1", "Gi0/0")
    link(s, "GUEST", "eth0", "R1", "Gi0/1")
    link(s, "R1", "Gi0/2", "ISP", "Gi0/0")
    link(s, "ISP", "Gi0/1", "WEB", "eth0")
    static_route(r1, "0.0.0.0/0", via="198.51.100.1")
    set_acl(r1, "1", [acl_entry("permit", "ip", "192.168.0.0/16", "any")])
    r1["nat"] = {"pat": [{"acl": "1", "out_if": "Gi0/2", "overload": True}]}
    layout(s, STAFF=(80, 110), GUEST=(80, 300), R1=(330, 200), ISP=(560, 200), WEB=(780, 200))
    finish(s, "R1")


def _roles_ok(state):
    r = state["devices"]["R1"]["ifaces"]
    if r["Gi0/2"]["nat"] != "outside" or r["Gi0/0"]["nat"] != "inside":
        return False, "NAT roles are wrong: the LAN interfaces are `ip nat inside`, the uplink Gi0/2 is `ip nat outside` (they are the other way round)"
    return True, ""


def _roles_acl(state):
    from .netlab_labs import shadowed  # noqa: F401
    guest = Net(state).acl_eval("R1", "1", {"proto": "ip", "src": "192.168.20.50", "dst": "203.0.113.10"})
    staff = Net(state).acl_eval("R1", "1", {"proto": "ip", "src": "192.168.10.50", "dst": "203.0.113.10"})
    if guest[0]:
        return False, "access-list 1 still matches the guest network 192.168.20.0/24: guests must not be translated"
    if not staff[0]:
        return False, "access-list 1 does not match the staff network 192.168.10.0/24"
    return True, ""


LABS.register(
    "net-nat-roles-swapped", title="Staff have no internet and guests would: swapped NAT inside/outside roles and an ACL that is too wide",
    ticket="Nobody on the branch can reach the internet; the PAT rule looks right. Policy: only the staff network (192.168.10.0/24) is translated and allowed out; the guest network "
           "(192.168.20.0/24) must stay unable to reach the internet. The provider has no route to private addresses and the guest laptop must not be given one.",
    setup=_setup_roles,
    tasks=[("roles", "NAT roles are right: LAN interfaces inside, the uplink outside", "`show ip nat statistics` lists inside and outside interfaces: read it as the router does.", _roles_ok),
           ("staff", "STAFF reaches the internet web server", "A PAT rule needs an inside source, an outside egress and an ACL that matches the sender.", all_of(_roles_ok, ping_ok("STAFF", "203.0.113.10", "STAFF -> web server"))),
           ("guest", "GUEST cannot reach the internet and access-list 1 matches only the staff network", "Narrow the ACL used by the NAT rule, not the NAT roles: translation is what gives a private address internet access.",
            all_of(_roles_ok, ping_ok("STAFF", "203.0.113.10", "STAFF -> web server"), _roles_acl, not_reachable("GUEST", "203.0.113.10", "the guest laptop")))],
    constraints=[_roles_acl], limitations=NET_LIMITS)


# =============================================================================
# 26. ACL applied in the wrong direction
# =============================================================================

def _setup_dir(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("10.1.1.1", 24), "Gi0/1": ("10.1.2.1", 24), "Gi0/2": ("10.1.3.1", 24)}, role="Distribution router")
    add_host(s, "STAFF", "10.1.1.10", 24, "10.1.1.1", role="Staff PC")
    add_host(s, "GUEST", "10.1.2.10", 24, "10.1.2.1", role="Guest laptop")
    add_host(s, "FILES", "10.1.3.10", 24, "10.1.3.1", kind="server", services=[445, 443], role="File server (445) and guest portal (443)")
    link(s, "STAFF", "eth0", "R1", "Gi0/0")
    link(s, "GUEST", "eth0", "R1", "Gi0/1")
    link(s, "FILES", "eth0", "R1", "Gi0/2")
    set_acl(r1, "GUEST-FILTER", [acl_entry("deny", "tcp", "10.1.2.0/24", "10.1.3.10/32", 445), acl_entry("permit", "ip", "any", "any")])
    r1["ifaces"]["Gi0/1"]["acl_out"] = "GUEST-FILTER"
    layout(s, STAFF=(80, 90), GUEST=(80, 200), FILES=(80, 310), R1=(360, 200))
    finish(s, "R1")


def _dir_block(state):
    r = Net(state).tcp("GUEST", "10.1.3.10", 445)
    if r["ok"]:
        return False, "GUEST still opens tcp/445 on the file server: the ACL is applied where it never sees guest traffic"
    return True, ""


def _dir_portal(state):
    return all_of(tcp_ok("GUEST", "10.1.3.10", 443, label="GUEST -> portal (443)"), tcp_ok("STAFF", "10.1.3.10", 445, label="STAFF -> file shares (445)"))(state)


def _dir_hygiene(state):
    r1 = state["devices"]["R1"]["ifaces"]
    if r1["Gi0/0"]["acl_in"] or r1["Gi0/0"]["acl_out"]:
        return False, "an ACL was applied on the staff interface Gi0/0: staff traffic is not the target"
    if not any(r1[p]["acl_in"] == "GUEST-FILTER" or r1[p]["acl_out"] == "GUEST-FILTER" for p in ("Gi0/1", "Gi0/2")):
        return False, "GUEST-FILTER is not applied anywhere that sees guest-to-server traffic"
    return True, ""


LABS.register(
    "net-acl-wrong-direction", title="The guest ACL does nothing: applied outbound on the guest interface",
    ticket="Guests can still open the file shares (tcp/445) although the GUEST-FILTER ACL denies it. The guest portal on the same server (tcp/443) and staff access to the shares must keep working. "
           "Find where the ACL is applied and which way traffic actually flows through that interface.",
    setup=_setup_dir,
    tasks=[("blocked", "GUEST cannot open tcp/445 on the file server", "An `out` ACL on Gi0/1 filters traffic LEAVING toward the guests. Guest traffic ENTERS the router on Gi0/1: that is `in`.", _dir_block),
           ("works", "GUEST still reaches the portal (443) and STAFF still reaches the shares (445)", "Moving the ACL must not break the permitted traffic: the last entry permits everything else.", all_of(_dir_block, _dir_portal)),
           ("clean", "The ACL is on a sensible interface/direction and the staff interface carries no ACL", "Either `ip access-group GUEST-FILTER in` on Gi0/1 or `out` on the server-facing Gi0/2 is correct; Gi0/0 is untouched.", all_of(_dir_block, _dir_portal, _dir_hygiene))],
    constraints=[_dir_hygiene], limitations=NET_LIMITS)


# =============================================================================
# 27. ACL wildcard mask + missing https line
# =============================================================================

def _setup_wild(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("10.99.0.1", 24), "Gi0/1": ("10.20.0.1", 24), "Gi0/2": ("10.50.0.1", 24)}, role="Management-zone firewall router")
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3"])
    add_host(s, "MGMT1", "10.99.0.10", 24, "10.99.0.1", role="Admin workstation 1")
    add_host(s, "MGMT2", "10.99.0.11", 24, "10.99.0.1", role="Admin workstation 2")
    add_host(s, "USER", "10.20.0.10", 24, "10.20.0.1", role="Ordinary user PC")
    add_host(s, "MON", "10.50.0.10", 24, "10.50.0.1", kind="server", services=[22, 443], role="Monitoring server (ssh + https console)")
    link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
    link(s, "MGMT1", "eth0", "SW1", "Gi0/2")
    link(s, "MGMT2", "eth0", "SW1", "Gi0/3")
    link(s, "USER", "eth0", "R1", "Gi0/1")
    link(s, "MON", "eth0", "R1", "Gi0/2")
    set_acl(r1, "MGMT-ONLY", [acl_entry("permit", "tcp", "10.99.0.0/32", "any", 22)])
    r1["ifaces"]["Gi0/2"]["acl_out"] = "MGMT-ONLY"
    layout(s, MGMT1=(70, 90), MGMT2=(70, 200), SW1=(220, 145), USER=(150, 330), R1=(430, 200), MON=(680, 200))
    finish(s, "R1")


def _wild_ssh(state):
    return tcp_ok("MGMT1", "10.50.0.10", 22, label="MGMT1 -> monitoring ssh")(state)


def _wild_https(state):
    return all_of(tcp_ok("MGMT2", "10.50.0.10", 443, label="MGMT2 -> monitoring https"), tcp_ok("MGMT2", "10.50.0.10", 22, label="MGMT2 -> monitoring ssh"))(state)


def _wild_deny(state):
    n = Net(state)
    for port in (22, 443):
        if n.tcp("USER", "10.50.0.10", port)["ok"]:
            return False, f"USER reaches the monitoring server on tcp/{port}: only the admin subnet 10.99.0.0/24 may"
    for e in state["devices"]["R1"]["acls"].get("MGMT-ONLY", []):
        if e["action"] == "permit" and e["src"] == "any":
            return False, "MGMT-ONLY permits any source: that lets everybody in"
    return True, ""


LABS.register(
    "net-acl-wildcard-mask", title="Admins cannot reach monitoring at all: /32 wildcard on the admin subnet and no https entry",
    ticket="The monitoring server (10.50.0.10) must accept ssh and the https console from the admin subnet 10.99.0.0/24 only. After the ACL change nobody can use it. "
           "Nobody on the admin subnet can ssh in, and nobody can open the https console. Ordinary users (10.20.0.0/24) must stay blocked.",
    setup=_setup_wild,
    tasks=[("ssh", "MGMT1 and MGMT2 can ssh to the monitoring server", "A wildcard mask of 0.0.0.0 matches exactly one address. For a /24 the wildcard is 0.0.0.255. `show access-lists MGMT-ONLY`.", all_of(_wild_ssh, tcp_ok("MGMT2", "10.50.0.10", 22, label="MGMT2 -> ssh"))),
           ("https", "MGMT2 opens the https console (tcp/443) as well as ssh", "Add an entry for tcp 443. ACLs end in an implicit deny: whatever is not listed is dropped.", all_of(_wild_ssh, _wild_https)),
           ("closed", "USER cannot reach ssh or https, and no entry permits any source", "Keep the source restricted to 10.99.0.0 0.0.0.255.", all_of(_wild_ssh, _wild_https, _wild_deny))],
    constraints=[_wild_deny], limitations=NET_LIMITS)


# =============================================================================
# 28. ACL blocks return traffic
# =============================================================================

def _setup_est(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("198.51.100.2", 30, {"nat": "outside"}), "Gi0/1": ("10.0.0.1", 24, {"nat": "inside"})}, role="Branch router with PAT")
    add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("203.0.113.1", 24)}, locked=True, role="Provider (read-only)")
    add_host(s, "PC1", "10.0.0.10", 24, "10.0.0.1", role="Branch PC")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443, 80], role="Internet web server")
    link(s, "PC1", "eth0", "R1", "Gi0/1")
    link(s, "R1", "Gi0/0", "ISP", "Gi0/0")
    link(s, "ISP", "Gi0/1", "WEB", "eth0")
    static_route(r1, "0.0.0.0/0", via="198.51.100.1")
    set_acl(r1, "1", [acl_entry("permit", "ip", "10.0.0.0/24", "any")])
    r1["nat"] = {"pat": [{"acl": "1", "out_if": "Gi0/0", "overload": True}]}
    set_acl(r1, "OUTSIDE-IN", [acl_entry("deny", "ip", "any", "any")])
    r1["ifaces"]["Gi0/0"]["acl_in"] = "OUTSIDE-IN"
    layout(s, PC1=(90, 200), R1=(330, 200), ISP=(570, 200), WEB=(790, 200))
    finish(s, "R1")


def _est_hygiene(state):
    for e in state["devices"]["R1"]["acls"].get("OUTSIDE-IN", []):
        if e["action"] != "permit":
            continue
        ok = (e["proto"] == "tcp" and (e.get("established") or e.get("sport") is not None)) or (e["proto"] == "icmp" and e["icmp_type"] in ("echo-reply", "unreachable", "time-exceeded"))
        if not ok:
            return False, f"OUTSIDE-IN entry {e['seq']} (permit {e['proto']}) lets unsolicited traffic in: only return traffic (established tcp, echo-reply) may be permitted"
    if state["devices"]["R1"]["ifaces"]["Gi0/0"]["acl_in"] != "OUTSIDE-IN":
        return False, "OUTSIDE-IN must stay applied inbound on the uplink"
    return True, ""


LABS.register(
    "net-acl-established-return", title="Nobody can browse since the uplink ACL went in: return traffic is blocked by the inbound deny-all",
    ticket="Security applied a deny-all inbound ACL (OUTSIDE-IN) on the uplink. Since then the branch PC cannot fetch anything from the internet and ping gets no replies; the PAT rule is fine. "
           "Replies to connections the branch started must come back, but nothing may be allowed to start a connection from outside.",
    setup=_setup_est,
    tasks=[("tcp", "PC1 opens tcp/443 on the internet web server", "The inbound ACL sees the replies (SYN-ACK and data) arriving. A reply to a connection you opened is `established`.", tcp_ok("PC1", "203.0.113.10", 443)),
           ("icmp", "PC1's ping to the web server gets replies", "ICMP has no connection state: allow the reply type: `permit icmp any any echo-reply`.", all_of(tcp_ok("PC1", "203.0.113.10", 443), ping_ok("PC1", "203.0.113.10", "PC1 -> web server"))),
           ("hygiene", "OUTSIDE-IN still permits only return traffic (no `permit ip`, no open ports)", "Do not replace the ACL with a permit-all: only `established` tcp and ICMP replies.",
            all_of(tcp_ok("PC1", "203.0.113.10", 443), ping_ok("PC1", "203.0.113.10", "PC1 -> web server"), _est_hygiene))],
    constraints=[_est_hygiene], limitations=NET_LIMITS + ["`established` means 'not a SYN' as on a stateless router ACL; a stateful firewall tracks real sessions."])
