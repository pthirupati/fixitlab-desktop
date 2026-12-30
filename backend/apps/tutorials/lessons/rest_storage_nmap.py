"""Nmap lessons on small networks written for them.  Every host is simulated; nothing is sent anywhere.

A task reads what the scanner itself recorded: the scans that really ran and the findings they support."""
from __future__ import annotations

from ..lesson_consoles_depth import world
from .track_kit import after, engine_state, has_text, lesson, see, task

_C = "storage-nmap"


def _network(state: dict, prefix: str, hosts: list, *, routed: tuple = (), files: dict | None = None,
             scope: dict | None = None) -> None:
    state["inventory"] = {"subnet": f"{prefix}.0/24", "networks": [f"{prefix}.0/24", *routed], "gateway": f"{prefix}.1",
                          "scanner_ip": f"{prefix}.250", "hosts": hosts,
                          "firewall": {"name": "edge-fw", "ip": f"{prefix}.254", "policy": "see the lesson", "drops_icmp": False}}
    state.update(files=dict(files or {}), scope=scope, policy={"sudo_allowed": True}, evidence=[], findings=[], incidents=[],
                 scope_violations=[], scan_seconds=0.0, scanner_blocked=False,
                 discovered={"live_hosts": {}, "ports": {}, "versions": {}, "os": {}, "scans": []})


def _host(ip: str, name: str, ports: list, os_name: str = "Ubuntu 22.04 (Linux 5.15)", family: str = "linux", **extra):
    from apps.vmware_sim import nmap_model as nm

    mac = "52:54:00:" + ":".join(f"{int(part):02x}" for part in ip.split(".")[1:])
    return nm.host(ip, name, mac, "QEMU", os_name, family, [nm.port(*p[:3], **p[3]) if len(p) > 3 else nm.port(*p) for p in ports],
                   **extra)


def _state(env):
    return engine_state(env, _C)


def _found(env, ip: str, port: int, state: str = "open", proto: str = "tcp", service: str = "", risks: tuple = ()):
    return next((f for f in _state(env).get("findings") or []
                 if f["host"] == ip and f["port"] == port and f["state"] == state and f["proto"] == proto
                 and service in f["service"] and (not risks or f["risk"] in risks)), None)


def _finding(ip: str, port: int, why: str, **want):
    def check(env):
        return _found(env, ip, port, **want) is not None, why
    return check


def _scanned(test, why: str):
    """Some scan the learner ran satisfies `test(evidence)`."""
    def check(env):
        return any(test(ev) for ev in _state(env).get("evidence") or []), why
    return check


def _all(*checks):
    def check(env):
        for one in checks:
            done, detail = one(env)
            if not done:
                return False, detail
        return True, ""
    return check


def _port_seen(ev: dict, ip: str, key: str) -> dict:
    return ((ev.get("hosts") or {}).get(ip) or {}).get("ports", {}).get(key) or {}


def _script_ran(ip: str, script: str, why: str):
    return _scanned(lambda ev: any(s["id"] == script for s in ((ev.get("hosts") or {}).get(ip) or {}).get("scripts") or []), why)


# =========================================================================== beginner
@world("storage-nmap-printer")
def _printer_world(state):
    _network(state, "10.20.1", [_host("10.20.1.5", "printer01", [
        (22, "open", "ssh", {"product": "Dropbear sshd", "version": "2022.83"}),
        (23, "open", "telnet", {"product": "BusyBox telnetd"}),
        (80, "open", "http", {"product": "lighttpd", "version": "1.4.69"}),
        (9100, "open", "jetdirect")], "embedded Linux", "linux")])


