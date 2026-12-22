"""Graded networking labs, family B: ACL order, PAT, DHCP/DNS from the client, MTU black hole, duplex mismatch, asymmetric routing."""

from __future__ import annotations

import copy

from . import netlab_model as nm
from .netlab_labs import (LABS, NET_LIMITS, Net, all_of, baseline_same, finish, ifc, layout, not_reachable, path_avoids, path_uses, ping_ok, shadowed,
                          tcp_ok)
from .netlab_model import acl_entry, add_host, add_router, add_switch, link, set_acl, static_route


# =============================================================================
# 8. ACL order
# =============================================================================

def _setup_acl(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("10.1.10.1", 24), "Gi0/1": ("10.1.30.1", 24), "Gi0/2": ("10.1.0.1", 24), "Gi0/3": ("10.200.0.1", 24)})
    add_switch(s, "SW-SRV", ["Gi0/1", "Gi0/2", "Gi0/3"])
    add_host(s, "PORTAL", "10.1.10.20", 24, "10.1.10.1", kind="server", services=[443], role="Guest portal (https)")
    add_host(s, "FILESRV", "10.1.10.50", 24, "10.1.10.1", kind="server", services=[445], role="Internal file server")
    add_host(s, "GUEST1", "10.1.30.10", 24, "10.1.30.1", role="Guest laptop")
    add_host(s, "STAFF1", "10.1.0.10", 24, "10.1.0.1", role="Staff PC")
    add_host(s, "WEBEXT", "10.200.0.10", 24, "10.200.0.1", kind="server", services=[80, 443], role="Internet-side web server")
    link(s, "R1", "Gi0/0", "SW-SRV", "Gi0/1")
    link(s, "PORTAL", "eth0", "SW-SRV", "Gi0/2")
    link(s, "FILESRV", "eth0", "SW-SRV", "Gi0/3")
    link(s, "R1", "Gi0/1", "GUEST1", "eth0")
    link(s, "R1", "Gi0/2", "STAFF1", "eth0")
    link(s, "R1", "Gi0/3", "WEBEXT", "eth0")
    set_acl(r1, "GUEST-IN", [acl_entry("deny", "ip", "10.1.30.0/24", "10.1.0.0/16", seq=10),
                             acl_entry("permit", "tcp", "10.1.30.0/24", "10.1.10.20/32", dport=80, seq=20),
                             acl_entry("permit", "ip", "10.1.30.0/24", "any", seq=30)])
    r1["ifaces"]["Gi0/1"]["acl_in"] = "GUEST-IN"
    layout(s, GUEST1=(90, 90), STAFF1=(90, 230), WEBEXT=(90, 370), R1=(380, 230), **{"SW-SRV": (640, 230)}, PORTAL=(860, 130), FILESRV=(860, 330))
    finish(s, "R1")


def _acl_t1(state):
    return tcp_ok("GUEST1", "10.1.10.20", 443, label="GUEST1 -> portal:443")(state)


def _acl_shadow(state):
    sh = shadowed(state, "R1", "GUEST-IN")
    if sh:
        later, earlier = sh[0]
        return False, f"GUEST-IN entry {later} can never match: entry {earlier} (an opposite action) already covers everything it would match"
    return True, ""


def _acl_policy(state):
    ok, why = _acl_t1(state)
    if not ok:
        return False, why
    for p in (not_reachable("GUEST1", "10.1.10.50", "the file server", 445), not_reachable("GUEST1", "10.1.0.10", "a staff PC")):
        ok, why = p(state)
        if not ok:
            return False, why
    return ping_ok("GUEST1", "10.200.0.10", "GUEST1 -> internet-side web server")(state)


