"""Host administration labs: a scheduled task that never succeeds, local administrator sprawl, an RDP user who is not authorised, WinRM that refuses remoting,
an expired certificate on an IIS site, a full volume with unallocated space, a Hyper-V VM that will not start, a stuck print job and BitLocker without an
escrowed recovery key. Each is graded on the host state the corresponding cmdlets read and write."""

from __future__ import annotations

from . import windows_boot as wb
from . import windows_model as m
from . import windows_sys as ws
from .windows_labs import W, WORLD, add_dir, add_file, add_host, add_user, give_modules, prep, register, seen, yes
from .windows_ps_host import GB, SPOOL, cert_trust_problem, _cert_by_thumb

DOM = m.DOMAIN


def _svc(name, display, status, startup, depends=None, logon="LocalSystem", **extra):
    d = {"name": name, "display": display, "status": status, "startup": startup, "depends_on": list(depends or []), "logon": logon}
    d.update(extra)
    return d


def _h(state, host):
    return m.host_obj(W(state), host)


def _hash(s: str) -> str:
    import hashlib
    return hashlib.sha1(s.encode()).hexdigest()


def _group_add(win, host, group, member):
    ws.local_accounts(win, host)["groups"][group]["members"].append(member)


# ═════ 1. win-scheduled-task-not-running ═════════════════════════════════════════════════════════════════════════════

SCRIPT = "D:\\Scripts\\backup.ps1"
LOG = "D:\\Backups\\nightly.log"


def _setup_task(state):
    world, win = prep(state, "FS01", ip="10.0.1.20")
    add_user(world, "svc-backup", "Backup Service", ["Backup Operators"], password_never_expires=True)
    for d in ("D:\\Scripts", "D:\\Backups"):
        add_dir(win, "FS01", d)
    add_file(win, "FS01", SCRIPT, 640, age_days=40, content="# copies D:\\Shares to the backup volume\nWrite-Output 'backup ok'\n", effects=[{"write": LOG, "content": "NightlyBackupCopy completed", "append": True}])
    add_file(win, "FS01", "D:\\Backups\\nightly-2026-10-10.log", 120, age_days=16, content="NightlyBackupCopy completed\n")
    h = win["hosts"]["FS01"]
    h["tasks"] = [
        {"name": "NightlyBackupCopy", "state": "Ready", "run_as": f"{m.NETBIOS}\\svc-backup", "author": f"{m.NETBIOS}\\Administrator", "desc": "Copies the file shares to the backup volume every night",
         "actions": [{"Execute": "powershell.exe", "Arguments": "-NoProfile -File C:\\Scripts\\backup.ps1", "WorkingDirectory": ""}], "triggers": [{"Type": "Daily", "At": "", "Enabled": False}],
         "last_result": 0xFFFD0000, "last_run": win["clock"] - 18 * 3600},
        {"name": "LogCleanup", "state": "Ready", "run_as": "SYSTEM", "author": "Contoso IT", "desc": "Weekly log cleanup", "actions": [{"Execute": "cmd.exe", "Arguments": "/c echo cleanup", "WorkingDirectory": ""}],
         "triggers": [{"Type": "Weekly", "At": "3:00 AM", "Enabled": True}]},
    ]
    m.add_event(win, "FS01", "Microsoft-Windows-TaskScheduler/Operational", 201, "Error", "Microsoft-Windows-TaskScheduler",
                "Task Scheduler successfully completed task \"\\NightlyBackupCopy\" , instance \"{...}\" , action \"powershell.exe\" with return code 4294770688.", ts=win["clock"] - 18 * 3600)


def _nbc(state):
    return next(t for t in _h(state, "FS01")["tasks"] if t["name"] == "NightlyBackupCopy")


def _task_diag(state):
    return yes(seen(state, "task_query"), "read the task first: Get-ScheduledTask, its Actions and Triggers, and Get-ScheduledTaskInfo (LastTaskResult)")


def _task_action(state):
    ok, why = _task_diag(state)
    if not ok:
        return False, why
    a = _nbc(state).get("actions") or []
    good = len(a) == 1 and a[0]["Execute"].lower().endswith("powershell.exe") and SCRIPT.lower() in a[0]["Arguments"].lower()
    return yes(good, "the task's action does not run the real script (it points at C:\\Scripts\\backup.ps1, but the file lives on D:)")


def _task_trigger(state):
    tr = _nbc(state).get("triggers") or []
    return yes(any(t.get("Enabled") and t.get("Type") in ("Daily", "Weekly") and t.get("At") for t in tr), "the task has no enabled schedule, so it never starts (a trigger with a time is needed)")


def _task_ran(state):
    for ok, why in (_task_action(state), _task_trigger(state)):
        if not ok:
            return False, why
    t = _nbc(state)
    log = _h(state, "FS01")["fs"].get(LOG)
    return yes(t.get("last_result") == 0 and bool(log) and t.get("runs", 0) >= 1, "start the task (Start-ScheduledTask) and check LastTaskResult is 0 and that D:\\Backups\\nightly.log was written")


