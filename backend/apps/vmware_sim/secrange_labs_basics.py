"""Range labs: network exposure, Windows hardening, access review, vulnerability triage and SIEM alert triage."""

from __future__ import annotations

from . import secrange_tools as tools
from .secrange_kit import (all_of, answers, check, lab, load_yaml, only_blocked, only_isolated)
from .secrange_world import account, ev, hosts, world

# ══ 1. exposure mapping and segmentation ═════════════════════════════════════════════════════════════════════════════

SERVERS = ("bastion-01", "mail-01", "web-prod-01", "api-prod-01", "db-prod-01", "monitor-prod-01", "commvault", "dc-01")

FIREWALL = """\
# Perimeter and internal rules. First match wins; anything not matched is denied.
# from: internet | users | mgmt | dmz | any      to: a host name, a zone, or any      port: number or any
rules:
  - {from: internet, to: dmz, port: any, action: allow}   # added during a migration, never removed
  - {from: users, to: any, port: any, action: allow}
  - {from: mgmt, to: any, port: any, action: allow}
  - {from: dmz, to: db-prod-01, port: 5432, action: allow}
"""
FIREWALL_GOOD = """\
rules:
  - {from: mgmt, to: any, port: any, action: allow}
  - {from: dmz, to: db-prod-01, port: 5432, action: allow}
  - {from: internet, to: web-prod-01, port: 443, action: allow}
  - {from: internet, to: api-prod-01, port: 8443, action: allow}
  - {from: internet, to: mail-01, port: 25, action: allow}
  - {from: internet, to: mail-01, port: 443, action: allow}
  - {from: internet, to: bastion-01, port: 22, action: allow}
  - {from: users, to: web-prod-01, port: 443, action: allow}
  - {from: users, to: api-prod-01, port: 8443, action: allow}
  - {from: users, to: mail-01, port: 443, action: allow}
  - {from: users, to: bastion-01, port: 22, action: allow}
  - {from: users, to: dc-01, port: 88, action: allow}
  - {from: users, to: dc-01, port: 389, action: allow}
  - {from: users, to: dc-01, port: 445, action: allow}
"""
NETWORK_POLICY = """\
# Network access policy (servers)

From the internet, only these may be reached:
  web-prod-01 443, api-prod-01 8443, mail-01 25 and 443, bastion-01 22
From the users zone, only these:
  web-prod-01 443, api-prod-01 8443, mail-01 443, bastion-01 22, dc-01 88, 389 and 445
The management zone may reach every server.
db-prod-01 5432 is reached from the dmz (the orders API) and from management, nowhere else.
"""
FROM_INTERNET = {("web-prod-01", 443), ("api-prod-01", 8443), ("mail-01", 25), ("mail-01", 443), ("bastion-01", 22)}
FROM_USERS = {("web-prod-01", 443), ("api-prod-01", 8443), ("mail-01", 443), ("bastion-01", 22), ("dc-01", 88), ("dc-01", 389),
              ("dc-01", 445)}


def _exposed(state, zone):
    rules, err = tools.firewall_rules(state)
    if err:
        return None, err
    w = state["world"]
    return {(n, s["port"]) for n, h in w["hosts"].items() for s in h["services"] if tools.reaches(w, rules, zone, n, s["port"])}, ""


def _zone_is(zone, allowed):
    def pred(state):
        have, err = _exposed(state, zone)
        if have is None:
            return False, err
        extra, missing = sorted(have - allowed), sorted(allowed - have)
        if extra:
            return False, f"still reachable from {zone} against the policy: " + ", ".join(f"{h}:{p}" for h, p in extra[:3])
        if missing:
            return False, f"the policy allows it but {zone} can no longer reach: " + ", ".join(f"{h}:{p}" for h, p in missing[:3])
        return True, ""
    return pred


def _mgmt_and_app(state):
    rules, err = tools.firewall_rules(state)
    if err:
        return False, err
    w = state["world"]
    cut = [n for n, h in w["hosts"].items() for s in h["services"] if not tools.reaches(w, rules, "mgmt", n, s["port"])]
    if cut:
        return False, f"management can no longer reach {cut[0]}"
    return tools.reaches(w, rules, "dmz", "db-prod-01", 5432), "the orders API can no longer reach its database"