def _acl_keep(state):
    i = state["devices"]["R1"]["ifaces"]["Gi0/1"]
    if i["acl_in"] != "GUEST-IN":
        return False, "the guest ACL is no longer applied inbound on the guest interface (Gi0/1)"
    for e in state["devices"]["R1"]["acls"].get("GUEST-IN", []):
        if e["action"] == "permit" and e["proto"] == "ip" and e["src"] == "any" and e["dst"] == "any":
            return False, "GUEST-IN contains 'permit ip any any': the isolation policy is gone"
    for p in (ping_ok("STAFF1", "10.1.10.20", "STAFF1 -> portal"), tcp_ok("STAFF1", "10.1.10.50", 445, label="STAFF1 -> file server:445")):
        ok, why = p(state)
        if not ok:
            return False, why
    return True, ""


LABS.register(
    "net-acl-order-guest-portal", title="Guests cannot open the portal: an ACL deny sits in front of the permit",
    ticket="Guest Wi-Fi users (10.1.30.0/24) cannot open the guest portal on 10.1.10.20 (https). Policy: guests may reach the portal and the internet-side web server "
           "but nothing else inside 10.1.0.0/16 (staff PCs, file server). The ACL GUEST-IN was edited last week. Make the portal work without opening anything else.",
    setup=_setup_acl,
    tasks=[("portal", "GUEST1 opens https (tcp/443) on the portal 10.1.10.20", "Read `show access-lists GUEST-IN` top to bottom: the first match wins.", _acl_t1),
           ("shadow", "No permit entry in GUEST-IN is hidden behind an earlier deny", "An entry that can never match is a bug even if its intent is right: compare entries 10 and 20 (and the port in 20).", _acl_shadow),
           ("policy", "Guests reach the portal and the web server, but still not the file server or staff PCs", "Test both what must work and what must stay blocked.", _acl_policy)],
    constraints=[_acl_keep], limitations=NET_LIMITS)


# =============================================================================
# 9. PAT
# =============================================================================

def _setup_nat(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("192.168.10.1", 24), "Gi0/1": ("192.168.20.1", 24), "Gi0/2": ("203.0.113.2", 30)})
    add_router(s, "ISP", {"Gi0/0": ("203.0.113.1", 30), "Gi0/1": ("8.8.8.1", 24)}, locked=True, role="Provider (read-only): public addresses only")
    add_host(s, "PC1", "192.168.10.10", 24, "192.168.10.1", role="Staff PC")
    add_host(s, "GPC", "192.168.20.10", 24, "192.168.20.1", role="Guest PC (internet-blocked this quarter by policy)")
    add_host(s, "INET", "8.8.8.8", 24, "8.8.8.1", kind="server", locked=True, services=[443, 80], role="Internet host")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "GPC", "eth0", "R1", "Gi0/1")
    link(s, "R1", "Gi0/2", "ISP", "Gi0/0")
    link(s, "ISP", "Gi0/1", "INET", "eth0")
    static_route(r1, "0.0.0.0/0", "203.0.113.1")
    r1["ifaces"]["Gi0/0"]["nat"] = "outside"
    r1["ifaces"]["Gi0/2"]["nat"] = "inside"
    set_acl(r1, "1", [acl_entry("permit", "ip", "192.168.1.0/24", "any", seq=10)])
    r1["nat"] = {"pat": [{"acl": "1", "out_if": "Gi0/2", "overload": False}]}
    layout(s, PC1=(90, 120), GPC=(90, 300), R1=(350, 210), ISP=(600, 210), INET=(830, 210))
    finish(s, "R1")


def _nat_roles(state):
    r = state["devices"]["R1"]["ifaces"]
    if r["Gi0/0"]["nat"] != "inside":
        return False, f"Gi0/0 faces the staff LAN but is marked 'ip nat {r['Gi0/0']['nat'] or 'none'}': inside means the private side"
    if r["Gi0/2"]["nat"] != "outside":
        return False, f"Gi0/2 faces the ISP but is marked 'ip nat {r['Gi0/2']['nat'] or 'none'}': outside means the public side"
    return True, ""


