"""Nmap labs, family A: host discovery, full-range scans, service identification, OS detection, firewall inference, UDP."""

from __future__ import annotations

from .nmap_labs import (any_scan, answered, covers_all, finding_task, hev, issue, lab, port_obs, world)
from .nmap_model import host, port, expand_spec

_GW = host("10.10.10.1", "gw.lab.local", "00:0c:29:3a:11:01", "Cisco Systems", "Cisco IOS 15.2", "ios",
           [port(22, "open", "ssh", "1.25", "Cisco SSH"), port(80, "open", "http", "", "Cisco IOS httpd")])


def _linux(ip, name, mac, ports, **kw):
    return host(ip, name, mac, "VMware, Inc.", "Linux 5.15", "linux", ports, **kw)


# ---------------------------------------------------------------------------
# 1. Host discovery: ARP vs ICMP vs TCP, and scope exclusions
# ---------------------------------------------------------------------------

_QUIET = {"icmp": "drop", "tcp": {"default": "drop"}, "udp": {"default": "drop"}, "stateful": True}


def _fw_quiet(*allowed):
    return {**_QUIET, "tcp": {"default": "drop", **{str(p): "allow" for p in allowed}}}


def _setup_discover(state):
    hosts = [
        _GW,
        _linux("10.10.10.10", "web01.lab.local", "00:0c:29:3a:11:0a",
               [port(22, "open", "ssh", "8.9p1", "OpenSSH"), port(80, "open", "http", "1.18.0", "nginx"),
                port(443, "open", "https", "1.18.0", "nginx", tunnel="ssl")]),
        _linux("10.10.10.20", "db01.lab.local", "00:0c:29:3a:11:14",
               [port(22, "open", "ssh", "9.2p1", "OpenSSH"), port(5432, "open", "postgresql", "15.3", "PostgreSQL DB")],
               fw=_fw_quiet(22, 5432)),
        host("10.10.10.30", "win-app01.lab.local", "00:0c:29:3a:11:1e", "Microsoft Corp.", "Windows Server 2019", "windows",
             [port(135, "open", "msrpc"), port(445, "open", "microsoft-ds"), port(3389, "open", "ms-wbt-server")],
             fw=_fw_quiet(135, 445, 3389)),
        _linux("10.10.10.40", "bastion.lab.local", "00:0c:29:3a:11:28", [port(22, "open", "ssh", "9.3", "OpenSSH")],
               fw=_fw_quiet(22)),
        host("10.10.10.66", "", "b8:27:eb:5c:11:90", "Raspberry Pi Trading Ltd", "Linux 5.10", "linux",
             [port(22, "open", "ssh", "8.4p1", "OpenSSH"), port(8080, "open", "http", "", "Python http.server")]),
        host("10.10.10.99", "", "", "", "", "unknown", [], live=False),
        host("10.10.10.201", "ct-gantry", "00:1b:21:aa:00:c9", "Siemens Healthineers", "embedded", "embedded",
             [port(104, "open", "dicom")]),
        host("10.10.10.205", "mri-console", "00:1b:21:aa:00:cd", "Siemens Healthineers", "embedded", "embedded",
             [port(104, "open", "dicom")]),
    ]
    world(state, hosts, scope={"include": ["10.10.10.0/24"], "exclude": ["10.10.10.200-210"]})


_IN_SCOPE = [ip for ip in expand_spec("10.10.10.0/24", {"hosts": []}) if not (200 <= int(ip.rsplit(".", 1)[1]) <= 210)]
_LIVE_IN_SCOPE = ["10.10.10.1", "10.10.10.10", "10.10.10.20", "10.10.10.30", "10.10.10.40", "10.10.10.66"]


def _t_sweep(state):
    return any_scan(state, lambda e: e["ping_only"] and e["sudo"] and not e["pn"] and set(_IN_SCOPE) <= set(e["targets"]),
                    "no privileged ping sweep (sudo nmap -sn) of the whole authorised range yet. Exclude 10.10.10.200-210 with --exclude")


def _t_all_found(state):
    seen = {ip for e in state.get("evidence") or [] for ip in e["targets"] if hev(e, ip).get("responded")}
    missing = [ip for ip in _LIVE_IN_SCOPE if ip not in seen]
    if missing:
        return False, f"{len(missing)} live host(s) in scope have not answered any scan yet: a host that drops ICMP and every unsolicited TCP port only gives itself away to ARP"
    return True, ""


