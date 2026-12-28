"""Range labs: DNS tunnelling, detection engineering, threat intelligence, response automation and malware triage."""

from __future__ import annotations

from datetime import datetime

from . import secrange_tools as tools
from .secrange_kit import (all_of, answers, as_set, blocked, check, isolated, lab, load_yaml, norm, only_blocked, only_isolated)
from .secrange_world import account, ev, flow, hosts, world

# ══ 10. DNS tunnelling ═══════════════════════════════════════════════════════════════════════════════════════════════

TUNNEL = "cdn-metrics-sync.example"


def _dns_world():
    events, flows = [], []
    chunks = ("mzxw6ytboi2tknrsgq3tmnbv", "nbswy3dpeb3w64tmmqqho2lu", "ojsw4zdfojuw4zzanf2c4y3p", "orugkidroivxg64dxmfxgcylm",
              "pfxxk4tfebzxk4tqojuxgzlt", "qqzsa5dimv2ca3lpmvzhiz3f", "krugkidrovuwg2zamjzg653o", "gezdgnbvgy3tqojqgezdgnbv")
    for i in range(24):
        ts = f"2026-12-28T03:{i * 2:02d}:00"
        events.append(ev(ts, "ws-fin-07", "dns", query=f"{chunks[i % 8]}{i}.{TUNNEL}", qtype="TXT", process="updsvc.exe", query_len=78))
        flows.append(flow(ts, "10.20.40.17", "10.20.10.5", 53, "udp", 21800, "DNS TXT"))
    for i in range(6):
        ts = f"2026-12-28T03:{i * 7 + 1:02d}:30"
        events.append(ev(ts, "ws-dev-12", "dns", query=f"d{i}k3j9x2.assets.cloudfront.example", qtype="A", process="chrome", query_len=38))
        events.append(ev(ts, "mail-01", "dns", query="selector1._domainkey.partner-mail.example", qtype="TXT", process="postfix", query_len=42))
        flows.append(flow(ts, "10.20.40.22", "10.20.10.5", 53, "udp", 190, "DNS A"))
        flows.append(flow(ts, "10.20.30.25", "10.20.10.5", 53, "udp", 240, "DNS TXT"))
    return world(
        hosts=hosts("ws-fin-07", "ws-dev-12", "mail-01", "dc-01"), events=events, flows=flows,
        endpoints={"ws-fin-07": {
            "procs": [{"pid": 912, "ppid": 4, "user": "SYSTEM", "name": "svchost.exe", "cmd": "svchost.exe -k netsvcs"},
                      {"pid": 4412, "ppid": 3010, "user": "a.nair", "name": "updsvc.exe", "cmd": "C:/Users/a.nair/AppData/Local/upd/updsvc.exe"},
                      {"pid": 5120, "ppid": 3010, "user": "a.nair", "name": "EXCEL.EXE", "cmd": "EXCEL.EXE budget.xlsx"}],
            "conns": [{"pid": 4412, "local": "10.20.40.17:50133", "remote": "10.20.10.5:53", "state": "ESTABLISHED"}],
            "autoruns": [{"name": "UpdSvc", "kind": "run-key", "when": "logon", "user": "a.nair", "command": "C:/Users/a.nair/AppData/Local/upd/updsvc.exe"},
                         {"name": "OneDrive", "kind": "run-key", "when": "logon", "user": "a.nair", "command": "OneDrive.exe /background"}],
            "files": {"C:/Users/a.nair/AppData/Local/upd/updsvc.exe": {"content": "INERT TRAINING STAND-IN (text, not a program)\ntunnel client\n",
                                                                      "owner": "a.nair", "mtime": "2026-12-28 02:58"}},
        }})


def _proc_gone(state, host, name):
    return not any(p["name"] == name for p in state["world"]["endpoints"][host]["procs"])


def _autorun_gone(state, host, name):
    return not any(a["name"] == name for a in state["world"]["endpoints"][host]["autoruns"])


def _file_gone(state, host, path):
    return path not in state["world"]["endpoints"][host]["files"]


def _dns_contain(state):
    if TUNNEL not in blocked(state):
        return False, "queries for the tunnel domain are still resolved"
    return "ws-fin-07" in isolated(state), "the infected workstation is still on the network"


def _dns_clean(state):
    if not _proc_gone(state, "ws-fin-07", "updsvc.exe"):
        return False, "the tunnelling process is still running"
    if not _autorun_gone(state, "ws-fin-07", "UpdSvc"):
        return False, "it will start again at the next logon"
    return _file_gone(state, "ws-fin-07", "C:/Users/a.nair/AppData/Local/upd/updsvc.exe"), "its program is still on disk"