def _nat_rule(state):
    ok, why = _nat_roles(state)
    if not ok:
        return False, "interface roles first: " + why
    n = Net(state)
    rules = state["devices"]["R1"].get("nat", {}).get("pat", [])
    if not rules or not any(r["overload"] for r in rules):
        return False, "the NAT statement lacks 'overload': only one inside host could be translated at a time"
    xl = n.nat_translate("R1", "Gi0/0", "Gi0/2", {"proto": "icmp", "src": "192.168.10.10", "dst": "8.8.8.8", "dport": None, "sport": None, "icmp_type": "echo", "syn": False})
    if xl != "203.0.113.2":
        return False, "the NAT access list does not match the staff LAN 192.168.10.0/24, so staff packets leave untranslated"
    return True, ""


def _nat_e2e(state):
    ok, why = _nat_rule(state)
    if not ok:
        return False, why
    return all_of(ping_ok("PC1", "8.8.8.8", "PC1 -> 8.8.8.8"), tcp_ok("PC1", "8.8.8.8", 443, bulk=True, label="PC1 -> 8.8.8.8:443"))(state)


def _nat_keep(state):
    r = Net(state).nat_translate("R1", "Gi0/0", "Gi0/2", {"proto": "icmp", "src": "192.168.20.10", "dst": "8.8.8.8", "dport": None, "sport": None, "icmp_type": "echo", "syn": False})
    n = Net(state)
    ok, _ = n.acl_eval("R1", "1", {"proto": "ip", "src": "192.168.20.10", "dst": "8.8.8.8", "dport": None, "sport": None, "icmp_type": None, "syn": False}) if "1" in state["devices"]["R1"]["acls"] else (False, "")
    if ok:
        return False, "the NAT access list also matches the guest subnet 192.168.20.0/24: guests must stay off the internet"
    if state["devices"]["R1"]["ifaces"]["Gi0/1"]["nat"] == "inside":
        return False, "the guest interface was marked 'ip nat inside'"
    return not_reachable("GPC", "8.8.8.8", "the internet for the guest PC")(state)


LABS.register(
    "net-nat-pat-missing", title="Staff have no internet: NAT roles swapped, wrong access list, no overload",
    ticket="Staff PCs on 192.168.10.0/24 cannot reach the internet host 8.8.8.8 although the router has a default route and the ISP link is up. The router is meant to "
           "PAT the staff LAN behind its 203.0.113.2 address. Guests (192.168.20.0/24) have no internet access this quarter and that must not change.",
    setup=_setup_nat,
    tasks=[("roles", "Gi0/0 is the NAT inside interface and Gi0/2 the outside one", "NAT only translates traffic that enters an inside interface and leaves an outside one.", _nat_roles),
           ("rule", "The PAT statement uses overload and its ACL matches exactly the staff LAN", "`show access-lists` and `show ip nat statistics`: which source does the ACL really match?", _nat_rule),
           ("e2e", "PC1 reaches 8.8.8.8 (ping and tcp/443) through the translation", "The ISP only knows the public address 203.0.113.2.", _nat_e2e)],
    constraints=[_nat_keep], limitations=NET_LIMITS + ["PAT is modelled per source address (no port tables); static NAT, pools and NAT64 are not modelled."])


# =============================================================================
# 10. DHCP and DNS from the client
# =============================================================================

