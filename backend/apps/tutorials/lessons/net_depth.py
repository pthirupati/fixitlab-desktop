"""Networking lessons on small branch networks written for them: the company's offices, a server room and their routers.

Every task is judged on what the network model computes (pings, sessions, configuration), never on a typed answer."""
from __future__ import annotations

from apps.vmware_sim import netlab_model as nm
from apps.vmware_sim.netlab_boot import config_dirty
from apps.vmware_sim.netlab_labs import finish, not_reachable, ping_ok, tcp_ok

from ..lesson_consoles_depth import world
from .track_kit import engine_state, lesson, see, task

_W = "netlab-world"
_DOWN = (0, 1)


def _network(key: str, console: str):
    def register(build):
        def make(state: dict) -> None:
            state.clear()
            state.update(nm.new_state())
            state["scroll"] = {}
            build(state)
            finish(state, console)
        world(key)(make)
        return build
    return register


def _net(*preds):
    """Every predicate holds on the lesson's network."""
    def check(env):
        state = engine_state(env, _W)
        for pred in preds:
            done, why = pred(state)
            if not done:
                return False, why
        return True, ""
    return check


def _saved(*devices):
    def pred(state):
        for name in devices:
            if config_dirty(state, name):
                return False, f"{name}: the running configuration is not saved, so a reload would undo the work."
        return True, ""
    return pred


def _office(s: dict, *, dns: str = "10.40.0.10") -> None:
    """One router, the office switch and the server room switch."""
    nm.add_router(s, "R1", {"Gi0/0": ("10.40.1.1", 24), "Gi0/1": ("10.40.0.1", 24)})
    nm.add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3"])
    nm.add_switch(s, "SW-SRV", ["Gi0/1", "Gi0/2", "Gi0/3"])
    nm.add_host(s, "PC1", "10.40.1.21", 24, "10.40.1.1", nameservers=[dns], search=["fixitlab.local"], role="Finance desk PC")
    server = nm.add_host(s, "INTRANET", "10.40.0.10", 24, "10.40.0.1", kind="server", services=[80, 443, 22, "dns"], role="Intranet and DNS server")
    server["dns_records"] = {"intranet.fixitlab.local": "10.40.0.10", "payroll.fixitlab.local": "10.40.0.10"}
    nm.link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
    nm.link(s, "PC1", "eth0", "SW1", "Gi0/2")
    nm.link(s, "R1", "Gi0/1", "SW-SRV", "Gi0/1")
    nm.link(s, "INTRANET", "eth0", "SW-SRV", "Gi0/2")


# =========================================================================== beginner 1: an interface that is shut
@_network("office-port-shut", "PC1")
def _port_shut(s):
    _office(s)
    s["devices"]["R1"]["ifaces"]["Gi0/1"]["admin_up"] = False


NET_PORT = lesson(
    "networking-interface-shut", "Networking", "beginner", "A router port that someone switched off",
    "Follow a failed ping to the router, read the interface table, bring the port up and save the change.",
    "A router joins networks through its interfaces. An interface that is shut down carries nothing, however good the cable is.",
    "A locked door between two corridors: everyone can walk their own corridor and nobody can cross.",
    "Reading `show ip interface brief` is the first thing a network engineer does on a router, and it answers most outages.",
    ["interface | one network connection on a device", "administratively down | switched off on purpose with `shutdown`",
     "protocol down | switched on but hearing nothing", "startup configuration | what the router loads after a restart"],
    "flowchart LR\n  PC1 --- SW1 --- R1[\"R1\"] ---|Gi0/1| SRV[\"server room\"] --- INTRANET",
    ["ping | tests the path to an address | you guess where it stops", "show ip interface brief | state of every port | the dead port goes unnoticed",
     "write memory | keeps the change | the fix is lost at the next restart"],
    ["Local address answers, remote does not | ping the gateway, then beyond it | look at the router's ports",
     "administratively down | someone typed shutdown | no shutdown",
     "Fixed, then broken again after a power cut | the change was never saved | write memory"],
    "Find out why a port was shut before opening it: it may be off for a security reason recorded in a ticket. "
    "`on DEVICE COMMAND` types one line on that device's console.",
    (see("symptom", "Find where it stops", "Ping the gateway, then the intranet server.",
         ["on PC1 ping -c 2 10.40.1.1", "on PC1 ping -c 2 10.40.0.10"], how="The gateway answers; the server does not.", ok_codes=_DOWN),
     see("ports", "Read the router's ports", "List the interfaces on R1.", ["on R1 show ip interface brief"],
         how="One port is administratively down: someone switched it off in the configuration."),
     task("up", "Bring the port up", "Enable Gi0/1 on R1 and prove PC1 reaches the server.", _net(ping_ok("PC1", "10.40.0.10")),
          ["on R1 configure terminal", "on R1 interface gi0/1", "on R1 no shutdown", "on R1 end", "on PC1 ping -c 2 10.40.0.10"],
          ["Enter configuration mode, choose the interface, then undo `shutdown`."]),
     task("save", "Save the change", "Make sure the fix survives a restart of R1.", _net(ping_ok("PC1", "10.40.0.10"), _saved("R1")),
          ["on R1 write memory"], ["write memory, or copy running-config startup-config."])),
    ("What does \"administratively down\" mean?",
     ["The cable is broken", "The port was disabled with a shutdown command", "The router is off", "DNS failed"], 1,
     "A faulty cable shows down/down; a configured shutdown says administratively down."),
    consoles=((_W, "office-port-shut"),), minutes=15)