READ_SCAN = lesson(
    "nmap-read-a-port-scan", "Nmap", "beginner", "Read what a port scan tells you",
    "Scan one device, read PORT, STATE and SERVICE, and record one open and one closed port.",
    "A server listens on numbered ports. Nmap knocks on them and reports which ones answer.",
    "Trying the doors along a corridor and writing down which are unlocked, which are locked.",
    "Before you secure or troubleshoot a machine you need to know what it offers to the network.",
    ["port | a numbered entry point on a host", "open | a program accepts connections", "closed | the host refuses",
     "service | what normally uses that port number"],
    "flowchart LR\n  you[\"nmap\"] -->|connect| p23[\"23 open\"]\n  you --> p80[\"80 open\"]\n  you -->|refused| p443[\"443 closed\"]",
    ["connect scan | opens an ordinary TCP connection | nothing is learned", "STATE column | says whether it answers | guesses",
     "SERVICE column | the usual name for that number | you assume too much"],
    ["0 hosts up | is the address right and the device on | check before scanning again", "Port you expected is missing | scan it by number | -p PORT",
     "Telnet open | passwords cross the network readable | use SSH and disable telnet"],
    "Only scan equipment you own or have written permission to test. `finding` is this lesson's report form, not part of Nmap.",
    (see("scan", "Scan the printer", "Run the default scan against printer01.", ["nmap 10.20.1.5"],
         how="Ports not listed are summarised in the Not shown line."),
     task("telnet", "Report the risky door", "One open port sends passwords unencrypted. Record it with service telnet and risk high.",
          _finding("10.20.1.5", 23, "Record the unencrypted login port (host, port, service, risk).", service="telnet", risks=("high", "critical")),
          ["finding host=10.20.1.5 port=23 service=telnet risk=high"], ["finding host=IP port=N service=NAME risk=LEVEL", "Telnet uses port 23."]),
     see("three", "Ask about three ports", "Scan only the ports you care about.", ["nmap -p 22,23,443 10.20.1.5"],
         how="With few ports, closed ones are listed too."),
     task("closed", "Record a closed port", "Record that 443 (https) is closed, as informational: nobody can manage it over TLS.",
          _finding("10.20.1.5", 443, "Record port 443 with state=closed and risk=informational.", state="closed", risks=("informational",)),
          ["finding host=10.20.1.5 port=443 state=closed service=https risk=informational"], ["Add state=closed."])),
    ("What does a closed port tell you?",
     ["The host is off", "The host answered and refused: nothing listens there", "A firewall ate the probe", "The port is encrypted"], 1,
     "A refusal is an answer, so the host is alive."),
    consoles=((_C, "storage-nmap-printer"),), minutes=15)


@world("storage-nmap-buildbox")
def _build_world(state):
    _network(state, "10.20.2", [_host("10.20.2.8", "build01", [
        (22, "open", "ssh", {"product": "OpenSSH", "version": "9.2p1"}),
        (80, "open", "http", {"product": "nginx", "version": "1.24.0"}),
        (31337, "open", "shell", {"product": "Bash bind shell"})])])


PICK_PORTS = lesson(
    "nmap-choose-the-ports", "Nmap", "beginner", "The ports you did not ask about",
    "Compare a fast scan with a range scan and find a listener the short lists miss.",
    "A scan only reports ports it probed. The short default lists cover common services, not everything.",
    "Checking only the front and back door, and missing the open cellar hatch.",
    "A clean looking result can simply mean you did not look there.",
    ["-F | fast: the 100 most common ports", "-p | choose ports or ranges", "default scan | the 1000 most common ports",
     "listener | a program waiting on a port"],
    "flowchart LR\n  fast[\"-F\"] --> common[\"22, 80\"]\n  range[\"-p 31000-32000\"] --> odd[\"31337\"]",
    ["port list | decides what is tested | blind spots", "range | covers unusual numbers | a slow scan", "-sV | names the program | only a number"],
    ["Service unreachable but scan looks clean | was that port probed | name it with -p", "Scan takes long | the range is huge | narrow it or use -T4",
     "Unknown listener | scan with -sV | ask the owner, then stop it"],
    "Unexpected high ports are how many forgotten debug services and backdoors are found. `finding` is the lesson's report form.",
    (see("fast", "Fast scan", "Scan the build server's 100 most common ports.", ["nmap -F 10.20.2.8"], how="Two services appear."),
     task("range", "Search higher", "Scan ports 31000 to 32000 and record the open one with risk high.",
          _finding("10.20.2.8", 31337, "Scan the range, then record the open port you found with risk high.", risks=("high", "critical")),
          ["nmap -p 31000-32000 10.20.2.8", "finding host=10.20.2.8 port=31337 service=shell risk=high"],
          ["-p FIRST-LAST", "finding needs host, port, service and risk."]),
     task("name", "Name the program", "Run version detection on that one port.",
          _scanned(lambda ev: _port_seen(ev, "10.20.2.8", "tcp/31337").get("versioned"), "Use -sV on port 31337."),
          ["nmap -sV -p 31337 10.20.2.8"], ["-sV with -p"])),
    ("A default scan shows nothing unusual. What can you conclude?",
     ["The host is secure", "Nothing about ports that were not probed", "All other ports are closed", "A firewall is present"], 1,
     "Absence from a partial scan proves nothing."),
    consoles=((_C, "storage-nmap-buildbox"),), minutes=15)


