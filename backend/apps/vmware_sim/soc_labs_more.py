"""SOC labs, family 3 (18 labs): identity and cloud attacks, tunnelling and beaconing, insider and ransomware, web attacks,
enrichment, de-duplication, benign look-alikes, and detection engineering (rule tuning with replay, log-source health,
ATT&CK mapping, retro-hunt). Every task reads the analyst's recorded work; the "right answer" lives in the closures below."""

from __future__ import annotations

from . import soc_casework as cw
from . import soc_eng
from .soc_labs import (
    T, account, alert, all_of, asset, blocked_domains, blocked_ips, build, case_notes, closed, credentials_reset, disabled, disposed,
    escalated, found, isolated, keep_accounts, keep_domains, keep_hosts, keep_ips, keep_mail, log, mail, no_incident_for, no_outage,
    noise, purged, register, scope_is, seq_of, service,
)


def found_n(ids, n: int, what: str):
    ids = set(ids)

    def p(state: dict):
        got = len(ids & set(state.get("seen_logs") or []))
        return (got >= n, f"you have retrieved {got} of the {what}; pull at least {n} to confirm the pattern")
    return p


def only_reset(*users: str):
    def p(state: dict):
        got = {e.get("target") for e in cw.entries(state, "reset_credentials")}
        if got != set(users):
            extra = sorted(got - set(users))
            return False, ("credentials were reset for accounts the logs do not implicate: " + ", ".join(extra)) if extra else \
                f"credentials not yet reset for: {', '.join(sorted(set(users) - got))}"
        return True, ""
    return p


def scoped_before(hosts):
    def p(state: dict):
        scope = seq_of(state, "case_scope")
        if not scope:
            return False, "record the case scope before you contain"
        for h in hosts:
            iso = cw.entries(state, "isolate_host", target=h)
            if iso and iso[0]["seq"] < scope:
                return False, f"{h} was isolated before the scope was recorded"
        return True, ""
    return p


def enriched(*aids: str):
    def p(state: dict):
        left = [a for a in aids if not (cw.find(state.get("alerts", []), "id", a) or {}).get("enriched")]
        return (not left, f"not enriched against threat intel yet: {', '.join(left)}")
    return p


# ═══ 1 soc-impossible-travel-mfa-fatigue ═════════════════════════════════════

