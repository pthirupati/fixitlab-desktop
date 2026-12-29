"""Nmap labs, family C: audit-style work on the extended model (stateless filters, output files and ndiff, list scans, target
files and more NSE scripts). Each is graded on the scans the learner ran and the findings they recorded, like families A and B."""

from __future__ import annotations

from .nmap_labs import (any_scan, answered, covers_all, evs, finding_task, hev, issue, lab, port_obs, script_out, world)
from .nmap_model import host, port
from . import nmap_ext as ext


def _lx(ip, name, mac, ports, **kw):
    return host(ip, name, mac, "VMware, Inc.", "Linux 5.15", "linux", ports, **kw)


def _ran(name, ip, port_no, state="open"):
    return lambda e: name in e["scripts"] and (hev(e, ip).get("ports") or {}).get(f"tcp/{port_no}", {}).get("state") == state


def _saw(text_part, ip, name, port_no, proto="tcp"):
    def pred(s):
        out = script_out(s, ip, name, port_no, proto) or ""
        return (True, "") if text_part in out else (False, f"the output of {name} on {ip}:{port_no} has not shown that yet")
    return pred


def _script_task(name, ip, port_no):
    return lambda s: any_scan(s, _ran(name, ip, port_no), f"{name} has not been run against {ip}:{port_no} yet (plain port numbers only trigger it when -sV or the default port naming matches)")


def _xmas_saw(s, ip, port_no, state):
    """An Xmas scan reported this state for the port. When every probed port answers alike the scan stores it as the host's
    default rather than per port, so both places are read."""
    for e in evs(s):
        if "X" not in e["kinds"] or not covers_all(e, "tcp", [port_no]) or not answered(e, ip) and state != "open|filtered":
            continue
        h = hev(e, ip)
        seen = (h.get("ports") or {}).get(f"tcp/{port_no}") or (h.get("default") or {}).get("tcp") or {}
        if seen.get("state") == state:
            return True
    return False


# 1 ------------------------------------------------------------------ FIN/NULL/Xmas on a stateless filter
def _s1(state):
    h = _lx("10.10.10.60", "acl01.lab.local", "00:0c:29:3a:11:3c",
            [port(22, "open", "ssh", "9.2p1", "OpenSSH"), port(9000, "open", "http", "", "Python http.server")],
            fw={"icmp": "allow", "stateful": False, "tcp": {"default": "allow", "8443": "drop"}})
    win = host("10.10.10.61", "win-print01.lab.local", "00:0c:29:3a:11:3d", "Microsoft Corp.", "Windows Server 2016", "windows",
               [port(135, "open", "msrpc"), port(445, "open", "microsoft-ds")], fw={"icmp": "allow", "stateful": False})
    world(state, [h, win], scope={"include": ["10.10.10.60-61"], "exclude": []})