# =========================================================================== beginner 2: names
@_network("office-wrong-dns", "PC1")
def _wrong_dns(s):
    _office(s, dns="10.40.0.53")


def _resolves(state):
    found = nm.Net(state).resolve("PC1", "intranet.fixitlab.local")
    return found["ok"], "PC1 still cannot turn intranet.fixitlab.local into an address."


NET_DNS = lesson(
    "networking-name-resolution", "Networking", "beginner", "The address works but the name does not",
    "Separate a name problem from a network problem and point the PC at the right DNS server.",
    "People type names; networks use addresses. A DNS server translates, and each computer is told which DNS server to ask.",
    "Knowing a friend's address but having the wrong phone book to look it up in.",
    "\"The website is down\" is very often \"the name does not resolve\", and the two are fixed by different people.",
    ["DNS | the service that turns names into addresses", "resolver file | /etc/resolv.conf, the list of DNS servers to ask",
     "search domain | added to short names", "NXDOMAIN | the server says the name does not exist"],
    "flowchart LR\n  PC1 -->|1 what is intranet?| DNS[\"10.40.0.10\"]\n  PC1 -->|2 connect to the address| web[\"intranet\"]",
    ["ping by address | tests the network alone | you blame DNS for a cable", "resolv.conf | chooses the DNS server | names never resolve",
     "dig | shows the answer or why there is none | you guess"],
    ["Address pings, name fails | dig the name | check the resolver file", "No answer at all | the server address is wrong or unreachable | point at a working one",
     "NXDOMAIN | the server answered | check the spelling and search domain"],
    "In a company the DNS servers usually arrive by DHCP, so a hand-edited resolver file is overwritten: fix the source.",
    (see("split", "Split the problem", "Ping the server by address, then by name.",
         ["on PC1 ping -c 2 10.40.0.10", "on PC1 ping -c 2 intranet.fixitlab.local"],
         how="The address works, so cables and routing are fine. Only the name fails.", ok_codes=(0, 1, 2)),
     see("resolver", "Who is PC1 asking?", "Read the resolver file and ask for the name.",
         ["on PC1 cat /etc/resolv.conf", "on PC1 dig intranet.fixitlab.local"],
         how="Nothing answers at that nameserver address.", ok_codes=(0, 1, 9)),
     task("point", "Use the company DNS server", "The DNS server is the intranet host, 10.40.0.10. Set it in /etc/resolv.conf.",
          _net(_resolves, ping_ok("PC1", "10.40.0.10")),
          ["on PC1 sed -i 's/10.40.0.53/10.40.0.10/' /etc/resolv.conf", "on PC1 ping -c 2 intranet.fixitlab.local"],
          ["Replace the nameserver address in the file.", "sed -i 's/OLD/NEW/' /etc/resolv.conf"])),
    ("A server answers ping by address but not by name. What is broken?",
     ["The cable", "Name resolution", "The default gateway", "The server's disk"], 1, "Reachability by address clears the network."),
    consoles=((_W, "office-wrong-dns"),), minutes=15)


