"""Operations cmdlets for the graded Windows console: scheduled tasks (create, change, run), service recovery (sc.exe failure), performance
counters, WinRM / PowerShell remoting, running a .ps1 under the execution policy.

State lives on the host dicts of `windows_model`; every cmdlet changes the same machine the GUI consoles and the grader read.
"""

from __future__ import annotations

import fnmatch
import re

from . import windows_boot as wb
from . import windows_model as m
from . import windows_sys as ws
from . import windows_ps_sys  # noqa: F401  (registers the system cmdlets this module builds on)
from .windows_ps import CMDLETS, EXTERNALS, PSDateTime, PSError, VIEWS, Ctx, _prop, cmdlet, external, text
from .windows_ps_cmds import _host, _obj, _items
from .windows_ps_roles import _task_obj as _old_task_obj, _tasks
from .windows_ps_script import to_str

# ═════ scheduled tasks ═══════════════════════════════════════════════════════════

RESULT_NAMES = {0: "The operation completed successfully.", 0x800710E0: "The operator or administrator has refused the request.", 0x80070002: "The system cannot find the file specified.",
                0x8007052E: "Logon failure: unknown user name or bad password.", 0xFFFD0000: "PowerShell could not run the script file (not found)."}


def _task(ctx: Ctx, name: str, cmd: str) -> dict:
    t = next((x for x in _tasks(ctx) if x["name"].lower() == (name or "").lower()), None)
    if not t:
        raise PSError(f"No MSFT_ScheduledTask objects found with property 'TaskName' equal to '{name}'.  Verify the value of the property and retry.", cmd, "ObjectNotFound",
                      f"CmdletizationQuery_NotFound_TaskName,{cmd}")
    return t


def _task_full(t: dict) -> dict:
    actions = [dict({"_t": "ScheduledTaskAction"}, **a) for a in (t.get("actions") or [])]
    trigs = [dict({"_t": "ScheduledTaskTrigger"}, **x) for x in (t.get("triggers") or [])]
    o = _old_task_obj(t)
    o.update(Actions=actions, Triggers=trigs, TaskName=t["name"], State=t["state"], URI="\\" + t["name"],
             Settings={"Enabled": t["state"] != "Disabled", "StartWhenAvailable": bool(t.get("start_when_available"))})
    return o


@cmdlet("Get-ScheduledTask", {"TaskName": "list", "TaskPath": "str"}, ["TaskName"])
def _get_task(ctx, a):
    names = a.get("taskname")
    out = []
    for t in _tasks(ctx):
        if not names or any(fnmatch.fnmatch(t["name"].lower(), n.lower()) for n in names):
            out.append(t)
    if names and not out and not any("*" in n for n in names):
        raise PSError(f"No MSFT_ScheduledTask objects found with property 'TaskName' equal to '{names[0]}'.  Verify the value of the property and retry.", "Get-ScheduledTask",
                      "ObjectNotFound", "CmdletizationQuery_NotFound_TaskName,Get-ScheduledTask")
    m.record_evidence(ctx.win, "task_query", host=ctx.host)
    return [_task_full(t) for t in out]


@cmdlet("Get-ScheduledTaskInfo", {"TaskName": "str"}, ["TaskName"], mandatory=["TaskName"], pipeline="TaskName")
def _get_taskinfo(ctx, a):
    name = a.get("taskname")
    if name is None:
        for o in _items(a):
            name = _prop(o, "TaskName")
    t = _task(ctx, name, "Get-ScheduledTaskInfo")
    m.record_evidence(ctx.win, "task_query", host=ctx.host)
    res = t.get("last_result")
    if res is None:
        res = 0x8007052E if t.get("stale_password") else 0
    last = t.get("last_run") or ctx.win["clock"] - 300
    nxt = ctx.win["clock"] + 300 if t["state"] != "Disabled" else None
    return [_obj("ScheduledTaskInfo", LastRunTime=PSDateTime(last), LastTaskResult=res, NextRunTime=PSDateTime(nxt) if nxt else None, NumberOfMissedRuns=t.get("missed", 0),
                 TaskName=t["name"], TaskPath="\\", _cols=["LastRunTime", "LastTaskResult", "NextRunTime", "NumberOfMissedRuns", "TaskName"])]