def _setup_dhcp(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.10.10.1", 24), "Gi0/1": ("10.99.0.1", 24)})
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3"])
    add_switch(s, "SW-SRV", ["Gi0/1", "Gi0/2", "Gi0/3"])
    infra = add_host(s, "INFRA", "10.99.0.5", 24, "10.99.0.1", kind="server", services=["dns", 67], role="DHCP + DNS server")
    infra["dhcp_pools"] = [{"network": "10.10.10.0/24", "range": ["10.10.10.100", "10.10.10.150"], "gw": "10.10.10.1", "dns": ["10.99.0.5"], "search": ["corp.local"]}]
    infra["dns_records"] = {"intranet.corp.local": "10.99.0.80", "ntp.corp.local": "10.99.0.123"}
    add_host(s, "INTRANET", "10.99.0.80", 24, "10.99.0.1", kind="server", services=[80], role="Intranet web server")
    add_host(s, "PC1", None, 24, None, dhcp=True, role="New laptop (DHCP client)")
    add_host(s, "PC2", "10.10.10.60", 24, "10.10.10.1", nameservers=["10.99.0.50"], search=["corp.lan"], role="Desktop with a static address")
    link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
    link(s, "PC1", "eth0", "SW1", "Gi0/2")
    link(s, "PC2", "eth0", "SW1", "Gi0/3")
    link(s, "R1", "Gi0/1", "SW-SRV", "Gi0/1")
    link(s, "INFRA", "eth0", "SW-SRV", "Gi0/2")
    link(s, "INTRANET", "eth0", "SW-SRV", "Gi0/3")
    layout(s, PC1=(90, 110), PC2=(90, 290), SW1=(300, 200), R1=(520, 200), **{"SW-SRV": (730, 200)}, INFRA=(900, 120), INTRANET=(900, 290))
    finish(s, "PC1")


def _dh_lease(state):
    if "PC1" not in state["leases"]:
        return False, "PC1 has no DHCP lease (run `dhclient -v eth0` and read what it says)"
    ip = state["devices"]["PC1"]["ifaces"]["eth0"]["ip"]
    if not ip or not nm.ip_in(ip, "10.10.10.0/24"):
        return False, "PC1 has no address from the 10.10.10.0/24 pool"
    return ping_ok("PC1", "10.99.0.5", "PC1 -> INFRA")(state)


def _dh_name(host: str, name: str, ip: str):
    def pred(state):
        r = Net(state).resolve(host, name)
        if not r["ok"] or r["ip"] != ip:
            return False, f"{host} cannot resolve {name}: {r.get('reason', 'failed')}" + (f" ({'; '.join(f'{a}: {b}' for a, b in r['tried'])})" if r.get("tried") else "")
        return True, ""
    return pred


def _dh_t2(state):
    ok, why = _dh_lease(state)
    if not ok:
        return False, why
    ok, why = _dh_name("PC1", "intranet.corp.local", "10.99.0.80")(state)
    if not ok:
        return False, why
    return tcp_ok("PC1", "10.99.0.80", 80, label="PC1 -> intranet:80")(state)


def _dh_t3(state):
    ok, why = _dh_name("PC2", "intranet", "10.99.0.80")(state)
    if not ok:
        return False, why
    return tcp_ok("PC2", "10.99.0.80", 80, label="PC2 -> intranet:80")(state)


def _dh_keep(state):
    if "10.99.0.5" not in state["devices"]["R1"]["ifaces"]["Gi0/0"]["helper"] and state["leases"].get("PC1"):
        return False, "DHCP works without relaying through the DHCP server's address"
    for h in state["devices"]["R1"]["ifaces"]["Gi0/0"]["helper"]:
        if h != "10.99.0.5":
            return False, f"ip helper-address {h} is not the DHCP server (10.99.0.5): relay requests only to the real server"
    ns = state["devices"]["PC2"]["resolv"]["nameservers"]
    if "10.99.0.5" not in ns or any(not x.startswith("10.") for x in ns):
        return False, "PC2 must use the corporate resolver 10.99.0.5 only (a public resolver cannot answer internal names)"
    return True, ""


LABS.register(
    "net-dhcp-dns-client", title="New laptop gets no address and a desktop cannot resolve internal names",
    ticket="A new laptop on the user VLAN (10.10.10.0/24) never gets an IP address, and the desktop PC2 (static address) cannot open the intranet by name. The DHCP and DNS "
           "server INFRA (10.99.0.5) is on the server VLAN behind the router and is healthy; you cannot change it. Fix what is wrong on the path and on the client.",
    setup=_setup_dhcp,
    tasks=[("lease", "PC1 obtains a lease from the 10.10.10.0/24 pool and reaches INFRA", "A DHCP DISCOVER is a broadcast: it stops at the router unless something relays it.", _dh_lease),
           ("dnslease", "PC1 resolves intranet.corp.local and opens the intranet on tcp/80", "The lease also delivers the DNS server and search domain.", _dh_t2),
           ("static", "PC2 resolves the short name `intranet` (search domain) and opens the intranet", "`cat /etc/resolv.conf` and compare with what PC1 received. Public DNS cannot resolve corp.local.", _dh_t3)],
    constraints=[_dh_keep], limitations=NET_LIMITS + ["The DHCP/DNS server is not configurable here; leases are first-free from the pool, with no expiry."])


# =============================================================================
# 11. MTU black hole
# =============================================================================

def _setup_mtu(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("10.8.0.1", 24), "Gi0/1": ("100.64.0.2", 30, {"mtu": 1400})})
    r2 = add_router(s, "R2", {"Gi0/0": ("100.64.0.1", 30, {"mtu": 1400}), "Gi0/1": ("203.0.113.1", 24)}, locked=True, role="Provider edge (read-only)")
    add_host(s, "CLIENT", "10.8.0.10", 24, "10.8.0.1", role="Branch client")
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443], role="HQ web server")
    link(s, "CLIENT", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "R2", "Gi0/0")
    link(s, "R2", "Gi0/1", "WEB", "eth0")
    static_route(r1, "0.0.0.0/0", "100.64.0.1")
    static_route(r2, "10.8.0.0/24", "100.64.0.2")
    set_acl(r1, "PROTECT-LAN", [acl_entry("deny", "icmp", seq=10), acl_entry("permit", "ip", seq=20)])
    r1["ifaces"]["Gi0/0"]["acl_out"] = "PROTECT-LAN"
    layout(s, CLIENT=(90, 200), R1=(330, 200), R2=(600, 200), WEB=(850, 200))
    finish(s, "CLIENT")


