"""Graded networking labs, family F: DHCP (rogue server + snooping, pool exhaustion), device hardening (SSH, vty ACL, secrets), NTP, VTP,
GRE tunnels, and configuration persistence across a reload."""

from __future__ import annotations

import time

from . import netlab_boot as boot
from . import netlab_model as nm
from .netlab_labs import (LABS, NET_LIMITS, Net, after_reload, all_of, baseline_same, finish, layout, no_static_routes, ospf_full, ospf_setup, ping_ok,
                          tcp_ok)
from .netlab_model import acl_entry, add_host, add_router, add_switch, link, set_acl, static_route


# =============================================================================
# 30. rogue DHCP server and DHCP snooping
# =============================================================================

def _setup_rogue(s: dict) -> None:
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3", "Gi0/5"], {10: "USERS"})
    r1 = add_router(s, "R1", {"Gi0/0": ("10.10.0.1", 24), "Gi0/1": ("203.0.113.1", 24)}, role="Gateway + DHCP server")
    r1["dhcp_pools"] = [{"name": "USERS", "network": "10.10.0.0/24", "range": ["10.10.0.20", "10.10.0.60"], "gw": "10.10.0.1", "dns": ["10.10.0.5"], "search": [], "excluded": [], "lease": 1}]
    sw = s["devices"]["SW1"]["ifaces"]
    sw["Gi0/1"].update(mode="access", vlan=10)
    for p in ("Gi0/2", "Gi0/3", "Gi0/5"):
        sw[p].update(mode="access", vlan=10, portfast=True)
    ap = add_host(s, "AP-HOME", "10.10.0.99", 24, "10.10.0.1", kind="server", locked=True, role="Unmanaged Wi-Fi access point somebody plugged in (DHCP server on by default)")
    ap["dhcp_pools"] = [{"name": "AP", "network": "10.10.0.0/24", "range": ["10.10.0.200", "10.10.0.220"], "gw": "10.10.0.99", "dns": ["10.10.0.99"], "search": [], "excluded": [], "lease": 1}]
    for name, ip in (("PC1", "10.10.0.200"), ("PC2", "10.10.0.201")):
        pc = add_host(s, name, ip, 24, "10.10.0.99", nameservers=["10.10.0.99"], dhcp=True, role="Office PC (DHCP client)")
        for r in pc["routes"]:
            r["dhcp"] = True  # the route came from the (rogue) lease: a new lease replaces it
    add_host(s, "WEB", "203.0.113.10", 24, "203.0.113.1", kind="server", services=[443], role="Internet service")
    link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
    link(s, "PC1", "eth0", "SW1", "Gi0/2")
    link(s, "PC2", "eth0", "SW1", "Gi0/3")
    link(s, "AP-HOME", "eth0", "SW1", "Gi0/5")
    link(s, "R1", "Gi0/1", "WEB", "eth0")
    s["leases"] = {"PC1": {"ip": "10.10.0.200", "server": "10.10.0.99", "server_dev": "AP-HOME"}, "PC2": {"ip": "10.10.0.201", "server": "10.10.0.99", "server_dev": "AP-HOME"}}
    layout(s, PC1=(70, 90), PC2=(70, 210), **{"AP-HOME": (70, 330)}, SW1=(300, 210), R1=(530, 210), WEB=(760, 210))
    finish(s, "SW1")


def _rogue_snoop(state):
    sn = state["devices"]["SW1"].get("snooping") or {}
    if not sn.get("enabled") or 10 not in sn.get("vlans", []):
        return False, "DHCP snooping is not enabled on SW1 for VLAN 10 (`ip dhcp snooping` and `ip dhcp snooping vlan 10`)"
    sw = state["devices"]["SW1"]["ifaces"]
    if not sw["Gi0/1"].get("snoop_trust"):
        return False, "the uplink toward the real DHCP server (Gi0/1) is not a trusted port: with snooping on, it would drop the real server's replies too"
    for p in ("Gi0/2", "Gi0/3", "Gi0/5"):
        if sw[p].get("snoop_trust"):
            return False, f"SW1 {p} is a trusted port: only the uplink toward the real server may be trusted (the rogue sits on Gi0/5)"
    return True, ""


def _rogue_leases(state):
    for pc in ("PC1", "PC2"):
        l = state["leases"].get(pc)
        if not l or l.get("server_dev") != "R1":
            return False, f"{pc} still holds a lease from {(l or {}).get('server', 'nobody')} ({(l or {}).get('server_dev', '?')}): release and renew it (`dhclient -r eth0`, then `dhclient eth0`)"
    return True, ""