def run_task(ctx: Ctx, host: str, t: dict) -> int:
    """Execute a task's actions against the host's file tree; returns the Last Run Result."""
    win = ctx.win
    h = m.host_obj(win, host)
    t["last_run"] = win["clock"]
    if t["state"] == "Disabled":
        t["last_result"] = 0x800710E0
        return 0x800710E0
    if t.get("stale_password"):
        t["last_result"] = 0x8007052E
        return 0x8007052E
    for act in t.get("actions") or []:
        exe = act.get("Execute", "")
        args = act.get("Arguments", "") or ""
        low = exe.lower().rsplit("\\", 1)[-1]
        fs = h["fs"]
        if low in ("powershell.exe", "pwsh.exe", "cmd.exe"):
            mm = re.search(r"-file\s+(\"[^\"]+\"|'[^']+'|\S+)", args, re.I)
            if mm:
                script = mm.group(1).strip("\"'")
                f = next((v for k, v in fs.items() if k.lower() == script.lower()), None)
                if f is None:
                    t["last_result"] = 0xFFFD0000
                    return 0xFFFD0000
                for eff in f.get("effects", []):
                    _apply_effect(win, host, eff)
        else:
            full = exe.strip("\"")
            if ":" in full and not any(k.lower() == full.lower() for k in fs) and not full.lower().startswith("c:\\windows\\"):
                t["last_result"] = 0x80070002
                return 0x80070002
            f = next((v for k, v in fs.items() if k.lower() == full.lower()), None)
            for eff in (f or {}).get("effects", []):
                _apply_effect(win, host, eff)
    for eff in t.get("on_success", []):
        _apply_effect(win, host, eff)
    t["last_result"] = 0
    t["runs"] = t.get("runs", 0) + 1
    return 0


def _apply_effect(win: dict, host: str, eff: dict) -> None:
    h = m.host_obj(win, host)
    if eff.get("write"):
        p = eff["write"]
        old = h["fs"].get(p, {}).get("content", "") if eff.get("append") else ""
        body = old + eff.get("content", "ok") + "\n"
        h["fs"][p] = {"type": "file", "size": len(body), "mtime": win["clock"], "content": body}
    if eff.get("evidence"):
        m.record_evidence(win, eff["evidence"], host=host)


@cmdlet("Start-ScheduledTask", {"TaskName": "str", "TaskPath": "str"}, ["TaskName"], mandatory=["TaskName"], pipeline="TaskName", mutating=True)
def _start_task(ctx, a):
    t = _task(ctx, a["taskname"], "Start-ScheduledTask")
    run_task(ctx, ctx.host, t)
    ctx.win.setdefault("task_runs", []).append({"host": ctx.host, "task": t["name"], "result": t["last_result"], "at": ctx.win["clock"]})
    return []


@cmdlet("Enable-ScheduledTask", {"TaskName": "str", "TaskPath": "str"}, ["TaskName"], mandatory=["TaskName"], pipeline="TaskName", mutating=True)
def _enable_task(ctx, a):
    t = _task(ctx, a["taskname"], "Enable-ScheduledTask")
    t["state"] = "Ready"
    ctx.win.setdefault("task_changes", []).append({"host": ctx.host, "task": t["name"], "state": "Ready"})
    return [_task_full(t)]


@cmdlet("New-ScheduledTaskAction", {"Execute": "str", "Argument": "str", "WorkingDirectory": "str"}, ["Execute", "Argument"], mandatory=["Execute"])
def _new_task_action(ctx, a):
    return [{"_t": "ScheduledTaskAction", "Id": "", "Execute": a["execute"], "Arguments": a.get("argument", ""), "WorkingDirectory": a.get("workingdirectory", ""),
             "_cols": ["Execute", "Arguments", "WorkingDirectory"]}]


@cmdlet("New-ScheduledTaskTrigger", {"Daily": "sw", "Once": "sw", "Weekly": "sw", "AtStartup": "sw", "AtLogOn": "sw", "At": "str", "DaysInterval": "int", "RepetitionInterval": "str"}, [])
def _new_task_trigger(ctx, a):
    kind = "Daily" if a.get("daily") else "Weekly" if a.get("weekly") else "AtStartup" if a.get("atstartup") else "AtLogon" if a.get("atlogon") else "Once"
    if not any(a.get(k) for k in ("daily", "weekly", "atstartup", "atlogon", "once")):
        raise PSError("Parameter set cannot be resolved using the specified named parameters.", "New-ScheduledTaskTrigger", "InvalidArgument", "AmbiguousParameterSet")
    return [{"_t": "ScheduledTaskTrigger", "Type": kind, "At": a.get("at", ""), "Enabled": True, "_cols": ["Type", "At", "Enabled"]}]