lab("nmap-discover-live-hosts",
    title="Inventory the Finance LAN and Find What Is Not in the CMDB",
    ticket=("The CMDB lists five hosts on 10.10.10.0/24: gw (.1), web01 (.10), db01 (.20), win-app01 (.30) and bastion (.40). "
            "Audit asks for a complete live-host inventory and for any device the CMDB does not know about. Rules of engagement: the "
            "whole /24 is in scope EXCEPT 10.10.10.200-210, the imaging modalities (CT and MRI), which must not be probed at all."),
    setup=_setup_discover,
    tasks=[
        ("sweep", "Run a privileged ping sweep (sudo nmap -sn) of the authorised range, excluding 10.10.10.200-210",
         "On the local LAN a root user's discovery is an ARP request, which no host firewall can drop. Use --exclude to keep out of the imaging range.",
         _t_sweep),
        ("all-found", "Every live in-scope host has answered one of your scans",
         "Compare a sweep without sudo (TCP connect probes to 80 and 443 only) with one with sudo. Hosts that default-drop everything only answer ARP.",
         _t_all_found),
        ("rogue", "Record the live device that is not in the CMDB as a finding (host-level, medium or high)",
         "Look at the MAC vendor in the sweep output for the address nobody owns. Record it with no port and name what it is.",
         finding_task(issue("10.10.10.66", None, services=("raspberry", "pi", "unmanaged", "rogue", "unknown", "device", "linux", "unauthorised", "unauthorized"),
                            risks=("medium", "high"), label="the unknown device 10.10.10.66"))),
    ],
    issues=[issue("10.10.10.66", None, services=("raspberry", "pi", "unmanaged", "rogue", "unknown", "device", "linux", "unauthorised", "unauthorized"),
                  risks=("medium", "high"))],
    limitations=["ARP, ICMP and TCP probe behaviour follows nmap's documented defaults; real networks add switch port security and "
                 "proxy-ARP behaviour that is not modelled."])


# ---------------------------------------------------------------------------
# 2. Port scan breadth: default top-1000 vs full range, filtered vs closed
# ---------------------------------------------------------------------------

def _setup_ports(state):
    hosts = [_GW, _linux("10.10.10.10", "web01.lab.local", "00:0c:29:3a:11:0a",
                         [port(22, "open", "ssh", "8.9p1", "OpenSSH"), port(80, "open", "http", "1.18.0", "nginx"),
                          port(443, "open", "https", "1.18.0", "nginx", tunnel="ssl"),
                          port(3306, "open", "mysql", "8.0.33", "MySQL"),
                          port(6379, "open", "redis", "6.0.16", "Redis key-value store", flaky=True)],
                         fw={"icmp": "allow", "tcp": {"default": "allow", "3306": "drop"}, "stateful": True})]
    world(state, hosts, scope={"include": ["10.10.10.10"], "exclude": []})