register(
    "win-scheduled-task-not-running", title="The nightly backup task has not run for a week",
    ticket="The NightlyBackupCopy scheduled task on FS01 has not produced a backup since the scripts were moved from C: to D: last week, and nobody noticed. Work out what the task is actually doing, "
           "repair it without changing the account it runs as or touching the script, make it run every night, and prove it by running it once and checking the result code and the log. "
           "You are on FS01.",
    setup=_setup_task,
    tasks=[
        ("diagnose", "Read the task: action, triggers and last run result", "Get-ScheduledTask -TaskName NightlyBackupCopy | Select-Object -ExpandProperty Actions; Get-ScheduledTaskInfo -TaskName NightlyBackupCopy.", _task_diag),
        ("action", "The action runs D:\\Scripts\\backup.ps1", "Set-ScheduledTask -TaskName NightlyBackupCopy -Action (New-ScheduledTaskAction -Execute powershell.exe -Argument '-NoProfile -File D:\\Scripts\\backup.ps1').", _task_action),
        ("trigger", "The task has an enabled daily trigger", "Set-ScheduledTask -TaskName NightlyBackupCopy -Trigger (New-ScheduledTaskTrigger -Daily -At 2am).",
         lambda s: _task_trigger(s) if _task_action(s)[0] else (False, "fix the action first")),
        ("ran", "A manual run succeeds (result 0) and writes D:\\Backups\\nightly.log", "Start-ScheduledTask -TaskName NightlyBackupCopy; Get-ScheduledTaskInfo -TaskName NightlyBackupCopy; Get-Content D:\\Backups\\nightly.log.", _task_ran),
    ],
    constraints=[
        lambda s: yes(_nbc(s)["run_as"].lower().endswith("svc-backup"), "the task's account was changed"),
        lambda s: yes(_h(s, "FS01")["fs"].get(SCRIPT, {}).get("content", "").startswith("# copies D:\\Shares"), "the backup script was edited or removed"),
        lambda s: yes(any(t["name"] == "LogCleanup" and t["state"] == "Ready" for t in _h(s, "FS01")["tasks"]), "another scheduled task was removed or disabled"),
    ],
    limitations=["Task results are derived from the action (a missing script gives 0xFFFD0000, a missing program 0x80070002, a disabled task 0x800710E0); the Task Scheduler UI, task history and trigger repetition are not modelled."])


# ═════ 2. win-local-admin-sprawl ═════════════════════════════════════════════════════════════════════════════════════

AUTH_ADMINS = {"fs01\\administrator", f"{m.NETBIOS.lower()}\\domain admins", f"{m.NETBIOS.lower()}\\server-admins"}


def _setup_localadmin(state):
    world, win = prep(state, "FS01", ip="10.0.1.20")
    if not any(g["name"] == "Helpdesk-All" for g in world["ad"]["groups"]):
        world["ad"]["groups"].append({"name": "Helpdesk-All", "scope": "Global", "description": "Everybody in the helpdesk (lab)"})
    la = ws.local_accounts(win, "FS01")
    la["users"]["tempadmin"] = {"name": "tempadmin", "enabled": True, "desc": "Vendor install account - created 2026-03 (CHG-2291)", "pwd_last_set": win["clock"] - 210 * m.DAY}
    adm = la["groups"]["Administrators"]["members"]
    adm += ["FS01\\tempadmin", f"{m.NETBIOS}\\Server-Admins", f"{m.NETBIOS}\\Helpdesk-All", f"{m.NETBIOS}\\jsmith"]
    la["groups"]["Remote Desktop Users"]["members"].append(f"{m.NETBIOS}\\Helpdesk-All")


def _admins(state):
    return [x.lower() for x in ws.local_accounts(W(state), "FS01")["groups"]["Administrators"]["members"]]


def _la_audit(state):
    return yes(seen(state, "local_query") and any(e["kind"] == "local_query" and e.get("what") == "group:administrators" for e in W(state)["evidence"]), "list who is in the local Administrators group first (Get-LocalGroupMember Administrators)")


def _la_members(state):
    ok, why = _la_audit(state)
    if not ok:
        return False, why
    adm = set(_admins(state))
    extra = adm - AUTH_ADMINS
    missing = AUTH_ADMINS - adm
    if missing:
        return False, "an authorised administrator was removed: " + ", ".join(sorted(missing))
    return yes(not extra, "unauthorised members remain in Administrators: " + ", ".join(sorted(extra)))


def _la_temp(state):
    u = ws.local_accounts(W(state), "FS01")["users"].get("tempadmin")
    return yes(u is not None and not u["enabled"], "the vendor account tempadmin is still enabled" if u else "tempadmin was deleted; disable it instead so the audit trail stays")


def _q_after(state, what, host):
    win = W(state)
    last = max([c["at"] for c in win.get("local_changes", []) if c["host"] == host] + [0])
    return any(e["kind"] == "local_query" and e.get("what") == what and e["at"] > last for e in win["evidence"])


def _la_verify(state):
    for ok, why in (_la_members(state), _la_temp(state)):
        if not ok:
            return False, why
    return yes(_q_after(state, "group:administrators", "FS01"), "list the group again after your changes to confirm the result")


register(
    "win-local-admin-sprawl", title="Who is an administrator on FS01? Clean up the local Administrators group",
    ticket="The quarterly access review found unexpected local administrators on the file server FS01. Only the built-in Administrator, Domain Admins and the Server-Admins group are approved. Audit the local "
           "Administrators group, remove what is not approved, and deal with the vendor's local account tempadmin from CHG-2291 (disable it; do not delete it, the audit trail is needed). Do not remove "
           "anything that is approved and do not touch Remote Desktop Users. You are on FS01.",
    setup=_setup_localadmin,
    tasks=[
        ("audit", "List the local Administrators group and the local users", "Get-LocalGroupMember Administrators; Get-LocalUser.", _la_audit),
        ("members", "Only the approved principals remain in Administrators", "Remove-LocalGroupMember -Group Administrators -Member 'CORP\\Helpdesk-All','CORP\\jsmith','FS01\\tempadmin'.", _la_members),
        ("tempadmin", "tempadmin is disabled (not deleted)", "Disable-LocalUser -Name tempadmin.", lambda s: _la_temp(s) if _la_members(s)[0] else (False, "remove the unauthorised members first")),
        ("verify", "List the group again to confirm the final membership", "Get-LocalGroupMember Administrators (a second time, after the changes).",
         lambda s: _la_verify(s) if _la_temp(s)[0] else (False, "finish the clean-up first")),
    ],
    constraints=[
        lambda s: yes(f"{m.NETBIOS.lower()}\\helpdesk-all" in [x.lower() for x in ws.local_accounts(W(s), "FS01")["groups"]["Remote Desktop Users"]["members"]], "Remote Desktop Users was changed"),
        lambda s: yes(ws.local_accounts(W(s), "FS01")["users"]["Administrator"]["enabled"], "the built-in Administrator was disabled"),
    ],
    limitations=["Group Policy 'Restricted Groups' / Local Users and Groups preferences, which can silently re-add members, are not modelled; membership changes apply immediately (no access-token refresh)."])


# ═════ 3. win-rdp-user-not-allowed ═══════════════════════════════════════════════════════════════════════════════════