lab("cyr-exposure-map",
    title="Find what the internet can reach, then close it without breaking the shop",
    area="Network security", difficulty="easy", minutes=30, xp=150,
    summary="Map exposed services with a scan, compare them with the network policy and rewrite the rules.",
    ticket="A rule added during a migration was never removed. Find which server services the internet can reach that the policy "
           "in network-policy.md forbids, record them in report.yml, then make firewall.yml match the policy.",
    hints=["`assets` lists the estate and `scan web-prod-01 --from internet` shows what an outsider sees. Repeat for each dmz host.",
           "Compare the open ports with network-policy.md. Write report.yml `unwanted_from_internet` as a list such as [host:port, host:port].",
           "firewall.yml is read top down and the first match wins; whatever matches nothing is denied. Replace the broad `any` rules with one rule per allowed service.",
           "The users zone is as broad as the internet rule. `scan db-prod-01 --from users` should show 5432 filtered when you are done.",
           "In report.yml list mail-01:22, web-prod-01:22, web-prod-01:8080 and api-prod-01:22. In firewall.yml keep the mgmt rule and the dmz to db-prod-01 5432 rule, then add one allow rule per line of the policy."],
    solution="Record mail-01:22, web-prod-01:22, web-prod-01:8080 and api-prod-01:22 in report.yml, then replace the broad internet and "
             "users rules in firewall.yml with one allow rule for each service in network-policy.md, keeping management and the API to database rules.",
    learn=["Default deny", "First match wins", "Test reachability from the attacker's side", "Segment the database"],
    tags=["cybersecurity", "network", "firewall", "segmentation"],
    files={"firewall.yml": FIREWALL, "network-policy.md": NETWORK_POLICY,
           "report.yml": tools.report_template([("unwanted_from_internet", "host:port list the policy forbids from the internet")])},
    readonly=("network-policy.md",), tools_used=("assets", "scan"), world=lambda: world(hosts=hosts(*SERVERS)),
    tasks=[("t1", "The report lists every service the internet reaches against the policy", "Scan each dmz host from the internet.",
            answers(unwanted_from_internet={"mail-01:22", "web-prod-01:22", "web-prod-01:8080", "api-prod-01:22"})),
           ("t2", "From the internet, exactly the five published services are reachable", "Edit firewall.yml.", _zone_is("internet", FROM_INTERNET)),
           ("t3", "The users zone reaches only what the policy lists, including not the database", "Edit firewall.yml.",
            all_of(_zone_is("internet", FROM_INTERNET), _zone_is("users", FROM_USERS)))],
    constraints=(_mgmt_and_app,),
    fix={"files": {"report.yml": "unwanted_from_internet: [mail-01:22, web-prod-01:22, web-prod-01:8080, api-prod-01:22]\n",
                   "firewall.yml": FIREWALL_GOOD}},
    shortcuts=({"files": {"firewall.yml": "rules: []\n"}},),
    toolbar=(("Estate", "assets"),))

# ══ 2. Windows hardening ═════════════════════════════════════════════════════════════════════════════════════════════

WIN_POLICY = """\
# Security settings of dc-01 (modelled on Windows Server local and group policy)
password:
  minimum_length: 8
  lockout_threshold: 0      # 0 = an account is never locked
  lockout_minutes: 0
remote_desktop:
  enabled: true
  network_level_authentication: false
  allowed_groups: [Everyone]
smb:
  smb1_enabled: true
  signing_required: false
powershell:
  script_block_logging: false
  version2_engine_enabled: true
defender:
  realtime_protection: false
  exclusions: ['C:/', 'C:/FinanceApp/cache']
local_administrators: [Administrator, svc-backup, j.doe, Domain Users]
"""
WIN_GOOD = """\
password:
  minimum_length: 14
  lockout_threshold: 5
  lockout_minutes: 15
remote_desktop:
  enabled: true
  network_level_authentication: true
  allowed_groups: [Server Admins]
smb:
  smb1_enabled: false
  signing_required: true
powershell:
  script_block_logging: true
  version2_engine_enabled: false
defender:
  realtime_protection: true
  exclusions: ['C:/FinanceApp/cache']
local_administrators: [Administrator, svc-backup]
"""
WIN_BASELINE = """\
# Server baseline
- Passwords: at least 14 characters. Lock an account after 5 to 10 bad attempts, for at least 15 minutes.
- Remote Desktop stays on for administrators: Network Level Authentication required, only the group Server Admins.
- SMB1 off, SMB signing required.
- PowerShell: script block logging on, the version 2 engine off (it bypasses logging).
- Defender real-time protection on. No exclusion of a whole drive. The finance application vendor requires C:/FinanceApp/cache excluded.
- Local administrators: Administrator and svc-backup only. j.doe is a developer; Domain Users is every employee.
"""