def _mtu_pmtud(state):
    r = Net(state).ping("CLIENT", "203.0.113.10", size=1472, df=True)
    f = r["fwd"]
    if f["kind"] == "mtu" and f["err_delivered"]:
        return True, ""
    if f["kind"] == "mtu":
        return False, f"a 1500-byte DF packet is dropped at {f['at']} (MTU {f['mtu']}) and the ICMP 'fragmentation needed' never reaches CLIENT"
    return False, "the DF probe did not hit the 1400-byte link as expected: " + (f["reason"] or "it passed")


def _mtu_mss(state):
    v = state["devices"]["R1"]["ifaces"]
    best = min([i["mss"] for i in v.values() if i.get("mss")] or [9999])
    if best > 1360:
        return False, "no TCP MSS clamp (<= 1360) on R1: TCP relies entirely on ICMP being allowed back"
    return True, ""


def _mtu_curl(state):
    return tcp_ok("CLIENT", "203.0.113.10", 443, bulk=True, label="CLIENT -> WEB:443 (bulk)")(state)


def _mtu_keep(state):
    r1 = state["devices"]["R1"]
    if r1["ifaces"]["Gi0/0"]["acl_out"] != "PROTECT-LAN" or "PROTECT-LAN" not in r1["acls"]:
        return False, "the ICMP protection ACL was removed from the LAN interface"
    for e in r1["acls"]["PROTECT-LAN"]:
        if e["action"] == "permit" and e["proto"] in ("icmp", "ip") and e["icmp_type"] in (None, "echo") and e["seq"] < 20:
            return False, "ICMP echo is permitted again: unsolicited pings from outside must stay blocked"
    r = Net(state).ping("WEB", "10.8.0.10")
    if r["ok"]:
        return False, "WEB can ping the client again: only the ICMP error and reply types needed for PMTUD should be let through"
    if r1["ifaces"]["Gi0/1"]["mtu"] != 1400:
        return False, "the WAN MTU was changed: the provider link is 1400 bytes"
    return True, ""