# =========================================================================== intermediate 1: DHCP
@_network("new-floor-dhcp", "PC1")
def _floor_dhcp(s):
    _office(s)
    r1, pc = s["devices"]["R1"], s["devices"]["PC1"]
    pc["ifaces"]["eth0"].update(ip=None, dhcp=True)
    pc["routes"], pc["resolv"] = [], {"nameservers": [], "search": []}
    r1["dhcp_pools"] = [{"name": "FLOOR3", "network": "10.40.1.0/24", "range": None, "gw": "10.40.1.254", "dns": [], "search": [],
                         "excluded": [], "lease": 1}]
    r1["dhcp_excluded"] = [["10.40.1.1", "10.40.1.20"]]


def _leased(state):
    pc = state["devices"]["PC1"]
    ip = pc["ifaces"]["eth0"]["ip"]
    if not ip or not nm.ip_in(ip, "10.40.1.0/24"):
        return False, "PC1 has no address from the floor's network."
    return (ip.split(".")[-1] not in {str(n) for n in range(1, 21)}), "PC1 took an address reserved for network devices."


def _pool_right(state):
    pool = next((p for p in state["devices"]["R1"]["dhcp_pools"] if p.get("name") == "FLOOR3"), {})
    if pool.get("gw") != "10.40.1.1":
        return False, "The pool still hands out the wrong default router."
    return "10.40.0.10" in (pool.get("dns") or []), "The pool does not hand out a DNS server."


NET_DHCP = lesson(
    "networking-dhcp-pool-repair", "Networking", "intermediate", "A new floor gets addresses that do not work",
    "Read a lease, find the wrong values in the router's DHCP pool, fix them and renew the client.",
    "DHCP lends a computer its address, gateway and DNS server. If the router lends wrong values, every new computer is wrong at once.",
    "A hotel desk handing every guest a map with the exit marked in the wrong place.",
    "One wrong line in a pool looks like dozens of broken laptops.",
    ["lease | settings lent for a limited time", "pool | the range and options a server hands out",
     "default router | the gateway option", "excluded address | kept back for routers and servers"],
    "sequenceDiagram\n  participant P as PC1\n  participant R as R1\n  P->>R: DHCPDISCOVER\n  R->>P: OFFER address, router, DNS\n  P->>R: REQUEST\n  R->>P: ACK",
    ["network statement | which addresses to lend | no offers", "default-router | way out of the floor | local traffic only",
     "dns-server | name lookup | names fail"],
    ["No DHCPOFFERS | show ip dhcp pool on the server | check the pool and the path", "Address but no internet | ip route on the client | fix default-router",
     "Fixed pool, client still wrong | the old lease | release and renew"],
    "Clients keep a lease until it expires or is renewed, so a corrected pool is not instant: renew, or wait out the lease time.",
    (see("join", "Plug in and ask for an address", "Request a lease on PC1 and read what it gave you.",
         ["on PC1 dhclient eth0", "on PC1 ip route", "on PC1 cat /etc/resolv.conf"],
         how="An address arrived, but look at the default route and the missing nameserver."),
     see("server", "Read the server's pool", "On R1, look at the DHCP configuration.", ["on R1 show running-config"],
         how="Find `ip dhcp pool FLOOR3`: the default-router is not R1's address and there is no dns-server."),
     task("pool", "Correct the pool", "The default router is R1 (10.40.1.1) and the DNS server is 10.40.0.10.", _net(_pool_right),
          ["on R1 configure terminal", "on R1 ip dhcp pool FLOOR3", "on R1 default-router 10.40.1.1", "on R1 dns-server 10.40.0.10", "on R1 end"],
          ["Both options live inside `ip dhcp pool FLOOR3`."]),
     task("renew", "Renew the client", "Release the old lease, ask again and open the intranet by name.",
          _net(_leased, ping_ok("PC1", "10.40.0.10"), _resolves),
          ["on PC1 dhclient -r eth0", "on PC1 dhclient eth0", "on PC1 ping -c 2 intranet.fixitlab.local"],
          ["dhclient -r releases; dhclient asks again."])),
    ("Why renew the lease after fixing the pool?",
     ["The router needs it", "The client keeps the old values until the lease is renewed", "To change the MAC address", "It is not needed"], 1,
     "The server does not push new options to existing leases."),
    consoles=((_W, "new-floor-dhcp"),))


