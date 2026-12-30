"""Graded Nmap audit labs composed from independent exposures (see `practice_combo`).

Each fault plants one host with one exposure that needs its own scanning technique. A task is complete only when a scan
the learner ran shows the evidence AND the finding is recorded correctly; the shared Nmap constraints (scope, no false
findings, no incidents) apply to the whole lab.
"""

from __future__ import annotations

from . import practice_combo as pc
from .nmap_labs import (LABS, LAB_LIMITS, any_scan, finding_task, findings_correct, hev, issue, no_incidents, port_obs, scope_clean,
                        script_out, within_budget, world)
from .nmap_model import host, port

POOL: dict[str, pc.Fault] = {}
ISSUES: dict[str, dict] = {}


def _ip(n: int) -> str:
    return f"10.10.10.{n}"


def _ssh():
    return port(22, "open", "ssh", "9.2p1", "OpenSSH")


def _linux(n, name, ports, **kw):
    return host(_ip(n), f"{name}.lab.local", f"00:0c:29:3a:12:{n:02x}", "VMware, Inc.", "Linux 5.15", "linux", ports, **kw)


def _win(n, name, ports, os_name="Windows Server 2019", **kw):
    return host(_ip(n), f"{name}.lab.local", f"00:0c:29:3a:12:{n:02x}", "Microsoft Corp.", os_name, "windows", ports, **kw)


def _finding(n, risk, service, port_no=None, proto="tcp", state="open"):
    return ("finding", {"host": _ip(n), "port": port_no, "proto": proto, "state": state if port_no else None, "service": service, "risk": risk})


def F(key, n, short, symptom, task, look, cause, diag, scans, record, why, topics, make_host, evidence, iss):
    """`record` = (risk, service[, port, proto, state]); `evidence` = state -> bool."""
    fix = list(scans) + [_finding(n, *record)]
    where = _ip(n)
    want = f"{record[1]} on {where}" + (f" port {record[2]}/{record[3] if len(record) > 3 else 'tcp'}" if len(record) > 2 and record[2] else " (host level)")
    solution = (f"Run {' then '.join('`' + s + '`' for s in scans)}; record a finding for {want}, risk {record[0]}"
                + (f", state {record[4]}" if len(record) > 4 else "") + ".")

    def seed(state, make=make_host):
        state["_hosts"].append(make())

    def pred(state):
        if not evidence(state):
            return False, f"none of your scans has shown the evidence for {where} yet"
        return finding_task(iss)(state)

    ISSUES[key] = iss
    POOL[key] = pc.Fault(key=key, short=short, symptom=symptom, task=task, look=look, cause=cause, diag=diag, fix=fix, solution=solution,
                         why=why, seed=seed, pred=pred, topics=topics, res=(where,))


def _open(n, port_no, proto="tcp", versioned=None, service=None):
    def ev(state):
        o = port_obs(state, _ip(n), proto, port_no, "open", versioned=versioned)
        return bool(o) and (service is None or o.get("service") == service)
    return ev


def _script(n, name, port_no, text="", proto="tcp"):
    return lambda state: text in (script_out(state, _ip(n), name, port_no, proto) or "\0missing")


F("redis-hidden", 11, "an unapproved Redis listener on a high port",
  "cache01 (10.10.10.11) is approved for SSH only, yet an application team says something else there holds session data.",
  "Find and identify the unapproved listener on cache01 and report it",
  "The default scan only tries the 1000 commonest ports; cover all of them on 10.10.10.11, then identify what answers.",
  "A Redis server listens on 6390, outside the default port list and under no registered name.", "nmap -p- 10.10.10.11",
  ["nmap -p- -sV 10.10.10.11"], ("critical", "redis", 6390),
  "Only a full-range scan finds a service on an unusual port, and only version detection names it.",
  ("tcp", "scan", "service", "detection", "security", "output"),
  lambda: _linux(11, "cache01", [_ssh(), port(6390, "open", "redis", "6.0.16", "Redis key-value store")]),
  _open(11, 6390, versioned=True), issue(_ip(11), 6390, services=("redis",), risks=("high", "critical")))