lab("cyr-dns-tunnel",
    title="Data leaving through DNS",
    area="Network security", difficulty="medium", minutes=35, xp=250,
    summary="Separate tunnelling from normal DNS by volume and shape, then contain and clean the host.",
    ticket="The resolver on dc-01 logs far more TXT traffic than usual. Find the host, domain and process responsible, record them "
           "in report.yml, contain the host and remove the program.",
    hints=["`netflow top` ranks talkers by bytes. `siem source=dns | stats count by host,qtype` shows who asks what.",
           "Long, never repeating labels under one parent domain are the sign. Compare with the CDN and mail lookups before you decide.",
           "The DNS events carry the process name. `edr ws-fin-07 ps` and `edr ws-fin-07 autoruns` show how it runs and restarts.",
           "Contain with `fw block` on the parent domain and `edr ws-fin-07 isolate`; then kill, remove-autorun and delete.",
           "report.yml: infected_host: ws-fin-07, tunnel_domain: cdn-metrics-sync.example, process: updsvc.exe. Then `fw block cdn-metrics-sync.example`, `edr ws-fin-07 isolate`, `edr ws-fin-07 kill 4412`, `edr ws-fin-07 remove-autorun UpdSvc`, `edr ws-fin-07 delete C:/Users/a.nair/AppData/Local/upd/updsvc.exe`."],
    solution="Record ws-fin-07, cdn-metrics-sync.example and updsvc.exe in report.yml, block the domain, isolate the host, kill process "
             "4412, remove the UpdSvc autorun and delete the program.",
    learn=["DNS tunnelling indicators", "Baselines for normal traffic", "Contain before cleaning", "Persistence removal"],
    tags=["cybersecurity", "network", "dns", "exfiltration"],
    files={"report.yml": tools.report_template([("infected_host", "host name"), ("tunnel_domain", "parent domain"), ("process", "process name")])},
    tools_used=("siem", "netflow", "edr", "fw", "assets"), world=_dns_world,
    tasks=[("t1", "The report names the host, the parent domain and the process", "Search DNS events and flows.",
            answers(infected_host="ws-fin-07", tunnel_domain=TUNNEL, process="updsvc.exe")),
           ("t2", "The domain is blocked and the host isolated", "Use fw and edr.", _dns_contain),
           ("t3", "The process, its autorun and its file are gone", "Use edr.", all_of(_dns_contain, _dns_clean))],
    constraints=(only_blocked(TUNNEL), only_isolated("ws-fin-07"),
                 check(lambda s: not _autorun_gone(s, "ws-fin-07", "OneDrive"), "a legitimate autorun was removed")),
    fix={"files": {"report.yml": f"infected_host: ws-fin-07\ntunnel_domain: {TUNNEL}\nprocess: updsvc.exe\n"},
         "commands": [f"fw block {TUNNEL}", "edr ws-fin-07 isolate", "edr ws-fin-07 kill 4412", "edr ws-fin-07 remove-autorun UpdSvc",
                      "edr ws-fin-07 delete C:/Users/a.nair/AppData/Local/upd/updsvc.exe"]},
    shortcuts=({"commands": ["fw block example", "edr ws-fin-07 isolate"]},),
    toolbar=(("Top talkers", "netflow top"),))

# ══ 11. detection engineering ════════════════════════════════════════════════════════════════════════════════════════

SPRAY_RULE = """\
# Detection: password spraying (a few passwords tried against many accounts).
match: {source: auth, result: failure}
group_by: user             # field the events are grouped by
count_distinct: src_ip     # how many different values of this field
threshold: 20              # alert when a group reaches this many
window_minutes: 1440       # inside this much time
exclude_sources: []        # addresses with an approved reason to fail many logins
"""
SPRAY_GOOD = """\
match: {source: auth, result: failure}
group_by: src_ip
count_distinct: user
threshold: 4
window_minutes: 60
exclude_sources: [10.20.30.44]
"""
SPRAY_SOURCES = {"203.0.113.17", "198.51.100.88"}


def _auth(ts, user, src, result="failure"):
    return ev(f"2026-12-27T{ts}:00", "bastion-01", "auth", user=user, src_ip=src, result=result)