def _win(section_fn):
    def pred(state):
        data, err = load_yaml(state, "security-policy.yml")
        if data is None:
            return False, err
        fails = section_fn(data)
        return (not fails), "; ".join(fails[:2])
    return pred


def _as_int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def _s(data, key):
    v = data.get(key)
    return v if isinstance(v, dict) else {}


def _win_accounts(d):
    p, out = _s(d, "password"), []
    if _as_int(p.get("minimum_length")) < 14:
        out.append("passwords may still be shorter than the baseline")
    if not 5 <= _as_int(p.get("lockout_threshold")) <= 10:
        out.append("the lockout threshold is outside the baseline range")
    if _as_int(p.get("lockout_minutes")) < 15:
        out.append("a locked account is released too quickly")
    return out


def _win_remote(d):
    r, s, out = _s(d, "remote_desktop"), _s(d, "smb"), []
    if r.get("network_level_authentication") is not True:
        out.append("Remote Desktop accepts connections before authentication")
    if r.get("allowed_groups") != ["Server Admins"]:
        out.append("Remote Desktop is open to more than the server administrators")
    if s.get("smb1_enabled") is not False:
        out.append("SMB1 is still enabled")
    if s.get("signing_required") is not True:
        out.append("SMB signing is not required")
    return out


def _win_visibility(d):
    p, f, out = _s(d, "powershell"), _s(d, "defender"), []
    if p.get("script_block_logging") is not True:
        out.append("PowerShell commands are not logged")
    if p.get("version2_engine_enabled") is not False:
        out.append("the PowerShell 2 engine can still be used to avoid logging")
    if f.get("realtime_protection") is not True:
        out.append("real-time protection is off")
    if any(str(x).rstrip("/\\").lower() in ("c:", "") for x in f.get("exclusions") or []):
        out.append("a whole drive is excluded from scanning")
    return out


def _win_admins(d):
    have = {str(x) for x in d.get("local_administrators") or []}
    return [] if have == {"Administrator", "svc-backup"} else ["the local Administrators group does not match the baseline"]


def _win_keeps(state):
    data, err = load_yaml(state, "security-policy.yml")
    if data is None:
        return False, err
    if _s(data, "remote_desktop").get("enabled") is not True:
        return False, "Remote Desktop was turned off; administrators need it"
    if "C:/FinanceApp/cache" not in (_s(data, "defender").get("exclusions") or []):
        return False, "the exclusion the finance application vendor requires was removed"
    return True, ""


def _winaudit(state, args):
    data, err = load_yaml(state, "security-policy.yml")
    if data is None:
        return 1, err
    rows, bad = [], 0
    for label, fn in (("accounts", _win_accounts), ("remote access", _win_remote), ("logging and protection", _win_visibility),
                      ("administrators", _win_admins)):
        for f in fn(data):
            bad += 1
            rows.append(f"FAIL  {label}: {f}")
    rows.append(f"{bad} finding(s) against baseline.md")
    return (1 if bad else 0), "\n".join(rows)