# =========================================================================== intermediate 2: access list order
@_network("payroll-acl-order", "PC1")
def _acl_order(s):
    _office(s)
    nm.add_switch(s, "SW-GUEST", ["Gi0/1", "Gi0/2"])
    r1 = s["devices"]["R1"]
    nm.add_iface(r1, "Gi0/2", ip="10.40.9.1", plen=24)
    nm.add_host(s, "GUEST", "10.40.9.50", 24, "10.40.9.1", role="Visitor laptop")
    nm.link(s, "R1", "Gi0/2", "SW-GUEST", "Gi0/1")
    nm.link(s, "GUEST", "eth0", "SW-GUEST", "Gi0/2")
    nm.set_acl(r1, "SERVERS", [
        nm.acl_entry("permit", "tcp", "any", "10.40.0.10/32", dport=80),
        nm.acl_entry("deny", "ip", "any", "10.40.0.0/24"),
        nm.acl_entry("permit", "tcp", "10.40.1.0/24", "10.40.0.10/32", dport=443),
        nm.acl_entry("permit", "ip")])
    r1["ifaces"]["Gi0/1"]["acl_out"] = "SERVERS"


NET_ACL = lesson(
    "networking-acl-first-match", "Networking", "intermediate", "A permit rule that never matches",
    "Read an access list top down, find the shadowed permit and move it without opening the server room to visitors.",
    "An access list is read from the top and stops at the first line that matches. A permit below a matching deny is never reached.",
    "A guard who stops reading his list at the first name that fits.",
    "Rules added at the bottom during a change are the classic way a firewall change \"does nothing\".",
    ["ACL | ordered permit and deny lines", "first match | the first matching line decides", "sequence number | the position of a line",
     "implicit deny | what matches nothing is dropped"],
    "flowchart LR\n  PC1[\"staff\"] --> R1\n  GUEST[\"visitor\"] --> R1\n  R1 -->|ACL SERVERS out| INTRANET",
    ["sequence numbers | let you insert a line | you retype the whole list", "match counters | show which line is used | you guess",
     "test from both sides | proves allow and deny | the fix opens too much"],
    ["New permit has no effect | show access-lists | insert it above the deny", "Everything allowed after a fix | permit any was added high up | narrow it",
     "Works for one host only | wrong source wildcard | use the subnet's wildcard mask"],
    "Write down the expected result for an allowed and a blocked host before the change, and test both after it.",
    (see("try", "What works?", "From the staff PC, try HTTP and HTTPS on the intranet server.",
         ["on PC1 curl -I http://10.40.0.10", "on PC1 curl -I https://10.40.0.10"], how="HTTP works; HTTPS does not.", ok_codes=_DOWN),
     see("list", "Read the list in order", "Show the access lists on R1.", ["on R1 show access-lists"],
         how="The HTTPS permit sits below the deny for the whole server network."),
     task("order", "Move the permit up", "Staff must reach HTTPS. Visitors must still be blocked from the server room, except the public HTTP page.",
          _net(tcp_ok("PC1", "10.40.0.10", 443), tcp_ok("PC1", "10.40.0.10", 80), not_reachable("GUEST", "10.40.0.10", "Visitor HTTPS", 443),
               not_reachable("GUEST", "10.40.0.10", "Visitor SSH", 22), not_reachable("PC1", "10.40.0.10", "Staff SSH", 22)),
          ["on R1 configure terminal", "on R1 ip access-list extended SERVERS", "on R1 no 30",
           "on R1 15 permit tcp 10.40.1.0 0.0.0.255 host 10.40.0.10 eq 443", "on R1 end", "on PC1 curl -I https://10.40.0.10"],
          ["Delete line 30 and add it again with a number between 10 and 20."])),
    ("An access list ends without a permit any. What happens to unmatched traffic?",
     ["It passes", "It is dropped", "It is logged and passed", "The router reboots"], 1, "Every list ends in an implicit deny."),
    consoles=((_W, "payroll-acl-order"),))