F("ssh-on-web", 12, "SSH hiding on a web port",
  "jump03 (10.10.10.12) shows port 443 open; policy allows SSH only on port 22.",
  "Show what really listens on jump03 port 443 and report the policy breach",
  "The SERVICE column of a plain scan is guessed from the port number. Ask nmap to talk to the port.",
  "Port 443 runs a second SSH daemon, not HTTPS.", "nmap -sV -p 443 10.10.10.12",
  ["nmap -sV -p 22,443 10.10.10.12"], ("high", "ssh", 443),
  "A port number proves nothing about the service behind it.",
  ("service", "detection", "production", "firewall"),
  lambda: _linux(12, "jump03", [_ssh(), port(443, "open", "ssh", "7.4", "OpenSSH", extra="protocol 2.0")]),
  _open(12, 443, versioned=True, service="ssh"), issue(_ip(12), 443, services=("ssh", "openssh"), risks=("high", "critical")))

F("snmp-public", 13, "SNMP answering with a default community",
  "The switch management card 10.10.10.13 is supposed to expose nothing but SSH.",
  "Find the UDP management service on 10.10.10.13 and report it",
  "TCP scans never show UDP services. Scan the usual management UDP ports as root.",
  "An SNMP agent answers on udp/161 with the community `public`.", "sudo nmap -sU -p 123,161 10.10.10.13",
  ["sudo nmap -sU -sV -p 161 10.10.10.13"], ("high", "snmp", 161, "udp"),
  "UDP services are invisible to TCP scans and are often left with vendor defaults.",
  ("udp", "scan", "observability"),
  lambda: _linux(13, "swmgmt", [_ssh(), port(161, "open", "snmp", "2c", "net-snmp", proto="udp", replies=True,
                                              data={"snmp": {"enterprise": "net-snmp", "descr": "Linux swmgmt 5.15", "community": "public"}})]),
  _open(13, 161, proto="udp"), issue(_ip(13), 161, proto="udp", services=("snmp",), risks=("medium", "high", "critical")))

F("tftp-open", 14, "an exposed TFTP server",
  "The provisioning host 10.10.10.14 should no longer serve files now that imaging has finished.",
  "Prove whether a file transfer service still runs on 10.10.10.14 and report it",
  "TFTP is a UDP service. Scan udp/69 as root.",
  "A TFTP daemon is still listening on udp/69 with no authentication.", "sudo nmap -sU -p 69 10.10.10.14",
  ["sudo nmap -sU -sV -p 69 10.10.10.14"], ("high", "tftp", 69, "udp"),
  "TFTP has no authentication at all, so anyone can fetch boot files.",
  ("udp", "scan", "backup"),
  lambda: _linux(14, "prov01", [_ssh(), port(69, "open", "tftp", "0.17", "atftpd", proto="udp", replies=True)]),
  _open(14, 69, proto="udp"), issue(_ip(14), 69, proto="udp", services=("tftp",), risks=("medium", "high", "critical")))

F("ftp-anon", 15, "an FTP server that lets anonymous users in",
  "files01 (10.10.10.15) runs FTP for a vendor; audit asks whether it needs a login.",
  "Show whether anonymous login works on files01's FTP server and report it",
  "An NSE script tries the anonymous login for you and lists what it sees.",
  "The FTP server accepts anonymous logins and lists files.", "nmap -p 21 --script ftp-anon 10.10.10.15",
  ["nmap -p 21 --script ftp-anon 10.10.10.15"], ("high", "ftp", 21),
  "Anonymous FTP publishes files to anyone who can reach the port.",
  ("nse", "scripts", "integration", "safe"),
  lambda: _linux(15, "files01", [_ssh(), port(21, "open", "ftp", "3.0.3", "vsftpd", data={"ftp_anon": True, "ftp_files": ["payroll.csv"]})]),
  _script(15, "ftp-anon", 21, "Anonymous FTP login allowed"), issue(_ip(15), 21, services=("ftp", "vsftpd"), risks=("medium", "high", "critical")))