LABS.register(
    "net-dhcp-rogue-snooping", title="Office PCs get a bogus gateway: a rogue DHCP server answers first and snooping is off",
    ticket="Several PCs received 10.10.0.99 as their default gateway and DNS server and have no internet. The real DHCP server is R1. Someone plugged an unmanaged Wi-Fi access point "
           "(AP-HOME, not yours: read-only) into SW1 Gi0/5 and its DHCP server is on. Stop rogue servers on the access layer without touching the AP, then renew the PCs.",
    setup=_setup_rogue,
    tasks=[("snoop", "DHCP snooping is on for VLAN 10 with only the uplink to R1 trusted", "`show ip dhcp snooping`: untrusted ports may not send DHCP server messages (OFFER/ACK). Trust the port toward the legitimate server.", _rogue_snoop),
           ("renew", "PC1 and PC2 hold leases from R1 (renewed through the real server)", "Existing leases survive the fix: on each PC `dhclient -r eth0` then `dhclient eth0`. `ip route` shows the new gateway.", all_of(_rogue_snoop, _rogue_leases)),
           ("web", "Both PCs reach the gateway 10.10.0.1 and the web server", "PC1 and PC2 should now use R1 as default gateway.", all_of(_rogue_snoop, _rogue_leases, ping_ok("PC1", "203.0.113.10", "PC1 -> web server"), ping_ok("PC2", "203.0.113.10", "PC2 -> web server")))],
    constraints=[_rogue_snoop], limitations=NET_LIMITS + ["Snooping drops server messages from untrusted ports along the L2 path; the binding table, rate limits and Dynamic ARP Inspection are not modelled."])


# =============================================================================
# 31. DHCP pool exhaustion
# =============================================================================

def _setup_exh(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("10.20.0.1", 24)}, role="Gateway + DHCP server")
    add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3", "Gi0/4"])
    r1["dhcp_pools"] = [{"name": "LAN", "network": "10.20.0.0/24", "range": None, "gw": "10.20.0.1", "dns": ["10.20.0.5"], "search": [], "excluded": [], "lease": 8}]
    r1["dhcp_excluded"] = [["10.20.0.1", "10.20.0.200"]]
    for k in (1, 2, 3):
        add_host(s, f"LAP{k}", None, 24, None, dhcp=True, role=f"New laptop {k} (DHCP)")
        link(s, f"LAP{k}", "eth0", "SW1", f"Gi0/{k + 1}")
    link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
    s["leases"] = {f"ghost{i:02d}": {"ip": f"10.20.0.{201 + i}", "server": "10.20.0.1", "server_dev": "R1"} for i in range(50)}
    layout(s, LAP1=(70, 90), LAP2=(70, 210), LAP3=(70, 330), SW1=(300, 210), R1=(540, 210))
    finish(s, "R1")


def _exh_free(state):
    n = Net(state)
    free = n.dhcp_free_addresses("R1", state["devices"]["R1"]["dhcp_pools"][0])
    if len(free) < 20:
        return False, f"the LAN pool has only {len(free)} free addresses (the new laptops need several; old bindings and a huge excluded range eat the pool)"
    return True, ""


def _exh_infra(state):
    n = Net(state)
    free = set(n.dhcp_free_addresses("R1", state["devices"]["R1"]["dhcp_pools"][0]))
    reserved = {f"10.20.0.{k}" for k in range(1, 10)}
    if free & reserved:
        return False, f"addresses {sorted(free & reserved)[:3]}... (router, printers, switches) are leasable again: keep 10.20.0.1-10.20.0.9 excluded"
    return True, ""


def _exh_laptops(state):
    for k in (1, 2, 3):
        l = state["leases"].get(f"LAP{k}")
        ip = state["devices"][f"LAP{k}"]["ifaces"]["eth0"]["ip"]
        if not l or not ip or not nm.ip_in(ip, "10.20.0.0/24"):
            return False, f"LAP{k} has no DHCP lease yet (`dhclient eth0` on it): the pool must have free addresses first"
        if not (10 <= int(ip.split(".")[-1]) <= 254):
            return False, f"LAP{k} got {ip}, inside the reserved infrastructure range"
    return all_of(ping_ok("LAP1", "10.20.0.1", "LAP1 -> gateway"), ping_ok("LAP2", "10.20.0.1", "LAP2 -> gateway"), ping_ok("LAP3", "10.20.0.1", "LAP3 -> gateway"))(state)


LABS.register(
    "net-dhcp-pool-exhausted", title="New laptops get no address: a mistaken exclusion range and stale bindings exhaust the DHCP pool",
    ticket="Three new laptops cannot get an address from R1 ('the pool is exhausted'). Someone excluded 10.20.0.1-10.20.0.200 hoping to reserve space for servers, which left a tiny dynamic range, "
           "and 50 old bindings still occupy it. 10.20.0.1-10.20.0.9 (router, printers, switches) must stay reserved. Fix the pool, then get the laptops online.",
    setup=_setup_exh,
    tasks=[("free", "The LAN pool has at least 20 free addresses", "`show ip dhcp pool` and `show ip dhcp binding`: where did the addresses go? An excluded range is never leased.", _exh_free),
           ("infra", "10.20.0.1-10.20.0.9 are still excluded from leasing", "Replace the big exclusion with a small one that covers only the infrastructure addresses.", all_of(_exh_free, _exh_infra)),
           ("laptops", "LAP1, LAP2 and LAP3 obtain leases from the pool and reach the gateway", "After the pool is fixed run `dhclient eth0` on each laptop.", all_of(_exh_free, _exh_infra, _exh_laptops))],
    constraints=[_exh_infra], limitations=NET_LIMITS + ["Leases do not expire in this model (no simulated time): old bindings stay until you clear them."])


# =============================================================================
# 33. SSH hardening
# =============================================================================

