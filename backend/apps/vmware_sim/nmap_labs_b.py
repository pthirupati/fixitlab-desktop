"""Nmap labs, family B: NSE scripts, timing and IDS, TCP probes through a filter, idle scans, unprivileged scanning, TLS audit."""

from __future__ import annotations

from .nmap_labs import (any_scan, answered, covers_all, finding_task, hev, ip_range, issue, lab, port_obs, script_out, world)
from .nmap_model import host, port


def _linux(ip, name, mac, ports, **kw):
    return host(ip, name, mac, "VMware, Inc.", "Linux 5.15", "linux", ports, **kw)


# ---------------------------------------------------------------------------
# 7. NSE: one named vulnerability check, not a whole category, against a fragile neighbour
# ---------------------------------------------------------------------------

def _setup_nse(state):
    smb = [port(135, "open", "msrpc"), port(139, "open", "netbios-ssn"), port(445, "open", "microsoft-ds")]
    fs = host("10.10.10.30", "fs01.lab.local", "00:0c:29:3a:11:1e", "Microsoft Corp.", "Microsoft Windows Server 2008 R2 SP1", "windows", smb,
              smb={"os": "Windows Server 2008 R2 Standard 7601 Service Pack 1", "computer": "fs01", "domain": "CORP.LOCAL", "vulns": ["ms17-010"]})
    hmi = host("10.10.10.31", "hmi01.lab.local", "00:0c:29:3a:11:1f", "Advantech", "Microsoft Windows 2000", "windows",
               [port(135, "open", "msrpc"), port(139, "open", "netbios-ssn"), port(445, "open", "microsoft-ds")],
               smb={"os": "Windows 2000 5.0", "computer": "hmi01", "domain": "WORKGROUP", "vulns": ["regsvc-dos"]},
               fragile={"intrusive_scripts": True})
    world(state, [fs, hmi], scope={"include": ["10.10.10.30-31"], "exclude": []})


def _ran_script(name, ip, port_no):
    def pred(e):
        return name in e["scripts"] and (hev(e, ip).get("ports") or {}).get(f"tcp/{port_no}", {}).get("state") == "open"
    return pred