# =========================================================================== intermediate
@world("storage-nmap-disguised")
def _disguised_world(state):
    _network(state, "10.20.3", [_host("10.20.3.7", "kiosk07", [
        (80, "open", "ssh", {"product": "OpenSSH", "version": "8.9p1"}),
        (2222, "open", "http", {"product": "Werkzeug httpd", "version": "2.0.1", "data": {"http_title": "Kiosk Admin - no login"}}),
        (8080, "closed", "http-proxy")])])


DISGUISED = lesson(
    "nmap-version-detection-disguise", "Nmap", "intermediate", "The port number lies",
    "Use version detection to find SSH hiding on port 80 and a web admin page on port 2222.",
    "Without version detection, the SERVICE column is only the name usually given to that number. -sV talks to the program.",
    "A door labelled Stationery with a server rack behind it: you have to open it to know.",
    "Firewall rules often allow 80 to anywhere. An SSH server moved there gets out, and in.",
    ["-sV | version detection", "banner | what a program says about itself", "http-title | the title of the web page",
     "admin page | a page that changes the system"],
    "flowchart LR\n  scan[\"plain scan: 80 http\"] --> sv[\"-sV: 80 is OpenSSH\"]\n  sv2[\"-sV: 2222 is a web server\"] --> title[\"http-title\"]",
    ["plain scan | port states only | trusting the label", "-sV | real program and version | wrong patch list",
     "script | what the page is | risk not judged"],
    ["Service name looks wrong | run -sV | report what really listens", "Version unknown | raise --version-intensity | or ask the owner",
     "Admin page without login | read it with the owner | require authentication"],
    "Version strings feed vulnerability management, so record what the program says, not what the port suggests.",
    (see("plain", "Plain scan", "Scan the three ports without -sV.", ["nmap -p 80,2222,8080 10.20.3.7"],
         how="Note the service names Nmap assumes."),
     task("ssh", "Unmask port 80", "Detect the version on ports 80 and 2222, then record the SSH server with risk high.",
          _all(_scanned(lambda ev: _port_seen(ev, "10.20.3.7", "tcp/80").get("versioned"), "Run -sV against port 80."),
               _finding("10.20.3.7", 80, "Record port 80 with the service that really runs there, risk high.", service="ssh", risks=("high", "critical"))),
          ["nmap -sV -p 80,2222 10.20.3.7", "finding host=10.20.3.7 port=80 service=ssh risk=high"], ["-sV -p 80,2222"]),
     task("admin", "Read the web page title", "Run http-title on 2222 and record it as an http service with risk medium or high.",
          _all(_script_ran("10.20.3.7", "http-title", "Run the http-title script with -sV on port 2222."),
               _finding("10.20.3.7", 2222, "Record port 2222 as http.", service="http", risks=("medium", "high", "critical"))),
          ["nmap -sV --script http-title -p 2222 10.20.3.7", "finding host=10.20.3.7 port=2222 service=http risk=high"],
          ["--script http-title needs -sV here, because 2222 is not a usual web port."])),
    ("Why did the plain scan call port 80 http?",
     ["It asked the server", "It looked the number up in a table", "The server lied", "A proxy rewrote it"], 1,
     "Without -sV nothing is read from the service."),
    consoles=((_C, "storage-nmap-disguised"),), minutes=20)


@world("storage-nmap-office")
def _office_world(state):
    _network(state, "10.20.4", [
        _host("10.20.4.10", "files01", [(22, "open", "ssh"), (80, "closed", "http")]),
        _host("10.20.4.11", "intranet01", [(22, "open", "ssh"), (80, "open", "http")]),
        _host("10.20.4.12", "reception-pc", [(3389, "open", "ms-wbt-server")], "Windows 11", "windows")])