# =========================================================================== advanced 1: a backup link
def _two_sites(s: dict) -> None:
    nm.add_router(s, "HQ", {"Gi0/0": ("10.60.0.1", 24), "Gi0/1": ("172.30.1.1", 30), "Gi0/2": ("172.30.2.1", 30)})
    nm.add_router(s, "BR", {"Gi0/0": ("10.60.8.1", 24), "Gi0/1": ("172.30.1.2", 30), "Gi0/2": ("172.30.2.2", 30)})
    nm.add_host(s, "HQ-SRV", "10.60.0.10", 24, "10.60.0.1", kind="server", services=[443], role="Head office server")
    nm.add_host(s, "BR-PC", "10.60.8.20", 24, "10.60.8.1", role="Branch till")
    nm.link(s, "HQ-SRV", "eth0", "HQ", "Gi0/0")
    nm.link(s, "BR-PC", "eth0", "BR", "Gi0/0")
    nm.link(s, "HQ", "Gi0/1", "BR", "Gi0/1")
    nm.link(s, "HQ", "Gi0/2", "BR", "Gi0/2")


@_network("branch-backup-link", "BR")
def _backup(s):
    _two_sites(s)
    nm.static_route(s["devices"]["HQ"], "10.60.8.0/24", "172.30.1.2")
    nm.static_route(s["devices"]["BR"], "10.60.0.0/24", "172.30.1.1")


def _primary_cut(state):
    import copy

    cut = copy.deepcopy(state)
    for name in ("HQ", "BR"):
        cut["devices"][name]["ifaces"]["Gi0/1"]["admin_up"] = False
    nm.converge(cut)
    done, why = ping_ok("BR-PC", "10.60.0.10")(cut)
    return done, f"With the primary link down the branch loses the server: {why}"


def _primary_preferred(state):
    for name, prefix, via in (("HQ", "10.60.8.0/24", "172.30.1.2"), ("BR", "10.60.0.0/24", "172.30.1.1")):
        rows = [r for r in state["devices"][name]["routes"] if r["prefix"] == prefix]
        primary = [r for r in rows if r["via"] == via]
        backup = [r for r in rows if r["via"] != via]
        if not primary:
            return False, f"{name} lost its route over the primary link."
        if not backup or min(r.get("ad", 1) for r in backup) <= primary[0].get("ad", 1):
            return False, f"{name} needs a backup route with a higher administrative distance than the primary."
    return True, ""


def _links_up(state):
    for name in ("HQ", "BR"):
        for port in ("Gi0/1", "Gi0/2"):
            if not state["devices"][name]["ifaces"][port]["admin_up"]:
                return False, f"{name} {port} is still shut: restore it after the test."
    return True, ""


NET_BACKUP = lesson(
    "networking-backup-route", "Networking", "advanced", "Add a backup link and prove it takes over",
    "Give both routers a floating static route, cut the primary link on purpose and restore it.",
    "A floating static route is a spare route with a worse score. It stays out of the table until the better route disappears.",
    "A spare key kept in a drawer: unused until the main one is lost.",
    "A backup that was never tested is a hope, not a design.",
    ["administrative distance | the score of a route's source; lower wins", "floating static | a static route with a high distance",
     "return path | the route the answer takes", "failover test | cutting the primary on purpose"],
    "flowchart LR\n  BR ---|primary 172.30.1.0/30| HQ\n  BR ---|backup 172.30.2.0/30| HQ",
    ["primary route | normal path | all traffic on the spare", "backup route on both ends | path there and back | one-way traffic",
     "failover test | proof | found broken during the outage"],
    ["Backup used all the time | equal distances | raise the backup's distance", "Ping fails only during failover | one router has no backup | add it on both ends",
     "Primary restored but not used | route or port still down | check show ip route"],
    "Run failover tests in an agreed window and monitor the spare link, or it will be dead on the day it is needed.",
    (see("look", "Read both routing tables", "Check how each site reaches the other.", ["on BR show ip route", "on HQ show ip route"],
         how="One static route each, over the 172.30.1.0 link. The second link carries nothing."),
     task("backup", "Add the floating routes", "On both routers add a route over the 172.30.2.0 link with distance 200.",
          _net(_primary_preferred, _primary_cut, _links_up),
          ["on BR configure terminal", "on BR ip route 10.60.0.0 255.255.255.0 172.30.2.1 200", "on BR end",
           "on HQ configure terminal", "on HQ ip route 10.60.8.0 255.255.255.0 172.30.2.2 200", "on HQ end"],
          ["ip route NETWORK MASK NEXT-HOP 200", "Each router needs one: traffic has to come back."]),
     see("drill", "Cut the primary link", "Shut the primary port on BR, check the table and ping from the till.",
         ["on BR configure terminal", "on BR interface gi0/1", "on BR shutdown", "on BR end", "on BR show ip route", "on BR-PC ping -c 2 10.60.0.10"],
         how="The route marked with distance 200 is now installed and the till still reaches the server."),
     task("restore", "Restore the primary", "Bring the port back and save both routers.",
          _net(_primary_preferred, _links_up, ping_ok("BR-PC", "10.60.0.10"), _saved("HQ", "BR")),
          ["on BR configure terminal", "on BR interface gi0/1", "on BR no shutdown", "on BR end", "on BR write memory", "on HQ write memory"],
          ["no shutdown, then save on both routers."])),
    ("Why does a floating static route have distance 200?",
     ["To be faster", "So that it is only used when the normal route is gone", "It is required by IOS", "To encrypt traffic"], 1,
     "A lower distance always wins."),
    consoles=((_W, "branch-backup-link"),), minutes=25)