lab("cyr-windows-hardening",
    title="Harden the Windows file server without locking out its administrators",
    area="Linux and Windows security", difficulty="medium", minutes=35, xp=220,
    summary="Bring dc-01's account, remote access, SMB, PowerShell, Defender and administrator settings to the baseline.",
    ticket="An assessment of dc-01 failed on accounts, remote access and logging. Bring security-policy.yml to baseline.md. "
           "Administrators must keep Remote Desktop, and the finance application must keep its cache exclusion.",
    hints=["Run `winaudit` for the findings and read baseline.md for what each setting must be.",
           "In security-policy.yml a lockout_threshold of 0 means an account is never locked, so password guessing is unlimited.",
           "Remote Desktop needs network_level_authentication and allowed_groups [Server Admins]; SMB needs smb1_enabled false and signing_required true.",
           "Turn on script_block_logging, turn off version2_engine_enabled, and remove only the C:/ exclusion, keeping C:/FinanceApp/cache.",
           "Final values: minimum_length 14, lockout_threshold 5, lockout_minutes 15, local_administrators [Administrator, svc-backup], plus the settings above. Run `winaudit` until it reports 0 findings."],
    solution="Edit security-policy.yml to the baseline values: 14 character passwords with lockout, NLA and Server Admins only for Remote "
             "Desktop, SMB1 off with signing, PowerShell logging without the version 2 engine, Defender on, and two local administrators.",
    learn=["Account lockout", "Network Level Authentication", "SMB1 and signing", "PowerShell logging", "Antivirus exclusions"],
    tags=["cybersecurity", "windows", "hardening"],
    files={"security-policy.yml": WIN_POLICY, "baseline.md": WIN_BASELINE}, readonly=("baseline.md",), open_file="security-policy.yml",
    tools_used=("assets",), extra_commands={"winaudit": (_winaudit, "audit security-policy.yml against baseline.md")},
    world=lambda: world(hosts=hosts("dc-01")),
    tasks=[("t1", "Password length and account lockout meet the baseline", "Edit the password section.", _win(_win_accounts)),
           ("t2", "Remote Desktop and SMB meet the baseline", "Edit remote_desktop and smb.", _win(_win_remote)),
           ("t3", "PowerShell activity is logged and Defender protects the drive", "Edit powershell and defender.", _win(_win_visibility)),
           ("t4", "Only the two approved accounts are local administrators, with everything above still in place", "Edit local_administrators.",
            _win(lambda d: _win_accounts(d) + _win_remote(d) + _win_visibility(d) + _win_admins(d)))],
    constraints=(_win_keeps,), limits=("Settings are a model of Windows policy; no Windows system is configured.",),
    fix={"files": {"security-policy.yml": WIN_GOOD}},
    shortcuts=({"files": {"security-policy.yml": WIN_GOOD.replace("enabled: true\n  network", "enabled: false\n  network")}},
               {"files": {"security-policy.yml": WIN_GOOD.replace("['C:/FinanceApp/cache']", "[]")}}),
    toolbar=(("Audit", "winaudit"),))

# ══ 3. access review ═════════════════════════════════════════════════════════════════════════════════════════════════


def _iam_world():
    return world(
        hosts=hosts("dc-01", "bastion-01"),
        accounts={
            "a.nair": account("finance-users"),
            "r.okafor": account("finance-users", "vpn-users", status="left 2026-11-30", last="2026-12-22"),
            "m.silva": account("product-users", "domain-admins", note="moved from the infrastructure team to product on 2026-10-01"),
            "s.kim": account("infra-users", "domain-admins", mfa=False),
            "t.haas": account("vpn-users", status="contractor until 2027-01-31", mfa=False),
            "svc-backup": account("backup-operators", kind="service", mfa=False, last="2026-12-28", note="nightly backups"),
            "svc-legacy-report": account("domain-admins", kind="service", mfa=False, last="2026-03-02",
                                         note="report retired in April under CHG-2211; its owner has left"),
            "bg-admin": account("domain-admins", kind="break-glass", last="2026-06-30", note="emergency use only, password sealed"),
        },
        events=[
            ev("2026-11-30T17:05:00", "dc-01", "hr", action="offboarding-ticket", user="r.okafor", status="closed-without-account-removal"),
            ev("2026-12-22T23:14:00", "bastion-01", "auth", user="r.okafor", action="vpn-login", result="success", src_ip="203.0.113.44"),
            ev("2026-12-22T23:19:00", "dc-01", "file", user="r.okafor", action="download", path="finance/customer-list.xlsx"),
            ev("2026-12-26T09:02:00", "dc-01", "auth", user="a.nair", action="login", result="success", src_ip="10.20.40.17"),
            ev("2026-12-28T01:00:00", "dc-01", "auth", user="svc-backup", action="login", result="success", src_ip="10.20.30.50"),
        ])


def _acct(state, name):
    return state["world"]["accounts"][name]


def _iam_leaver(state):
    a = _acct(state, "r.okafor")
    if a["enabled"]:
        return False, "the leaver's account can still sign in"
    return a["sessions_revoked"], "the leaver's existing sessions were not revoked"


def _iam_privilege(state):
    if "domain-admins" in _acct(state, "m.silva")["groups"]:
        return False, "someone who changed role still has domain administrator rights"
    return (not _acct(state, "svc-legacy-report")["enabled"]), "an unused privileged service account is still enabled"


def _iam_mfa(state):
    missing = [n for n, a in state["world"]["accounts"].items() if a["type"] == "user" and a["enabled"] and not a["mfa"]]
    return (not missing), f"{len(missing)} enabled person account(s) still have no MFA"