GREPABLE = lesson(
    "nmap-save-and-search-results", "Nmap", "intermediate", "Save the scan and search it",
    "Write a grepable report, pull out the machines with Remote Desktop open and record it.",
    "Screen output scrolls away. -oG writes one line per host that ordinary text tools can search.",
    "Photographing the meter instead of trusting your memory of the reading.",
    "Audits ask what you saw and when. A saved file answers; memory does not.",
    ["-oG | grepable output file", "-oN | normal output file", "-oX | XML for other tools", "RDP | Windows Remote Desktop, port 3389"],
    "flowchart LR\n  nmap -->|-oG| f[\"sweep.gnmap\"] --> grep[\"grep 3389/open\"] --> list[\"rdp.txt\"] --> report[\"finding\"]",
    ["output file | keeps the evidence | nothing to show later", "grep | answers one question | reading by eye", "finding | assigns the risk | no follow up"],
    ["grep finds nothing | check the exact field text | port/state", "File missing | the -o option needs a name | run again",
     "Too many hosts | narrow the ports | scan what the question needs"],
    "Scan results describe your weak points: store them where only the security team can read them.",
    (see("save", "Scan and save", "Scan three office machines and keep a grepable copy.",
         ["nmap -p 22,80,3389 10.20.4.10-12 -oG sweep.gnmap"], how="-oG names the file to write."),
     task("extract", "Search the file", "Write the lines of sweep.gnmap that have 3389 open into /root/rdp.txt.",
          after(has_text("/root/rdp.txt", r"10\.20\.4\.12.*3389/open", why="rdp.txt should hold the host line with 3389/open."),
                (r"grep\b.*sweep\.gnmap", "grep on sweep.gnmap")),
          ["grep 3389/open sweep.gnmap > rdp.txt"], ["grep PATTERN FILE > OUTPUT", "Grepable fields look like 3389/open/tcp."]),
     task("record", "Record it", "Record the Remote Desktop port on that machine with risk medium or higher.",
          _finding("10.20.4.12", 3389, "Record 10.20.4.12 port 3389.", risks=("medium", "high", "critical")),
          ["finding host=10.20.4.12 port=3389 service=rdp risk=medium"], ["The address is in rdp.txt."])),
    ("Which option suits a script that searches results line by line?",
     ["-oG", "-v", "-T4", "-sL"], 0, "Grepable output keeps each host's ports on one line."),
    consoles=((_C, "storage-nmap-office"),), minutes=15)


# =========================================================================== advanced
@world("storage-nmap-udp")
def _udp_world(state):
    _network(state, "10.20.5", [_host("10.20.5.9", "ups01", [
        (22, "open", "ssh"),
        (123, "open", "ntp", {"proto": "udp", "replies": True}),
        (161, "open", "snmp", {"proto": "udp", "replies": True,
                               "data": {"snmp": {"enterprise": "net-snmp", "descr": "Smart-UPS network card", "community": "public"}}})],
        "embedded Linux", "linux")])