F("smb-ms17", 16, "a Windows host vulnerable to MS17-010",
  "win-legacy (10.10.10.16) shares files over SMB and missed several patch cycles.",
  "Check win-legacy for the MS17-010 SMB flaw and report it",
  "There is an NSE vulnerability script for exactly this advisory.",
  "SMBv1 on 445 is vulnerable to MS17-010 (CVE-2017-0143).", "nmap -p 445 --script smb-vuln-ms17-010 10.10.10.16",
  ["nmap -p 445 --script smb-vuln-ms17-010 10.10.10.16"], ("critical", "smb", 445),
  "An open port is normal for a file server; the unpatched protocol behind it is the exposure.",
  ("nse", "scripts", "security"),
  lambda: _win(16, "win-legacy", [port(135, "open", "msrpc"), port(445, "open", "microsoft-ds")],
               smb={"os": "Windows Server 2008 R2", "computer": "win-legacy", "vulns": ["ms17-010"]}),
  _script(16, "smb-vuln-ms17-010", 445, "VULNERABLE"), issue(_ip(16), 445, services=("smb", "microsoft", "ds"), risks=("high", "critical")))

F("eol-os", 17, "an end-of-life operating system",
  "The register calls app17 (10.10.10.17) a current Windows Server; the patch team doubts it.",
  "Fingerprint app17 reliably and report its real operating system",
  "OS detection needs root and at least one open and one closed port.",
  "app17 actually runs Windows Server 2008, which no longer receives fixes.", "sudo nmap -O -p 1-1024 10.10.10.17",
  ["sudo nmap -O -p 1-1024 10.10.10.17"], ("high", "Windows Server 2008"),
  "Stack fingerprinting is only trustworthy when nmap can compare an open and a closed port.",
  ("os", "detect", "production"),
  lambda: _win(17, "app17", [port(135, "open", "msrpc"), port(445, "open", "microsoft-ds")], os_name="Microsoft Windows Server 2008 R2 SP1"),
  lambda s: any(e["os"] and (hev(e, _ip(17)).get("os") or {}).get("reliable") is True for e in s.get("evidence") or []),
  issue(_ip(17), None, services=("2008",), risks=("high", "critical"), label="the end-of-life OS on 10.10.10.17"))

F("telnet-noping", 18, "Telnet on a host that ignores ping",
  "The controller at 10.10.10.18 never answers ping, so monitoring lists it as powered off.",
  "Show that 10.10.10.18 is up and report the clear-text login service it offers",
  "Do not trust ping. Tell nmap to skip host discovery or let ARP find the host, then look at port 23.",
  "The host drops ICMP and runs Telnet on tcp/23.", "nmap -Pn -p 22,23 10.10.10.18",
  ["nmap -Pn -sV -p 23 10.10.10.18"], ("high", "telnet", 23),
  "A host that filters ping is still up; Telnet sends passwords in clear text.",
  ("firewall", "timing", "safe"),
  lambda: _linux(18, "plc01", [port(23, "open", "telnet", "", "BusyBox telnetd")], icmp_blocked=True,
                 fw={"icmp": "drop", "tcp": {"default": "drop", "23": "allow"}, "stateful": True}),
  _open(18, 23), issue(_ip(18), 23, services=("telnet",), risks=("high", "critical")))