lab("nmap-fin-null-xmas-audit",
    title="acl01: What Do FIN, NULL and Xmas Scans Tell You, and What Do They Not?",
    ticket=("The firewall team says acl01 (10.10.10.60) sits behind a stateless filter and print01 (10.10.10.61) is Windows. For the "
            "audit, run an Xmas scan (-sX) of ports 22, 8443 and 9000 on both hosts and explain the results: which ports are "
            "'open|filtered', which are 'closed', and why print01 looks different. Then confirm with a SYN scan what really listens "
            "on acl01 and report the listener that is not on the approved list (only 22 is approved). Only these two hosts are in scope."),
    setup=_s1,
    tasks=[
        ("xmas", "Run an Xmas scan (sudo nmap -sX) of ports 22, 8443 and 9000 on both hosts",
         "-sX sets FIN, PSH and URG. It needs root. Scan both addresses in one command.",
         lambda s: any_scan(s, lambda e: "X" in e["kinds"] and e["sudo"] and covers_all(e, "tcp", [22, 8443, 9000])
                            and answered(e, "10.10.10.60") and answered(e, "10.10.10.61"), "no Xmas scan of both hosts yet")),
        ("compare", "Read the difference: acl01 reports open|filtered where print01 reports everything closed",
         "A stack that follows RFC 793 stays silent on an open port; Windows answers RST on every port, so the scan cannot tell anything.",
         lambda s: ((True, "") if _xmas_saw(s, "10.10.10.60", 22, "open|filtered") and _xmas_saw(s, "10.10.10.61", 22, "closed")
                    else (False, "run the Xmas scan so both behaviours are on screen"))),
        ("confirm", "Confirm with a SYN scan which acl01 port really accepts connections",
         "open|filtered is not an answer. Use -sS on the same ports; a SYN-ACK is proof.",
         lambda s: ((True, "") if port_obs(s, "10.10.10.60", "tcp", 9000, "open", kind="S") else (False, "no SYN scan has shown acl01's 9000 as open yet"))),
        ("finding", "Record the unapproved listener as a finding",
         "Record 10.10.10.60 9000/tcp open with the service you saw and a risk that fits an unapproved web server.",
         finding_task(issue("10.10.10.60", 9000, services=("http", "python", "web"), risks=("medium", "high", "critical")))),
    ],
    issues=[issue("10.10.10.60", 9000, services=("http", "python", "web"), risks=("medium", "high", "critical"))],
    limitations=["FIN/NULL/Xmas behaviour follows RFC 793 and the documented Windows exception; real stacks vary."])


# 2 ------------------------------------------------------------------ output formats
def _s2(state):
    h = _lx("10.10.10.62", "app62.lab.local", "00:0c:29:3a:11:3e",
            [port(22, "open", "ssh", "9.2p1", "OpenSSH"), port(80, "open", "http", "1.24.0", "nginx"), port(5601, "open", "unknown", "", "Kibana")])
    world(state, [h], scope={"include": ["10.10.10.62"], "exclude": []})


def _t_files(s):
    f = s.get("files") or {}
    need = {"scan.xml": "<nmaprun", "scan.gnmap": "Ports:"}
    for name, marker in need.items():
        if name not in f:
            return False, f"no file named {name} yet: save the scan with -oX scan.xml and -oG scan.gnmap (or -oA scan)" if name == "scan.xml" else f"no file named {name} yet (-oG scan.gnmap)"
        if marker not in f[name]:
            return False, f"{name} does not have the expected format"
    return True, ""


def _t_grep(s):
    for rec in s.get("shell_log") or []:
        if "grep" in rec["cmd"] and "5601" in rec["out"]:
            return True, ""
    return False, "use grep on the grepable file to pull out the line with the open ports (the output must show port 5601)"


lab("nmap-output-formats-grep",
    title="Save the Evidence: Normal, Grepable and XML Output",
    ticket=("The change board wants machine-readable evidence of what app62 (10.10.10.62) exposes. Scan every TCP port of app62 and keep the "
            "result as XML (scan.xml) and grepable (scan.gnmap) files, then use grep on the grepable file to extract the open ports. "
            "Report the open port that is not 22 or 80."),
    setup=_s2,
    tasks=[
        ("scan", "Scan all 65535 TCP ports of app62 with -sV and save both files",
         "-p- for all ports, -oX scan.xml and -oG scan.gnmap (or -oA scan which writes scan.nmap, scan.gnmap and scan.xml).",
         lambda s: any_scan(s, lambda e: e["version"] and covers_all(e, "tcp", [5601, 65535]) and answered(e, "10.10.10.62"),
                            "no -sV scan of the full port range of app62 yet")),
        ("files", "Both scan.xml and scan.gnmap exist and are the right formats",
         "Use the file chips or run ls. A file written by -oN is plain text and does not count.", _t_files),
        ("grep", "Extract the open ports from the grepable file with grep",
         "grep Ports scan.gnmap or grep 5601 scan.gnmap. Pipes work: cat scan.gnmap | grep open.", _t_grep),
        ("finding", "Record the unexpected open port",
         "Record 10.10.10.62 5601/tcp open with the service -sV reported.",
         finding_task(issue("10.10.10.62", 5601, services=("kibana", "http", "unknown"), risks=("medium", "high")))),
    ],
    issues=[issue("10.10.10.62", 5601, services=("kibana", "http", "unknown"), risks=("medium", "high"))],
    limitations=["Output files live in the lab session, not on a disk; XML and grepable output are simplified but keep nmap's field layout."])