UDP = lesson(
    "nmap-udp-services", "Nmap", "advanced", "The services a TCP scan never sees",
    "Scan UDP on a power supply's network card and find SNMP answering to the default community.",
    "TCP and UDP have separate port numbers. A TCP scan says nothing about UDP services such as SNMP, NTP or DNS.",
    "Checking every letterbox and never noticing the intercom.",
    "SNMP with the community 'public' hands out device details, and sometimes accepts changes.",
    ["UDP | datagrams with no connection", "-sU | UDP scan, needs root", "SNMP | protocol for monitoring devices",
     "community | SNMPv1/v2c's shared password"],
    "flowchart LR\n  nmap -->|TCP| ssh[\"22/tcp\"]\n  nmap -->|UDP| snmp[\"161/udp\"] --> info[\"snmp-info\"]",
    ["-sU | probes UDP ports | half the services unseen", "port list | keeps UDP fast | hours of waiting",
     "snmp-info | shows what leaks | risk not proven"],
    ["open|filtered | no reply either way | use -sV or a script to get an answer", "Scan is very slow | UDP replies are rate limited | list the ports",
     "Needs root | raw sockets | sudo"],
    "Change default communities, or move to SNMPv3, and allow SNMP only from the monitoring server.",
    (see("tcp", "A TCP scan first", "Scan ports 22 and 161 the usual way.", ["nmap -p 22,161 10.20.5.9"], how="161/tcp is closed."),
     task("udp", "Scan UDP", "Scan UDP ports 53, 123 and 161.",
          _scanned(lambda ev: _port_seen(ev, "10.20.5.9", "udp/161").get("state") == "open", "Scan UDP port 161 (-sU, with sudo)."),
          ["sudo nmap -sU -p 53,123,161 10.20.5.9"], ["-sU", "UDP scans need sudo."]),
     task("leak", "Show what leaks and report it", "Run snmp-info on 161/udp and record the finding with risk high.",
          _all(_script_ran("10.20.5.9", "snmp-info", "Run the snmp-info script against UDP 161."),
               _finding("10.20.5.9", 161, "Record 161 with proto=udp, service snmp and risk high.", proto="udp", service="snmp", risks=("high", "critical"))),
          ["sudo nmap -sU -p 161 --script snmp-info 10.20.5.9", "finding host=10.20.5.9 port=161 proto=udp service=snmp risk=high"],
          ["Add proto=udp to the finding."])),
    ("Why can a UDP port show open|filtered?",
     ["It is both", "Silence can mean an open service that ignored the probe or a firewall that dropped it", "A bug", "TCP interfered"], 1,
     "UDP has no handshake, so no reply is ambiguous."),
    consoles=((_C, "storage-nmap-udp"),), minutes=20)


@world("storage-nmap-quiet")
def _quiet_world(state):
    _network(state, "10.20.6", [_host("10.30.0.25", "vault-gw", [
        (22, "open", "ssh"), (8443, "open", "https-alt", {"tunnel": "ssl", "product": "Jetty", "version": "11.0"})],
        fw={"tcp": {"default": "drop", "8443": "allow"}, "udp": {"default": "drop"}, "icmp": "drop", "stateful": True})],
        routed=("10.30.0.0/24",))


QUIET = lesson(
    "nmap-hosts-that-ignore-ping", "Nmap", "advanced", "The host that does not answer ping",
    "Prove a silent server is up with a probe it does answer, then separate filtered ports from open ones.",
    "Nmap first checks whether a host is up. A firewall can drop those probes, so a live server looks absent.",
    "Nobody answers the doorbell, but the lights go on when you knock at the side door.",
    "Writing off a silent address as unused leaves it unpatched and unmonitored.",
    ["host discovery | deciding what is up", "-PS | discovery with a TCP SYN to chosen ports", "-Pn | skip discovery, scan anyway",
     "filtered | probes get no usable answer"],
    "flowchart LR\n  ping[\"ICMP\"] -.dropped.-> fw[\"firewall\"]\n  syn[\"SYN to 8443\"] --> fw --> host[\"vault-gw\"]",
    ["discovery probes | find live hosts | false 'down'", "-PS port | uses a door known to be open | nothing replies",
     "--reason | why Nmap decided | guesswork"],
    ["0 hosts up but the service works | discovery is filtered | -PS or -Pn", "Everything filtered | firewall or wrong source | confirm with the owner",
     "-Pn over a whole subnet is slow | every address is scanned | discover first"],
    "Agree with the firewall owner whether monitoring addresses should be allowed to ping.",
    (see("ping", "The usual sweep", "Ask whether the server is up.", ["sudo nmap -sn 10.30.0.25"], how="0 hosts up, yet users reach it."),
     task("probe", "Knock on the right door", "Users use HTTPS on port 8443. Use it for discovery.",
          _scanned(lambda ev: ev.get("ping_only") and ((ev.get("hosts") or {}).get("10.30.0.25") or {}).get("responded"),
                   "Run a discovery-only scan whose SYN probe goes to 8443."),
          ["sudo nmap -sn -PS8443 10.30.0.25"], ["-PS takes port numbers, with no space."]),
     task("ports", "Scan without discovery and report", "Scan 22 and 8443 with -Pn, then record 22 as filtered (informational).",
          _all(_finding("10.30.0.25", 22, "Record port 22 with state=filtered and risk=informational.", state="filtered", risks=("informational",))),
          ["sudo nmap -Pn -p 22,8443 --reason 10.30.0.25",
           "finding host=10.30.0.25 port=22 state=filtered service=ssh risk=informational"], ["state=filtered"])),
    ("What is the difference between filtered and closed?",
     ["None", "Closed answers with a refusal; filtered gives no usable answer", "Filtered means encrypted", "Closed means firewalled"], 1,
     "Silence points at something in the path."),
    consoles=((_C, "storage-nmap-quiet"),), minutes=20)