lab("nmap-enumerate-open-ports",
    title="web01 Is Approved for Ports 22, 80 and 443: What Else Listens?",
    ticket=("The CMDB approves exactly three listening TCP ports on web01 (10.10.10.10): 22, 80 and 443. A default nmap scan only "
            "covers the 1000 most common ports, and the security team does not trust it. Prove what web01 really listens on and "
            "report anything that is not approved. Only web01 is in scope."),
    setup=_setup_ports,
    tasks=[
        ("full", "Scan every TCP port of web01 (1-65535), not just the default top ports",
         "-p- (or -p 1-65535) scans all 65,535 ports. -T5 is faster but can read a lossy listener as filtered; -T4 is a safe default on a LAN.",
         lambda s: any_scan(s, lambda e: covers_all(e, "tcp", [1, 6379, 65535]) and answered(e, "10.10.10.10") and "ping" not in e["kinds"],
                            "no scan of the full 1-65535 TCP range of 10.10.10.10 yet")),
        ("find", "Your scans show the one open port that is not on the approved list",
         "Read the PORT table. Anything open that is not 22, 80 or 443 is the finding. Rerun more slowly if a port looks like it is missing.",
         lambda s: ((True, "") if port_obs(s, "10.10.10.10", "tcp", 6379, "open") else
                    (False, "no scan has shown an unapproved open port on web01 yet. The default scan checks only ~1000 ports; the listener is elsewhere"))),
        ("finding", "Record the unapproved listener as a finding (host, port, service, risk)",
         "Use Record finding: the host, the port, tcp, open, the service name, and a risk rating that fits what that service exposes.",
         finding_task(issue("10.10.10.10", 6379, services=("redis",), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.10", 6379, services=("redis",), risks=("high", "critical")),
            issue("10.10.10.10", 3306, services=("mysql",), risks=("informational", "low"), state="filtered", optional=True)],
    limitations=["Whether a fast -T5 scan loses a listener is modelled as a per-port flag; real loss depends on the network path."])


# ---------------------------------------------------------------------------
# 3. Service/version detection: a mislabelled service
# ---------------------------------------------------------------------------

def _setup_versions(state):
    hosts = [_linux("10.10.10.50", "jump02.lab.local", "00:0c:29:3a:11:32",
                    [port(22, "open", "ssh", "8.2p1", "OpenSSH", extra="Ubuntu Linux; protocol 2.0"),
                     port(80, "open", "http", "1.18.0", "nginx", extra="Ubuntu"),
                     port(443, "open", "ssh", "7.4", "OpenSSH", extra="protocol 2.0", data={"banner": "SSH-2.0-OpenSSH_7.4"})])]
    world(state, hosts, scope={"include": ["10.10.10.50"], "exclude": []})


lab("nmap-service-version-detection",
    title="jump02: Port 443 Is Open, but Is It HTTPS?",
    ticket=("A firewall review shows 10.10.10.50 (jump02) accepting TCP 22, 80 and 443. Policy says SSH is reachable on port 22 "
            "through the bastion only. A plain scan labels each port by its registered NUMBER, which proves nothing about what is "
            "really listening. Find out what each port is and report any policy breach. Only jump02 is in scope."),
    setup=_setup_versions,
    tasks=[
        ("ports", "Run a port scan of jump02's three ports and see how nmap names them",
         "nmap -p 22,80,443 10.10.10.50 prints a SERVICE column taken from the port number alone.",
         lambda s: any_scan(s, lambda e: not e["version"] and covers_all(e, "tcp", [22, 80, 443])
                            and (hev(e, "10.10.10.50").get("ports") or {}).get("tcp/443", {}).get("state") == "open",
                            "no plain port scan (without -sV) has shown how nmap names jump02's ports yet")),
        ("sv", "Run service/version detection (-sV) so the real service on every open port is identified",
         "Add -sV. It talks to each open port and matches the reply against known services.",
         lambda s: ((True, "") if port_obs(s, "10.10.10.50", "tcp", 443, "open", versioned=True) else
                    (False, "port 443 has not been version-scanned yet (add -sV)"))),
        ("recognise", "Your -sV output shows a port whose real service is not what its number suggests",
         "Compare the SERVICE and VERSION columns of every port against what its number suggests.",
         lambda s: (lambda o: (True, "") if o and o.get("service") == "ssh" else (False, "the version scan has not yet shown a port whose real service differs from its number"))(
             port_obs(s, "10.10.10.50", "tcp", 443, "open", versioned=True))),
        ("finding", "Record the policy breach as a finding with the real service and a risk rating",
         "Record the host, the port, tcp, open, the service you identified (not the one the port number implies) and a risk rating.",
         finding_task(issue("10.10.10.50", 443, services=("ssh", "openssh"), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.50", 443, services=("ssh", "openssh"), risks=("high", "critical"))],
    limitations=["Service recognition is modelled per port (a product and a minimum probe intensity); nmap's real probe database is far larger."])


# ---------------------------------------------------------------------------
# 4. OS detection
# ---------------------------------------------------------------------------

def _setup_os(state):
    h = host("10.10.10.30", "fs01.lab.local", "00:0c:29:3a:11:1e", "Microsoft Corp.", "Microsoft Windows Server 2008 R2 SP1", "windows",
             [port(135, "open", "msrpc", "", "Microsoft Windows RPC"), port(139, "open", "netbios-ssn", "", "Microsoft Windows netbios-ssn"),
              port(445, "open", "microsoft-ds", "", "Microsoft Windows Server 2008 R2 - 2012 microsoft-ds"),
              port(3389, "open", "ms-wbt-server", "", "Microsoft Terminal Services")],
             os_broad=["Microsoft Windows 7 or Server 2008 R2", "Microsoft Windows Vista SP2 or Server 2008", "Microsoft Windows 10 1607"],
             device_type="general purpose")
    world(state, [h], scope={"include": ["10.10.10.30"], "exclude": []})


lab("nmap-os-fingerprint",
    title="fs01 Is Recorded as Windows Server 2019: Verify the OS",
    ticket=("The asset register says fs01 (10.10.10.30) runs Windows Server 2019. The patching team suspects it is much older. "
            "Fingerprint its operating system with nmap and, if the register is wrong, report the real OS. OS detection sends "
            "raw packets, and nmap's own documentation says it needs at least one open and one closed TCP port to be reliable. "
            "Only fs01 is in scope."),
    setup=_setup_os,
    tasks=[
        ("os-scan", "Run OS detection as root against fs01 (sudo nmap -O)",
         "-O needs raw sockets, so it needs sudo. Without root nmap refuses to run it.",
         lambda s: any_scan(s, lambda e: e["os"] and e["sudo"] and hev(e, "10.10.10.30").get("os") is not None,
                            "no OS detection run as root against 10.10.10.30 yet")),
        ("reliable", "Get a reliable fingerprint: a scan that found at least one open and one closed TCP port",
         "A scan of only open ports (e.g. -p 445) cannot give a reliable match. Add a port that is closed, or scan a wider range such as 1-1024.",
         lambda s: any_scan(s, lambda e: (hev(e, "10.10.10.30").get("os") or {}).get("reliable") is True,
                            "the OS fingerprints so far are unreliable: nmap needs an open and a closed port to compare")),
        ("finding", "Record the real operating system as a host-level finding (risk high or critical: it is end of life)",
         "Use Record finding with no port: host 10.10.10.30, a service/OS text that names the real Windows version, and a risk rating.",
         finding_task(issue("10.10.10.30", None, services=("2008",), risks=("high", "critical"), label="the end-of-life OS on 10.10.10.30"))),
    ],
    issues=[issue("10.10.10.30", None, services=("2008",), risks=("high", "critical"))],
    limitations=["The fingerprint is a stored answer for the host, released only when the scan meets nmap's documented open+closed-port condition."])


# ---------------------------------------------------------------------------
# 5. Firewall rule inference from filtered / closed patterns
# ---------------------------------------------------------------------------

_DB_PORTS = [22, 1433, 3306, 5432]


def _setup_fw(state):
    db = _linux("10.10.10.20", "db01.lab.local", "00:0c:29:3a:11:14",
                [port(22, "open", "ssh", "9.2p1", "OpenSSH"), port(5432, "open", "postgresql", "15.3", "PostgreSQL DB")],
                fw={"icmp": "allow", "stateful": False,
                    "tcp": {"default": "allow", "5432": {"allow_from": ["10.10.10.21"], "else": "drop"}, "1433": "reject"}})
    world(state, [db], scope={"include": ["10.10.10.20"], "exclude": []})


def _t_reason(state):
    return any_scan(state, lambda e: e["reason"] and covers_all(e, "tcp", _DB_PORTS) and "ack" not in e["kinds"] and "A" not in e["kinds"]
                    and (hev(e, "10.10.10.20").get("ports") or {}).get("tcp/5432"), "no --reason scan of ports 22,1433,3306,5432 on db01 yet")


def _t_ack(state):
    return any_scan(state, lambda e: "A" in e["kinds"] and e["sudo"] and covers_all(e, "tcp", _DB_PORTS)
                    and (hev(e, "10.10.10.20").get("ports") or {}).get("tcp/5432"), "no ACK scan (sudo nmap -sA) of those ports yet")


lab("nmap-fix-blocked-syn-scan",
    title="db01: Which Database Ports Are Blocked and Which Are Just Not Listening?",
    ticket=("The DB tier policy: db01 (10.10.10.20) must only accept PostgreSQL (5432) from app01 (10.10.10.21). Your scan from the "
            "corporate LAN shows odd results. For the audit, work out for ports 22, 1433, 3306 and 5432 which are blocked by the "
            "packet filter and which simply have no listener, and attach two pieces of evidence: a scan that shows nmap's reason "
            "for each state, and an ACK scan that maps the filter. Only db01 is in scope."),
    setup=_setup_fw,
    tasks=[
        ("reason", "Run a SYN or connect scan of ports 22,1433,3306,5432 with --reason so each state shows why",
         "--reason adds a REASON column: reset/conn-refused (a RST came back: closed), no-response (a drop) or admin-prohibited (an ICMP reject).",
         _t_reason),
        ("ack", "Run an ACK scan (sudo nmap -sA) of the same ports to map which ones the filter touches",
         "-sA only separates filtered from unfiltered. unfiltered means an RST came back, whether or not anything listens.",
         _t_ack),
        ("blocked-pg", "Record 5432/tcp as filtered (blocked by the packet filter), service postgresql, low risk",
         "5432 is an open PostgreSQL listener hidden by a drop rule for the scanner's address. Filtered is the state you saw, so record that state.",
         finding_task(issue("10.10.10.20", 5432, services=("postgresql", "postgres"), risks=("informational", "low"), state="filtered"))),
        ("blocked-ms", "Record 1433/tcp as filtered by a reject rule, service ms-sql-s, low risk",
         "1433 answers with an ICMP admin-prohibited, which nmap also reports as filtered.",
         finding_task(issue("10.10.10.20", 1433, services=("ms", "mssql", "sql"), risks=("informational", "low"), state="filtered"))),
    ],
    issues=[issue("10.10.10.20", 5432, services=("postgresql", "postgres"), risks=("informational", "low"), state="filtered"),
            issue("10.10.10.20", 1433, services=("ms", "mssql", "sql"), risks=("informational", "low"), state="filtered"),
            issue("10.10.10.20", 3306, services=("mysql",), risks=("informational", "low"), state="closed", optional=True)],
    limitations=["The packet filter is a rule table (allow, drop, reject, allow-from-source); real firewalls also rate-limit, log and rewrite."])


# ---------------------------------------------------------------------------
# 6. UDP scanning: open|filtered, slowness, -sV
# ---------------------------------------------------------------------------

def _setup_udp(state):
    h = _linux("10.10.10.53", "dns01.lab.local", "00:0c:29:3a:11:35",
               [port(22, "open", "ssh", "8.4p1", "OpenSSH"),
                port(53, "open", "domain", "9.11.4", "ISC BIND", proto="udp", replies=True),
                port(123, "open", "ntp", "v4", "NTP", proto="udp", replies=True),
                port(161, "open", "snmp", "public", "SNMPv1 server", proto="udp", replies=False,
                     data={"snmp": {"enterprise": "net-snmp", "descr": "Linux dns01 5.15", "community": "public"}})])
    world(state, [h], scope={"include": ["10.10.10.53"], "exclude": []}, budget=600)


lab("nmap-udp-scan",
    title="dns01: UDP Services Nobody Inventoried",
    ticket=("The network team owns dns01 (10.10.10.53) for DNS and NTP. A TCP scan shows only SSH. Check its UDP side and report "
            "anything unexpected. Warning from the change calendar: you have a 10-minute scan window. Linux rate-limits the ICMP "
            "'port unreachable' replies a UDP scan relies on, so a default 1000-port UDP scan of one host takes far longer than that. "
            "Only dns01 is in scope."),
    setup=_setup_udp,
    tasks=[
        ("udp-scan", "Run a UDP scan as root that covers ports 53, 123 and 161 (sudo nmap -sU)",
         "UDP scans need raw sockets. Pick the ports with -p 53,123,161 or --top-ports 20 so the scan finishes inside the window.",
         lambda s: any_scan(s, lambda e: "U" in e["kinds"] and e["sudo"] and covers_all(e, "udp", [53, 123, 161]) and answered(e, "10.10.10.53")
                            and (hev(e, "10.10.10.53").get("ports") or {}).get("udp/161", {}).get("state") == "open|filtered",
                            "no UDP scan as root of 53, 123 and 161 yet that shows the ambiguous open|filtered result (run it without -sV first)")),
        ("resolve", "Resolve the open|filtered UDP result with service/version detection (-sU -sV)",
         "UDP silence is ambiguous: open|filtered means no reply, which is true of both an open service that ignores nmap's probe and a drop. -sV sends service-specific probes.",
         lambda s: (lambda o: (True, "") if o and o.get("state") == "open" and o.get("versioned") else (False, "no open|filtered UDP port has been resolved by -sV yet"))(
             port_obs(s, "10.10.10.53", "udp", 161, "open", versioned=True))),
        ("finding", "Record the UDP service you resolved as a finding: its name, the state and a risk rating for what it exposes",
         "Record host, port, udp, open, the service you identified and a risk rating for what it exposes.",
         finding_task(issue("10.10.10.53", 161, proto="udp", services=("snmp", "snmpv1"), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.53", 161, proto="udp", services=("snmp", "snmpv1"), risks=("high", "critical")),
            issue("10.10.10.53", 53, proto="udp", services=("domain", "dns", "bind"), risks=("informational", "low"), optional=True),
            issue("10.10.10.53", 123, proto="udp", services=("ntp",), risks=("informational", "low"), optional=True)],
    limitations=["Which UDP services answer nmap's built-in payloads is modelled per service, not read from nmap-payloads; "
                 "ICMP rate limiting is a per-closed-port cost of one modelled second."])
