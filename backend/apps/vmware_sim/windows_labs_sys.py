"""Server administration labs: service dependency + logon account, share vs NTFS access, deny ACE, disk/event log triage, IIS binding, Windows Update."""

from __future__ import annotations

from . import windows_model as m
from .windows_labs import W, WORLD, add_dir, add_file, add_user, prep, register, seen, seen_event, yes

GB = 1 << 30


def _svc(name, display, status, startup, depends=None, logon="LocalSystem", **extra):
    d = {"name": name, "display": display, "status": status, "startup": startup, "depends_on": list(depends or []), "logon": logon}
    d.update(extra)
    return d


def _acl_hash(win, path):
    return repr(sorted((a["principal"].lower(), a["type"], a["rights"], bool(a.get("inherited"))) for a in win["acl"][path]["aces"]))


def _labvars(win):
    return win.setdefault("labvars", {})


# ═════ 9. service-dependency-failed ══════════════════════════════════════════════════════════════════════════════════

def _setup_service_dep(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    world["services"] += [
        _svc("FixitCache", "Fixit Cache Service", "stopped", "disabled", binary="C:\\Apps\\Fixit\\cache.exe"),
        _svc("FixitAppSvc", "Fixit Order Service", "stopped", "automatic", ["FixitCache"], logon=f"{m.NETBIOS}\\svc-fixit", binary="C:\\Apps\\Fixit\\order.exe"),
    ]
    add_user(world, "svc-fixit", "Fixit Service Account", ["Domain Users"], enabled=False, description="Disabled by quarterly access review (SEC-4411)", password_never_expires=True)
    t = win["clock"]
    for hrs in (2.0, 1.0):
        m.add_event(win, "WIN-SRV-APP01", "System", 7001, "Error", "Service Control Manager",
                    "The Fixit Order Service service depends on the Fixit Cache Service service which failed to start because of the following error: \n"
                    "The service cannot be started, either because it is disabled or because it has no enabled devices associated with it.", ts=t - hrs * 3600)
        m.add_event(win, "WIN-SRV-APP01", "System", 7000, "Error", "Service Control Manager",
                    "The Fixit Order Service service failed to start due to the following error: \nThe dependency service or group failed to start.", ts=t - hrs * 3600)


def _fs(state, name):
    return m.find_service(WORLD(state), "WIN-SRV-APP01", name)


def _dep_ok(state):
    return yes(_fs(state, "FixitCache")["startup"] != "disabled", "the service it depends on (FixitCache) is Disabled and can never start")


def _logon_ok(state):
    u = m.find_user(WORLD(state), "svc-fixit")
    return yes(u["enabled"] and not u["locked"], "the account the service logs on as (CORP\\svc-fixit) cannot log on: " + ("disabled" if not u["enabled"] else "locked out"))


register(
    "service-dependency-failed", title="The Fixit Order Service will not start",
    ticket="The order-processing service FixitAppSvc (Fixit Order Service) did not start after the maintenance window, and starting it by hand fails. The problem has more than one layer: "
           "the service has a dependency and runs as a dedicated domain account. Find every reason it fails and fix it without changing the account it runs as (least privilege: it "
           "must not run as LocalSystem) and without giving the account extra rights. You are on WIN-SRV-APP01; Active Directory cmdlets run on DC01.",
    setup=_setup_service_dep,
    tasks=[
        ("diagnose", "Read why the service fails: its dependencies and the System log",
         "Get-Service FixitAppSvc -RequiredServices, sc.exe qc FixitAppSvc and the Service Control Manager events 7000/7001/7038 in the System log.",
         lambda s: yes(any(e["kind"] == "service_query" and "fixit" in str(e.get("names", "")).lower() for e in W(s)["evidence"]) or seen_event(s, "WIN-SRV-APP01", 7001) or seen_event(s, "WIN-SRV-APP01", 7000),
                       "look at the service's dependencies and the System log first")),
        ("dependency", "The dependency service is no longer Disabled", "Set-Service -Name FixitCache -StartupType Manual (or Automatic).", _dep_ok),
        ("logon", "The service's logon account can log on",
         "After the dependency is fixed, starting the service fails with a logon failure (event 7038). Find why CORP\\svc-fixit cannot log on (Get-ADUser on DC01) and fix that.",
         lambda s: _logon_ok(s) if _dep_ok(s)[0] else (False, "fix the dependency first; the logon problem only shows after that")),
        ("running", "FixitAppSvc is running and set to start automatically", "Start-Service FixitAppSvc; Get-Service FixitAppSvc.",
         lambda s: (False, "fix the dependency and the logon account first") if not (_dep_ok(s)[0] and _logon_ok(s)[0]) else yes(
             _fs(s, "FixitAppSvc")["status"] == "running" and _fs(s, "FixitAppSvc")["startup"] == "automatic", "FixitAppSvc is not running yet")),
    ],
    constraints=[
        lambda s: yes(_fs(s, "FixitAppSvc")["logon"].lower() == f"{m.NETBIOS}\\svc-fixit".lower() and _fs(s, "FixitAppSvc")["depends_on"] == ["FixitCache"], "the service's logon account or dependency list was changed instead of repaired"),
        lambda s: yes(_fs(s, "FixitCache")["logon"] == "LocalSystem", "the cache service's logon account was changed"),
        lambda s: yes("Domain Admins" not in m.find_user(WORLD(s), "svc-fixit")["groups"], "the service account was given extra privileges"),
        lambda s: yes(all(x["status"] == "running" for x in WORLD(s)["services"] if x["name"] in ("RpcSs", "LanmanServer", "W32Time")), "an unrelated service was stopped"),
    ],
    limitations=["Service recovery actions, delayed start and per-service SID restrictions are not modelled; 'Log on as a service' right is assumed granted."])


# ═════ 10. smb-share-access-denied: share permission vs NTFS permission ══════════════════════════════════════════════

FIN = "D:\\Shares\\Finance"


def _setup_share(state):
    world, win = prep(state, "FS01", ip="10.0.1.20")
    add_user(world, "jsmith", "John Smith", ["Finance-RW"])
    add_user(world, "agarcia", "Ana Garcia", ["Finance-RO"])
    win["shares"]["Finance"] = {"host": "FS01", "path": FIN, "desc": "Finance team files", "perms": [{"account": "Everyone", "type": "Allow", "right": "Read"}]}
    win["acl"][FIN] = {"aces": [{"principal": "Finance-RW", "type": "Allow", "rights": "Modify"}, {"principal": "Finance-RO", "type": "Allow", "rights": "ReadAndExecute"},
                                {"principal": "BUILTIN\\Administrators", "type": "Allow", "rights": "FullControl"}]}
    add_dir(win, "FS01", "D:\\Shares")
    add_dir(win, "FS01", FIN)
    _labvars(win)["acl_hash"] = _acl_hash(win, FIN)
    m.add_event(win, "FS01", "Security", 5145, "Information", "Microsoft-Windows-Security-Auditing", "A network share object was checked to see whether client can be granted desired access.\n\nShare Name: \\\\*\\Finance\nAccess Request Information:\n\tAccesses: WriteData (or AddFile)\nAccess Check Results: -", ts=win["clock"] - 1800)


def _eff(state, sam):
    return m.effective_access(WORLD(state), sam, "Finance")


def _share_fixed(state):
    return yes(bool(_eff(state, "jsmith") & m.W), "jsmith's effective access to \\\\FS01\\Finance has no Write: the most restrictive of the share and NTFS permissions wins")


register(
    "smb-share-access-denied", title="jsmith can open Finance files but cannot save them",
    ticket="John Smith (member of Finance-RW) can read \\\\FS01\\Finance but gets 'Access is denied' when saving. The NTFS permissions look right: Finance-RW has Modify. Work out which layer "
           "denies the write (effective access is the intersection of the share permissions and the NTFS permissions), fix it with the least privilege that works, and make sure Ana Garcia "
           "(Finance-RO) can still only read. You are on FS01.",
    setup=_setup_share,
    tasks=[
        ("inspect", "Compare the share permissions with the NTFS permissions",
         "Get-SmbShareAccess -Name Finance and Get-Acl D:\\Shares\\Finance (or icacls).",
         lambda s: yes(seen(s, "share_access", name="finance") and seen(s, "acl", path=FIN), "read both the share permissions and the NTFS permissions first")),
        ("share_perm", "jsmith can write through the share", "Grant-SmbShareAccess -Name Finance -AccountName 'CORP\\Finance-RW' -AccessRight Change -Force.", _share_fixed),
        ("least_privilege", "Ana Garcia can still read but not write; Everyone is not given more than Read",
         "Check the result for both users. Do not fix this by giving Everyone Change or Full.",
         lambda s: (False, "jsmith still cannot write") if not _share_fixed(s)[0] else yes(
             bool(_eff(s, "agarcia") & m.R) and not (_eff(s, "agarcia") & m.W) and bool(_eff(s, "jsmith") & m.W), "Ana Garcia's access is wrong: she must read but not write")),
    ],
    constraints=[
        lambda s: yes(all(not (p["account"].lower() == "everyone" and p["right"] != "Read") for p in W(s)["shares"]["Finance"]["perms"]), "Everyone was given more than Read on the share"),
        lambda s: yes(_acl_hash(W(s), FIN) == _labvars(W(s))["acl_hash"], "the NTFS permissions were changed; the fault was at the share level"),
        lambda s: yes("Finance" in W(s)["shares"], "the share was removed"),
    ],
    limitations=["Share and NTFS permissions are evaluated for a user's current group membership (access-token refresh at next logon is not modelled)."])


# ═════ 11. ntfs-permissions-broken: explicit deny through a stale group ══════════════════════════════════════════════

PAY = "D:\\Shares\\HR\\Payroll"


def _setup_ntfs(state):
    world, win = prep(state, "FS01", ip="10.0.1.20")
    add_user(world, "mjones", "Maya Jones", ["HR-Staff", "Contractors"], description="Converted from contractor to employee in Sept (old group membership never removed)")
    add_user(world, "cwest", "Chris West", ["Contractors"])
    add_user(world, "hrlead", "Helen Reed", ["HR-Staff"])
    win["shares"]["Payroll"] = {"host": "FS01", "path": PAY, "desc": "HR payroll files", "perms": [{"account": "CORP\\HR-Staff", "type": "Allow", "right": "Change"},
                                                                                        {"account": "BUILTIN\\Administrators", "type": "Allow", "right": "Full"}]}
    win["acl"][PAY] = {"aces": [{"principal": "Contractors", "type": "Deny", "rights": "Write"}, {"principal": "HR-Staff", "type": "Allow", "rights": "Modify"},
                                {"principal": "BUILTIN\\Administrators", "type": "Allow", "rights": "FullControl"}]}
    for p in ("D:\\Shares", "D:\\Shares\\HR", PAY):
        add_dir(win, "FS01", p)
    v = _labvars(win)
    v["acl_hash"] = _acl_hash(win, PAY)
    v["share_perms"] = repr(win["shares"]["Payroll"]["perms"])


def _mj_write(state):
    return bool(m.effective_access(WORLD(state), "mjones", "Payroll") & m.W)


register(
    "ntfs-permissions-broken", title="mjones can open Payroll files but not save them",
    ticket="Maya Jones is an HR employee (HR-Staff has Modify on \\\\FS01\\Payroll) but she cannot save or create files there. The HR manager confirms the ACL is exactly what was designed: "
           "it deliberately denies Write to Contractors. Find the real cause (do not weaken the ACL) and fix it where it belongs. You are on FS01; Active Directory cmdlets run on DC01 "
           "(Invoke-Command -ComputerName DC01).",
    setup=_setup_ntfs,
    tasks=[
        ("read_acl_and_groups", "Read the folder's ACL and Maya's group membership",
         "icacls / Get-Acl on D:\\Shares\\HR\\Payroll, then Get-ADPrincipalGroupMembership mjones (on DC01).",
         lambda s: yes(seen(s, "acl", path=PAY) and (seen(s, "principal_groups", who="mjones") or seen(s, "ad_user", user="mjones") or seen(s, "net_user", user="mjones")), "read the ACL and Maya's group membership first")),
        ("remove_stale_group", "Maya Jones is no longer a member of Contractors", "A Deny ACE for a group beats Allow ACEs: remove the stale membership with Remove-ADGroupMember.",
         lambda s: yes(not m.is_member(WORLD(s), "mjones", "Contractors"), "mjones is still a member of Contractors")),
        ("can_write", "Maya can write to Payroll, other contractors still cannot, and the Deny entry is intact",
         "Confirm the result for Maya and for cwest (a current contractor).",
         lambda s: (False, "mjones still cannot write") if not _mj_write(s) else yes(
             not (m.effective_access(WORLD(s), "cwest", "Payroll") & m.W) and any(a["type"] == "Deny" and a["principal"] == "Contractors" for a in W(s)["acl"][PAY]["aces"]), "contractors must stay denied")),
    ],
    constraints=[
        lambda s: yes(_acl_hash(W(s), PAY) == _labvars(W(s))["acl_hash"], "the folder's ACL was changed; the ACL was correct"),
        lambda s: yes(repr(W(s)["shares"]["Payroll"]["perms"]) == _labvars(W(s))["share_perms"], "the share permissions were changed"),
        lambda s: yes(m.is_member(WORLD(s), "mjones", "HR-Staff") and m.is_member(WORLD(s), "cwest", "Contractors"), "a group membership that should not change was changed"),
    ],
    limitations=["ACL evaluation follows Windows' canonical order for the principals modelled; inheritance flags, ownership and claims-based rules are not."])


# ═════ 13. win-eventlog-disk-full ════════════════════════════════════════════════════════════════════════════════════

SEC_EVTX = "C:\\Windows\\System32\\winevt\\Logs\\Security.evtx"
IIS_DIR = "C:\\inetpub\\logs\\LogFiles\\W3SVC1"


def _setup_disk(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15", roles=("Web-Server",))
    world["services"].append(_svc("W3SVC", "World Wide Web Publishing Service", "running", "automatic", ["RpcSs"]))
    h = win["hosts"]["WIN-SRV-APP01"]
    h["volumes"] = [{"letter": "C:", "label": "Windows", "fs": "NTFS", "size_gb": 200, "base_used_gb": 90}, {"letter": "D:", "label": "Data", "fs": "NTFS", "size_gb": 500, "base_used_gb": 100}]
    for p in ("C:\\inetpub", "C:\\inetpub\\logs", "C:\\inetpub\\logs\\LogFiles", IIS_DIR, "C:\\Windows", "C:\\Windows\\System32", "C:\\Windows\\System32\\winevt", "C:\\Windows\\System32\\winevt\\Logs", "D:\\Archive"):
        add_dir(win, "WIN-SRV-APP01", p)
    import time
    for age in range(0, 150):
        day = time.strftime("%y%m%d", time.gmtime(win["clock"] - age * m.DAY))
        add_file(win, "WIN-SRV-APP01", f"{IIS_DIR}\\u_ex{day}.log", GB // 4, age_days=age)
    add_file(win, "WIN-SRV-APP01", SEC_EVTX, 64 * GB, age_days=0)
    add_file(win, "WIN-SRV-APP01", "C:\\Windows\\System32\\winevt\\Logs\\System.evtx", 20 << 20)
    add_file(win, "WIN-SRV-APP01", "C:\\Windows\\System32\\winevt\\Logs\\Application.evtx", 20 << 20)
    win["eventlog_cfg"]["WIN-SRV-APP01"] = {
        "Security": {"max": 64 * GB, "retention": True, "autobackup": False, "size": 64 * GB, "file": SEC_EVTX},
        "System": {"max": 20 << 20, "retention": False, "autobackup": False, "size": 20 << 20, "file": "C:\\Windows\\System32\\winevt\\Logs\\System.evtx"},
        "Application": {"max": 20 << 20, "retention": False, "autobackup": False, "size": 20 << 20, "file": "C:\\Windows\\System32\\winevt\\Logs\\Application.evtx"}}
    m.add_event(win, "WIN-SRV-APP01", "Security", 1104, "Information", "Microsoft-Windows-Eventlog", "The security log is now full.", ts=win["clock"] - 3 * 3600)
    m.add_event(win, "WIN-SRV-APP01", "Application", 1000, "Warning", "Application", "C: is almost out of disk space (4% free).", ts=win["clock"] - 3600)


def _hostd(state):
    return W(state)["hosts"]["WIN-SRV-APP01"]


def _free_c(state):
    return m.volume_free_gb(_hostd(state), "C:")


def _iis_logs(state):
    return [(k, v) for k, v in _hostd(state)["fs"].items() if k.startswith(IIS_DIR + "\\") and v["type"] == "file"]


def _retention_ok(state):
    logs = _iis_logs(state)
    clock = W(state)["clock"]
    old = [k for k, v in logs if clock - v["mtime"] > 30 * m.DAY]
    recent = [k for k, v in logs if clock - v["mtime"] <= 30 * m.DAY]
    if old:
        return False, f"{len(old)} IIS log files older than 30 days are still on C:"
    return yes(len(recent) >= 30, "recent IIS logs (the last 30 days) were deleted: retention policy keeps them")


def _seclog_ok(state):
    cfg = W(state)["eventlog_cfg"]["WIN-SRV-APP01"]["Security"]
    from .windows_ps_cmds import log_full
    exp = [e for e in W(state).get("log_exports", []) if e["log"] == "Security" and e["dest"].upper().startswith("D:") and e["events"] > 0]
    if not exp:
        return False, "the Security log has not been archived to D: yet (it is audit evidence)"
    if cfg["retention"] and not cfg["autobackup"]:
        return False, "the Security log is still set to 'do not overwrite events', so it will fill up again"
    return yes(not log_full(cfg), "the Security log is still full")


register(
    "win-eventlog-disk-full", title="C: on WIN-SRV-APP01 is almost full and the Security log stopped logging",
    ticket="WIN-SRV-APP01's C: drive is at 4% free and the application team reports failures writing files. The Security event log reports 'log is now full' (event 1104), which means auditing "
           "has stopped. Policy: keep 30 days of IIS logs on C:, the Security log is audit evidence and must be archived before it is trimmed or cleared, and the log must not fill up "
           "again. Find what is using the disk, fix it within policy and confirm. You are on WIN-SRV-APP01; D: has plenty of free space.",
    setup=_setup_disk,
    tasks=[
        ("find_usage", "Find what is using C: and check the event-log configuration",
         "Get-Volume, Get-ChildItem -Recurse | Sort-Object Length -Descending, and Get-WinEvent -ListLog Security (or wevtutil gl Security).",
         lambda s: yes(seen(s, "volume") and (seen(s, "eventlog_list") or seen_event(s, "WIN-SRV-APP01", 1104)), "check the volumes and the Security log configuration first")),
        ("iis_retention", "IIS logs older than 30 days are removed; the last 30 days are kept",
         "Get-ChildItem the W3SVC1 folder, filter by LastWriteTime older than 30 days and Remove-Item only those.", _retention_ok),
        ("archive_and_fix_log", "The Security log is archived to D: and reconfigured so it cannot fill up again",
         "wevtutil epl Security D:\\Archive\\Security.evtx first, then change retention (wevtutil sl Security /rt:false) and clear the log if it is still full.", _seclog_ok),
        ("healthy", "C: has at least 15% free, auditing is working again and IIS is running",
         "Check Get-Volume and the log mode again.",
         lambda s: (False, "finish the IIS retention and the Security log fix first") if not (_retention_ok(s)[0] and _seclog_ok(s)[0]) else yes(
             _free_c(s) >= 30 and (m.find_service(WORLD(s), "WIN-SRV-APP01", "W3SVC") or {}).get("status") == "running", f"C: has only {_free_c(s):.1f} GB free")),
    ],
    constraints=[
        lambda s: yes(not W(s).get("unarchived_loss"), "Security audit events were cleared or discarded before being archived"),
        lambda s: yes(not W(s).get("damage"), "system files were removed"),
        lambda s: yes(m.volume_free_gb(_hostd(s), "D:") >= 10, "D: was filled up"),
    ],
    limitations=["File sizes and free space are modelled in gigabytes from the file tree; compression, VSS shadow copies and NTFS metadata are not.",
                 "Event content is not stored in the log file; only its size, configuration and the events you query are modelled."])


# ═════ 14. win-iis-binding-conflict ═════════════════════════════════════════════════════════════════════════════════

INTRANET = "intranet.corp.fixitlab.local"


def _setup_iis(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15", roles=("Web-Server",))
    world["services"].append(_svc("W3SVC", "World Wide Web Publishing Service", "running", "automatic", ["RpcSs"]))
    win["iis"]["pools"] = [{"name": "DefaultAppPool", "state": "Started"}, {"name": "IntranetPool", "state": "Stopped"}]
    win["iis"]["sites"] = [
        {"name": "Default Web Site", "id": 1, "state": "Started", "path": "C:\\inetpub\\wwwroot", "pool": "DefaultAppPool", "content": "Default Web Site",
         "bindings": [{"protocol": "http", "ip": "*", "port": 80, "host": ""}]},
        {"name": "Intranet", "id": 2, "state": "Stopped", "path": "C:\\inetpub\\intranet", "pool": "IntranetPool", "content": "Intranet",
         "bindings": [{"protocol": "http", "ip": "*", "port": 80, "host": ""}]}]
    win["dns"]["zones"][m.DOMAIN] = {"type": "Primary", "ds": True, "dynamic": "Secure", "aging": {"enabled": False, "refresh_h": 168, "norefresh_h": 168, "avail": 0}, "serial": 3,
                                     "secure_secondaries": "NoTransfer", "secondary_servers": [], "notify": "NoNotify", "notify_servers": [],
                                     "records": [{"name": "intranet", "type": "A", "data": "10.0.1.15", "ttl": 3600, "ts": 0}]}
    t = win["clock"]
    m.add_event(win, "WIN-SRV-APP01", "System", 7036, "Information", "Service Control Manager", "The World Wide Web Publishing Service service entered the running state.", ts=t - 4 * 3600)
    m.add_event(win, "WIN-SRV-APP01", "Application", 1004, "Warning", "W3SVC-WP", "The site 'Intranet' could not be started: another site already uses the binding http *:80:.", ts=t - 1800)


def _sites(state):
    return W(state)["iis"]["sites"]


def _unique_bindings(state):
    seen_b = {}
    for s in _sites(state):
        for b in s["bindings"]:
            k = (b["protocol"], b["port"], b["host"].lower(), b["ip"])
            if k in seen_b and seen_b[k] != s["name"]:
                return False, f"sites '{seen_b[k]}' and '{s['name']}' have the same binding http {b['ip']}:{b['port']}:{b['host']}"
            seen_b[k] = s["name"]
    intr = m.iis_site(W(state), "Intranet")
    return yes(any(b["host"].lower() == INTRANET for b in intr["bindings"]), f"the Intranet site must answer for {INTRANET}")


register(
    "win-iis-binding-conflict", title="The Intranet site will not start",
    ticket="The Intranet website on WIN-SRV-APP01 is stopped and will not start; users of http://intranet.corp.fixitlab.local see the Default Web Site instead (or nothing). Find out why, fix the "
           "binding so both sites coexist on port 80, start what needs starting, and prove both sites answer correctly. You are on WIN-SRV-APP01.",
    setup=_setup_iis,
    tasks=[
        ("look", "Look at the sites, their bindings and the application pools", "Get-Website, Get-WebBinding and Get-WebAppPoolState -Name IntranetPool.",
         lambda s: yes(seen(s, "iis_query") and seen(s, "iis_bindings_query"), "look at the sites and their bindings first")),
        ("unique_binding", "No two sites share a binding and Intranet answers for intranet.corp.fixitlab.local",
         "Give the Intranet site a host header: Set-WebBinding -Name Intranet -BindingInformation '*:80:' -PropertyName HostHeader -Value intranet.corp.fixitlab.local.", _unique_bindings),
        ("start", "The Intranet application pool and the Intranet site are both started", "Start-WebAppPool IntranetPool; Start-Website Intranet.",
         lambda s: (False, "fix the binding conflict first") if not _unique_bindings(s)[0] else yes(
             m.iis_site(W(s), "Intranet")["state"] == "Started" and m.iis_pool(W(s), "IntranetPool")["state"] == "Started", "the Intranet site or its application pool is still stopped")),
        ("verify", "Both sites answer correctly: the intranet name serves Intranet, the server address serves the Default Web Site",
         "Invoke-WebRequest -UseBasicParsing http://intranet.corp.fixitlab.local/ and http://10.0.1.15/.",
         lambda s: (False, "start the site and pool first") if not (m.iis_site(W(s), "Intranet")["state"] == "Started" and m.iis_pool(W(s), "IntranetPool")["state"] == "Started" and _unique_bindings(s)[0]) else yes(
             m.http_get(WORLD(s), f"http://{INTRANET}/") == (200, "Intranet") and m.http_get(WORLD(s), "http://10.0.1.15/") == (200, "Default Web Site"), "the two URLs do not each serve the right site")),
    ],
    constraints=[
        lambda s: yes(m.iis_site(W(s), "Default Web Site")["state"] == "Started" and any(b["port"] == 80 and b["host"] == "" for b in m.iis_site(W(s), "Default Web Site")["bindings"]),
                      "the Default Web Site was stopped or its binding changed"),
        lambda s: yes({x["name"] for x in _sites(s)} == {"Default Web Site", "Intranet"} and len(W(s)["iis"]["pools"]) == 2, "a site or application pool was removed"),
    ],
    limitations=["Only HTTP bindings are modelled (no certificates or SNI); request routing is by port and Host header; the HTTP.sys URL ACLs and failed-request tracing are not."])


# ═════ 15. windows-update-stuck ═════════════════════════════════════════════════════════════════════════════════════

def _setup_wu(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    world["updates"] = [u for u in world["updates"] if u["kb"] != "KB5034123"]
    world["updates"].append({"kb": "KB5034123", "title": "2026-10 Cumulative Update for Windows Server 2022", "status": "failed", "severity": "Critical", "reboot_required": True, "error_code": "0x80073712"})
    world["services"].append(_svc("bits", "Background Intelligent Transfer Service", "running", "manual", ["RpcSs"]))
    win["dism"] = {"store_corrupt": True, "sfc_dirty": True}
    for p in ("C:\\Windows", "C:\\Windows\\SoftwareDistribution", "C:\\Windows\\SoftwareDistribution\\Download"):
        add_dir(win, "WIN-SRV-APP01", p)
    add_file(win, "WIN-SRV-APP01", "C:\\Windows\\SoftwareDistribution\\Download\\kb5034123.cab", 600 << 20, age_days=3)
    t = win["clock"]
    for hrs in (20, 6):
        m.add_event(win, "WIN-SRV-APP01", "System", 20, "Error", "Microsoft-Windows-WindowsUpdateClient",
                    "Installation Failure: Windows failed to install the following update with error 0x80073712: 2026-10 Cumulative Update for Windows Server 2022 (KB5034123).", ts=t - hrs * 3600)


def _upd(state):
    return next(u for u in WORLD(state)["updates"] if u["kb"] == "KB5034123")


register(
    "windows-update-stuck", title="The October cumulative update keeps failing with 0x80073712",
    ticket="KB5034123 (the October cumulative update) fails on WIN-SRV-APP01 every time with error 0x80073712 (ERROR_SXS_COMPONENT_STORE_CORRUPT: a file the servicing stack needs is missing or damaged). "
           "Repair the cause rather than hiding the update, and get the update installed. The Windows Update service must stay enabled. The PSWindowsUpdate module is installed on this server. You are "
           "on WIN-SRV-APP01.",
    setup=_setup_wu,
    tasks=[
        ("diagnose", "Confirm the failure and check the component store", "Get-WUHistory, then dism /online /cleanup-image /scanhealth (or /checkhealth).",
         lambda s: yes(seen(s, "wu_history") or W(s)["dism"].get("scanned") or W(s)["dism"].get("checked"), "check the update history or the component store first")),
        ("repair_store", "The component store is repaired", "dism /online /cleanup-image /restorehealth (renaming SoftwareDistribution does not touch the component store).",
         lambda s: yes(not W(s)["dism"].get("store_corrupt"), "the component store is still corrupt")),
        ("sfc", "System File Checker has repaired the remaining system files", "Run sfc /scannow after DISM has repaired the store.", lambda s: yes(W(s)["dism"].get("sfc_fixed"), "sfc /scannow has not repaired the system files yet (run it after the DISM repair)")),
        ("installed", "KB5034123 installs successfully", "Install-WindowsUpdate -KBArticleID KB5034123 -AcceptAll -IgnoreReboot.",
         lambda s: (False, "repair the component store and run sfc first") if not (not W(s)["dism"].get("store_corrupt") and W(s)["dism"].get("sfc_fixed")) else yes(_upd(s)["status"] == "installed", "KB5034123 is still " + _upd(s)["status"])),
    ],
    constraints=[
        lambda s: yes((m.find_service(WORLD(s), "WIN-SRV-APP01", "wuauserv") or {}).get("startup") != "disabled", "the Windows Update service was disabled"),
        lambda s: yes(not W(s).get("damage"), "system files were deleted"),
    ],
    limitations=["DISM /RestoreHealth is assumed able to reach Windows Update as its source; offline repair sources are not modelled. Install-WindowsUpdate is the PSWindowsUpdate module cmdlet, not built in to Windows."])