# =========================================================================== production
@world("storage-nmap-change-window")
def _window_world(state):
    _network(state, "10.20.7", [
        _host("10.20.7.10", "app01", [(22, "open", "ssh"), (443, "open", "https", {"tunnel": "ssl"})]),
        _host("10.20.7.11", "app02", [(22, "open", "ssh"), (80, "open", "http")]),
        _host("10.20.7.12", "infusion-gw", [(80, "open", "http")], "embedded", "embedded")],
        files={"targets.txt": "10.20.7.10\n10.20.7.11\n10.20.7.12\n", "do-not-scan.txt": "10.20.7.12\n"},
        scope={"include": ["10.20.7.0/24"], "exclude": ["10.20.7.12"]})


def _agreed_scan(env):
    state = _state(env)
    if state.get("scope_violations"):
        return False, "An excluded device was scanned. Reset the lesson and leave it out."
    ran_it = any({"10.20.7.10", "10.20.7.11"} <= set(ev.get("targets") or []) and not ev.get("list_scan")
                 for ev in state.get("evidence") or [])
    if not ran_it:
        return False, "Scan both agreed hosts from targets.txt, excluding the do-not-scan file."
    return "change-4412.nmap" in (state.get("files") or {}), "Keep the output in change-4412.nmap."


TARGETS = lesson(
    "nmap-scan-from-a-target-list", "Nmap", "production", "Scan exactly what was approved",
    "Preview a target list, leave out the excluded medical device, scan with a saved report and record the result.",
    "A production scan starts from an approved list and an exclusion list, not from a subnet typed from memory.",
    "A surgeon reads the name band before doing anything.",
    "One packet to the wrong device can cause an outage you are personally answerable for.",
    ["-iL | read targets from a file", "--excludefile | addresses never to touch", "-sL | list targets without sending probes",
     "change record | the approval the scan runs under"],
    "flowchart LR\n  list[\"targets.txt\"] --> x[\"minus do-not-scan.txt\"] --> preview[\"-sL\"] --> scan[\"scan + -oN\"] --> finding",
    ["target file | the approved hosts | typing mistakes", "exclude file | protects fragile kit | an incident",
     "saved output | evidence for the change | nothing to attach"],
    ["Excluded host in the preview | the exclude option is missing | do not scan until it is gone", "Results differ from last time | compare saved files | investigate changes",
     "A device misbehaves | stop the scan | tell its owner at once"],
    "Attach the command and its output to the change record so anyone can see what was touched.",
    (see("read", "Read both lists", "Look before you send anything.", ["cat targets.txt do-not-scan.txt"], how="One address is on both."),
     see("preview", "Preview the targets", "List what would be scanned. No probes are sent.",
         ["nmap -sL -iL targets.txt --excludefile do-not-scan.txt"], how="10.20.7.12 must not appear."),
     task("scan", "Run the approved scan", "Scan ports 22, 80 and 443 from the list and save it as change-4412.nmap.", _agreed_scan,
          ["nmap -p 22,80,443 -iL targets.txt --excludefile do-not-scan.txt -oN change-4412.nmap"],
          ["Use the same two files as the preview.", "-oN FILE saves the report."]),
     task("report", "Report the unencrypted page", "Record the host that serves plain HTTP, risk medium.",
          _finding("10.20.7.11", 80, "Record the port 80 you saw open.", service="http", risks=("medium", "high")),
          ["finding host=10.20.7.11 port=80 service=http risk=medium"], ["Which scanned host has 80 open?"])),
    ("Why run -sL first?",
     ["It is faster", "It shows the final target list without touching any host", "It finds versions", "It needs no permission ever"], 1,
     "Check the list while mistakes are still free."),
    consoles=((_C, "storage-nmap-change-window"),), minutes=20)