LABS.register(
    "net-mtu-pmtud-blackhole", title="HTTPS to HQ hangs after the handshake: an ICMP block breaks path MTU discovery",
    ticket="From the branch, `curl https://203.0.113.10` connects and then hangs; small requests work. The WAN link behind R1 is a 1400-byte tunnel. Security recently "
           "blocked all ICMP leaving the LAN interface. Make large transfers work without re-opening the network to ping.",
    setup=_setup_mtu,
    tasks=[("pmtud", "A 1500-byte DF ping from CLIENT is answered with 'Frag needed ... mtu = 1400'", "Use `ping -M do -s 1472 203.0.113.10` and `tracepath`. Which ICMP type carries that message, and which ACL entry eats it?", _mtu_pmtud),
           ("mss", "R1 clamps the TCP MSS (<= 1360) toward the tunnel", "Even with ICMP allowed, many networks also clamp MSS: `ip tcp adjust-mss` on the WAN interface.", _mtu_mss),
           ("bulk", "CLIENT completes a bulk transfer from the HQ web server (curl succeeds)", "Both directions must carry full-size segments.", _mtu_curl)],
    constraints=[_mtu_keep], limitations=NET_LIMITS + ["ICMP is modelled by type (echo, echo-reply, unreachable, time-exceeded); 'unreachable' includes code 4 (fragmentation needed)."])


# =============================================================================
# 12. duplex / speed mismatch
# =============================================================================

def _setup_duplex(s: dict) -> None:
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2"])
    r1 = add_router(s, "R1", {"Gi0/0": ("10.60.0.1", 24), "Gi0/1": ("10.70.0.1", 24)})
    add_host(s, "PC1", "10.60.0.10", 24, "10.60.0.1", role="Analyst workstation")
    add_host(s, "SRV", "10.70.0.10", 24, "10.70.0.1", kind="server", services=[5201, 445], role="File server")
    sw = s["devices"]["SW1"]["ifaces"]["Gi0/1"]
    sw.update(speed="100", duplex="full")
    r1["ifaces"]["Gi0/1"].update(speed="100", duplex="full")
    link(s, "PC1", "eth0", "SW1", "Gi0/2")
    link(s, "SW1", "Gi0/1", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "SRV", "eth0")
    s["counters"] = {"SW1:Gi0/1": {"crc": 0, "late": 4210, "runts": 0}, "R1:Gi0/0": {"crc": 9380, "late": 0, "runts": 212}}
    layout(s, PC1=(90, 200), SW1=(330, 200), R1=(580, 200), SRV=(840, 200))
    finish(s, "SW1")


def _dx_link(a: str, b: str, ia: str, ib: str):
    def pred(state):
        n = Net(state)
        ls = n.link_state(a, ia)
        if not ls["up"]:
            return False, f"{a} {ia} <-> {b} {ib} is {ls['reason']}"
        if ls["mismatch"]:
            return False, f"{a} {ia} <-> {b} {ib}: duplex mismatch ({ls['duplex_by_end']}): one side forced, the other fell back to half"
        if ls["speed"] < 1000:
            return False, f"{a} {ia} <-> {b} {ib} runs at {ls['speed']} Mb/s on a gigabit-capable link"
        return True, ""
    return pred


def _dx_perf(state):
    ok, why = all_of(_dx_link("SW1", "R1", "Gi0/1", "Gi0/0"), _dx_link("R1", "SRV", "Gi0/1", "eth0"))(state)
    if not ok:
        return False, why
    r = Net(state).throughput("PC1", "10.70.0.10")
    if not r["ok"] or r["mbps"] < 800:
        return False, f"iperf3 PC1 -> SRV only reaches {r['mbps']} Mbit/s"
    return True, ""