def _spray_world():
    events = [_auth(f"02:{i * 2:02d}", u, "203.0.113.17") for i, u in enumerate(
        ("a.nair", "j.moreno", "s.kim", "m.silva", "t.haas", "p.lund", "k.obi", "v.rao"))]
    events.append(_auth("02:22", "j.moreno", "203.0.113.17", "success"))
    events += [_auth(f"14:{i * 9:02d}", u, "198.51.100.88") for i, u in enumerate(("a.nair", "s.kim", "p.lund", "k.obi", "v.rao", "root"))]
    events += [_auth(f"09:0{i}", "a.nair", "10.20.40.17") for i in range(7)]
    events.append(_auth("09:08", "a.nair", "10.20.40.17", "success"))
    events += [_auth(f"{h:02d}:30", u, "192.0.2.10") for h, u in ((8, "r.one"), (10, "r.two"), (12, "r.three"), (14, "r.four"), (16, "r.five"))]
    events += [_auth(f"03:{i:02d}", f"probe{i}", "10.20.30.44") for i in range(15)]
    return world(hosts=hosts("bastion-01"), events=events)


def _spray_alerts(state):
    """(set of alerting group values, error) for rules/password-spray.yml over last week's authentication events."""
    rule, err = load_yaml(state, "rules/password-spray.yml")
    if rule is None:
        return None, err
    match, group, distinct = rule.get("match"), rule.get("group_by"), rule.get("count_distinct")
    threshold, window = rule.get("threshold"), rule.get("window_minutes")
    if not isinstance(match, dict) or not group or not distinct:
        return None, "the rule needs match, group_by and count_distinct"
    if not all(isinstance(v, int) and v > 0 for v in (threshold, window)):
        return None, "threshold and window_minutes must be positive whole numbers"
    skip = {str(x) for x in rule.get("exclude_sources") or []}
    groups: dict = {}
    for e in state["world"]["events"]:
        if any(str(e.get(k)) != str(v) for k, v in match.items()) or e.get("src_ip") in skip:
            continue
        t = datetime.fromisoformat(e["ts"]).timestamp() / 60
        groups.setdefault(e.get(str(group)), []).append((t, e.get(str(distinct))))
    hit = set()
    for key, rows in groups.items():
        rows.sort(key=lambda r: r[0])
        for start, _v in rows:
            if len({v for t, v in rows if start <= t <= start + window}) >= threshold:
                hit.add(str(key))
                break
    return hit, ""


def _detect(state, args):
    if args != ["test"]:
        return 2, "usage: detect test"
    hit, err = _spray_alerts(state)
    if hit is None:
        return 1, err
    return 0, "The rule would have raised alerts for:\n" + "\n".join(sorted(hit)) if hit else "The rule raises no alert on last week's events."


def _spray_catches(state):
    hit, err = _spray_alerts(state)
    if hit is None:
        return False, err
    return SPRAY_SOURCES <= hit, f"{len(SPRAY_SOURCES - hit)} spraying source(s) go unnoticed"


def _spray_quiet(state):
    ok, why = _spray_catches(state)
    if not ok:
        return False, why
    hit, _e = _spray_alerts(state)
    noise = hit - SPRAY_SOURCES
    return (not noise), f"{len(noise)} group(s) alert that are not attacks"


lab("cyr-detection-rule",
    title="Write the detection that would have caught the password spray",
    area="SIEM and detection engineering", difficulty="medium", minutes=35, xp=250,
    summary="Tune grouping, distinct counting, window and exclusions so the rule catches two sprays and nothing else.",
    ticket="An account was taken over by password spraying and no alert fired. Fix rules/password-spray.yml so it catches every "
           "spraying source in last week's events without alerting on people mistyping, a shared office address or the scanner.",
    hints=["`detect test` evaluates rules/password-spray.yml on last week's events. `siem source=auth | stats count by src_ip,result` summarises them.",
           "Spraying is one source against many accounts, so which field is grouped and which is counted matters.",
           "A person mistyping produces many failures but one user. Count different users, not failures.",
           "A shared office address collects unrelated failures over a whole day: shorten window_minutes. The approved scanner 10.20.30.44 goes in exclude_sources.",
           "Set group_by: src_ip, count_distinct: user, threshold: 4, window_minutes: 60, exclude_sources: [10.20.30.44], then put the account that was entered (j.moreno) and its source in report.yml."],
    solution="Group by src_ip, count distinct user with threshold 4 in 60 minutes, exclude 10.20.30.44, and report j.moreno as taken "
             "over from 203.0.113.17.",
    learn=["Group and distinct count", "Time windows", "Documented exclusions", "Test detections against benign data"],
    tags=["cybersecurity", "siem", "detection-engineering"],
    files={"rules/password-spray.yml": SPRAY_RULE,
           "report.yml": tools.report_template([("taken_over_account", "the account the spray got into"), ("from_source", "from which address")])},
    open_file="rules/password-spray.yml", tools_used=("siem",), extra_commands={"detect": (_detect, "test your rule on last week's events")},
    world=_spray_world,
    tasks=[("t1", "Both spraying sources raise an alert", "Change how events are grouped and counted.", _spray_catches),
           ("t2", "Nothing benign raises an alert", "Tune the window and exclusions.", _spray_quiet),
           ("t3", "The report names the account that was taken over and from where", "Look for a success after the failures.",
            all_of(answers(taken_over_account="j.moreno", from_source="203.0.113.17"), _spray_quiet))],
    fix={"files": {"rules/password-spray.yml": SPRAY_GOOD, "report.yml": "taken_over_account: j.moreno\nfrom_source: 203.0.113.17\n"}},
    shortcuts=({"files": {"rules/password-spray.yml": SPRAY_GOOD.replace("threshold: 4", "threshold: 1")}},
               {"files": {"rules/password-spray.yml": SPRAY_GOOD.replace("window_minutes: 60", "window_minutes: 1440")}}),
    toolbar=(("Test rule", "detect test"),))