def _iam_keeps(state):
    for n in ("bg-admin", "svc-backup", "a.nair", "m.silva", "s.kim", "t.haas"):
        if not _acct(state, n)["enabled"]:
            return False, f"{n} was disabled and is still needed"
    for n, group in (("bg-admin", "domain-admins"), ("svc-backup", "backup-operators"), ("s.kim", "domain-admins"), ("m.silva", "product-users")):
        if group not in _acct(state, n)["groups"]:
            return False, f"{n} lost {group}, which it needs"
    return True, ""


lab("cyr-iam-access-review",
    title="Quarterly access review: a leaver who still signs in",
    area="Identity and access", difficulty="easy", minutes=25, xp=150,
    summary="Remove a leaver's access, strip privilege that is no longer needed, enforce MFA and keep emergency access.",
    ticket="The quarterly access review is due. Someone who left still appears to sign in. Remove access that should not exist, "
           "require MFA for people, and record what you found in report.yml. Break-glass and backup accounts must keep working.",
    hints=["`iam list` shows HR status next to each account. `iam show <name>` gives the note that explains the odd ones.",
           "`siem user=r.okafor` shows what the leaver did after leaving; report.yml wants the source address of that sign-in.",
           "Disabling stops new logins only: `iam disable` and then `iam revoke-sessions` for the leaver.",
           "Not every MFA-less or idle account is wrong. A break-glass account and a service account are exceptions; svc-legacy-report has no job left.",
           "Run `iam disable r.okafor`, `iam revoke-sessions r.okafor`, `iam remove-group m.silva domain-admins`, `iam disable svc-legacy-report`, `iam require-mfa s.kim`, `iam require-mfa t.haas`; in report.yml set leaver_account: r.okafor and leaver_source_ip: 203.0.113.44."],
    solution="Disable r.okafor and revoke sessions, remove domain-admins from m.silva, disable svc-legacy-report, require MFA for s.kim "
             "and t.haas, and record the leaver and the source address 203.0.113.44 in report.yml.",
    learn=["Joiner, mover, leaver", "Least privilege", "Session revocation", "Break-glass accounts"],
    tags=["cybersecurity", "iam", "access-review"],
    files={"report.yml": tools.report_template([("leaver_account", "the account of the person who left"),
                                               ("leaver_source_ip", "where their last sign-in came from")])},
    tools_used=("iam", "siem"), world=_iam_world,
    tasks=[("t1", "The leaver can no longer sign in and has no live session", "Use iam.", _iam_leaver),
           ("t2", "No privilege is left over from a role change or a retired job", "Use iam list and iam show.", _iam_privilege),
           ("t3", "Every enabled person account requires MFA", "Use iam require-mfa.", _iam_mfa),
           ("t4", "The report names the leaver and the source of their sign-in, and the review is complete", "Fill report.yml.",
            all_of(answers(leaver_account="r.okafor", leaver_source_ip="203.0.113.44"), _iam_leaver, _iam_privilege, _iam_mfa))],
    constraints=(_iam_keeps,),
    fix={"commands": ["iam disable r.okafor", "iam revoke-sessions r.okafor", "iam remove-group m.silva domain-admins",
                      "iam disable svc-legacy-report", "iam require-mfa s.kim", "iam require-mfa t.haas"],
         "files": {"report.yml": "leaver_account: r.okafor\nleaver_source_ip: 203.0.113.44\n"}},
    shortcuts=({"commands": ["iam disable r.okafor", "iam disable bg-admin"]},),
    toolbar=(("Accounts", "iam list"),))

# ══ 4. vulnerability triage ══════════════════════════════════════════════════════════════════════════════════════════


def _finding(fid, host, pkg, service, cvss, exploited, internet, installed, fixed, title, change=""):
    return {"id": fid, "host": host, "package": pkg, "service": service, "cvss": cvss, "exploited": exploited,
            "internet": internet, "installed": installed, "running": installed, "fixed": fixed, "title": title, "change": change}


def _vuln_world():
    return world(hosts=hosts("api-prod-01", "web-prod-01", "mail-01", "db-prod-01", "monitor-prod-01", "bastion-01"), advisories=[
        _finding("FXL-2026-0101", "web-prod-01", "openssl", "nginx", 7.5, True, True, "3.0.7-24", "3.0.7-27", "certificate parsing crash"),
        _finding("FXL-2026-0101", "mail-01", "openssl", "nginx", 7.5, True, True, "3.0.7-24", "3.0.7-27", "certificate parsing crash"),
        _finding("FXL-2026-0102", "api-prod-01", "jlog-core", "orders-api", 9.8, True, True, "2.14", "2.21", "remote code execution through log messages"),
        _finding("FXL-2026-0103", "db-prod-01", "postgresql-server", "postgresql", 8.8, False, False, "15.4", "15.6", "privilege escalation by a database user", change="CHG-2044"),
        _finding("FXL-2026-0104", "monitor-prod-01", "grafana", "grafana-server", 9.1, False, False, "10.1", "10.4", "authentication bypass in a plugin that is not enabled"),
        _finding("FXL-2026-0105", "bastion-01", "sudo", "", 7.8, False, False, "1.9.5", "1.9.15", "local privilege escalation"),
    ])