@cmdlet("Set-ScheduledTask", {"TaskName": "str", "Action": "any", "Trigger": "any", "User": "str", "Password": "str", "TaskPath": "str"}, ["TaskName"], mandatory=["TaskName"], mutating=True)
def _set_task(ctx, a):
    t = _task(ctx, a["taskname"], "Set-ScheduledTask")
    if a.get("action") is not None:
        acts = a["action"] if isinstance(a["action"], list) else [a["action"]]
        t["actions"] = [{"Execute": x.get("Execute", ""), "Arguments": x.get("Arguments", ""), "WorkingDirectory": x.get("WorkingDirectory", "")} for x in acts if isinstance(x, dict)]
    if a.get("trigger") is not None:
        trs = a["trigger"] if isinstance(a["trigger"], list) else [a["trigger"]]
        t["triggers"] = [{"Type": x.get("Type", "Once"), "At": x.get("At", ""), "Enabled": True} for x in trs if isinstance(x, dict)]
    if a.get("user"):
        u = m.find_user(ctx.world, a["user"])
        if a["user"].upper() not in ("SYSTEM", "NT AUTHORITY\\SYSTEM") and not u and "\\" in a["user"] and a["user"].split("\\")[0].upper() == m.NETBIOS:
            raise PSError("No mapping between account names and security IDs was done.", "Set-ScheduledTask", "InvalidOperation")
        t["run_as"] = a["user"]
        if a.get("password"):
            t["stale_password"] = False
    elif a.get("password"):
        t["stale_password"] = False
    ctx.win.setdefault("task_changes", []).append({"host": ctx.host, "task": t["name"], "state": "Changed"})
    return [_task_full(t)]


@cmdlet("Register-ScheduledTask", {"TaskName": "str", "Action": "any", "Trigger": "any", "User": "str", "Password": "str", "RunLevel": "str", "Description": "str", "Force": "sw"},
        ["TaskName"], mandatory=["TaskName", "Action"], mutating=True)
def _register_task(ctx, a):
    if any(x["name"].lower() == a["taskname"].lower() for x in _tasks(ctx)) and not a.get("force"):
        raise PSError(f"Register-ScheduledTask : The task with this name already exists.", "Register-ScheduledTask", "ResourceExists", "HRESULT 0x800700b7")
    acts = a["action"] if isinstance(a["action"], list) else [a["action"]]
    trs = a.get("trigger")
    trs = [] if trs is None else (trs if isinstance(trs, list) else [trs])
    t = {"name": a["taskname"], "state": "Ready", "run_as": a.get("user") or f"{m.NETBIOS}\\Administrator", "author": f"{m.NETBIOS}\\Administrator", "desc": a.get("description", ""),
         "actions": [{"Execute": x.get("Execute", ""), "Arguments": x.get("Arguments", ""), "WorkingDirectory": x.get("WorkingDirectory", "")} for x in acts if isinstance(x, dict)],
         "triggers": [{"Type": x.get("Type", "Once"), "At": x.get("At", ""), "Enabled": True} for x in trs if isinstance(x, dict)]}
    _tasks(ctx)[:] = [x for x in _tasks(ctx) if x["name"].lower() != t["name"].lower()] + [t]
    ctx.win.setdefault("task_changes", []).append({"host": ctx.host, "task": t["name"], "state": "Registered"})
    return [_task_full(t)]


VIEWS["ScheduledTaskAction"] = ("table", ["Execute", "Arguments", "WorkingDirectory"])
VIEWS["ScheduledTaskTrigger"] = ("table", ["Type", "At", "Enabled"])

# the Disable-/Stop-/Unregister cmdlets keep their original implementations (registered by windows_ps_roles)

# ═════ service recovery (sc.exe failure / qfailure) ═════════════════════════════

_orig_sc = EXTERNALS["sc.exe"]


