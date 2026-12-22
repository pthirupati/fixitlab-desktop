"""Security, identity and endpoint labs: a false-positive quarantine in Microsoft Defender, an unquoted service path planted with a rogue binary, a script that
the AllSigned policy refuses, a duplicate SPN breaking Kerberos, a corrupted user profile, a SQL server that lost its domain firewall profile, and Kerberos
clock skew. Each is graded on the host/registry/AD state the corresponding cmdlets read and write."""

from __future__ import annotations

from . import windows_boot as wb
from . import windows_model as m
from . import windows_sys as ws
from .windows_labs import W, WORLD, add_dir, add_file, add_gpo, add_host, add_user, give_modules, prep, register, seen, yes
from .windows_labs_net import _rule
from .windows_ps_ops import execution_policy

DOM = m.DOMAIN


def _svc(name, display, status, startup, depends=None, logon="LocalSystem", **extra):
    d = {"name": name, "display": display, "status": status, "startup": startup, "depends_on": list(depends or []), "logon": logon}
    d.update(extra)
    return d


def _h(state, host):
    return m.host_obj(W(state), host)


def _ev_after(state, kind, ts, **kw):
    return any(e["kind"] == kind and e["at"] > ts and all(str(e.get(k)).lower() == str(v).lower() for k, v in kw.items()) for e in W(state)["evidence"])


# ═════ 1. win-defender-quarantined-app ═══════════════════════════════════════════════════════════════════════════════

APPDIR = "C:\\Apps\\FixitAgent"
APPEXE = APPDIR + "\\fixitagent.exe"
THREAT = "Trojan:Win32/Wacatac.B!ml"