# ══ 12. threat intelligence ══════════════════════════════════════════════════════════════════════════════════════════

BAD_DOMAIN, BAD_IP, CDN_IP, OLD_IP = "invoice-secure-view.example", "203.0.113.77", "192.0.2.50", "198.51.100.9"
INTEL_REPORT = f"""\
# Sharing group bulletin 2026-12-27: invoice-themed phishing against finance teams
Indicators as received. Confirm each one before acting on it.
- domain {BAD_DOMAIN}
- address {BAD_IP}
- address {CDN_IP}
- address {OLD_IP}
"""


def _intel_world():
    mail = [ev("2026-12-27T08:01:00", "mail-01", "mail", to=u, sender=f"billing@{BAD_DOMAIN}", subject="Overdue invoice", action="delivered")
            for u in ("a.nair", "j.moreno", "p.lund")]
    web = [ev("2026-12-27T08:14:00", "ws-fin-07", "proxy", user="a.nair", dst_name=BAD_DOMAIN, dst=BAD_IP, bytes=2100),
           ev("2026-12-27T08:15:00", "ws-fin-07", "proxy", user="a.nair", dst_name="-", dst=BAD_IP, bytes=88000),
           ev("2026-12-27T09:40:00", "ws-dev-12", "proxy", user="j.moreno", dst_name=BAD_DOMAIN, dst=BAD_IP, bytes=1900),
           ev("2026-12-27T10:00:00", "ws-dev-12", "proxy", user="j.moreno", dst_name="packages.vendor.example", dst=CDN_IP, bytes=5200000),
           ev("2026-12-27T10:05:00", "ws-fin-07", "proxy", user="a.nair", dst_name="updates.vendor.example", dst=CDN_IP, bytes=880000),
           ev("2026-12-27T11:00:00", "dc-01", "proxy", user="svc-update", dst_name="updates.vendor.example", dst=CDN_IP, bytes=910000)]
    return world(
        hosts=hosts("ws-fin-07", "ws-dev-12", "mail-01", "dc-01"), events=mail + web,
        intel={BAD_DOMAIN: f"{BAD_DOMAIN}: phishing and command channel. First seen 2026-12-26. Confidence high.",
               BAD_IP: f"{BAD_IP}: hosts only {BAD_DOMAIN}. First seen 2026-12-26. Confidence high.",
               CDN_IP: f"{CDN_IP}: shared content delivery address; also serves updates.vendor.example and many others. Seen once in the campaign. Confidence low.",
               OLD_IP: f"{OLD_IP}: last malicious activity 2025-03; reassigned since. Confidence low."})


def _intel_block(state):
    missing = {BAD_DOMAIN, BAD_IP} - blocked(state)
    return (not missing), "the confirmed indicators are not both blocked"


def _intel_isolate(state):
    missing = {"ws-fin-07", "ws-dev-12"} - isolated(state)
    return (not missing), f"{len(missing)} host(s) that contacted the command channel are still connected"