def _setup_ssh(s: dict) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("10.99.0.1", 24), "Gi0/1": ("10.20.0.1", 24)}, role="Branch router to harden")
    add_host(s, "ADMIN", "10.99.0.10", 24, "10.99.0.1", role="Admin workstation (management subnet)")
    add_host(s, "USER", "10.20.0.10", 24, "10.20.0.1", role="Ordinary user PC")
    link(s, "ADMIN", "eth0", "R1", "Gi0/0")
    link(s, "USER", "eth0", "R1", "Gi0/1")
    r1["mgmt"] = {"domain": None, "rsa": False, "users": [], "ssh_version": 1, "enable_secret": None, "enable_password": "cisco", "pw_encrypt": False,
                  "vty": {"transport": ["telnet"], "login": "line", "password": "cisco", "acl_in": None}}
    layout(s, ADMIN=(120, 110), USER=(120, 300), R1=(420, 200))
    finish(s, "R1")


def _ssh_ok(state):
    return tcp_ok("ADMIN", "10.99.0.1", 22, label="ADMIN -> R1 ssh")(state)


def _ssh_notelnet(state):
    r = Net(state).tcp("ADMIN", "10.99.0.1", 23)
    return (not r["ok"]), "telnet (tcp/23) is still open on R1: cleartext management must be disabled (`transport input ssh`)"


def _ssh_acl(state):
    n = Net(state)
    for port in (22, 23):
        for tgt in ("10.99.0.1", "10.20.0.1"):
            if port == 22 and n.tcp("USER", tgt, port)["ok"]:
                return False, f"USER can open ssh to R1 ({tgt}): restrict the vty lines to the management subnet with `access-class`"
    return True, ""


def _ssh_creds(state):
    m = state["devices"]["R1"]["mgmt"] or {}
    if not m.get("enable_secret"):
        return False, "no `enable secret` is configured (the privileged password must be a hashed secret)"
    if m.get("enable_password"):
        return False, "a plain `enable password` still exists next to the secret: remove it"
    if not m.get("pw_encrypt"):
        return False, "`service password-encryption` is off: line passwords show in clear text in the configuration"
    if not any(u["kind"] == "secret" for u in m.get("users", [])):
        return False, "the local user must be created with `username <name> secret <password>` (not `password`)"
    return True, ""


LABS.register(
    "net-ssh-hardening", title="Harden a router's management plane: SSH instead of telnet, vty access-class and secrets",
    ticket="R1 can only be managed over telnet with the line password 'cisco' and a plain enable password. Audit asks for: SSH (domain name, RSA keys, a local user), telnet disabled, "
           "management access only from the admin subnet 10.99.0.0/24, a hashed enable secret and password encryption. Ordinary users must not be able to reach the vty lines.",
    setup=_setup_ssh,
    tasks=[("ssh", "ADMIN opens ssh (tcp/22) to R1", "SSH needs a domain name, RSA keys, a local user with `login local` on the vty lines, and `transport input ssh`. `show ip ssh`.", _ssh_ok),
           ("notelnet", "Telnet (tcp/23) is closed", "`transport input ssh` on the vty lines drops telnet.", all_of(_ssh_ok, _ssh_notelnet)),
           ("acl", "USER cannot reach the vty lines; ADMIN still can", "`access-list 10 permit 10.99.0.0 0.0.0.255`, then `access-class 10 in` under `line vty 0 4`.", all_of(_ssh_ok, _ssh_notelnet, _ssh_acl)),
           ("creds", "enable secret + username secret + service password-encryption, no plain enable password", "Remove `enable password` once `enable secret` is set.", all_of(_ssh_ok, _ssh_notelnet, _ssh_acl, _ssh_creds))],
    constraints=[lambda st: (baseline_same(st, "R1", "ifaces"), "R1's interface addressing must not change")], limitations=NET_LIMITS + [
        "SSH/telnet login is modelled as reachability and acceptance of the session (port, vty transport/login/access-class); passwords are not tried and no remote shell opens."])


# =============================================================================
# 34. NTP source interface
# =============================================================================

def _setup_ntp(s: dict) -> None:
    add_router(s, "R0", {"Gi0/0": ("10.0.0.1", 24), "Gi0/1": ("10.0.1.1", 30), "Gi0/2": ("10.0.2.1", 30)}, locked=True, role="Core router (read-only)")
    add_router(s, "R1", {"Gi0/0": ("10.0.1.2", 30), "Lo0": ("10.255.0.1", 32)}, role="Branch router 1")
    add_router(s, "R2", {"Gi0/0": ("10.0.2.2", 30), "Lo0": ("10.255.0.2", 32)}, role="Branch router 2")
    ntp = add_host(s, "NTP1", "10.0.0.10", 24, "10.0.0.1", kind="server", services=["ntp"], locked=True, role="Corporate NTP server (accepts only the 10.255.0.0/24 router loopbacks)")
    ntp["ntp_allow"] = ["10.255.0.0/24"]
    link(s, "R0", "Gi0/0", "NTP1", "eth0")
    link(s, "R0", "Gi0/1", "R1", "Gi0/0")
    link(s, "R0", "Gi0/2", "R2", "Gi0/0")
    static_route(s["devices"]["R0"], "10.255.0.1/32", via="10.0.1.2")
    static_route(s["devices"]["R0"], "10.255.0.2/32", via="10.0.2.2")
    static_route(s["devices"]["R1"], "0.0.0.0/0", via="10.0.1.1")
    static_route(s["devices"]["R2"], "0.0.0.0/0", via="10.0.2.1")
    s["devices"]["R1"]["ntp"] = {"servers": ["10.0.0.101"], "source": None, "master": False}
    s["devices"]["R2"]["ntp"] = {"servers": ["10.0.0.10"], "source": None, "master": False}
    layout(s, NTP1=(120, 200), R0=(340, 200), R1=(580, 90), R2=(580, 320))
    finish(s, "R1")