def _sc2(ctx: Ctx, args: list[str]) -> str:
    verb = args[0].lower() if args else ""
    if verb in ("failure", "qfailure", "failureflag", "qfailureflag", "qdescription"):
        if len(args) < 2:
            return f"[SC] {verb} needs a service name."
        s = m.find_service(ctx.world, ctx.host, args[1])
        if not s:
            return "[SC] OpenService FAILED 1060:\n\nThe specified service does not exist as an installed service.\n"
        if verb == "qfailure":
            m.record_evidence(ctx.win, "service_query", host=ctx.host, names=s["name"])
            rec = s.get("recovery") or {"reset": 0, "actions": []}
            lines = ["[SC] QueryServiceConfig2 SUCCESS", "", f"SERVICE_NAME: {s['name']}", f"        RESET_PERIOD (in seconds)    : {rec['reset']}", "        REBOOT_MESSAGE               : ",
                     "        COMMAND_LINE                 : "]
            if rec["actions"]:
                for i, (act, ms) in enumerate(rec["actions"]):
                    label = {"restart": "RESTART", "run": "RUN PROCESS", "reboot": "REBOOT", "": "NONE"}.get(act, "NONE")
                    pre = "        FAILURE_ACTIONS              : " if i == 0 else "                                       "
                    lines.append(f"{pre}{label} -- Delay = {ms} milliseconds.")
            else:
                lines.append("        FAILURE_ACTIONS              : ")
            return "\n".join(lines)
        if verb == "failure":
            opts: dict[str, str] = {}
            rest = args[2:]
            i = 0
            while i < len(rest):
                tok = rest[i]
                if tok.endswith("=") and i + 1 < len(rest):
                    opts[tok[:-1].lower()] = rest[i + 1]
                    i += 2
                    continue
                if "=" in tok:
                    k, _, v = tok.partition("=")
                    opts[k.lower()] = v
                i += 1
            if "actions" not in opts and "reset" not in opts:
                return "[SC] ChangeServiceConfig2 FAILED 87:\n\nThe parameter is incorrect.\n"
            acts: list[tuple[str, int]] = []
            if "actions" in opts:
                parts = opts["actions"].strip("\"").split("/")
                for j in range(0, len(parts) - 1, 2):
                    kind = parts[j].lower()
                    if kind not in ("restart", "run", "reboot", ""):
                        return "[SC] ChangeServiceConfig2 FAILED 87:\n\nThe parameter is incorrect.\n"
                    try:
                        acts.append((kind, int(parts[j + 1] or 0)))
                    except ValueError:
                        return "[SC] ChangeServiceConfig2 FAILED 87:\n\nThe parameter is incorrect.\n"
            try:
                reset = int(opts.get("reset", (s.get("recovery") or {}).get("reset", 0)))
            except ValueError:
                return "[SC] ChangeServiceConfig2 FAILED 87:\n\nThe parameter is incorrect.\n"
            s["recovery"] = {"reset": reset, "actions": acts or (s.get("recovery") or {}).get("actions", [])}
            first = s["recovery"]["actions"][0] if s["recovery"]["actions"] else ("", 0)
            s["recovery_restart"] = first[1] / 1000.0 if first[0] == "restart" else 0
            ctx.mutated = True
            ctx.win.setdefault("service_changes", []).append({"host": ctx.host, "service": s["name"], "recovery": s["recovery"]})
            return "[SC] ChangeServiceConfig2 SUCCESS"
        return f"[SC] {verb} is not supported in this lab console."
    if verb == "config" and len(args) > 2:
        s = m.find_service(ctx.world, ctx.host, args[1])
        opts: dict[str, str] = {}
        rest = args[2:]
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok.endswith("=") and i + 1 < len(rest):
                opts[tok[:-1].lower()] = rest[i + 1]
                i += 2
                continue
            if "=" in tok:
                k, _, v = tok.partition("=")
                opts[k.lower()] = v
            i += 1
        if s is not None and "binpath" in opts:
            s["binary"] = opts["binpath"]
            s.pop("resolved_exe", None)
            ctx.mutated = True
            ctx.win.setdefault("service_changes", []).append({"host": ctx.host, "service": s["name"], "binpath": opts["binpath"]})
    return _orig_sc(ctx, args)


EXTERNALS["sc.exe"] = _sc2
EXTERNALS["sc.exe.exe"] = _sc2

# ═════ performance counters ══════════════════════════════════════════════════════


@cmdlet("Get-Counter", {"Counter": "list", "SampleInterval": "int", "MaxSamples": "int", "ComputerName": "str"}, ["Counter"])
def _get_counter(ctx, a):
    host = _host(ctx, a.get("computername"))
    names = a.get("counter") or ["\\Processor(_Total)\\% Processor Time"]
    rows = []
    for n in names:
        low = n.lower()
        if "processor(_total)\\% processor time" in low:
            v = wb.total_cpu_pct(ctx.world, host)
        elif "memory\\available mbytes" in low:
            v = 4096.0
        elif "memory\\% committed bytes in use" in low:
            v = 38.0
        elif "physicaldisk(_total)\\% disk time" in low:
            v = 6.0
        else:
            raise PSError(f"Get-Counter : The specified counter path could not be interpreted. ({n})", "Get-Counter", "InvalidResult", "CounterApiError")
        rows.append((f"\\\\{host.lower()}{n}", v))
    m.record_evidence(ctx.win, "counter", host=host)
    lines = ["", "Timestamp                 CounterSamples", "---------                 --------------", f"{m.human(ctx.win['clock'])}  "]
    for p, v in rows:
        lines += [f"{p} :", f"{v:.6f}", ""]
    return [text("\n".join(lines))]


# ═════ WinRM / PowerShell remoting ═══════════════════════════════════════════════

def winrm_error(src: str, dst: str, reason: str) -> PSError:
    if reason == "listener":
        msg = (f"Connecting to remote server {dst} failed with the following error message : The client cannot connect to the destination specified in the request. Verify that "
               "the service on the destination is running and is accepting requests. Consult the logs and documentation for the WS-Management service running on the destination, "
               "most commonly IIS or WinRM. If the destination is the WinRM service, run the following command on the destination to analyze and configure the WinRM service: "
               "\"winrm quickconfig\". For more information, see the about_Remote_Troubleshooting Help topic.")
    else:
        msg = (f"Connecting to remote server {dst} failed with the following error message : WinRM cannot complete the operation. Verify that the specified computer name is valid, that the "
               "computer is accessible over the network, and that a firewall exception for the WinRM service is enabled and allows access from this computer. By default, the WinRM firewall "
               "exception for public profiles limits access to remote computers within the same local subnet.")
    return PSError(msg, "", "OpenError", "PSSessionStateBroken")


