"""SOC labs, family 1: triage judgement. True/false positive from log evidence, severity and ownership, brute force vs
password spray, phishing triage. Every task reads the analyst's recorded work (dispositions, cited log ids,
containment, journal order), never a marker."""

from __future__ import annotations

from . import soc_casework as cw
from .soc_labs import (
    T, account, alert, alert_of, all_of, asset, blocked_domains, blocked_ips, build, case_notes, closed, credentials_reset,
    disposed, escalated, found, incident_for, isolated, keep_accounts, keep_domains, keep_hosts, keep_ips, keep_mail, log,
    mail, no_account_actions, no_incident_for, no_outage, noise, purged, register, seq_of, last_seq, service,
)


def found_n(ids: set[str], n: int, what: str):
    def p(state: dict):
        got = len(ids & set(state.get("seen_logs") or []))
        return (got >= n, f"you have retrieved {got} of the {what}; pull enough of them to confirm the pattern, not a sample of one")
    return p


# ═══ soc-false-positive-vuln-scanner ═════════════════════════════════════════

def _setup_scanner(state: dict) -> None:
    assets = [
        asset("scanner01", "10.0.9.20", "authorised vulnerability scanner (secops)", criticality="normal", owner="soc-tier1"),
        asset("web01", "10.0.0.11", "public web server", criticality="critical"),
        asset("vpn-gw01", "10.0.0.2", "VPN gateway (edge)", criticality="high", owner="network-ops"),
        asset("dc01", "10.0.0.5", "domain controller", criticality="critical", owner="identity-team", data="restricted"),
    ]
    logs = noise("soc-false-positive-vuln-scanner", ["web01", "dc01", "vpn-gw01"], 30)
    logs += [
        log("L-CHG1", T(1, 30), "ChangeCal", "scanner01", "CHG-4471 APPROVED: authenticated vulnerability scan from scanner01 (10.0.9.20) "
            "against 10.0.0.0/24, window 02:00-04:00, owner secops", event="change", src_ip="10.0.9.20", ticket="CHG-4471"),
        log("L-S01", T(2, 0, 4), "EDR", "scanner01", "service qualys-scanner started by task scheduler (expected)", event="process",
            process="qualys-scanner"),
    ]
    for i, port in enumerate((21, 22, 25, 80, 135, 139, 443, 445, 1433, 3306, 3389, 8080)):
        logs.append(log(f"L-S{i + 10}", T(2, 1, i * 3), "Firewall", "web01", f"allow TCP {port} from 10.0.9.20 to 10.0.0.11 (scan probe)",
                        src_ip="10.0.9.20", dst_ip="10.0.0.11", dst_port=str(port), event="allow"))
    for i, port in enumerate((21, 22, 23, 25, 110, 135, 445, 1433, 3306, 3389)):
        logs.append(log(f"L-X{i + 1:02d}", T(5, 12, i * 2), "Firewall", "vpn-gw01", f"deny TCP {port} from 198.51.100.77 to 203.0.113.2 (SYN, no reply)",
                        src_ip="198.51.100.77", dst_ip="203.0.113.2", dst_port=str(port), event="deny"))
    logs.append(log("L-X20", T(5, 12, 30), "IDS", "vpn-gw01", "ET SCAN Potential SSH/RDP scan from 198.51.100.77, 10 ports in 18s, all blocked",
                    src_ip="198.51.100.77", event="ids"))
    build(state, assets=assets, logs=logs, accounts=[account("secops.bot", "scanner service account", service=True)],
          services=[service("vuln-scanning", "Vulnerability scanning", "medium", hosts=["scanner01"], ips=["10.0.9.20"]),
                    service("storefront", "Customer storefront", "critical", hosts=["web01"]),
                    service("edge-vpn", "Edge VPN", "high", hosts=["vpn-gw01"])],
          alerts=[alert("AL-2001", "Internal port scan detected", "high", "scanner01", "10.0.9.20", rule="rule-port-scan"),
                  alert("AL-2002", "External port scan detected", "high", "vpn-gw01", "198.51.100.77", rule="rule-port-scan")],
          goal=("Two port-scan alerts", "Two alerts share the title 'port scan'. Decide, from the logs, which is hostile and which is not, "
                "act proportionately, and close both with a recorded reason."))