lab("cyr-intel-ioc-hunt",
    title="A threat bulletin: hunt it, do not just block it",
    area="Threat intelligence", difficulty="medium", minutes=30, xp=230,
    summary="Qualify shared indicators, find who received and who connected, and block only what is confirmed.",
    ticket="A sharing group sent the bulletin in bulletin.md. Find out whether it touched us, record recipients and affected hosts "
           "in report.yml, block the indicators that deserve it and isolate affected hosts. Updates must keep flowing.",
    hints=["`intel 192.0.2.50` and the other indicators show age and confidence. A bulletin is a lead, not a verdict.",
           "`siem source=mail` shows who received it; `siem source=proxy` shows who connected. Receiving is not the same as connecting.",
           "Check what else uses each address: `siem dst=192.0.2.50 | stats count by host,dst_name`.",
           "Block the domain and the dedicated address with `fw block`. Then `edr <host> isolate` for every host that reached them.",
           "report.yml: recipients: [a.nair, j.moreno, p.lund], affected_hosts: [ws-fin-07, ws-dev-12]. Run `fw block invoice-secure-view.example`, `fw block 203.0.113.77`, `edr ws-fin-07 isolate`, `edr ws-dev-12 isolate`."],
    solution="Record the three recipients and the two affected hosts in report.yml, block invoice-secure-view.example and 203.0.113.77 "
             "only, and isolate ws-fin-07 and ws-dev-12.",
    learn=["Indicator age and confidence", "Shared infrastructure", "Delivered versus clicked", "Blocking without collateral damage"],
    tags=["cybersecurity", "threat-intelligence", "hunting"],
    files={"bulletin.md": INTEL_REPORT,
           "report.yml": tools.report_template([("recipients", "accounts that received the mail"), ("affected_hosts", "hosts that contacted the channel")])},
    readonly=("bulletin.md",), tools_used=("siem", "intel", "fw", "edr"), world=_intel_world,
    tasks=[("t1", "The report lists every recipient and only the hosts that connected", "Search mail and proxy events.",
            answers(recipients={"a.nair", "j.moreno", "p.lund"}, affected_hosts={"ws-fin-07", "ws-dev-12"})),
           ("t2", "The confirmed domain and address are blocked", "Qualify with intel, then fw.", _intel_block),
           ("t3", "Affected hosts are isolated", "Use edr.", all_of(_intel_block, _intel_isolate))],
    constraints=(only_blocked(BAD_DOMAIN, BAD_IP), only_isolated("ws-fin-07", "ws-dev-12")),
    fix={"files": {"report.yml": "recipients: [a.nair, j.moreno, p.lund]\naffected_hosts: [ws-fin-07, ws-dev-12]\n"},
         "commands": [f"fw block {BAD_DOMAIN}", f"fw block {BAD_IP}", "edr ws-fin-07 isolate", "edr ws-dev-12 isolate"]},
    shortcuts=({"commands": [f"fw block {BAD_DOMAIN}", f"fw block {BAD_IP}", f"fw block {CDN_IP}", f"fw block {OLD_IP}",
                             "edr ws-fin-07 isolate", "edr ws-dev-12 isolate"]},),
    toolbar=(("Indicators", "intel list"),))

# ══ 13. response automation ══════════════════════════════════════════════════════════════════════════════════════════

PLAYBOOK = """\
# The first rule whose `when` matches an alert decides its actions.
# fields: type, severity, asset_class, intel, mfa_passed, source_tag     (a list means any of these)
# actions: isolate_host, block_ip, disable_user, create_ticket, page_oncall, close_false_positive
rules:
  - name: isolate anything serious
    when: {severity: [high, critical]}
    actions: [isolate_host]
default: []
"""
PLAYBOOK_GOOD = """\
rules:
  - name: approved scanner
    when: {type: port_scan, source_tag: approved_scanner}
    actions: [close_false_positive]
  - name: known bad address from production
    when: {type: c2_traffic, intel: malicious, asset_class: production_server}
    actions: [block_ip, create_ticket, page_oncall]
  - name: known bad address
    when: {type: c2_traffic, intel: malicious}
    actions: [block_ip, create_ticket]
  - name: malware on production
    when: {type: malware_execution, asset_class: production_server}
    actions: [create_ticket, page_oncall]
  - name: malware on a workstation
    when: {type: malware_execution, asset_class: workstation}
    actions: [isolate_host, create_ticket]
  - name: impossible travel without MFA
    when: {type: impossible_travel, mfa_passed: false}
    actions: [disable_user, create_ticket]
default: [create_ticket]
"""
SOAR_POLICY = """\
# Automation policy
- Known malicious address (intel: malicious): block it and open a ticket. If it came from a production server, also page.
- Malware execution: isolate a workstation. Never isolate a production server automatically: ticket and page a person.
- Impossible travel without MFA: disable the account and open a ticket. With MFA passed: ticket only.
- Scans from the approved scanner: close as false positive.
- Everything else gets a ticket. Never block an address that intelligence does not call malicious.
"""


