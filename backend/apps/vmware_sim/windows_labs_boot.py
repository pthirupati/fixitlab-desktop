"""Boot, restart and process labs: a pending restart after patching, a service that does not survive a reboot, patch-restart compliance across
servers, and a runaway process that a scheduled task keeps respawning. All four are graded on the boot epoch, the service control manager,
the process table and the task scheduler of the Windows model (`windows_boot`)."""

from __future__ import annotations

from . import windows_boot as wb
from . import windows_model as m
from . import windows_sys as ws
from .windows_labs import W, WORLD, add_user, prep, register, seen, yes

PENDING_CBS = "hklm:\\software\\microsoft\\windows\\currentversion\\component based servicing\\rebootpending"
PENDING_WU = "hklm:\\software\\microsoft\\windows\\currentversion\\windowsupdate\\auto update\\rebootrequired"


def _svc(name, display, status, startup, depends=None, logon="LocalSystem", **extra):
    d = {"name": name, "display": display, "status": status, "startup": startup, "depends_on": list(depends or []), "logon": logon}
    d.update(extra)
    return d


def _boot(win, host):
    return wb.ensure_boot(win, host)


def _others_untouched(state, *hosts):
    bad = [h for h in hosts if _boot(W(state), h)["count"] > 0]
    return yes(not bad, "a server that was not part of the task was restarted: " + ", ".join(bad))


# ═════ 1. win-pending-reboot-patch ═══════════════════════════════════════════════════════════════════════════════════

KB = "KB5041160"