# =========================================================================== advanced 2: large packets vanish
@_network("tunnel-small-mtu", "BR-PC")
def _small_mtu(s):
    _two_sites(s)
    nm.static_route(s["devices"]["HQ"], "10.60.8.0/24", "172.30.1.2")
    nm.static_route(s["devices"]["BR"], "10.60.0.0/24", "172.30.1.1")
    for name in ("HQ", "BR"):
        s["devices"][name]["ifaces"]["Gi0/1"]["mtu"] = 1500
    s["devices"]["HQ"]["ifaces"]["Gi0/1"]["mtu"] = 1400


def _full_size(state):
    done, why = ping_ok("BR-PC", "10.60.0.10", size=1472, df=True)(state)
    return done, f"A full-size packet still does not cross: {why}"


NET_MTU = lesson(
    "networking-mtu-large-packets", "Networking", "advanced", "Small pings work, big transfers hang",
    "Find the largest packet that crosses, locate the small link and correct it.",
    "Every link has a largest packet it will carry, the MTU. Small messages cross a narrow link; large ones do not.",
    "Letters fit through the slot and parcels do not.",
    "Logins work and file copies stall: a pattern that wastes days when nobody tests packet sizes.",
    ["MTU | largest IP packet on a link", "DF bit | do not fragment", "ICMP payload | 1472 bytes makes a 1500-byte packet",
     "black hole | packets dropped without a useful error"],
    "flowchart LR\n  BRPC[\"till\"] --- BR ---|which MTU?| HQ --- SRV[\"server\"]",
    ["ping -M do -s | tests one size | small pings mislead", "show interfaces | shows each MTU | the narrow link stays hidden",
     "matching MTU | both ends agree | one-way loss"],
    ["Small ping ok, large fails | ping -M do -s 1472 | find the narrow interface", "Only one direction | compare both ends | set them equal",
     "Provider link really is smaller | tunnel overhead | lower the MTU or clamp TCP MSS"],
    "When the narrow link cannot be changed (a tunnel over the internet), clamp the TCP segment size instead of raising the MTU.",
    (see("sizes", "Test two sizes", "Send a small packet and a full-size one that may not be fragmented.",
         ["on BR-PC ping -c 2 10.60.0.10", "on BR-PC ping -M do -s 1472 -c 2 10.60.0.10"],
         how="The small ping works and the large one does not: a size problem, not a routing problem.", ok_codes=_DOWN),
     see("links", "Compare the link MTUs", "Read the WAN interface on both routers.", ["on BR show interfaces gi0/1", "on HQ show interfaces gi0/1"],
         how="One end has a smaller MTU than the other."),
     task("mtu", "Correct the narrow end", "Make both ends of the primary link 1500 and save.",
          _net(_full_size, _saved("HQ")),
          ["on HQ configure terminal", "on HQ interface gi0/1", "on HQ mtu 1500", "on HQ end", "on HQ write memory",
           "on BR-PC ping -M do -s 1472 -c 2 10.60.0.10"],
          ["The interface command is mtu 1500."])),
    ("Why is the ping payload 1472 for a 1500-byte MTU?",
     ["It is random", "20 bytes of IP and 8 of ICMP header are added", "DNS needs 28 bytes", "Ethernet limits it"], 1,
     "1472 + 8 + 20 = 1500."),
    consoles=((_W, "tunnel-small-mtu"),), minutes=25)