def winrm_check(ctx: Ctx, dst: str) -> None:
    """Raise the WinRM error a real client would get when `dst` is not ready for remoting from the console host."""
    h = m.host_obj(ctx.win, dst)
    wr = h.get("winrm") if h else None
    if not wr:
        return
    svc = m.find_service(ctx.world, dst, "WinRM")
    if svc is None or svc["status"] != "running":
        raise winrm_error(ctx.host, dst, "listener")
    if not wr.get("listener"):
        raise winrm_error(ctx.host, dst, "listener")
    if not wr.get("fw_rule"):
        raise winrm_error(ctx.host, dst, "firewall")
    if wr.get("fw_scope") and not m.in_cidr(m.host_obj(ctx.win, ctx.host)["ip"], wr["fw_scope"]):
        raise winrm_error(ctx.host, dst, "firewall")


@cmdlet("Test-WSMan", {"ComputerName": "str", "Authentication": "str"}, ["ComputerName"])
def _test_wsman(ctx, a):
    dst = a.get("computername") or ctx.host
    if dst in (".", "localhost"):
        dst = ctx.host
    hn = m.host_name(ctx.win, dst)
    if not hn:
        raise PSError(f"Test-WSMan : <f:WSManFault xmlns:f=\"http://schemas.microsoft.com/wbem/wsman/1/wsmanfault\" Code=\"2150858770\" Machine=\"{ctx.host}\"><f:Message>The client cannot connect to the destination specified in the request.</f:Message></f:WSManFault>",
                      "Test-WSMan", "ConnectionError", "WsManError")
    h = m.host_obj(ctx.win, hn)
    wr = h.get("winrm")
    if wr:
        svc = m.find_service(ctx.world, hn, "WinRM")
        if svc is None or svc["status"] != "running" or not wr.get("listener"):
            raise PSError(f"Test-WSMan : <f:WSManFault xmlns:f=\"http://schemas.microsoft.com/wbem/wsman/1/wsmanfault\" Code=\"2150859046\" Machine=\"{ctx.host}\"><f:Message>WinRM cannot complete the operation. "
                          f"Verify that the specified computer name is valid, that the computer is accessible over the network, and that a firewall exception for the WinRM service is enabled and allows access from this computer.</f:Message></f:WSManFault>",
                          "Test-WSMan", "ConnectionError", "WsManError")
        if hn != ctx.host:
            winrm_check(ctx, hn)
    m.record_evidence(ctx.win, "wsman_test", host=ctx.host, target=hn)
    return [text(f"\nwsmid           : http://schemas.dmtf.org/wbem/wsman/identity/1/wsmanidentity.xsd\nProtocolVersion : http://schemas.dmtf.org/wbem/wsman/1/wsman.xsd\nProductVendor   : Microsoft Corporation\nProductVersion  : OS: 0.0.0 SP: 0.0 Stack: 3.0")]


@cmdlet("Enable-PSRemoting", {"Force": "sw", "SkipNetworkProfileCheck": "sw"}, [], mutating=True)
def _enable_psremoting(ctx, a):
    if not a.get("force"):
        raise PSError("Enable-PSRemoting : confirmation required; add -Force (this console cannot answer prompts).", "Enable-PSRemoting", "OperationStopped")
    h = m.host_obj(ctx.win, ctx.host)
    wr = h.setdefault("winrm", {"listener": False, "fw_rule": False})
    svc = m.find_service(ctx.world, ctx.host, "WinRM")
    if svc is not None:
        svc["startup"] = "automatic"
        if svc["status"] != "running":
            svc["status"] = "running"
            m.add_event(ctx.win, ctx.host, "System", 7036, "Information", "Service Control Manager", "The Windows Remote Management (WS-Management) service entered the running state.")
    wr["listener"] = True
    wr["fw_rule"] = True
    wr.pop("fw_scope", None)
    ctx.win.setdefault("winrm_changes", []).append({"host": ctx.host, "enable_psremoting": True})
    return [text("\nWinRM has been updated to receive requests.\nWinRM service type changed successfully.\nWinRM service started.\n\nWinRM has been updated for remote management.\nCreated a WinRM listener on HTTP://* to accept WS-Man requests to any IP on this machine.\nWinRM firewall exception enabled.")]