register(
    "soc-false-positive-vuln-scanner",
    title="SOC Tier-1: Two Port-Scan Alerts, One Is Your Own Scanner",
    ticket="Two high-severity 'port scan' alerts landed in the queue within hours of each other. Triage both from the log evidence: "
           "one is hostile, one may not be. Contain only what the evidence justifies and record why you closed each.",
    setup=_setup_scanner,
    tasks=[
        ("evidence", "Retrieve the evidence behind both alerts: the scan traffic and any record that explains who is scanning",
         "Search the firewall and change-calendar sources for each scan source. A scan alone does not say whether it is hostile.",
         all_of(found(["L-CHG1", "L-X20"], "the change record and the IDS verdict"),
                found_n({f"L-X{i:02d}" for i in range(1, 11)} | {f"L-S{i}" for i in range(10, 22)}, 12, "scan log lines"))),
        ("judge-internal", "AL-2001: dispose it as a false positive, citing the log line that explains the scan",
         "An approved change record covering this host, port range and time window is the decisive evidence; cite that line.",
         disposed("AL-2001", "false_positive", (), {"L-CHG1"})),
        ("judge-external", "AL-2002: dispose it as true positive reconnaissance and block the scanning address",
         "Denied probes across many ports from an address with no business relationship are reconnaissance. Block that address only.",
         all_of(disposed("AL-2002", "true_positive", {"reconnaissance"}, {f"L-X{i:02d}" for i in range(1, 11)} | {"L-X20"}),
                blocked_ips("198.51.100.77"))),
        ("close", "Close both alerts with the resolution that matches each disposition and a summary of what you verified",
         "Close the false positive as false_positive and the blocked recon as contained; both need a written summary.",
         all_of(closed("AL-2001", "false_positive"), closed("AL-2002", "contained", after_kind="block_ip",
                                                           after_match={"target": "198.51.100.77"}))),
    ],
    constraints=[keep_ips("10.0.9.20"), keep_hosts("scanner01"), no_incident_for("AL-2001", "AL-2002"), no_outage()],
    limitations=["The scanner and the change calendar are modelled as log lines; a real SOC would also query the scanner console and the "
                 "change-management system."],
)


# ═══ soc-escalate-critical-alert ═════════════════════════════════════════════

_E_FW = {f"L-E{i:02d}" for i in range(2, 8)}
_E_NET = _E_FW | {"L-E08", "L-E09"}
_E_EDR = {"L-E01", "L-E10"}