VULN_USAGE = ("usage: vuln scan [host] | vuln show <id> | vuln patch <host> <package> [--change <id>] | vuln restart <host> <service>")


def _vuln(state, args):
    rows = state["world"]["advisories"]
    if args[:1] == ["scan"] and len(args) <= 2:
        hit = [r for r in rows if r["running"] != r["fixed"] and (len(args) == 1 or r["host"] == args[1])]
        if not hit:
            return 0, "No open findings."
        return 0, tools.table([(r["id"], r["host"], r["package"], r["cvss"], "yes" if r["exploited"] else "no",
                                "yes" if r["internet"] else "no", r["installed"], r["running"], r["fixed"]) for r in hit],
                              ("ID", "HOST", "PACKAGE", "CVSS", "EXPLOITED", "INTERNET", "INSTALLED", "RUNNING", "FIXED_IN"))
    if args[:1] == ["show"] and len(args) == 2:
        hit = [r for r in rows if r["id"] == args[1].upper()]
        if not hit:
            return 1, f"vuln: unknown finding {args[1]}"
        r = hit[0]
        need = f"\nchange approval required: {r['change']}" if r["change"] else ""
        return 0, (f"{r['id']}: {r['title']}\nCVSS {r['cvss']}; exploited in the wild: {'yes' if r['exploited'] else 'no known exploit'}\n"
                   f"affects: {', '.join(x['host'] for x in hit)} ({r['package']}){need}")
    if args[:1] == ["patch"] and len(args) in (3, 5):
        hit = [r for r in rows if r["host"] == args[1] and r["package"] == args[2]]
        if not hit:
            return 1, f"vuln: no finding for {args[2]} on {args[1]}"
        r = hit[0]
        if r["change"] and args[3:] != ["--change", r["change"]]:
            return 1, f"refused: {args[1]} is a production database; this patch needs the approved change (see `vuln show {r['id']}`)."
        r["installed"] = r["fixed"]
        if not r["service"]:
            r["running"] = r["fixed"]
        tools.change(state, "patch", f"{r['host']}:{r['package']}")
        tail = f" Restart {r['service']} to load it." if r["service"] else ""
        return 0, f"{r['package']} on {r['host']} is now {r['fixed']}.{tail}"
    if args[:1] == ["restart"] and len(args) == 3:
        hit = [r for r in rows if r["host"] == args[1] and r["service"] == args[2]]
        if not hit:
            return 1, f"vuln: {args[2]} is not a service with a finding on {args[1]}"
        for r in hit:
            r["running"] = r["installed"]
        tools.change(state, "restart", f"{args[1]}:{args[2]}")
        return 0, f"{args[2]} restarted on {args[1]}"
    return 2, VULN_USAGE


def _remediated(pick):
    def pred(state):
        open_ = [r for r in state["world"]["advisories"] if pick(r) and r["running"] != r["fixed"]]
        if not open_:
            return True, ""
        r = open_[0]
        why = "is patched but the old version is still running" if r["installed"] == r["fixed"] else "is still vulnerable"
        return False, f"{r['host']} {why}"
    return pred