@external("winrm", "winrm.cmd", "winrm.exe")
def _winrm(ctx, args):
    low = [x.lower() for x in args]
    h = m.host_obj(ctx.win, ctx.host)
    wr = h.get("winrm")
    if not args:
        return "Windows Remote Management Command Line Tool\n\nWindows Remote Management (WinRM) is the Microsoft implementation of the WS-Management Protocol."
    if low[0] in ("quickconfig", "qc"):
        if "-q" not in low and "/q" not in low:
            return "This lab console cannot answer the quickconfig prompt; add -q."
        if wr is None:
            return "WinRM service is already running on this machine.\nWinRM is already set up for remote management on this computer."
        svc = m.find_service(ctx.world, ctx.host, "WinRM")
        changed = []
        if svc is not None and (svc["status"] != "running" or svc["startup"] == "disabled"):
            svc["startup"] = "automatic" if svc["startup"] == "disabled" else svc["startup"]
            svc["status"] = "running"
            changed.append("WinRM service started.")
        if not wr.get("listener"):
            wr["listener"] = True
            changed.append("Created a WinRM listener on HTTP://* to accept WS-Man requests to any IP on this machine.")
        if not wr.get("fw_rule"):
            wr["fw_rule"] = True
            wr.pop("fw_scope", None)
            changed.append("WinRM firewall exception enabled.")
        ctx.mutated = True
        if not changed:
            return "WinRM service is already running on this machine.\nWinRM is already set up for remote management on this computer."
        return "WinRM has been updated for remote management.\n" + "\n".join(changed)
    if low[0] == "enumerate" and len(low) > 1 and "listener" in low[1]:
        m.record_evidence(ctx.win, "wsman_test", host=ctx.host, target=ctx.host)
        if wr is not None and not wr.get("listener"):
            return ""
        return f"Listener\n    Address = *\n    Transport = HTTP\n    Port = 5985\n    Hostname\n    Enabled = true\n    URLPrefix = wsman\n    CertificateThumbprint\n    ListeningOn = {h['ip']}, 127.0.0.1"
    return "This lab console supports: winrm quickconfig -q, winrm enumerate winrm/config/listener."


# ═════ run a script file under the execution policy ═════════════════════════════

def execution_policy(ctx: Ctx) -> tuple[str, str]:
    """(effective policy, scope that decides it) for the console host: MachinePolicy > UserPolicy > Process > CurrentUser > LocalMachine."""
    win = ctx.win
    pol = {}
    for scope, path in (("MachinePolicy", "HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\PowerShell"), ("UserPolicy", "HKCU:\\SOFTWARE\\Policies\\Microsoft\\Windows\\PowerShell")):
        if ws.reg_has(win, ctx.host, path, "EnableScripts") and int(ws.reg_get(win, ctx.host, path, "EnableScripts") or 0) == 1:
            pol[scope] = ws.reg_get(win, ctx.host, path, "ExecutionPolicy") or "Undefined"
    for scope, path in (("CurrentUser", "HKCU:\\SOFTWARE\\Microsoft\\PowerShell\\1\\ShellIds\\Microsoft.PowerShell"), ("LocalMachine", "HKLM:\\SOFTWARE\\Microsoft\\PowerShell\\1\\ShellIds\\Microsoft.PowerShell")):
        if ws.reg_has(win, ctx.host, path, "ExecutionPolicy"):
            pol[scope] = ws.reg_get(win, ctx.host, path, "ExecutionPolicy")
    for scope in ("MachinePolicy", "UserPolicy", "Process", "CurrentUser", "LocalMachine"):
        if scope == "Process" and ctx.vars.get("__ep_process"):
            return ctx.vars["__ep_process"], "Process"
        if pol.get(scope) not in (None, "Undefined"):
            return pol[scope], scope
    return "Restricted" if m.host_obj(win, ctx.host).get("kind") == "client" else "RemoteSigned", "Default"


def run_script_file(ctx: Ctx, path: str) -> list:
    from .windows_ps_cmds import _abs, _fs
    from .windows_ps_script import run_statements
    p = _abs(ctx, path.strip("\"'"))
    f = next((v for k, v in _fs(ctx).items() if k.lower() == p.lower()), None)
    if f is None:
        raise PSError(f"The term '{path}' is not recognized as the name of a cmdlet, function, script file, or operable program. Check the spelling of the name, or if a path was "
                      "included, verify that the path is correct and try again.", path, "ObjectNotFound", "CommandNotFoundException")
    if not p.lower().endswith(".ps1"):
        raise PSError(f"'{path}' is not a PowerShell script; this lab console runs .ps1 files only.", path, "NotImplemented")
    eff, scope = execution_policy(ctx)
    low = eff.lower()
    signed = bool(f.get("signed")) and f.get("signed_valid", True)
    blocked = False
    why = ""
    if low in ("restricted",):
        blocked, why = True, f"{p} cannot be loaded because running scripts is disabled on this system. For more information, see about_Execution_Policies at https:/go.microsoft.com/fwlink/?LinkID=135170."
    elif low == "allsigned" and not signed:
        blocked, why = True, f"{p} cannot be loaded. The file {p} is not digitally signed. You cannot run this script on the current system. For more information about running scripts and setting execution policy, see about_Execution_Policies at https:/go.microsoft.com/fwlink/?LinkID=135170."
    elif low == "remotesigned" and f.get("zone") and not signed:
        blocked, why = True, f"{p} cannot be loaded. The file {p} is not digitally signed. You cannot run this script on the current system. For more information about running scripts and setting execution policy, see about_Execution_Policies at https:/go.microsoft.com/fwlink/?LinkID=135170."
    if blocked:
        m.record_evidence(ctx.win, "script_blocked", host=ctx.host, path=p.lower())
        raise PSError(why, path, "SecurityError", "UnauthorizedAccess")
    m.record_evidence(ctx.win, "script_run", host=ctx.host, path=p.lower())
    ctx.mutated = True
    ctx.win.setdefault("scripts_run", []).append({"host": ctx.host, "path": p, "at": ctx.win["clock"]})
    for eff_ in f.get("effects", []):
        _apply_effect(ctx.win, ctx.host, eff_)
    return run_statements(ctx, f.get("content", ""))