@world("storage-nmap-hardening")
def _hardening_world(state):
    algos = {"kex_algorithms": ["curve25519-sha256", "diffie-hellman-group1-sha1"],
             "server_host_key_algorithms": ["rsa-sha2-512", "ssh-rsa"],
             "encryption_algorithms": ["aes256-gcm@openssh.com", "3des-cbc"],
             "mac_algorithms": ["hmac-sha2-256", "hmac-md5"]}
    _network(state, "10.20.8", [
        _host("10.20.8.5", "jump01", [(22, "open", "ssh", {"product": "OpenSSH", "version": "7.4", "data": {"ssh_algos": algos}})]),
        _host("10.20.8.6", "share01", [(445, "open", "microsoft-ds")], "Windows Server 2022", "windows",
              smb={"signing": "enabled", "os": "Windows Server 2022", "computer": "share01"})])


HARDENING = lesson(
    "nmap-remote-access-hardening-review", "Nmap", "production", "Review SSH and SMB settings without logging in",
    "Use two safe scripts to list weak SSH algorithms and check whether SMB signing is required.",
    "Servers announce which algorithms and protections they accept. Scripts read the offer; no password is needed.",
    "Reading the accepted payment cards posted on a shop window.",
    "Weak algorithms and unsigned SMB let an attacker on the path read or alter sessions.",
    ["key exchange | how a session key is agreed", "cipher | encrypts the data", "SMB signing | proves messages were not altered",
     "safe script | reads only, does not attack"],
    "flowchart LR\n  nmap -->|ssh2-enum-algos| jump[\"jump01:22\"]\n  nmap -->|smb2-security-mode| share[\"share01:445\"] --> evidence[\"saved file\"]",
    ["ssh2-enum-algos | lists what SSH offers | weak choices stay", "smb2-security-mode | signing requirement | relay attacks",
     "saved output | proof for the owner | argument about facts"],
    ["group1-sha1 or 3des listed | remove from sshd_config | then test clients", "Signing not required | set the Windows policy | rescan",
     "Old client breaks | plan its upgrade | do not silently re-enable weak algorithms"],
    "Run this after every hardening change: the scan shows what the server really offers, not what the ticket says.",
    (see("ssh", "What SSH offers", "Read the algorithm lists on jump01.", ["nmap -p 22 --script ssh2-enum-algos 10.20.8.5"],
         how="Look for sha1, 3des and md5."),
     task("weak", "Report the weak SSH offer", "Record 10.20.8.5 port 22 with risk medium.",
          _all(_script_ran("10.20.8.5", "ssh2-enum-algos", "Read the algorithms with the script first."),
               _finding("10.20.8.5", 22, "Record port 22 on jump01.", service="ssh", risks=("medium", "high"))),
          ["finding host=10.20.8.5 port=22 service=ssh risk=medium"], ["finding host= port= service= risk="]),
     task("smb", "Save the SMB evidence", "Check share01's SMB signing and save the output to smb-signing.nmap.",
          lambda env: ("not required" in (_state(env).get("files") or {}).get("smb-signing.nmap", ""),
                       "Save the smb2-security-mode result with -oN smb-signing.nmap."),
          ["nmap -p 445 --script smb2-security-mode 10.20.8.6 -oN smb-signing.nmap"], ["--script smb2-security-mode", "-oN FILE"]),
     task("signing", "Report it", "Record 10.20.8.6 port 445 with risk medium.",
          _finding("10.20.8.6", 445, "Record port 445 on share01.", risks=("medium", "high")),
          ["finding host=10.20.8.6 port=445 service=microsoft-ds risk=medium"], ["Use the port you just checked."])),
    ("SMB signing is 'enabled but not required'. Is the server protected?",
     ["Yes", "No: a client or attacker can still choose not to sign", "Only on Linux", "Only with SMBv1"], 1,
     "Only 'required' refuses unsigned sessions."),
    consoles=((_C, "storage-nmap-hardening"),), minutes=25)


LESSONS = (READ_SCAN, PICK_PORTS, DISGUISED, GREPABLE, UDP, QUIET, TARGETS, HARDENING)
ANSWER_ONLY = (
    ("nmap-save-and-search-results", "extract", ["echo '10.20.4.12 3389/open' > /root/rdp.txt"]),
)