# =========================================================================== production 1: back out an unsaved change
@world("bad-change-unsaved")
def _bad_change(s):
    s.clear()
    s.update(nm.new_state())
    s["scroll"] = {}
    _office(s)
    finish(s, "R1")  # saves every device: this is the good startup configuration
    r1 = s["devices"]["R1"]
    nm.set_acl(r1, "TIGHTEN", [nm.acl_entry("permit", "tcp", "any", "10.40.0.10/32", dport=22), nm.acl_entry("deny", "ip")])
    r1["ifaces"]["Gi0/0"]["acl_in"] = "TIGHTEN"  # the change that was never saved
    nm.converge(s)


def _backed_out(state):
    r1 = state["devices"]["R1"]
    if r1["ifaces"]["Gi0/0"].get("acl_in") or "TIGHTEN" in r1["acls"]:
        return False, "The untested access list is still in the running configuration."
    return True, ""


NET_ROLLBACK = lesson(
    "networking-roll-back-a-change", "Networking", "production", "Back out a change that cut off the office",
    "Compare running and saved configuration, return to the last saved one with a reload, and verify service.",
    "A router runs one configuration in memory and keeps another on disk. Until you save, a restart undoes your edits.",
    "Writing in pencil until you are sure, then in ink.",
    "Recovery is a planned step of every change. Knowing what a reload will and will not restore decides whether it helps.",
    ["running-config | what the router does now", "startup-config | what it loads at boot", "back out | return to the state before the change",
     "change window | the agreed time for risky work"],
    "flowchart LR\n  saved[\"startup-config (good)\"] -->|reload| run[\"running-config\"]\n  edit[\"untested ACL\"] --> run",
    ["saved configuration | the way back | a reload changes nothing", "comparison | shows what the change added | you remove the wrong line",
     "verification | proves recovery | the ticket closes too early"],
    ["Users cut off right after a change | diff running and startup | back out the added lines", "Change already saved | reload will not help | remove it by hand",
     "Reload asks to save | answering yes keeps the bad change | answer no"],
    "A reload interrupts every user of the router: removing the lines by hand is usually gentler. This lesson practises the reload "
    "because it is what saves you when you cannot tell which lines are new. Never answer yes to \"Save?\" during a back out.",
    (see("broken", "Confirm the outage", "Ping the server from the staff PC.", ["on PC1 ping -c 2 10.40.0.10"],
         how="Blocked. The change window closed ten minutes ago.", ok_codes=_DOWN),
     see("diff", "What is new?", "Read the running and the saved configuration.", ["on R1 show running-config", "on R1 show startup-config"],
         how="The access list TIGHTEN and its `ip access-group` line are only in the running configuration."),
     task("backout", "Return to the saved configuration", "Reload R1 without saving, then check the staff PC.",
          _net(_backed_out, ping_ok("PC1", "10.40.0.10"), tcp_ok("PC1", "10.40.0.10", 443)),
          ["on R1 reload", "on R1 no", "on R1 confirm", "on PC1 ping -c 2 10.40.0.10"],
          ["reload asks whether to save: the answer is no.", "Answer the second question with: confirm"])),
    ("When does a reload back out a change?",
     ["Always", "Only when the change was not saved to startup-config", "Only for routes", "Never"], 1,
     "A saved change is loaded again at boot."),
    consoles=((_W, "bad-change-unsaved"),), minutes=25)


# =========================================================================== production 2: the new subnet
@_network("new-subnet-no-return", "APP")
def _no_return(s):
    nm.add_router(s, "CORE", {"Gi0/0": ("10.70.0.1", 24), "Gi0/1": ("172.30.7.1", 30)})
    nm.add_router(s, "DC", {"Gi0/0": ("172.30.7.2", 30), "Gi0/1": ("10.70.20.1", 24), "Gi0/2": ("10.70.30.1", 24)})
    nm.add_host(s, "ADMIN", "10.70.0.20", 24, "10.70.0.1", role="Operations workstation")
    nm.add_host(s, "APP", "10.70.20.10", 24, "10.70.20.1", kind="server", services=[8080, 22], role="Existing application server")
    nm.add_host(s, "NEWDB", "10.70.30.10", 24, "10.70.30.254", kind="server", services=[5432, 22], role="Database on the new subnet")
    nm.link(s, "ADMIN", "eth0", "CORE", "Gi0/0")
    nm.link(s, "CORE", "Gi0/1", "DC", "Gi0/0")
    nm.link(s, "APP", "eth0", "DC", "Gi0/1")
    nm.link(s, "NEWDB", "eth0", "DC", "Gi0/2")
    nm.static_route(s["devices"]["CORE"], "10.70.20.0/24", "172.30.7.2")
    nm.static_route(s["devices"]["DC"], "10.70.0.0/24", "172.30.7.1")