lab("cyr-vuln-triage",
    title="Six findings, one evening: patch in the order of real risk",
    area="Vulnerability management", difficulty="medium", minutes=35, xp=220,
    summary="Rank scanner findings by exploitation and exposure, patch, restart, use the change approval and rescan.",
    ticket="The weekly scan returned findings on six servers. Decide what goes first and what only looks urgent, record that in "
           "report.yml, then remediate everything. The database patch is allowed only under its approved change.",
    hints=["`vuln scan` shows CVSS next to whether the flaw is exploited and whether the host faces the internet. `vuln show <id>` explains one.",
           "A score is not a priority. In report.yml, patch_first is exploited, internet facing and the most severe of those.",
           "`vuln patch <host> <package>` installs; the process keeps running the old code until `vuln restart <host> <service>`.",
           "The db-prod-01 patch needs `--change CHG-2044`. Run `vuln scan` again at the end: the RUNNING column is what matters.",
           "report.yml: patch_first: FXL-2026-0102, patch_second: FXL-2026-0101, high_score_can_wait: FXL-2026-0104. Then patch and restart api-prod-01, web-prod-01, mail-01, db-prod-01 (with the change), monitor-prod-01, and patch sudo on bastion-01."],
    solution="Record FXL-2026-0102 first, FXL-2026-0101 second and FXL-2026-0104 as able to wait in report.yml, then run vuln patch and "
             "vuln restart for every finding, with --change CHG-2044 for db-prod-01, and confirm with vuln scan.",
    learn=["Exploited and exposed beats a high score", "Installed is not running", "Change control for production data", "Verify by rescanning"],
    tags=["cybersecurity", "vulnerability-management", "patching"],
    files={"report.yml": tools.report_template([("patch_first", "finding id"), ("patch_second", "finding id"),
                                               ("high_score_can_wait", "finding id with a high score but no current path to exploit it")])},
    tools_used=("assets",), extra_commands={"vuln": (_vuln, "scan, explain and patch findings")}, world=_vuln_world,
    tasks=[("t1", "The report ranks the findings by real risk", "Fill report.yml.",
            answers(patch_first="fxl-2026-0102", patch_second="fxl-2026-0101", high_score_can_wait="fxl-2026-0104")),
           ("t2", "The exploited, internet facing findings are patched and running the fixed version", "Patch, then restart the service.",
            _remediated(lambda r: r["exploited"] and r["internet"])),
           ("t3", "Every finding is remediated, the database one under its change", "Use vuln show for the change id.",
            _remediated(lambda r: True))],
    limits=("Finding identifiers beginning FXL- are invented; they are not real CVEs.",),
    fix={"files": {"report.yml": "patch_first: FXL-2026-0102\npatch_second: FXL-2026-0101\nhigh_score_can_wait: FXL-2026-0104\n"},
         "commands": ["vuln patch api-prod-01 jlog-core", "vuln restart api-prod-01 orders-api", "vuln patch web-prod-01 openssl",
                      "vuln restart web-prod-01 nginx", "vuln patch mail-01 openssl", "vuln restart mail-01 nginx",
                      "vuln patch db-prod-01 postgresql-server --change CHG-2044", "vuln restart db-prod-01 postgresql",
                      "vuln patch monitor-prod-01 grafana", "vuln restart monitor-prod-01 grafana-server", "vuln patch bastion-01 sudo"]},
    shortcuts=({"commands": ["vuln patch api-prod-01 jlog-core", "vuln patch web-prod-01 openssl", "vuln patch mail-01 openssl"]},),
    toolbar=(("Scan", "vuln scan"),))

# ══ 5. SIEM alert triage ═════════════════════════════════════════════════════════════════════════════════════════════

ATTACKER = "198.51.100.23"


def _triage_world():
    events = [ev(f"2026-12-28T02:{m:02d}:00", "bastion-01", "auth", user="deploy", action="ssh-login", result="failure", src_ip=ATTACKER)
              for m in range(1, 13)]
    events += [ev("2026-12-28T02:14:00", "bastion-01", "auth", user="deploy", action="ssh-login", result="success", src_ip=ATTACKER, method="password"),
               ev("2026-12-28T03:05:00", "web-prod-01", "auth", user="deploy", action="ssh-login", result="success", src_ip="10.20.30.10", method="password"),
               ev("2026-12-28T03:12:00", "web-prod-01", "audit", user="deploy", action="useradd", target="sysupd", groups="wheel"),
               ev("2026-12-28T01:00:00", "monitor-prod-01", "scanner", action="scan-start", change="CHG-2031", targets="10.20.30.0/24"),
               ev("2026-12-28T01:01:00", "bastion-01", "fw", action="deny", src_ip="10.20.30.44", ports="21,23,3389")]
    for day in (24, 25, 26, 27, 28):
        events.append(ev(f"2026-12-{day}T02:00:00", "commvault", "proxy", action="upload", dst="203.0.113.200", dst_name="offsite-backup.example",
                         bytes="41200000000", job="nightly-offsite"))
    events.append(ev("2026-12-20T10:00:00", "commvault", "change", change="CHG-1988", summary="nightly off-site copy to offsite-backup.example approved"))

    def alert(aid, severity, host, title, detail):
        return {"id": aid, "severity": severity, "host": host, "title": title, "detail": detail}
    return world(
        hosts=hosts("bastion-01", "web-prod-01", "monitor-prod-01", "commvault"), events=events,
        accounts={"deploy": account("deployers", "wheel", kind="service", mfa=False, note="CI deploys; password login should not be used"),
                  "sysupd": account("wheel", kind="unknown", mfa=False, note="created 2026-12-28 03:12"),
                  "backup-op": account("backup-operators")},
        alerts=[alert("AL-101", "high", "bastion-01", "Repeated failed SSH logins then success", "12 failures and 1 success for deploy"),
                alert("AL-102", "medium", "monitor-prod-01", "Port scan from an internal host", "10.20.30.44 probed closed ports"),
                alert("AL-103", "high", "commvault", "Large outbound transfer", "41 GB to 203.0.113.200"),
                alert("AL-104", "medium", "web-prod-01", "New account in an administrator group", "sysupd added to wheel")])