@cmdlet("Get-ExecutionPolicy", {"List": "sw", "Scope": "str"}, ["Scope"])
def _get_ep(ctx, a):
    win = ctx.win
    rows = []
    for scope, path in (("MachinePolicy", "HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\PowerShell"), ("UserPolicy", "HKCU:\\SOFTWARE\\Policies\\Microsoft\\Windows\\PowerShell")):
        v = "Undefined"
        if ws.reg_has(win, ctx.host, path, "EnableScripts") and int(ws.reg_get(win, ctx.host, path, "EnableScripts") or 0) == 1:
            v = ws.reg_get(win, ctx.host, path, "ExecutionPolicy") or "Undefined"
        rows.append((scope, v))
    rows.append(("Process", ctx.vars.get("__ep_process") or "Undefined"))
    for scope, path in (("CurrentUser", "HKCU:\\SOFTWARE\\Microsoft\\PowerShell\\1\\ShellIds\\Microsoft.PowerShell"), ("LocalMachine", "HKLM:\\SOFTWARE\\Microsoft\\PowerShell\\1\\ShellIds\\Microsoft.PowerShell")):
        rows.append((scope, ws.reg_get(win, ctx.host, path, "ExecutionPolicy") if ws.reg_has(win, ctx.host, path, "ExecutionPolicy") else "Undefined"))
    m.record_evidence(win, "execpolicy_read", host=ctx.host)
    if a.get("list"):
        return [_obj("ExecutionPolicyListItem", Scope=s, ExecutionPolicy=v, _cols=["Scope", "ExecutionPolicy"]) for s, v in rows]
    if a.get("scope"):
        for s, v in rows:
            if s.lower() == a["scope"].lower():
                return [text(v)]
        raise PSError(f"Cannot validate argument on parameter 'Scope'. The argument \"{a['scope']}\" does not belong to the set \"Process,CurrentUser,LocalMachine,UserPolicy,MachinePolicy\".", "Get-ExecutionPolicy", "InvalidData")
    return [text(execution_policy(ctx)[0])]


VIEWS["ExecutionPolicyListItem"] = ("table", ["Scope", "ExecutionPolicy"])


@cmdlet("Set-ExecutionPolicy", {"ExecutionPolicy": "str", "Scope": "str", "Force": "sw"}, ["ExecutionPolicy", "Scope"], mandatory=["ExecutionPolicy"], mutating=True)
def _set_ep(ctx, a):
    pol = a["executionpolicy"]
    valid = {"restricted": "Restricted", "allsigned": "AllSigned", "remotesigned": "RemoteSigned", "unrestricted": "Unrestricted", "bypass": "Bypass", "undefined": "Undefined", "default": "Restricted"}
    if pol.lower() not in valid:
        raise PSError(f"Cannot validate argument on parameter 'ExecutionPolicy'. The argument \"{pol}\" does not belong to the set \"AllSigned,Bypass,Default,RemoteSigned,Restricted,Undefined,Unrestricted\" specified by the ValidateSet attribute.",
                      "Set-ExecutionPolicy", "InvalidData")
    if not a.get("force"):
        raise PSError("Set-ExecutionPolicy : confirmation required; add -Force (this console cannot answer prompts).", "Set-ExecutionPolicy", "OperationStopped")
    scope = (a.get("scope") or "LocalMachine")
    if scope.lower() == "process":
        ctx.vars["__ep_process"] = valid[pol.lower()]
        return []
    path = {"localmachine": "HKLM:\\SOFTWARE\\Microsoft\\PowerShell\\1\\ShellIds\\Microsoft.PowerShell", "currentuser": "HKCU:\\SOFTWARE\\Microsoft\\PowerShell\\1\\ShellIds\\Microsoft.PowerShell"}.get(scope.lower())
    if not path:
        raise PSError(f"Cannot validate argument on parameter 'Scope'. The argument \"{scope}\" does not belong to the set.", "Set-ExecutionPolicy", "InvalidData")
    ws.reg_set(ctx.win, ctx.host, path, "ExecutionPolicy", valid[pol.lower()], "String")
    ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": path.lower(), "key": "executionpolicy", "value": valid[pol.lower()]})
    eff, eff_scope = execution_policy(ctx)
    if eff_scope in ("MachinePolicy", "UserPolicy") and eff.lower() != valid[pol.lower()].lower():
        raise PSError(f"Set-ExecutionPolicy : Windows PowerShell updated your execution policy successfully, but the setting is overridden by a policy defined at a more specific scope.  Due to the override, your shell will retain its current effective execution policy of {eff}. Type \"Get-ExecutionPolicy -List\" to view your execution policy settings.",
                      "Set-ExecutionPolicy", "PermissionDenied", "ExecutionPolicyOverride,Microsoft.PowerShell.Commands.SetExecutionPolicyCommand")
    return []


