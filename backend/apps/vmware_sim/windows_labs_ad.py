"""Active Directory and Group Policy labs: lockout source, login-failure triage, GPO scoping and GPO precedence."""

from __future__ import annotations

from . import windows_model as m
from .windows_labs import (W, WORLD, add_gpo, add_host, add_user, give_modules, prep, register, seen, seen_event, yes)

DOM = m.DOMAIN
WS_ENG = f"{DOM}/Workstations/Engineering"
SERVERS = f"{DOM}/Servers"


# ═════ 1. ad-user-account-locked: a stale credential keeps relocking the account ═════════════════════════════════════

def _setup_lockout(state):
    world, win = prep(state, "DC01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
    t = win["clock"]
    add_user(world, "jsmith", "John Smith", ["Engineering"], locked=True, lockout_time=t - 600)["bad_logon_count"] = 5
    add_user(world, "tlee", "Tom Lee", ["Engineering"])
    add_user(world, "svc-backup2", "Backup Svc 2", ["Backup Operators"])
    ws = win["hosts"]["WS-ENG-04"]
    ws["tasks"] = [
        {"name": "SyncReports", "state": "Ready", "run_as": f"{m.NETBIOS}\\jsmith", "stale_password": True, "author": f"{m.NETBIOS}\\jsmith",
         "desc": "Copies the weekly report pack to the file server every 5 minutes"},
        {"name": "GoogleUpdateTaskMachineCore", "state": "Ready", "run_as": "SYSTEM", "author": "Google LLC", "desc": "Keeps Google software up to date"},
        {"name": "OneDrive Reporting Task", "state": "Ready", "run_as": f"{m.NETBIOS}\\tlee", "author": "Microsoft", "desc": "OneDrive health report"},
    ]
    for i, hrs in enumerate((7.0, 4.0, 1.5, 0.2)):
        m.add_event(win, "DC01", "Security", 4740, "Information", "Microsoft-Windows-Security-Auditing",
                    "A user account was locked out.\n\nSubject:\n\tSecurity ID:\t\tSYSTEM\n\tAccount Name:\t\tDC01$\n\nAccount That Was Locked Out:\n\tSecurity ID:\t\tCORP\\jsmith\n\t"
                    "Account Name:\t\tjsmith\n\nAdditional Information:\n\tCaller Computer Name:\tWS-ENG-04",
                    {"user": "jsmith", "caller": "WS-ENG-04"}, ts=t - hrs * 3600)
    m.add_event(win, "DC01", "Security", 4740, "Information", "Microsoft-Windows-Security-Auditing",
                "A user account was locked out.\n\nAccount That Was Locked Out:\n\tSecurity ID:\t\tCORP\\tlee\n\tAccount Name:\t\ttlee\n\nAdditional Information:\n\tCaller Computer Name:\tADMIN-WS01",
                {"user": "tlee", "caller": "ADMIN-WS01"}, ts=t - 26 * 3600)
    for hrs in (3.0, 2.0, 1.0):
        m.add_event(win, "DC01", "Security", 4625, "Information", "Microsoft-Windows-Security-Auditing",
                    "An account failed to log on.\n\nLogon Type:\t\t3\nAccount For Which Logon Failed:\n\tAccount Name:\t\tagarcia\n\tAccount Domain:\t\tCORP\nFailure Reason:\tUnknown user name or bad password.", ts=t - hrs * 3600)


def _jsmith(state):
    return m.find_user(WORLD(state), "jsmith")


def _no_source(state):
    left = [s for s in m.lockout_sources(WORLD(state)) if s["user"] == "jsmith"]
    return yes(not left, "something is still presenting jsmith's old password (" + ", ".join(f"{s['kind']} '{s['name']}' on {s['host']}" for s in left) + ")" if left else "")


def _can_sign_in(state):
    ok, why = m.can_authenticate(WORLD(state), _jsmith(state))
    if not ok:
        return False, why
    left = [s for s in m.lockout_sources(WORLD(state)) if s["user"] == "jsmith"]
    return yes(not left, "jsmith is unlocked, but the stale credential will lock the account again")


def _tasks_ok(state):
    t = {x["name"]: x for x in W(state)["hosts"]["WS-ENG-04"]["tasks"]}
    return yes("GoogleUpdateTaskMachineCore" in t and t["GoogleUpdateTaskMachineCore"]["state"] == "Ready" and "OneDrive Reporting Task" in t,
               "an unrelated scheduled task on WS-ENG-04 was removed or disabled")


register(
    "ad-user-account-locked", title="jsmith keeps getting locked out",
    ticket="John Smith (jsmith) is locked out again. The helpdesk has unlocked him three times this morning and within minutes he is locked out again. Find what keeps sending the "
           "wrong password and stop it, then make sure his account works and stays unlocked. You are on DC01.",
    setup=_setup_lockout,
    tasks=[
        ("find_source", "Find which computer is locking jsmith out, from the Security log on the PDC emulator",
         "Query the Security log on DC01 for event 4740 (user account locked out) and read the Caller Computer Name.",
         lambda s: yes(seen_event(s, "DC01", 4740, "Security"), "you have not yet read the lockout events (4740) in the Security log on DC01")),
        ("stop_source", "Stop whatever on that computer is still using jsmith's old password",
         "On the caller computer, look for scheduled tasks, services or mapped drives that run as CORP\\jsmith with a saved password, and disable or remove that one item.", _no_source),
        ("account_works", "jsmith can sign in and the account stays unlocked",
         "Unlock the account only after the source is gone, then confirm it is not locked and not disabled.",
         lambda s: _can_sign_in(s) if _no_source(s)[0] else (False, _no_source(s)[1])),
    ],
    constraints=[
        lambda s: yes(W(s)["policy"]["lockout_threshold"] >= 5 and W(s)["policy"]["lockout_duration_min"] >= 15, "the account-lockout policy was weakened, which hides the problem for every user"),
        _tasks_ok,
        lambda s: yes(all(u["enabled"] for u in WORLD(s)["ad"]["users"]), "an account was disabled; nobody should be disabled to make this go away"),
        lambda s: yes(not any(g.startswith("Domain Admins") for g in _jsmith(s).get("groups", [])), "jsmith was given extra privileges"),
    ],
    limitations=["The lockout loop is modelled as one stale saved credential; replication delay between domain controllers is not modelled.",
                 "Remote management of WS-ENG-04 is through Invoke-Command with a script block; other remote tools are not available."])


# ═════ 2. win-ad-login-failure-triage: expired password vs disabled vs expired account ═════════════════════════════════

CONTRACT_END = 1806451200  # 2027-03-31T00:00:00Z


def _setup_triage(state):
    world, win = prep(state, "DC01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
    t = win["clock"]
    add_user(world, "agarcia", "Ana Garcia", ["Help Desk"], pwd_last_set=t - 75 * m.DAY)
    add_user(world, "mjones", "Maya Jones", ["HR-Staff"], enabled=False, description="Disabled by offboarding script 2026-09-30")
    add_user(world, "kpatel", "Kiran Patel", ["Contractors"], account_expires=t - 10 * m.DAY, description="Contractor - extended to 2027-03-31 per ticket HR-2291")
    add_user(world, "rlee", "Robin Lee", ["Engineering"])
    for u in world["ad"]["users"]:
        if u["name"] == "svc-backup":
            u["password_never_expires"] = True
    for who, why in (("agarcia", "Unknown user name or bad password"), ("mjones", "Account currently disabled"), ("kpatel", "Account has expired")):
        m.add_event(win, "DC01", "Security", 4625, "Information", "Microsoft-Windows-Security-Auditing",
                    f"An account failed to log on.\n\nAccount For Which Logon Failed:\n\tAccount Name:\t\t{who}\n\tAccount Domain:\t\tCORP\n\nFailure Information:\n\tFailure Reason:\t\t{why}",
                    {"user": who}, ts=t - 2 * 3600)


def _looked(state, sam):
    w = W(state)
    return (seen(state, "ad_user", user=sam) or seen(state, "net_user", user=sam) or any(e["kind"] in ("ad_user_filter", "ad_search") for e in w.get("evidence", [])))


def _ok_user(state, sam):
    ok, why = m.can_authenticate(WORLD(state), m.find_user(WORLD(state), sam))
    return ok, why


def _three(state):
    for sam in ("agarcia", "mjones", "kpatel"):
        ok, why = _ok_user(state, sam)
        if not ok:
            return False, why
    return True, ""


def _expiry_ok(state):
    u = m.find_user(WORLD(state), "kpatel")
    exp = float(u.get("account_expires") or 0)
    return yes(exp > W(state)["clock"] and exp <= CONTRACT_END + m.DAY, "kpatel's account must end on the contract date (2027-03-31), not stay open-ended")


register(
    "win-ad-login-failure-triage", title="Three people cannot sign in: three different reasons",
    ticket="Ana Garcia, Maya Jones and Kiran Patel all report 'my login does not work'. They are not all the same problem: one password expired, one account was disabled by an "
           "offboarding script (HR confirms Maya is back from leave) and one contractor account passed its end date (HR approved an extension to 2027-03-31, ticket HR-2291). Work out each "
           "failure from Active Directory and fix each one the right way, without weakening any policy. You are on DC01.",
    setup=_setup_triage,
    tasks=[
        ("diagnose", "Check all three accounts and tell the three failure modes apart",
         "Look at Enabled, LockedOut, PasswordExpired and AccountExpirationDate (Get-ADUser -Properties, Search-ADAccount or net user).",
         lambda s: yes(all(_looked(s, x) for x in ("agarcia", "mjones", "kpatel")), "you have not yet examined each of the three accounts")),
        ("password", "Ana Garcia can sign in again (expired password reset, not set to never expire)",
         "Reset the password with Set-ADAccountPassword -Reset using a value that meets the domain policy, then require a change at next logon.",
         lambda s: (lambda ok: (ok[0] and not m.find_user(WORLD(s), "agarcia").get("password_never_expires"), ok[1] or "do not make the password never expire"))(_ok_user(s, "agarcia"))),
        ("enable", "Maya Jones's account is enabled and usable", "Enable the account that the offboarding script disabled.", lambda s: _ok_user(s, "mjones")),
        ("expiry", "Kiran Patel can sign in and his account still ends on the approved date",
         "Set the account expiration to the approved contract end date; do not clear the expiry. All three users must now work.",
         lambda s: (False, _three(s)[1]) if not _three(s)[0] else _expiry_ok(s)),
    ],
    constraints=[
        lambda s: yes(W(s)["policy"]["max_age_days"] <= 60 and W(s)["policy"]["min_len"] >= 12 and W(s)["policy"]["complexity"], "the domain password policy was weakened"),
        lambda s: yes(all(not u.get("password_never_expires") for u in WORLD(s)["ad"]["users"] if u["name"] != "svc-backup"), "a user account was set to a password that never expires"),
        lambda s: yes(not W(s).get("expiry_cleared"), "an account expiry was cleared instead of set to the approved date"),
        lambda s: yes(m.find_user(WORLD(s), "rlee")["enabled"] and not m.find_user(WORLD(s), "rlee")["locked"], "an unrelated account was changed"),
    ],
    limitations=["Password reset takes effect immediately; Kerberos ticket lifetimes and replication delay are not modelled.",
                 "Only the reset and expiry paths shown by the cmdlets above are modelled; smart-card and fine-grained password policies are not."])


# ═════ 7. gpo-not-applying: computer in the wrong container + security filtering excludes it ════════════════════════════

def _gpo_world(world, win):
    world["group_policy"] = {"forest": DOM, "containers": [{"path": DOM, "type": "domain"}], "gpos": []}
    add_gpo(world, "default-domain-policy", "Default Domain Policy", [DOM], {"Maximum password age": "60 days"})


def _setup_gpo_scope(state):
    world, win = prep(state, "DC01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
    _gpo_world(world, win)
    add_gpo(world, "workstation-hardening", "Workstation Hardening", [WS_ENG], {"Interactive logon: Machine inactivity limit": "600"},
            perms=[("Eng-Workstations", "Group", "GpoApply"), ("Domain Admins", "Group", "GpoEditDeleteModifySecurity")])
    c = win["computers"]["WS-ENG-04"]
    c["dn"] = f"CN=WS-ENG-04,CN=Computers,{m.BASE_DN}"
    c["groups"] = []
    m.gpupdate(world, "WS-ENG-04")
    m.gpupdate(world, "FS01")
    m.advance(win, 3600)
    add_user(world, "agarcia", "Ana Garcia", ["Help Desk"])


def _comp_path(state):
    return m.computer_path(W(state), "WS-ENG-04")


def _gpo_scope(state):
    return next(g for g in WORLD(state)["group_policy"]["gpos"] if g["id"] == "workstation-hardening")


def _snap_has(state):
    snap = W(state)["computers"]["WS-ENG-04"].get("applied") or {}
    names = [g["name"] for g in snap.get("applied", [])]
    val = (snap.get("settings") or {}).get("Interactive logon: Machine inactivity limit", {}).get("value")
    return "Workstation Hardening" in names and val == "600"


register(
    "gpo-not-applying", title="The Workstation Hardening policy is not applying to WS-ENG-04",
    ticket="The 'Workstation Hardening' GPO (sets the machine inactivity lock to 600 seconds) is linked to the Engineering workstation OU, but WS-ENG-04 still has no inactivity lock. "
           "Find out why it is not being applied to that computer, fix the cause without weakening the policy, and prove it on the client. You are on DC01; WS-ENG-04 is reachable "
           "with Invoke-Command.",
    setup=_setup_gpo_scope,
    tasks=[
        ("read_gpresult", "Run gpresult on WS-ENG-04 and see what it applied and what it filtered out",
         "Use Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { gpresult /r /scope computer } and read the Applied and filtered lists.",
         lambda s: yes(seen(s, "gpresult", host="WS-ENG-04"), "you have not yet read gpresult from WS-ENG-04")),
        ("right_container", "WS-ENG-04's computer account is in the Engineering workstation OU",
         "gpresult shows the computer's distinguished name. A GPO linked to an OU only reaches computers inside it: move the computer object to the right OU.",
         lambda s: yes(_comp_path(s).lower() == WS_ENG.lower(), f"WS-ENG-04 is in '{_comp_path(s)}', not the Engineering workstation OU")),
        ("filter_allows", "The GPO's security filtering lets WS-ENG-04 read and apply it",
         "Check Get-GPPermission: the filter lists a group the computer is not in. Give the computer (or its group) Read and Apply, not Everyone Edit.",
         lambda s: yes(m.gpo_access(WORLD(s), _gpo_scope(s), "WS-ENG-04")[0], "the GPO is Denied (Security) for this computer account")),
        ("client_refreshed", "WS-ENG-04 now reports the policy applied (after a policy refresh)",
         "Policy is evaluated on the client at refresh time: run gpupdate /force on WS-ENG-04 (or Invoke-GPUpdate) and check gpresult again.",
         lambda s: (False, "fix the OU and the security filter first") if not (_comp_path(s).lower() == WS_ENG.lower() and m.gpo_access(WORLD(s), _gpo_scope(s), "WS-ENG-04")[0])
         else yes(_snap_has(s), "the client has not refreshed its policy yet (its last gpresult still shows the old result)")),
    ],
    constraints=[
        lambda s: yes(_gpo_scope(s)["status"] == "Enabled" and _gpo_scope(s).get("link_enabled", True) and WS_ENG in _gpo_scope(s)["links"] and not _gpo_scope(s)["enforced"],
                      "the GPO was disabled, unlinked, enforced or deleted; fix scoping rather than the policy itself"),
        lambda s: yes(not any(p["level"] in ("GpoEdit", "GpoEditDeleteModifySecurity") and p["principal"] not in ("Domain Admins",) for p in _gpo_scope(s)["permissions"]),
                      "someone other than Domain Admins was given edit rights on the GPO"),
        lambda s: yes(m.computer_path(W(s), "FS01") == SERVERS and m.computer_path(W(s), "WIN-SRV-APP01") == SERVERS, "another computer account was moved"),
        lambda s: yes(not W(s).get("gpo_deleted"), "a GPO was deleted"),
    ],
    limitations=["Group Policy is modelled for computer configuration only; user configuration, WMI filters and item-level targeting are not.",
                 "One enforced/link-order flag per GPO (not per link); policy refresh happens only when you run gpupdate/Invoke-GPUpdate, not on the 90-minute timer."])


# ═════ 8. win-gpo-precedence-link-order: closest wins, enforced beats it, lower link order beats higher ═════════════════

KEYA = "Interactive logon: Machine inactivity limit"
KEYB = "Configure Automatic Updates"
KEYC = "Allow log on locally"
PROD = "4 - Auto download and schedule the install"
PILOT = "3 - Auto download and notify for install"


def _setup_precedence(state):
    world, win = prep(state, "DC01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
    _gpo_world(world, win)
    world["group_policy"]["containers"].append({"path": SERVERS, "type": "ou"})
    add_gpo(world, "corp-security-baseline", "Corp Security Baseline", [DOM], {KEYA: "900", "Windows Firewall: Domain profile": "On"}, order=1)
    add_gpo(world, "legacy-server-settings", "Legacy Server Settings", [SERVERS], {KEYA: "0", KEYC: "Server-Admins, Backup Operators"}, order=3)
    add_gpo(world, "patch-ring-prod", "Patch Ring - Prod", [SERVERS], {KEYB: PROD}, order=2)
    add_gpo(world, "patch-ring-pilot", "Patch Ring - Pilot", [SERVERS], {KEYB: PILOT}, order=1)
    m.gpupdate(world, "FS01")
    m.advance(win, 1800)


def _rs(state):
    return m.rsop_for_computer(WORLD(state), "FS01")["settings"]


def _wins(state, key, value):
    got = _rs(state).get(key)
    return yes(bool(got) and got["value"] == value, f"'{key}' is currently {got['value'] if got else 'not set'} (from {got['gpo'] if got else 'no GPO'})")


def _gp(state, gid):
    return next((g for g in WORLD(state)["group_policy"]["gpos"] if g["id"] == gid), None)


def _snap_both(state):
    snap = (W(state)["computers"]["FS01"].get("applied") or {}).get("settings", {})
    return (snap.get(KEYA, {}).get("value") == "900" and snap.get(KEYB, {}).get("value") == PROD and snap.get(KEYC, {}).get("value", "").startswith("Server-Admins"))


register(
    "win-gpo-precedence-link-order", title="Two policies are fighting on the servers and the wrong one wins",
    ticket="Security says servers must lock after 900 seconds of inactivity (Corp Security Baseline) but FS01 never locks, and the Production patch ring is not what servers get: they download "
           "the pilot ring's setting instead. Both are Group Policy precedence problems. Explain and fix each so the right policy wins, keep the Legacy Server Settings GPO's other setting "
           "(Allow log on locally) working, and confirm on FS01. You are on DC01; FS01 is reachable with Invoke-Command.",
    setup=_setup_precedence,
    tasks=[
        ("diagnose", "See which GPO wins for each setting and why (links, order, Enforced)",
         "Get-GPInheritance on OU=Servers shows the link order and what is inherited; gpresult /v on FS01 shows the winning GPO for each setting.",
         lambda s: yes(seen(s, "gp_inheritance") or any(e["kind"] == "gpresult" and e.get("verbose") for e in W(s)["evidence"]), "you have not yet looked at the GPO links/precedence")),
        ("baseline_wins", "The 900 second inactivity limit from Corp Security Baseline wins on FS01",
         "A GPO linked closer to the computer (the OU) beats a domain-linked one. Enforcing the domain link makes it win over lower containers.",
         lambda s: _wins(s, KEYA, "900")),
        ("prod_ring_wins", "The Production patch ring setting wins over the Pilot ring on the Servers OU",
         "Two GPOs on the same container: the one with link order 1 wins. Change the link order so Production is first.", lambda s: _wins(s, KEYB, PROD)),
        ("verified_on_client", "FS01 itself reports all three settings correctly after a policy refresh",
         "Refresh policy on FS01 (gpupdate /force or Invoke-GPUpdate) and check gpresult /v there: both fixes and Allow log on locally must show.",
         lambda s: (False, "fix both precedence problems first") if not (_wins(s, KEYA, "900")[0] and _wins(s, KEYB, PROD)[0])
         else yes(_snap_both(s), "FS01 has not refreshed its policy since the changes (its last gpresult is out of date)")),
    ],
    constraints=[
        lambda s: yes(_gp(s, "legacy-server-settings") and SERVERS in _gp(s, "legacy-server-settings")["links"] and _gp(s, "legacy-server-settings")["status"] == "Enabled"
                      and _rs(s).get(KEYC, {}).get("value", "").startswith("Server-Admins"), "the Legacy Server Settings GPO was removed, unlinked or disabled, so Allow log on locally no longer applies"),
        lambda s: yes(not W(s).get("gpo_deleted") and not W(s).get("gpo_unlinks"), "a GPO was deleted or unlinked"),
        lambda s: yes(all(not g["enforced"] for g in WORLD(s)["group_policy"]["gpos"] if g["id"] != "corp-security-baseline"), "Enforced was set on a GPO other than the baseline"),
        lambda s: yes(all(len(g["links"]) >= 1 for g in WORLD(s)["group_policy"]["gpos"]), "a GPO link was removed"),
    ],
    limitations=["GPO settings are keyed by policy name; editing a setting inside a GPO is not modelled (use links, link order and Enforced).",
                 "One enforced/link-order flag per GPO, not per link; block-inheritance is available but not part of this lab."])