F("mongo-noauth", 19, "a MongoDB server with authentication disabled",
  "analytics01 (10.10.10.19) holds customer data in a document database.",
  "Show whether analytics01's database demands authentication and report it",
  "Scan the database port and let the MongoDB NSE script read the server status.",
  "MongoDB on 27017 answers without credentials.", "nmap -p 27017 --script mongodb-info 10.10.10.19",
  ["nmap -p 27017 --script mongodb-info 10.10.10.19"], ("critical", "mongodb", 27017),
  "A database open to the network without authentication is a data leak waiting to happen.",
  ("nse", "scripts", "automation"),
  lambda: _linux(19, "analytics01", [_ssh(), port(27017, "open", "mongod", "4.0.3", "MongoDB", data={"mongo": {"version": "4.0.3"}})]),
  _script(19, "mongodb-info", 27017, "authentication = disabled"), issue(_ip(19), 27017, services=("mongodb", "mongod", "mongo"), risks=("high", "critical")))

F("nfs-world", 20, "an NFS export open to everyone",
  "nas01 (10.10.10.20) exports backups over NFS.",
  "List nas01's NFS exports and report the one open to every client",
  "Run the showmount script against the NFS port.",
  "/srv/backups is exported to `*`.", "nmap -p 2049 --script nfs-showmount 10.10.10.20",
  ["nmap -p 111,2049 --script nfs-showmount 10.10.10.20"], ("high", "nfs", 2049),
  "An export with `*` as client list can be mounted by any host on the network.",
  ("nse", "scripts", "backup"),
  lambda: _linux(20, "nas01", [_ssh(), port(111, "open", "rpcbind", "2-4"), port(2049, "open", "nfs", "3-4", data={"nfs_exports": [["/srv/backups", "*"]]})]),
  _script(20, "nfs-showmount", 2049, "/srv/backups"), issue(_ip(20), 2049, services=("nfs",), risks=("high", "critical")))

F("cert-expired", 21, "an expired TLS certificate",
  "Users of the intranet on 10.10.10.21 get browser warnings.",
  "Read the certificate served by 10.10.10.21 and report the problem",
  "The ssl-cert script prints the subject and validity dates.",
  "The certificate on 443 expired weeks ago.", "nmap -p 443 --script ssl-cert 10.10.10.21",
  ["nmap -p 443 --script ssl-cert 10.10.10.21"], ("medium", "https certificate", 443),
  "Scanning can audit certificate validity across many hosts without a browser.",
  ("safe", "output", "integration", "nse"),
  lambda: _linux(21, "intra01", [_ssh(), port(443, "open", "https", "1.18.0", "nginx", tunnel="ssl", data={"cert": {"cn": "intra01.lab.local", "days_left": -30}})]),
  _script(21, "ssl-cert", 443, "Not valid after"), issue(_ip(21), 443, services=("https", "certificate", "tls", "ssl"), risks=("low", "medium", "high")))

F("admin-console", 22, "an administration console on an odd port",
  "build01 (10.10.10.22) is documented as a build agent with no web interface.",
  "Find the web page build01 serves, read its title and report it",
  "Scan all ports, identify the service, then ask for the page title.",
  "An administration console is served on 8888.", "nmap -p- -sV 10.10.10.22",
  ["nmap -sV -p- --script http-title 10.10.10.22"], ("high", "http admin console", 8888),
  "Management pages on unexpected ports are a common way in.",
  ("service", "detection", "nse", "output"),
  lambda: _linux(22, "build01", [_ssh(), port(8888, "open", "http", "2.0", "Jetty", data={"http_title": "Jenkins script console - no login"})]),
  _script(22, "http-title", 8888, "Jenkins"), issue(_ip(22), 8888, services=("http", "jenkins", "admin", "console"), risks=("medium", "high", "critical")))