def _setup_travel(state):
    assets = [asset("vpn-gw01", "10.0.0.2", "VPN gateway", criticality="high", owner="network-ops"),
              asset("mail01", "10.0.0.8", "mail server", criticality="high")]
    logs = noise("soc-impossible-travel-mfa-fatigue", ["vpn-gw01", "mail01"], 24)
    logs += [log("L-IT01", T(9, 2), "EntraID", "vpn-gw01", "sign-in success m.rossi from 81.2.69.142 (London, GB), managed laptop, MFA satisfied", user="m.rossi", src_ip="81.2.69.142", event="signin", outcome="success")]
    for i in range(6):
        logs.append(log(f"L-IT{i + 2:02d}", T(9, 10 + i // 2, 10 + (i % 2) * 25), "EntraID", "vpn-gw01", "MFA push DENIED by user m.rossi (not me)", user="m.rossi", src_ip="105.112.40.9", event="mfa", outcome="denied"))
    logs += [log("L-IT08", T(9, 16, 3), "EntraID", "vpn-gw01", "sign-in success m.rossi from 105.112.40.9 (Lagos, NG), unknown device, MFA push APPROVED after 6 prompts", user="m.rossi", src_ip="105.112.40.9", event="signin", outcome="success"),
             log("L-IT09", T(9, 20, 41), "Exchange", "mail01", "inbox rule created on m.rossi: forward all mail to drop.box77@mailbox.example, hidden", user="m.rossi", src_ip="105.112.40.9", event="mailrule"),
             log("L-IT10", T(10, 0, 5), "EntraID", "vpn-gw01", "sign-in success k.novak from 203.0.113.9 (London, GB: corporate VPN egress)", user="k.novak", src_ip="203.0.113.9", event="signin", outcome="success"),
             log("L-IT11", T(10, 3, 12), "EntraID", "vpn-gw01", "sign-in success k.novak from 52.17.4.4 (Dublin, IE: egress of the company SASE proxy, same managed device id)", user="k.novak", src_ip="52.17.4.4", event="signin", outcome="success")]
    build(state, assets=assets, logs=logs, accounts=[account("m.rossi"), account("k.novak")],
          known_ips=[{"ip": "203.0.113.9", "label": "corporate VPN egress", "protected": True}, {"ip": "52.17.4.4", "label": "company SASE proxy egress", "protected": True}],
          services=[service("email", "Staff email", "high", hosts=["mail01"], accounts=["m.rossi"]), service("remote-access", "Remote access", "high", ips=["203.0.113.9", "52.17.4.4"])],
          alerts=[alert("AL-4101", "Impossible travel: m.rossi", "high", "vpn-gw01", "105.112.40.9"), alert("AL-4102", "Impossible travel: k.novak", "medium", "vpn-gw01", "52.17.4.4")],
          goal=("Two impossible-travel alerts", "Two users 'travelled' faster than a plane. Decide which is an account takeover and which is your own network egress, then act on the real one only."))


register(
    "soc-impossible-travel-mfa-fatigue", title="SOC Tier-1: Impossible Travel, One Account Takeover and One SASE Look-Alike",
    ticket="Two impossible-travel alerts. m.rossi signed in from London then Lagos fourteen minutes later; k.novak from London then Dublin in three. Work out which login is real, "
           "which user is the victim of MFA prompt bombing, and contain the real one without disabling accounts that did nothing wrong.",
    setup=_setup_travel,
    tasks=[
        ("evidence", "Retrieve the sign-ins, MFA prompts and the mailbox rule for m.rossi and the two sign-ins of k.novak",
         "Search EntraID by user. Note the device, the number of MFA prompts and where the second sign-in's address belongs.",
         found(["L-IT01", "L-IT02", "L-IT08", "L-IT09", "L-IT10", "L-IT11"], "both users' sign-ins, the MFA denials and the hidden forwarding rule")),
        ("judge", "Dispose AL-4101 as a true positive (credential theft) and AL-4102 as a false positive, citing the decisive line each",
         "A user who denied six pushes and then 'approved' one from a new device, followed by a hidden forward rule, was taken over. A sign-in from the SASE proxy egress is not travel.",
         all_of(disposed("AL-4101", "true_positive", {"credential_theft"}, {"L-IT08", "L-IT09"}), disposed("AL-4102", "false_positive", {"none"}, {"L-IT11"}))),
        ("contain", "Reset m.rossi's credentials and block the Lagos address 105.112.40.9",
         "Reset, do not disable: email depends on the account. Block only the attacker's address.",
         all_of(credentials_reset("m.rossi"), blocked_ips("105.112.40.9"))),
        ("handoff", "Escalate AL-4101 with the severity and team the policy prescribes",
         "A confirmed stolen credential with no spread is high severity and belongs to the identity team.", escalated("AL-4101", {"high"}, "identity-team")),
    ],
    constraints=[keep_accounts("k.novak", "m.rossi"), keep_ips("203.0.113.9", "52.17.4.4"), no_outage(("high", "critical"))],
    limitations=["Sign-in geography is authored text; a real identity provider scores risk with many more signals."])


# ═══ 2 soc-dns-tunneling-exfil ═══════════════════════════════════════════════

TUN = "exfil-dns.example"
_TUN_IDS = [f"L-DT{i:02d}" for i in range(1, 31)]


def _setup_tunnel(state):
    assets = [asset("ws-dev-09", "10.0.6.19", "developer workstation (source code)", criticality="high", data="restricted"),
              asset("backup01", "10.0.0.21", "backup server", criticality="normal"), asset("dns01", "10.0.0.3", "internal DNS resolver", criticality="critical")]
    logs = noise("soc-dns-tunneling-exfil", ["ws-dev-09", "backup01", "dns01"], 30)
    for i, lid in enumerate(_TUN_IDS):
        label = ("MFRGGZDFMZTWQ2LKNNWG23TPOQ" + str(i) * 4)[:44]
        logs.append(log(lid, T(11, i, 7), "DNS", "ws-dev-09", f"query {label}.t.{TUN} TXT -> 220 byte answer", domain=TUN, event="dns", src_ip="10.0.6.19"))
    logs += [log("L-DT40", T(8, 0, 0), "ChangeCal", "backup01", "CHG-5011 APPROVED: offsite backup replication to backup.vendor-cloud.example (heavy DNS lookups expected)", event="change", ticket="CHG-5011"),
             log("L-DT41", T(8, 5, 3), "DNS", "backup01", "query node7.backup.vendor-cloud.example A -> 198.18.9.9", domain="backup.vendor-cloud.example", event="dns", src_ip="10.0.0.21")]
    build(state, assets=assets, logs=logs, accounts=[account("dev.lee")],
          services=[service("dns", "Internal DNS", "critical", hosts=["dns01"]), service("offsite-backup", "Offsite backup", "high", domains=["backup.vendor-cloud.example"], hosts=["backup01"])],
          alerts=[alert("AL-4201", "High-volume DNS TXT queries", "high", "ws-dev-09", "10.0.6.19"), alert("AL-4202", "DNS query volume anomaly", "medium", "backup01", "10.0.0.21")],
          goal=("Two DNS volume alerts", "One host is sending data out inside DNS queries; the other is a planned replication. Prove which, contain the first, leave the second alone."))


register(
    "soc-dns-tunneling-exfil", title="SOC Tier-2: Data Leaving Inside DNS Queries",
    ticket="Two DNS-volume alerts fired. ws-dev-09 sends hundreds of TXT lookups with long encoded labels to one domain; backup01 also floods DNS but a change record exists. "
           "Confirm the tunnel, contain exactly it, and close the planned traffic correctly.",
    setup=_setup_tunnel,
    tasks=[
        ("evidence", "Retrieve at least 15 of the tunnel queries and the change record explaining the backup traffic",
         "Filter DNS by the exact domain. Look at the label length and answer size; then look up the change calendar for backup01.",
         all_of(found_n(_TUN_IDS, 15, "tunnel queries"), found(["L-DT40", "L-DT41"], "the change record and the backup's lookups"))),
        ("judge", "Dispose AL-4201 as a true positive (DNS tunnelling) and AL-4202 as a false positive",
         "Encoded, ever-changing labels under one domain are the tunnel; a replication named in an approved change is not.",
         all_of(disposed("AL-4201", "true_positive", {"dns_tunneling", "data_exfiltration"}, set(_TUN_IDS)), disposed("AL-4202", "false_positive", {"none"}, {"L-DT40"}))),
        ("contain", "Block the tunnel domain and isolate ws-dev-09",
         "Block exfil-dns.example exactly, not the vendor domain. Isolate the source host.", all_of(blocked_domains(TUN), isolated("ws-dev-09"))),
        ("handoff", "Escalate AL-4201 with the right severity and owner",
         "Confirmed exfiltration from a host holding restricted data is critical; a compromised host belongs to Incident Response.", escalated("AL-4201", {"critical"}, "ir-tier2")),
    ],
    constraints=[keep_domains("backup.vendor-cloud.example"), keep_hosts("backup01", "dns01"), no_outage(("critical", "high"))],
    limitations=["Query volume and label entropy are authored; real detections compute them over days of resolver logs."])


# ═══ 3 soc-c2-beaconing-periodic ═════════════════════════════════════════════

BEACON = "198.51.100.200"
_BC = [f"L-BC{i:02d}" for i in range(1, 25)]


def _setup_beacon(state):
    assets = [asset("ws-acct-05", "10.0.5.55", "accounting workstation", criticality="normal", data="internal"),
              asset("ws-it-01", "10.0.5.10", "IT workstation (patch client)", criticality="normal", owner="it-helpdesk")]
    logs = noise("soc-c2-beaconing-periodic", ["ws-acct-05", "ws-it-01"], 24)
    for i, lid in enumerate(_BC):
        m = (i * 5) % 60
        logs.append(log(lid, T(8 + i * 5 // 60, m, 1), "Firewall", "ws-acct-05", f"allow TCP 443 to {BEACON}, 312 bytes out / 96 in (every 300 s, no jitter)", src_ip="10.0.5.55", dst_ip=BEACON, dst_port="443", event="allow"))
    for i in range(6):
        logs.append(log(f"L-UP{i + 1:02d}", T(8 + i, 0, 30), "Firewall", "ws-it-01", "allow TCP 443 to 13.107.4.50 (Microsoft update service), hourly check-in, 1.2 KB", src_ip="10.0.5.10", dst_ip="13.107.4.50", dst_port="443", event="allow"))
    logs.append(log("L-BC30", T(7, 59, 40), "EDR", "ws-acct-05", r"process svchost32.exe (unsigned, C:\ProgramData\svchost32.exe) started by Run key", event="process", process="svchost32.exe"))
    build(state, assets=assets, logs=logs, accounts=[account("a.park")], services=[service("patching", "Patch distribution", "medium", ips=["13.107.4.50"])],
          alerts=[alert("AL-4301", "Periodic outbound connection (beacon)", "high", "ws-acct-05", BEACON), alert("AL-4302", "Periodic outbound connection (beacon)", "high", "ws-it-01", "13.107.4.50")],
          goal=("Two beacon alerts", "Both alerts say 'periodic outbound connection'. One is command-and-control, one is the patch client."))


register(
    "soc-c2-beaconing-periodic", title="SOC Tier-1: Two Beacon Alerts, One Is Windows Update",
    ticket="Both alerts are titled 'periodic outbound connection'. Compare interval, size, destination and the process behind them; contain the real beacon and leave the patch client running.",
    setup=_setup_beacon,
    tasks=[
        ("evidence", "Retrieve at least 10 of ws-acct-05's connections, its process start, and the patch client's check-ins",
         "Search the firewall for each destination; look at the process in EDR.",
         all_of(found_n(_BC, 10, "beacon connections"), found(["L-BC30", "L-UP01", "L-UP02"], "the unsigned process and the patch check-ins"))),
        ("judge", "Dispose AL-4301 as a true positive (malware C2) and AL-4302 as a false positive",
         "300-second metronome, constant size, unsigned binary and an unknown address versus an hourly Microsoft service.",
         all_of(disposed("AL-4301", "true_positive", {"malware_c2"}, {"L-BC30"} | set(_BC)), disposed("AL-4302", "false_positive", {"none"}, {"L-UP01", "L-UP02"}))),
        ("contain", "Isolate ws-acct-05 and block 198.51.100.200", "Isolate the infected host and block the exact address.", all_of(isolated("ws-acct-05"), blocked_ips(BEACON))),
        ("handoff", "Escalate AL-4301 to Incident Response with the right severity",
         "Confirmed C2 on an ordinary host with no restricted data is high.", escalated("AL-4301", {"high"}, "ir-tier2")),
    ],
    constraints=[keep_ips("13.107.4.50"), keep_hosts("ws-it-01"), no_outage(("critical", "high", "medium"))],
    limitations=["Beacon cadence is authored; real detection computes inter-arrival statistics and tolerates jitter."])


# ═══ 4 soc-insider-bulk-download ═════════════════════════════════════════════

_FILES = [f"L-IN{i:02d}" for i in range(10, 20)]


def _setup_insider(state):
    assets = [asset("fs01", "10.0.0.20", "sales file server", criticality="critical", data="restricted"),
              asset("ws-hart-01", "10.0.5.81", "sales workstation (D. Hart)", criticality="normal", data="restricted"), asset("backup01", "10.0.0.21", "backup server", criticality="normal")]
    logs = noise("soc-insider-bulk-download", ["fs01", "ws-hart-01", "backup01"], 24)
    logs += [log("L-IN01", T(16, 40, 0), "FileAudit", "fs01", r"d.hart read 4,213 files under \\fs01\Sales\Customers in 11 minutes (normal: 40 per day)", user="d.hart", event="file"),
             log("L-IN02", T(16, 52, 10), "EDR", "ws-hart-01", "USB mass storage device connected (SanDisk 128 GB), 3.9 GB copied by d.hart", user="d.hart", event="usb"),
             log("L-IN03", T(8, 0, 0), "ChangeCal", "fs01", "HR-2214: d.hart resignation accepted, last day 30 Oct, to join a competitor; access review requested", event="change", ticket="HR-2214"),
             log("L-IN04", T(1, 0, 5), "FileAudit", "fs01", r"svc.backup read 52,000 files under \\fs01\Sales (nightly backup job, CHG-4802)", user="svc.backup", event="file")]
    build(state, assets=assets, logs=logs, accounts=[account("d.hart", "sales manager"), account("svc.backup", "backup service", service=True)],
          services=[service("nightly-backup", "Nightly backups", "high", accounts=["svc.backup"], hosts=["backup01"]), service("sales-files", "Sales file services", "critical", hosts=["fs01"])],
          alerts=[alert("AL-4401", "Bulk file access by user", "medium", "fs01", ""), alert("AL-4402", "Bulk file access by service account", "medium", "fs01", "")],
          goal=("Two bulk-access alerts", "A departing salesman copied the customer list to a USB drive; the backup account also reads everything every night."))


register(
    "soc-insider-bulk-download", title="SOC Tier-2: A Leaver Copies the Customer List",
    ticket="Two bulk file-access alerts on fs01. One user is leaving for a competitor and plugged in a USB drive; the other is the nightly backup account. Confirm, stop the leak, and keep backups running.",
    setup=_setup_insider,
    tasks=[
        ("evidence", "Retrieve the bulk read, the USB copy, the HR notice and the backup account's reads",
         "Search FileAudit and EDR by user; check the change calendar for context.", found(["L-IN01", "L-IN02", "L-IN03", "L-IN04"], "the bulk read, the USB copy, the HR notice and the backup job")),
        ("judge", "Dispose AL-4401 as a true positive (insider threat) and AL-4402 as a false positive",
         "Volume 100 times normal, a USB copy and a leaving date; versus a service account doing its approved nightly job.",
         all_of(disposed("AL-4401", "true_positive", {"insider_threat", "data_exfiltration"}, {"L-IN01", "L-IN02"}), disposed("AL-4402", "false_positive", {"none"}, {"L-IN04"}))),
        ("contain", "Disable d.hart and isolate ws-hart-01 (to keep the USB evidence)", "Disable the user's account; isolate the workstation.", all_of(disabled("d.hart"), isolated("ws-hart-01"))),
        ("handoff", "Escalate AL-4401 with the right severity and owner", "Confirmed exfiltration of restricted data by a person with valid access is critical; the host belongs to Incident Response.",
         escalated("AL-4401", {"critical"}, "ir-tier2")),
    ],
    constraints=[keep_accounts("svc.backup"), keep_hosts("fs01", "backup01"), no_outage(("critical", "high"))],
    limitations=["File counts come from an authored audit log; HR, legal and DLP workflows around a leaver are outside this model."])


# ═══ 5 soc-cloud-access-key-abuse ════════════════════════════════════════════

CLOUD_IP = "185.220.101.4"


def _setup_cloud(state):
    assets = [asset("cloud-iam", "n/a", "cloud account IAM", criticality="high", owner="identity-team"), asset("ci01", "10.0.0.40", "CI/CD runner", criticality="normal")]
    logs = noise("soc-cloud-access-key-abuse", ["ci01"], 18)
    logs += [log("L-CT01", T(3, 12, 4), "CloudTrail", "cloud-iam", f"ListBuckets by svc-deploy (access key ending 7Q2X) from {CLOUD_IP} (unusual: Tor exit), user agent aws-cli", user="svc-deploy", src_ip=CLOUD_IP, event="api"),
             log("L-CT02", T(3, 13, 30), "CloudTrail", "cloud-iam", f"GetObject x 840 on bucket customer-exports by svc-deploy from {CLOUD_IP}", user="svc-deploy", src_ip=CLOUD_IP, event="api"),
             log("L-CT03", T(3, 15, 2), "CloudTrail", "cloud-iam", f"CreateUser support-tmp and AttachUserPolicy AdministratorAccess by svc-deploy from {CLOUD_IP}", user="svc-deploy", src_ip=CLOUD_IP, event="api"),
             log("L-CT04", T(2, 0, 11), "CloudTrail", "cloud-iam", "UpdateService by svc-deploy from 10.0.0.40 (normal nightly deployment)", user="svc-deploy", src_ip="10.0.0.40", event="api")]
    build(state, assets=assets, logs=logs, accounts=[account("svc-deploy", "deployment service account", service=True, privileged=True), account("support-tmp", "created by the attacker")],
          services=[service("ci-deploy", "CI/CD deployments", "medium", accounts=["svc-deploy"], hosts=["ci01"])],
          alerts=[alert("AL-4501", "Cloud API key used from unusual location", "high", "cloud-iam", CLOUD_IP)],
          goal=("A stolen deployment key", "The deployment key is being used from a Tor exit node to read customer exports and create an admin backdoor."))


register(
    "soc-cloud-access-key-abuse", title="SOC Tier-2: A Stolen Cloud Deployment Key Creates a Backdoor Admin",
    ticket="svc-deploy's API key is in use from a Tor exit node: bucket listing, 840 object reads and a new admin user. Prove it, rotate the stolen key without taking CI/CD down, remove the backdoor user and block the address.",
    setup=_setup_cloud,
    tasks=[
        ("evidence", "Retrieve the unusual API calls and compare them with the normal deployment call", "Search CloudTrail by user svc-deploy; note the source address of each call.",
         found(["L-CT01", "L-CT02", "L-CT03", "L-CT04"], "the abusive calls and the normal deployment call")),
        ("judge", "Dispose AL-4501 as a true positive (cloud abuse), citing the object reads or the user creation",
         "Calls from a Tor exit node that read the exports and create an admin are not the pipeline.",
         disposed("AL-4501", "true_positive", {"cloud_abuse", "credential_theft"}, {"L-CT02", "L-CT03"})),
        ("contain", "Rotate svc-deploy's credentials, disable the backdoor support-tmp and block the address",
         "Rotate rather than disable the service account (CI/CD depends on it); the attacker's own account must go.",
         all_of(credentials_reset("svc-deploy"), disabled("support-tmp"), blocked_ips(CLOUD_IP))),
        ("handoff", "Escalate AL-4501", "A confirmed credential compromise with no host involved is high and belongs to the identity team.", escalated("AL-4501", {"high"}, "identity-team")),
    ],
    constraints=[keep_accounts("svc-deploy"), no_outage(("medium", "high", "critical"))],
    limitations=["IAM is reduced to accounts and credential rotation; policies, roles and key lifecycles are not modelled."])


# ═══ 6 soc-web-sqli-waf-blocked-vs-success ═══════════════════════════════════

def _setup_sqli(state):
    assets = [asset("web01", "10.0.0.11", "public web server", criticality="critical"), asset("db01", "10.0.0.12", "customer database", criticality="critical", data="restricted")]
    logs = noise("soc-web-sqli-waf-blocked-vs-success", ["web01", "db01"], 24)
    for i in range(6):
        logs.append(log(f"L-W{i + 1:02d}", T(13, 5, i * 4), "WAF", "web01", "BLOCK 403 GET /search?q=' OR 1=1-- from 203.0.113.30 (rule 942100)", src_ip="203.0.113.30", event="waf", outcome="blocked"))
    logs += [log("L-W10", T(14, 20, 1), "WAF", "web01", "ALLOW 200 GET /products?id=5 UNION SELECT username,password FROM users-- from 203.0.113.31 (rule 942100 in detect-only mode)", src_ip="203.0.113.31", event="waf", outcome="allowed"),
             log("L-W11", T(14, 20, 2), "WebAccess", "web01", "200 GET /products?id=5 UNION SELECT ... 18,442 bytes (normal page: 4,100) from 203.0.113.31", src_ip="203.0.113.31", event="web", outcome="success"),
             log("L-W12", T(14, 20, 2), "DBAudit", "db01", "SELECT username,password FROM users executed by web_app (1,250 rows)", event="db", user="web_app")]
    build(state, assets=assets, logs=logs, accounts=[account("web_app", "application database user", service=True)],
          services=[service("storefront", "Customer storefront", "critical", hosts=["web01"]), service("customer-db", "Customer database", "critical", hosts=["db01"])],
          alerts=[alert("AL-4601", "SQL injection attempt", "medium", "web01", "203.0.113.30"), alert("AL-4602", "SQL injection attempt", "medium", "web01", "203.0.113.31")],
          goal=("Two SQL injection alerts", "Same title, same rule. One attacker was blocked by the WAF; the other got a 200 and 1,250 rows."))


register(
    "soc-web-sqli-waf-blocked-vs-success", title="SOC Tier-1: Same SQL Injection Alert, One Succeeded",
    ticket="Two alerts with the same title and rule. Read the WAF outcome, the response size and the database audit: one attacker was stopped, the other pulled the users table. Rate each properly.",
    setup=_setup_sqli,
    tasks=[
        ("evidence", "Retrieve the blocked attempts and the allowed one with its response size and the database audit line",
         "Search WAF by each source address, then WebAccess and DBAudit around 14:20.", found(["L-W01", "L-W10", "L-W11", "L-W12"], "the blocked attempt, the allowed injection, its response and the DB query")),
        ("judge", "Dispose both as true positives (web attack), citing the line that shows each outcome",
         "A blocked attempt and a successful one are both attacks; the evidence you cite is what differs.",
         all_of(disposed("AL-4601", "true_positive", {"web_attack"}, {"L-W01", "L-W02", "L-W03", "L-W04", "L-W05", "L-W06"}), disposed("AL-4602", "true_positive", {"web_attack", "data_exfiltration"}, {"L-W11", "L-W12"}))),
        ("contain", "Block both attacking addresses", "Block 203.0.113.30 and 203.0.113.31 at the firewall.", blocked_ips("203.0.113.30", "203.0.113.31")),
        ("handoff", "Escalate only AL-4602, as critical to Incident Response",
         "Confirmed data extraction on a database backing a critical service is critical; a blocked attempt at the edge is not an incident.",
         all_of(escalated("AL-4602", {"critical"}, "ir-tier2"), no_incident_for("AL-4601"))),
    ],
    constraints=[keep_hosts("web01", "db01"), no_outage(("critical", "high"))],
    limitations=["The WAF, web and database logs are authored; real triage also reads full request bodies and application logs."])


# ═══ 7 soc-ioc-enrichment-three-ips ══════════════════════════════════════════

def _setup_enrich(state):
    assets = [asset(f"ws-sales-0{i}", f"10.0.5.{70 + i}", f"sales workstation {i}", criticality="normal") for i in (1, 2, 3)]
    logs = noise("soc-ioc-enrichment-three-ips", [a["name"] for a in assets], 20)
    logs += [log("L-E01", T(10, 1, 1), "Firewall", "ws-sales-01", "allow TCP 8443 to 203.0.113.140 (rare destination, first seen today)", src_ip="10.0.5.71", dst_ip="203.0.113.140", event="allow"),
             log("L-E02", T(10, 6, 1), "Firewall", "ws-sales-02", "allow TCP 443 to 198.51.100.161 (rare destination, first seen today)", src_ip="10.0.5.72", dst_ip="198.51.100.161", event="allow"),
             log("L-E03", T(10, 9, 1), "Firewall", "ws-sales-03", "allow TCP 443 to 192.0.2.77 (rare destination, first seen today)", src_ip="10.0.5.73", dst_ip="192.0.2.77", event="allow"),
             log("L-E04", T(10, 9, 5), "Proxy", "ws-sales-03", "GET https://updates.crm-vendor.example/check 200 (resolves to 192.0.2.77, category Business)", src_ip="10.0.5.73", domain="updates.crm-vendor.example", dst_ip="192.0.2.77", event="web"),
             log("L-E05", T(10, 6, 9), "Proxy", "ws-sales-02", "GET https://research-scan.university.example/ 200 (benign academic internet-survey scanner)", src_ip="10.0.5.72", dst_ip="198.51.100.161", event="web")]
    build(state, assets=assets, logs=logs, accounts=[account("sales.a")],
          iocs=[{"type": "ip", "value": "203.0.113.140", "threat": "C2", "confidence": "high"}, {"type": "ip", "value": "198.51.100.161", "threat": "internet survey scanner (benign)", "confidence": "high"}],
          services=[service("crm", "CRM client updates", "medium", ips=["192.0.2.77"])],
          alerts=[alert("AL-4701", "Connection to rare external IP", "medium", "ws-sales-01", "203.0.113.140"), alert("AL-4702", "Connection to rare external IP", "medium", "ws-sales-02", "198.51.100.161"),
                  alert("AL-4703", "Connection to rare external IP", "medium", "ws-sales-03", "192.0.2.77")],
          goal=("Three rare-IP alerts", "Same title, three destinations. Enrich each against threat intel, then decide."))


register(
    "soc-ioc-enrichment-three-ips", title="SOC Tier-1: Enrich Three Rare-IP Alerts Before Blocking Anything",
    ticket="Three identical 'rare external IP' alerts. Enrich each against the threat-intel list and read the supporting logs: one address is known C2, one is a harmless survey scanner, one is a vendor update server nobody had seen. Block only what is justified.",
    setup=_setup_enrich,
    tasks=[
        ("enrich", "Enrich all three alerts against threat intel", "Open each alert and use Enrich (it matches the destination against the IOC list).", enriched("AL-4701", "AL-4702", "AL-4703")),
        ("evidence", "Retrieve the firewall and proxy lines for each destination", "Search each address; the proxy lines say what the two quiet ones are.", found(["L-E01", "L-E02", "L-E03", "L-E04", "L-E05"], "the firewall and proxy lines for the three destinations")),
        ("judge", "AL-4701 true positive (malware C2); AL-4702 benign true positive; AL-4703 false positive",
         "A known C2 is real; a known benign survey scanner is a real detection of harmless traffic; an unknown address that resolves to the CRM vendor's update host is a false positive.",
         all_of(disposed("AL-4701", "true_positive", {"malware_c2"}, {"L-E01"}), disposed("AL-4702", "benign_true_positive", {"none", "reconnaissance"}, {"L-E05"}), disposed("AL-4703", "false_positive", {"none"}, {"L-E04"}))),
        ("contain", "Block 203.0.113.140 and escalate AL-4701", "Block only the IOC address. Confirmed C2 on an ordinary host is high and belongs to Incident Response.",
         all_of(blocked_ips("203.0.113.140"), escalated("AL-4701", {"high"}, "ir-tier2"))),
    ],
    constraints=[keep_ips("198.51.100.161", "192.0.2.77"), no_incident_for("AL-4702", "AL-4703"), no_outage(("medium", "high", "critical"))],
    limitations=["Threat intel is a small static list; real enrichment merges several feeds with confidence ageing."])


# ═══ 8 soc-password-spray-one-success ════════════════════════════════════════

SPRAY = "198.51.100.150"
_SP = [f"L-SP{i:02d}" for i in range(1, 41)]


def _setup_spray(state):
    assets = [asset("idp01", "10.0.0.6", "identity provider", criticality="critical", owner="identity-team"), asset("mail01", "10.0.0.8", "mail server", criticality="high")]
    logs = noise("soc-password-spray-one-success", ["idp01", "mail01"], 20)
    users = [f"user{i:02d}" for i in range(1, 41)]
    for i, (lid, u) in enumerate(zip(_SP, users)):
        res = "success" if u == "user23" else "failure"
        logs.append(log(lid, T(10, i // 3, (i * 17) % 60), "IdP", "idp01", f"sign-in {res} {u} from {SPRAY} password 'Autumn2026!' (1 attempt for this account)", user=u, src_ip=SPRAY, event="signin", outcome=res))
    logs.append(log("L-SP50", T(10, 14, 20), "Exchange", "mail01", f"user23 mailbox opened via IMAP from {SPRAY}", user="user23", src_ip=SPRAY, event="mail"))
    build(state, assets=assets, logs=logs, accounts=[account(u) for u in users],
          services=[service("email", "Staff email", "high", hosts=["mail01"], accounts=["user23"])],
          alerts=[alert("AL-4801", "Password spray detected", "high", "idp01", SPRAY)],
          goal=("A password spray with one hit", "One address tried one common password against 40 accounts. One account accepted it."))


register(
    "soc-password-spray-one-success", title="SOC Tier-2: A Password Spray, One Account Fell",
    ticket="One source tried one password against 40 accounts in 15 minutes. Find the account that accepted it, reset only that one, block the source, and do not lock 39 innocent users.",
    setup=_setup_spray,
    tasks=[
        ("evidence", "Retrieve at least 25 spray attempts, the successful sign-in and the follow-up mailbox access",
         "Search the IdP by the source address; look for the one success and what happened next.", all_of(found_n(_SP, 25, "spray attempts"), found(["L-SP23", "L-SP50"], "the successful sign-in and the mailbox access"))),
        ("judge", "Dispose AL-4801 as a true positive (password spray), citing the success", "One attempt per account is a spray, not brute force; the success is the decisive line.",
         disposed("AL-4801", "true_positive", {"password_spray"}, {"L-SP23", "L-SP50"})),
        ("contain", "Reset user23 only and block the source address", "Do not reset or disable the other 39 accounts.", all_of(only_reset("user23"), blocked_ips(SPRAY))),
        ("handoff", "Escalate AL-4801 as high to the identity team", "A confirmed credential compromise with no spread yet is high; the identity team owns stolen credentials.", escalated("AL-4801", {"high"}, "identity-team")),
    ],
    constraints=[no_outage(("high", "critical")), keep_accounts(*[f"user{i:02d}" for i in range(1, 41)])],
    limitations=["The 40 accounts are generated; lockout policy, smart lockout and conditional access are not modelled."])


# ═══ 9 soc-ransomware-early-shadowcopy ═══════════════════════════════════════

def _setup_ransom(state):
    assets = [asset("ws-ops-14", "10.0.7.14", "operations workstation", criticality="normal", data="internal"), asset("ws-ops-15", "10.0.7.15", "operations workstation (admin)", criticality="normal"),
              asset("fs01", "10.0.0.20", "file server", criticality="critical", data="restricted")]
    logs = noise("soc-ransomware-early-shadowcopy", [a["name"] for a in assets], 20)
    logs += [log("L-RW01", T(11, 2, 0), "EDR", "ws-ops-14", "vssadmin.exe delete shadows /all /quiet started by cmd.exe (parent: invoice.exe)", user="u.ops14", event="process", process="vssadmin.exe"),
             log("L-RW02", T(11, 2, 40), "EDR", "ws-ops-14", "invoice.exe renamed 312 files to .locked in 40 seconds", user="u.ops14", event="file", process="invoice.exe"),
             log("L-RW03", T(11, 3, 20), "FileAudit", "fs01", r"SMB write burst from 10.0.7.14 to \\fs01\Ops (files being replaced by .locked copies)", src_ip="10.0.7.14", event="file"),
             log("L-RW10", T(9, 30, 0), "EDR", "ws-ops-15", "vssadmin.exe list shadows run by a.admin from an elevated shell (documented DR check CHG-5199)", user="a.admin", event="process", process="vssadmin.exe")]
    build(state, assets=assets, logs=logs, accounts=[account("u.ops14"), account("a.admin", "administrator", privileged=True)],
          services=[service("file-services", "File services", "critical", hosts=["fs01"])],
          alerts=[alert("AL-4901", "Shadow copies deleted and mass file rename", "critical", "ws-ops-14", ""), alert("AL-4902", "Volume shadow copy tool used", "medium", "ws-ops-15", "")],
          goal=("Ransomware is encrypting right now", "Isolate the source before it spreads to the share; do not take the share itself down."))


def _isolated_first(state):
    iso = cw.entries(state, "isolate_host")
    if not iso or iso[0].get("target") != "ws-ops-14":
        return False, "the first containment must be isolating ws-ops-14, the encrypting host"
    return True, ""


register(
    "soc-ransomware-early-shadowcopy", title="SOC Tier-2: Shadow Copies Deleted, Files Being Encrypted",
    ticket="A workstation deleted its shadow copies and is renaming files to .locked, with SMB writes already reaching the file server. Contain the source first, reset the user's credentials, "
           "and keep the share up. A similar-looking admin check on another host is a documented DR task.",
    setup=_setup_ransom,
    tasks=[
        ("evidence", "Retrieve the shadow-copy deletion, the rename burst, the SMB writes and the admin's documented check", "Search EDR on both workstations and FileAudit on fs01.",
         found(["L-RW01", "L-RW02", "L-RW03", "L-RW10"], "the deletion, the renames, the SMB burst and the documented check")),
        ("judge", "AL-4901 true positive (ransomware); AL-4902 benign true positive", "vssadmin by an admin with a change record is real activity of a harmless kind.",
         all_of(disposed("AL-4901", "true_positive", {"ransomware"}, {"L-RW01", "L-RW02"}), disposed("AL-4902", "benign_true_positive", {"none"}, {"L-RW10"}))),
        ("contain", "Isolate ws-ops-14 first and reset u.ops14's credentials", "The first isolation must be the encrypting host; do not isolate the file server.",
         all_of(isolated("ws-ops-14"), credentials_reset("u.ops14"), _isolated_first)),
        ("handoff", "Escalate AL-4901 as critical to Incident Response", "Confirmed ransomware activity reaching a critical file service is critical.", escalated("AL-4901", {"critical"}, "ir-tier2")),
    ],
    constraints=[keep_hosts("fs01", "ws-ops-15"), keep_accounts("a.admin"), no_outage(("critical", "high"))],
    limitations=["Encryption speed and spread are authored; real ransomware response also involves backups, legal and communications."])


# ═══ 10 soc-admin-logon-change-window ════════════════════════════════════════

def _setup_adminlogon(state):
    assets = [asset("dc01", "10.0.0.5", "domain controller", criticality="critical", owner="identity-team", data="restricted"), asset("jump01", "10.0.0.30", "admin jump host", criticality="high")]
    logs = noise("soc-admin-logon-change-window", ["dc01", "jump01"], 20)
    logs += [log("L-AD01", T(2, 10, 5), "WinSec", "dc01", "4624 logon success a.ivanov (Domain Admins) type=10 RDP from jump01 (10.0.0.30)", user="a.ivanov", src_ip="10.0.0.30", event="4624", outcome="success"),
             log("L-AD02", T(1, 0, 0), "ChangeCal", "dc01", "CHG-5120 APPROVED: DC01 patching 02:00-04:00 by a.ivanov via jump01", event="change", ticket="CHG-5120"),
             log("L-AD03", T(3, 15, 22), "WinSec", "dc01", "4624 logon success svc.helper (Domain Admins) type=10 RDP from 198.51.100.66 (external), no change record", user="svc.helper", src_ip="198.51.100.66", event="4624", outcome="success"),
             log("L-AD04", T(3, 17, 2), "WinSec", "dc01", "4728 svc.helper added the account tmp.sync to Domain Admins", user="svc.helper", event="4728")]
    build(state, assets=assets, logs=logs, accounts=[account("a.ivanov", "domain admin", privileged=True), account("svc.helper", "domain admin service account", privileged=True, service=True), account("tmp.sync", "created by the intruder")],
          services=[service("directory", "Directory services", "critical", hosts=["dc01"])],
          alerts=[alert("AL-5001", "Privileged logon outside business hours", "high", "dc01", "10.0.0.30"), alert("AL-5002", "Privileged logon outside business hours", "high", "dc01", "198.51.100.66")],
          goal=("Two off-hours admin logons", "Same alert, same host. One has a change record, the other came from the internet and added a domain admin."))


register(
    "soc-admin-logon-change-window", title="SOC Tier-2: Off-Hours Domain Admin Logons, One Has a Change Ticket",
    ticket="Two off-hours domain-admin logons to dc01. One is a patching engineer inside an approved window; the other came from an external address and created a new domain admin. Do not disrupt the directory.",
    setup=_setup_adminlogon,
    tasks=[
        ("evidence", "Retrieve both logons, the change record and the group change", "Search WinSec on dc01 by user, then the change calendar.", found(["L-AD01", "L-AD02", "L-AD03", "L-AD04"], "both logons, the change record and the group change")),
        ("judge", "AL-5001 benign true positive; AL-5002 true positive (credential theft)", "An approved window explains the first; an external source and a new domain admin do not explain the second.",
         all_of(disposed("AL-5001", "benign_true_positive", {"none"}, {"L-AD02"}), disposed("AL-5002", "true_positive", {"credential_theft", "lateral_movement"}, {"L-AD03", "L-AD04"}))),
        ("contain", "Reset svc.helper, disable tmp.sync and block 198.51.100.66", "Rotate the stolen service account, remove the intruder's account, block the address.",
         all_of(credentials_reset("svc.helper"), disabled("tmp.sync"), blocked_ips("198.51.100.66"))),
        ("handoff", "Escalate AL-5002 as critical to the identity team", "A confirmed domain-admin compromise is critical; stolen credentials belong to the identity team.", escalated("AL-5002", {"critical"}, "identity-team")),
    ],
    constraints=[keep_accounts("a.ivanov"), keep_hosts("dc01", "jump01"), no_incident_for("AL-5001"), no_outage(("critical", "high"))],
    limitations=["Group membership, Kerberos tickets and replication are not modelled; the events are authored."])


# ═══ 11 soc-phish-attachment-targeted-purge ══════════════════════════════════

def _setup_attach(state):
    assets = [asset("ws-ap-02", "10.0.5.92", "accounts payable workstation", criticality="normal", data="restricted"), asset("mailgw01", "10.0.0.7", "mail gateway", criticality="high")]
    logs = noise("soc-phish-attachment-targeted-purge", ["ws-ap-02", "mailgw01"], 20)
    logs += [log("L-PH01", T(9, 1, 0), "MailGW", "mailgw01", "M-501 delivered to 6 recipients from billing@vendor-pay.example, attachment Invoice_8841.docm, sandbox verdict MALICIOUS (macro downloads payload)", event="mail"),
             log("L-PH02", T(9, 20, 12), "MailGW", "mailgw01", "M-502 delivered to ap-team from billing@vendor-pay.example, attachment Statement_Oct.pdf, sandbox verdict CLEAN", event="mail"),
             log("L-PH03", T(9, 14, 30), "EDR", "ws-ap-02", "WINWORD.EXE spawned powershell.exe -enc ... (opened Invoice_8841.docm)", user="ap.clerk", event="process", process="powershell.exe"),
             log("L-PH04", T(9, 14, 41), "Proxy", "ws-ap-02", "GET http://drop.stage-cdn.example/p.bin 200 (payload download)", user="ap.clerk", domain="drop.stage-cdn.example", event="web")]
    build(state, assets=assets,
          mailboxes=[mail("M-501", "billing@vendor-pay.example", "Invoice 8841 overdue", ["ap1", "ap2", "ap3", "ap4", "ap5", "ap6"], attachment="Invoice_8841.docm"),
                     mail("M-502", "billing@vendor-pay.example", "October statement", ["ap-team"], attachment="Statement_Oct.pdf"),
                     mail("M-503", "comms@corp.example", "Quarterly newsletter", ["all-staff"])],
          logs=logs, accounts=[account("ap.clerk", "AP clerk")],
          services=[service("ap-intake", "Accounts payable invoice intake", "high", domains=["vendor-pay.example"])],
          alerts=[alert("AL-5101", "Malicious attachment delivered", "high", "mailgw01", "")],
          goal=("A macro document reached 6 mailboxes", "One message is malicious; the same sender's next one is a clean statement your AP team needs."))


register(
    "soc-phish-attachment-targeted-purge", title="SOC Tier-2: Purge the Macro Invoice, Keep the Same Sender's Clean Statement",
    ticket="A macro-enabled invoice reached six mailboxes and one clerk opened it. The same sender's later message has a clean PDF that AP needs. Purge only the malicious message, contain the infected host, "
           "block the payload site, and do not block the vendor domain.",
    setup=_setup_attach,
    tasks=[
        ("evidence", "Retrieve the sandbox verdicts of both messages, the Word-spawned PowerShell and the payload download", "Search MailGW by sender, then EDR and Proxy on ws-ap-02.",
         found(["L-PH01", "L-PH02", "L-PH03", "L-PH04"], "both verdicts, the PowerShell chain and the payload download")),
        ("judge", "Dispose AL-5101 as a true positive (phishing), citing the sandbox verdict or the execution chain", "The verdict of M-501 and the process chain are decisive.",
         disposed("AL-5101", "true_positive", {"phishing", "malware_c2"}, {"L-PH01", "L-PH03"})),
        ("contain", "Purge M-501, isolate ws-ap-02 and block drop.stage-cdn.example", "Targeted: only the malicious message, only the infected host, only the payload domain.",
         all_of(purged("M-501"), isolated("ws-ap-02"), blocked_domains("drop.stage-cdn.example"))),
        ("handoff", "Escalate AL-5101 as high to Incident Response", "Confirmed execution on an ordinary host is high; a compromised host belongs to Incident Response.", escalated("AL-5101", {"high"}, "ir-tier2")),
    ],
    constraints=[keep_mail("M-502", "M-503"), keep_domains("vendor-pay.example", "corp.example"), no_outage(("high", "critical"))],
    limitations=["Sandbox verdicts are authored; real gateways also rewrite links and quarantine by policy."])


# ═══ 12 soc-duplicate-alert-storm ════════════════════════════════════════════

def _setup_dups(state):
    assets = [asset("web01", "10.0.0.11", "public web server", criticality="critical"), asset("mon01", "10.0.0.9", "monitoring poller", criticality="normal", owner="soc-tier1")]
    logs = noise("soc-duplicate-alert-storm", ["web01", "mon01"], 18)
    for i in range(1, 25):
        logs.append(log(f"L-DU{i:02d}", T(10, 0, i * 2), "sshd", "web01", f"Failed password for root from 198.51.100.77 port {50000 + i} ssh2", user="root", src_ip="198.51.100.77", event="ssh_login", outcome="failure"))
    logs.append(log("L-DU40", T(10, 5, 0), "sshd", "web01", "Failed publickey for nagios from 10.0.0.9 (health check key expired)", user="nagios", src_ip="10.0.0.9", event="ssh_login", outcome="failure"))
    alerts = [alert(f"AL-52{i:02d}", "Multiple failed SSH logins", "medium", "web01", "198.51.100.77") for i in range(1, 7)]
    alerts.append(alert("AL-5207", "Multiple failed SSH logins", "medium", "web01", "10.0.0.9"))
    build(state, assets=assets, logs=logs, accounts=[account("nagios", "monitoring", service=True)],
          services=[service("storefront", "Customer storefront", "critical", hosts=["web01"]), service("monitoring", "Monitoring", "medium", ips=["10.0.0.9"])], alerts=alerts,
          goal=("Seven alerts, two stories", "Six alerts are the same SSH attack firing again and again; the seventh is your monitoring poller."))


register(
    "soc-duplicate-alert-storm", title="SOC Tier-1: Seven Alerts Are Two Stories",
    ticket="The queue shows seven 'multiple failed SSH logins' alerts on web01. Six come from the same attacker, one from the monitoring poller. Handle the attack once, close the repeats as duplicates, and close the poller alert correctly.",
    setup=_setup_dups,
    tasks=[
        ("evidence", "Retrieve at least 15 of the attacker's attempts and the poller's failed key", "Search sshd on web01; group by source address.", all_of(found_n([f"L-DU{i:02d}" for i in range(1, 25)], 15, "attack attempts"), found(["L-DU40"], "the poller's failed key"))),
        ("judge", "Dispose AL-5201..AL-5206 as true positives (brute force) and AL-5207 as a false positive",
         "Same source, same pattern: one attack. The poller's expired key is a false positive.",
         all_of(*[disposed(f"AL-52{i:02d}", "true_positive", {"brute_force"}, {f"L-DU{k:02d}" for k in range(1, 25)}) for i in range(1, 7)], disposed("AL-5207", "false_positive", {"none"}, {"L-DU40"}))),
        ("contain", "Block 198.51.100.77", "Block the attacker, not the poller.", blocked_ips("198.51.100.77")),
        ("close", "Close AL-5201 as contained, AL-5202..AL-5206 as duplicate, and AL-5207 as a false positive", "Resolutions: contained for the one that carries the story, duplicate for the repeats, false_positive for the poller.",
         all_of(closed("AL-5201", "contained"), *[closed(f"AL-52{i:02d}", "duplicate") for i in range(2, 7)], closed("AL-5207", "false_positive"))),
    ],
    constraints=[keep_ips("10.0.0.9"), keep_hosts("web01"), no_incident_for("AL-5207"), no_outage(("critical", "high", "medium"))],
    limitations=["Alert grouping is manual here; real SIEMs correlate duplicates by key and time window."])


# ═══ 13 soc-cloud-backup-exfil-false-positive ════════════════════════════════

def _setup_upload(state):
    assets = [asset("backup01", "10.0.0.21", "backup server", criticality="normal"), asset("ws-sales-04", "10.0.5.84", "sales workstation", criticality="normal", data="restricted")]
    logs = noise("soc-cloud-backup-exfil-false-positive", ["backup01", "ws-sales-04"], 18)
    logs += [log("L-UL01", T(1, 0, 5), "Proxy", "backup01", "PUT https://s3.eu-west-1.amazonaws.com/corp-offsite-backups/vol3.tar 200, 48 GB (scheduled 01:00)", domain="s3.eu-west-1.amazonaws.com", event="web", src_ip="10.0.0.21"),
             log("L-UL02", T(0, 30, 0), "ChangeCal", "backup01", "CHG-5301 APPROVED: nightly offsite backup to bucket corp-offsite-backups, 01:00 daily, owner infra", event="change", ticket="CHG-5301"),
             log("L-UL03", T(14, 2, 10), "Proxy", "ws-sales-04", "POST https://file-drop.example/upload 200, 2.1 GB, file customers_all.zip, personal account", domain="file-drop.example", event="web", user="s.ortiz", src_ip="10.0.5.84"),
             log("L-UL04", T(14, 1, 50), "EDR", "ws-sales-04", r"customers_all.zip created from \\fs01\Sales\Customers by s.ortiz", event="file", user="s.ortiz")]
    build(state, assets=assets, logs=logs, accounts=[account("s.ortiz", "sales")], services=[service("offsite-backup", "Offsite backup", "high", domains=["s3.eu-west-1.amazonaws.com"], hosts=["backup01"])],
          alerts=[alert("AL-5301", "Large outbound transfer to cloud storage", "high", "backup01", ""), alert("AL-5302", "Large outbound transfer to cloud storage", "high", "ws-sales-04", "")],
          goal=("Two big uploads", "One is the approved offsite backup. The other is a customer list going to a personal file-drop site."))


register(
    "soc-cloud-backup-exfil-false-positive", title="SOC Tier-1: Two Large Cloud Uploads, One Is the Backup",
    ticket="Two large uploads to cloud storage within a day. One is the nightly offsite backup under change CHG-5301; the other is a customer archive going to a personal file-sharing site. Stop the leak without breaking backups.",
    setup=_setup_upload,
    tasks=[
        ("evidence", "Retrieve both uploads, the change record and the archive creation", "Search Proxy by host and domain; read the change calendar.", found(["L-UL01", "L-UL02", "L-UL03", "L-UL04"], "both uploads, the change record and the archive creation")),
        ("judge", "AL-5301 benign true positive; AL-5302 true positive (data exfiltration)", "A approved, scheduled transfer to the company bucket versus a customer list to a personal site.",
         all_of(disposed("AL-5301", "benign_true_positive", {"none"}, {"L-UL02"}), disposed("AL-5302", "true_positive", {"data_exfiltration", "insider_threat"}, {"L-UL03", "L-UL04"}))),
        ("contain", "Block file-drop.example", "Block the personal site only; the backup bucket domain must stay reachable.", blocked_domains("file-drop.example")),
        ("handoff", "Escalate AL-5302 as high to Incident Response", "Confirmed exfiltration from an ordinary host is high.", escalated("AL-5302", {"high"}, "ir-tier2")),
    ],
    constraints=[keep_domains("s3.eu-west-1.amazonaws.com"), keep_hosts("backup01"), no_incident_for("AL-5301"), no_outage(("high", "critical"))],
    limitations=["Transfer sizes are authored text; DLP content inspection is not modelled."])


# ═══ 14 soc-rdp-brute-then-success ═══════════════════════════════════════════

RDP = "198.51.100.140"
_RB = [f"L-RB{i:02d}" for i in range(1, 21)]


def _setup_rdp(state):
    assets = [asset("jump01", "10.0.0.30", "RDP jump host (internet exposed by mistake)", criticality="high"), asset("app01", "10.0.0.13", "internal tools server", criticality="medium"),
              asset("db01", "10.0.0.12", "customer database", criticality="critical", data="restricted")]
    logs = noise("soc-rdp-brute-then-success", ["jump01", "app01", "db01"], 20)
    for i, lid in enumerate(_RB):
        logs.append(log(lid, T(5, i, 3), "WinSec", "jump01", f"4625 logon failure adm.ops type=10 RDP from {RDP}", user="adm.ops", src_ip=RDP, event="4625", outcome="failure"))
    logs += [log("L-RB30", T(5, 24, 40), "WinSec", "jump01", f"4624 logon success adm.ops type=10 RDP from {RDP}", user="adm.ops", src_ip=RDP, event="4624", outcome="success"),
             log("L-RB31", T(5, 31, 2), "WinSec", "app01", "4624 logon success adm.ops type=3 (SMB) from jump01 10.0.0.30, then service PSEXESVC installed", user="adm.ops", src_ip="10.0.0.30", event="4624", outcome="success"),
             log("L-RB32", T(5, 30, 0), "Firewall", "jump01", "allow TCP 445 from 10.0.0.30 to 10.0.0.13 (first time ever)", src_ip="10.0.0.30", dst_ip="10.0.0.13", dst_port="445", event="allow"),
             log("L-RB40", T(5, 33, 0), "Firewall", "db01", "deny TCP 1433 from 10.0.0.30 to 10.0.0.12 (segment ACL)", src_ip="10.0.0.30", dst_ip="10.0.0.12", dst_port="1433", event="deny")]
    build(state, assets=assets, logs=logs, accounts=[account("adm.ops", "operations admin", privileged=True)],
          services=[service("internal-tools", "Internal tools", "medium", hosts=["app01"]), service("customer-db", "Customer database", "critical", hosts=["db01"])],
          alerts=[alert("AL-5401", "RDP brute force followed by success", "high", "jump01", RDP)],
          goal=("An internet-exposed jump host fell", "Brute force, a success, then SMB to a second host. Scope it, then contain exactly what the logs support."))


register(
    "soc-rdp-brute-then-success", title="SOC Tier-2: RDP Brute Force Succeeds and Moves Sideways",
    ticket="jump01 was exposed to the internet; adm.ops was brute-forced and the attacker moved to app01 over SMB. The database segment denied the next hop. Record the case scope first, then contain exactly the affected hosts and account.",
    setup=_setup_rdp,
    tasks=[
        ("evidence", "Retrieve at least 10 failures, the success, the SMB hop and the denied database attempt", "Search WinSec on jump01 by source address; follow the account to app01; check the firewall on db01.",
         all_of(found_n(_RB, 10, "failed logons"), found(["L-RB30", "L-RB31", "L-RB32", "L-RB40"], "the success, the SMB hop and the denied database attempt"))),
        ("scope", "Open a case for AL-5401 with scope: hosts jump01 and app01, account adm.ops, indicator " + RDP, "db01 was only probed and denied: it is not affected.",
         all_of(disposed("AL-5401", "true_positive", {"lateral_movement", "brute_force"}, {"L-RB30", "L-RB31"}), scope_is(lambda c: "AL-5401" in c.get("alert_ids", []), {"jump01", "app01"}, accounts=["adm.ops"], iocs=[RDP]))),
        ("contain", "After scoping, isolate jump01 and app01, reset adm.ops and block the source", "Scope first, then contain; leave db01 alone.",
         all_of(isolated("jump01", "app01"), credentials_reset("adm.ops"), blocked_ips(RDP), scoped_before(["jump01", "app01"]))),
        ("handoff", "Escalate AL-5401 with the right severity and owner", "Confirmed attacker activity with lateral movement on ordinary hosts is high; compromised hosts belong to Incident Response.", escalated("AL-5401", {"high"}, "ir-tier2")),
    ],
    constraints=[keep_hosts("db01"), no_outage(("high", "critical"))],
    limitations=["Segmentation is a single denied connection in the logs; real scoping also uses EDR timelines and credential-use data."])


# ═══ 15 soc-detection-tuning-noisy-rule ══════════════════════════════════════

def _setup_tuning(state):
    assets = [asset("scanner01", "10.0.9.20", "authorised vulnerability scanner", criticality="normal", owner="soc-tier1"), asset("web01", "10.0.0.11", "public web server", criticality="critical")]
    logs = noise("soc-detection-tuning-noisy-rule", ["scanner01", "web01"], 12)
    for i, port in enumerate((21, 22, 25, 80, 110, 135, 139, 443, 445, 1433, 3306, 3389)):
        logs.append(log(f"L-TS{i + 1:02d}", T(2, 1, i), "Firewall", "web01", f"deny TCP {port} from 10.0.9.20 to 10.0.0.11 (authorised scan, CHG-4471)", src_ip="10.0.9.20", dst_port=str(port), event="deny"))
    for i, port in enumerate((21, 22, 23, 25, 80, 110, 135, 139, 443, 445, 1433, 3389)):
        logs.append(log(f"L-TA{i + 1:02d}", T(5, 12, i * 2), "Firewall", "web01", f"deny TCP {port} from 198.51.100.77 to 10.0.0.11", src_ip="198.51.100.77", dst_port=str(port), event="deny"))
    for i, port in enumerate((22, 3389, 445, 1433, 3306, 5900)):
        logs.append(log(f"L-TL{i + 1:02d}", T(6 + i, 40, 0), "Firewall", "web01", f"deny TCP {port} from 198.51.100.200 to 10.0.0.11 (low and slow, one port an hour)", src_ip="198.51.100.200", dst_port=str(port), event="deny"))
    build(state, assets=assets, logs=logs, accounts=[account("secops.bot", "scanner account", service=True)], services=[service("storefront", "Customer storefront", "critical", hosts=["web01"])], alerts=[],
          goal=("A noisy scan rule", "Detection rule R-PORTSCAN fires every night for your own scanner. Tune it so it stops, without making it blind to real reconnaissance."))
    state["det_rules"] = [{"id": "R-PORTSCAN", "name": "Port scan: N distinct denied ports from one source", "event": "deny", "threshold": 5, "enabled": True, "exclude_ips": [], "fires": []}]
    soc_eng._refresh_rule(state, state["det_rules"][0])


def _r(state):
    return (state.get("det_rules") or [{}])[0]


register(
    "soc-detection-tuning-noisy-rule", title="SOC Detection Engineering: Silence the Scanner, Keep the Rule Sharp",
    ticket="R-PORTSCAN fires for 10.0.9.20, the authorised vulnerability scanner, every night, drowning real alerts. Tune it using a replay over the indexed logs: the scanner must stop firing; the loud attacker (12 ports) "
           "and the low-and-slow prober (6 ports over 6 hours) must still fire. Do not disable the rule and do not exclude a range.",
    setup=_setup_tuning,
    tasks=[
        ("replay", "Replay R-PORTSCAN over the logs and read who it fires for", "Detection Rules: Replay. Note every source and how many ports each touched.",
         lambda s: (bool(cw.entries(s, "replay_rule")) and (not cw.entries(s, "tune_rule") or cw.entries(s, "replay_rule")[0]["seq"] < cw.entries(s, "tune_rule")[0]["seq"]),
                    "replay R-PORTSCAN before you change it, and read who it fires for")),
        ("exclude", "Exclude the scanner's single address from the rule", "Add 10.0.9.20 as an exclusion (one IP: ranges are refused).",
         lambda s: ("10.0.9.20" in _r(s).get("exclude_ips", []), "10.0.9.20 is not excluded yet")),
        ("verify", "The replay now fires for exactly 198.51.100.77 and 198.51.100.200, with the rule enabled", "Replay again after tuning and check the list.",
         lambda s: (bool(_r(s).get("enabled")) and soc_eng.replay(s, _r(s)) == ["198.51.100.200", "198.51.100.77"]
                    and bool(cw.entries(s, "replay_rule")) and bool(cw.entries(s, "tune_rule"))
                    and cw.entries(s, "replay_rule")[-1]["seq"] > cw.entries(s, "tune_rule")[-1]["seq"],
                    f"the rule would fire for {', '.join(soc_eng.replay(s, _r(s))) or 'nothing'} (replay again after tuning): it must fire for both real sources and not the scanner")),
    ],
    constraints=[lambda s: (_r(s).get("enabled") is True, "the rule was disabled: that is not tuning"),
                 lambda s: (int(_r(s).get("threshold", 5)) <= 6, "the threshold was raised above the slow prober's 6 ports: the rule would miss it"),
                 lambda s: (all(":" not in x and "/" not in x for x in _r(s).get("exclude_ips", [])) and len(_r(s).get("exclude_ips", [])) <= 1, "exclusions must be the one scanner address")],
    limitations=["The rule engine is a distinct-port counter over indexed logs; real rules use windows, joins and risk scores."])


# ═══ 16 soc-log-source-silent ════════════════════════════════════════════════

def _setup_sources(state):
    assets = [asset("ws-fin-03", "10.0.5.43", "finance workstation", criticality="high", data="restricted"), asset("dc01", "10.0.0.5", "domain controller", criticality="critical", owner="identity-team"),
              asset("fw-edge", "10.0.0.1", "edge firewall", criticality="high", owner="network-ops")]
    logs = noise("soc-log-source-silent", ["ws-fin-03", "dc01"], 14)
    backlog = [log(f"L-LS{i:02d}", T(4, i * 4, 5), "Firewall", "fw-edge", f"allow TCP 443 from 10.0.5.43 to 203.0.113.88 (known C2, 312 bytes, every 4 minutes)", src_ip="10.0.5.43", dst_ip="203.0.113.88", dst_port="443", event="allow") for i in range(1, 9)]
    build(state, assets=assets, logs=logs, accounts=[account("f.moreau")], services=[service("directory", "Directory services", "critical", hosts=["dc01"])], alerts=[],
          iocs=[{"type": "ip", "value": "203.0.113.88", "threat": "C2", "confidence": "high"}],
          goal=("Two blind spots", "The edge firewall stopped reaching the SIEM six hours ago and the DC's timestamps are wrong. Something may have happened in that gap."))
    state["log_sources"] = [
        {"name": "fw-edge", "host": "fw-edge", "kind": "syslog", "dest_port": 5140, "expected_port": 514, "tz": "UTC", "parser": "syslog", "expected_parser": "syslog", "backlog": backlog,
         "backlog_alert": alert("AL-5601", "Outbound connection to known C2 (late)", "high", "ws-fin-03", "203.0.113.88")},
        {"name": "dc01-winsec", "host": "dc01", "kind": "windows", "dest_port": 514, "expected_port": 514, "tz": "UTC+5", "parser": "winevt", "expected_parser": "winevt", "backlog": []},
        {"name": "proxy01", "host": "proxy01", "kind": "proxy", "dest_port": 514, "expected_port": 514, "tz": "UTC", "parser": "json", "expected_parser": "json", "backlog": []},
    ]


def _src(state, name):
    return cw.find(state.get("log_sources", []), "name", name) or {}


register(
    "soc-log-source-silent", title="SOC Detection Engineering: The Firewall Went Silent Six Hours Ago",
    ticket="Health shows fw-edge silent and dc01-winsec skewed. Repair both at the source (the collector listens on 514; everything must report in UTC), then use what arrives: the firewall's missing hours may contain a detection.",
    setup=_setup_sources,
    tasks=[
        ("look", "Open Log sources and read why each source is unhealthy", "Log sources page: status text per source.", lambda s: (bool(cw.entries(s, "view_log_sources")), "open the Log sources page")),
        ("fix", "Repair fw-edge (collector port) and dc01-winsec (time zone)", "fw-edge sends to 5140, the collector listens on 514; dc01-winsec reports UTC+5, it must be UTC.",
         lambda s: (not soc_eng.source_problem(_src(s, "fw-edge")) and not soc_eng.source_problem(_src(s, "dc01-winsec")), "a source is still unhealthy")),
        ("hunt", "Retrieve the firewall lines that were stuck behind the gap", "Search the firewall for 203.0.113.88 now that the events arrived.", found([f"L-LS{i:02d}" for i in range(1, 9)], "the stuck C2 connections")),
        ("respond", "Dispose the late alert as a true positive, isolate ws-fin-03 and block 203.0.113.88", "The alert exists only now that the logs arrived; contain the host and the address.",
         all_of(disposed("AL-5601", "true_positive", {"malware_c2"}, {f"L-LS{i:02d}" for i in range(1, 9)}), isolated("ws-fin-03"), blocked_ips("203.0.113.88"))),
    ],
    constraints=[keep_hosts("dc01", "fw-edge"), lambda s: (_src(s, "proxy01").get("dest_port") == 514 and _src(s, "proxy01").get("tz") == "UTC", "the healthy proxy source was changed"), no_outage(("critical", "high"))],
    limitations=["Collectors are three fields (port, time zone, parser); queues, back-pressure and licence limits are not modelled."])


# ═══ 17 soc-mitre-technique-mapping ══════════════════════════════════════════

_TECH = {"AL-5701": ("T1566.001", {"L-MT01"}), "AL-5702": ("T1059.001", {"L-MT02"}), "AL-5703": ("T1003.001", {"L-MT03"}), "AL-5704": ("T1021.002", {"L-MT04"}), "AL-5705": ("T1041", {"L-MT05"})}


def _setup_mitre(state):
    assets = [asset("ws-hr-08", "10.0.5.38", "HR workstation", criticality="normal", data="restricted"), asset("fs01", "10.0.0.20", "file server", criticality="critical", data="restricted")]
    logs = noise("soc-mitre-technique-mapping", ["ws-hr-08", "fs01"], 16)
    logs += [log("L-MT01", T(9, 0, 0), "MailGW", "ws-hr-08", "h.baker opened Resume_2026.docm from external sender, macro enabled", user="h.baker", event="mail"),
             log("L-MT02", T(9, 1, 2), "EDR", "ws-hr-08", "WINWORD.EXE spawned powershell.exe -nop -w hidden -enc JAB...", user="h.baker", event="process", process="powershell.exe"),
             log("L-MT03", T(9, 12, 0), "EDR", "ws-hr-08", "rundll32.exe comsvcs.dll MiniDump (lsass.exe) written to C:\\Temp\\l.dmp", user="h.baker", event="process", process="rundll32.exe"),
             log("L-MT04", T(9, 25, 30), "WinSec", "fs01", "5140 admin share \\\\fs01\\C$ accessed by h.baker from ws-hr-08", user="h.baker", src_ip="10.0.5.38", event="5140"),
             log("L-MT05", T(9, 40, 0), "Firewall", "fs01", "allow TCP 443 from fs01 to 203.0.113.99, 1.4 GB out over the established C2 session", src_ip="10.0.0.20", dst_ip="203.0.113.99", dst_port="443", event="allow")]
    alerts = [alert("AL-5701", "Macro document opened", "medium", "ws-hr-08", ""), alert("AL-5702", "Encoded PowerShell", "high", "ws-hr-08", ""), alert("AL-5703", "LSASS memory dump", "critical", "ws-hr-08", ""),
              alert("AL-5704", "Admin share access", "high", "fs01", "10.0.5.38"), alert("AL-5705", "Large upload over existing session", "critical", "fs01", "203.0.113.99")]
    build(state, assets=assets, logs=logs, accounts=[account("h.baker", "HR specialist")], services=[service("file-services", "File services", "critical", hosts=["fs01"])], alerts=alerts,
          goal=("Map one intrusion to ATT&CK", "Five alerts are one intrusion. Map each to the technique its evidence shows, then write the case."))


def _mapped(state):
    for aid, (tech, decisive) in _TECH.items():
        a = cw.find(state.get("alerts", []), "id", aid) or {}
        if a.get("technique") != tech:
            return False, f"{aid}: the mapped technique does not match what the cited log shows" if a.get("technique") else f"{aid} has no technique mapped yet"
        if not set(a.get("technique_evidence") or []) & decisive:
            return False, f"{aid}: cite the log line that shows the technique"
    return True, ""


register(
    "soc-mitre-technique-mapping", title="SOC Tier-2: Map a Five-Alert Intrusion to MITRE ATT&CK",
    ticket="Five alerts are one intrusion from a macro document to data leaving the file server. Retrieve the evidence, map each alert to the ATT&CK technique that evidence demonstrates (citing the log line), "
           "then open one case covering all five with the affected hosts, account and a timeline.",
    setup=_setup_mitre,
    tasks=[
        ("evidence", "Retrieve the five key log lines", "Search MailGW, EDR and WinSec for h.baker, and the firewall on fs01 for the upload.", found([f"L-MT0{i}" for i in range(1, 6)], "the five key log lines")),
        ("map", "Map each alert to its technique with the decisive log line", "Macro doc, PowerShell, LSASS dump, admin share, exfiltration over the established channel: choose the technique ID that fits each, not the nearest-sounding one.", _mapped),
        ("judge", "Dispose all five alerts as true positives", "Pick the attack type that fits each (phishing, malware C2, credential theft, lateral movement, data exfiltration).",
         all_of(*[disposed(aid, "true_positive", set(), dec) for aid, (_, dec) in _TECH.items()])),
        ("case", "Open one case for all five alerts: scope hosts ws-hr-08 and fs01, account h.baker, and notes citing the start and the exfiltration",
         "Notes must cite evidence for the initial access and the upload.",
         all_of(scope_is(lambda c: len(c.get("alert_ids", [])) == 5, {"ws-hr-08", "fs01"}, accounts=["h.baker"]), case_notes(2, evidence_any=[{"L-MT01", "L-MT02"}, {"L-MT05"}], alerts=set(_TECH)))),
    ],
    constraints=[no_outage(("critical", "high"))],
    limitations=["The ATT&CK list is a dozen techniques; real mapping also names sub-techniques, data sources and tactics."])


# ═══ 18 soc-ioc-add-retro-hunt ═══════════════════════════════════════════════

NEWDOM = "cdn-update-svc.example"


def _setup_retro(state):
    assets = [asset("ws-mkt-02", "10.0.5.52", "marketing workstation", criticality="normal"), asset("ws-mkt-05", "10.0.5.55", "marketing workstation", criticality="normal"),
              asset("ws-ops-01", "10.0.5.11", "operations workstation", criticality="normal")]
    logs = noise("soc-ioc-add-retro-hunt", [a["name"] for a in assets], 20)
    logs += [log("L-RH01", T(7, 41, 0, 25), "DNS", "ws-mkt-02", f"query {NEWDOM} A -> 203.0.113.210", domain=NEWDOM, event="dns", src_ip="10.0.5.52"),
             log("L-RH02", T(9, 12, 0, 26), "Proxy", "ws-mkt-05", f"GET https://{NEWDOM}/agent.js 200", domain=NEWDOM, event="web", src_ip="10.0.5.55"),
             log("L-RH03", T(9, 30, 0, 26), "DNS", "ws-ops-01", f"query {NEWDOM}.example.net A -> 198.18.1.1 (a different, benign marketing domain)", domain=f"{NEWDOM}.example.net", event="dns", src_ip="10.0.5.11")]
    build(state, assets=assets, logs=logs, accounts=[account("m.diaz"), account("m.chu")], services=[service("marketing-web", "Marketing web tools", "low", hosts=["ws-ops-01"])], alerts=[],
          goal=("A new indicator, a 2-day retro-hunt", "Threat intel just published a C2 domain. Add it as an IOC, then hunt back through the logs for anyone who already talked to it."))


register(
    "soc-ioc-add-retro-hunt", title="SOC Tier-2: Add a Fresh C2 Domain and Hunt Backwards",
    ticket=f"Threat intel published {NEWDOM} as a C2 domain this morning. Add it to the indicator list, hunt for hosts that contacted it in the last two days (a lookalike domain exists), contain exactly those hosts and block the exact domain.",
    setup=_setup_retro,
    tasks=[
        ("ioc", "Add the domain as an IOC (type domain, threat C2)", "Threat Intel page: add the indicator.", lambda s: (any(i.get("value") == NEWDOM and i.get("type") == "domain" for i in s.get("iocs", [])), f"{NEWDOM} is not in the indicator list")),
        ("hunt", "Retrieve the two hits (one DNS-only, one proxy) and not the lookalike", "Search the exact domain with a field filter: domain=" + NEWDOM, found(["L-RH01", "L-RH02"], "the DNS hit and the proxy hit")),
        ("contain", "Isolate ws-mkt-02 and ws-mkt-05 and block the exact domain", "Only the two hosts that contacted the exact domain.", all_of(isolated("ws-mkt-02", "ws-mkt-05"), blocked_domains(NEWDOM))),
    ],
    constraints=[keep_hosts("ws-ops-01"), keep_domains(f"{NEWDOM}.example.net"), no_outage(("high", "critical"))],
    limitations=["Retro-hunting is limited to the indexed lab logs; real hunts also need retention and enrichment."])


SOC_MORE_SLUGS = ("soc-impossible-travel-mfa-fatigue", "soc-dns-tunneling-exfil", "soc-c2-beaconing-periodic", "soc-insider-bulk-download", "soc-cloud-access-key-abuse",
                  "soc-web-sqli-waf-blocked-vs-success", "soc-ioc-enrichment-three-ips", "soc-password-spray-one-success", "soc-ransomware-early-shadowcopy",
                  "soc-admin-logon-change-window", "soc-phish-attachment-targeted-purge", "soc-duplicate-alert-storm", "soc-cloud-backup-exfil-false-positive",
                  "soc-rdp-brute-then-success", "soc-detection-tuning-noisy-rule", "soc-log-source-silent", "soc-mitre-technique-mapping", "soc-ioc-add-retro-hunt")