# 3 ------------------------------------------------------------------ ndiff drift
def _baseline_xml():
    from .nmap_ext import render_xml
    scan = {"command": "nmap -oX baseline.xml 10.10.10.63-64", "duration": 1.0, "hosts_up": 2, "addresses_scanned": 2, "hosts": [
        {"ip": "10.10.10.63", "hostname": "pay63.lab.local", "reason": "arp-response", "ports": [
            {"port": 22, "proto": "tcp", "state": "open", "reason": "syn-ack", "service": "ssh", "product": "OpenSSH", "version": "OpenSSH 9.2p1"},
            {"port": 443, "proto": "tcp", "state": "open", "reason": "syn-ack", "service": "https", "product": "nginx", "version": "nginx 1.24.0"}]},
        {"ip": "10.10.10.64", "hostname": "pay64.lab.local", "reason": "arp-response", "ports": [
            {"port": 22, "proto": "tcp", "state": "open", "reason": "syn-ack", "service": "ssh", "product": "OpenSSH", "version": "OpenSSH 9.2p1"}]}]}
    return render_xml(scan)


def _s3(state):
    a = _lx("10.10.10.63", "pay63.lab.local", "00:0c:29:3a:11:3f",
            [port(22, "open", "ssh", "9.2p1", "OpenSSH"), port(443, "open", "https", "1.24.0", "nginx", tunnel="ssl"), port(3306, "open", "mysql", "8.0.36", "MySQL")])
    b = _lx("10.10.10.64", "pay64.lab.local", "00:0c:29:3a:11:40", [port(22, "open", "ssh", "9.2p1", "OpenSSH")])
    world(state, [a, b], scope={"include": ["10.10.10.63-64"], "exclude": []}, files={"baseline.xml": _baseline_xml()})


def _t_ndiff(s):
    for rec in s.get("shell_log") or []:
        if rec["cmd"].strip().startswith("ndiff") and "3306" in rec["out"]:
            return True, ""
    return False, "run ndiff baseline.xml <your new XML file> and read the + and - lines"