F("vnc-open", 23, "a VNC desktop reachable from the LAN",
  "The kiosk 10.10.10.23 must only be managed locally.",
  "Find the remote desktop service on the kiosk and report it",
  "Check the common remote control ports and confirm the service.",
  "A VNC server listens on 5900.", "nmap -p 3389,5900 10.10.10.23",
  ["nmap -sV -p 5900 10.10.10.23"], ("high", "vnc", 5900),
  "Remote-desktop services hand over the whole screen to whoever guesses the password.",
  ("tcp", "scan", "safe"),
  lambda: _linux(23, "kiosk01", [port(5900, "open", "vnc", "3.8", "VNC")]),
  _open(23, 5900), issue(_ip(23), 5900, services=("vnc",), risks=("medium", "high", "critical")))

F("docker-api", 24, "an unprotected Docker API",
  "ci-runner (10.10.10.24) builds containers; only SSH is approved there.",
  "Find the container management port on ci-runner and report it",
  "It is above 1024 and not among the default ports: scan a full or explicit range and identify it.",
  "The Docker daemon listens without TLS on tcp/2375.", "nmap -p 2370-2380 -sV 10.10.10.24",
  ["nmap -p- -sV 10.10.10.24"], ("critical", "docker", 2375),
  "Anyone who reaches the Docker API can start a privileged container and own the host.",
  ("tcp", "scan", "automation", "security"),
  lambda: _linux(24, "ci-runner", [_ssh(), port(2375, "open", "docker", "24.0.2", "Docker REST API")]),
  _open(24, 2375, versioned=True), issue(_ip(24), 2375, services=("docker",), risks=("critical", "high")))

F("old-apache", 25, "an outdated web server release",
  "legacy-web (10.10.10.25) has not been rebuilt for years.",
  "Identify the exact web server release on legacy-web and report it",
  "Only version detection shows the release number.",
  "The host runs Apache httpd 2.2.15, long out of support.", "nmap -sV -p 80 10.10.10.25",
  ["nmap -sV -p 80 10.10.10.25"], ("high", "apache 2.2.15", 80),
  "Banner versions let you match hosts against vulnerability advisories.",
  ("service", "detection", "os", "detect"),
  lambda: _linux(25, "legacy-web", [_ssh(), port(80, "open", "http", "2.2.15", "Apache httpd")]),
  _open(25, 80, versioned=True), issue(_ip(25), 80, services=("apache",), risks=("medium", "high", "critical")))

F("fw-filtered", 26, "a database port hidden by a packet filter",
  "db26 (10.10.10.26) should filter PostgreSQL (5432) from everyone but the application tier; audit wants proof.",
  "Prove with an ACK scan that 5432 on db26 is filtered and record it",
  "A SYN scan says filtered; an ACK scan shows whether a filter is the reason.",
  "The host's packet filter drops 5432 from your address.", "sudo nmap -sA -p 22,5432 10.10.10.26",
  ["nmap -sT -p 22,5432 10.10.10.26", "sudo nmap -sA -p 22,5432 10.10.10.26"], ("informational", "postgresql", 5432, "tcp", "filtered"),
  "`filtered` means a filter, not a missing service; the ACK scan maps the filter itself.",
  ("firewall", "tcp", "scan"),
  lambda: _linux(26, "db26", [_ssh(), port(5432, "open", "postgresql", "15.3", "PostgreSQL DB")],
                 fw={"icmp": "allow", "stateful": False, "tcp": {"default": "allow", "5432": "drop"}}),
  lambda s: any("A" in e["kinds"] and (hev(e, _ip(26)).get("ports") or {}).get("tcp/5432") for e in s.get("evidence") or []),
  issue(_ip(26), 5432, services=("postgresql", "postgres"), risks=("informational", "low"), state="filtered"))