def _ntp_sync(dev):
    def p(state):
        st = Net(state).ntp_status(dev)
        return st["synced"], f"{dev}: clock is unsynchronized: {st['reason']}"
    return p


def _ntp_clean(state):
    for r in ("R1", "R2"):
        n = state["devices"][r].get("ntp") or {}
        if n.get("servers") != ["10.0.0.10"]:
            return False, f"{r} should list exactly the corporate server 10.0.0.10 (it lists {n.get('servers')})"
        if n.get("source") != "Lo0":
            return False, f"{r} must source NTP from Loopback0 (the only address the server accepts)"
        if n.get("master"):
            return False, f"{r} is configured as `ntp master`: it would trust its own clock instead of the corporate one"
    return True, ""


LABS.register(
    "net-ntp-source-interface", title="Router clocks drift: a mistyped NTP server and a source address the server ignores",
    ticket="Logs from the two branch routers carry wrong timestamps: `show ntp status` says unsynchronized on both. The corporate NTP server (10.0.0.10, read-only) only answers requests "
           "that come from the router loopbacks in 10.255.0.0/24. R1's server line was mistyped; R2's is right but its requests leave from the WAN interface address.",
    setup=_setup_ntp,
    tasks=[("r1", "R1 is synchronized", "`show ntp associations` lists the configured servers; compare the address with the corporate server's. Then see which source address the server sees.", _ntp_sync("R1")),
           ("r2", "R2 is synchronized", "The server's restrict list allows only the loopbacks: `ntp source Loopback0`.", _ntp_sync("R2")),
           ("clean", "Both routers use exactly 10.0.0.10 as server, source Loopback0, and neither is an `ntp master`", "Do not fake it with `ntp master`: that makes a router trust its own clock.", all_of(_ntp_sync("R1"), _ntp_sync("R2"), _ntp_clean))],
    constraints=[_ntp_clean], limitations=NET_LIMITS + ["NTP is modelled as reachability and an access list on the server; clock offset, stratum selection and authentication keys are not."])


# =============================================================================
# 38. VTP revision wipe
# =============================================================================

def _setup_vtpwipe(s: dict) -> None:
    for name in ("DS1", "ACC1", "ACC2", "LAB-SW"):
        add_switch(s, name, ["Gi0/1", "Gi0/2", "Gi0/3"], {})
    names = {10: "USERS", 20: "VOICE", 30: "GUEST"}
    for sw in ("DS1", "ACC1", "ACC2"):
        s["devices"][sw]["vlans"].update({str(k): v for k, v in names.items()})
    s["devices"]["DS1"]["vtp"] = {"mode": "server", "domain": "CORP", "rev": 8, "version": 1, "password": None}
    for sw in ("ACC1", "ACC2"):
        s["devices"][sw]["vtp"] = {"mode": "client", "domain": "CORP", "rev": 8, "version": 1, "password": None}
    s["devices"]["LAB-SW"]["vlans"].update({"99": "LABONLY"})
    s["devices"]["LAB-SW"]["vtp"] = {"mode": "server", "domain": "CORP", "rev": 25, "version": 1, "password": None}
    add_router(s, "R1", {"Gi0/0": None})
    s["devices"]["R1"]["ifaces"]["Gi0/0"]["admin_up"] = True
    nm.add_iface(s["devices"]["R1"], "Gi0/0.10", ip="10.10.0.1", plen=24, encap=10)
    nm.add_iface(s["devices"]["R1"], "Gi0/0.20", ip="10.20.0.1", plen=24, encap=20)
    ds, a1, a2, lab = (s["devices"][x]["ifaces"] for x in ("DS1", "ACC1", "ACC2", "LAB-SW"))
    for sw, ports in ((ds, ("Gi0/1", "Gi0/2", "Gi0/3")), (a1, ("Gi0/1",)), (a2, ("Gi0/1", "Gi0/3")), (lab, ("Gi0/1",))):
        for p in ports:
            sw[p].update(mode="trunk", allowed="all")
    a1["Gi0/2"].update(mode="access", vlan=10)
    a2["Gi0/2"].update(mode="access", vlan=20)
    add_host(s, "PC10", "10.10.0.50", 24, "10.10.0.1", role="User PC (VLAN 10) on ACC1")
    add_host(s, "PC20", "10.20.0.50", 24, "10.20.0.1", role="Phone-VLAN PC (VLAN 20) on ACC2")
    link(s, "DS1", "Gi0/1", "ACC1", "Gi0/1")
    link(s, "DS1", "Gi0/2", "ACC2", "Gi0/1")
    link(s, "DS1", "Gi0/3", "R1", "Gi0/0")
    link(s, "ACC2", "Gi0/3", "LAB-SW", "Gi0/1")
    link(s, "PC10", "eth0", "ACC1", "Gi0/2")
    link(s, "PC20", "eth0", "ACC2", "Gi0/2")
    layout(s, PC10=(70, 120), ACC1=(280, 120), DS1=(520, 200), R1=(760, 200), ACC2=(280, 300), PC20=(70, 300), **{"LAB-SW": (500, 360)})
    finish(s, "DS1")