@cmdlet("Get-AuthenticodeSignature", {"FilePath": "list"}, ["FilePath"], mandatory=["FilePath"])
def _get_sig(ctx, a):
    from .windows_ps_cmds import _abs, _fs
    out = []
    for fp in a["filepath"]:
        p = _abs(ctx, fp)
        f = next((v for k, v in _fs(ctx).items() if k.lower() == p.lower()), None)
        if f is None:
            raise PSError(f"Cannot find path '{p}' because it does not exist.", "Get-AuthenticodeSignature", "ObjectNotFound", "PathNotFound")
        st = "Valid" if f.get("signed") and f.get("signed_valid", True) else "HashMismatch" if f.get("signed") else "NotSigned"
        out.append(_obj("Signature", Path=p, Status=st, StatusMessage={"Valid": "Signature verified.", "NotSigned": "The file is not digitally signed.", "HashMismatch": "The contents of file have been tampered."}[st],
                        SignerCertificate=f.get("signer", ""), _cols=["Path", "Status", "StatusMessage"]))
    return out


VIEWS["Signature"] = ("table", ["Path", "Status", "StatusMessage"])


@cmdlet("Set-AuthenticodeSignature", {"FilePath": "list", "Certificate": "any", "TimestampServer": "str"}, ["FilePath", "Certificate"], mandatory=["FilePath", "Certificate"], mutating=True)
def _set_sig(ctx, a):
    from .windows_ps_cmds import _abs, _fs
    cert = a["certificate"]
    cert = cert[0] if isinstance(cert, list) and cert else cert
    if not isinstance(cert, dict) or cert.get("_t") != "X509Certificate2":
        raise PSError("Set-AuthenticodeSignature : Cannot convert the value to a certificate.", "Set-AuthenticodeSignature", "InvalidArgument")
    if "Code Signing" not in (cert.get("EnhancedKeyUsageList") or []):
        raise PSError("Set-AuthenticodeSignature : Cannot sign code. The specified certificate is not suitable for code signing.", "Set-AuthenticodeSignature", "InvalidArgument")
    if not cert.get("HasPrivateKey"):
        raise PSError("Set-AuthenticodeSignature : The certificate has no private key.", "Set-AuthenticodeSignature", "InvalidArgument")
    if cert.get("Expired"):
        raise PSError("Set-AuthenticodeSignature : The certificate is expired and cannot be used for signing.", "Set-AuthenticodeSignature", "InvalidArgument")
    out = []
    for fp in a["filepath"]:
        p = _abs(ctx, fp)
        f = next((v for k, v in _fs(ctx).items() if k.lower() == p.lower()), None)
        if f is None:
            raise PSError(f"Cannot find path '{p}' because it does not exist.", "Set-AuthenticodeSignature", "ObjectNotFound", "PathNotFound")
        f["signed"], f["signed_valid"], f["signer"] = True, True, cert["Subject"]
        f["content_hash"] = hash_text(f.get("content", ""))
        out.append(_obj("Signature", Path=p, Status="Valid", StatusMessage="Signature verified.", SignerCertificate=cert["Subject"], _cols=["Path", "Status", "StatusMessage"]))
    return out


def hash_text(s: str) -> str:
    import hashlib
    return hashlib.sha1(s.encode()).hexdigest()


@cmdlet("Unblock-File", {"Path": "list"}, ["Path"], mandatory=["Path"], mutating=True)
def _unblock(ctx, a):
    from .windows_ps_cmds import _abs, _fs
    for fp in a["path"]:
        p = _abs(ctx, fp)
        f = next((v for k, v in _fs(ctx).items() if k.lower() == p.lower()), None)
        if f is None:
            raise PSError(f"Cannot find path '{p}' because it does not exist.", "Unblock-File", "ObjectNotFound", "PathNotFound")
        f.pop("zone", None)
    return []