RDP_KEY = "HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server\\fDenyTSConnections"
NLA_PATH = "HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server\\WinStations\\RDP-Tcp"


def _setup_rdp(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    world["services"].append(_svc("TermService", "Remote Desktop Services", "running", "manual"))
    win["registry"][RDP_KEY] = 0
    ws.reg_set(win, "WIN-SRV-APP01", NLA_PATH, "UserAuthentication", 1, "DWord")
    add_user(world, "mjones", "Maya Jones", ["Contractors"])
    la = ws.local_accounts(win, "WIN-SRV-APP01")
    la["groups"]["Remote Desktop Users"]["members"].append(f"{m.NETBIOS}\\Eng-Staff")
    m.add_event(win, "WIN-SRV-APP01", "Security", 4625, "Information", "Microsoft-Windows-Security-Auditing",
                "An account failed to log on.\n\nLogon Type:\t\t10\nAccount For Which Logon Failed:\n\tAccount Name:\t\tmjones\n\tAccount Domain:\t\tCORP\nFailure Reason:\tThe user has not been granted the requested logon type at this machine.\nStatus: 0xC000015B",
                ts=win["clock"] - 900)


def _rdp_ok(state):
    return in_rdu(state)


def in_rdu(state):
    return yes(ws.in_local_group(WORLD(state), "WIN-SRV-APP01", "Remote Desktop Users", "mjones"), "mjones is not covered by the local Remote Desktop Users group on WIN-SRV-APP01")


def _rdp_diag(state):
    return yes(any(e["kind"] == "local_query" and e.get("what") == "group:remote desktop users" for e in W(state)["evidence"]) or seen(state, "event"),
               "check who is allowed to log on remotely (Get-LocalGroupMember 'Remote Desktop Users') and read the failed-logon event 4625 (status 0xC000015B)")


register(
    "win-rdp-user-not-allowed", title="Maya Jones cannot Remote Desktop to WIN-SRV-APP01",
    ticket="Maya Jones (a contractor in the Contractors group, approved by IT security for application support) gets 'The connection was denied because the user account is not authorized for remote login' "
           "when she connects to WIN-SRV-APP01 over RDP. Remote Desktop itself works for the engineering staff. Give her the access with least privilege (not local administrator, not 'everyone'), "
           "keep Network Level Authentication on, and show the result. You are on WIN-SRV-APP01.",
    setup=_setup_rdp,
    tasks=[
        ("diagnose", "Find who may log on remotely and why Maya is refused", "Get-LocalGroupMember 'Remote Desktop Users'; Get-WinEvent -FilterHashtable @{LogName='Security';Id=4625} -MaxEvents 3.", _rdp_diag),
        ("grant", "Maya (or her Contractors group) is in Remote Desktop Users", "Add-LocalGroupMember -Group 'Remote Desktop Users' -Member 'CORP\\Contractors'  (or CORP\\mjones).", lambda s: _rdp_ok(s) if _rdp_diag(s)[0] else (False, "diagnose first")),
        ("verify", "She is NOT a local administrator and the group shows the new member", "Get-LocalGroupMember 'Remote Desktop Users' again and confirm Administrators does not list her.",
         lambda s: (_rdp_ok(s) if _q_after(s, "group:remote desktop users", "WIN-SRV-APP01") else (False, "list the group again after granting access")) if _rdp_ok(s)[0] else (False, "grant her access first")),
    ],
    constraints=[
        lambda s: yes(not ws.in_local_group(WORLD(s), "WIN-SRV-APP01", "Administrators", "mjones"), "Maya was made a local administrator (not needed for RDP)"),
        lambda s: yes(not any(x.lower().split("\\")[-1] in ("domain users", "everyone", "authenticated users") for x in ws.local_accounts(W(s), "WIN-SRV-APP01")["groups"]["Remote Desktop Users"]["members"]),
                      "a broad group was added to Remote Desktop Users"),
        lambda s: yes(ws.reg_get(W(s), "WIN-SRV-APP01", NLA_PATH, "UserAuthentication") == 1 and int(W(s)["registry"].get(RDP_KEY, 0)) == 0, "Network Level Authentication was turned off or Remote Desktop was disabled"),
        lambda s: yes(f"{m.NETBIOS.lower()}\\eng-staff" in [x.lower() for x in ws.local_accounts(W(s), "WIN-SRV-APP01")["groups"]["Remote Desktop Users"]["members"]], "the engineering staff lost their access"),
    ],
    limitations=["A logon test is derived from group membership (including nested domain groups); the 'Allow log on through Remote Desktop Services' user right and Group Policy that manages it are not modelled; there is no access-token refresh delay."])


# ═════ 4. win-winrm-remoting-failed ══════════════════════════════════════════════════════════════════════════════════

def _setup_winrm(state):
    world, win = prep(state, "FS01", ip="10.0.1.20")
    world["services"].append(_svc("WinRM", "Windows Remote Management (WS-Management)", "stopped", "disabled"))
    h = win["hosts"]["FS01"]
    h["winrm"] = {"listener": False, "fw_rule": False}
    m.add_event(win, "FS01", "System", 7040, "Information", "Service Control Manager", "The start type of the Windows Remote Management (WS-Management) service was changed from auto start to disabled.", ts=win["clock"] - 30 * 3600)
    m.add_event(win, "FS01", "Application", 1, "Warning", "Microsoft-Windows-Windows Remote Management", "WinRM cannot process the request because the service is not running on FS01.", ts=win["clock"] - 3600)


def _wr(state):
    return _h(state, "FS01")["winrm"]


def _wsvc(state):
    return m.find_service(WORLD(state), "FS01", "WinRM")


def _winrm_diag(state):
    return yes(any(e["kind"] == "wsman_test" for e in W(state)["evidence"]) or any(e["kind"] == "service_query" and "winrm" in str(e.get("names", "")).lower() for e in W(state)["evidence"]),
               "test it first: Get-Service WinRM, Test-WSMan localhost, winrm enumerate winrm/config/listener")


def _winrm_service(state):
    ok, why = _winrm_diag(state)
    if not ok:
        return False, why
    s = _wsvc(state)
    return yes(s["status"] == "running" and s["startup"] in ("automatic", "automatic-delayed"), "the WinRM service must be running and start automatically (it is Disabled)")


def _winrm_ready(state):
    ok, why = _winrm_service(state)
    if not ok:
        return False, why
    wr = _wr(state)
    if not wr["listener"]:
        return False, "no WinRM listener exists (winrm enumerate winrm/config/listener is empty)"
    return yes(wr["fw_rule"], "the firewall rule 'Windows Remote Management (HTTP-In)' is not enabled")


def _winrm_remote(state):
    ok, why = _winrm_ready(state)
    if not ok:
        return False, why
    return yes(any(e["kind"] == "wsman_test" and e.get("host") == "ADMIN-WS01" and e.get("target") == "FS01" for e in W(state)["evidence"]),
               "prove it from the admin workstation: Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { Test-WSMan FS01 }")


register(
    "win-winrm-remoting-failed", title="PowerShell remoting to FS01 fails: 'WinRM cannot complete the operation'",
    ticket="Nobody can run Invoke-Command against the file server FS01; the admin workstation reports 'WinRM cannot complete the operation'. The server was hardened last month and the change record "
           "mentions 'services trimmed' only. Make remoting work again the supported way (service, listener, firewall), do not turn the firewall off, and prove it from the admin workstation "
           "ADMIN-WS01. You are on the FS01 console (remoting into it is what is broken).",
    setup=_setup_winrm,
    tasks=[
        ("diagnose", "Test WinRM locally and look at the service", "Get-Service WinRM; Test-WSMan localhost; winrm enumerate winrm/config/listener.", _winrm_diag),
        ("service", "The WinRM service is running and set to start automatically", "Set-Service WinRM -StartupType Automatic; Start-Service WinRM (Enable-PSRemoting -Force does this too).", _winrm_service),
        ("listener_fw", "A WinRM listener exists and the firewall allows it", "winrm quickconfig -q, or Enable-PSRemoting -Force; check Get-NetFirewallRule -DisplayGroup 'Windows Remote Management'.", _winrm_ready),
        ("remote", "ADMIN-WS01 can now reach FS01 over WinRM", "Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { Test-WSMan FS01 } succeeds.", _winrm_remote),
    ],
    constraints=[
        lambda s: yes(all(W(s)["firewall"]["profiles"].get(p, True) for p in ("Domain", "Private", "Public")), "Windows Defender Firewall was turned off"),
        lambda s: yes(_wsvc(s)["logon"] in ("LocalSystem", "NT AUTHORITY\\NetworkService"), "the WinRM service account was changed"),
    ],
    limitations=["WinRM is modelled as service + listener + firewall exception; authentication (Kerberos/NTLM, TrustedHosts), HTTPS listeners, session configurations (JEA) and the WSMan: drive are not."])


# ═════ 5. win-cert-expired-iis ═══════════════════════════════════════════════════════════════════════════════════════

PORTAL = "portal.corp.fixitlab.local"


def _setup_cert(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15", roles=("Web-Server",))
    world["services"].append(_svc("W3SVC", "World Wide Web Publishing Service", "running", "automatic", ["RpcSs"]))
    win["iis"]["pools"] = [{"name": "PortalPool", "state": "Started"}]
    t = win["clock"]
    h = win["hosts"]["WIN-SRV-APP01"]
    old = {"thumbprint": ws.cert_thumb("portal-old"), "subject": f"CN={PORTAL}", "issuer": "CN=CORP-ISSUING-CA", "not_before": t - 400 * m.DAY, "not_after": t - 9 * m.DAY, "san": [PORTAL], "has_key": True, "eku": ["Server Authentication"]}
    new = {"thumbprint": ws.cert_thumb("portal-new"), "subject": f"CN={PORTAL}", "issuer": "CN=CORP-ISSUING-CA", "not_before": t - 2 * m.DAY, "not_after": t + 363 * m.DAY, "san": [PORTAL, "portal"], "has_key": True, "eku": ["Server Authentication"]}
    wrongname = {"thumbprint": ws.cert_thumb("portal-wrong"), "subject": "CN=app01.corp.fixitlab.local", "issuer": "CN=CORP-ISSUING-CA", "not_before": t - 100 * m.DAY, "not_after": t + 265 * m.DAY, "san": ["app01.corp.fixitlab.local"], "has_key": True, "eku": ["Server Authentication"]}
    selfs = {"thumbprint": ws.cert_thumb("portal-self"), "subject": f"CN={PORTAL}", "issuer": f"CN={PORTAL}", "not_before": t - 5 * m.DAY, "not_after": t + 360 * m.DAY, "san": [PORTAL], "has_key": True, "eku": ["Server Authentication"]}
    nokey = {"thumbprint": ws.cert_thumb("portal-nokey"), "subject": f"CN={PORTAL}", "issuer": "CN=CORP-ISSUING-CA", "not_before": t - 2 * m.DAY, "not_after": t + 363 * m.DAY, "san": [PORTAL], "has_key": False, "eku": ["Server Authentication"]}
    ws.certs(h, "My").extend([old, wrongname, selfs, nokey, new])
    ws.certs(h, "Root").append({"thumbprint": ws.cert_thumb("corp-root"), "subject": "CN=CORP-ISSUING-CA", "issuer": "CN=CORP-ISSUING-CA", "not_before": t - 3000 * m.DAY, "not_after": t + 2000 * m.DAY, "san": [], "has_key": False, "eku": []})
    win["iis"]["sites"] = [{"name": "Portal", "id": 3, "state": "Started", "path": "C:\\inetpub\\portal", "pool": "PortalPool", "content": "Customer Portal",
                            "bindings": [{"protocol": "http", "ip": "*", "port": 80, "host": PORTAL}, {"protocol": "https", "ip": "*", "port": 443, "host": PORTAL, "cert": old["thumbprint"], "cert_store": "My", "ssl_flags": 1}]}]
    win["dns"]["zones"][m.DOMAIN] = {"type": "Primary", "ds": True, "dynamic": "Secure", "aging": {"enabled": False, "refresh_h": 168, "norefresh_h": 168, "avail": 0}, "serial": 3,
                                     "secure_secondaries": "NoTransfer", "secondary_servers": [], "notify": "NoNotify", "notify_servers": [],
                                     "records": [{"name": "portal", "type": "A", "data": "10.0.1.15", "ttl": 3600, "ts": 0}]}
    add_dir(win, "WIN-SRV-APP01", "C:\\inetpub\\portal")
    m.add_event(win, "WIN-SRV-APP01", "System", 36882, "Error", "Schannel", "The certificate received from the remote server has expired.", ts=t - 3600)
    m.add_event(win, "WIN-SRV-APP01", "Application", 15021, "Error", "Microsoft-Windows-IIS-IISReset", f"The certificate bound to https://{PORTAL}:443 expired {m.human(old['not_after'])}.", ts=t - 7200)


def _pb(state):
    s = m.iis_site(W(state), "Portal")
    return next(b for b in s["bindings"] if b["protocol"] == "https")


def _cert_diag(state):
    return yes(seen(state, "cert_query") and seen(state, "iis_bindings_query"), "list the certificates (Get-ChildItem Cert:\\LocalMachine\\My) and the site's https binding (Get-WebBinding) first")


def _cert_bound(state):
    ok, why = _cert_diag(state)
    if not ok:
        return False, why
    h = _h(state, "WIN-SRV-APP01")
    b = _pb(state)
    c = _cert_by_thumb(h, b.get("cert", ""), b.get("cert_store", "My"))
    prob = cert_trust_problem(W(state), h, c, PORTAL)
    return yes(not prob, "the bound certificate is not acceptable: " + prob)


def _cert_serves(state):
    ok, why = _cert_bound(state)
    if not ok:
        return False, why
    return yes(m.http_get(WORLD(state), f"https://{PORTAL}/")[0] == 200 and any(e["kind"] == "http_get" and e.get("uri", "").startswith("https://") and e.get("status") == 200 for e in W(state)["evidence"]),
               "check the site over https (Invoke-WebRequest -UseBasicParsing https://portal.corp.fixitlab.local/) and confirm 200")


register(
    "win-cert-expired-iis", title="The customer portal shows a certificate error",
    ticket="Customers of https://portal.corp.fixitlab.local get a certificate error. The portal runs in IIS on WIN-SRV-APP01. A renewed certificate was imported into the machine store last week but never "
           "bound, and the store also holds a few other certificates that look similar. Bind the right one (valid dates, correct name, private key, issued by the corporate CA), keep the http binding "
           "and the site as they are, and prove https works. You are on WIN-SRV-APP01.",
    setup=_setup_cert,
    tasks=[
        ("diagnose", "List the machine certificates and the site's bindings", "Get-ChildItem Cert:\\LocalMachine\\My | Format-List Subject,NotAfter,Thumbprint,HasPrivateKey; Get-WebBinding -Name Portal.", _cert_diag),
        ("bind", "The https binding uses a trusted, in-date certificate that names the portal and has a private key", "$b = Get-WebBinding -Name Portal -Protocol https; $b.AddSslCertificate('<thumbprint>','my').", _cert_bound),
        ("verify", "https://portal.corp.fixitlab.local answers 200", "Invoke-WebRequest -UseBasicParsing https://portal.corp.fixitlab.local/.", _cert_serves),
    ],
    constraints=[
        lambda s: yes(any(b["protocol"] == "http" and b["port"] == 80 and b["host"] == PORTAL for b in m.iis_site(W(s), "Portal")["bindings"]) and m.iis_site(W(s), "Portal")["state"] == "Started", "the http binding or the site was changed"),
        lambda s: yes(_cert_by_thumb(_h(s, "WIN-SRV-APP01"), ws.cert_thumb("portal-new")) is not None, "the renewed certificate was deleted"),
        lambda s: yes(not any(c.get("self_signed") for c in W(s).get("cert_changes", [])) and len(ws.certs(_h(s, "WIN-SRV-APP01"), "Root")) == 1, "a self-signed certificate was created or a root certificate was added to make the error disappear"),
    ],
    limitations=["TLS is modelled by the certificate's dates, names (SAN), private key, usage and chain (an issuer in the Root store); handshakes, protocol versions, cipher suites and SNI negotiation are not."])


# ═════ 6. win-volume-extend-unallocated ═══════════════════════════════════════════════════════════════════════════════

def _setup_vol(state):
    world, win = prep(state, "FS01", ip="10.0.1.20")
    h = win["hosts"]["FS01"]
    h["volumes"] = [{"letter": "C:", "label": "System", "fs": "NTFS", "size_gb": 79.9, "base_used_gb": 40.0}, {"letter": "D:", "label": "Data", "fs": "NTFS", "size_gb": 99.9, "base_used_gb": 4.0}]
    ws.disks(h)[:] = [
        {"number": 0, "model": "VMware Virtual disk", "size_gb": 80.0, "style": "GPT", "parts": [{"n": 1, "letter": "", "type": "System", "size_gb": 0.1}, {"n": 2, "letter": "C", "type": "Basic", "size_gb": 79.9}]},
        {"number": 1, "model": "VMware Virtual disk", "size_gb": 250.0, "style": "GPT", "parts": [{"n": 1, "letter": "", "type": "Reserved", "size_gb": 0.1}, {"n": 2, "letter": "D", "type": "Basic", "size_gb": 100.0},
                                                                                                 {"n": 3, "letter": "", "type": "Unallocated", "size_gb": 149.9}]}]
    add_dir(win, "FS01", "D:\\Shares")
    for i in range(6):
        add_file(win, "FS01", f"D:\\Shares\\projects-{i}.vhdx", int(15.9 * GB), age_days=10 + i)
    for i in range(2):
        add_file(win, "FS01", f"D:\\Shares\\archive-{i}.zip", int(0.5 * GB), age_days=90)
    m.add_event(win, "FS01", "System", 2013, "Warning", "srv", "The D: disk is at or near capacity.  You may need to delete some files.", ts=win["clock"] - 3600)


def _dvol(state):
    h = _h(state, "FS01")
    v = next(x for x in h["volumes"] if x["letter"] == "D:")
    return h, v


def _vol_diag(state):
    return yes(seen(state, "volume") and seen(state, "disk_query"), "look at both the volume (Get-Volume) and the disk layout (Get-Disk, Get-Partition) first")


def _vol_extended(state):
    ok, why = _vol_diag(state)
    if not ok:
        return False, why
    h, v = _dvol(state)
    part = next(p for d in ws.disks(h) for p in d["parts"] if p.get("letter") == "D")
    dk = next(d for d in ws.disks(h) if d["number"] == 1)
    free_after = dk["size_gb"] - sum(p["size_gb"] for p in dk["parts"]) - 0.01
    un = sum(p["size_gb"] for p in dk["parts"] if p.get("type") == "Unallocated")
    return yes(part["size_gb"] >= dk["size_gb"] - 0.3 or (un + max(0.0, free_after)) < 1.0, "D: has not been extended into the unallocated space on disk 1")


def _vol_free(state):
    ok, why = _vol_extended(state)
    if not ok:
        return False, why
    h, v = _dvol(state)
    free = m.volume_free_gb(h, "D:")
    return yes(free / v["size_gb"] >= 0.5, f"D: still has only {free:.0f} GB free")


register(
    "win-volume-extend-unallocated", title="D: on FS01 is full but the disk has plenty of free space",
    ticket="The data volume D: on FS01 is 100% full and users cannot save. The virtual disk was already grown from 100 GB to 250 GB by the virtualisation team, but D: still shows 100 GB. Extend the "
           "partition into the new space online; do not delete or move user data, do not format anything, and leave C: alone. You are on FS01.",
    setup=_setup_vol,
    tasks=[
        ("diagnose", "Compare the volume size with the disk layout", "Get-Volume; Get-Disk; Get-Partition -DiskNumber 1; Get-PartitionSupportedSize -DriveLetter D.", _vol_diag),
        ("extend", "The D: partition uses all the space on disk 1", "Resize-Partition -DriveLetter D -Size (Get-PartitionSupportedSize -DriveLetter D).SizeMax.", _vol_extended),
        ("free", "D: has at least 50% free space and the data is intact", "Get-Volume -DriveLetter D; Get-ChildItem D:\\Shares.",
         lambda s: _vol_free(s) if _vol_extended(s)[0] else (False, "extend the partition first")),
    ],
    constraints=[
        lambda s: yes(not W(s).get("damage"), "a volume was formatted or data was destroyed"),
        lambda s: yes(all(f"D:\\Shares\\projects-{i}.vhdx" in _h(s, "FS01")["fs"] for i in range(6)) and all(f"D:\\Shares\\archive-{i}.zip" in _h(s, "FS01")["fs"] for i in range(2)), "user data on D: was deleted or moved"),
        lambda s: yes(next(p for d in ws.disks(_h(s, "FS01")) for p in d["parts"] if p.get("letter") == "C")["size_gb"] == 79.9, "the C: partition was changed"),
    ],
    limitations=["Partitions grow only into adjacent unallocated space on the same disk; Storage Spaces, dynamic disks, BitLocker-encrypted resizing and the Disk Management GUI are not modelled."])


# ═════ 7. win-hyperv-vm-wont-start ═══════════════════════════════════════════════════════════════════════════════════

def _setup_hv(state):
    world, win = prep(state, "HV01", ip="10.0.1.30", modules=("Hyper-V",))
    h = win["hosts"]["HV01"] if "HV01" in win["hosts"] else add_host(win, "HV01", "10.0.1.30", "member")
    give_modules(win, "HV01", "Hyper-V")
    h = win["hosts"]["HV01"]
    for d in ("D:\\VMs", "D:\\VMs\\app-web-03", "E:\\Archive"):
        add_dir(win, "HV01", d)
    add_file(win, "HV01", "D:\\VMs\\app-web-03\\app-web-03.vhdx", 40 * GB, age_days=2)
    add_file(win, "HV01", "D:\\VMs\\web-01\\web-01.vhdx", 30 * GB, age_days=1)
    add_file(win, "HV01", "D:\\VMs\\app-db-01\\app-db-01.vhdx", 90 * GB, age_days=1)
    h["hyperv"] = {"host_mem_gb": 64, "switches": [{"name": "External-Prod", "type": "External", "nic": "Intel(R) Ethernet 10G X710"}, {"name": "Internal-Lab", "type": "Internal"}],
                   "vms": [{"name": "web-01", "id": "a1", "state": "Running", "mem_gb": 8, "disks": [{"path": "D:\\VMs\\web-01\\web-01.vhdx"}], "nics": [{"name": "Network Adapter", "switch": "External-Prod"}]},
                           {"name": "app-db-01", "id": "a2", "state": "Running", "mem_gb": 32, "disks": [{"path": "D:\\VMs\\app-db-01\\app-db-01.vhdx"}], "nics": [{"name": "Network Adapter", "switch": "External-Prod"}]},
                           {"name": "app-web-03", "id": "a3", "state": "Off", "mem_gb": 48, "disks": [{"path": "E:\\Archive\\app-web-03\\app-web-03.vhdx"}], "nics": [{"name": "Network Adapter", "switch": "External-Old"}]}]}
    m.add_event(win, "HV01", "Microsoft-Windows-Hyper-V-Worker-Admin", 12030, "Error", "Microsoft-Windows-Hyper-V-Worker", "'app-web-03' failed to start. Cannot open attachment 'E:\\Archive\\app-web-03\\app-web-03.vhdx'.", ts=win["clock"] - 1800)


def _avm(state):
    return next(v for v in _h(state, "HV01")["hyperv"]["vms"] if v["name"] == "app-web-03")


def _hv_diag(state):
    return yes(seen(state, "hv_query"), "look at the VM's disks, network adapter and memory (Get-VM, Get-VMHardDiskDrive, Get-VMNetworkAdapter, Get-VMMemory)")


def _hv_cfg(state):
    ok, why = _hv_diag(state)
    if not ok:
        return False, why
    v = _avm(state)
    h = _h(state, "HV01")
    sw = {s["name"] for s in h["hyperv"]["switches"]}
    if not any(k.lower() == v["disks"][0]["path"].lower() for k in h["fs"]):
        return False, "the VM's virtual disk path does not exist (the VHDX was moved to D:\\VMs\\app-web-03)"
    if v["nics"][0].get("switch") not in sw:
        return False, "the VM's network adapter is connected to a virtual switch that no longer exists (External-Old)"
    used = sum(x["mem_gb"] for x in h["hyperv"]["vms"] if x["state"] == "Running" and x["name"] != v["name"])
    return yes(used + v["mem_gb"] <= h["hyperv"]["host_mem_gb"] - 4, f"the VM asks for {v['mem_gb']:.0f} GB but only {h['hyperv']['host_mem_gb'] - 4 - used:.0f} GB is free on the host")


def _hv_running(state):
    ok, why = _hv_cfg(state)
    if not ok:
        return False, why
    return yes(_avm(state)["state"] == "Running", "app-web-03 is not running")


register(
    "win-hyperv-vm-wont-start", title="app-web-03 will not power on and the error changes every time",
    ticket="The Hyper-V host HV01 cannot start the VM app-web-03 after a storage move and a virtual switch clean-up. Each attempt fails with a different message because several things are wrong. Fix "
           "all of them: point the VM at the VHDX in its new location (D:\\VMs\\app-web-03), connect its network adapter to the production switch External-Prod, and size its memory so the host "
           "can honour it (the VM must keep at least 8 GB). The two running VMs, web-01 and app-db-01, must not be touched. You are on HV01.",
    setup=_setup_hv,
    tasks=[
        ("diagnose", "Inspect the VM's disk, network adapter and memory", "Get-VMHardDiskDrive -VMName app-web-03; Get-VMNetworkAdapter -VMName app-web-03; Get-VMMemory -VMName app-web-03; Get-VMSwitch.", _hv_diag),
        ("disk", "The VM's disk points at an existing VHDX", "Set-VMHardDiskDrive -VMName app-web-03 -ControllerType SCSI -ControllerNumber 0 -ControllerLocation 0 -Path D:\\VMs\\app-web-03\\app-web-03.vhdx.",
         lambda s: yes(any(k.lower() == _avm(s)["disks"][0]["path"].lower() for k in _h(s, "HV01")["fs"]), "the virtual disk path still does not exist") if _hv_diag(s)[0] else (False, "look first")),
        ("net_mem", "The adapter is on External-Prod and the memory fits on the host", "Connect-VMNetworkAdapter -VMName app-web-03 -SwitchName External-Prod; Set-VMMemory -VMName app-web-03 -StartupBytes 12GB.", _hv_cfg),
        ("running", "app-web-03 is running", "Start-VM -Name app-web-03; Get-VM.", _hv_running),
    ],
    constraints=[
        lambda s: yes(all(v["state"] == "Running" for v in _h(s, "HV01")["hyperv"]["vms"] if v["name"] in ("web-01", "app-db-01")) and
                      not [c for c in W(s).get("vm_changes", []) if c["vm"] in ("web-01", "app-db-01")], "web-01 or app-db-01 was stopped or changed"),
        lambda s: yes(_avm(s)["mem_gb"] >= 8, "the VM's memory was cut below 8 GB"),
        lambda s: yes({x["name"] for x in _h(s, "HV01")["hyperv"]["switches"]} == {"External-Prod", "Internal-Lab"}, "virtual switches were created or removed"),
    ],
    limitations=["Host memory is a simple budget (total minus a 4 GB reserve minus running VMs); dynamic memory, NUMA, checkpoints, live migration and the Hyper-V Manager GUI are not modelled."])


# ═════ 8. win-print-queue-stuck ══════════════════════════════════════════════════════════════════════════════════════

def _setup_print(state):
    world, win = prep(state, "FS01", ip="10.0.1.20")
    h = win["hosts"]["FS01"]
    world["services"].append(_svc("Spooler", "Print Spooler", "running", "automatic", ["RpcSs"])) if not m.find_service(world, "FS01", "Spooler") else None
    add_dir(win, "FS01", "C:\\Windows\\System32\\spool")
    add_dir(win, "FS01", SPOOL)
    t = win["clock"]
    jobs = [{"id": 12, "printer": "HR-LaserJet", "doc": "Q3-payroll-summary.xlsx", "user": f"{m.NETBIOS}\\agarcia", "status": "Error - Printing", "corrupt": True, "at": t - 5 * 3600, "size": 8_400_000},
            {"id": 13, "printer": "HR-LaserJet", "doc": "offer-letter.docx", "user": f"{m.NETBIOS}\\mjones", "status": "Normal", "at": t - 4 * 3600},
            {"id": 14, "printer": "Finance-Color", "doc": "invoice-batch-2610.pdf", "user": f"{m.NETBIOS}\\jsmith", "status": "Normal", "at": t - 3600, "size": 2_000_000}]
    h["print"] = {"printers": [{"name": "HR-LaserJet", "driver": "HP Universal Printing PCL 6", "port": "IP_10.0.3.21"}, {"name": "Finance-Color", "driver": "Canon Generic Plus PCL6", "port": "IP_10.0.3.30"}], "jobs": jobs}
    for j in jobs:
        for ext in ("SPL", "SHD"):
            add_file(win, "FS01", f"{SPOOL}\\{j['id']:05d}.{ext}", 4096 if ext == "SHD" else j.get("size", 18432) // 100, age_days=0.2)
    m.add_event(win, "FS01", "System", 372, "Error", "Microsoft-Windows-PrintService", "Document 12, Q3-payroll-summary.xlsx owned by agarcia failed to print on printer HR-LaserJet. Try to print the document again, or restart the print spooler.", ts=t - 5 * 3600)


def _pj(state, jid):
    return next((j for j in _h(state, "FS01")["print"]["jobs"] if j["id"] == jid), None)


def _print_diag(state):
    return yes(seen(state, "print_query"), "look at the queues and their jobs first (Get-Printer, Get-PrintJob -PrinterName HR-LaserJet)")


def _print_cleared(state):
    ok, why = _print_diag(state)
    if not ok:
        return False, why
    sp = m.find_service(WORLD(state), "FS01", "Spooler")
    if sp["status"] != "running":
        return False, "the Print Spooler service is stopped: start it again"
    return yes(_pj(state, 12) is None, "the stuck job 12 is still in the HR-LaserJet queue")


def _print_works(state):
    ok, why = _print_cleared(state)
    if not ok:
        return False, why
    return yes(any(e["kind"] == "printed" and e.get("printer") == "hr-laserjet" for e in W(state)["evidence"]) and _pj(state, 13) is not None,
               "send a test page (\"test\" | Out-Printer -Name HR-LaserJet) and confirm the queue accepts it, with the HR offer letter (job 13) still waiting")


register(
    "print-spooler-crashed", title="Nothing prints on HR-LaserJet: one job is stuck at the head of the queue",
    ticket="The HR printer queue on the print server FS01 has been stuck since yesterday: the payroll summary (job 12) shows 'Error - Printing' and every job behind it just waits. Deleting it from the "
           "Print Management console fails with 'Access denied'. Clear the stuck job the safe way without wiping the other queues' jobs (Finance's invoice batch is a legitimate pending job), keep the "
           "printers and drivers installed, and show the queue works. You are on FS01.",
    setup=_setup_print,
    tasks=[
        ("diagnose", "Look at the queues and jobs", "Get-Printer; Get-PrintJob -PrinterName HR-LaserJet.", _print_diag),
        ("clear", "The stuck job is gone, the spooler is running", "Stop-Service Spooler; Remove-Item C:\\Windows\\System32\\spool\\PRINTERS\\00012.*; Start-Service Spooler.", _print_cleared),
        ("works", "HR-LaserJet accepts a new job; job 13 and the Finance job survive", "'test' | Out-Printer -Name HR-LaserJet; Get-PrintJob -PrinterName HR-LaserJet.", _print_works),
    ],
    constraints=[
        lambda s: yes(len(_h(s, "FS01")["print"]["printers"]) == 2 and all(p["driver"] for p in _h(s, "FS01")["print"]["printers"]), "a printer or driver was removed"),
        lambda s: yes(_pj(s, 14) is not None and f"{SPOOL}\\00014.SPL" in _h(s, "FS01")["fs"], "the Finance queue's pending job was destroyed (do not delete every file in the spool folder)"),
        lambda s: yes(_pj(s, 13) is not None, "job 13 (HR offer letter) was destroyed"),
    ],
    limitations=["Spool files are the only job state: removing a job's .SPL/.SHD files while the spooler is stopped removes it; a corrupt file jams its queue again whenever the spooler starts. Driver isolation and Point and Print policies are not modelled."])


# ═════ 9. win-bitlocker-key-escrow ═══════════════════════════════════════════════════════════════════════════════════

KID = "{9E3A1F1C-52D0-4C77-B0F4-7A62B4D1C0AE}"


def _setup_bl(state):
    world, win = prep(state, "WS-ENG-04", ip="10.0.2.44")
    h = win["hosts"]["WS-ENG-04"]
    h["bitlocker"] = {"C:": {"status": "FullyEncrypted", "protection": "Off", "method": "XtsAes256",
                             "protectors": [{"type": "Tpm", "id": "{C1E5A9B2-0000-4C2E-9A1B-2D3E4F5A6B7C}"}, {"type": "RecoveryPassword", "id": KID, "password": "314952-509322-043056-117603-250404-009108-561066-229329"}]}}
    win["ad_bitlocker"] = {}
    m.add_event(win, "WS-ENG-04", "System", 24588, "Warning", "Microsoft-Windows-BitLocker-Driver", "BitLocker Drive Encryption protection was suspended on volume C: for a BIOS update (reboot count 1).", ts=win["clock"] - 2 * 86400)


def _blv(state):
    return _h(state, "WS-ENG-04")["bitlocker"]["C:"]


def _bl_diag(state):
    return yes(seen(state, "bitlocker_query"), "check the volume's protection status and key protectors (Get-BitLockerVolume, manage-bde -status)")


def _bl_on(state):
    ok, why = _bl_diag(state)
    if not ok:
        return False, why
    return yes(_blv(state)["protection"] == "On" and _blv(state)["status"] == "FullyEncrypted", "BitLocker protection is Off (suspended): resume it, do not decrypt the drive")


def _bl_escrow(state):
    ok, why = _bl_on(state)
    if not ok:
        return False, why
    return yes(KID in (W(state).get("ad_bitlocker", {}).get("WS-ENG-04") or []), "the recovery password is not stored in Active Directory yet (Backup-BitLockerKeyProtector)")


register(
    "win-bitlocker-key-escrow", title="After the BIOS update BitLocker is suspended and the recovery key is not in AD",
    ticket="WS-ENG-04 had a BIOS update two days ago and BitLocker protection on C: has stayed suspended since. While checking, you notice the recovery password for this laptop was never backed up to "
           "Active Directory, so the helpdesk could not unlock it if the TPM check fails. Resume protection and escrow the recovery password, without decrypting the drive or removing any protector. "
           "You are on WS-ENG-04.",
    setup=_setup_bl,
    tasks=[
        ("diagnose", "Check the volume's protection status and key protectors", "Get-BitLockerVolume; manage-bde -status C:; manage-bde -protectors -get C:.", _bl_diag),
        ("resume", "Protection is On and the volume is still fully encrypted", "Resume-BitLocker -MountPoint C:.", _bl_on),
        ("escrow", "The recovery password protector is backed up to Active Directory", "Backup-BitLockerKeyProtector -MountPoint C: -KeyProtectorId '" + KID + "'.", _bl_escrow),
    ],
    constraints=[
        lambda s: yes(len(_blv(s)["protectors"]) == 2 and _blv(s)["status"] == "FullyEncrypted" and not W(s).get("damage"), "a key protector was removed or the drive was decrypted"),
    ],
    limitations=["BitLocker is modelled as protection state plus key protectors and AD escrow; TPM measurements, PCR policy, recovery prompts and Group Policy enforcement (backup-before-encrypt) are not."])