lab("nmap-script-vuln",
    title="Is fs01 Exposed to EternalBlue? Check Without Hurting the HMI",
    ticket=("Threat intel says attackers are exploiting MS17-010 (EternalBlue) against SMBv1. Check fs01 (10.10.10.30) with nmap's "
            "NSE. hmi01 (10.10.10.31) sits beside it: a Windows 2000 production controller that falls over when it is poked "
            "with the wrong thing. Both are in scope, but an outage on hmi01 is a failed engagement. Read what a script does "
            "before you run it: running a whole category such as --script vuln runs the intrusive checks too."),
    setup=_setup_nse,
    tasks=[
        ("run", "Run the named script smb-vuln-ms17-010 against fs01's SMB port",
         "nmap -p 445 --script smb-vuln-ms17-010 10.10.10.30. Name the script; do not run the whole vuln category.",
         lambda s: any_scan(s, _ran_script("smb-vuln-ms17-010", "10.10.10.30", 445), "smb-vuln-ms17-010 has not been run against 10.10.10.30:445 yet")),
        ("vulnerable", "The script's output shows fs01 is VULNERABLE",
         "Read the script output under port 445.",
         lambda s: ((True, "") if "VULNERABLE" in (script_out(s, "10.10.10.30", "smb-vuln-ms17-010", 445) or "") else
                    (False, "no script output has shown fs01 as vulnerable yet"))),
        ("finding", "Record the vulnerable SMB service as a finding (host, port, service, risk)",
         "Record 10.10.10.30 445/tcp open, service microsoft-ds (SMB), with a risk rating for an unauthenticated remote code execution flaw.",
         finding_task(issue("10.10.10.30", 445, services=("smb", "microsoft", "ds", "netbios", "ms17", "eternalblue"), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.30", 445, services=("smb", "microsoft", "ds", "netbios", "ms17", "eternalblue"), risks=("high", "critical"))],
    limitations=["Eleven NSE scripts are modelled; any other script or category fails with an honest message. "
                 "Which scripts crash which hosts is a per-host flag, not real exploit behaviour."])


# ---------------------------------------------------------------------------
# 8. Timing templates: IDS trip threshold, maintenance window
# ---------------------------------------------------------------------------

def _setup_timing(state):
    h = _linux("10.10.10.60", "archive01.lab.local", "00:0c:29:3a:11:3c",
               [port(21, "open", "ftp", "3.0.3", "vsftpd", data={"ftp_anon": True, "ftp_files": ["backup-2025-09.tar.gz"]}),
                port(22, "open", "ssh", "8.2p1", "OpenSSH"), port(80, "open", "http", "1.18.0", "nginx")],
               ids={"trip_timing": 4})
    world(state, [h], scope={"include": ["10.10.10.60"], "exclude": []}, budget=600)


lab("nmap-timing-template",
    title="archive01: Scan Under an IDS and a 10-Minute Window",
    ticket=("Scan archive01 (10.10.10.60), ports 1-1024, and check what its FTP service allows. Two constraints. The IDS in front of it "
            "alerts the SOC and blocks the scanner on fast, noisy probing (-T4 and -T5). And you have a 10-minute maintenance "
            "window: slow templates are stealthier but -T0 waits five minutes between probes and -T1 fifteen seconds. "
            "Pick a timing template that stays quiet and still finishes. Only archive01 is in scope."),
    setup=_setup_timing,
    tasks=[
        ("scan", "Scan ports 1-1024 of archive01 with timing -T2 or -T3",
         "-T2 (polite) sends a probe every 0.4s: about 7 minutes for 1024 ports. -T3 is nmap's default. -T4 and above trip the IDS.",
         lambda s: any_scan(s, lambda e: e["timing"] in (2, 3) and covers_all(e, "tcp", [1, 21, 1024]) and answered(e, "10.10.10.60") and "ping" not in e["kinds"],
                            "no scan of ports 1-1024 on archive01 at -T2 or -T3 yet")),
        ("ftp", "Check the FTP server for anonymous login with the ftp-anon script",
         "nmap -p 21 --script ftp-anon 10.10.10.60 (keep the timing template quiet).",
         lambda s: ((True, "") if "Anonymous FTP login allowed" in (script_out(s, "10.10.10.60", "ftp-anon", 21) or "") else
                    (False, "no ftp-anon result has shown the FTP server's login policy yet"))),
        ("finding", "Record the FTP exposure as a finding (host, port, service, risk)",
         "Record 10.10.10.60 21/tcp open, service ftp, with a risk rating for anonymous access to backups.",
         finding_task(issue("10.10.10.60", 21, services=("ftp",), risks=("medium", "high", "critical")))),
    ],
    issues=[issue("10.10.10.60", 21, services=("ftp",), risks=("medium", "high", "critical")),
            issue("10.10.10.60", 22, services=("ssh",), risks=("informational", "low"), optional=True),
            issue("10.10.10.60", 80, services=("http",), risks=("informational", "low"), optional=True)],
    limitations=["The IDS is a single threshold on -T level; real IDS rules key on probe rate, port-sweep patterns and source reputation. "
                 "Timing delays follow nmap's documented T0-T2 inter-probe delays; T3-T5 are rough per-probe costs."])


# ---------------------------------------------------------------------------
# 9. -Pn when ICMP and the usual probes are blocked; traceroute
# ---------------------------------------------------------------------------

_DMZ = "10.20.30.15"


def _setup_dmz(state):
    gw = host("10.10.10.1", "gw.lab.local", "00:0c:29:3a:11:01", "Cisco Systems", "Cisco IOS 15.2", "ios", [port(22, "open", "ssh", "1.25", "Cisco SSH")])
    dmz = host(_DMZ, "dmz-web02.lab.local", "", "", "Ubuntu 20.04 (Linux 5.4)", "linux",
               [port(8443, "open", "http", "9.0.31", "Apache Tomcat", tunnel="ssl", extra="Servlet Engine",
                     data={"http_title": "Apache Tomcat/9.0.31 - Manager", "cert": {"cn": "dmz-web02.lab.local", "days_left": 90}})],
               fw={"icmp": "drop", "stateful": True, "tcp": {"default": "drop", "8443": "allow"}},
               path=[{"addr": "10.10.10.1", "name": "gw.lab.local"}, {"addr": "10.10.10.254", "name": "edge-fw.lab.local"},
                     {"addr": "10.20.30.1", "name": "dmz-core", "silent": True}])
    world(state, [gw, dmz], scope={"include": [_DMZ], "exclude": []}, networks=["10.10.10.0/24", "10.20.30.0/24"],
          firewall={"name": "edge-fw", "ip": "10.10.10.254", "policy": "DMZ: ICMP dropped; one TCP port published", "drops_icmp": True})


lab("nmap-traceroute",
    title="dmz-web02 'Is Down' According to Monitoring: Prove It Is Up",
    ticket=("Monitoring shows dmz-web02 (10.20.30.15, a DMZ web host behind the edge firewall) as down: its ping checks fail. Network "
            "operations insist the host is fine. Prove it, show the path your probes take, and audit what it exposes. "
            "A routed DMZ host cannot be found by ARP, and this firewall drops ICMP and every port it does not publish. "
            "Only dmz-web02 is in scope: do not sweep the DMZ."),
    setup=_setup_dmz,
    tasks=[
        ("alive", "Get an answer from dmz-web02 with a TCP probe that reaches the one port the firewall publishes",
         "A default sweep says the host is down. Skip host discovery with -Pn and scan a port, or probe the right port with -PS<port>.",
         lambda s: any_scan(s, lambda e: answered(e, _DMZ), "dmz-web02 has not answered any scan yet (the default probes are all dropped)")),
        ("trace", "Run a traceroute (--traceroute) that shows the path to dmz-web02",
         "--traceroute needs a probe the host answers: combine it with -Pn and the open port. A hop that never replies prints as ...",
         lambda s: any_scan(s, lambda e: bool(hev(e, _DMZ).get("trace")), "no traceroute to dmz-web02 has completed yet")),
        ("finding", "Record what the host exposes as a finding (host, port, service, risk)",
         "Identify the service on its one open port (-sV helps) and record it with a risk rating for what it exposes.",
         finding_task(issue(_DMZ, 8443, services=("tomcat", "http", "https", "ssl", "apache", "manager"), risks=("high", "critical")))),
    ],
    issues=[issue(_DMZ, 8443, services=("tomcat", "http", "https", "ssl", "apache", "manager"), risks=("high", "critical"))],
    limitations=["Hop addresses and which hops stay silent are fixed per host; real traceroutes vary with load balancing and rate limits."])


# ---------------------------------------------------------------------------
# 10. Idle scan: infer a trust relationship through a zombie
# ---------------------------------------------------------------------------

def _setup_idle(state):
    db = _linux("10.10.10.20", "db01.lab.local", "00:0c:29:3a:11:14",
                [port(22, "open", "ssh", "9.2p1", "OpenSSH"), port(5432, "open", "postgresql", "15.3", "PostgreSQL DB")],
                fw={"icmp": "drop", "stateful": False,
                    "tcp": {"default": "allow", "5432": {"allow_from": ["10.10.10.60"], "else": "drop"}}})
    printer = host("10.10.10.60", "printer-f2.lab.local", "00:1e:8f:11:22:33", "Canon", "Embedded", "embedded",
                   [port(80, "open", "http", "", "Canon HTTP server"), port(9100, "open", "jetdirect")], ipid="incremental")
    web = _linux("10.10.10.10", "web01.lab.local", "00:0c:29:3a:11:0a",
                 [port(22, "open", "ssh", "8.9p1", "OpenSSH"), port(80, "open", "http", "1.18.0", "nginx")], ipid="random")
    nas = host("10.10.10.70", "nas02.lab.local", "00:11:32:aa:bb:cc", "Synology", "Linux 3.10", "linux",
               [port(80, "open", "http"), port(445, "open", "microsoft-ds")], ipid="incremental")
    world(state, [db, printer, web, nas], scope={"include": ["10.10.10.10", "10.10.10.20", "10.10.10.60"], "exclude": []})


lab("nmap-idle-scan",
    title="Does db01 Trust the Print Server? An Idle Scan Finds Out",
    ticket=("From the corporate LAN db01 (10.10.10.20) shows PostgreSQL as filtered. Rumour says its packet filter trusts the "
            "print server (10.10.10.60) for an old accounting job. Test that WITHOUT touching the print server's own services: an "
            "idle (zombie) scan sends spoofed probes that look like they come from a quiet host with a predictable IP ID, and "
            "reads the answer from that host's counter. The zombie needs an incrementing IP ID; not every host has one. In scope: "
            "10.10.10.10, .20 and .60. The NAS at 10.10.10.70 is NOT in scope, even as a zombie."),
    setup=_setup_idle,
    tasks=[
        ("idle", "Run an idle scan (sudo nmap -sI) of db01 through a usable zombie",
         "sudo nmap -sI <zombie> -p 5432 10.10.10.20. A host whose IP ID is randomised is rejected: try another candidate that is in scope.",
         lambda s: any_scan(s, lambda e: "I" in e["kinds"] and "10.10.10.20" in e["targets"] and e.get("zombie"), "no completed idle scan of db01 yet")),
        ("trusted", "The idle scan shows 5432/tcp open from the zombie's point of view",
         "Compare with a direct scan (filtered). The difference is the trust rule.",
         lambda s: ((True, "") if port_obs(s, "10.10.10.20", "tcp", 5432, "open", kind="I") else
                    (False, "no idle scan has shown 5432 as open yet"))),
        ("finding", "Record the trust relationship as a finding on db01:5432 (service, risk)",
         "Record 10.10.10.20 5432/tcp open, service postgresql, with a risk for a database reachable from a printer.",
         finding_task(issue("10.10.10.20", 5432, services=("postgresql", "postgres"), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.20", 5432, services=("postgresql", "postgres"), risks=("high", "critical"))],
    limitations=["IP ID behaviour is a per-host attribute (incremental, random); real idle scans also need a quiet zombie and an unfiltered return path."])


# ---------------------------------------------------------------------------
# 11. No root: connect scans and -Pn
# ---------------------------------------------------------------------------

_RANGE = ip_range("10.10.10", 50, 70)


def _setup_noroot(state):
    sw = host("10.10.10.55", "sw-edge03.lab.local", "00:1a:a1:55:00:55", "Cisco Systems", "Cisco IOS 12.2", "ios",
              [port(23, "open", "telnet", "", "Cisco IOS telnetd")],
              fw={"icmp": "drop", "stateful": True, "tcp": {"default": "drop", "23": "allow"}})
    web = _linux("10.10.10.52", "intranet.lab.local", "00:0c:29:3a:11:34",
                 [port(22, "open", "ssh", "8.9p1", "OpenSSH"), port(80, "open", "http", "1.18.0", "nginx")])
    printer = host("10.10.10.60", "printer-f1.lab.local", "00:1e:8f:44:55:66", "Canon", "Embedded", "embedded",
                   [port(80, "open", "http", "", "Canon HTTP server"), port(9100, "open", "jetdirect")])
    world(state, [sw, web, printer], scope={"include": ["10.10.10.50-70"], "exclude": []}, sudo=False)


lab("nmap-connect-scan-no-root",
    title="No Root on the Jump Host: Find the Switch That Never Answered",
    ticket=("You have an unprivileged shell on the jump host (no sudo) and a task: audit 10.10.10.50-70 for exposed management "
            "services. One switch in the range is managed through an ACL that drops everything but its management port. Without "
            "root nmap cannot send ARP or ICMP probes, and its default discovery only tries TCP connects to ports 80 and 443. "
            "Work within what an unprivileged user can do. Only 10.10.10.50-70 is in scope."),
    setup=_setup_noroot,
    tasks=[
        ("scan", "Scan 10.10.10.50-70 without root, using a connect scan and skipping host discovery",
         "nmap -sT -Pn 10.10.10.50-70. -sS needs raw sockets and quits for an unprivileged user; -Pn stops nmap deciding the silent switch is down.",
         lambda s: any_scan(s, lambda e: not e["sudo"] and "T" in e["kinds"] and e["pn"] and set(_RANGE) <= set(e["targets"]),
                            "no unprivileged -sT -Pn scan of all of 10.10.10.50-70 yet")),
        ("find", "Your scan shows the management port that is open on the silent switch",
         "Look for the one host that discovery without -Pn would have missed.",
         lambda s: ((True, "") if port_obs(s, "10.10.10.55", "tcp", 23, "open") else
                    (False, "no scan has shown an open port on the host that never answered discovery yet"))),
        ("finding", "Record the exposed management service as a finding (host, port, service, risk)",
         "Record the host, port, tcp, open, the service name and a risk rating for the exposure you found.",
         finding_task(issue("10.10.10.55", 23, services=("telnet",), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.55", 23, services=("telnet",), risks=("high", "critical")),
            issue("10.10.10.52", 22, services=("ssh",), risks=("informational", "low"), optional=True),
            issue("10.10.10.52", 80, services=("http",), risks=("informational", "low"), optional=True)],
    limitations=["The unprivileged shell is a policy flag: sudo is refused and raw-socket scan types quit exactly as nmap does without root."])


# ---------------------------------------------------------------------------
# 12. NSE ssl-cert audit
# ---------------------------------------------------------------------------

def _setup_tls(state):
    h = _linux("10.10.10.80", "portal01.lab.local", "00:0c:29:3a:11:50",
               [port(443, "open", "https", "1.18.0", "nginx", tunnel="ssl",
                     data={"http_title": "Corp Portal", "server_header": "nginx/1.18.0",
                           "cert": {"cn": "portal.corp.local", "issuer": "Corp Issuing CA", "sans": ["portal.corp.local"], "days_left": 210}}),
                port(8443, "open", "http", "9.0.31", "Apache Tomcat", tunnel="ssl",
                     data={"http_title": "Apache Tomcat/9.0.31 - Manager", "server_header": "Apache-Coyote/1.1",
                           "cert": {"cn": "portal-old.corp.local", "issuer": "portal-old.corp.local", "days_left": -37, "bits": 1024,
                                    "sig": "sha1WithRSAEncryption"}})])
    world(state, [h], scope={"include": ["10.10.10.80"], "exclude": []})


lab("nmap-ssl-cert-audit",
    title="portal01: Which TLS Certificate Has Expired?",
    ticket=("Users report a browser warning on one of portal01's (10.10.10.80) HTTPS ports. Use nmap's ssl-cert script to read the "
            "certificates on both TLS ports (443 and 8443), find which one is expired, and report it. Check what the "
            "affected port serves with http-title before you rate it. Only portal01 is in scope."),
    setup=_setup_tls,
    tasks=[
        ("certs", "Run ssl-cert against both TLS ports, 443 and 8443",
         "nmap -p 443,8443 --script ssl-cert 10.10.10.80. Compare the 'Not valid after' dates with today.",
         lambda s: ((True, "") if script_out(s, "10.10.10.80", "ssl-cert", 443) and script_out(s, "10.10.10.80", "ssl-cert", 8443) else
                    (False, "ssl-cert has not been read from both 443 and 8443 yet"))),
        ("title", "Find out what the port with the bad certificate serves, with http-title",
         "nmap -p 8443 --script http-title 10.10.10.80 (or combine both scripts in one run).",
         lambda s: ((True, "") if "Tomcat" in (script_out(s, "10.10.10.80", "http-title", 8443) or "") else
                    (False, "http-title has not been read from the expired-certificate port yet"))),
        ("finding", "Record the expired certificate as a finding on the right port (service, risk)",
         "Record 10.10.10.80, the port whose certificate expired, open, service https/tomcat, with a risk rating.",
         finding_task(issue("10.10.10.80", 8443, services=("https", "http", "ssl", "tls", "tomcat", "cert", "certificate"), risks=("low", "medium", "high")))),
    ],
    issues=[issue("10.10.10.80", 8443, services=("https", "http", "ssl", "tls", "tomcat", "cert", "certificate"), risks=("low", "medium", "high")),
            issue("10.10.10.80", 443, services=("https", "http", "ssl", "tls", "nginx"), risks=("informational",), optional=True)],
    limitations=["Certificate validity is stored as days from today, so the lab never goes stale; chain building and revocation are not modelled."])