NET_SUBNET = lesson(
    "networking-new-subnet-routes", "Networking", "production", "A new subnet that nothing can reach",
    "Trace hop by hop, fix the missing route and the wrong gateway, and record the proof.",
    "For two machines to talk, every router on the way needs a route there and every router on the way back needs a route home.",
    "Posting a parcel needs the address; getting a receipt needs yours.",
    "A new subnet touches routers and hosts, and each forgotten piece looks like the same timeout.",
    ["traceroute | shows each hop until the path stops", "next hop | the router to hand a packet to", "return path | the way back",
     "handover | the evidence given to whoever takes over"],
    "flowchart LR\n  ADMIN --- CORE ---|172.30.7.0/30| DC\n  DC --- APP\n  DC --- NEWDB[\"NEWDB 10.70.30.0/24\"]",
    ["route on every router | way there | dropped at the first router without it", "host gateway | way back | the server hears and cannot answer",
     "traceroute | locates the break | you edit the wrong device"],
    ["Stops at the first router | show ip route | add the missing prefix", "Reaches the last router, no answer | the host's gateway | correct it",
     "Old servers affected | a broad route was added | use the exact prefix"],
    "Add the narrowest route that works, check the neighbours that already worked, and attach the before and after traces to the change.",
    (see("trace", "Compare a working and a new server", "Trace to the old server and to the new one.",
         ["on ADMIN traceroute 10.70.20.10", "on ADMIN traceroute 10.70.30.10"],
         how="The path to the new subnet stops at the first router.", ok_codes=_DOWN),
     see("core", "Read the first router", "List CORE's routes.", ["on CORE show ip route"], how="There is no route to 10.70.30.0/24."),
     task("route", "Add the route", "Send 10.70.30.0/24 from CORE to DC and save.",
          _net(lambda s: (any(r["prefix"] == "10.70.30.0/24" and r["via"] == "172.30.7.2" for r in s["devices"]["CORE"]["routes"]),
                          "CORE has no route for exactly 10.70.30.0/24 via DC."), _saved("CORE")),
          ["on CORE configure terminal", "on CORE ip route 10.70.30.0 255.255.255.0 172.30.7.2", "on CORE end", "on CORE write memory"],
          ["ip route 10.70.30.0 255.255.255.0 NEXT-HOP"]),
     see("again", "Test again", "The route is in place. Ping the new server and read its own routing table.",
         ["on ADMIN ping -c 2 10.70.30.10", "on NEWDB ip route"],
         how="Still no answer: the server's default gateway is an address nothing owns.", ok_codes=_DOWN),
     task("gateway", "Fix the server's gateway", "Point NEWDB at DC's address on its subnet and prove both servers answer.",
          _net(tcp_ok("ADMIN", "10.70.30.10", 5432), tcp_ok("APP", "10.70.30.10", 5432), tcp_ok("ADMIN", "10.70.20.10", 8080)),
          ["on NEWDB ip route del default", "on NEWDB ip route add default via 10.70.30.1", "on ADMIN ping -c 2 10.70.30.10",
           "on ADMIN nc -zv 10.70.30.10 5432"],
          ["Delete the old default route, then add the right one."])),
    ("A request arrives at a server but no reply reaches the client. What do you check?",
     ["The client's screen", "The return path: the server's gateway and the routes back", "The DNS TTL", "The cable colour"], 1,
     "Traffic needs a route in both directions."),
    consoles=((_W, "new-subnet-no-return"),), minutes=25)


LESSONS = (NET_PORT, NET_DNS, NET_DHCP, NET_ACL, NET_BACKUP, NET_MTU, NET_ROLLBACK, NET_SUBNET)