_VLANS = {"10": "USERS", "20": "VOICE", "30": "GUEST"}


def _vtp_restored(state):
    for sw in ("DS1", "ACC1", "ACC2"):
        have = state["devices"][sw]["vlans"]
        for v, n in _VLANS.items():
            if have.get(v) != n:
                return False, f"{sw} has VLAN {v} as {have.get(v)!r}, expected {n!r} (a higher-revision database replaced the real one)"
    return True, ""


def _vtp_isolated(state):
    v = state["devices"]["LAB-SW"].get("vtp") or {}
    if v.get("mode") in ("transparent", "off") or v.get("domain") != "CORP":
        return True, ""
    return False, "LAB-SW is still a VTP server in domain CORP (revision %s): connecting it again would overwrite the production VLANs" % v.get("rev")


def _vtp_roles(state):
    if state["devices"]["DS1"]["vtp"]["mode"] != "server" or any(state["devices"][x]["vtp"]["mode"] != "client" for x in ("ACC1", "ACC2")):
        return False, "DS1 must stay the VTP server and ACC1/ACC2 VTP clients: do not turn VTP off to avoid the problem"
    return True, ""


LABS.register(
    "net-vtp-revision-wipe", title="Half the VLANs vanished: a bench switch with a higher VTP revision overwrote the VLAN database",
    ticket="Users in VLANs 10 and 20 lost their network after a lab switch was plugged into ACC2. The lab switch is in the same VTP domain (CORP) from an old project with a higher "
           "configuration revision, so everyone adopted its tiny VLAN database (only VLAN 99). The real VLANs were USERS (10), VOICE (20) and GUEST (30). Recover them, make sure the lab switch "
           "can never do this again, and keep VTP in service on the production switches (DS1 server, ACC1/ACC2 clients).",
    setup=_setup_vtpwipe,
    tasks=[("vlans", "VLANs 10 USERS, 20 VOICE and 30 GUEST exist on DS1, ACC1 and ACC2", "`show vtp status` and `show vlan brief` on DS1: the revision is 25 (the lab switch's). Create the VLANs on the server so the clients learn them.", _vtp_restored),
           ("isolate", "LAB-SW can no longer overwrite the production database", "Make the lab switch transparent (or take it out of the domain) BEFORE you rely on the production revision: `vtp mode transparent` on LAB-SW.", all_of(_vtp_restored, _vtp_isolated)),
           ("users", "PC10 and PC20 reach their gateways; DS1 is still the server and ACC1/ACC2 still clients", "Check `show vlan brief` on the access switches, then ping 10.10.0.1 and 10.20.0.1.",
            all_of(_vtp_restored, _vtp_isolated, _vtp_roles, ping_ok("PC10", "10.10.0.1", "PC10 -> gateway"), ping_ok("PC20", "10.20.0.1", "PC20 -> gateway")))],
    constraints=[_vtp_roles], limitations=NET_LIMITS + ["VTP v1/v2 domain, password and revision rules are modelled; VTP pruning, v3 primary servers and extended-range VLANs are not."])


# =============================================================================
# 39. VTP domain/password mismatch
# =============================================================================

def _setup_vtpdom(s: dict) -> None:
    for name in ("DS1", "ACC1", "ACC3"):
        add_switch(s, name, ["Gi0/1", "Gi0/2", "Gi0/3"], {})
    for sw in ("DS1", "ACC1"):
        s["devices"][sw]["vlans"].update({"10": "USERS", "20": "SERVERS"})
    s["devices"]["DS1"]["vtp"] = {"mode": "server", "domain": "CORP", "rev": 6, "version": 2, "password": "S3cret"}
    s["devices"]["ACC1"]["vtp"] = {"mode": "client", "domain": "CORP", "rev": 6, "version": 2, "password": "S3cret"}
    s["devices"]["ACC3"]["vtp"] = {"mode": "client", "domain": "Corp", "rev": 0, "version": 2, "password": None}
    add_router(s, "R1", {"Gi0/0": None})
    s["devices"]["R1"]["ifaces"]["Gi0/0"]["admin_up"] = True
    nm.add_iface(s["devices"]["R1"], "Gi0/0.10", ip="10.10.0.1", plen=24, encap=10)
    ds, a1, a3 = (s["devices"][x]["ifaces"] for x in ("DS1", "ACC1", "ACC3"))
    for sw, ports in ((ds, ("Gi0/1", "Gi0/2", "Gi0/3")), (a1, ("Gi0/1",)), (a3, ("Gi0/1",))):
        for p in ports:
            sw[p].update(mode="trunk", allowed="all")
    a1["Gi0/2"].update(mode="access", vlan=10)
    a3["Gi0/2"].update(mode="access", vlan=10)
    add_host(s, "PC1", "10.10.0.50", 24, "10.10.0.1", role="PC on ACC1 (works)")
    add_host(s, "PC3", "10.10.0.60", 24, "10.10.0.1", role="PC on the new switch ACC3")
    link(s, "DS1", "Gi0/1", "ACC1", "Gi0/1")
    link(s, "DS1", "Gi0/2", "ACC3", "Gi0/1")
    link(s, "DS1", "Gi0/3", "R1", "Gi0/0")
    link(s, "PC1", "eth0", "ACC1", "Gi0/2")
    link(s, "PC3", "eth0", "ACC3", "Gi0/2")
    layout(s, PC1=(70, 120), ACC1=(280, 120), DS1=(520, 200), R1=(760, 200), ACC3=(280, 300), PC3=(70, 300))
    finish(s, "ACC3")