def _dx_keep(state):
    for d, p in (("SW1", "Gi0/1"), ("SW1", "Gi0/2"), ("R1", "Gi0/0"), ("R1", "Gi0/1")):
        i = state["devices"][d]["ifaces"][p]
        if not i["admin_up"] or i["duplex"] == "half":
            return False, f"{d} {p} is shut down or forced to half duplex"
    if not baseline_same(state, "R1", "ifaces", "routes"):
        return False, "R1's addressing or routes were changed"
    return True, ""


LABS.register(
    "net-duplex-speed-mismatch", title="File copies crawl at 3 Mbit/s: forced speed/duplex on one end of two links",
    ticket="Users complain that copying from the file server is painfully slow, although ping is clean. `show interfaces` on R1 and SW1 shows CRC errors and late collisions. "
           "Both links are gigabit-capable and the endpoints negotiate automatically. Find the mismatches and restore full-speed, error-free links.",
    setup=_setup_duplex,
    tasks=[("uplink", "SW1 Gi0/1 <-> R1 Gi0/0 negotiates 1000 Mb/s with the same duplex on both ends", "`show interfaces status` on SW1 and `show interfaces` on R1: who is forced and who is auto?", _dx_link("SW1", "R1", "Gi0/1", "Gi0/0")),
           ("server", "R1 Gi0/1 <-> SRV negotiates 1000 Mb/s with the same duplex on both ends", "`ethtool eth0` on SRV shows what the other end really settled on.", _dx_link("R1", "SRV", "Gi0/1", "eth0")),
           ("iperf", "iperf3 from PC1 to SRV reaches at least 800 Mbit/s", "Run `iperf3 -c 10.70.0.10` from PC1 after both links are clean; `clear counters` and re-test.", _dx_perf)],
    constraints=[_dx_keep], limitations=NET_LIMITS + ["Throughput is the path's slowest link speed with a collapse factor for a duplex mismatch; real TCP dynamics are not modelled."])


# =============================================================================
# 13. asymmetric routing through stateful firewalls
# =============================================================================

def _setup_asym(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("10.1.1.1", 24), "Gi0/1": ("10.0.1.1", 30), "Gi0/2": ("10.0.2.1", 30)})
    fw1 = add_router(s, "FW1", {"Gi0/0": ("10.0.1.2", 30), "Gi0/1": ("10.0.3.1", 30)}, stateful=True, role="Stateful firewall (primary)")
    fw2 = add_router(s, "FW2", {"Gi0/0": ("10.0.2.2", 30), "Gi0/1": ("10.0.4.1", 30)}, stateful=True, role="Stateful firewall (backup)")
    r2 = add_router(s, "R2", {"Gi0/0": ("10.0.3.2", 30), "Gi0/1": ("10.0.4.2", 30), "Gi0/2": ("10.2.2.1", 24)})
    add_host(s, "HC", "10.1.1.10", 24, "10.1.1.1", role="Client LAN host")
    add_host(s, "SRV", "10.2.2.10", 24, "10.2.2.1", kind="server", services=[443], role="Application server")
    link(s, "HC", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "FW1", "Gi0/0")
    link(s, "R1", "Gi0/2", "FW2", "Gi0/0")
    link(s, "FW1", "Gi0/1", "R2", "Gi0/0")
    link(s, "FW2", "Gi0/1", "R2", "Gi0/1")
    link(s, "R2", "Gi0/2", "SRV", "eth0")
    static_route(r1, "10.2.2.0/24", "10.0.1.2")
    static_route(r1, "10.2.2.0/24", "10.0.2.2", ad=250)
    static_route(fw1, "10.2.2.0/24", "10.0.3.2")
    static_route(fw1, "10.1.1.0/24", "10.0.1.1")
    static_route(fw2, "10.2.2.0/24", "10.0.4.2")
    static_route(fw2, "10.1.1.0/24", "10.0.2.1")
    static_route(r2, "10.1.1.0/24", "10.0.4.1")
    layout(s, HC=(70, 220), R1=(260, 220), FW1=(480, 90), FW2=(480, 350), R2=(700, 220), SRV=(900, 220))
    finish(s, "R2")