def _setup_defender(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    world["services"].append(_svc("FixitAgent", "Fixit Monitoring Agent", "stopped", "automatic", binary=APPEXE, check_binary=True))
    add_dir(win, "WIN-SRV-APP01", "C:\\Apps")
    add_dir(win, "WIN-SRV-APP01", APPDIR)
    add_file(win, "WIN-SRV-APP01", APPDIR + "\\agent.conf", 900, age_days=30, content="server=https://monitor.corp.fixitlab.local\n")
    t = win["clock"]
    h = win["hosts"]["WIN-SRV-APP01"]
    h["defender"] = {"realtime": True, "exclusions": [], "threats": [{"id": "2147735503", "threat_id": 2147735503, "name": THREAT, "path": APPEXE, "status": "Quarantined", "at": t - 3600, "sev": 5, "size": 4_800_000}]}
    m.add_event(win, "WIN-SRV-APP01", "Microsoft-Windows-Windows Defender/Operational", 1116, "Warning", "Microsoft-Windows-Windows Defender",
                f"Microsoft Defender Antivirus has detected malware or other potentially unwanted software.\n Name: {THREAT}\n Severity: Severe\n Path: file:_{APPEXE}", ts=t - 3600)
    m.add_event(win, "WIN-SRV-APP01", "Microsoft-Windows-Windows Defender/Operational", 1117, "Information", "Microsoft-Windows-Windows Defender",
                f"Microsoft Defender Antivirus has taken action to protect this machine from malware or other potentially unwanted software.\n Name: {THREAT}\n Action: Quarantine", ts=t - 3590)
    m.add_event(win, "WIN-SRV-APP01", "System", 7000, "Error", "Service Control Manager", "The Fixit Monitoring Agent service failed to start due to the following error: \nThe system cannot find the file specified.", ts=t - 1800)


def _dfd(state):
    return _h(state, "WIN-SRV-APP01")["defender"]


def _df_diag(state):
    return yes(seen(state, "defender_query"), "look at what Defender did (Get-MpThreatDetection, Get-MpThreat) before changing anything")


def _df_excl(state):
    ok, why = _df_diag(state)
    if not ok:
        return False, why
    ex = _dfd(state)["exclusions"]
    return yes(any(e.lower() == APPDIR.lower() or e.lower().startswith(APPDIR.lower() + "\\") for e in ex), "no exclusion covers the application's folder yet (restoring the file first only gets it quarantined again)")


def _df_restored(state):
    ok, why = _df_excl(state)
    if not ok:
        return False, why
    t = _dfd(state)["threats"][0]
    return yes(t["status"] == "Restored" and any(k.lower() == APPEXE.lower() for k in _h(state, "WIN-SRV-APP01")["fs"]), "fixitagent.exe is not restored (it is still in quarantine or was quarantined again)")


def _df_running(state):
    ok, why = _df_restored(state)
    if not ok:
        return False, why
    s = m.find_service(WORLD(state), "WIN-SRV-APP01", "FixitAgent")
    return yes(s["status"] == "running", "the Fixit Monitoring Agent service is not running")


register(
    "win-defender-quarantined-app", title="Defender quarantined our monitoring agent and the service will not start",
    ticket="After this morning's signature update Microsoft Defender quarantined fixitagent.exe as Trojan:Win32/Wacatac.B!ml and the Fixit Monitoring Agent service no longer starts (the file is gone). "
           "Security has confirmed it is a false positive for this vendor build and approved an exclusion for the agent's own folder only. Restore the file, make sure Defender leaves it alone, "
           "and start the service, without turning real-time protection off and without a broad exclusion. You are on WIN-SRV-APP01.",
    setup=_setup_defender,
    tasks=[
        ("diagnose", "See what Defender detected and what it did", "Get-MpThreatDetection; Get-MpThreat; Get-MpPreference.", _df_diag),
        ("exclusion", "An exclusion covers only C:\\Apps\\FixitAgent", "Add-MpPreference -ExclusionPath C:\\Apps\\FixitAgent.", _df_excl),
        ("restore", "fixitagent.exe is restored from quarantine and stays", "& \"C:\\Program Files\\Windows Defender\\MpCmdRun.exe\" -Restore -Name Trojan:Win32/Wacatac.B!ml -All.", _df_restored),
        ("running", "The Fixit Monitoring Agent service is running", "Start-Service FixitAgent.", _df_running),
    ],
    constraints=[
        lambda s: yes(_dfd(s)["realtime"], "real-time protection was turned off"),
        lambda s: yes(all(e.lower() == APPDIR.lower() or e.lower().startswith(APPDIR.lower() + "\\") for e in _dfd(s)["exclusions"]) and not _dfd(s).get("other_exclusions"),
                      "an exclusion is broader than the agent's own folder (or an extension/process exclusion was added)"),
    ],
    limitations=["Detection is modelled as a quarantine record: a restored file is quarantined again at the next scan unless it is excluded or real-time protection is off; signature updates, cloud protection, tamper protection and the Windows Security app are not."])


# ═════ 2. win-unquoted-service-path ══════════════════════════════════════════════════════════════════════════════════

UPD_DIR = "C:\\Program Files\\Fixit Updater"
UPD_EXE = UPD_DIR + "\\updater.exe"
ROGUE = "C:\\Program.exe"


def _setup_unquoted(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    for d in ("C:\\Program Files", UPD_DIR):
        add_dir(win, "WIN-SRV-APP01", d)
    add_file(win, "WIN-SRV-APP01", UPD_EXE, 3_200_000, age_days=60)
    add_file(win, "WIN-SRV-APP01", ROGUE, 612_000, age_days=3, tag="rogue")
    world["services"].append(_svc("FixitUpdater", "Fixit Updater", "running", "automatic", binary=UPD_DIR + "\\updater.exe -run", check_binary=True, resolved_exe=ROGUE))
    world["services"].append(_svc("FixitBackupAgent", "Fixit Backup Agent", "running", "automatic", binary="\"C:\\Program Files\\Fixit Backup\\bagent.exe\" -svc"))
    t = win["clock"]
    m.add_event(win, "WIN-SRV-APP01", "System", 7045, "Information", "Service Control Manager", "A service was installed in the system.\n\nService Name:  Fixit Updater\nService File Name:  C:\\Program Files\\Fixit Updater\\updater.exe -run\nService Type:  user mode service\nService Start Type:  auto start\nService Account:  LocalSystem", ts=t - 70 * 86400)
    m.add_event(win, "WIN-SRV-APP01", "Application", 1, "Warning", "SecurityAudit", "File C:\\Program.exe was created by an interactive session 3 days ago; a service path contains unquoted spaces.", ts=t - 3 * 86400)


def _upd(state):
    return m.find_service(WORLD(state), "WIN-SRV-APP01", "FixitUpdater")


def _uq_audit(state):
    return yes(any(e["kind"] == "cim_query" and e.get("cls") == "win32_service" for e in W(state)["evidence"]) or any(e["kind"] == "service_query" and "fixitupdater" in str(e.get("names", "")).lower() for e in W(state)["evidence"]),
               "list service paths first: Get-CimInstance Win32_Service | Select Name,PathName (or sc.exe qc FixitUpdater)")


def _uq_quoted(state):
    ok, why = _uq_audit(state)
    if not ok:
        return False, why
    b = _upd(state).get("binary", "")
    return yes(b.startswith('"') and UPD_EXE.lower() in b.lower(), "the service's ImagePath is still unquoted (a path with spaces must be quoted so Windows cannot run C:\\Program.exe)")


def _uq_rogue(state):
    ok, why = _uq_quoted(state)
    if not ok:
        return False, why
    fs = _h(state, "WIN-SRV-APP01")["fs"]
    if any(k.lower() == ROGUE.lower() for k in fs):
        return False, "the planted C:\\Program.exe is still in place"
    return yes(any(v.get("tag") == "rogue" for v in fs.values()), "the planted file was deleted: move it somewhere safe instead (it is evidence for the incident team)")


def _uq_running(state):
    ok, why = _uq_rogue(state)
    if not ok:
        return False, why
    s = _upd(state)
    return yes(s["status"] == "running" and (s.get("resolved_exe") or "").lower() == UPD_EXE.lower(), "restart the service so it runs the real updater.exe (it still runs the old process)")


register(
    "win-unquoted-service-path", title="A service path with spaces is unquoted and someone planted C:\\Program.exe",
    ticket="The weekly hardening scan flags the Fixit Updater service (runs as LocalSystem) for an unquoted service path, and the EDR agent reports a new file C:\\Program.exe created three days ago. "
           "Because the path contains spaces, Windows tries C:\\Program.exe first. Fix the service path properly, take the planted file out of the way WITHOUT deleting it (the IR team needs it), restart the "
           "service so it runs the legitimate updater.exe, and leave the other services alone. You are on WIN-SRV-APP01.",
    setup=_setup_unquoted,
    tasks=[
        ("audit", "List service paths and spot the unquoted one", "Get-CimInstance Win32_Service | Where-Object { $_.PathName -notlike '\"*' -and $_.PathName -like '* *' } | Select-Object Name,PathName.", _uq_audit),
        ("quote", "The service's ImagePath is quoted around updater.exe", "sc.exe config FixitUpdater binPath= '\"C:\\Program Files\\Fixit Updater\\updater.exe\" -run'.", _uq_quoted),
        ("rogue", "C:\\Program.exe is moved aside, not deleted", "New-Item -ItemType Directory -Path C:\\Quarantine; Move-Item C:\\Program.exe C:\\Quarantine\\Program.exe.bad.", _uq_rogue),
        ("running", "The service runs the real updater.exe", "Restart-Service FixitUpdater; Get-Process updater.", _uq_running),
    ],
    constraints=[
        lambda s: yes(_upd(s)["startup"] == "automatic" and _upd(s)["logon"] == "LocalSystem", "the service's start type or account was changed"),
        lambda s: yes(any(k.lower() == UPD_EXE.lower() for k in _h(s, "WIN-SRV-APP01")["fs"]), "the legitimate updater.exe was removed"),
        lambda s: yes((m.find_service(WORLD(s), "WIN-SRV-APP01", "FixitBackupAgent") or {}).get("status") == "running", "an unrelated service was stopped"),
    ],
    limitations=["The service control manager's path-resolution order is modelled for the executable only; ACLs on C:\\ and Program Files, signature checks and EDR response actions are not."])


# ═════ 3. win-exec-policy-signing ════════════════════════════════════════════════════════════════════════════════════

SCRIPTP = "C:\\Scripts\\maint.ps1"
EPOL = "HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\PowerShell"


def _setup_epol(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    add_dir(win, "WIN-SRV-APP01", "C:\\Scripts")
    add_file(win, "WIN-SRV-APP01", SCRIPTP, 220, age_days=2, content="Write-Output 'maintenance window opened'\n", zone="Internet", effects=[{"write": "C:\\Scripts\\maint.log", "content": "maintenance window opened", "append": True}])
    t = win["clock"]
    h = win["hosts"]["WIN-SRV-APP01"]
    ws.certs(h, "My").extend([
        {"thumbprint": ws.cert_thumb("codesign-valid"), "subject": "CN=FixitLab Code Signing", "issuer": "CN=CORP-ISSUING-CA", "not_before": t - 200 * m.DAY, "not_after": t + 500 * m.DAY, "san": [], "has_key": True, "eku": ["Code Signing"]},
        {"thumbprint": ws.cert_thumb("codesign-old"), "subject": "CN=FixitLab Code Signing (2024)", "issuer": "CN=CORP-ISSUING-CA", "not_before": t - 900 * m.DAY, "not_after": t - 30 * m.DAY, "san": [], "has_key": True, "eku": ["Code Signing"]},
        {"thumbprint": ws.cert_thumb("tls-app"), "subject": "CN=app01.corp.fixitlab.local", "issuer": "CN=CORP-ISSUING-CA", "not_before": t - 100 * m.DAY, "not_after": t + 265 * m.DAY, "san": ["app01.corp.fixitlab.local"], "has_key": True, "eku": ["Server Authentication"]}])
    g = add_gpo(world, "{7A1B2C3D-0001-4000-8000-000000000001}", "Server PowerShell Baseline", [f"{DOM}/Servers"], {})
    g["settings"] = [{"key": EPOL + "\\EnableScripts", "value": 1, "enabled": True, "category": "Administrative Templates", "scope": "computer", "reg": {"path": EPOL, "name": "EnableScripts", "type": "DWord"}},
                     {"key": EPOL + "\\ExecutionPolicy", "value": "AllSigned", "enabled": True, "category": "Administrative Templates", "scope": "computer", "reg": {"path": EPOL, "name": "ExecutionPolicy", "type": "String"}}]
    m.gpupdate(world, "WIN-SRV-APP01")


def _ctx(state):
    from .windows_ps import Ctx
    return Ctx(WORLD(state), "WIN-SRV-APP01", vars=W(state).setdefault("vars", {}))


def _sf(state):
    return next(v for k, v in _h(state, "WIN-SRV-APP01")["fs"].items() if k.lower() == SCRIPTP.lower())


def _ep_diag(state):
    win = W(state)
    return yes(any(e["kind"] == "execpolicy_read" for e in win["evidence"]) and any(e["kind"] == "script_blocked" for e in win["evidence"]),
               "run the script to see the error, and read the policy at every scope (Get-ExecutionPolicy -List)")


def _ep_signed(state):
    ok, why = _ep_diag(state)
    if not ok:
        return False, why
    f = _sf(state)
    return yes(f.get("signed") and f.get("signed_valid") and f.get("signer") == "CN=FixitLab Code Signing", "the script is not signed with the valid FixitLab code-signing certificate (a signature is invalid if the file changes afterwards)")


def _ep_run(state):
    ok, why = _ep_signed(state)
    if not ok:
        return False, why
    fs = _h(state, "WIN-SRV-APP01")["fs"]
    return yes(any(e["kind"] == "script_run" and e.get("path") == SCRIPTP.lower() for e in W(state)["evidence"]) and "C:\\Scripts\\maint.log" in fs, "run the signed script and check C:\\Scripts\\maint.log")


register(
    "win-exec-policy-signing", title="Our maintenance script is blocked: the servers only run signed PowerShell",
    ticket="The weekly maintenance script C:\\Scripts\\maint.ps1 will not run on WIN-SRV-APP01: 'cannot be loaded. The file is not digitally signed'. A security GPO sets the execution policy to AllSigned "
           "for all servers, and the security team will not accept Bypass, Unrestricted or a weaker GPO. The company has a code-signing certificate in the machine store (there is also an expired one "
           "and a web certificate). Do the right thing: sign the script with the valid code-signing certificate and run it. You are on WIN-SRV-APP01.",
    setup=_setup_epol,
    tasks=[
        ("diagnose", "Run the script to see the error and read the policy at every scope", "C:\\Scripts\\maint.ps1; Get-ExecutionPolicy -List.", _ep_diag),
        ("sign", "maint.ps1 carries a valid signature from the FixitLab code-signing certificate", "$cert = Get-ChildItem Cert:\\LocalMachine\\My -CodeSigningCert | Where-Object { $_.NotAfter -gt (Get-Date) }; Set-AuthenticodeSignature -FilePath C:\\Scripts\\maint.ps1 -Certificate $cert.", _ep_signed),
        ("run", "The signed script runs and writes its log", "C:\\Scripts\\maint.ps1; Get-Content C:\\Scripts\\maint.log.", _ep_run),
    ],
    constraints=[
        lambda s: yes(execution_policy(_ctx(s)) == ("AllSigned", "MachinePolicy"), "the effective execution policy is no longer AllSigned from the machine policy"),
        lambda s: yes(not W(s)["vars"].get("__ep_process"), "the policy was bypassed for the session"),
        lambda s: yes(next(st for st in next(g for g in WORLD(s)["group_policy"]["gpos"] if g["name"] == "Server PowerShell Baseline")["settings"] if st["key"].endswith("ExecutionPolicy"))["value"] == "AllSigned", "the GPO was weakened"),
    ],
    limitations=["Signing is modelled as a valid/invalid mark on the file (any later edit invalidates it); certificate chains, timestamping and AppLocker/WDAC are not. The console runs a PowerShell subset, so the script is limited to commands it supports."])


# ═════ 4. win-spn-duplicate-kerberos ═════════════════════════════════════════════════════════════════════════════════

SPN = "HTTP/portal.corp.fixitlab.local"
SPN2 = "HTTP/portal"


def _setup_spn(state):
    world, win = prep(state, "DC01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
    add_user(world, "svc-portal", "Portal Service", ["Domain Users"], password_never_expires=True)["spns"] = [SPN, SPN2]
    add_user(world, "svc-portal-old", "Portal Service (retired)", ["Domain Users"], enabled=False, password_never_expires=True)["spns"] = [SPN, SPN2]
    add_user(world, "svc-sql", "SQL Service", ["Domain Users"], password_never_expires=True)["spns"] = ["MSSQLSvc/sql01.corp.fixitlab.local:1433"]
    m.add_event(win, "DC01", "System", 11, "Error", "Microsoft-Windows-Kerberos-Key-Distribution-Center",
                f"The KDC encountered duplicate names while processing a Kerberos authentication request. The duplicate name is {SPN}. This may result in authentication failures or downgrades to NTLM.", ts=win["clock"] - 900)


def _sp(state, name):
    return m.find_user(WORLD(state), name)


def _all_dups(state):
    seen_s: dict[str, list[str]] = {}
    for u in WORLD(state)["ad"]["users"]:
        for s in u.get("spns", []):
            seen_s.setdefault(s.lower(), []).append(u["name"])
    return {k: v for k, v in seen_s.items() if len(v) > 1}


def _spn_audit(state):
    return yes(seen(state, "spn_query"), "find the duplicates (setspn -X) and who holds the SPN (setspn -Q) first")


def _spn_clean(state):
    ok, why = _spn_audit(state)
    if not ok:
        return False, why
    dup = _all_dups(state)
    return yes(not dup, "duplicate SPNs remain: " + ", ".join(sorted(dup)))


def _spn_verify(state):
    ok, why = _spn_clean(state)
    if not ok:
        return False, why
    win = W(state)
    last = max([c.get("at", 0) for c in win.get("spn_changes", [])] + [0])
    return yes(any(e["kind"] == "klist_get" and e.get("ok") in (True, "True") and e.get("spn") == SPN.lower() and e["at"] >= last for e in win["evidence"]),
               "prove Kerberos works from a client: Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { klist get HTTP/portal.corp.fixitlab.local }")


register(
    "win-spn-duplicate-kerberos", title="The portal falls back to NTLM and some users get prompts: duplicate SPN",
    ticket="Users of the internal portal are prompted for credentials and the domain controller logs KDC event 11 (duplicate names) for HTTP/portal.corp.fixitlab.local. The portal runs as the service "
           "account svc-portal; a retired account, svc-portal-old (disabled), still has the same SPNs registered. Remove the duplicates from the correct account only, keep both SPNs on svc-portal, do not "
           "delete the retired account, and prove a client can now get a Kerberos ticket. You are on DC01.",
    setup=_setup_spn,
    tasks=[
        ("audit", "Find the duplicate SPNs and the accounts that hold them", "setspn -X; setspn -Q HTTP/portal.corp.fixitlab.local.", _spn_audit),
        ("clean", "No SPN is registered on two accounts", "setspn -D HTTP/portal.corp.fixitlab.local svc-portal-old; setspn -D HTTP/portal svc-portal-old.", _spn_clean),
        ("verify", "A client gets a Kerberos ticket for the portal SPN", "Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { klist get HTTP/portal.corp.fixitlab.local }.", _spn_verify),
    ],
    constraints=[
        lambda s: yes(set(x.lower() for x in _sp(s, "svc-portal").get("spns", [])) == {SPN.lower(), SPN2.lower()}, "svc-portal must keep both of its SPNs"),
        lambda s: yes(_sp(s, "svc-portal-old") is not None and not _sp(s, "svc-portal-old")["enabled"], "the retired account was deleted or re-enabled"),
        lambda s: yes(_sp(s, "svc-sql").get("spns") == ["MSSQLSvc/sql01.corp.fixitlab.local:1433"], "another service account's SPN was changed"),
    ],
    limitations=["SPNs are plain lists on accounts; the KDC's decision to issue a ticket is modelled as 'exactly one holder', and the klist error texts are simplified."])


# ═════ 5. win-profile-corrupt-temp ═══════════════════════════════════════════════════════════════════════════════════

PL = "HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\ProfileList"
SID = "S-1-5-21-1004336348-1177238915-682003330-1108"


def _setup_profile(state):
    world, win = prep(state, "WS-ENG-04", ip="10.0.2.44")
    host = "WS-ENG-04"
    ws.reg_set(win, host, PL + "\\" + SID, "ProfileImagePath", "C:\\Users\\TEMP", "ExpandString")
    ws.reg_set(win, host, PL + "\\" + SID, "State", 0, "DWord")
    ws.reg_set(win, host, PL + "\\" + SID, "RefCount", 1, "DWord")
    ws.reg_set(win, host, PL + "\\" + SID + ".bak", "ProfileImagePath", "C:\\Users\\agarcia", "ExpandString")
    ws.reg_set(win, host, PL + "\\" + SID + ".bak", "State", 32768, "DWord")
    ws.reg_set(win, host, PL + "\\" + SID + ".bak", "RefCount", 2, "DWord")
    ws.reg_set(win, host, PL + "\\S-1-5-21-1004336348-1177238915-682003330-500", "ProfileImagePath", "C:\\Users\\Administrator", "ExpandString")
    for d in ("C:\\Users\\agarcia", "C:\\Users\\agarcia\\Documents", "C:\\Users\\TEMP"):
        add_dir(win, host, d)
    add_file(win, host, "C:\\Users\\agarcia\\NTUSER.DAT", 6_000_000, age_days=0.3)
    add_file(win, host, "C:\\Users\\agarcia\\Documents\\budget-2027.xlsx", 480_000, age_days=2)
    t = win["clock"]
    m.add_event(win, host, "Application", 1511, "Warning", "Microsoft-Windows-User Profile Service", "Windows cannot find the local profile and is logging you on with a temporary profile. Changes you make to this profile will be lost when you log off.", ts=t - 2400)
    m.add_event(win, host, "Application", 1515, "Error", "Microsoft-Windows-User Profile Service", "Windows has backed up this user profile. Windows will automatically try to use the backed up profile the next time this user logs on.", ts=t - 2500)


def _pk(state, name):
    return ws.reg_key(_h(state, "WS-ENG-04"), PL + "\\" + name)


def _pr_diag(state):
    return yes(any(e["kind"] == "registry_list" and "profilelist" in e.get("path", "") for e in W(state)["evidence"]), "look at the profile list in the registry (Get-ChildItem on the ProfileList key) to see the SID key and its .bak twin")


def _pr_temp(state):
    ok, why = _pr_diag(state)
    if not ok:
        return False, why
    h = _h(state, "WS-ENG-04")
    temp = [k for k in ws.reg_subkeys(W(state), "WS-ENG-04", PL) if (ws.reg_get(W(state), "WS-ENG-04", PL + "\\" + k, "ProfileImagePath") or "").lower().endswith("\\temp")]
    return yes(not temp, "a profile key still points at C:\\Users\\TEMP (the temporary profile record)")


def _pr_restored(state):
    ok, why = _pr_temp(state)
    if not ok:
        return False, why
    subs = ws.reg_subkeys(W(state), "WS-ENG-04", PL)
    if any(k.lower() == SID.lower() + ".bak" for k in subs):
        return False, "the .bak key still exists: rename it back to the plain SID"
    return yes(any(k.lower() == SID.lower() for k in subs) and (ws.reg_get(W(state), "WS-ENG-04", PL + "\\" + SID, "ProfileImagePath") or "").lower() == "c:\\users\\agarcia",
               "the SID key must point at C:\\Users\\agarcia")


def _pr_state(state):
    ok, why = _pr_restored(state)
    if not ok:
        return False, why
    return yes(ws.reg_get(W(state), "WS-ENG-04", PL + "\\" + SID, "State") == 0 and ws.reg_get(W(state), "WS-ENG-04", PL + "\\" + SID, "RefCount") == 0, "State and RefCount must both be 0 on the restored key")


register(
    "win-profile-corrupt-temp", title="Ana Garcia keeps getting a temporary profile and her files are 'missing'",
    ticket="Ana Garcia signs in to WS-ENG-04 and gets 'We can't sign in to your account' then a temporary profile: her desktop and documents are gone (they are still in C:\\Users\\agarcia). The profile "
           "service created a new key for her SID and renamed the real one to '.bak'. Repair the ProfileList registry keys so her real profile loads again, without deleting any files. "
           "You are on WS-ENG-04.",
    setup=_setup_profile,
    tasks=[
        ("diagnose", "List the ProfileList keys and read each one's ProfileImagePath", "Get-ChildItem 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\ProfileList' | ForEach-Object { Get-ItemProperty $_.PSPath }.", _pr_diag),
        ("remove_temp", "The key that points at C:\\Users\\TEMP is removed", "Remove-Item 'HKLM:\\...\\ProfileList\\" + SID + "' -Recurse (the one WITHOUT .bak).", _pr_temp),
        ("restore", "The .bak key is renamed back to the plain SID", "Rename-Item 'HKLM:\\...\\ProfileList\\" + SID + ".bak' -NewName " + SID + ".", _pr_restored),
        ("state", "State and RefCount are 0 on the restored key", "Set-ItemProperty on State and RefCount, value 0.", _pr_state),
    ],
    constraints=[
        lambda s: yes(all(k in _h(s, "WS-ENG-04")["fs"] for k in ("C:\\Users\\agarcia\\NTUSER.DAT", "C:\\Users\\agarcia\\Documents\\budget-2027.xlsx")), "the user's profile files were deleted"),
        lambda s: yes(ws.reg_exists(W(s), "WS-ENG-04", PL + "\\S-1-5-21-1004336348-1177238915-682003330-500"), "another profile's key was removed"),
    ],
    limitations=["Only the ProfileList registry keys and the profile folder are modelled; the User Profile Service, ntuser.dat loading and roaming/FSLogix profiles are not."])


# ═════ 6. win-sql-domain-profile-lost ════════════════════════════════════════════════════════════════════════════════

def _setup_nla(state):
    world, win = prep(state, "SQL01", ip="10.0.1.40")
    world["services"].append(_svc("NlaSvc", "Network Location Awareness", "running", "automatic", ["RpcSs"]))
    world["services"].append(_svc("MSSQLSERVER", "SQL Server (MSSQLSERVER)", "running", "automatic", binary="C:\\Program Files\\Microsoft SQL Server\\MSSQL16.MSSQLSERVER\\MSSQL\\Binn\\sqlservr.exe"))
    h = win["hosts"]["SQL01"]
    h["dns_servers"] = ["192.168.50.2"]
    h["net_profile"] = "Public"
    h["listeners"] = [{"port": 1433, "process": "sqlservr"}]
    win["firewall"]["rules"] = [_rule("SQL-In-TCP-1433", "SQL Server (TCP-In)", "SQL Server", True, "Allow", port="1433", remote="10.0.1.0/24", profiles=("Domain",)),
                                _rule("CoreNet-ICMP4-In", "Core Networking - Echo Request (ICMPv4-In)", "Core Networking", True, "Allow", port="Any", proto="ICMPv4")]
    t = win["clock"]
    m.add_event(win, "SQL01", "Microsoft-Windows-NetworkProfile/Operational", 10000, "Information", "Microsoft-Windows-NetworkProfile", "Network Connected: Name: Unidentified network, Category: Public", ts=t - 3 * 3600)
    m.add_event(win, "SQL01", "System", 5719, "Error", "NETLOGON", "This computer was not able to set up a secure session with a domain controller in domain CORP due to the following: There are currently no logon servers available to service the logon request.", ts=t - 3 * 3600)


def _sq(state):
    return _h(state, "SQL01")


def _nla_diag(state):
    return yes(seen(state, "netprofile_query"), "check the network category (Get-NetConnectionProfile) and the DNS servers (Get-DnsClientServerAddress)")


def _nla_dns(state):
    ok, why = _nla_diag(state)
    if not ok:
        return False, why
    dcs = {h["ip"] for h in W(state)["hosts"].values() if h.get("kind") == "dc"}
    return yes(any(d in dcs for d in _sq(state).get("dns_servers", [])), "this server's DNS servers do not include a domain controller, so it cannot find the domain")


def _nla_profile(state):
    ok, why = _nla_dns(state)
    if not ok:
        return False, why
    return yes(_sq(state).get("net_profile") == "DomainAuthenticated", "the network is still not recognised as the domain network (restart the Network Location Awareness service or the adapter once DNS is right)")


def _nla_reach(state):
    ok, why = _nla_profile(state)
    if not ok:
        return False, why
    return yes(any(e["kind"] == "tcp_test" and e.get("src") == "WIN-SRV-APP01" and e.get("dst") == "SQL01" and e.get("port") == 1433 and e.get("ok") in (True, "True") for e in W(state)["evidence"]),
               "prove the app server can reach SQL on 1433: Invoke-Command -ComputerName WIN-SRV-APP01 -ScriptBlock { Test-NetConnection SQL01 -Port 1433 }")


register(
    "win-sql-domain-profile-lost", title="The app tier cannot reach SQL01 on 1433 after the NIC maintenance",
    ticket="After last night's NIC maintenance the application servers cannot connect to SQL Server on SQL01 (port 1433). SQL is running. The SQL firewall rule is scoped to the Domain profile and the "
           "app subnet, as the security standard requires, and must stay that way. Find out why the rule no longer applies and fix the cause, do not open the firewall. Prove the app server "
           "can connect. You are on SQL01.",
    setup=_setup_nla,
    tasks=[
        ("diagnose", "Check the network category and the DNS client settings", "Get-NetConnectionProfile; Get-DnsClientServerAddress; Get-NetFirewallRule -DisplayName 'SQL*'.", _nla_diag),
        ("dns", "SQL01 uses the domain controllers for DNS", "Set-DnsClientServerAddress -InterfaceAlias Ethernet0 -ServerAddresses 10.0.1.10,10.0.1.11.", _nla_dns),
        ("profile", "The network is detected as the domain network again", "Restart-Service NlaSvc -Force (or Restart-NetAdapter), then Get-NetConnectionProfile shows DomainAuthenticated.", _nla_profile),
        ("reach", "The app server can connect to SQL01:1433", "Invoke-Command -ComputerName WIN-SRV-APP01 -ScriptBlock { Test-NetConnection SQL01 -Port 1433 }.", _nla_reach),
    ],
    constraints=[
        lambda s: yes(W(s)["firewall"]["profiles"].get("Public", True) and W(s)["firewall"]["profiles"].get("Domain", True), "a firewall profile was turned off"),
        lambda s: yes(len([r for r in W(s)["firewall"]["rules"] if "1433" in str(r.get("local_port"))]) == 1 and [r for r in W(s)["firewall"]["rules"] if r["name"] == "SQL-In-TCP-1433"][0]["profiles"] == ["Domain"]
                      and [r for r in W(s)["firewall"]["rules"] if r["name"] == "SQL-In-TCP-1433"][0]["remote"] == "10.0.1.0/24", "the SQL firewall rule was changed or another rule for 1433 was added"),
    ],
    limitations=["The network category is recomputed only when the NLA service restarts, the adapter restarts or the server boots, and is DomainAuthenticated only when a domain controller is reachable by DNS; NLA probing, IPv6 and multi-NIC servers are not modelled."])


# ═════ 7. win-time-skew-kerberos ═════════════════════════════════════════════════════════════════════════════════════

def _setup_time(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    h = win["hosts"]["WIN-SRV-APP01"]
    ws.reg_set(win, "WIN-SRV-APP01", "HKLM:\\SYSTEM\\CurrentControlSet\\Services\\W32Time\\Parameters", "Type", "NoSync", "String")
    ws.reg_set(win, "WIN-SRV-APP01", "HKLM:\\SYSTEM\\CurrentControlSet\\Services\\W32Time\\Parameters", "NtpServer", "time.windows.com,0x9", "String")
    h["time_offset"] = 540.0
    h["last_sync"] = win["clock"] - 4 * 86400
    t = win["clock"]
    m.add_event(win, "WIN-SRV-APP01", "System", 36, "Warning", "Microsoft-Windows-Time-Service", "The time service has not been able to synchronize the system time for 86400 seconds because none of the time providers has been able to provide a usable time sample.", ts=t - 3600)
    m.add_event(win, "WIN-SRV-APP01", "Security", 4771, "Information", "Microsoft-Windows-Security-Auditing", "Kerberos pre-authentication failed.\n\nFailure Code:\t\t0x25\n(KRB_AP_ERR_SKEW: clock skew too great)", ts=t - 1200)


def _wapp(state):
    return _h(state, "WIN-SRV-APP01")


def _tm_diag(state):
    return yes(seen(state, "w32tm_query"), "look at the time source and offset first (w32tm /query /status, w32tm /query /configuration)")


def _tm_type(state):
    ok, why = _tm_diag(state)
    if not ok:
        return False, why
    from .windows_ps_dir import w32_type
    return yes(w32_type(_ctx_app(state), "WIN-SRV-APP01") == "NT5DS", "the time service is not configured to sync from the domain hierarchy (Type is not NT5DS)")


def _ctx_app(state):
    from .windows_ps import Ctx
    return Ctx(WORLD(state), "WIN-SRV-APP01", vars={})


def _tm_synced(state):
    ok, why = _tm_type(state)
    if not ok:
        return False, why
    svc = m.find_service(WORLD(state), "WIN-SRV-APP01", "W32Time")
    if svc["status"] != "running":
        return False, "the Windows Time service is not running"
    return yes(abs(_wapp(state).get("time_offset", 0)) < 2.0, f"the clock is still {abs(_wapp(state).get('time_offset', 0)):.0f} seconds off (resync: w32tm /resync /force)")


def _tm_verify(state):
    ok, why = _tm_synced(state)
    if not ok:
        return False, why
    win = W(state)
    rs = max([e["at"] for e in win["evidence"] if e["kind"] == "w32tm_resync"] + [0])
    return yes(any(e["kind"] == "klist_get" and e.get("host") == "WIN-SRV-APP01" and e.get("ok") in (True, "True") and e["at"] >= rs for e in win["evidence"]), "prove Kerberos works again: klist get cifs/dc01.corp.fixitlab.local")


register(
    "win-time-skew-kerberos", title="WIN-SRV-APP01 is 9 minutes ahead and Kerberos logons fail",
    ticket="Domain logons to WIN-SRV-APP01 fail intermittently and the Security log shows Kerberos errors (clock skew too great). The server's clock is about nine minutes fast and its time service "
           "was set to NoSync during a hardening exercise. Do not set the clock by hand: make the member server follow the domain hierarchy again, resync, and prove it can get a Kerberos ticket. "
           "You are on WIN-SRV-APP01.",
    setup=_setup_time,
    tasks=[
        ("diagnose", "Look at the time source and the offset", "w32tm /query /status; w32tm /query /configuration; w32tm /stripchart /computer:DC01 /samples:3 /dataonly.", _tm_diag),
        ("config", "The time service syncs from the domain hierarchy", "w32tm /config /syncfromflags:domhier /update (the service rereads its configuration).", _tm_type),
        ("sync", "The clock is within 2 seconds of the domain", "w32tm /resync /force.", _tm_synced),
        ("verify", "A Kerberos ticket can be requested after the resync", "klist get cifs/dc01.corp.fixitlab.local.", _tm_verify),
    ],
    constraints=[
        lambda s: yes((m.find_service(WORLD(s), "WIN-SRV-APP01", "W32Time") or {}).get("startup") in ("automatic", "automatic-delayed"), "the Windows Time service start type was changed"),
        lambda s: yes(abs(_h(s, "DC01").get("time_offset", 0)) < 1.0, "the domain controller's clock was changed"),
    ],
    limitations=["Clock offset is a number of seconds on each host; NTP stratum, poll intervals, virtualization time sync (VMICTimeSync) and leap-second handling are not modelled. Setting the clock by hand is refused in this lab."])