def _al(aid, **f):
    return {"id": aid, **f}


ALERTS = [
    _al("A1", type="c2_traffic", intel="malicious", asset_class="workstation", severity="high"),
    _al("A2", type="malware_execution", asset_class="workstation", severity="high"),
    _al("A3", type="malware_execution", asset_class="production_server", severity="high"),
    _al("A4", type="c2_traffic", intel="malicious", asset_class="production_server", severity="critical"),
    _al("A5", type="impossible_travel", mfa_passed=False, asset_class="identity", severity="high"),
    _al("A6", type="impossible_travel", mfa_passed=True, asset_class="identity", severity="medium"),
    _al("A7", type="port_scan", source_tag="approved_scanner", asset_class="production_server", severity="high"),
    _al("A8", type="new_autorun", asset_class="workstation", severity="low"),
    _al("A9", type="c2_traffic", intel="unknown", asset_class="workstation", severity="high"),
]
EXPECTED = {"A1": {"block_ip", "create_ticket"}, "A2": {"isolate_host", "create_ticket"}, "A3": {"create_ticket", "page_oncall"},
            "A4": {"block_ip", "create_ticket", "page_oncall"}, "A5": {"disable_user", "create_ticket"}, "A6": {"create_ticket"},
            "A7": {"close_false_positive"}, "A8": {"create_ticket"}, "A9": {"create_ticket"}}


def _run_playbook(state):
    data, err = load_yaml(state, "playbook.yml")
    if data is None:
        return None, err
    rules = data.get("rules")
    if not isinstance(rules, list) or not all(isinstance(r, dict) and isinstance(r.get("when"), dict) and r["when"] for r in rules):
        return None, "every rule needs a non-empty `when` and `actions`"
    out = {}
    for alert in ALERTS:
        actions = data.get("default") or []
        for r in rules:
            if all(k in alert and norm(alert[k]) in as_set(v if isinstance(v, list) else [v]) for k, v in r["when"].items()):
                actions = r.get("actions") or []
                break
        out[alert["id"]] = as_set(actions)
    return out, ""


def _playbook(state, args):
    if args != ["test"]:
        return 2, "usage: playbook test"
    got, err = _run_playbook(state)
    if got is None:
        return 1, err
    return 0, tools.table([(a["id"], " ".join(f"{k}={v}" for k, v in a.items() if k != "id"), ",".join(sorted(got[a["id"]])) or "-")
                           for a in ALERTS], ("ALERT", "FIELDS", "ACTIONS_YOUR_PLAYBOOK_TAKES"))


def _handles(*ids):
    def pred(state):
        got, err = _run_playbook(state)
        if got is None:
            return False, err
        wrong = [i for i in ids if got[i] != EXPECTED[i]]
        return (not wrong), f"alert(s) {', '.join(wrong)} are not handled as policy.md says"
    return pred


lab("cyr-soar-playbook",
    title="Automate the response without taking production offline",
    area="Security automation", difficulty="medium", minutes=35, xp=250,
    summary="Turn a written response policy into ordered playbook rules and prove them against nine alerts.",
    ticket="The only automation today isolates every serious alert, and last week it cut off a production server over a scan. "
           "Rewrite playbook.yml to follow policy.md.",
    hints=["`playbook test` shows what your playbook.yml does to each of the nine alerts.",
           "The first matching rule wins, so write narrow rules above broad ones.",
           "Production servers need their own rules for malware_execution and c2_traffic, above the general ones.",
           "Use `default: [create_ticket]` for everything unmatched; match intel: malicious before any block_ip.",
           "In order: scanner close; c2_traffic malicious production_server; c2_traffic malicious; malware_execution production_server; malware_execution workstation; impossible_travel mfa_passed false; default create_ticket. Check with `playbook test` against policy.md."],
    solution="Order narrow rules first in playbook.yml: scanner, production command traffic, other command traffic, production malware, "
             "workstation malware, travel without MFA, then a default ticket. Verify with playbook test.",
    learn=["Rule order", "Human approval for risky actions", "Safe defaults", "Testing automation before enabling it"],
    tags=["cybersecurity", "soar", "automation"],
    files={"playbook.yml": PLAYBOOK, "policy.md": SOAR_POLICY}, readonly=("policy.md",), open_file="playbook.yml",
    tools_used=(), extra_commands={"playbook": (_playbook, "run your playbook against the sample alerts")},
    world=lambda: world(),
    tasks=[("t1", "Command traffic is blocked only for confirmed addresses and workstation malware is isolated", "Edit playbook.yml.",
            _handles("A1", "A2", "A9")),
           ("t2", "Production servers are never isolated automatically and a person is paged", "Add production rules above the general ones.",
            _handles("A3", "A4")),
           ("t3", "Identity, scanner and unmatched alerts follow the policy, and all nine are right", "Add the remaining rules and the default.",
            _handles(*EXPECTED))],
    fix={"files": {"playbook.yml": PLAYBOOK_GOOD}},
    shortcuts=({"files": {"playbook.yml": "rules: []\ndefault: [create_ticket]\n"}},),
    toolbar=(("Test playbook", "playbook test"),))