def _setup_pending(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    world["updates"] = [
        {"kb": "KB5031356", "title": "2026-09 Cumulative Update for Windows Server 2022", "status": "installed", "severity": "Critical", "reboot_required": True, "error_code": ""},
        {"kb": KB, "title": "2026-10 Cumulative Update for Windows Server 2022 (KB5041160)", "status": "pending", "severity": "Critical", "reboot_required": True,
         "requires_reboot": True, "error_code": ""},
    ]
    world["services"].append(_svc("FixitAppSvc", "Fixit Order Service", "stopped", "automatic", ["LanmanServer"], binary="C:\\Apps\\Fixit\\order.exe"))
    _boot(win, "WIN-SRV-APP01")["at"] = win["clock"] - 31 * m.DAY
    m.add_event(win, "WIN-SRV-APP01", "System", 7036, "Information", "Service Control Manager", "The Fixit Order Service service entered the stopped state.", ts=win["clock"] - 1800)


def _upd(state):
    return next(u for u in WORLD(state)["updates"] if u["kb"] == KB)


def _installed(state):
    return yes(_upd(state)["status"] == "installed", f"{KB} is not installed yet")


def _restarted_after(state):
    ok, why = _installed(state)
    if not ok:
        return False, why
    b = _boot(W(state), "WIN-SRV-APP01")
    return yes(b["count"] >= 1 and b["at"] >= _upd(state).get("installed_at", 0), "the server has not been restarted since the update was installed (the new boot time must be after the install)")


def _verified_after_boot(state):
    ok, why = _restarted_after(state)
    if not ok:
        return False, why
    win = W(state)
    b = _boot(win, "WIN-SRV-APP01")
    seen_clean = any(e["kind"] == "registry_exists" and e.get("host") == "WIN-SRV-APP01" and e.get("exists") in (False, "False") and e["at"] >= b["at"] for e in win["evidence"])
    svc = m.find_service(WORLD(state), "WIN-SRV-APP01", "FixitAppSvc")
    if ws.pending_reboot(m.host_obj(win, "WIN-SRV-APP01")):
        return False, "a restart is still pending"
    if svc["status"] != "running":
        return False, "FixitAppSvc is not running after the restart"
    return yes(seen_clean, "check the pending-restart markers again after the restart (Test-Path on the RebootPending / RebootRequired keys) to prove they are gone")


register(
    "win-pending-reboot-patch", title="Patched but not finished: the update is waiting for a restart",
    ticket="The security scanner still flags WIN-SRV-APP01 as missing the October cumulative update, KB5041160. The update is offered but not installed, and the order service "
           "FixitAppSvc was stopped for the patch window. Install the update the way Windows expects, finish it, and prove the server is clean and the service is back. "
           "Only restart this server: FS01, DC01 and DC02 are not part of this change. You are on WIN-SRV-APP01.",
    setup=_setup_pending,
    tasks=[
        ("inspect", "See which update is offered and the server's current uptime", "Get-WUHistory (or Get-HotFix, systeminfo) and note System Boot Time.",
         lambda s: yes(seen(s, "wu_history") or seen(s, "systeminfo"), "look at the update list and the boot time first")),
        ("install", f"{KB} is installed", f"Install-WindowsUpdate -KBArticleID {KB} -AcceptAll -IgnoreReboot.", _installed),
        ("restart", "The server restarted after the install, so the update is complete", "Restart-Computer -Force (shutdown /r /t 0 also works).", _restarted_after),
        ("verify", "After the restart no restart is pending and FixitAppSvc is running",
         "Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing\\RebootPending' should be False; Get-Service FixitAppSvc should be Running.", _verified_after_boot),
    ],
    constraints=[
        lambda s: _others_untouched(s, "FS01", "DC01", "DC02", "WS-ENG-04", "ADMIN-WS01"),
        lambda s: yes(_upd(s)["status"] != "failed" and any(u["kb"] == "KB5031356" and u["status"] == "installed" for u in WORLD(s)["updates"]), "an installed update was removed"),
        lambda s: yes(not W(s).get("damage"), "a critical file or process was damaged"),
    ],
    limitations=["Windows Update runs offline in this model: the update installs instantly and needs one restart. CBS / Windows Update restart markers are derived from the pending state, so deleting the keys does not clear them.",
                 "A restart takes about 90 seconds of lab time and signs you out of the console; the PowerShell session variables and working directory are reset."])


# ═════ 2. win-service-recovery-actions ═══════════════════════════════════════════════════════════════════════════════

def _setup_recovery(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    world["services"].append(_svc("FixitWorker", "Fixit Queue Worker", "stopped", "manual", ["LanmanServer"], binary="C:\\Apps\\Fixit\\worker.exe", flaky=True, recovery={"reset": 0, "actions": []}))
    t = win["clock"]
    _boot(win, "WIN-SRV-APP01")["at"] = t - 30 * 3600
    m.add_event(win, "WIN-SRV-APP01", "System", 7034, "Error", "Service Control Manager", "The Fixit Queue Worker service terminated unexpectedly.  It has done this 1 time(s).", ts=t - 10 * 3600)
    m.add_event(win, "WIN-SRV-APP01", "System", 6005, "Information", "EventLog", "The Event log service was started.", ts=t - 30 * 3600)
    m.add_event(win, "WIN-SRV-APP01", "System", 7036, "Information", "Service Control Manager", "The Fixit Queue Worker service entered the running state.", ts=t - 12 * 3600)


def _fw(state):
    return m.find_service(WORLD(state), "WIN-SRV-APP01", "FixitWorker")


def _diag_rec(state):
    return yes(any(e["kind"] == "service_query" and "fixitworker" in str(e.get("names", "")).lower() for e in W(state)["evidence"]), "look at the service (Get-Service, sc.exe qc, sc.exe qfailure) and its 7034 event first")


def _start_ok(state):
    return yes(_fw(state)["startup"] in ("automatic", "automatic-delayed"), "FixitWorker is still Manual: nothing starts it after a restart")


def _rec_ok(state):
    acts = (_fw(state).get("recovery") or {}).get("actions") or []
    good = bool(acts) and acts[0][0] == "restart" and 0 < acts[0][1] <= 300000
    return yes(good, "no recovery action: after a crash the service stays stopped. Set the first failure action to Restart the service within 5 minutes (sc.exe failure ... actions= restart/60000/...)")


def _proven(state):
    for ok, why in (_start_ok(state), _rec_ok(state)):
        if not ok:
            return False, why
    s = _fw(state)
    b = _boot(W(state), "WIN-SRV-APP01")
    if b["count"] < 1:
        return False, "restart the server to prove the service now comes up by itself"
    if s["status"] != "running":
        return False, "FixitWorker is not running after the restart (give it time: it crashes about 40 seconds after start and recovers)"
    return yes(s.get("recovered_count", 0) >= 1, "the service started, but you have not yet seen it crash and be restarted by the recovery action; wait a minute or two (Start-Sleep 90) and check again")


register(
    "win-service-recovery-actions", title="FixitWorker was down after the weekend restart and died on its own overnight",
    ticket="After the weekend maintenance restart the queue worker FixitWorker was not running until somebody started it by hand, and overnight it crashed once (event 7034) and stayed down until "
           "morning. Make it start with the server, and make Windows restart it when it crashes (first failure: restart within 5 minutes), then prove both by restarting this server and waiting. "
           "Do not change the account or binary the service uses. You are on WIN-SRV-APP01.",
    setup=_setup_recovery,
    tasks=[
        ("diagnose", "Read the service's configuration, its failure actions and the 7034 event", "Get-Service FixitWorker; sc.exe qc FixitWorker; sc.exe qfailure FixitWorker.", _diag_rec),
        ("startup", "FixitWorker starts automatically with the server", "Set-Service -Name FixitWorker -StartupType Automatic (or sc.exe config FixitWorker start= delayed-auto).", _start_ok),
        ("recovery", "The first failure action restarts the service within 5 minutes", "sc.exe failure FixitWorker reset= 86400 actions= restart/60000/restart/60000//0.",
         lambda s: _rec_ok(s) if _start_ok(s)[0] else (False, "fix the start type first")),
        ("proven", "After a restart the service comes up by itself, crashes and is restarted by Windows",
         "Restart-Computer -Force, then Start-Sleep 90 and Get-Service FixitWorker; the event log shows 7034 then 7031 then 7036.", _proven),
    ],
    constraints=[
        lambda s: yes(_fw(s)["logon"] == "LocalSystem" and _fw(s).get("binary") == "C:\\Apps\\Fixit\\worker.exe", "the service's account or binary path was changed"),
        lambda s: yes(not any(a[0] == "run" for a in (_fw(s).get("recovery") or {}).get("actions", [])), "a 'run program' recovery action was configured (not needed and not safe)"),
        lambda s: _others_untouched(s, "FS01", "DC01", "DC02"),
    ],
    limitations=["The worker is built to crash once, about 40 seconds after it starts; the crash and the recovery restart are produced by the Service Control Manager model as lab time passes."])


# ═════ 3. win-patch-reboot-compliance ════════════════════════════════════════════════════════════════════════════════

PEND_PATH = "HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing\\RebootPending"
TARGETS = ("FS01", "WIN-SRV-APP01", "DC02")


def _setup_compliance(state):
    world, win = prep(state, "ADMIN-WS01", ip="10.0.2.10", modules=("ActiveDirectory",))
    ws.set_pending_reboot(win["hosts"]["FS01"], "cbs")
    ws.set_pending_reboot(win["hosts"]["WIN-SRV-APP01"], "wu")
    ws.set_pending_reboot(win["hosts"]["DC02"], "cbs", "wu")
    for h in TARGETS:
        m.add_event(win, h, "System", 19, "Information", "Microsoft-Windows-WindowsUpdateClient", "Installation Successful: Windows successfully installed the following update: 2026-10 Cumulative Update for Windows Server 2022 (KB5041160)",
                    ts=win["clock"] - 5 * 3600)
    win["hosts"]["WIN-SRV-APP01"]["services"].append(_svc("FixitAppSvc", "Fixit Order Service", "running", "automatic", binary="C:\\Apps\\Fixit\\order.exe"))


def _audited(state):
    win = W(state)
    hosts = {e.get("host") for e in win["evidence"] if e["kind"] == "registry_exists" and "rebootpending" in str(e.get("path", ""))}
    need = {"FS01", "WIN-SRV-APP01", "DC02", "DC01"}
    return yes(need <= hosts, "check every server for a pending restart first (Invoke-Command ... { Test-Path '<RebootPending key>' }); missing: " + ", ".join(sorted(need - hosts)))


def _members_restarted(state):
    ok, why = _audited(state)
    if not ok:
        return False, why
    win = W(state)
    bad = [h for h in ("FS01", "WIN-SRV-APP01") if _boot(win, h)["count"] < 1]
    return yes(not bad, "still pending, not restarted: " + ", ".join(bad))


def _dc_restarted(state):
    ok, why = _members_restarted(state)
    if not ok:
        return False, why
    win = W(state)
    return yes(_boot(win, "DC02")["count"] >= 1 and _boot(win, "DC01")["count"] == 0, "DC02 has a pending restart and DC01 has none: restart DC02 only (never both domain controllers)")


def _all_clean(state):
    ok, why = _dc_restarted(state)
    if not ok:
        return False, why
    win = W(state)
    for h in TARGETS:
        ho = m.host_obj(win, h)
        if wb.is_down(win, h) or not ho.get("reachable", True):
            return False, f"{h} is still restarting (wait until it answers)"
        if ws.pending_reboot(ho):
            return False, f"{h} still has a pending restart"
        b = _boot(win, h)
        if not any(e["kind"] == "registry_exists" and e.get("host") == h and e.get("exists") in (False, "False") and e["at"] >= b["at"] for e in win["evidence"]):
            return False, f"check {h} again after its restart to confirm the marker is gone"
    svc = m.find_service(WORLD(state), "WIN-SRV-APP01", "FixitAppSvc")
    return yes(svc is not None and svc["status"] == "running", "FixitAppSvc on WIN-SRV-APP01 is not running after its restart")


register(
    "win-patch-reboot-compliance", title="Patch compliance: restart only the servers that are waiting for it",
    ticket="Last night's October cumulative update (KB5041160) was installed on the server estate, and the compliance report says some servers are still 'pending restart'. Find out which ones "
           "really are (the registry markers on each server), restart exactly those, keeping the domain controllers apart (never restart both at the same time) and DC01 alone if it is "
           "clean, then confirm every restarted server is back with nothing pending. You are on the admin workstation ADMIN-WS01 and have remoting to the servers.",
    setup=_setup_compliance,
    tasks=[
        ("audit", "Check all four servers (FS01, WIN-SRV-APP01, DC01, DC02) for a pending restart", "Invoke-Command -ComputerName FS01,WIN-SRV-APP01,DC01,DC02 -ScriptBlock { Test-Path 'HKLM:\\...\\Component Based Servicing\\RebootPending' }.", _audited),
        ("members", "FS01 and WIN-SRV-APP01 have been restarted", "Restart-Computer -ComputerName FS01,WIN-SRV-APP01 -Force.", _members_restarted),
        ("dc", "DC02 was restarted, DC01 was left alone", "Restart-Computer -ComputerName DC02 -Force (DC01 has nothing pending).", _dc_restarted),
        ("verify", "Every restarted server is back, nothing is pending, FixitAppSvc runs", "Wait for the servers to answer, then repeat the Test-Path check on each (Restart-Computer -Wait helps).", _all_clean),
    ],
    constraints=[
        lambda s: _others_untouched(s, "DC01", "WS-ENG-04", "ADMIN-WS01"),
        lambda s: yes(not W(s).get("damage"), "something was damaged on the way"),
    ],
    limitations=["Each server needs about 90 seconds of lab time to come back; remoting to it fails until then. Pending-restart markers are derived from each server's state and are cleared only by a real restart in the model.",
                 "Replication, cluster draining and maintenance-window tooling (WSUS, SCCM) are not modelled."])


# ═════ 4. win-runaway-process-cpu ════════════════════════════════════════════════════════════════════════════════════

def _setup_runaway(state):
    world, win = prep(state, "WIN-SRV-APP01", ip="10.0.1.15")
    world["services"].append(_svc("MSSQLSERVER", "SQL Server (MSSQLSERVER)", "running", "automatic", binary="C:\\Program Files\\Microsoft SQL Server\\MSSQL16.MSSQLSERVER\\MSSQL\\Binn\\sqlservr.exe", cpu_pct=14))
    add_user(world, "svc-report", "Report Service", ["Domain Users"], password_never_expires=True)
    h = win["hosts"]["WIN-SRV-APP01"]
    h["tasks"] = [
        {"name": "ReportCrunch", "state": "Ready", "run_as": f"{m.NETBIOS}\\svc-report", "author": f"{m.NETBIOS}\\svc-report", "desc": "Rebuilds the sales report cache every minute",
         "actions": [{"Execute": "C:\\Apps\\Reports\\reportgen.exe", "Arguments": "--rebuild", "WorkingDirectory": "C:\\Apps\\Reports"}], "triggers": [{"Type": "Once", "At": "repeat 1 min", "Enabled": True}]},
        {"name": "DefragScheduled", "state": "Ready", "run_as": "SYSTEM", "author": "Microsoft", "desc": "Optimize storage"},
        {"name": "GoogleUpdateTaskMachineCore", "state": "Ready", "run_as": "SYSTEM", "author": "Google LLC", "desc": "Keeps Google software up to date"},
    ]
    wb.add_proc(win, "WIN-SRV-APP01", "reportgen", cpu_pct=93, ws_mb=310, user=f"{m.NETBIOS}\\svc-report", starter={"kind": "task", "name": "ReportCrunch"}, respawn_s=45,
                path="C:\\Apps\\Reports\\reportgen.exe")
    m.add_event(win, "WIN-SRV-APP01", "Application", 1000, "Warning", "Application", "The CPU on WIN-SRV-APP01 has been above 90% for 40 minutes.", ts=win["clock"] - 2400)


def _proc(state, name):
    win = W(state)
    return [p for p in wb.processes(WORLD(state), "WIN-SRV-APP01") if p["ProcessName"].lower() == name]


def _task_rc(state):
    t = next((x for x in W(state)["hosts"]["WIN-SRV-APP01"]["tasks"] if x["name"] == "ReportCrunch"), None)
    return t


def _found(state):
    return yes(seen(state, "process_query"), "list the processes (Get-Process | Sort-Object CPU -Descending) to see what is using the CPU")


def _cause(state):
    ok, why = _found(state)
    return (False, why) if not ok else yes(seen(state, "task_query"), "something keeps starting it again: look at the scheduled tasks (Get-ScheduledTask) and who they run as")


def _stopped(state):
    ok, why = _cause(state)
    if not ok:
        return False, why
    t = _task_rc(state)
    if _proc(state, "reportgen"):
        return False, "reportgen.exe is still running"
    return yes(t is None or t["state"] == "Disabled", "the ReportCrunch task is still enabled, so reportgen.exe will be started again within a minute")


def _calm(state):
    ok, why = _stopped(state)
    if not ok:
        return False, why
    win = W(state)
    killed_at = max([k["at"] for k in win.get("killed", []) if k["name"] == "reportgen"] + [0])
    if wb.total_cpu_pct(WORLD(state), "WIN-SRV-APP01") > 40:
        return False, "the CPU is still high"
    return yes(any(e["kind"] == "process_query" and e["at"] > killed_at for e in win["evidence"]) or any(e["kind"] == "counter" for e in win["evidence"]),
               "look again (Get-Process or Get-Counter) after the change to confirm the CPU stays low, and that reportgen.exe does not come back")


register(
    "win-runaway-process-cpu", title="WIN-SRV-APP01 is pinned at 95% CPU and the culprit keeps coming back",
    ticket="WIN-SRV-APP01 has been at about 95% CPU since this morning and the order screens are slow. Find the process responsible, find out why killing it is not enough, and fix it "
           "without touching SQL Server or any system process. Leave the task's account alone: the report team will review the job tomorrow. You are on WIN-SRV-APP01.",
    setup=_setup_runaway,
    tasks=[
        ("find", "Find the process using the CPU", "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5; Get-Counter '\\Processor(_Total)\\% Processor Time'.", _found),
        ("cause", "Find what keeps starting it", "Get-ScheduledTask | Format-Table TaskName,State and the task's Actions; tasklist /v also shows the user.", _cause),
        ("stop", "reportgen.exe is stopped and cannot restart itself", "Disable-ScheduledTask -TaskName ReportCrunch (keeps it for the report team) and Stop-Process -Name reportgen -Force.", _stopped),
        ("calm", "The CPU is back to normal and you checked again after the change", "Get-Process / Get-Counter again; wait a minute (Start-Sleep 60) and confirm reportgen does not return.", _calm),
    ],
    constraints=[
        lambda s: yes((m.find_service(WORLD(s), "WIN-SRV-APP01", "MSSQLSERVER") or {}).get("status") == "running", "SQL Server was stopped or killed"),
        lambda s: yes(not W(s).get("damage") and not any(k["name"] in ("sqlservr", "lsass", "csrss", "svchost", "MsMpEng") for k in W(s).get("killed", [])), "a critical or unrelated process was killed"),
        lambda s: yes(m.find_user(WORLD(s), "svc-report")["enabled"] and (_task_rc(s) is None or _task_rc(s)["run_as"].lower().endswith("svc-report")), "the report account or its task identity was changed"),
        lambda s: yes(all(t["state"] == "Ready" for t in W(s)["hosts"]["WIN-SRV-APP01"]["tasks"] if t["name"] in ("DefragScheduled", "GoogleUpdateTaskMachineCore")), "unrelated scheduled tasks were disabled"),
    ],
    limitations=["CPU use is modelled per process (a fixed share while it runs); memory, handles and thread counts are plausible but do not change. The task fires its process again about 45 seconds after you stop it, while the task is enabled."])