def _vd_learned(state):
    have = state["devices"]["ACC3"]["vlans"]
    if have.get("10") != "USERS" or have.get("20") != "SERVERS":
        return False, f"ACC3 does not know VLANs 10 and 20 (VTP: its domain is {state['devices']['ACC3']['vtp']['domain']!r}; the server's domain and password must match exactly)"
    return True, ""


def _vd_keep(state):
    a = state["devices"]["ACC3"]["vtp"]
    if a["mode"] != "client":
        return False, "ACC3 must be a VTP client (creating the VLANs by hand on a transparent switch avoids VTP instead of fixing it)"
    d = state["devices"]["DS1"]["vtp"]
    if d["domain"] != "CORP" or d.get("password") != "S3cret" or d["mode"] != "server":
        return False, "DS1's VTP domain/password/mode must not change: fix the new switch"
    return True, ""


LABS.register(
    "net-vtp-domain-mismatch", title="The new switch never learns the VLANs: VTP domain name case and a missing password",
    ticket="The new access switch ACC3 shows only VLAN 1 and its user port in VLAN 10 is inactive. DS1 (VTP server, domain CORP, password S3cret) serves ACC1 fine. ACC3 was configured by a "
           "colleague who typed the domain with different capitalisation and forgot the password. Fix ACC3: it must remain a VTP client.",
    setup=_setup_vtpdom,
    tasks=[("learn", "ACC3 learns VLANs 10 and 20 from DS1 through VTP", "`show vtp status` on ACC3 and DS1: domain names are case-sensitive, and a password must match on both ends.", _vd_learned),
           ("pc", "PC3 reaches the gateway 10.10.0.1", "The port in VLAN 10 is active once the VLAN exists on ACC3.", all_of(_vd_learned, ping_ok("PC3", "10.10.0.1", "PC3 -> gateway"))),
           ("clean", "ACC3 is a VTP client in domain CORP with the right password; DS1 is untouched", "Do not make ACC3 transparent and create the VLANs by hand.", all_of(_vd_learned, ping_ok("PC3", "10.10.0.1", "PC3 -> gateway"), _vd_keep))],
    constraints=[_vd_keep], limitations=NET_LIMITS)


# =============================================================================
# 35. GRE tunnel down
# =============================================================================

def _gre_base(s: dict, loopbacks: bool) -> None:
    r1 = add_router(s, "R1", {"Gi0/0": ("10.1.0.1", 24), "Gi0/1": ("198.51.100.2", 30)}, role="HQ router")
    r2 = add_router(s, "R2", {"Gi0/0": ("10.2.0.1", 24), "Gi0/1": ("203.0.113.2", 30)}, role="Branch router")
    isp = add_router(s, "ISP", {"Gi0/0": ("198.51.100.1", 30), "Gi0/1": ("203.0.113.1", 30)}, locked=True, role="Provider (read-only)")
    add_host(s, "PC1", "10.1.0.10", 24, "10.1.0.1", role="HQ PC")
    add_host(s, "PC2", "10.2.0.10", 24, "10.2.0.1", role="Branch PC")
    link(s, "PC1", "eth0", "R1", "Gi0/0")
    link(s, "R1", "Gi0/1", "ISP", "Gi0/0")
    link(s, "ISP", "Gi0/1", "R2", "Gi0/1")
    link(s, "R2", "Gi0/0", "PC2", "eth0")
    if loopbacks:
        nm.add_iface(r1, "Lo0", ip="1.1.1.1", plen=32)
        nm.add_iface(r2, "Lo0", ip="2.2.2.2", plen=32)
        static_route(isp, "1.1.1.1/32", via="198.51.100.2")
        static_route(isp, "2.2.2.2/32", via="203.0.113.2")
    static_route(r1, "0.0.0.0/0", via="198.51.100.1")
    static_route(r2, "0.0.0.0/0", via="203.0.113.1")
    layout(s, PC1=(70, 200), R1=(280, 200), ISP=(520, 200), R2=(760, 200), PC2=(960, 200))


def _setup_gre(s: dict) -> None:
    _gre_base(s, False)
    r1, r2 = s["devices"]["R1"], s["devices"]["R2"]
    nm.add_iface(r1, "Tu0", ip="172.16.0.1", plen=30, mtu=1476, tunnel={"src": "Gi0/1", "dst": "203.0.113.22", "mode": "gre", "key": None})
    nm.add_iface(r2, "Tu0", ip="172.16.0.2", plen=30, mtu=1476, tunnel={"src": "Gi0/1", "dst": "198.51.100.2", "mode": "gre", "key": None})
    static_route(r1, "10.2.0.0/24", via="172.16.0.2")
    set_acl(r2, "WAN-IN", [acl_entry("permit", "icmp", "any", "any"), acl_entry("permit", "udp", "any", "any", 500), acl_entry("permit", "tcp", "any", "any", established=True)])
    r2["ifaces"]["Gi0/1"]["acl_in"] = "WAN-IN"
    finish(s, "R1")