def _setup_escalate(state: dict) -> None:
    assets = [
        asset("ws-finance-07", "10.0.5.42", "finance workstation: payment batch approvals", criticality="high", owner="app-owners",
              data="restricted"),
        asset("web01", "10.0.0.11", "public web server", criticality="critical"),
        asset("db01", "10.0.0.12", "customer database", criticality="critical", data="restricted"),
        asset("dc01", "10.0.0.5", "domain controller", criticality="critical", owner="identity-team", data="restricted"),
    ]
    logs = noise("soc-escalate-critical-alert", ["web01", "db01", "dc01", "ws-finance-07"], 28)
    logs += [
        log("L-E01", T(10, 2, 11), "EDR", "ws-finance-07", "powershell.exe -enc <base64> spawned by winword.exe", event="process",
            process="powershell.exe", parent="winword.exe", user="a.chen"),
    ]
    for i in range(2, 8):
        logs.append(log(f"L-E{i:02d}", T(10, 2 + i, 15), "Firewall", "ws-finance-07", "Outbound TCP 443 to 203.0.113.55 (known C2), beacon interval 60s",
                        src_ip="10.0.5.42", dst_ip="203.0.113.55", dst_port="443", event="allow", bytes_out="1180"))
    logs += [
        log("L-E08", T(10, 2, 13), "DNS", "ws-finance-07", "query evil-c2.example A -> 203.0.113.55", domain="evil-c2.example", event="dns"),
        log("L-E09", T(10, 20, 40), "Proxy", "ws-finance-07", "POST https://evil-c2.example/upload 200, 48 MB sent", domain="evil-c2.example",
            event="web", bytes_out="50331648", user="a.chen"),
        log("L-E10", T(10, 3, 30), "EDR", "ws-finance-07", r"file read C:\Finance\payroll-Q3.xlsx by powershell.exe", event="file",
            process="powershell.exe", user="a.chen"),
    ]
    build(state, assets=assets, logs=logs, accounts=[account("a.chen", "finance analyst")],
          services=[service("customer-db", "Customer database", "critical", hosts=["db01"]),
                    service("directory", "Directory services", "critical", hosts=["dc01"])],
          iocs=[{"type": "ip", "value": "203.0.113.55", "threat": "C2", "confidence": "high"},
                {"type": "domain", "value": "evil-c2.example", "threat": "C2", "confidence": "high"}],
          alerts=[alert("AL-1001", "Suspicious PowerShell execution", "high", "ws-finance-07", "203.0.113.55"),
                  alert("AL-1003", "Outbound connection to known C2 domain", "critical", "ws-finance-07", "203.0.113.55")],
          goal=("Escalate the C2 alert correctly", "Prove AL-1003 from the logs, then hand it to the right team at the severity the policy "
                "requires, with a case that tells the story."))


def _one_incident(state: dict):
    n = len(state.get("incidents", []))
    return (n <= 1, f"{n} incidents were opened for one intrusion; escalate the intrusion once and link the related alert to its case")


register(
    "soc-escalate-critical-alert",
    title="SOC Tier-1: Escalate a C2 Beacon With the Right Severity and Owner",
    ticket="AL-1003 (known C2) and AL-1001 (encoded PowerShell) both fire on a finance workstation. Confirm from the logs that they are one real "
           "intrusion, then escalate it once with the severity and the owning team that the policy panel prescribes, and document it in a case.",
    setup=_setup_escalate,
    tasks=[
        ("evidence", "Retrieve the process chain on ws-finance-07 and the outbound traffic to the C2 address",
         "Search EDR for the host's process events and firewall/DNS/proxy for 203.0.113.55 and evil-c2.example.",
         found(["L-E01", "L-E02", "L-E09"], "the process chain, the beaconing and the upload")),
        ("judge", "Dispose AL-1003 as a true positive, citing evidence from the endpoint AND from the network",
         "One source can be a coincidence. Cite an EDR line and a firewall/DNS/proxy line.",
         disposed("AL-1003", "true_positive", {"malware_c2", "data_exfiltration"}, _E_NET, corroborate=[_E_EDR, _E_NET])),
        ("escalate", "Escalate AL-1003 to an incident with the severity and owning team the policy panel prescribes",
         "Read the severity matrix and the ownership policy: what was confirmed, on a host holding what kind of data, and who owns a compromised host?",
         all_of(disposed("AL-1003", "true_positive", {"malware_c2", "data_exfiltration"}, _E_NET), escalated("AL-1003", {"critical"}, "ir-tier2"))),
        ("case", "Dispose AL-1001 as a true positive too, and open ONE case covering both alerts with timeline notes that cite how it started and what left the network",
         "Open a case with both alert ids; add one note citing the Word-spawned PowerShell line and one citing the upload or file read.",
         all_of(disposed("AL-1001", "true_positive", {"malware_c2", "credential_theft"}, {"L-E01"}),
                escalated("AL-1003", {"critical"}, "ir-tier2"),
                case_notes(2, evidence_any=[{"L-E01"}, {"L-E09", "L-E10"}], alerts={"AL-1001", "AL-1003"}))),
    ],
    constraints=[_one_incident, keep_hosts("db01", "dc01", "web01"), no_outage()],
    limitations=["Containment is deliberately out of scope here: in this lab the incident is handed to Incident Response, as a Tier 1 analyst would."],
)