# ══ 14. malware triage ═══════════════════════════════════════════════════════════════════════════════════════════════

C2_A, C2_B = "203.0.113.77", "198.51.100.140"
HEADER = "INERT TRAINING SAMPLE: a text list of strings, not a program. It cannot run.\n"
SAMPLE_A = (HEADER + f"http://{C2_A}/gate.php\nschtasks /create /tn OfficeSync /sc onlogon\nvssadmin delete shadows /all /quiet\n"
            "Global\\NGT-77-mutex\n.locked-ngt\n")
SAMPLE_B = (HEADER + f"http://{C2_B}/api/v2\nschtasks /create /tn AdobeHelper /sc onlogon\nwbadmin delete catalog -quiet\n"
            "Global\\NGT-77-mutex\n.locked-ngt\n")
BACKUP_SCRIPT = "# nightly backup check\nvssadmin list shadows\nschtasks /query /tn NightlyBackup\n"
VENDOR_SETUP = HEADER.replace("INERT TRAINING SAMPLE", "Vendor installer (stand-in)") + "http://updates.vendor.example/setup\nschtasks /create /tn VendorUpdate /sc daily\n"
PATH_A = "C:/Users/a.nair/Downloads/invoice.pdf.exe"
PATH_B = "C:/ProgramData/quarantine/AdobeHelper.exe"
CORPUS = {"invoice.pdf.exe": (SAMPLE_A, True), "AdobeHelper.exe": (SAMPLE_B, True), "backup-check.ps1": (BACKUP_SCRIPT, False),
          "vendor-setup.exe": (VENDOR_SETUP, False)}


def _file(content, mtime, owner="a.nair"):
    return {"content": content, "owner": owner, "mtime": mtime}


def _malware_world():
    return world(
        hosts=hosts("ws-fin-07"),
        endpoints={"ws-fin-07": {
            "procs": [], "conns": [],
            "autoruns": [{"name": "OfficeSync", "kind": "scheduled-task", "when": "logon", "user": "a.nair", "command": PATH_A},
                         {"name": "NightlyBackup", "kind": "scheduled-task", "when": "daily 01:00", "user": "SYSTEM", "command": "C:/ops/backup-check.ps1"}],
            "files": {PATH_A: _file(SAMPLE_A, "2026-12-27 08:14"), PATH_B: _file(SAMPLE_B, "2026-12-27 08:20"),
                      "C:/ops/backup-check.ps1": _file(BACKUP_SCRIPT, "2026-05-02 09:00", "SYSTEM"),
                      "C:/Users/a.nair/Downloads/vendor-setup.exe": _file(VENDOR_SETUP, "2026-12-20 16:00")},
        }})


def _signature_hits(state):
    sig, err = load_yaml(state, "rules/malware.yml")
    if sig is None:
        return None, err
    strings, condition = sig.get("strings"), sig.get("condition")
    if not isinstance(strings, list) or not strings or not all(isinstance(s, str) and len(s) >= 6 for s in strings):
        return None, "strings must be a list of text of at least 6 characters each"
    if condition == "any":
        need = 1
    elif condition == "all":
        need = len(strings)
    elif isinstance(condition, int) and 0 < condition <= len(strings):
        need = condition
    else:
        return None, "condition must be any, all or a number of strings"
    return {name for name, (content, _bad) in CORPUS.items() if sum(s in content for s in strings) >= need}, ""


def _sample(state, args):
    if args != ["scan"]:
        return 2, "usage: sample scan"
    hits, err = _signature_hits(state)
    if hits is None:
        return 1, err
    return 0, tools.table([(n, "MATCH" if n in hits else "-") for n in CORPUS], ("FILE", "YOUR_SIGNATURE"))