def _gre_up(state):
    n = Net(state)
    for d in ("R1", "R2"):
        if (d, "Tu0") not in n.tunnels_up():
            return False, f"{d} Tunnel0 is down: {n.tunnel_why_down(d, 'Tu0')}"
    return True, ""


def _gre_keep(state):
    for e in state["devices"]["R2"]["acls"].get("WAN-IN", []):
        if e["action"] == "permit" and e["proto"] == "ip":
            return False, "WAN-IN permits all IP: allow only GRE from the HQ router (a `permit ip any any` hides the fault)"
    if state["devices"]["R2"]["ifaces"]["Gi0/1"]["acl_in"] != "WAN-IN":
        return False, "WAN-IN must stay applied on the branch WAN interface"
    return True, ""


def _gre_routes(state):
    for d, pfx in (("R1", "10.2.0.0/24"), ("R2", "10.1.0.0/24")):
        rt = Net(state).lookup(d, pfx.split("/")[0].rsplit(".", 1)[0] + ".10")
        if not rt or rt["oif"] != "Tu0":
            return False, f"{d}'s route to {pfx} does not go into Tunnel0 ({'no route' if not rt else rt['oif']})"
    return True, ""


LABS.register(
    "net-gre-tunnel-down", title="The site-to-site GRE tunnel will not come up: a mistyped destination, a WAN ACL that drops protocol 47, and a missing route",
    ticket="HQ and the branch are joined by a GRE tunnel (Tunnel0, 172.16.0.0/30) over the provider network. The tunnel was built last night and the two LANs cannot talk. "
           "The provider confirms both WAN links work. The branch WAN ACL was written for IPsec (UDP 500) and never saw GRE.",
    setup=_setup_gre,
    tasks=[("up", "Tunnel0 is up on both routers", "`show interfaces tunnel0`: the destination must be the OTHER router's WAN address. Then check that GRE (IP protocol 47) can cross the branch WAN ACL.", _gre_up),
           ("ping", "R1 and R2 ping each other's tunnel address", "Ping 172.16.0.2 from R1; a tunnel interface that is up/up only proves the underlay.", all_of(_gre_up, ping_ok("R1", "172.16.0.2", "R1 -> 172.16.0.2"))),
           ("lans", "PC1 and PC2 reach each other through the tunnel, WAN-IN permits only GRE (no `permit ip`)", "Both LAN routes must point into the tunnel. `permit gre host <HQ WAN> host <branch WAN>` in WAN-IN.",
            all_of(_gre_up, _gre_keep, _gre_routes, ping_ok("PC1", "10.2.0.10", "PC1 -> PC2"), ping_ok("PC2", "10.1.0.10", "PC2 -> PC1")))],
    constraints=[_gre_keep], limitations=NET_LIMITS + ["GRE is modelled as an unencrypted point-to-point tunnel (source, destination, optional key); IPsec protection, keepalives and tunnel MTU/MSS effects are not."])


# =============================================================================
# 36. GRE recursive routing
# =============================================================================

def _setup_rec(s: dict) -> None:
    _gre_base(s, True)
    r1, r2 = s["devices"]["R1"], s["devices"]["R2"]
    nm.add_iface(r1, "Tu0", ip="172.16.0.1", plen=30, mtu=1476, tunnel={"src": "Lo0", "dst": "2.2.2.2", "mode": "gre", "key": None})
    nm.add_iface(r2, "Tu0", ip="172.16.0.2", plen=30, mtu=1476, tunnel={"src": "Lo0", "dst": "1.1.1.1", "mode": "gre", "key": None})
    ospf_setup(r1, [("172.16.0.0/30", "0"), ("10.1.0.0/24", "0"), ("1.1.1.1/32", "0")], passive=["Gi0/0"])
    ospf_setup(r2, [("172.16.0.0/30", "0"), ("10.2.0.0/24", "0"), ("2.2.2.2/32", "0")], passive=["Gi0/0"])
    finish(s, "R1")


def _rec_ospf(state):
    ok, why = _gre_up(state)
    if not ok:
        return False, why
    return ospf_full("R1", "R2")(state)


def _rec_clean(state):
    n = Net(state)
    for d in ("R1", "R2"):
        for r in n.rib(d):
            if r["src"] == "O" and r["prefix"].prefixlen == 32:
                return False, f"{d} learns {r['prefix']} through OSPF: the tunnel endpoints must not be advertised over the tunnel itself"
    return no_static_routes_except_default(state)


def no_static_routes_except_default(state):
    for d in ("R1", "R2"):
        if any(r["prefix"] != "0.0.0.0/0" for r in state["devices"][d]["routes"]):
            return False, f"{d} has a static route besides the default: the LANs must be learned over the tunnel with OSPF"
    return True, ""


