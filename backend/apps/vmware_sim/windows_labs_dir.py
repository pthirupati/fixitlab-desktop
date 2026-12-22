"""Directory, name-resolution and infrastructure labs: FSMO transfer and the authoritative time source, AD replication blocked by a missing DC locator record, DNS forwarding,
stale computer accounts, AGDLP group nesting, an IIS application pool whose service account password expired, DHCP options served to clients, an FSRM quota and a
WSUS client that never reports. Graded on the directory/DNS/DHCP/registry state the corresponding cmdlets read and write."""

from __future__ import annotations

from . import windows_boot as wb
from . import windows_model as m
from . import windows_sys as ws
from .windows_labs import W, WORLD, add_dir, add_file, add_gpo, add_host, add_user, give_modules, prep, register, seen, yes
from .windows_labs_net import _dhcp_services
from .windows_ps_dir import DCGUID, FSMO_ROLES, GB, MSDCS, W32, W32CFG, WU_POLICY, _fsmo, pw_hash, w32_type
from .windows_ps_roles import _ous

DOM = m.DOMAIN
BASE = m.BASE_DN


def _svc(name, display, status, startup, depends=None, logon="LocalSystem", **extra):
    d = {"name": name, "display": display, "status": status, "startup": startup, "depends_on": list(depends or []), "logon": logon}
    d.update(extra)
    return d


def _h(state, host):
    return m.host_obj(W(state), host)


def _zone_base(records):
    return {"type": "Primary", "ds": True, "dynamic": "Secure", "aging": {"enabled": False, "refresh_h": 168, "norefresh_h": 168, "avail": 0}, "serial": 3,
            "secure_secondaries": "NoTransfer", "secondary_servers": [], "notify": "NoNotify", "notify_servers": [], "records": records}


def _ctx_for(state, host):
    from .windows_ps import Ctx
    return Ctx(WORLD(state), host, vars={})


# ═════ 1. win-fsmo-transfer-before-demotion ══════════════════════════════════════════════════════════════════════════