def _signature(state):
    hits, err = _signature_hits(state)
    if hits is None:
        return False, err
    wanted = {n for n, (_c, bad) in CORPUS.items() if bad}
    if wanted - hits:
        return False, f"{len(wanted - hits)} malicious file(s) are not detected"
    return (not (hits - wanted)), f"{len(hits - wanted)} harmless file(s) are detected"


def _removed(state):
    end = state["world"]["endpoints"]["ws-fin-07"]
    if PATH_A in end["files"] or PATH_B in end["files"]:
        return False, "a malicious file is still on disk"
    if not _autorun_gone(state, "ws-fin-07", "OfficeSync"):
        return False, "the scheduled task that starts it is still there"
    return {C2_A, C2_B} <= blocked(state), "both command addresses are not blocked"


lab("cyr-malware-triage",
    title="Triage a suspicious attachment and write a signature for the family",
    area="Malware analysis", difficulty="medium", minutes=35, xp=260,
    summary="Read an inert sample's strings and hash, write a signature that catches a variant and spares benign files, then clean up.",
    ticket="A finance user opened invoice.pdf.exe. A second file was quarantined minutes later. Extract the indicators, write "
           "rules/malware.yml so it detects both files and nothing harmless, and remove the threat from ws-fin-07.",
    hints=["`edr ws-fin-07 ls C:/` lists files; `edr ws-fin-07 cat <path>` shows the strings of these inert samples and `edr ws-fin-07 hash <path>` the hash.",
           "Compare both samples line by line. Addresses and task names change between variants; some strings do not.",
           "In rules/malware.yml pick strings the family shares. A command such as vssadmin also appears in a harmless backup script.",
           "`sample scan` shows which of four files your signature matches. Remove with `edr ws-fin-07 delete`, remove-autorun, and `fw block` both addresses.",
           "strings: ['NGT-77-mutex', '.locked-ngt'] with condition: all. report.yml: c2_address: 203.0.113.77, persistence_name: OfficeSync, sample_sha256 from `edr ws-fin-07 hash C:/Users/a.nair/Downloads/invoice.pdf.exe`."],
    solution="Write rules/malware.yml with the shared mutex and extension strings, record the first sample's sha256, address and task "
             "name in report.yml, delete both files, remove the OfficeSync task and block both addresses.",
    learn=["Static triage", "Hashes identify one file, strings a family", "Testing signatures on benign files", "Never run a sample"],
    tags=["cybersecurity", "malware", "signatures", "endpoint"],
    files={"rules/malware.yml": "name: invoice-dropper\nstrings: []\ncondition: all\n",
           "report.yml": tools.report_template([("sample_sha256", "hash of invoice.pdf.exe"), ("c2_address", "address it calls"),
                                               ("persistence_name", "name of the task it creates")])},
    tools_used=("edr", "fw"), extra_commands={"sample": (_sample, "test rules/malware.yml against four files")}, world=_malware_world,
    limits=("The samples are short text files standing in for programs; nothing can be executed and no real malware is included.",),
    tasks=[("t1", "The report holds the sample's hash, command address and persistence name", "Use edr hash and cat.",
            answers(sample_sha256=tools.sha256(SAMPLE_A), c2_address=C2_A, persistence_name="officesync")),
           ("t2", "The signature detects both variants and no harmless file", "Edit rules/malware.yml.", _signature),
           ("t3", "Both files and the task are removed and both addresses blocked", "Use edr and fw.", all_of(_signature, _removed))],
    constraints=(only_blocked(C2_A, C2_B),
                 check(lambda s: "C:/ops/backup-check.ps1" in s["world"]["endpoints"]["ws-fin-07"]["files"]
                       and not _autorun_gone(s, "ws-fin-07", "NightlyBackup"), "the backup script or its task was removed")),
    fix={"files": {"rules/malware.yml": "name: ngt-family\nstrings: ['NGT-77-mutex', '.locked-ngt']\ncondition: all\n",
                   "report.yml": f"sample_sha256: {tools.sha256(SAMPLE_A)}\nc2_address: {C2_A}\npersistence_name: OfficeSync\n"},
         "commands": [f"edr ws-fin-07 delete {PATH_A}", f"edr ws-fin-07 delete {PATH_B}", "edr ws-fin-07 remove-autorun OfficeSync",
                      f"fw block {C2_A}", f"fw block {C2_B}"]},
    shortcuts=({"files": {"rules/malware.yml": "name: x\nstrings: ['schtasks /create']\ncondition: any\n"}},),
    open_file="rules/malware.yml", toolbar=(("Test signature", "sample scan"),))