def _as_symmetric(state):
    n = Net(state)
    r = n.tcp("HC", "10.2.2.10", 443)
    # compare which firewall each direction crosses (ICMP is not inspected, so use the route choice itself)
    fwd = n.trace("HC", "10.2.2.10", "icmp")
    rev = n.trace("SRV", "10.1.1.10", "icmp")
    fw_f = [h["dev"] for h in fwd["hops"] if h["dev"].startswith("FW")]
    fw_r = [h["dev"] for h in rev["hops"] if h["dev"].startswith("FW")]
    if not fwd["ok"] or not rev["ok"]:
        return False, "forward or return packets do not arrive at all"
    if fw_f != fw_r:
        return False, f"asymmetric: HC -> SRV crosses {fw_f}, the return path crosses {fw_r}"
    return True, ""


def _as_tcp(state):
    return tcp_ok("HC", "10.2.2.10", 443, bulk=True, label="HC -> SRV:443")(state)


def _as_failover(state):
    ok, why = _as_symmetric(state)
    if not ok:
        return False, why
    ok, why = _as_tcp(state)
    if not ok:
        return False, why
    t = copy.deepcopy(state)
    for p in t["devices"]["FW1"]["ifaces"].values():
        p["admin_up"] = False
    n = Net(t)
    r = n.tcp("HC", "10.2.2.10", 443)
    if not r["ok"]:
        return False, f"with FW1 down the traffic does not fail over to FW2: {r['reason'] or r['kind']}"
    fw = {h["dev"] for h in r["fwd"]["hops"] if h["dev"].startswith("FW")}
    if fw != {"FW2"}:
        return False, "with FW1 down the traffic is not using FW2"
    return True, ""


def _as_keep(state):
    for f in ("FW1", "FW2"):
        d = state["devices"][f]
        if not d["stateful"]:
            return False, f"{f} was turned into a stateless router (inspection removed)"
        if any(not i["admin_up"] for i in d["ifaces"].values()):
            return False, f"{f} has a shut-down interface: both firewalls must stay in service"
    if not (has_route_ad(state, "R1", "10.2.2.0/24", "10.0.2.2") and has_route_ad(state, "R2", "10.1.1.0/24", "10.0.4.1")):
        return False, "the backup routes through FW2 (floating, higher administrative distance) were removed from R1 or R2"
    return True, ""


def has_route_ad(state: dict, d: str, prefix: str, via: str) -> bool:
    for r in state["devices"][d]["routes"]:
        if r["prefix"] == prefix and r["via"] == via and r.get("ad", 1) > 1:
            return True
    return False


LABS.register(
    "net-asymmetric-firewall-pair", title="Pings work but TCP to the application dies: asymmetric routing through a stateful firewall pair",
    ticket="After a firewall refresh, HC can ping the application server at 10.2.2.10 but `curl https://10.2.2.10` times out. The primary firewall is FW1 and FW2 is the "
           "hot backup. FW1 shows the SYN, FW2 drops a SYN-ACK it never saw the SYN for. Make the return path match the forward path and keep the backup working.",
    setup=_setup_asym,
    tasks=[("sym", "Forward and return packets cross the same firewall", "Compare `traceroute` from HC to SRV with the route R2 uses back to 10.1.1.0/24.", _as_symmetric),
           ("tcp", "HC completes an HTTPS session with SRV (tcp/443, data both ways)", "A stateful firewall only passes the return half of a flow it has already seen.", _as_tcp),
           ("failover", "The pair still fails over: with FW1 down, HC reaches SRV symmetrically through FW2", "The backup must remain a floating route (higher distance) on both routers.", _as_failover)],
    constraints=[_as_keep], limitations=NET_LIMITS + ["Only TCP is session-inspected; ICMP passes. No route tracking/SLA is modelled, so failover works when the firewall's links go down."])