def _setup_fsmo(state):
    world, win = prep(state, "DC01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
    win["fsmo"] = {r: "DC01" for r in FSMO_ROLES}
    ws.reg_set(win, "DC01", W32, "Type", "NTP", "String")
    ws.reg_set(win, "DC01", W32, "NtpServer", "pool.ntp.org,0x8", "String")
    ws.reg_set(win, "DC01", W32CFG, "AnnounceFlags", 5, "DWord")
    ws.reg_set(win, "DC02", W32, "Type", "NT5DS", "String")
    win["ntp_ok"] = ["pool.ntp.org"]
    m.add_event(win, "DC01", "Application", 1, "Information", "ChangeManagement", "CHG-3310: DC01 is scheduled for decommissioning tonight. All FSMO roles and the authoritative time source must move to DC02 first.", ts=win["clock"] - 3600)


def _fs_diag(state):
    return yes(seen(state, "fsmo_query"), "find which DC holds each role (netdom query fsmo, Get-ADForest, Get-ADDomain)")


def _fs_moved(state):
    ok, why = _fs_diag(state)
    if not ok:
        return False, why
    f = W(state)["fsmo"]
    left = [r for r in FSMO_ROLES if f[r] != "DC02"]
    return yes(not left, "roles still on DC01: " + ", ".join(left))


def _fs_time(state):
    ok, why = _fs_moved(state)
    if not ok:
        return False, why
    win = W(state)
    good = w32_type(_ctx_for(state, "DC02"), "DC02") == "NTP" and "pool.ntp.org" in str(ws.reg_get(win, "DC02", W32, "NtpServer") or "") and ws.reg_get(win, "DC02", W32CFG, "AnnounceFlags") == 5
    return yes(good, "DC02 is not yet the authoritative time source (w32tm /config /manualpeerlist:pool.ntp.org /syncfromflags:manual /reliable:yes /update)")


def _fs_verify(state):
    ok, why = _fs_time(state)
    if not ok:
        return False, why
    win = W(state)
    last = max([x.get("at", 0) for x in win.get("fsmo_moves", [])] + [0])
    q = any(e["kind"] == "fsmo_query" for e in win["evidence"] if e["at"] >= last)
    return yes(q and w32_type(_ctx_for(state, "DC01"), "DC01") == "NT5DS" and any(e["kind"] == "w32tm_resync" and e.get("host") == "DC02" for e in win["evidence"]),
               "confirm the new layout (netdom query fsmo) and that DC02 synced (w32tm /resync on DC02)")


register(
    "win-fsmo-transfer-before-demotion", title="DC01 is being decommissioned tonight: move the FSMO roles and the time source to DC02",
    ticket="Change CHG-3310 retires DC01 tonight. DC01 holds all five FSMO roles and is the forest's authoritative time source (it syncs from pool.ntp.org). Transfer every role to DC02 gracefully "
           "(do NOT seize while DC01 is online), make DC02 the reliable time source, and confirm the final layout; the old PDC emulator must go back to the domain hierarchy by itself. Do not "
           "demote or restart DC01. You are on DC01.",
    setup=_setup_fsmo,
    tasks=[
        ("audit", "Find which DC holds each of the five roles", "netdom query fsmo; Get-ADForest | Select SchemaMaster,DomainNamingMaster; Get-ADDomain | Select PDCEmulator,RIDMaster,InfrastructureMaster.", _fs_diag),
        ("transfer", "All five roles are held by DC02", "Move-ADDirectoryServerOperationMasterRole -Identity DC02 -OperationMasterRole PDCEmulator,RIDMaster,InfrastructureMaster,SchemaMaster,DomainNamingMaster.", _fs_moved),
        ("time", "DC02 is the reliable time source syncing from pool.ntp.org", "Invoke-Command -ComputerName DC02 -ScriptBlock { w32tm /config /manualpeerlist:pool.ntp.org /syncfromflags:manual /reliable:yes /update }.", _fs_time),
        ("verify", "The new layout is confirmed and DC02 has synced", "netdom query fsmo; Invoke-Command -ComputerName DC02 -ScriptBlock { w32tm /resync }.", _fs_verify),
    ],
    constraints=[
        lambda s: yes(not any(x.get("seized") for x in W(s).get("fsmo_moves", [])), "a role was SEIZED instead of transferred (seizure is only for a dead role holder)"),
        lambda s: yes(_h(s, "DC01").get("boot", {}).get("count", 0) == 0 and _h(s, "DC01").get("reachable", True) and not W(s).get("damage"), "DC01 was restarted, shut down or damaged"),
    ],
    limitations=["The five roles are single-holder fields; schema/RID pool consistency checks, global-catalog placement for the infrastructure master, and replication latency are not modelled. The time source is the W32Time registry configuration of each DC."])


# ═════ 2. win-ad-replication-dns-locator ═════════════════════════════════════════════════════════════════════════════

def _setup_repl(state):
    world, win = prep(state, "DC01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
    win["dns"]["zones"][DOM] = _zone_base([{"name": "dc01", "type": "A", "data": "10.0.1.10", "ttl": 3600, "ts": 0}, {"name": "dc02", "type": "A", "data": "10.0.1.11", "ttl": 3600, "ts": 0}])
    win["dns"]["zones"][MSDCS] = _zone_base([{"name": DCGUID["DC02"], "type": "CNAME", "data": f"dc02.{DOM}.", "ttl": 600, "ts": 0}])
    win["ad_repl"] = {"last_success": win["clock"] - 26 * 3600, "synced": False}
    t = win["clock"]
    m.add_event(win, "DC01", "System", 5774, "Error", "NETLOGON", f"The dynamic registration of the DNS record '{DCGUID['DC01']}._msdcs.{DOM}. 600 IN CNAME dc01.{DOM}.' failed on the following DNS server: DNS server IP address: 10.0.1.10", ts=t - 27 * 3600)
    m.add_event(win, "DC02", "Directory Service", 1925, "Warning", "Microsoft-Windows-ActiveDirectory_DomainService",
                f"The attempt to establish a replication link for the following writable directory partition failed.\n\nDirectory partition: {BASE}\nSource directory service:\nCN=NTDS Settings,CN=DC01,CN=Servers,CN=Default-First-Site-Name,CN=Sites,CN=Configuration,{BASE}\n"
                "Failing DNS host name:\n" + f"{DCGUID['DC01']}._msdcs.{DOM}\n\nAdditional Data\nError value:\n8524 The DSA operation is unable to proceed because of a DNS lookup failure.", ts=t - 2 * 3600)
    m.add_event(win, "DC01", "Directory Service", 2087, "Error", "Microsoft-Windows-ActiveDirectory_DomainService",
                f"Active Directory Domain Services could not resolve the following DNS host name of the source domain controller to an IP address. Source DC: DC02\nDNS host name: {DCGUID['DC02']}._msdcs.{DOM}\nError 8524", ts=t - 2 * 3600)


def _rp_diag(state):
    return yes(any(e["kind"] == "repadmin" and e.get("what") in ("replsummary", "showrepl") for e in W(state)["evidence"]), "check replication health first (repadmin /replsummary, repadmin /showrepl)")


def _rp_dns(state):
    ok, why = _rp_diag(state)
    if not ok:
        return False, why
    z = m.zone(W(state), MSDCS)
    has = bool(z and any(r["type"] == "CNAME" and r["name"].lower() == DCGUID["DC01"] and r["data"].lower().startswith("dc01") for r in z["records"]))
    return yes(has, f"DC01's locator record ({DCGUID['DC01']} CNAME) is missing from {MSDCS}, so DC02 cannot find it")


def _rp_sync(state):
    ok, why = _rp_dns(state)
    if not ok:
        return False, why
    return yes(any(e["kind"] == "repadmin" and e.get("what") == "syncall" and e.get("ok") in (True, "True") for e in W(state)["evidence"]), "force a replication cycle that succeeds (repadmin /syncall /AdeP)")


def _rp_verify(state):
    ok, why = _rp_sync(state)
    if not ok:
        return False, why
    win = W(state)
    ts = max([e["at"] for e in win["evidence"] if e["kind"] == "repadmin" and e.get("what") == "syncall" and e.get("ok") in (True, "True")] + [0])
    return yes(any(e["kind"] == "repadmin" and e.get("what") == "replsummary" and e.get("ok") in (True, "True") and e["at"] >= ts for e in win["evidence"]), "re-run repadmin /replsummary after the sync and confirm 0 failures")


register(
    "win-ad-replication-dns-locator", title="DC02 has not replicated from DC01 for over a day: error 8524",
    ticket="Replication between DC01 and DC02 has failed for 26 hours: DC02 logs Directory Service event 1925 with error 8524 (DNS lookup failure) and DC01's NETLOGON logged 5774 yesterday. "
           "Fix the cause, force a clean replication cycle and show the summary with zero failures. Do not demote, rebuild or restart either domain controller, and do not delete DNS zones. You are on DC01.",
    setup=_setup_repl,
    tasks=[
        ("diagnose", "Read the replication summary and the neighbour's last error", "repadmin /replsummary; repadmin /showrepl; Get-WinEvent -LogName 'Directory Service' -MaxEvents 5.", _rp_diag),
        ("locator", "DC01's _msdcs CNAME record exists again", "nltest /dsregdns (re-registers the DC locator records), or restart Netlogon.", _rp_dns),
        ("sync", "A forced replication cycle completes without errors", "repadmin /syncall /AdeP.", _rp_sync),
        ("verify", "repadmin /replsummary shows 0 failures", "repadmin /replsummary (after the sync).", _rp_verify),
    ],
    constraints=[
        lambda s: yes(m.zone(W(s), MSDCS) is not None and any(r["name"].lower() == DCGUID["DC02"] for r in m.zone(W(s), MSDCS)["records"]) and m.zone(W(s), DOM) is not None, "a DNS zone or DC02's own locator record was removed"),
        lambda s: yes(all(_h(s, d).get("boot", {}).get("count", 0) == 0 and _h(s, d).get("reachable", True) for d in ("DC01", "DC02")) and not W(s).get("damage"), "a domain controller was restarted or damaged"),
        lambda s: yes(all(x["status"] == "running" for x in WORLD(s)["services"] if x["name"] in ("NTDS", "DNS", "Netlogon")), "a core domain controller service is not running"),
    ],
    limitations=["Replication is modelled for the one DC pair and decided by the DC locator record, reachability and the one failure it exercises; KCC topology, USN/uptodateness vectors, lingering objects and SYSVOL (DFSR) replication are not."])


# ═════ 3. win-dns-forwarder-recursion ════════════════════════════════════════════════════════════════════════════════

def _setup_fwd(state):
    world, win = prep(state, "DC01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
    win["dns"]["zones"][DOM] = _zone_base([{"name": "dc01", "type": "A", "data": "10.0.1.10", "ttl": 3600, "ts": 0}, {"name": "app01", "type": "A", "data": "10.0.1.15", "ttl": 3600, "ts": 0}])
    d = win["dns"]
    d["forwarders"] = ["10.0.1.250"]
    d["recursion"] = False
    d["use_root_hint"] = False
    d["upstream"] = {"10.0.1.250": {"up": False}, "10.0.0.2": {"up": True}, "10.0.0.3": {"up": True}}
    d["external"] = {"www.contoso.com": "203.0.113.20", "login.microsoftonline.com": "203.0.113.40", "updates.vendor.example": "203.0.113.50"}
    t = win["clock"]
    m.add_event(win, "DC01", "DNS Server", 5504, "Warning", "Microsoft-Windows-DNS-Server-Service", "The DNS server encountered an invalid domain name in a packet from 10.0.1.250. The packet will be rejected.", ts=t - 6 * 3600)
    m.add_event(win, "DC01", "Application", 1, "Information", "ChangeManagement", "CHG-3287: the legacy resolver 10.0.1.250 was retired. Approved corporate resolvers are 10.0.0.2 and 10.0.0.3. A hardening script also turned recursion off.", ts=t - 30 * 3600)


APPROVED = {"10.0.0.2", "10.0.0.3"}


def _fw_diag(state):
    return yes(seen(state, "dns_forwarder_query"), "look at the forwarders and recursion setting (Get-DnsServerForwarder, Get-DnsServerRecursion)")


def _fw_recursion(state):
    ok, why = _fw_diag(state)
    if not ok:
        return False, why
    return yes(W(state)["dns"]["recursion"], "recursion is disabled, so the server refuses every name outside its own zones")


def _fw_forwarders(state):
    ok, why = _fw_recursion(state)
    if not ok:
        return False, why
    d = W(state)["dns"]
    live = [f for f in d["forwarders"] if d["upstream"].get(f, {}).get("up")]
    dead = [f for f in d["forwarders"] if not d["upstream"].get(f, {}).get("up")]
    if dead:
        return False, "a forwarder that does not answer is still configured: " + ", ".join(dead)
    return yes(bool(live), "no forwarder is configured")


def _fw_verify(state):
    ok, why = _fw_forwarders(state)
    if not ok:
        return False, why
    win = W(state)
    ext = any(e["kind"] == "dns_resolve" and e.get("name") == "www.contoso.com" and e.get("ips") for e in win["evidence"])
    internal = any(e["kind"] == "dns_resolve" and e.get("name") == f"dc01.{DOM}" and e.get("ips") for e in win["evidence"])
    return yes(ext and internal, "show both an external name (www.contoso.com) and an internal name (dc01) resolving")


register(
    "win-dns-forwarder-recursion", title="Nobody can resolve internet names through the corporate DNS",
    ticket="Internal names resolve but every internet name fails ('DNS server failure' or 'refused'). The old resolver 10.0.1.250 was retired last night and a hardening script disabled recursion. "
           "Restore external resolution using only the approved corporate resolvers (10.0.0.2 and 10.0.0.3) as forwarders, with no dead forwarders, and no root hints. Prove an external and "
           "an internal name resolve. You are on DC01.",
    setup=_setup_fwd,
    tasks=[
        ("diagnose", "Read the forwarders and the recursion setting", "Get-DnsServerForwarder; Get-DnsServerRecursion; Resolve-DnsName www.contoso.com.", _fw_diag),
        ("recursion", "Recursion is enabled", "Set-DnsServerRecursion -Enable $true.", _fw_recursion),
        ("forwarders", "Only live, approved forwarders are configured", "Set-DnsServerForwarder -IPAddress 10.0.0.2,10.0.0.3.", _fw_forwarders),
        ("verify", "www.contoso.com and dc01.corp.fixitlab.local both resolve", "Resolve-DnsName www.contoso.com; Resolve-DnsName dc01.corp.fixitlab.local.", _fw_verify),
    ],
    constraints=[
        lambda s: yes(set(W(s)["dns"]["forwarders"]) <= APPROVED, "a forwarder outside the approved corporate resolvers was configured"),
        lambda s: yes(not W(s)["dns"].get("use_root_hint"), "root hints were enabled (policy: forward to the corporate resolvers only)"),
        lambda s: yes(m.zone(W(s), DOM) is not None and len(m.zone(W(s), DOM)["records"]) == 2, "the internal zone was changed"),
    ],
    limitations=["Resolution of external names is a lookup table reachable only through a live forwarder with recursion on; conditional forwarders, root hint recursion, DNSSEC and caching/negative TTLs are not modelled."])


# ═════ 4. win-ad-stale-computers ═════════════════════════════════════════════════════════════════════════════════════

STALE = ["PC-OLD-014", "PC-OLD-015", "PC-OLD-016", "PC-OLD-017", "PC-OLD-018"]
DR = ["DR-SQL01", "DR-FS01"]
DISABLED_OU = f"OU=Disabled Computers,{BASE}"


def _setup_stale(state):
    world, win = prep(state, "DC01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
    win["ous"] = _ous(win) + [DISABLED_OU]
    t = win["clock"]

    def comp(name, days, desc="", ou="OU=Workstations", os_="Windows 10 Enterprise"):
        win["computers"][name] = {"dn": f"CN={name},{ou},{BASE}", "groups": [], "applied": None, "applied_at": 0, "last_logon": t - days * m.DAY, "enabled": True, "desc": desc, "os": os_}
    for i, n in enumerate(STALE):
        comp(n, 130 + i * 40, "Decommission list DECOM-2026-09 (asset retired)")
    for n in DR:
        comp(n, 210, "DR site - powered off by design (BCP-117), keep enabled", ou="OU=Servers", os_="Windows Server 2022 Datacenter")
    for i in range(1, 5):
        comp(f"PC-ENG-10{i}", 0.2 * i)
    win["computers"]["WS-ENG-04"]["last_logon"] = t - 0.1 * m.DAY


def _sc_audit(state):
    return yes(any(e["kind"] == "ad_search" and "accountinactive" in e.get("flags", "") for e in W(state)["evidence"]), "find inactive computers first: Search-ADAccount -ComputersOnly -AccountInactive -TimeSpan 90.00:00:00")


def _sc_disabled(state):
    ok, why = _sc_audit(state)
    if not ok:
        return False, why
    c = W(state)["computers"]
    left = [n for n in STALE if n in c and c[n].get("enabled", True)]
    return yes(not left, "still enabled: " + ", ".join(left))


def _sc_moved(state):
    ok, why = _sc_disabled(state)
    if not ok:
        return False, why
    c = W(state)["computers"]
    left = [n for n in STALE if n in c and not c[n]["dn"].endswith(DISABLED_OU)]
    return yes(not left, "not yet in OU=Disabled Computers: " + ", ".join(left))


def _sc_verify(state):
    ok, why = _sc_moved(state)
    if not ok:
        return False, why
    win = W(state)
    last = max([x.get("at", 0) for x in win.get("computer_changes", [])] + [x.get("at", 0) for x in win.get("moves", [])] + [0])
    return yes(any(e["kind"] == "ad_search" and "accountinactive" in e.get("flags", "") and e["at"] > last for e in win["evidence"]), "run the inactive-accounts search again after your changes to confirm the result")


register(
    "win-ad-stale-computers", title="Clean up stale computer accounts without touching the DR servers",
    ticket="The quarterly AD hygiene report lists computer accounts inactive for 90+ days. The asset team's decommission list DECOM-2026-09 names five workstations (PC-OLD-014 to PC-OLD-018) that "
           "were retired. Disable those five and move them to 'OU=Disabled Computers' (do NOT delete them yet: 30-day hold). Two DR servers also show as inactive, but they are powered off by "
           "design and must stay enabled where they are. Confirm the final report. You are on DC01.",
    setup=_setup_stale,
    tasks=[
        ("audit", "List inactive computer accounts older than 90 days", "Search-ADAccount -ComputersOnly -AccountInactive -TimeSpan 90.00:00:00 | Select Name,LastLogonDate.", _sc_audit),
        ("disable", "The five decommissioned workstations are disabled", "Disable-ADAccount -Identity 'PC-OLD-014$' (and 015-018).", _sc_disabled),
        ("move", "They are moved to OU=Disabled Computers", "Move-ADObject -Identity (Get-ADComputer PC-OLD-014).DistinguishedName -TargetPath 'OU=Disabled Computers,DC=corp,DC=fixitlab,DC=local'.", _sc_moved),
        ("verify", "The inactive-accounts report is re-run after the clean-up", "Search-ADAccount -ComputersOnly -AccountInactive -TimeSpan 90.00:00:00 again.", _sc_verify),
    ],
    constraints=[
        lambda s: yes(all(W(s)["computers"].get(n, {}).get("enabled", False) and W(s)["computers"][n]["dn"].endswith(f"OU=Servers,{BASE}") for n in DR), "a DR server was disabled or moved"),
        lambda s: yes(all(W(s)["computers"].get(f"PC-ENG-10{i}", {}).get("enabled", False) for i in range(1, 5)) and all(n in W(s)["computers"] for n in STALE + DR), "an active computer was disabled or an account was deleted (30-day hold)"),
    ],
    limitations=["LastLogonDate is a single attribute (the replicated lastLogonTimestamp lag of up to 14 days is not modelled); the Recycle Bin, tombstones and computer-name reuse are not."])


# ═════ 5. win-nested-group-access ════════════════════════════════════════════════════════════════════════════════════

REPORTS = "D:\\Shares\\FinReports"


def _acl_hash(win, path):
    return repr(sorted((a["principal"].lower(), a["type"], a["rights"]) for a in win["acl"][path]["aces"]))


def _setup_nested(state):
    world, win = prep(state, "FS01", ip="10.0.1.20")
    g = world["ad"]["groups"]
    for name, scope in (("G-Finance-Analysts", "Global"), ("G-Finance-Interns", "Global"), ("DL-Finance-Reports-RW", "DomainLocal")):
        g.append({"name": name, "scope": scope, "description": f"{name} (lab)"})
    add_user(world, "tfox", "Tamsin Fox", ["G-Finance-Analysts"])
    add_user(world, "kwu", "Kevin Wu", ["G-Finance-Analysts"])
    add_user(world, "zint", "Zoe Intern", ["G-Finance-Interns"])
    win["shares"]["FinReports"] = {"host": "FS01", "path": REPORTS, "desc": "Finance reports", "perms": [{"account": "Authenticated Users", "type": "Allow", "right": "Change"}]}
    win["acl"][REPORTS] = {"aces": [{"principal": "DL-Finance-Reports-RW", "type": "Allow", "rights": "Modify"}, {"principal": "BUILTIN\\Administrators", "type": "Allow", "rights": "FullControl"}]}
    add_dir(win, "FS01", "D:\\Shares")
    add_dir(win, "FS01", REPORTS)
    win.setdefault("labvars", {})["acl_hash"] = _acl_hash(win, REPORTS)
    m.add_event(win, "FS01", "Security", 5145, "Information", "Microsoft-Windows-Security-Auditing", "A network share object was checked to see whether client can be granted desired access.\n\nShare Name: \\\\*\\FinReports\nAccount Name: tfox\nAccess Check Results: -", ts=win["clock"] - 1500)


def _ng_diag(state):
    win = W(state)
    return yes(any(e["kind"] == "acl" and e.get("path") == REPORTS for e in win["evidence"]) and any(e["kind"] == "group_members" and e.get("group") == "dl-finance-reports-rw" for e in win["evidence"]),
               "read the folder's ACL (icacls) and who is in the group it grants (Get-ADGroupMember DL-Finance-Reports-RW)")


def _ng_nested(state):
    ok, why = _ng_diag(state)
    if not ok:
        return False, why
    return yes(bool(m.effective_access(WORLD(state), "tfox", "FinReports") & m.W), "Tamsin still cannot write to \\\\FS01\\FinReports (her role group is not in the group the folder grants)")


def _ng_verify(state):
    ok, why = _ng_nested(state)
    if not ok:
        return False, why
    win = W(state)
    last = max([x.get("at", 0) for x in win.get("group_nest", [])] + [0])
    rec = any(e["kind"] == "group_members" and e.get("group") == "dl-finance-reports-rw" and e.get("recursive") in (True, "True") and e["at"] >= last for e in win["evidence"])
    zi = m.effective_access(WORLD(state), "zint", "FinReports")
    return yes(rec and not zi and bool(m.effective_access(WORLD(state), "kwu", "FinReports") & m.W), "verify with Get-ADGroupMember DL-Finance-Reports-RW -Recursive; the interns must still have no access")


register(
    "win-nested-group-access", title="Tamsin Fox cannot save finance reports: AGDLP is broken",
    ticket="Tamsin Fox (Finance analyst, member of the global group G-Finance-Analysts) can open the share \\\\FS01\\FinReports but not save. The NTFS ACL grants Modify to the domain local group "
           "DL-Finance-Reports-RW (no individual users on ACLs). Fix it the AGDLP way: nest the role group into the resource group; do not put users directly in the resource group, do not change the ACL "
           "or share permissions, and make sure the interns (G-Finance-Interns) still have no access. You are on FS01 (AD changes run on DC01).",
    setup=_setup_nested,
    tasks=[
        ("diagnose", "Read the folder ACL and the resource group's members", "icacls D:\\Shares\\FinReports; Invoke-Command -ComputerName DC01 -ScriptBlock { Get-ADGroupMember DL-Finance-Reports-RW }.", _ng_diag),
        ("nest", "Tamsin (via her role group) has Modify through the resource group", "Invoke-Command -ComputerName DC01 -ScriptBlock { Add-ADGroupMember -Identity DL-Finance-Reports-RW -Members G-Finance-Analysts }.", _ng_nested),
        ("verify", "A recursive membership check confirms analysts in, interns out", "Get-ADGroupMember DL-Finance-Reports-RW -Recursive on DC01.", _ng_verify),
    ],
    constraints=[
        lambda s: yes("DL-Finance-Reports-RW".lower() not in [g.lower() for u in WORLD(s)["ad"]["users"] for g in u.get("groups", []) if u["name"] in ("tfox", "kwu", "zint")], "a user was added directly to the resource group (AGDLP says: accounts into global groups, global groups into domain local groups)"),
        lambda s: yes(not any(g["name"] == "G-Finance-Interns" and "DL-Finance-Reports-RW" in g.get("member_of", []) for g in WORLD(s)["ad"]["groups"]), "the interns' group was given access"),
        lambda s: yes(_acl_hash(W(s), REPORTS) == W(s)["labvars"]["acl_hash"] and all(p["account"] == "Authenticated Users" and p["right"] == "Change" for p in W(s)["shares"]["FinReports"]["perms"]), "the ACL or the share permissions were changed"),
    ],
    limitations=["Access is evaluated from the user's current transitive group membership; the Kerberos ticket/token refresh that requires a new logon on a real server is not modelled; group scope rules (e.g. universal groups across domains) are simplified."])


# ═════ 6. win-iis-apppool-identity ═══════════════════════════════════════════════════════════════════════════════════

def _setup_pool(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15", roles=("Web-Server",))
    world["services"].append(_svc("W3SVC", "World Wide Web Publishing Service", "running", "automatic", ["RpcSs"]))
    old = pw_hash("Old-Portal#2025")
    add_user(world, "svc-portal", "Portal Service", ["Domain Users"], pwd_last_set=win["clock"] - 75 * m.DAY)["pw_hash"] = old
    win["iis"]["pools"] = [{"name": "PortalPool", "state": "Stopped", "identity": {"type": "SpecificUser", "user": f"{m.NETBIOS}\\svc-portal", "pw_hash": old}}]
    win["iis"]["sites"] = [{"name": "Portal", "id": 3, "state": "Started", "path": "C:\\inetpub\\portal", "pool": "PortalPool", "content": "Customer Portal",
                            "bindings": [{"protocol": "http", "ip": "*", "port": 80, "host": "portal.corp.fixitlab.local"}]}]
    win["dns"]["zones"][DOM] = _zone_base([{"name": "portal", "type": "A", "data": "10.0.1.15", "ttl": 3600, "ts": 0}])
    t = win["clock"]
    m.add_event(win, "WIN-SRV-APP01", "System", 5059, "Error", "Microsoft-Windows-WAS", "Application pool 'PortalPool' is being automatically disabled due to a series of failures in the process(es) serving that application pool.", ts=t - 3600)
    m.add_event(win, "WIN-SRV-APP01", "System", 5021, "Error", "Microsoft-Windows-WAS", "The identity of application pool 'PortalPool' is invalid. The user name or password specified for the identity is incorrect, or the account has expired. The application pool has been disabled.", ts=t - 3700)


def _pl(state):
    return m.iis_pool(W(state), "PortalPool")


def _po_diag(state):
    return yes(any(e["kind"] == "iis_pool_query" and e.get("name") == "portalpool" for e in W(state)["evidence"]), "look at the pool (Get-WebAppPoolState, its processModel identity) and the System log events 5021/5059")


def _po_password(state):
    ok, why = _po_diag(state)
    if not ok:
        return False, why
    u = m.find_user(WORLD(state), "svc-portal")
    return yes(not m.password_expired(WORLD(state), u) and u["pw_hash"] != pw_hash("Old-Portal#2025"), "the service account's password has expired (reset it on a domain controller)")


def _po_cred(state):
    ok, why = _po_password(state)
    if not ok:
        return False, why
    u = m.find_user(WORLD(state), "svc-portal")
    return yes(_pl(state)["identity"].get("pw_hash") == u["pw_hash"], "the application pool still holds the old password for CORP\\svc-portal")


def _po_running(state):
    ok, why = _po_cred(state)
    if not ok:
        return False, why
    return yes(_pl(state)["state"] == "Started" and m.http_get(WORLD(state), "http://portal.corp.fixitlab.local/")[0] == 200, "the pool is stopped or the site does not answer 200")


register(
    "win-iis-apppool-identity", title="The portal returns 503: its application pool stopped after a password expiry",
    ticket="http://portal.corp.fixitlab.local returns 503 Service Unavailable. The PortalPool application pool runs as the domain account CORP\\svc-portal and was disabled by the Windows Process Activation "
           "Service (event 5021, 5059). Find the cause, repair it without changing which account the pool uses and without making the password never expire, start the pool and prove the site answers. "
           "You are on WIN-SRV-APP01 (domain changes run on DC01).",
    setup=_setup_pool,
    tasks=[
        ("diagnose", "Look at the pool and the WAS events", "Get-WebAppPoolState -Name PortalPool; Get-ItemProperty IIS:\\AppPools\\PortalPool -Name processModel; Get-WinEvent -FilterHashtable @{LogName='System';Id=5021}.", _po_diag),
        ("password", "svc-portal has a fresh password that has not expired", "Invoke-Command -ComputerName DC01 -ScriptBlock { Set-ADAccountPassword -Identity svc-portal -Reset -NewPassword (ConvertTo-SecureString '<new compliant password>' -AsPlainText -Force) }.", _po_password),
        ("credential", "The pool uses the new password", "Set-ItemProperty IIS:\\AppPools\\PortalPool -Name processModel -Value @{userName='CORP\\svc-portal';password='<new password>';identityType=3}.", _po_cred),
        ("running", "The pool is started and the site returns 200", "Start-WebAppPool -Name PortalPool; Invoke-WebRequest -UseBasicParsing http://portal.corp.fixitlab.local/.", _po_running),
    ],
    constraints=[
        lambda s: yes(_pl(s)["identity"]["user"].lower() == f"{m.NETBIOS}\\svc-portal".lower() and _pl(s)["identity"]["type"] == "SpecificUser", "the pool's identity was changed to something else"),
        lambda s: yes(not m.find_user(WORLD(s), "svc-portal").get("password_never_expires") and "Domain Admins" not in m.find_user(WORLD(s), "svc-portal")["groups"], "svc-portal was made password-never-expires or privileged"),
        lambda s: yes(m.iis_site(W(s), "Portal") is not None and m.iis_site(W(s), "Portal")["state"] == "Started", "the site was removed or stopped"),
    ],
    limitations=["The pool starts when its identity can authenticate (enabled, not locked, not expired) and the stored password matches the account's current one; rapid-fail protection thresholds, gMSA accounts and Kerberos delegation are not modelled."])


# ═════ 7. win-dhcp-options-client ════════════════════════════════════════════════════════════════════════════════════

ENG = "10.0.2.0"


def _setup_dhcpopt(state):
    world, win = prep(state, "DHCP01", modules=("DhcpServer", "DnsServer", "ActiveDirectory"), roles=("DHCP",), ip="10.0.1.12")
    _dhcp_services(world)
    d = win["dhcp"]
    d.update(authorized=True, service_aware=True, dc_list=[{"ip": "10.0.1.12", "dns": f"dhcp01.{DOM}"}])
    d["scopes"][ENG] = {"name": "Engineering-LAN", "mask": "255.255.255.0", "start": "10.0.2.30", "end": "10.0.2.99", "state": "Active", "lease_h": 8, "exclusions": [], "leases": [{"ip": "10.0.2.44", "name": "WS-ENG-04", "mac": "aa:bb:cc:00:44:01", "expires": win["clock"] + 4 * 3600}],
                        "reservations": [], "options": {"router": ["10.0.2.254"], "dns": ["8.8.8.8", "8.8.4.4"], "domain": ""}}
    ws_ = win["hosts"]["WS-ENG-04"]
    ws_["dhcp_enabled"] = True
    ws_["dhcp_client"] = {"gateway": "10.0.2.254", "dns": ["8.8.8.8", "8.8.4.4"], "domain": "", "lease_at": win["clock"] - 4 * 3600}
    m.add_event(win, "DHCP01", "Application", 1, "Information", "ChangeManagement", "CHG-3301: the Engineering VLAN gateway moved from 10.0.2.254 to 10.0.2.1 (core switch replacement); DNS servers for all VLANs are the domain controllers.", ts=win["clock"] - 20 * 3600)


def _do_opts(state):
    return W(state)["dhcp"]["scopes"][ENG]["options"]


def _do_diag(state):
    win = W(state)
    return yes(any(e["kind"] == "dhcp_options" for e in win["evidence"]) and any(e["kind"] == "ipconfig_all" and e.get("host") == "WS-ENG-04" for e in win["evidence"]),
               "compare what the scope hands out (Get-DhcpServerv4OptionValue) with what a client actually has (Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { ipconfig /all })")


def _do_scope(state):
    ok, why = _do_diag(state)
    if not ok:
        return False, why
    o = _do_opts(state)
    dcs = ["10.0.1.10", "10.0.1.11"]
    if o.get("router") != ["10.0.2.1"]:
        return False, "the scope's router option (3) is not 10.0.2.1"
    if sorted(o.get("dns", [])) != dcs:
        return False, "the scope's DNS servers option (6) must be exactly the two domain controllers"
    return yes(o.get("domain", "").lower() == DOM, "the DNS domain name option (15) is not corp.fixitlab.local")


def _do_client(state):
    ok, why = _do_scope(state)
    if not ok:
        return False, why
    c = _h(state, "WS-ENG-04")["dhcp_client"]
    return yes(c.get("gateway") == "10.0.2.1" and sorted(c.get("dns", [])) == ["10.0.1.10", "10.0.1.11"], "WS-ENG-04 still has the old settings (renew its lease: ipconfig /renew)")


def _do_verify(state):
    ok, why = _do_client(state)
    if not ok:
        return False, why
    win = W(state)
    last = max([e["at"] for e in win.get("dhcp_renewals", [])] + [0]) if win.get("dhcp_renewals") else 0
    return yes(any(e["kind"] == "ipconfig_all" and e.get("host") == "WS-ENG-04" and e["at"] >= last for e in win["evidence"]), "confirm on the client with ipconfig /all after the renewal")


register(
    "win-dhcp-options-client", title="Engineering PCs got the wrong gateway and public DNS from DHCP",
    ticket="After the core switch replacement the Engineering VLAN's gateway is 10.0.2.1, but DHCP still hands out 10.0.2.254, and the scope tells clients to use public DNS (8.8.8.8) instead of the domain "
           "controllers, so they cannot find the domain. Fix the scope's options (router, DNS servers, DNS domain) at the scope level, renew a client to prove it, and do not touch the scope range, "
           "lease time or reservations. You are on DHCP01; the test client is WS-ENG-04.",
    setup=_setup_dhcpopt,
    tasks=[
        ("diagnose", "Compare the scope's options with what WS-ENG-04 has", "Get-DhcpServerv4OptionValue -ScopeId 10.0.2.0; Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { ipconfig /all }.", _do_diag),
        ("options", "Router 10.0.2.1, DNS = both domain controllers, domain corp.fixitlab.local", "Set-DhcpServerv4OptionValue -ScopeId 10.0.2.0 -Router 10.0.2.1 -DnsServer 10.0.1.10,10.0.1.11 -DnsDomain corp.fixitlab.local.", _do_scope),
        ("renew", "WS-ENG-04 has renewed its lease and has the new settings", "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { ipconfig /renew }.", _do_client),
        ("verify", "ipconfig /all on the client shows the new gateway and DNS", "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { ipconfig /all }.", _do_verify),
    ],
    constraints=[
        lambda s: yes(W(s)["dhcp"]["scopes"][ENG]["start"] == "10.0.2.30" and W(s)["dhcp"]["scopes"][ENG]["end"] == "10.0.2.99" and W(s)["dhcp"]["scopes"][ENG]["lease_h"] == 8 and W(s)["dhcp"]["scopes"][ENG]["state"] == "Active",
                      "the scope range, lease time or state was changed"),
    ],
    limitations=["Only router (3), DNS servers (6) and DNS domain (15) options are modelled, at scope level; server-level and policy-based options, option classes and DHCP failover are not. A client takes the new options when it renews."])


# ═════ 8. file-server-quota-exceeded ═════════════════════════════════════════════════════════════════════════════════

HOMES = "D:\\Homes"


def _setup_quota(state):
    world, win = prep(state, "FS01", ip="10.0.1.20", modules=("FileServerResourceManager",))
    h = win["hosts"]["FS01"]
    h["volumes"] = [{"letter": "C:", "label": "System", "fs": "NTFS", "size_gb": 79.9, "base_used_gb": 40.0}, {"letter": "D:", "label": "Data", "fs": "NTFS", "size_gb": 500.0, "base_used_gb": 4.0}]
    add_dir(win, "FS01", HOMES)
    for u, gb in (("mjones", 4.9), ("jsmith", 2.0), ("agarcia", 3.1)):
        add_dir(win, "FS01", f"{HOMES}\\{u}")
        n = 3 if u == "mjones" else 2
        for i in range(n):
            add_file(win, "FS01", f"{HOMES}\\{u}\\archive-{i}.pst", int(gb / n * GB), age_days=30 + i)
    h["fsrm"] = {"templates": {"5 GB Limit": {"size": 5 * GB, "soft": False}, "10 GB Limit": {"size": 10 * GB, "soft": False}},
                 "quotas": [{"path": f"{HOMES}\\{u}", "size": 5 * GB, "soft": False, "template": "5 GB Limit"} for u in ("mjones", "jsmith", "agarcia")]}
    m.add_event(win, "FS01", "Application", 12325, "Warning", "SRMSVC", f"The hard quota limit on {HOMES}\\mjones was exceeded; a write by CORP\\mjones was blocked (quota 5.00 GB, usage 4.90 GB + the new file).", ts=win["clock"] - 1800)
    m.add_event(win, "FS01", "Application", 1, "Information", "ChangeManagement", "CHG-3322: Maya Jones (Finance close) is approved for an 8 GB home quota until year end; the standard 5 GB template stays for everyone else.", ts=win["clock"] - 3600)


def _q(state, user):
    return next(q for q in _h(state, "FS01")["fsrm"]["quotas"] if q["path"].endswith("\\" + user))


def _qu_diag(state):
    return yes(seen(state, "fsrm_query"), "look at the quota and the template (Get-FsrmQuota, Get-FsrmQuotaTemplate)")


def _qu_exc(state):
    ok, why = _qu_diag(state)
    if not ok:
        return False, why
    q = _q(state, "mjones")
    return yes(8 * GB <= q["size"] <= 10 * GB and not q.get("soft"), "Maya's quota is not the approved 8 GB hard limit (set her own quota; do not change the template)")


def _qu_save(state):
    ok, why = _qu_exc(state)
    if not ok:
        return False, why
    from .windows_ps_dir import quota_usage
    h = _h(state, "FS01")
    q = _q(state, "mjones")
    return yes(q["size"] - quota_usage(h, q["path"]) >= 0.5 * GB, "she still cannot save a normal-sized file (less than 0.5 GB below the quota)")


register(
    "file-server-quota-exceeded", title="Maya Jones cannot save to her home folder: hard quota exceeded",
    ticket="Maya Jones gets 'There is not enough space on the disk' saving to her home folder D:\\Homes\\mjones although the volume has 450 GB free. File Server Resource Manager enforces a 5 GB hard quota. "
           "Change management CHG-3322 approved 8 GB for Maya only. Give her exactly that, keep her quota a hard limit, do not change the 5 GB template (everybody else keeps 5 GB), and do not delete her "
           "files. You are on FS01.",
    setup=_setup_quota,
    tasks=[
        ("diagnose", "Read Maya's quota, its usage and the template", "Get-FsrmQuota -Path D:\\Homes\\mjones; Get-FsrmQuotaTemplate.", _qu_diag),
        ("exception", "Maya has her own 8 GB hard quota", "Set-FsrmQuota -Path D:\\Homes\\mjones -Size 8GB.", _qu_exc),
        ("save", "She now has room to save (at least 0.5 GB below the limit)", "Get-FsrmQuota -Path D:\\Homes\\mjones shows Usage well below Size.", _qu_save),
    ],
    constraints=[
        lambda s: yes(_h(s, "FS01")["fsrm"]["templates"]["5 GB Limit"]["size"] == 5 * GB and all(_q(s, u)["size"] == 5 * GB for u in ("jsmith", "agarcia")), "the template or somebody else's quota was changed"),
        lambda s: yes(all(f"{HOMES}\\mjones\\archive-{i}.pst" in _h(s, "FS01")["fs"] for i in range(3)), "Maya's files were deleted to make room"),
    ],
    limitations=["Quota usage is the sum of the files below the path; soft-limit notifications, quota thresholds/actions, file screens and auto-apply templates are not modelled."])


# ═════ 9. win-wsus-client-not-reporting ══════════════════════════════════════════════════════════════════════════════

WSUS_URL = "http://wsus01.corp.fixitlab.local:8530"
GPN = "WSUS Client Settings"
AU = WU_POLICY + "\\AU"


def _setup_wsus(state):
    world, win = prep(state, "ADMIN-WS01", ip="10.0.2.10", modules=("ActiveDirectory", "GroupPolicy"))
    add_host(win, "WSUS01", "10.0.1.50", "member")
    give_modules(win, "WSUS01", "UpdateServices")
    g = add_gpo(world, "{7A1B2C3D-0002-4000-8000-000000000002}", GPN, [f"{DOM}/Workstations"], {})
    wrong = "http://wsus-old.corp.fixitlab.local:8530"
    g["settings"] = [{"key": WU_POLICY + "\\WUServer", "value": wrong, "enabled": True, "category": "Administrative Templates", "scope": "computer", "reg": {"path": WU_POLICY, "name": "WUServer", "type": "String"}},
                     {"key": WU_POLICY + "\\WUStatusServer", "value": wrong, "enabled": True, "category": "Administrative Templates", "scope": "computer", "reg": {"path": WU_POLICY, "name": "WUStatusServer", "type": "String"}},
                     {"key": AU + "\\UseWUServer", "value": 1, "enabled": True, "category": "Administrative Templates", "scope": "computer", "reg": {"path": AU, "name": "UseWUServer", "type": "DWord"}}]
    m.gpupdate(world, "WS-ENG-04")
    t = win["clock"]
    win["wsus"] = {"url": WSUS_URL, "known": ["WS-ENG-04", "FS01", "WIN-SRV-APP01"], "reported": {"FS01": t - 3600, "WIN-SRV-APP01": t - 7200}}
    m.add_event(win, "WS-ENG-04", "System", 25, "Warning", "Microsoft-Windows-WindowsUpdateClient", "Windows Update failed to detect updates: error 0x80244022 contacting http://wsus-old.corp.fixitlab.local:8530.", ts=t - 2 * 3600)
    m.add_event(win, "WS-ENG-04", "System", 1, "Information", "ChangeManagement", "CHG-3299: WSUS moved from wsus-old to wsus01.corp.fixitlab.local:8530 on 2026-10-12; the GPO still points at the old server.", ts=t - 5 * 3600)


def _wsg(state):
    return next(g for g in WORLD(state)["group_policy"]["gpos"] if g["name"] == GPN)


def _ws_val(state, name):
    for st in _wsg(state)["settings"]:
        if st.get("reg") and st["reg"]["name"] == name:
            return st["value"]
    return None


def _wu_diag(state):
    win = W(state)
    return yes(any(e["kind"] in ("gpo_regvalue", "wsus_query") or (e["kind"] == "registry_read" and "windowsupdate" in str(e.get("path", ""))) for e in win["evidence"]),
               "look at the policy that delivers the WSUS address (Get-GPRegistryValue) and at what the client actually has (Get-ItemProperty on its WindowsUpdate policy key)")


def _wu_gpo(state):
    ok, why = _wu_diag(state)
    if not ok:
        return False, why
    return yes(str(_ws_val(state, "WUServer")).lower() == WSUS_URL and str(_ws_val(state, "WUStatusServer")).lower() == WSUS_URL, "the GPO still points the update server and the status server at the retired WSUS (both must be wsus01)")


def _wu_client(state):
    ok, why = _wu_gpo(state)
    if not ok:
        return False, why
    from .windows_ps_dir import wsus_url
    return yes(wsus_url(W(state), "WS-ENG-04").lower() == WSUS_URL, "the client has not applied the new policy yet (Invoke-GPUpdate -Computer WS-ENG-04 -Force)")


def _wu_report(state):
    ok, why = _wu_client(state)
    if not ok:
        return False, why
    return yes("WS-ENG-04" in W(state)["wsus"]["reported"], "the client has not reported to WSUS (UsoClient StartScan on the client)")


def _wu_verify(state):
    ok, why = _wu_report(state)
    if not ok:
        return False, why
    win = W(state)
    rep = win["wsus"]["reported"]["WS-ENG-04"]
    return yes(any(e["kind"] == "wsus_query" and e["at"] >= rep for e in win["evidence"]), "confirm on the WSUS server (Get-WsusComputer -NameIncludes WS-ENG) that WS-ENG-04 shows a recent report")


register(
    "win-wsus-client-not-reporting", title="WS-ENG-04 has not reported to WSUS since the server move",
    ticket="WS-ENG-04 (and every Engineering workstation) never shows up in WSUS since the WSUS server moved from wsus-old to wsus01. The 'WSUS Client Settings' GPO still points at the old name. "
           "Fix it in the GPO (not by editing the client's registry, which Group Policy would overwrite), refresh the client, make it scan, and confirm on the WSUS server that it reports. Leave "
           "the GPO linked and 'Use a WSUS server' enabled. You are on ADMIN-WS01 with remoting to the clients and servers.",
    setup=_setup_wsus,
    tasks=[
        ("diagnose", "Read the GPO's WSUS settings and the client's applied policy", "Get-GPRegistryValue -Name 'WSUS Client Settings' -Key 'HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate'; Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { Get-ItemProperty 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate' }.", _wu_diag),
        ("gpo", "The GPO points WUServer and WUStatusServer at wsus01", "Set-GPRegistryValue -Name 'WSUS Client Settings' -Key 'HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate' -ValueName WUServer -Type String -Value '" + WSUS_URL + "' (and WUStatusServer).", _wu_gpo),
        ("refresh", "WS-ENG-04 has applied the new policy", "Invoke-GPUpdate -Computer WS-ENG-04 -Force.", _wu_client),
        ("report", "The client scans and reports to WSUS", "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { UsoClient StartScan }.", _wu_report),
        ("verify", "WSUS shows WS-ENG-04 with a recent report", "Invoke-Command -ComputerName WSUS01 -ScriptBlock { Get-WsusComputer -NameIncludes WS-ENG }.", _wu_verify),
    ],
    constraints=[
        lambda s: yes(_wsg(s)["links"] and _wsg(s)["status"] == "Enabled" and _wsg(s).get("link_enabled", True), "the GPO was unlinked or disabled"),
        lambda s: yes(any(st.get("reg", {}).get("name") == "UseWUServer" and st["value"] in (1, "1") for st in _wsg(s)["settings"]), "'Use a WSUS server' was turned off (clients would go to Microsoft Update directly)"),
    ],
    limitations=["WSUS is a reporting list keyed by computer; approvals, update classifications, target groups and BITS downloads are not modelled. Registry-backed GPO settings reach a client when its policy is refreshed (gpupdate or restart)."])