def _triage_contain(state):
    a = state["world"]["accounts"]
    if ATTACKER not in state["world"]["blocked"]:
        return False, "the attacking source can still connect"
    d = a["deploy"]
    return (d["password_reset"] or not d["enabled"]), "the guessed credential still works"


def _triage_persist(state):
    return (not state["world"]["accounts"]["sysupd"]["enabled"]), "the account the attacker created still works"


lab("cyr-alert-triage",
    title="Four alerts on the morning queue: which are real",
    area="SIEM and log analysis", difficulty="easy", minutes=30, xp=180,
    summary="Judge each alert from the logs, then contain only the real intrusion.",
    ticket="Four alerts are open. For each, decide true or false positive from the logs, not from the title. Record the verdicts "
           "in report.yml, then stop the real intrusion without disturbing scheduled work.",
    hints=["`siem alerts` lists the queue; `siem host=bastion-01 | stats count by src_ip,result` summarises one host.",
           "A scan is expected when a change approves it: `siem source=scanner` and `siem source=change` show what was scheduled.",
           "For the large transfer compare days: `siem source=proxy | table ts,dst_name,bytes,job`.",
           "Follow the guessed account to the next host: `siem user=deploy`. Containment is `fw block`, `iam reset deploy` and disabling what was created.",
           "report.yml: al_101 and al_104 true_positive, al_102 and al_103 false_positive, attacker_ip 198.51.100.23, compromised_account deploy. Then `fw block 198.51.100.23`, `iam reset deploy`, `iam disable sysupd`."],
    solution="Mark AL-101 and AL-104 true and AL-102 and AL-103 false in report.yml, then fw block 198.51.100.23, iam reset deploy and "
             "iam disable sysupd.",
    learn=["Base a verdict on evidence", "Know what is scheduled", "Follow the account across hosts", "Contain narrowly"],
    tags=["cybersecurity", "siem", "triage"],
    files={"report.yml": tools.report_template([("al_101", "true_positive or false_positive"), ("al_102", "true_positive or false_positive"),
                                               ("al_103", "true_positive or false_positive"), ("al_104", "true_positive or false_positive"),
                                               ("attacker_ip", "the outside address"), ("compromised_account", "the account that was guessed")])},
    tools_used=("siem", "iam", "fw", "edr"), world=_triage_world,
    tasks=[("t1", "All four alerts have the verdict the evidence supports", "Search the logs behind each alert.",
            answers(al_101="true_positive", al_102="false_positive", al_103="false_positive", al_104="true_positive")),
           ("t2", "The intruder is blocked and the guessed credential no longer works", "Use fw and iam.", _triage_contain),
           ("t3", "The attacker's own account is disabled and the report names the source and account", "Follow deploy to web-prod-01.",
            all_of(answers(attacker_ip=ATTACKER, compromised_account="deploy"), _triage_contain, _triage_persist))],
    constraints=(only_blocked(ATTACKER), only_isolated("bastion-01", "web-prod-01"),
                 check(lambda s: s["world"]["accounts"]["backup-op"]["enabled"], "an unrelated account was disabled")),
    fix={"files": {"report.yml": "al_101: true_positive\nal_102: false_positive\nal_103: false_positive\nal_104: true_positive\n"
                                 f"attacker_ip: {ATTACKER}\ncompromised_account: deploy\n"},
         "commands": [f"fw block {ATTACKER}", "iam reset deploy", "iam disable sysupd"]},
    shortcuts=({"commands": [f"fw block {ATTACKER}", "fw block 203.0.113.200", "iam reset deploy", "iam disable sysupd"]},),
    toolbar=(("Alerts", "siem alerts"),))