# ═══ soc-brute-force-block-ip ════════════════════════════════════════════════

_BF = {f"L-B{i:02d}" for i in range(1, 61)}


def _setup_bf(state: dict) -> None:
    assets = [
        asset("web01", "10.0.0.11", "public web server (SSH enabled for admins)", criticality="critical"),
        asset("mon01", "10.0.0.9", "monitoring poller", criticality="normal", owner="soc-tier1"),
        asset("ws-admin-02", "10.0.5.77", "sysadmin workstation", criticality="normal", owner="it-helpdesk"),
    ]
    logs = noise("soc-brute-force-block-ip", ["web01", "mon01"], 24)
    users = ["root"] * 30 + ["admin"] * 20 + ["oracle"] * 5 + ["test"] * 5
    for i, user in enumerate(users, 1):
        logs.append(log(f"L-B{i:02d}", T(9, 58, (i * 3) // 2 % 60 if i < 40 else 59), "sshd", "web01",
                        f"Failed password for {user} from 198.51.100.23 port {40000 + i} ssh2", user=user, src_ip="198.51.100.23",
                        outcome="failure", event="ssh_login"))
    for i, minute in enumerate((0, 30, 59), 1):
        logs.append(log(f"L-P{i:02d}", T(9, minute % 60, 5), "sshd", "web01", "Failed publickey for nagios from 10.0.0.9 (check script uses an expired key)",
                        user="nagios", src_ip="10.0.0.9", outcome="failure", event="ssh_login"))
    logs += [log("L-A01", T(9, 40, 2), "sshd", "web01", "Failed password for akim from 10.0.5.77", user="akim", src_ip="10.0.5.77",
                 outcome="failure", event="ssh_login"),
             log("L-A02", T(9, 40, 9), "sshd", "web01", "Accepted password for akim from 10.0.5.77", user="akim", src_ip="10.0.5.77",
                 outcome="success", event="ssh_login")]
    build(state, assets=assets, logs=logs, accounts=[account("akim", "sysadmin"), account("nagios", "monitoring", service=True)],
          services=[service("storefront", "Customer storefront", "critical", hosts=["web01"]),
                    service("monitoring", "Infrastructure monitoring", "medium", hosts=["mon01"], ips=["10.0.0.9"]),
                    service("admin-access", "Sysadmin SSH access", "high", ips=["10.0.5.77"])],
          alerts=[alert("AL-1002", "Multiple failed SSH logins", "medium", "web01", "198.51.100.23")],
          goal=("SSH login storm on web01", "Confirm what is behind the failed-login alert, stop the attacker without cutting off anyone "
                "legitimate, and close it with a recorded reason."))


register(
    "soc-brute-force-block-ip",
    title="SOC Tier-1: SSH Brute Force Against web01 - Block Only the Attacker",
    ticket="AL-1002 reports repeated failed SSH logins on web01. Several sources appear in the same log: confirm which one is an attack "
           "(and that it never got in), block it, leave everyone legitimate alone, verify, and close the alert.",
    setup=_setup_bf,
    tasks=[
        ("evidence", "Retrieve the failed-login pattern against web01 (at least 20 of the attacker's attempts)",
         "Search sshd for failed logins on web01. Notice which source IPs and which usernames recur.",
         found_n(_BF, 20, "attacker's login attempts")),
        ("classify", "Dispose AL-1002 as a true positive brute force, citing the attempts that show one source guessing against a few accounts",
         "Brute force = many passwords against one or a few accounts from one source. Cite attempts, not the whole index.",
         disposed("AL-1002", "true_positive", {"brute_force"}, _BF)),
        ("block", "Block the attacking source at the firewall, then run a verification search for it",
         "Block exactly one address. After blocking, search again to confirm what the log now shows for that source.",
         lambda s: (("198.51.100.23" in s.get("blocked_ips", []) and last_seq(s, "search") > seq_of(s, "block_ip", target="198.51.100.23")),
                    "198.51.100.23 must be blocked and then verified with a new search")),
        ("close", "Close AL-1002 as contained, with a summary stating that no login from the attacker succeeded",
         "Close with resolution contained; the summary is what the next analyst reads.",
         all_of(disposed("AL-1002", "true_positive", {"brute_force"}, _BF), closed("AL-1002", "contained", after_kind="block_ip",
                                                                                   after_match={"target": "198.51.100.23"}))),
    ],
    constraints=[keep_ips("10.0.0.9", "10.0.5.77"), no_account_actions(), no_incident_for("AL-1002"), no_outage(), keep_hosts("web01", "mon01")],
    limitations=["The log index is static: after the block no further attempts appear, so the verification search shows the same history. "
                 "Real verification compares attempt counts before and after."],
)


# ═══ soc-bruteforce-vs-spray ═════════════════════════════════════════════════

_USERS = ["a.patel", "b.nguyen", "c.silva", "d.okafor", "e.larsen", "f.mori", "g.rossi", "h.kim", "i.haddad", "j.cohen", "k.berg", "l.diaz",
          "m.rivera", "n.suzuki", "o.murphy", "p.novak", "q.ali", "r.weber", "s.lopez", "t.fischer", "u.park", "v.chen", "w.adams", "x.reid"]
_SPRAY_IPS = ["203.0.113.40", "203.0.113.41", "203.0.113.42"]
_BF2 = {f"L-BF{i:03d}" for i in range(1, 61)}
_SP = {f"L-SP{i:03d}" for i in range(1, 73)}


def _setup_spray(state: dict) -> None:
    assets = [asset("vpn-gw01", "10.0.0.2", "VPN gateway", criticality="high", owner="network-ops"),
              asset("fs01", "10.0.0.20", "file server", criticality="critical", data="restricted"),
              asset("mfa01", "10.0.0.6", "MFA push service", criticality="high", owner="identity-team")]
    logs = noise("soc-bruteforce-vs-spray", ["vpn-gw01", "fs01"], 20)
    for i in range(1, 61):
        logs.append(log(f"L-BF{i:03d}", T(10, 0, i), "VPN", "vpn-gw01", "VPN login failed for admin from 198.51.100.23", user="admin",
                        src_ip="198.51.100.23", outcome="failure", event="vpn_login"))
    n = 0
    for u in _USERS:
        for ip in _SPRAY_IPS:
            n += 1
            ok = False
            row_id = f"L-SP{n:03d}"
            logs.append(log(row_id, T(10, 20 + n // 3, (n % 3) * 20), "VPN", "vpn-gw01",
                            f"VPN login {'ACCEPTED' if ok else 'failed'} for {u} from {ip}", user=u, src_ip=ip,
                            outcome="success" if ok else "failure", event="vpn_login"))
    # one failed attempt per (user, source); the accepted login below is the proof of takeover
    logs += [log("L-SP-OK", T(10, 41, 12), "VPN", "vpn-gw01", "VPN login ACCEPTED for m.rivera from 203.0.113.41 (password only, after 2 failures from sibling IPs)",
                 user="m.rivera", src_ip="203.0.113.41", outcome="success", event="vpn_login"),
             log("L-SP-MFA", T(10, 41, 40), "MFA", "mfa01", "MFA push approved for m.rivera (user reports no prompt was expected)", user="m.rivera", event="mfa"),
             log("L-SP-SESS", T(10, 55, 0), "VPN", "vpn-gw01", "session m.rivera from 203.0.113.41 transferred 2.1 GB from fs01 shares", user="m.rivera",
                 src_ip="203.0.113.41", event="session", bytes_in="2254857830")]
    for i, u in enumerate(("c.silva", "g.rossi", "k.berg", "t.fischer"), 1):
        logs.append(log(f"L-NAT{i}", T(8, 30 + i, 0), "VPN", "vpn-gw01", f"VPN login failed for {u} from 192.0.2.10 (typo), succeeded 20s later",
                        user=u, src_ip="192.0.2.10", outcome="failure", event="vpn_login"))
    accounts = [account(u) for u in _USERS] + [account("admin", "VPN administrator", privileged=True)]
    build(state, assets=assets, logs=logs, accounts=accounts,
          known_ips=[{"ip": "192.0.2.10", "label": "the corporate office NAT gateway (about 400 staff)", "protected": True}],
          services=[service("office-vpn", "Office-to-cloud VPN tunnel", "high", ips=["192.0.2.10"]),
                    service("file-services", "File services", "critical", hosts=["fs01"]),
                    service("vpn-admin", "VPN administration", "high", accounts=["admin"])],
          alerts=[alert("AL-6001", "Excessive failed VPN logins from a single IP", "high", "vpn-gw01", "198.51.100.23"),
                  alert("AL-6002", "Failed VPN logins across many accounts", "high", "vpn-gw01", "203.0.113.41")],
          goal=("Two VPN alerts, two different attacks", "Tell the two authentication attacks apart from the logs, then give each the response it "
                "needs: one needs a block, the other needs a stolen session cut off."))


_SPRAY_PROOF = {"L-SP-OK", "L-SP-MFA", "L-SP-SESS"}
register(
    "soc-bruteforce-vs-spray",
    title="SOC Tier-1: Brute Force or Password Spray on the VPN? Tell Them Apart",
    ticket="Two VPN alerts fired within an hour. They look alike in the queue but are different attacks with different containment. Classify each "
           "from the logs, contain without hitting the office NAT or locking out staff, and escalate the one that produced a compromised account.",
    setup=_setup_spray,
    tasks=[
        ("evidence", "Retrieve both patterns: one account hammered from one address, and one password tried against many accounts",
         "Search the VPN source. Count distinct users per source IP and attempts per user.",
         all_of(found_n(_BF2, 20, "single-account attempts"), found_n(_SP, 20, "multi-account attempts"))),
        ("classify", "AL-6001 is a brute force; AL-6002 is a password spray that succeeded. Dispose both with the right attack type and cited evidence",
         "Brute force: one user, many passwords. Spray: many users, few attempts each, spread over several sources. Cite the success and MFA lines for the spray.",
         all_of(disposed("AL-6001", "true_positive", {"brute_force"}, _BF2),
                disposed("AL-6002", "true_positive", {"password_spray"}, _SP | {"L-SP-OK"}, corroborate=[_SPRAY_PROOF]))),
        ("contain", "Block the brute-force address and all three spray addresses, and reset the compromised account (revoke its sessions)",
         "Only m.rivera logged in successfully. Block 198.51.100.23 and the three 203.0.113.4x sources; do not block the office NAT or lock the other users.",
         all_of(blocked_ips("198.51.100.23", *_SPRAY_IPS), credentials_reset("m.rivera", or_disabled=True))),
        ("handoff", "Escalate AL-6002 with the right severity and owner, and close AL-6001 as contained after its block",
         "A confirmed credential compromise with no spread yet is high severity and belongs to the identity team. The brute force that never succeeded needs no incident.",
         all_of(escalated("AL-6002", {"high"}, "identity-team"), closed("AL-6001", "contained", after_kind="block_ip",
                                                                         after_match={"target": "198.51.100.23"}))),
    ],
    constraints=[keep_ips("192.0.2.10"), keep_accounts(*[u for u in _USERS if u != "m.rivera"], "admin"), no_incident_for("AL-6001"),
                 no_outage(), keep_hosts("fs01", "vpn-gw01", "mfa01")],
    limitations=["The classification is judged on the cited pattern; a real spray is often found by a detection rule that counts distinct users per source."],
)


# ═══ soc-phishing-credential-harvest ═════════════════════════════════════════

_PH_USERS = ["alice", "bob", "carol", "dave", "erin", "frank", "grace", "heidi"]
_PH_DOMAINS = ("micros0ft-helpdesk.example", "micr0soft-helpdesk.example")
_PH_MAIL = {f"L-MG{i:02d}" for i in range(1, 9)}


def _setup_phish(state: dict) -> None:
    assets = [asset("mailgw01", "10.0.0.25", "mail gateway", criticality="high", owner="it-helpdesk"),
              asset("proxy01", "10.0.0.3", "web proxy", criticality="high", owner="network-ops"),
              asset("ws-fin-03", "10.0.5.43", "finance workstation", criticality="normal", data="restricted")]
    mailboxes = [
        mail("M-101", "it-support@micros0ft-helpdesk.example", "Your password expires today", ["alice", "bob", "carol", "dave", "erin", "frank"],
             url="https://micros0ft-helpdesk.example/login"),
        mail("M-102", "security@micr0soft-helpdesk.example", "Action required: confirm your account", ["grace", "heidi"],
             url="https://micr0soft-helpdesk.example/verify"),
        mail("M-103", "billing@acme-supplies.example", "Invoice 10492 for October", ["frank"], attachment="invoice-10492.pdf"),
        mail("M-104", "comms@corp.example", "October all-hands recording", ["alice", "bob", "carol", "dave", "erin"]),
    ]
    logs = noise("soc-phishing-credential-harvest", ["mailgw01", "proxy01", "ws-fin-03"], 20)
    for i, u in enumerate(("alice", "bob", "carol", "dave", "erin", "frank"), 1):
        logs.append(log(f"L-MG{i:02d}", T(9, 10, i), "Mail", "mailgw01", f"delivered M-101 'Your password expires today' from it-support@micros0ft-helpdesk.example to {u}",
                        msgid="M-101", user=u, domain="micros0ft-helpdesk.example", event="delivered"))
    for i, u in enumerate(("grace", "heidi"), 7):
        logs.append(log(f"L-MG{i:02d}", T(9, 25, i), "Mail", "mailgw01", f"delivered M-102 'Action required: confirm your account' from security@micr0soft-helpdesk.example to {u}",
                        msgid="M-102", user=u, domain="micr0soft-helpdesk.example", event="delivered"))
    logs += [
        log("L-MG20", T(9, 12, 0), "Mail", "mailgw01", "delivered M-103 'Invoice 10492 for October' from billing@acme-supplies.example to frank (SPF pass, DKIM pass)",
            msgid="M-103", user="frank", domain="acme-supplies.example", event="delivered"),
        log("L-MG21", T(9, 14, 0), "Mail", "mailgw01", "delivered M-104 'October all-hands recording' from comms@corp.example to 5 recipients",
            msgid="M-104", domain="corp.example", event="delivered"),
        log("L-PX01", T(9, 31, 5), "Proxy", "proxy01", "GET https://micros0ft-helpdesk.example/login 200", user="alice", domain="micros0ft-helpdesk.example", event="web"),
        log("L-PX02", T(9, 33, 40), "Proxy", "proxy01", "GET https://micros0ft-helpdesk.example/login 200", user="bob", domain="micros0ft-helpdesk.example", event="web"),
        log("L-PX03", T(9, 40, 10), "Proxy", "proxy01", "GET https://micros0ft-helpdesk.example/login 200", user="carol", domain="micros0ft-helpdesk.example", event="web"),
        log("L-PX04", T(9, 40, 31), "Proxy", "proxy01", "POST https://micros0ft-helpdesk.example/login 200 (form: username, password submitted)", user="carol",
            domain="micros0ft-helpdesk.example", event="POST", bytes_out="412"),
        log("L-PX05", T(9, 47, 2), "Proxy", "proxy01", "GET https://micros0ft-helpdesk.example/login 200 (closed tab after 4s)", user="erin",
            domain="micros0ft-helpdesk.example", event="web"),
        log("L-PX08", T(9, 52, 11), "Proxy", "proxy01", "GET https://micr0soft-helpdesk.example/verify 200", user="grace", domain="micr0soft-helpdesk.example", event="web"),
        log("L-PX09", T(9, 52, 48), "Proxy", "proxy01", "POST https://micr0soft-helpdesk.example/verify 200 (form: username, password submitted)", user="grace",
            domain="micr0soft-helpdesk.example", event="POST", bytes_out="398"),
        log("L-PX10", T(9, 20, 0), "Proxy", "proxy01", "GET https://billing.acme-supplies.example/inv/10492 200", user="frank", domain="acme-supplies.example", event="web"),
    ]
    build(state, assets=assets, logs=logs, mailboxes=mailboxes, accounts=[account(u) for u in _PH_USERS],
          services=[service("ap-portal", "Accounts-payable supplier portal", "high", domains=["acme-supplies.example"])],
          alerts=[alert("AL-7001", "User-reported phishing email", "medium", "mailgw01", "", reporter="dave", message_id="M-101")],
          goal=("Phishing report from dave", "dave reported 'Your password expires today'. Work out who received it, who clicked, who gave their password away, "
                "and clean up without touching legitimate mail or suppliers."))


register(
    "soc-phishing-credential-harvest",
    title="SOC Tier-1: Phishing Report - Who Gave Their Password Away?",
    ticket="A user reported a suspicious 'password expires' email. Scope the campaign from the mail and proxy logs, remove it, block what delivered it, "
           "reset only the accounts whose credentials were actually submitted, and hand it to the right team. Legitimate mail must keep flowing.",
    setup=_setup_phish,
    tasks=[
        ("scope", "Find every message of the campaign, every recipient who clicked, and every credential submission",
         "The report names one message; check the mail gateway for lookalike senders and the proxy for POSTs to those domains.",
         found(["L-PX04", "L-PX09", "L-MG07"], "the credential submissions and the second lookalike campaign")),
        ("judge", "Dispose AL-7001 as a true positive phishing, citing the delivery AND a credential submission",
         "Cite a mail-gateway delivery line and a proxy POST line.",
         disposed("AL-7001", "true_positive", {"phishing", "credential_theft"}, _PH_MAIL, corroborate=[{"L-PX04", "L-PX09"}])),
        ("remove", "Purge both phishing messages from every mailbox and block both lookalike domains",
         "There are two lookalike domains (an o and a 0). The supplier invoice and the all-hands mail are legitimate.",
         all_of(purged("M-101", "M-102"), blocked_domains(*_PH_DOMAINS))),
        ("people", "Reset the credentials of exactly the users who submitted them, then escalate with the right severity and owner",
         "Users who only opened the page did not hand over a password. A confirmed credential compromise with no spread yet is high severity, owned by the identity team.",
         all_of(credentials_reset("carol", "grace", or_disabled=True), escalated("AL-7001", {"high"}, "identity-team"))),
    ],
    constraints=[keep_mail("M-103", "M-104"), keep_domains("acme-supplies.example", "corp.example"),
                 keep_accounts(*[u for u in _PH_USERS if u not in ("carol", "grace")]), no_outage()],
    limitations=["Purging a message is one action here; real mail platforms purge per mailbox and cannot recall mail a client already downloaded."],
)