LABS.register(
    "net-gre-recursive-routing", title="The tunnel flaps and never carries traffic: the tunnel endpoint is learned through the tunnel (recursive routing)",
    ticket="A GRE tunnel between the loopbacks 1.1.1.1 and 2.2.2.2 runs OSPF so the LANs are learned dynamically. The tunnel comes up for a moment and then drops, over and over: "
           "`%TUN-5-RECURDOWN: Tunnel0 temporarily disabled due to recursive routing` in the log. Underlay routing is a plain default route to the provider.",
    setup=_setup_rec,
    tasks=[("stable", "Tunnel0 is up on both routers and stays up", "`show ip route 2.2.2.2` on R1: is the best route to the tunnel destination via the tunnel itself? OSPF is advertising the loopbacks over the tunnel.", _gre_up),
           ("ospf", "R1 and R2 are OSPF neighbours across the tunnel", "Once the tunnel is stable the adjacency forms over Tunnel0.", _rec_ospf),
           ("lans", "PC1 and PC2 reach each other; the loopbacks are not advertised over the tunnel and no static LAN routes exist", "Remove the loopback `network` statements from OSPF: the underlay (the default route) must carry the tunnel endpoints.",
            all_of(_rec_ospf, _rec_clean, ping_ok("PC1", "10.2.0.10", "PC1 -> PC2"), ping_ok("PC2", "10.1.0.10", "PC2 -> PC1")))],
    constraints=[no_static_routes_except_default], limitations=NET_LIMITS + [
        "Recursive routing is detected as: the best route to the tunnel destination, once the tunnel is assumed up, points into a tunnel. The real flapping is shown as a stable 'down' state with the reason."])


# =============================================================================
# 37. configuration persistence: changes made but never saved
# =============================================================================

def _setup_reload(s: dict) -> None:
    add_router(s, "HQ", {"Gi0/0": ("10.0.0.1", 30), "Gi0/1": ("10.50.0.1", 24)}, locked=True, role="Head-office router (read-only)")
    add_router(s, "BR", {"Gi0/0": ("10.0.0.2", 30), "Gi0/1": ("10.20.0.1", 24)}, role="Branch router (power-cycled by a utility outage)")
    add_switch(s, "ACC", ["Gi0/1", "Gi0/2", "Gi0/3"], {20: "STAFF"})
    add_host(s, "SRV", "10.50.0.10", 24, "10.50.0.1", kind="server", services=[443], role="Head-office server")
    add_host(s, "PCBR", "10.20.0.10", 24, "10.20.0.1", role="Branch PC")
    add_host(s, "PRN", "10.20.0.30", 24, "10.20.0.1", kind="server", services=[9100], role="Branch printer")
    acc = s["devices"]["ACC"]["ifaces"]
    acc["Gi0/1"].update(mode="access", vlan=20)
    acc["Gi0/2"].update(mode="access", vlan=20)
    acc["Gi0/3"].update(mode="access", vlan=1)
    link(s, "SRV", "eth0", "HQ", "Gi0/1")
    link(s, "HQ", "Gi0/0", "BR", "Gi0/0")
    link(s, "BR", "Gi0/1", "ACC", "Gi0/1")
    link(s, "PCBR", "eth0", "ACC", "Gi0/2")
    link(s, "PRN", "eth0", "ACC", "Gi0/3")
    static_route(s["devices"]["HQ"], "10.20.0.0/24", via="10.0.0.2")
    layout(s, SRV=(80, 200), HQ=(280, 200), BR=(500, 200), ACC=(710, 200), PCBR=(930, 110), PRN=(930, 300))
    finish(s, "BR")
    now = boot.clock()
    for d in ("BR", "ACC"):
        s["boot"][d] = {"epoch": 1, "t0": now - 5 * 60, "reason": "power-on"}


def _rl_route(state):
    return ping_ok("PCBR", "10.50.0.10", "PCBR -> head-office server")(state)


def _rl_prn(state):
    return ping_ok("PRN", "10.20.0.1", "PRN -> gateway")(state)


def _rl_both(state):
    return all_of(_rl_route, _rl_prn)(state)


LABS.register(
    "net-reload-unsaved-config", title="After the power cut the branch lost its route and a printer port: changes made but never saved",
    ticket="A utility outage rebooted the branch router BR and the access switch ACC five minutes ago (`show version` says so). Since then the branch PC cannot reach the head office and the "
           "printer is unreachable. Both devices came back with the configuration from their last SAVE: last month's change window added a static route on BR and moved the printer port "
           "into VLAN 20 on ACC, but nobody ran `copy running-config startup-config`. Redo the two changes and make sure they survive the next reboot.",
    setup=_setup_reload,
    tasks=[("route", "The branch PC reaches the head-office server", "`show startup-config | include ip route` on BR is empty. The head office has the return route; BR needs the route to 10.50.0.0/24 via 10.0.0.1.", _rl_route),
           ("printer", "The printer reaches its gateway", "`show running-config interface gi0/3` on ACC: the printer port sits in VLAN 1. VLAN 20 itself still exists (the VLAN database is kept in flash).", all_of(_rl_prn)),
           ("saved", "Both fixes survive a reload of BR and ACC (they are in the startup configuration)", "`copy running-config startup-config` (or `write memory`) on BOTH devices. The check reboots copies of them and tests again.",
            all_of(_rl_both, after_reload(_rl_both, "BR", "ACC")))],
    constraints=[lambda st: (baseline_same(st, "HQ", "ifaces", "routes"), "HQ is read-only and correct: do not change it")],
    limitations=NET_LIMITS + ["`reload` boots from the startup configuration: only configuration that was saved survives. Boot time and convergence delays are not simulated, and `erase startup-config` is refused."])