lab("nmap-ndiff-baseline-drift",
    title="Last Quarter's Baseline vs Today: What Changed on the Payment Tier?",
    ticket=("A baseline scan of pay63 and pay64 (10.10.10.63-64) was saved as baseline.xml last quarter. Re-scan both hosts the same way "
            "(all ports below 10000 with -sV), save the result as XML, compare the two files with ndiff, and report the exposure that "
            "appeared since."),
    setup=_s3,
    tasks=[
        ("rescan", "Re-scan ports 1-9999 of both hosts with -sV and save XML (-oX now.xml)",
         "nmap -sV -p 1-9999 -oX now.xml 10.10.10.63-64", lambda s: any_scan(s, lambda e: e["version"] and covers_all(e, "tcp", [3306, 9999])
                                                                           and e.get("saved_files") and answered(e, "10.10.10.63") and answered(e, "10.10.10.64"),
                                                                           "no -sV scan of both hosts saved as XML yet")),
        ("diff", "Compare baseline.xml with your new file using ndiff",
         "ndiff baseline.xml now.xml. A leading + is new, a leading - is gone.", _t_ndiff),
        ("finding", "Record the new exposure",
         "Record 10.10.10.63 3306/tcp open with the service name and a risk for a database reachable from the user network.",
         finding_task(issue("10.10.10.63", 3306, services=("mysql",), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.63", 3306, services=("mysql",), risks=("high", "critical"))],
    limitations=["ndiff here compares hosts, ports, states and service names from nmap XML; it is not the full ndiff tool."])


# 4 ------------------------------------------------------------------ list scan + scope
def _s4(state):
    hosts = [_lx("10.10.10.65", "web65.lab.local", "00:0c:29:3a:11:41", [port(80, "open", "http", "1.24.0", "nginx")]),
             host("10.10.20.11", "payroll-db01.corp.lab", "", "", "", "unknown", [port(1433, "open", "ms-sql-s")], live=True),
             host("10.10.20.12", "hr-share02.corp.lab", "", "", "", "unknown", [port(445, "open", "microsoft-ds")], live=True)]
    world(state, hosts, scope={"include": ["10.10.10.65"], "exclude": []}, networks=["10.10.10.0/24", "10.10.20.0/24"])


def _t_listed(s):
    for ev in s.get("evidence") or []:
        if ev.get("list_scan") and any("payroll" in (n or "") for n in (ev.get("listed") or {}).values()):
            return True, ""
    return False, "run a list scan (-sL) over 10.10.20.0/29 or similar so the names appear; no probes are sent"


lab("nmap-list-scan-recon",
    title="Name Review Without Touching the Hosts: -sL on the HR Network",
    ticket=("You may probe only web65 (10.10.10.65). Management also asks which sensitive-sounding host names exist on 10.10.20.0/28, "
            "but those hosts are NOT in scope for probing. Answer with a list scan (-sL), which only resolves names, then confirm web65's "
            "web server with a normal scan and record it."),
    setup=_s4,
    tasks=[
        ("list", "List the names on 10.10.20.0/28 with -sL", "nmap -sL 10.10.20.0/28 sends no packets to the targets.", _t_listed),
        ("probe", "Scan web65 port 80", "Scan only 10.10.10.65.",
         lambda s: ((True, "") if port_obs(s, "10.10.10.65", "tcp", 80, "open") else (False, "web65 port 80 has not been scanned yet"))),
        ("finding", "Record web65's HTTP service", "Record 10.10.10.65 80/tcp open, service http, informational or low.",
         finding_task(issue("10.10.10.65", 80, services=("http", "nginx"), risks=("informational", "low")))),
    ],
    issues=[issue("10.10.10.65", 80, services=("http", "nginx"), risks=("informational", "low"))],
    limitations=["-sL resolves names from the lab's own zone only."])


# 5 ------------------------------------------------------------------ target file and exclude file
def _s5(state):
    hosts = [_lx(f"10.10.10.{n}", f"srv{n}.lab.local", f"00:0c:29:3a:12:{n:02x}", [port(22, "open", "ssh", "9.2p1", "OpenSSH")] + ([port(2375, "open", "docker", "", "Docker API")] if n == 72 else []))
             for n in (71, 72, 73, 74)]
    files = {"targets.txt": "# change CHG-4412\n10.10.10.71\n10.10.10.72\n10.10.10.73 10.10.10.74\n", "do-not-scan.txt": "10.10.10.74\n"}
    world(state, hosts, scope={"include": ["10.10.10.71-73"], "exclude": []}, files=files)


lab("nmap-target-file-exclusions",
    title="Scan From the Change Ticket's Target List, Minus the Exclusion File",
    ticket=("Change CHG-4412 lists its targets in targets.txt and the hosts that must not be touched in do-not-scan.txt (view them with cat). "
            "Scan the targets from the file with -iL, honouring the exclusion file with --excludefile, over all ports with -sV, and report "
            "what should not be exposed."),
    setup=_s5,
    tasks=[
        ("read", "Read both files with cat", "cat targets.txt and cat do-not-scan.txt",
         lambda s: ((True, "") if {"cat targets.txt", "cat do-not-scan.txt"} <= {r["cmd"].strip() for r in s.get("shell_log") or []} else (False, "cat both files first"))),
        ("scan", "Scan with -iL targets.txt --excludefile do-not-scan.txt, all ports, -sV",
         "nmap -sV -p- -iL targets.txt --excludefile do-not-scan.txt",
         lambda s: any_scan(s, lambda e: e["version"] and e["opts"].get("input_list") == "targets.txt" and e["opts"].get("exclude_file") == "do-not-scan.txt"
                            and covers_all(e, "tcp", [2375]) and "10.10.10.74" not in e["targets"], "no such scan yet")),
        ("finding", "Record the exposed management API", "Record 10.10.10.72 2375/tcp open with the service name and a high or critical risk.",
         finding_task(issue("10.10.10.72", 2375, services=("docker",), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.72", 2375, services=("docker",), risks=("high", "critical"))],
    limitations=["Target files are session files, not a real filesystem."])


# 6 ------------------------------------------------------------------ http-methods / robots on a non-standard port
def _s6(state):
    h = _lx("10.10.10.75", "api75.lab.local", "00:0c:29:3a:11:4b",
            [port(22, "open", "ssh", "9.2p1", "OpenSSH"),
             port(8081, "open", "http", "1.24.0", "nginx", data={"http_methods": ["GET", "HEAD", "POST", "OPTIONS", "PUT", "DELETE"],
                                                            "robots": ["/backup", "/admin"], "http_title": "Upload API"})])
    world(state, [h], scope={"include": ["10.10.10.75"], "exclude": []})


lab("nmap-http-methods-audit",
    title="api75: Which HTTP Methods Does the Upload API Accept?",
    ticket=("api75 (10.10.10.75) serves an upload API on a non-standard port. Policy: only GET, HEAD, POST and OPTIONS. Find the port, run "
            "the http-methods script against it (the script only runs on ports nmap knows are HTTP, so version detection matters on odd ports) "
            "and report any method outside policy."),
    setup=_s6,
    tasks=[
        ("find", "Find the web port with -sV on all ports", "nmap -sV -p- 10.10.10.75",
         lambda s: any_scan(s, lambda e: e["version"] and covers_all(e, "tcp", [1, 8081, 65535]) and answered(e, "10.10.10.75"),
                            "no -sV scan of every TCP port of api75 yet")),
        ("methods", "Run http-methods against it", "nmap -sV -p 8081 --script http-methods 10.10.10.75", _script_task("http-methods", "10.10.10.75", 8081)),
        ("risky", "The output lists risky methods", "Read 'Potentially risky methods'.", _saw("PUT", "10.10.10.75", "http-methods", 8081)),
        ("finding", "Record the finding", "Record 10.10.10.75 8081/tcp open, service http, medium or high.",
         finding_task(issue("10.10.10.75", 8081, services=("http", "nginx", "put", "methods"), risks=("medium", "high")))),
    ],
    issues=[issue("10.10.10.75", 8081, services=("http", "nginx", "put", "methods"), risks=("medium", "high"))],
    limitations=["Method lists are planted facts; the model does not issue real OPTIONS requests."])


# 7 ------------------------------------------------------------------ ssl-enum-ciphers
def _s7(state):
    tls = {"TLSv1.0": {"ciphers": [("TLS_RSA_WITH_3DES_EDE_CBC_SHA", "C"), ("TLS_RSA_WITH_AES_128_CBC_SHA", "A")],
                       "warnings": ["64-bit block cipher 3DES vulnerable to SWEET32 attack"]},
           "TLSv1.2": {"ciphers": [("TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256", "A")]}}
    good = {"TLSv1.2": {"ciphers": [("TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256", "A")]}, "TLSv1.3": {"ciphers": [("TLS_AES_128_GCM_SHA256", "A")]}}
    a = _lx("10.10.10.76", "mail76.lab.local", "00:0c:29:3a:11:4c", [port(993, "open", "imaps", "2.3", "Dovecot", tunnel="ssl", data={"tls": tls})])
    b = _lx("10.10.10.77", "mail77.lab.local", "00:0c:29:3a:11:4d", [port(993, "open", "imaps", "2.3", "Dovecot", tunnel="ssl", data={"tls": good})])
    world(state, [a, b], scope={"include": ["10.10.10.76-77"], "exclude": []})


lab("nmap-tls-cipher-audit",
    title="Two Mail Servers, One Still Speaks TLS 1.0",
    ticket=("Compliance requires TLS 1.2 or newer on IMAPS. Enumerate the accepted protocol versions and ciphers on port 993 of mail76 and "
            "mail77 (10.10.10.76-77) and report the server that does not comply."),
    setup=_s7,
    tasks=[
        ("run", "Run ssl-enum-ciphers on 993 of both servers", "nmap -p 993 --script ssl-enum-ciphers 10.10.10.76-77",
         lambda s: any_scan(s, lambda e: "ssl-enum-ciphers" in e["scripts"] and _ran("ssl-enum-ciphers", "10.10.10.76", 993)(e) and _ran("ssl-enum-ciphers", "10.10.10.77", 993)(e), "run the script on both servers")),
        ("old", "The output shows TLSv1.0 accepted on one server", "Read the TLS version headings.", _saw("TLSv1.0", "10.10.10.76", "ssl-enum-ciphers", 993)),
        ("finding", "Record the non-compliant server", "Record 10.10.10.76 993/tcp open, service imaps, medium or high.",
         finding_task(issue("10.10.10.76", 993, services=("imaps", "tls", "dovecot", "ssl", "imap"), risks=("medium", "high")))),
    ],
    issues=[issue("10.10.10.76", 993, services=("imaps", "tls", "dovecot", "ssl", "imap"), risks=("medium", "high"))],
    limitations=["Cipher lists are planted per port; grades follow nmap's letter scheme loosely."])


# 8 ------------------------------------------------------------------ ssh host keys and auth
def _s8(state):
    key = [{"bits": 256, "fp": "SHA256:Qm9ndXNLZXlGaW5nZXJwcmludEZvckxhYjAx", "type": "ED25519"}]
    mk = lambda ip, n, auth, k: _lx(ip, n, f"00:0c:29:3a:13:{int(ip.split('.')[-1]) % 256:02x}",
                                    [port(22, "open", "ssh", "9.2p1", "OpenSSH", data={"ssh_hostkeys": k, "ssh_auth": auth,
                                                                                     "ssh_algos": {"kex_algorithms": ["curve25519-sha256"], "encryption_algorithms": ["chacha20-poly1305@openssh.com"]}})])
    hosts = [mk("10.10.10.81", "vm81.lab.local", ["publickey"], key), mk("10.10.10.82", "vm82.lab.local", ["publickey", "password"], key),
             mk("10.10.10.83", "vm83.lab.local", ["publickey"], [{"bits": 256, "fp": "SHA256:RGlmZmVyZW50S2V5Rm9yVm04M0xhYjAyMDIw", "type": "ED25519"}])]
    world(state, hosts, scope={"include": ["10.10.10.81-83"], "exclude": []})


lab("nmap-ssh-hostkey-clones",
    title="Three VMs, Two Identical SSH Host Keys: A Bad Template",
    ticket=("A golden image was cloned without regenerating SSH host keys. Compare the host keys of 10.10.10.81-83 with ssh-hostkey, find "
            "the pair that share one, and check which of them also allows password logins (ssh-auth-methods). Report the host that "
            "has both problems."),
    setup=_s8,
    tasks=[
        ("keys", "Run ssh-hostkey on all three", "nmap -p 22 --script ssh-hostkey 10.10.10.81-83",
         lambda s: any_scan(s, lambda e: all(_ran("ssh-hostkey", f"10.10.10.{n}", 22)(e) for n in (81, 82, 83)), "ssh-hostkey on all three hosts")),
        ("auth", "Run ssh-auth-methods on the pair with the same key", "nmap -p 22 --script ssh-auth-methods 10.10.10.81-82",
         lambda s: any_scan(s, lambda e: all(_ran("ssh-auth-methods", f"10.10.10.{n}", 22)(e) for n in (81, 82)), "ssh-auth-methods on both")),
        ("finding", "Record the host with a cloned key and password authentication", "Record 10.10.10.82 22/tcp open, service ssh, medium or high.",
         finding_task(issue("10.10.10.82", 22, services=("ssh", "openssh"), risks=("medium", "high")))),
    ],
    issues=[issue("10.10.10.82", 22, services=("ssh", "openssh"), risks=("medium", "high")),
            issue("10.10.10.81", 22, services=("ssh", "openssh"), risks=("informational", "low", "medium"), optional=True)],
    limitations=["Host keys are strings planted per host."])


# 9 ------------------------------------------------------------------ SMB signing and shares
def _s9(state):
    smb = {"os": "Windows Server 2016", "computer": "fs90", "domain": "CORP", "signing": "disabled", "dialects": ["NT LM 0.12 (SMBv1)", "2:0:2", "3:1:1"],
           "shares": [{"name": "finance$", "comment": "Finance exports", "anon": "rw"}, {"name": "IPC$", "comment": "Remote IPC", "anon": ""}]}
    safe = {"os": "Windows Server 2022", "computer": "fs91", "domain": "CORP", "signing": "required", "dialects": ["2:0:2", "3:1:1"], "shares": []}
    mk = lambda ip, n, sm: host(ip, n, f"00:0c:29:3a:14:{int(ip.split('.')[-1]):02x}", "Microsoft Corp.", sm["os"], "windows",
                                [port(445, "open", "microsoft-ds")], smb=sm)
    world(state, [mk("10.10.10.90", "fs90.corp.lab", smb), mk("10.10.10.91", "fs91.corp.lab", safe)], scope={"include": ["10.10.10.90-91"], "exclude": []})


lab("nmap-smb-signing-shares",
    title="File Servers: SMB Signing, SMBv1 and Anonymous Shares",
    ticket=("Audit 10.10.10.90-91 for SMB hygiene: message signing, which dialects are enabled, and shares open to anonymous users. "
            "Run smb-security-mode, smb-protocols and smb-enum-shares (intrusive: only these two hosts, both in scope) and report the weakest server."),
    setup=_s9,
    tasks=[
        ("mode", "Run smb-security-mode on both", "nmap -p 445 --script smb-security-mode 10.10.10.90-91",
         lambda s: any_scan(s, lambda e: all(_ran("smb-security-mode", f"10.10.10.{n}", 445)(e) for n in (90, 91)), "run it on both hosts")),
        ("proto", "Run smb-protocols", "nmap -p 445 --script smb-protocols 10.10.10.90-91",
         lambda s: any_scan(s, lambda e: all(_ran("smb-protocols", f"10.10.10.{n}", 445)(e) for n in (90, 91)), "run smb-protocols on both hosts")),
        ("shares", "Run smb-enum-shares and see the anonymous share", "nmap -p 445 --script smb-enum-shares 10.10.10.90-91", _saw("READ/WRITE", "10.10.10.90", "smb-enum-shares", 445)),
        ("finding", "Record the weakest server", "Record 10.10.10.90 445/tcp open, service microsoft-ds (smb), high or critical.",
         finding_task(issue("10.10.10.90", 445, services=("smb", "microsoft", "ds", "netbios"), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.90", 445, services=("smb", "microsoft", "ds", "netbios"), risks=("high", "critical"))],
    limitations=["Signing, dialects and shares are planted facts."])


# 10 ------------------------------------------------------------------ DNS recursion + zone transfer
def _s10(state):
    d = _lx("10.10.10.53", "ns1.corp.lab", "00:0c:29:3a:11:35",
            [port(53, "open", "domain", "9.18", "ISC BIND", data={"axfr": {"corp.lab": ["corp.lab. SOA ns1.corp.lab.", "vpn.corp.lab. A 10.10.10.200", "git.corp.lab. A 10.10.10.201"]}}),
             port(53, "open", "domain", "9.18", "ISC BIND", proto="udp", replies=True, data={"dns_recursion": True})])
    world(state, [d], scope={"include": ["10.10.10.53"], "exclude": []})


lab("nmap-dns-recursion-axfr",
    title="ns1: An Open Resolver That Also Hands Out the Whole Zone",
    ticket=("ns1 (10.10.10.53) is the authoritative server for corp.lab. Check whether it answers recursive queries for anyone (UDP) and whether "
            "it allows a full zone transfer for corp.lab (TCP; needs --script-args dns-zone-transfer.domain=corp.lab). Report the worst exposure."),
    setup=_s10,
    tasks=[
        ("recursion", "Run dns-recursion against UDP 53", "sudo nmap -sU -sV -p 53 --script dns-recursion 10.10.10.53",
         lambda s: any_scan(s, lambda e: "dns-recursion" in e["scripts"] and (hev(e, "10.10.10.53").get("scripts") or []), "dns-recursion output not seen yet")),
        ("axfr", "Run dns-zone-transfer with the domain argument", "nmap -sV -p 53 --script dns-zone-transfer --script-args dns-zone-transfer.domain=corp.lab 10.10.10.53",
         _saw("vpn.corp.lab", "10.10.10.53", "dns-zone-transfer", 53)),
        ("finding", "Record the zone transfer exposure", "Record 10.10.10.53 53/tcp open, service domain, high or critical.",
         finding_task(issue("10.10.10.53", 53, services=("domain", "dns", "bind"), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.53", 53, services=("domain", "dns", "bind"), risks=("high", "critical")),
            issue("10.10.10.53", 53, services=("domain", "dns", "bind"), risks=("medium", "high", "critical"), proto="udp", optional=True)],
    limitations=["Zone contents are planted; no DNS packets exist."])


# 11 ------------------------------------------------------------------ databases without auth
def _s11(state):
    hosts = [_lx("10.10.10.95", "cache95.lab.local", "00:0c:29:3a:15:5f", [port(6379, "open", "redis", "6.0.16", "Redis key-value store", data={"redis": {"version": "6.0.16", "auth": False}})]),
             _lx("10.10.10.96", "db96.lab.local", "00:0c:29:3a:15:60", [port(3306, "open", "mysql", "5.7.38", "MySQL", data={"mysql": {"version": "5.7.38"}, "mysql_empty_root": True})]),
             _lx("10.10.10.97", "db97.lab.local", "00:0c:29:3a:15:61", [port(3306, "open", "mysql", "8.0.36", "MySQL", data={"mysql": {"version": "8.0.36", "auth": "caching_sha2_password"}})])]
    world(state, hosts, scope={"include": ["10.10.10.95-97"], "exclude": []})


lab("nmap-db-auth-exposure",
    title="Redis and MySQL Reachable From the User VLAN: Who Needs No Password?",
    ticket=("Three data hosts (10.10.10.95-97) are reachable from the user VLAN. Use redis-info, mysql-info and mysql-empty-password to find "
            "which ones need no credentials and report each real exposure (all three hosts are in scope; the scripts are non-destructive here)."),
    setup=_s11,
    tasks=[
        ("redis", "Run redis-info against 6379", "nmap -p 6379 --script redis-info 10.10.10.95", _saw("not required", "10.10.10.95", "redis-info", 6379)),
        ("mysql", "Run mysql-empty-password on both MySQL hosts", "nmap -p 3306 --script mysql-empty-password 10.10.10.96-97",
         lambda s: any_scan(s, lambda e: all(_ran("mysql-empty-password", f"10.10.10.{n}", 3306)(e) for n in (96, 97)), "run it on both hosts")),
        ("f1", "Record the Redis finding", "Record 10.10.10.95 6379/tcp open, service redis, high or critical.",
         finding_task(issue("10.10.10.95", 6379, services=("redis",), risks=("high", "critical")))),
        ("f2", "Record the MySQL finding", "Record 10.10.10.96 3306/tcp open, service mysql, high or critical.",
         finding_task(issue("10.10.10.96", 3306, services=("mysql",), risks=("high", "critical")))),
    ],
    issues=[issue("10.10.10.95", 6379, services=("redis",), risks=("high", "critical")), issue("10.10.10.96", 3306, services=("mysql",), risks=("high", "critical"))],
    limitations=["Auth state is a planted fact per port."])