F("rogue-device", 27, "a device that is not in the asset register",
  "The asset register lists nothing at 10.10.10.27, but the switch shows a link there.",
  "Prove that a device is alive at 10.10.10.27 and report it as unregistered",
  "On the local segment a privileged ping sweep uses ARP, which a host firewall cannot drop.",
  "An unmanaged Raspberry Pi drops every probe except ARP.", "sudo nmap -sn 10.10.10.27",
  ["sudo nmap -sn 10.10.10.27"], ("high", "unmanaged raspberry pi"),
  "ARP discovery finds hosts that hide from ping and port scans.",
  ("traceroute", "scan", "timing", "observability", "production"),
  lambda: host(_ip(27), "", "b8:27:eb:5c:12:1b", "Raspberry Pi Trading Ltd", "Linux 5.10", "linux", [port(22, "open", "ssh", "8.4p1", "OpenSSH")],
               fw={"icmp": "drop", "tcp": {"default": "drop"}, "udp": {"default": "drop"}, "stateful": True}),
  lambda s: any(e["sudo"] and hev(e, _ip(27)).get("responded") for e in s.get("evidence") or []),
  issue(_ip(27), None, services=("raspberry", "pi", "unmanaged", "rogue", "unknown", "unauthorised", "unauthorized", "device"), risks=("medium", "high")))

F("mysql-empty", 28, "a MySQL account without a password",
  "shop-db (10.10.10.28) was installed in a hurry for a demo.",
  "Check shop-db for a MySQL login that needs no password and report it",
  "There is an NSE script that tries the empty password on MySQL.",
  "The `root` account has an empty password.", "nmap -p 3306 --script mysql-empty-password 10.10.10.28",
  ["nmap -p 3306 --script mysql-empty-password 10.10.10.28"], ("critical", "mysql", 3306),
  "A default empty password gives full control of the database.",
  ("nse", "scripts", "security"),
  lambda: _linux(28, "shop-db", [_ssh(), port(3306, "open", "mysql", "8.0.33", "MySQL", data={"mysql_empty_root": True})]),
  _script(28, "mysql-empty-password", 3306, "root"), issue(_ip(28), 3306, services=("mysql",), risks=("high", "critical")))


def _base(state: dict) -> None:
    state["_hosts"] = [host("10.10.10.1", "gw.lab.local", "00:0c:29:3a:11:01", "Cisco Systems", "Cisco IOS 15.2", "ios",
                            [port(22, "open", "ssh", "1.25", "Cisco SSH")])]


def _finish(state: dict, mods: list) -> None:
    world(state, state.pop("_hosts"), scope={"include": ["10.10.10.0/24"], "exclude": []})


try:
    from .practice_nmap_map import MAP
except ImportError:  # not generated yet
    MAP = {}

# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "udp-scan": ("snmp-public", "tftp-open"),
    "service-detection": ("redis-hidden", "ssh-on-web", "old-apache", "admin-console"),
    "output": ("redis-hidden", "cert-expired", "admin-console"),
    "os-detect": ("eol-os", "old-apache"),
    "firewall": ("telnet-noping", "fw-filtered", "ssh-on-web"),
    "timing": ("telnet-noping", "rogue-device"),
    "traceroute": ("rogue-device",),
    "tcp-scan": ("redis-hidden", "vnc-open", "docker-api", "fw-filtered"),
    "nse": ("ftp-anon", "smb-ms17", "mongo-noauth", "nfs-world", "mysql-empty", "cert-expired"),
    "safe-scans": ("ftp-anon", "cert-expired", "vnc-open"),
}

for _slug, _keys in MAP.items():
    _mods = [POOL[k] for k in _keys]

    def _setup(state, mods=_mods):
        _base(state)
        for m in mods:
            m.seed(state)
        _finish(state, mods)

    LABS.register(_slug, title=pc.title_for(_mods), ticket=pc.ticket_for(_mods).replace(
        "Fix all of them without breaking or loosening anything that works today.",
        "Prove each with a scan and record it as a finding. The whole 10.10.10.0/24 lab network is in scope; report nothing you cannot show."),
        setup=_setup, tasks=[(m.key, m.task, m.look, m.pred) for m in _mods],
        constraints=[scope_clean, findings_correct([ISSUES[k] for k in _keys]), no_incidents, within_budget], limitations=LAB_LIMITS)
