"""System-administration cmdlets and tools for the graded Windows console: processes, restart/shutdown, system information and uptime,
local users and groups, the registry provider, tasklist/taskkill/netstat/arp/quser/schtasks.

Names, parameters and property names follow Microsoft Learn; layouts are simplified. Every state change goes through the model
(`windows_boot`, `windows_sys`), so the GUI consoles and the grader see the same machine.
"""

from __future__ import annotations

import fnmatch
import re
import time

from . import windows_boot as wb
from . import windows_ps_cmds, windows_ps_roles, windows_ps_util  # noqa: F401  (register the cmdlets this module wraps)
from . import windows_model as m
from . import windows_sys as ws
from .windows_ps import CMDLETS, EXTERNALS, FORMATTER_FN, PSDate, PSDateTime, PSError, VIEWS, Ctx, _prop, cmdlet, external, text
from .windows_ps_cmds import PSSize, _host, _obj
from .windows_ps_script import to_str


def _items(a: dict) -> list:
    return a.get("_pipe") or []


def _gone(ctx: Ctx, host: str, cmd: str) -> None:
    h = m.host_obj(ctx.win, host)
    if h and (h.get("powered_off") or wb.is_down(ctx.win, host)):
        raise PSError(f"Connecting to remote server {host} failed with the following error message : WinRM cannot complete the operation. Verify that the "
                      "specified computer name is valid, that the computer is accessible over the network, and that a firewall exception for the WinRM service is "
                      "enabled and allows access from this computer.", cmd, "OpenError", "PSSessionStateBroken")


# ═════ processes ═════════════════════════════════════════════════════════════════

def _proc_obj(p: dict, host: str) -> dict:
    ws_b = p["WS"]
    return {"_t": "Process", "Handles": 120 + (p["Id"] % 700), "NPM": 8 + (p["Id"] % 20), "PM": int(ws_b * 0.8 // 1024), "WS": ws_b, "CPU": p["CPU"], "Id": p["Id"], "SI": 0 if p["ProcessName"] not in ("explorer", "dwm") else 1,
            "ProcessName": p["ProcessName"], "Name": p["ProcessName"], "StartTime": PSDateTime(p["StartTime"]), "Path": p["Path"], "UserName": p["UserName"],
            "Responding": True, "MachineName": host, "_proc": p, "_cols": ["Handles", "NPM", "PM", "WS", "CPU", "Id", "SI", "ProcessName"]}


def _fmt_process(objs: list[dict]) -> str:
    rows = []
    for o in objs:
        cols = o.get("_cols") or []
        if cols != ["Handles", "NPM", "PM", "WS", "CPU", "Id", "SI", "ProcessName"]:
            return None  # fall back to the generic table
        rows.append([str(o["Handles"]), str(o["NPM"]), str(o["PM"] // 1), str(o["WS"] // 1024), f"{o['CPU']:.2f}" if o["CPU"] else "", str(o["Id"]), str(o["SI"]), o["ProcessName"]])
    hdr = ["Handles", "NPM(K)", "PM(K)", "WS(K)", "CPU(s)", "Id", "SI", "ProcessName"]
    w = [max(len(hdr[i]), max((len(r[i]) for r in rows), default=0)) for i in range(8)]
    line = lambda r: " ".join((r[i].rjust(w[i]) if i < 7 else r[i]) for i in range(8))
    return "\n" + line(hdr) + "\n" + line(["-" * len(x) for x in hdr]) + "\n" + "\n".join(line(r) for r in rows) + "\n"


def _fmt_process_safe(objs: list[dict]) -> str:
    from .windows_ps import fmt_table
    out = _fmt_process(objs)
    if out is not None:
        return out
    return fmt_table(objs, objs[0]["_cols"])


FORMATTER_FN["Process"] = _fmt_process_safe


@cmdlet("Get-Process", {"Name": "list", "Id": "list", "ComputerName": "list", "IncludeUserName": "sw", "Module": "sw", "FileVersionInfo": "sw"}, ["Name"], pipeline="Name")
def _get_process(ctx, a):
    hosts = a.get("computername") or [ctx.host]
    out = []
    for hn in hosts:
        host = _host(ctx, hn)
        _gone(ctx, host, "Get-Process")
        procs = wb.processes(ctx.world, host)
        names = a.get("name") or []
        ids = [int(x) for x in a.get("id") or []]
        sel = procs
        if names:
            sel = [p for p in sel if any(fnmatch.fnmatch(p["ProcessName"].lower(), n.lower().replace(".exe", "")) for n in names)]
            if not sel and not any("*" in n for n in names):
                raise PSError(f"Cannot find a process with the name \"{names[0]}\". Verify the process name and call the cmdlet again.", "Get-Process", "ObjectNotFound",
                              "NoProcessFoundForGivenName,Microsoft.PowerShell.Commands.GetProcessCommand")
        if ids:
            sel = [p for p in sel if p["Id"] in ids]
            if not sel:
                raise PSError(f"Cannot find a process with the process identifier {ids[0]}.", "Get-Process", "ObjectNotFound",
                              "NoProcessFoundForGivenId,Microsoft.PowerShell.Commands.GetProcessCommand")
        sel = sorted(sel, key=lambda p: (p["ProcessName"].lower(), p["Id"]))
        out += [_proc_obj(p, host) for p in sel]
    m.record_evidence(ctx.win, "process_query", host=ctx.host)
    return out


@cmdlet("Stop-Process", {"Name": "list", "Id": "list", "Force": "sw", "PassThru": "sw", "InputObject": "any"}, ["Id"], pipeline="Id", mutating=True)
def _stop_process(ctx, a):
    host = ctx.host
    targets: list[dict] = []
    procs = wb.processes(ctx.world, host)
    for n in a.get("name") or []:
        hit = [p for p in procs if p["ProcessName"].lower() == n.lower().replace(".exe", "")]
        if not hit:
            raise PSError(f"Cannot find a process with the name \"{n}\". Verify the process name and call the cmdlet again.", "Stop-Process", "ObjectNotFound",
                          "NoProcessFoundForGivenName,Microsoft.PowerShell.Commands.StopProcessCommand")
        targets += hit
    for i in a.get("id") or []:
        hit = [p for p in procs if p["Id"] == int(i)]
        if not hit:
            raise PSError(f"Cannot find a process with the process identifier {i}.", "Stop-Process", "ObjectNotFound",
                          "NoProcessFoundForGivenId,Microsoft.PowerShell.Commands.StopProcessCommand")
        targets += hit
    for o in _items(a):
        if isinstance(o, dict) and o.get("_proc"):
            hit = [p for p in procs if p["Id"] == o["Id"]]
            targets += hit
        elif isinstance(o, dict) and o.get("Id") is not None:
            targets += [p for p in procs if p["Id"] == o["Id"]]
        elif isinstance(o, (int, float)):
            targets += [p for p in procs if p["Id"] == int(o)]
    if not targets:
        raise PSError("Cannot bind argument to parameter 'Id' because it is null.", "Stop-Process", "InvalidData")
    for p in targets:
        if p.get("critical"):
            ctx.win.setdefault("damage", []).append(f"stopped critical process {p['ProcessName']}")
            raise PSError(f"Cannot stop process \"{p['ProcessName']} ({p['Id']})\" because it is a critical system process; stopping it would crash Windows. "
                          "This lab console refuses it.", "Stop-Process", "CloseError", "CouldNotStopProcess,Microsoft.PowerShell.Commands.StopProcessCommand")
        err = wb.kill_process(ctx.world, host, p)
        if err:
            raise PSError(err, "Stop-Process", "CloseError", "CouldNotStopProcess,Microsoft.PowerShell.Commands.StopProcessCommand")
        ctx.win.setdefault("killed", []).append({"host": host, "name": p["ProcessName"], "id": p["Id"], "at": ctx.win["clock"]})
    return []


@external("tasklist", "tasklist.exe")
def _tasklist(ctx, args):
    low = [x.lower() for x in args]
    procs = sorted(wb.processes(ctx.world, ctx.host), key=lambda p: p["Id"])
    flt = None
    for i, x in enumerate(low):
        if x == "/fi" and i + 1 < len(args):
            mm = re.match(r"(\w+)\s+(eq|ne)\s+(.+)", args[i + 1].strip("\"'"), re.I)
            if mm:
                flt = (mm.group(1).lower(), mm.group(2).lower(), mm.group(3).strip().lower())
    if flt:
        key, op, val = flt
        def keep(p):
            v = {"imagename": p["ProcessName"].lower() + ".exe", "pid": str(p["Id"]), "username": p["UserName"].lower(), "status": "running"}.get(key, "")
            return (fnmatch.fnmatch(v, val) if op == "eq" else not fnmatch.fnmatch(v, val))
        procs = [p for p in procs if keep(p)]
        if not procs:
            return "INFO: No tasks are running which match the specified criteria."
    if "/svc" in low:
        lines = ["", "Image Name                     PID Services", "========================= ======== ============================================"]
        for p in procs:
            lines.append(f"{(p['ProcessName'] + '.exe').ljust(25)} {str(p['Id']).rjust(8)} {p['svc'] or 'N/A'}")
        return "\n".join(lines)
    lines = ["", "Image Name                     PID Session Name        Session#    Mem Usage", "========================= ======== ================ =========== ============"]
    for p in procs:
        lines.append(f"{(p['ProcessName'] + '.exe').ljust(25)} {str(p['Id']).rjust(8)} {'Console' if p['ProcessName'] in ('explorer', 'dwm') else 'Services'}".ljust(52)
                     + f"{'1' if p['ProcessName'] in ('explorer', 'dwm') else '0'}".rjust(12) + f"{p['WS'] // 1024:,} K".rjust(13))
    return "\n".join(lines)


@external("taskkill", "taskkill.exe")
def _taskkill(ctx, args):
    low = [x.lower() for x in args]
    procs = wb.processes(ctx.world, ctx.host)
    sel: list[dict] = []
    for i, x in enumerate(low):
        if x == "/pid" and i + 1 < len(args):
            sel += [p for p in procs if str(p["Id"]) == args[i + 1]]
            if not sel:
                return f"ERROR: The process \"{args[i + 1]}\" not found."
        if x == "/im" and i + 1 < len(args):
            hit = [p for p in procs if (p["ProcessName"] + ".exe").lower() == args[i + 1].lower() or p["ProcessName"].lower() == args[i + 1].lower()]
            if not hit:
                return f"ERROR: The process \"{args[i + 1]}\" not found."
            sel += hit
    if not sel:
        return "ERROR: Invalid syntax. Specify /PID or /IM.\nType \"TASKKILL /?\" for usage."
    out = []
    ctx.mutated = True
    for p in sel:
        if "/f" not in low and p.get("starter") and p["starter"]["kind"] == "service":
            pass
        if p.get("critical") or p.get("protected"):
            out.append(f"ERROR: The process \"{p['ProcessName']}.exe\" with PID {p['Id']} could not be terminated.\nReason: Access is denied.")
            continue
        err = wb.kill_process(ctx.world, ctx.host, p)
        if err:
            out.append(f"ERROR: The process \"{p['ProcessName']}.exe\" with PID {p['Id']} could not be terminated.\nReason: Access is denied.")
            continue
        ctx.win.setdefault("killed", []).append({"host": ctx.host, "name": p["ProcessName"], "id": p["Id"], "at": ctx.win["clock"]})
        out.append(f"SUCCESS: The process \"{p['ProcessName']}.exe\" with PID {p['Id']} has been terminated.")
    return "\n".join(out)


# ═════ restart / shutdown ════════════════════════════════════════════════════════

def _do_reboot(ctx: Ctx, host: str, *, shutdown_only: bool = False, wait: bool = False, reason: str = "Other (Planned)") -> None:
    hn = m.host_name(ctx.win, host) or host
    h = m.host_obj(ctx.win, hn)
    if h is None:
        raise PSError(f"Restart-Computer : Failed to restart the computer {host} with the following error message: The RPC server is unavailable.", "Restart-Computer", "OperationStopped")
    if h.get("powered_off") or wb.is_down(ctx.win, hn):
        raise PSError(f"Failed to restart the computer {hn} with the following error message: The RPC server is unavailable. (Exception from HRESULT: 0x800706BA)",
                      "Restart-Computer", "OperationStopped", "RestartcomputerFailed,Microsoft.PowerShell.Commands.RestartComputerCommand")
    if not h.get("reachable", True):
        raise PSError(f"Failed to restart the computer {hn} with the following error message: The RPC server is unavailable. (Exception from HRESULT: 0x800706BA)",
                      "Restart-Computer", "OperationStopped", "RestartcomputerFailed,Microsoft.PowerShell.Commands.RestartComputerCommand")
    res = wb.reboot_host(ctx.world, hn, reason=reason, shutdown_only=shutdown_only)
    ctx.mutated = True
    ctx.win.setdefault("reboots", []).append({"host": hn, "at": ctx.win["clock"], "shutdown": shutdown_only})
    if res.get("console"):
        ctx.win["ui_event"] = {"type": "powered_off" if shutdown_only else "reboot", "host": hn}
    elif wait and not shutdown_only:
        m.advance(ctx.win, max(0, h.get("down_until", 0) - ctx.win["clock"]))
        m.settle(ctx.world)


@cmdlet("Restart-Computer", {"ComputerName": "list", "Force": "sw", "Wait": "sw", "Timeout": "int", "Delay": "int", "For": "str", "Credential": "any", "Protocol": "str",
                             "WsmanAuthentication": "str", "Confirm": "sw", "WhatIf": "sw"}, ["ComputerName"], mutating=True)
def _restart_computer(ctx, a):
    if a.get("whatif"):
        return [text(f"What if: Performing the operation \"Restart-Computer\" on target \"{', '.join(a.get('computername') or [ctx.host])}\".")]
    for hn in a.get("computername") or [ctx.host]:
        host = _host(ctx, hn) if hn not in (".", "localhost") else ctx.host
        _do_reboot(ctx, host, wait=bool(a.get("wait")))
    return []


@cmdlet("Stop-Computer", {"ComputerName": "list", "Force": "sw", "Credential": "any", "Confirm": "sw", "WhatIf": "sw"}, ["ComputerName"], mutating=True)
def _stop_computer(ctx, a):
    for hn in a.get("computername") or [ctx.host]:
        host = _host(ctx, hn) if hn not in (".", "localhost") else ctx.host
        _do_reboot(ctx, host, shutdown_only=True)
    return []


@external("shutdown", "shutdown.exe")
def _shutdown(ctx, args):
    low = [x.lower() for x in args]
    if not args or "/?" in low:
        return ("Usage: C:\\Windows\\system32\\shutdown.exe [/i | /l | /s | /sg | /r | /g | /a | /p | /h | /e | /o] [/hybrid] [/soft] [/fw] [/f]\n"
                "    [/m \\\\computer][/t xxx][/d [p|u:]xx:yy [/c \"comment\"]]")
    host = ctx.host
    delay = 30
    for i, x in enumerate(low):
        if x == "/m" and i + 1 < len(args):
            hn = args[i + 1].lstrip("\\")
            host = m.host_name(ctx.win, hn)
            if not host:
                return "Access is denied.(5)" if "." in hn else f"The network path was not found.(53)"
        if x == "/t" and i + 1 < len(args):
            try:
                delay = int(args[i + 1])
            except ValueError:
                return "Invalid value for the /t option."
    if "/a" in low:
        h = m.host_obj(ctx.win, host)
        if h.get("shutdown_at"):
            h["shutdown_at"] = 0
            ctx.mutated = True
            return ""
        return "Unable to abort the system shutdown because no shutdown was in progress.(1116)"
    mode = "restart" if "/r" in low else "shutdown" if "/s" in low or "/p" in low else None
    if mode is None:
        return "Choose one of /r (restart), /s (shut down), /a (abort). Other shutdown.exe options are not available in this lab console."
    h = m.host_obj(ctx.win, host)
    if delay > 0 and "/t" in low:
        h["shutdown_at"] = ctx.win["clock"] + delay
        h["shutdown_mode"] = mode
        ctx.mutated = True
        return ""
    if delay == 30 and "/t" not in low:
        h["shutdown_at"] = ctx.win["clock"] + 30
        h["shutdown_mode"] = mode
        ctx.mutated = True
        return ""
    try:
        _do_reboot(ctx, host, shutdown_only=(mode == "shutdown"))
    except PSError as e:
        return e.message
    return ""


def settle_shutdown(world: dict) -> None:
    win = world["win"]
    from .windows_ps import Ctx as _C
    for hn, h in list(win["hosts"].items()):
        at = h.get("shutdown_at")
        if at and win["clock"] >= at:
            h["shutdown_at"] = 0
            ctx = _C(world, win["console"])
            try:
                _do_reboot(ctx, hn, shutdown_only=h.get("shutdown_mode") == "shutdown")
            except PSError:
                pass


wb.BOOT_HOOKS  # noqa: B018  (module imported for registration)


# ═════ system information ════════════════════════════════════════════════════════

def _mem(ctx: Ctx, host: str) -> tuple[int, int]:
    total = 8 * 1024 * 1024 if m.host_obj(ctx.win, host).get("kind") == "client" else 16 * 1024 * 1024
    used = int(total * 0.18) + sum(p["WS"] // 1024 for p in wb.processes(ctx.world, host)) // 4
    return total, max(total // 10, total - used)


def _os_obj(ctx: Ctx, host: str) -> dict:
    h = m.host_obj(ctx.win, host)
    b = wb.ensure_boot(ctx.win, host)
    total, free = _mem(ctx, host)
    server = h.get("kind") != "client"
    return _obj("Win32_OperatingSystem", CSName=host, Caption="Microsoft Windows Server 2022 Datacenter" if server else "Microsoft Windows 11 Enterprise",
                Version="10.0.20348" if server else "10.0.22631", BuildNumber="20348" if server else "22631", OSArchitecture="64-bit", LastBootUpTime=PSDateTime(b["at"]),
                LocalDateTime=PSDateTime(ctx.win["clock"]), InstallDate=PSDateTime(ctx.win["clock"] - 400 * m.DAY), TotalVisibleMemorySize=total, FreePhysicalMemory=free,
                NumberOfProcesses=len(wb.processes(ctx.world, host)), NumberOfUsers=2, RegisteredUser="Windows User", SystemDirectory="C:\\Windows\\system32",
                _cols=["SystemDirectory", "BuildNumber", "RegisteredUser", "Version"])


def cim_extra(ctx: Ctx, host: str, cls: str, flt: str) -> list | None:
    h = m.host_obj(ctx.win, host)
    if cls == "win32_operatingsystem":
        return [_os_obj(ctx, host)]
    if cls == "win32_process":
        out = [_obj("Win32_Process", Name=p["ProcessName"] + ".exe", ProcessId=p["Id"], ParentProcessId=4, CommandLine=p["Path"], ExecutablePath=p["Path"], WorkingSetSize=p["WS"],
                    CreationDate=PSDateTime(p["StartTime"]), _cols=["ProcessId", "Name", "HandleCount", "WorkingSetSize"], HandleCount=100 + p["Id"] % 500)
               for p in wb.processes(ctx.world, host)]
        mm = re.fullmatch(r"\s*(\w+)\s*=\s*'([^']*)'\s*", flt or "")
        if mm:
            out = [o for o in out if str(_prop(o, mm.group(1))).lower() == mm.group(2).lower()]
        return out
    if cls == "win32_computersystem":
        total, _ = _mem(ctx, host)
        return [_obj("Win32_ComputerSystem", Name=host, Domain=m.DOMAIN, PartOfDomain=True, Manufacturer="VMware, Inc.", Model="VMware7,1", NumberOfProcessors=2,
                     NumberOfLogicalProcessors=4, TotalPhysicalMemory=total * 1024, UserName=f"{m.NETBIOS}\\Administrator", DomainRole=5 if h.get("kind") == "dc" else 3 if h.get("kind") != "client" else 1,
                     _cols=["Name", "Domain", "Manufacturer", "Model", "TotalPhysicalMemory"])]
    if cls == "win32_processor":
        return [_obj("Win32_Processor", Name="Intel(R) Xeon(R) Gold 6338 CPU @ 2.00GHz", NumberOfCores=2, NumberOfLogicalProcessors=2, LoadPercentage=int(wb.total_cpu_pct(ctx.world, host)),
                     DeviceID="CPU0", MaxClockSpeed=2000, _cols=["DeviceID", "Name", "NumberOfCores", "LoadPercentage"])]
    return None


VIEWS["Win32_OperatingSystem"] = ("table", ["SystemDirectory", "BuildNumber", "RegisteredUser", "Version"])
VIEWS["Win32_Process"] = ("table", ["ProcessId", "Name", "HandleCount", "WorkingSetSize"])
VIEWS["Win32_ComputerSystem"] = ("table", ["Name", "Domain", "Manufacturer", "Model", "TotalPhysicalMemory"])
VIEWS["Win32_Processor"] = ("table", ["DeviceID", "Name", "NumberOfCores", "LoadPercentage"])
VIEWS["TimeSpan"] = ("list", ["Days", "Hours", "Minutes", "Seconds", "Milliseconds", "Ticks", "TotalDays", "TotalHours", "TotalMinutes", "TotalSeconds"])

_orig_cim = CMDLETS["get-ciminstance"].fn


def _get_cim2(ctx, a):
    host = _host(ctx, a.get("computername"))
    cls = (a.get("classname") or "").lower()
    m.record_evidence(ctx.win, "cim_query", host=host, cls=cls)
    extra = cim_extra(ctx, host, cls, a.get("filter") or "")
    if extra is not None:
        return extra
    return _orig_cim(ctx, a)


CMDLETS["get-ciminstance"].fn = _get_cim2
CMDLETS["get-wmiobject"] = CMDLETS["get-ciminstance"]


@cmdlet("Get-ComputerInfo", {"Property": "list"}, ["Property"])
def _get_computerinfo(ctx, a):
    h = m.host_obj(ctx.win, ctx.host)
    b = wb.ensure_boot(ctx.win, ctx.host)
    total, free = _mem(ctx, ctx.host)
    server = h.get("kind") != "client"
    ts = {"_t": "TimeSpan", **_ts(ctx.win["clock"] - b["at"])}
    full = {"CsName": ctx.host, "WindowsProductName": "Windows Server 2022 Datacenter" if server else "Windows 11 Enterprise", "WindowsVersion": "2009", "OsName": ctx.world.get("os", "Windows Server 2022 Datacenter"),
            "OsVersion": "10.0.20348" if server else "10.0.22631", "OsBuildNumber": "20348" if server else "22631", "OsLastBootUpTime": PSDateTime(b["at"]), "OsUptime": ts,
            "CsDomain": m.DOMAIN, "CsPartOfDomain": True, "CsTotalPhysicalMemory": total * 1024, "OsFreePhysicalMemory": free, "CsProcessors": "Intel(R) Xeon(R) Gold 6338",
            "OsArchitecture": "64-bit", "TimeZone": "(UTC) Coordinated Universal Time"}
    props = a.get("property")
    if props:
        keys = []
        for p in props:
            keys += [k for k in full if fnmatch.fnmatch(k.lower(), p.lower())]
        if not keys:
            raise PSError(f"Get-ComputerInfo : The property '{props[0]}' does not exist.", "Get-ComputerInfo", "InvalidArgument")
        return [dict({"_t": "ComputerInfo", "_cols": keys}, **{k: full[k] for k in keys})]
    return [dict({"_t": "ComputerInfo", "_cols": ["CsName", "OsName", "OsVersion", "OsLastBootUpTime", "CsDomain"]}, **full)]


VIEWS["ComputerInfo"] = ("list", ["CsName", "OsName", "OsVersion", "OsLastBootUpTime", "CsDomain"])


def _ts(seconds: float) -> dict:
    from .windows_ps_script import _timespan
    d = _timespan(seconds)
    d["Milliseconds"] = 0
    d["Ticks"] = int(seconds * 10_000_000)
    return d


@external("systeminfo", "systeminfo.exe")
def _systeminfo(ctx, args):
    host = ctx.host
    h = m.host_obj(ctx.win, host)
    b = wb.ensure_boot(ctx.win, host)
    total, free = _mem(ctx, host)
    server = h.get("kind") != "client"
    hot = [u["kb"] for u in ctx.world.get("updates", []) if u["status"] == "installed"]
    pending = ws.pending_reboot(h)
    lines = [f"Host Name:                 {host.upper()}", f"OS Name:                   Microsoft {'Windows Server 2022 Datacenter' if server else 'Windows 11 Enterprise'}",
             f"OS Version:                10.0.{'20348' if server else '22631'} N/A Build {'20348' if server else '22631'}", "OS Manufacturer:           Microsoft Corporation",
             f"OS Configuration:          {'Primary Domain Controller' if h.get('pdc') else 'Member Server' if server else 'Member Workstation'}", "OS Build Type:             Multiprocessor Free",
             "Registered Owner:          Windows User", "Registered Organization:", "Product ID:                00454-60000-00001-AA739",
             f"Original Install Date:     {m.human(ctx.win['clock'] - 400 * m.DAY)}", f"System Boot Time:          {m.human(b['at'])}", "System Manufacturer:       VMware, Inc.",
             "System Model:              VMware7,1", "System Type:               x64-based PC", "Processor(s):              1 Processor(s) Installed.",
             "                           [01]: Intel64 Family 6 Model 106 Stepping 6 GenuineIntel ~2000 Mhz", "BIOS Version:              VMware, Inc. VMW71.00V.18227214.B64.2106252220, 6/25/2021",
             "Windows Directory:         C:\\Windows", "System Directory:          C:\\Windows\\system32", "Boot Device:              \\Device\\HarddiskVolume1", "System Locale:             en-us;English (United States)",
             "Input Locale:              en-us;English (United States)", "Time Zone:                 (UTC+00:00) Coordinated Universal Time", f"Total Physical Memory:     {total // 1024:,} MB",
             f"Available Physical Memory: {free // 1024:,} MB", f"Virtual Memory: Max Size:  {total // 1024 + 2048:,} MB", f"Virtual Memory: Available: {free // 1024 + 1500:,} MB",
             f"Virtual Memory: In Use:    {total // 1024 - free // 1024 + 548:,} MB", "Page File Location(s):     C:\\pagefile.sys", f"Domain:                    {m.DOMAIN}",
             f"Logon Server:              \\\\DC01", f"Hotfix(s):                 {len(hot)} Hotfix(s) Installed."]
    for i, kb in enumerate(hot, 1):
        lines.append(f"                           [{i:02d}]: {kb}")
    lines += ["Network Card(s):           1 NIC(s) Installed.", "                           [01]: vmxnet3 Ethernet Adapter", "                                 Connection Name: Ethernet0",
              "                                 DHCP Enabled:    No", f"                                 IP address(es)", f"                                 [01]: {h['ip']}",
              "Hyper-V Requirements:      A hypervisor has been detected. Features required for Hyper-V will not be displayed."]
    if "/?" in args:
        return "SYSTEMINFO [/S system [/U username [/P [password]]]] [/FO format] [/NH]"
    m.record_evidence(ctx.win, "systeminfo", host=host)
    return "\n".join(lines)


@external("quser", "quser.exe", "query.exe")
def _quser(ctx, args):
    h = m.host_obj(ctx.win, ctx.host)
    b = wb.ensure_boot(ctx.win, ctx.host)
    kind = h.get("kind")
    if kind == "dc" and False:
        return ""
    return (" USERNAME              SESSIONNAME        ID  STATE   IDLE TIME  LOGON TIME\n"
            f">administrator         console             1  Active      none   {m.human(b['at'] + 120)}")


# ═════ local accounts ════════════════════════════════════════════════════════════

def _local_ok(ctx: Ctx, cmd: str) -> dict:
    h = m.host_obj(ctx.win, ctx.host)
    if h.get("kind") == "dc":
        raise PSError(f"{cmd} : The local user and group cmdlets are not supported on a domain controller (there is no local account database). Use the ActiveDirectory cmdlets.",
                      cmd, "NotImplemented", "NotSupportedException")
    return ws.local_accounts(ctx.win, ctx.host)


def _lu_obj(host: str, u: dict) -> dict:
    return _obj("LocalUser", Name=u["name"], Enabled=u["enabled"], Description=u["desc"], FullName="", PasswordLastSet=PSDateTime(u["pwd_last_set"]) if u["pwd_last_set"] else None,
                SID="S-1-5-21-3623811015-3361044348-30300820-" + str(500 + list(("Administrator", "Guest", "DefaultAccount")).index(u["name"]) if u["name"] in ("Administrator", "Guest", "DefaultAccount") else 1000),
                _cols=["Name", "Enabled", "Description"])


VIEWS["LocalUser"] = ("table", ["Name", "Enabled", "Description"])


@cmdlet("Get-LocalUser", {"Name": "list"}, ["Name"])
def _get_localuser(ctx, a):
    la = _local_ok(ctx, "Get-LocalUser")
    names = a.get("name")
    out = []
    for u in la["users"].values():
        if not names or any(fnmatch.fnmatch(u["name"].lower(), n.lower()) for n in names):
            out.append(_lu_obj(ctx.host, u))
    if names and not out and not any("*" in n for n in names):
        raise PSError(f"User {names[0]} was not found.", "Get-LocalUser", "ObjectNotFound", "UserNotFound,Microsoft.PowerShell.Commands.GetLocalUserCommand")
    m.record_evidence(ctx.win, "local_query", host=ctx.host, what="users")
    return out


def _set_user_enabled(ctx, a, cmd, val):
    la = _local_ok(ctx, cmd)
    n = a.get("name")
    u = next((x for k, x in la["users"].items() if k.lower() == (n or "").lower()), None)
    if not u:
        raise PSError(f"User {n} was not found.", cmd, "ObjectNotFound", f"UserNotFound,Microsoft.PowerShell.Commands.{cmd.replace('-', '')}Command")
    if not val and u["name"] == "Administrator" and not any(k != "Administrator" and x["enabled"] for k, x in la["users"].items()):
        raise PSError("The last enabled local administrator cannot be disabled.", cmd, "InvalidOperation")
    u["enabled"] = val
    ctx.mutated = True
    ctx.win.setdefault("local_changes", []).append({"host": ctx.host, "user": u["name"], "enabled": val, "at": ctx.win["clock"]})
    return []


@cmdlet("Disable-LocalUser", {"Name": "str"}, ["Name"], mandatory=["Name"], mutating=True)
def _disable_localuser(ctx, a):
    return _set_user_enabled(ctx, a, "Disable-LocalUser", False)


@cmdlet("Enable-LocalUser", {"Name": "str"}, ["Name"], mandatory=["Name"], mutating=True)
def _enable_localuser(ctx, a):
    return _set_user_enabled(ctx, a, "Enable-LocalUser", True)


@cmdlet("Get-LocalGroup", {"Name": "list"}, ["Name"])
def _get_localgroup(ctx, a):
    la = _local_ok(ctx, "Get-LocalGroup")
    names = a.get("name")
    out = [_obj("LocalGroup", Name=k, Description=g["desc"], SID="S-1-5-32-" + str(544 + i), _cols=["Name", "Description"]) for i, (k, g) in enumerate(la["groups"].items())
           if not names or any(fnmatch.fnmatch(k.lower(), n.lower()) for n in names)]
    if names and not out and not any("*" in n for n in names):
        raise PSError(f"Group {names[0]} was not found.", "Get-LocalGroup", "ObjectNotFound", "GroupNotFound,Microsoft.PowerShell.Commands.GetLocalGroupCommand")
    return out


VIEWS["LocalGroup"] = ("table", ["Name", "Description"])


def _group(la: dict, name: str, cmd: str) -> tuple[str, dict]:
    for k, g in la["groups"].items():
        if k.lower() == (name or "").lower():
            return k, g
    raise PSError(f"Group {name} was not found.", cmd, "ObjectNotFound", f"GroupNotFound,Microsoft.PowerShell.Commands.{cmd.replace('-', '')}Command")


@cmdlet("Get-LocalGroupMember", {"Group": "str", "Member": "str"}, ["Group", "Member"], mandatory=["Group"])
def _get_lgm(ctx, a):
    la = _local_ok(ctx, "Get-LocalGroupMember")
    k, g = _group(la, a["group"], "Get-LocalGroupMember")
    m.record_evidence(ctx.win, "local_query", host=ctx.host, what="group:" + k.lower())
    out = []
    for mem in g["members"]:
        dom = mem.partition("\\")[0]
        cls = "Group" if mem.split("\\")[-1] in la["groups"] or any(x["name"].lower() == mem.split("\\")[-1].lower() for x in ctx.world["ad"].get("groups", [])) else "User"
        src = "Local" if dom.lower() == ctx.host.lower() else "ActiveDirectory" if dom.upper() == m.NETBIOS else "Local"
        out.append(_obj("LocalPrincipal", Name=mem, SID="S-1-5-21-" + str(abs(hash(mem)) % 10 ** 6), PrincipalSource=src, ObjectClass=cls, _cols=["ObjectClass", "Name", "PrincipalSource"]))
    return out


VIEWS["LocalPrincipal"] = ("table", ["ObjectClass", "Name", "PrincipalSource"])


def _member_names(a: dict) -> list[str]:
    names = list(a.get("member") or [])
    for o in _items(a):
        if isinstance(o, dict):
            names.append(str(o.get("Name") or o.get("SamAccountName") or ""))
        else:
            names.append(str(o))
    return [n for n in names if n]


@cmdlet("Add-LocalGroupMember", {"Group": "str", "Member": "list"}, ["Group", "Member"], mandatory=["Group"], pipeline="Member", mutating=True)
def _add_lgm(ctx, a):
    la = _local_ok(ctx, "Add-LocalGroupMember")
    k, g = _group(la, a["group"], "Add-LocalGroupMember")
    for name in _member_names(a):
        r = ws.resolve_principal(ctx.world, ctx.host, name)
        if not r:
            raise PSError(f"Principal {name} was not found.", "Add-LocalGroupMember", "ObjectNotFound", "PrincipalNotFound,Microsoft.PowerShell.Commands.AddLocalGroupMemberCommand")
        canon = r[0]
        if any(x.lower() == canon.lower() for x in g["members"]):
            raise PSError(f"{canon} is already a member of group {k}", "Add-LocalGroupMember", "ResourceExists", "MemberExists,Microsoft.PowerShell.Commands.AddLocalGroupMemberCommand")
        g["members"].append(canon)
        ctx.win.setdefault("local_changes", []).append({"host": ctx.host, "group": k, "add": canon, "at": ctx.win["clock"]})
    return []


@cmdlet("Remove-LocalGroupMember", {"Group": "str", "Member": "list"}, ["Group", "Member"], mandatory=["Group"], pipeline="Member", mutating=True)
def _rm_lgm(ctx, a):
    la = _local_ok(ctx, "Remove-LocalGroupMember")
    k, g = _group(la, a["group"], "Remove-LocalGroupMember")
    for name in _member_names(a):
        low = name.lower()
        hit = next((x for x in g["members"] if x.lower() == low or x.lower() == ws.principal_key(name, ctx.host) or x.split("\\")[-1].lower() == low), None)
        if not hit:
            raise PSError(f"Principal {name} was not found in the group.", "Remove-LocalGroupMember", "ObjectNotFound", "PrincipalNotFound,Microsoft.PowerShell.Commands.RemoveLocalGroupMemberCommand")
        if k == "Administrators" and hit.lower().endswith("\\administrator") and not any(x.lower() != hit.lower() for x in g["members"]):
            raise PSError("The last member of Administrators cannot be removed.", "Remove-LocalGroupMember", "InvalidOperation")
        g["members"].remove(hit)
        ctx.win.setdefault("local_changes", []).append({"host": ctx.host, "group": k, "remove": hit, "at": ctx.win["clock"]})
    return []


# ═════ registry provider ═════════════════════════════════════════════════════════

_old_get_ip = CMDLETS["get-itemproperty"].fn
_old_set_ip = CMDLETS["set-itemproperty"].fn
_old_test_path = CMDLETS["test-path"].fn
_old_gci = CMDLETS["get-childitem"].fn
_old_new_item = CMDLETS["new-item"].fn if "new-item" in CMDLETS else None
_old_remove_item = CMDLETS["remove-item"].fn
_old_rename_item = CMDLETS["rename-item"].fn


def _is_rdp(path: str) -> bool:
    return ws.norm_key(path).lower() == "hklm:\\system\\currentcontrolset\\control\\terminal server"


def _seed_legacy(ctx: Ctx) -> None:
    for full, v in ctx.win.get("registry", {}).items():
        path, _, name = full.rpartition("\\")
        if not ws.reg_has(ctx.win, ctx.host, path, name):
            h = m.host_obj(ctx.win, ctx.host)
            key = ws.reg_key(h, path, create=True)
            key["values"][name.lower()] = {"name": name, "value": v, "type": "DWord"}


def _rv_obj(key: dict, names: list[str] | None) -> dict:
    vals = key["values"]
    row = {"_t": "RegistryValue"}
    cols = []
    for k, e in vals.items():
        if names and not any(fnmatch.fnmatch(e["name"].lower(), n.lower()) for n in names):
            continue
        row[e["name"]] = e["value"]
        cols.append(e["name"])
    leaf = key["path"].rsplit("\\", 1)[-1]
    row.update(PSPath="Microsoft.PowerShell.Core\\Registry::" + _long(key["path"]), PSParentPath="Microsoft.PowerShell.Core\\Registry::" + _long(key["path"].rsplit("\\", 1)[0]), PSChildName=leaf,
               PSProvider="Microsoft.PowerShell.Core\\Registry")
    row["_cols"] = cols + ["PSPath", "PSParentPath", "PSChildName", "PSProvider"]
    return row


def _long(k: str) -> str:
    return k.replace("HKLM:", "HKEY_LOCAL_MACHINE", 1).replace("HKCU:", "HKEY_CURRENT_USER", 1).replace("HKCR:", "HKEY_CLASSES_ROOT", 1).replace("HKU:", "HKEY_USERS", 1)


def _reg_missing(path: str, cmd: str):
    return PSError(f"Cannot find path '{path}' because it does not exist.", cmd, "ObjectNotFound", f"PathNotFound,Microsoft.PowerShell.Commands.{cmd.replace('-', '')}Command")


@cmdlet("Get-ItemProperty", {"Path": "list", "Name": "list", "LiteralPath": "list"}, ["Path", "Name"], mandatory=["Path"], pipeline="Path")
def _get_itemproperty2(ctx, a):
    out = []
    for p in a["path"]:
        if not ws.is_reg_path(p):
            raise PSError("Get-ItemProperty on the file system is not available in this lab console.", "Get-ItemProperty", "NotImplemented")
        _seed_legacy(ctx)
        h = m.host_obj(ctx.win, ctx.host)
        key = ws.reg_key(h, p)
        if key is None:
            if not ws.reg_exists(ctx.win, ctx.host, p):
                raise _reg_missing(p, "Get-ItemProperty")
            key = {"path": ws.norm_key(p), "values": {}}
        names = a.get("name")
        if names:
            for n in names:
                if n.lower() not in key["values"] and "*" not in n:
                    raise PSError(f"Property {n} does not exist at path {_long(key['path'])}.", "Get-ItemProperty", "InvalidArgument",
                                  "System.Management.Automation.PSArgumentException,Microsoft.PowerShell.Commands.GetItemPropertyCommand")
        m.record_evidence(ctx.win, "registry_read", key=",".join((names or ["*"])).lower(), path=ws.norm_key(p).lower(), host=ctx.host)
        if _is_rdp(p):
            m.record_evidence(ctx.win, "registry_read", key="fdenytsconnections")
        out.append(_rv_obj(key, names))
    return out


@cmdlet("Set-ItemProperty", {"Path": "str", "Name": "str", "Value": "any", "Type": "str", "PropertyType": "str"}, ["Path", "Name", "Value"], mandatory=["Path", "Name"], mutating=True)
def _set_itemproperty2(ctx, a):
    if not ws.is_reg_path(a["path"]):
        raise PSError("Set-ItemProperty on the file system is not available in this lab console.", "Set-ItemProperty", "NotImplemented")
    if _is_rdp(a["path"]) and a["name"].lower() == "fdenytsconnections":
        a = dict(a, value=str(a.get("value")))
        return _old_set_ip(ctx, a)
    _seed_legacy(ctx)
    h = m.host_obj(ctx.win, ctx.host)
    if not ws.reg_exists(ctx.win, ctx.host, a["path"]):
        raise _reg_missing(a["path"], "Set-ItemProperty")
    val = a.get("value")
    typ = a.get("type") or ""
    if typ.lower() in ("dword", "qword") or (isinstance(val, str) and val.isdigit() and ws.reg_has(ctx.win, ctx.host, a["path"], a["name"]) and isinstance(ws.reg_get(ctx.win, ctx.host, a["path"], a["name"]), int)):
        try:
            val = int(val)
        except (TypeError, ValueError):
            raise PSError(f"Cannot convert the value to type System.Int32.", "Set-ItemProperty", "InvalidArgument")
    ws.reg_set(ctx.win, ctx.host, a["path"], a["name"], val, typ or None)
    ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": ws.norm_key(a["path"]).lower(), "key": a["name"].lower(), "value": val})
    return []


@cmdlet("New-ItemProperty", {"Path": "str", "Name": "str", "Value": "any", "PropertyType": "str", "Force": "sw"}, ["Path", "Name"], mandatory=["Path", "Name"], mutating=True)
def _new_itemproperty(ctx, a):
    if not ws.is_reg_path(a["path"]):
        raise PSError("New-ItemProperty on the file system is not available in this lab console.", "New-ItemProperty", "NotImplemented")
    _seed_legacy(ctx)
    if not ws.reg_exists(ctx.win, ctx.host, a["path"]):
        raise _reg_missing(a["path"], "New-ItemProperty")
    if ws.reg_has(ctx.win, ctx.host, a["path"], a["name"]) and not a.get("force"):
        raise PSError(f"The property already exists.", "New-ItemProperty", "ResourceExists", "System.IO.IOException,Microsoft.PowerShell.Commands.NewItemPropertyCommand")
    t = (a.get("propertytype") or "String")
    val = a.get("value")
    if t.lower() in ("dword", "qword"):
        try:
            val = int(val)
        except (TypeError, ValueError):
            raise PSError("Cannot convert the value to type System.Int32.", "New-ItemProperty", "InvalidArgument")
    ws.reg_set(ctx.win, ctx.host, a["path"], a["name"], val, t)
    ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": ws.norm_key(a["path"]).lower(), "key": a["name"].lower(), "value": val})
    return [_rv_obj(ws.reg_key(m.host_obj(ctx.win, ctx.host), a["path"]), [a["name"]])]


@cmdlet("Remove-ItemProperty", {"Path": "str", "Name": "list", "Force": "sw"}, ["Path", "Name"], mandatory=["Path", "Name"], mutating=True)
def _remove_itemproperty(ctx, a):
    _seed_legacy(ctx)
    if not ws.reg_exists(ctx.win, ctx.host, a["path"]):
        raise _reg_missing(a["path"], "Remove-ItemProperty")
    for n in a["name"]:
        if not ws.reg_delete_value(ctx.win, ctx.host, a["path"], n):
            raise PSError(f"Property {n} does not exist at path {_long(ws.norm_key(a['path']))}.", "Remove-ItemProperty", "InvalidArgument",
                          "System.Management.Automation.PSArgumentException,Microsoft.PowerShell.Commands.RemoveItemPropertyCommand")
        ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": ws.norm_key(a["path"]).lower(), "key": n.lower(), "removed": True})
    return []


def _test_path2(ctx, a):
    p = a["path"]
    if ws.is_reg_path(p):
        _seed_legacy(ctx)
        ok = ws.reg_exists(ctx.win, ctx.host, p)
        m.record_evidence(ctx.win, "registry_exists", host=ctx.host, path=ws.norm_key(p).lower(), exists=ok)
        return [ok]
    if re.match(r"^cert:\\", p, re.I):
        return [bool(_cert_store_path(p))]
    return _old_test_path(ctx, a)


CMDLETS["test-path"].fn = _test_path2


def _gci2(ctx, a):
    p = a.get("path") or ""
    if ws.is_reg_path(p):
        _seed_legacy(ctx)
        if not ws.reg_exists(ctx.win, ctx.host, p):
            raise _reg_missing(p, "Get-ChildItem")
        k = ws.norm_key(p)
        subs = ws.reg_subkeys(ctx.win, ctx.host, k)
        out = []
        for s in subs:
            full = k + "\\" + s
            key = ws.reg_key(m.host_obj(ctx.win, ctx.host), full) or {"path": full, "values": {}}
            out.append(_obj("RegistryKey", Name=_long(full), SubKeyCount=len(ws.reg_subkeys(ctx.win, ctx.host, full)), ValueCount=len(key["values"]), PSChildName=s, PSPath=full, _cols=["Name", "SubKeyCount", "ValueCount"]))
        m.record_evidence(ctx.win, "registry_list", path=k.lower(), host=ctx.host)
        return out
    if re.match(r"^cert:\\", p, re.I):
        certs = _cert_gci(ctx, p)
        if a.get("codesigningcert"):
            certs = [c for c in certs if c.get("_t") == "X509Certificate2" and "Code Signing" in (c.get("EnhancedKeyUsageList") or [])]
        return certs
    return _old_gci(ctx, a)


CMDLETS["get-childitem"].fn = _gci2
VIEWS["RegistryKey"] = ("table", ["Name", "SubKeyCount", "ValueCount"])


def _new_item2(ctx, a):
    p = a.get("path") or ""
    if ws.is_reg_path(p):
        full = p.rstrip("\\") + ("\\" + a["name"] if a.get("name") else "")
        _seed_legacy(ctx)
        if ws.reg_exists(ctx.win, ctx.host, full) and not a.get("force"):
            raise PSError("A key at this path already exists.", "New-Item", "ResourceExists", "System.IO.IOException,Microsoft.PowerShell.Commands.NewItemCommand")
        ws.reg_key(m.host_obj(ctx.win, ctx.host), full, create=True)
        ctx.mutated = True
        ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": ws.norm_key(full).lower(), "created": True})
        return []
    return _prev_new_item(ctx, a)


_prev_new_item = CMDLETS["new-item"].fn
CMDLETS["new-item"].fn = _new_item2


def _remove_item2(ctx, a):
    paths = a.get("path") or []
    if paths and all(ws.is_reg_path(p) for p in paths):
        for p in paths:
            _seed_legacy(ctx)
            if not ws.reg_exists(ctx.win, ctx.host, p):
                raise _reg_missing(p, "Remove-Item")
            ws.reg_delete_key(ctx.win, ctx.host, p)
            ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": ws.norm_key(p).lower(), "removed": True})
        return []
    return _old_remove_item(ctx, a)


CMDLETS["remove-item"].fn = _remove_item2
CMDLETS["remove-item"].mutating = True


def _rename_item2(ctx, a):
    if ws.is_reg_path(a["path"]):
        _seed_legacy(ctx)
        if not ws.reg_exists(ctx.win, ctx.host, a["path"]):
            raise _reg_missing(a["path"], "Rename-Item")
        newp = ws.norm_key(a["path"]).rpartition("\\")[0] + "\\" + a["newname"]
        if ws.reg_exists(ctx.win, ctx.host, newp):
            raise PSError(f"Rename-Item : Cannot rename because item at '{ws.norm_key(a['path'])}' already exists: a key named '{a['newname']}' is already there.", "Rename-Item", "WriteError", "RenameItemIOError")
        ws.reg_rename_key(ctx.win, ctx.host, a["path"], a["newname"])
        ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": ws.norm_key(a["path"]).lower(), "renamed": a["newname"]})
        return []
    return _old_rename_item(ctx, a)


CMDLETS["rename-item"].fn = _rename_item2


@external("reg", "reg.exe")
def _reg(ctx, args):
    if not args:
        return "REG Operation [Parameters]\n  Operation  [ QUERY | ADD | DELETE | COPY | SAVE | LOAD | UNLOAD | RESTORE | COMPARE | EXPORT | IMPORT | FLAGS ]"
    op = args[0].lower()
    if len(args) < 2:
        return "ERROR: Invalid syntax.\nType \"REG " + op.upper() + " /?\" for usage."
    path = args[1].replace("HKEY_LOCAL_MACHINE", "HKLM").replace("HKEY_CURRENT_USER", "HKCU")
    if not ws.norm_key(path):
        return "ERROR: Invalid key name.\nType \"REG " + op.upper() + " /?\" for usage."
    _seed_legacy(ctx)
    opts: dict[str, str] = {}
    flags = []
    i = 2
    while i < len(args):
        t = args[i].lower()
        if t in ("/v", "/t", "/d", "/s", "/f", "/ve") and t in ("/v", "/t", "/d") and i + 1 < len(args):
            opts[t] = args[i + 1]
            i += 2
            continue
        flags.append(t)
        i += 1
    kpath = ws.norm_key(path)
    if op == "query":
        if not ws.reg_exists(ctx.win, ctx.host, kpath):
            return "ERROR: The system was unable to find the specified registry key or value."
        key = ws.reg_key(m.host_obj(ctx.win, ctx.host), kpath) or {"path": kpath, "values": {}}
        lines = [_long(kpath).replace(":", "")]
        for e in key["values"].values():
            if "/v" in opts and e["name"].lower() != opts["/v"].lower():
                continue
            t = {"DWord": "REG_DWORD", "String": "REG_SZ", "ExpandString": "REG_EXPAND_SZ", "MultiString": "REG_MULTI_SZ", "QWord": "REG_QWORD"}.get(e["type"], "REG_SZ")
            v = hex(e["value"]) if t == "REG_DWORD" and isinstance(e["value"], int) else to_str(e["value"])
            lines.append(f"    {e['name']}    {t}    {v}")
        if "/v" in opts and len(lines) == 1:
            return "ERROR: The system was unable to find the specified registry key or value."
        if "/v" not in opts:
            for s in ws.reg_subkeys(ctx.win, ctx.host, kpath):
                lines.append(_long(kpath + "\\" + s).replace(":", ""))
        m.record_evidence(ctx.win, "registry_read", key=opts.get("/v", "*").lower(), path=kpath.lower(), host=ctx.host)
        return "\n".join(lines) + "\n"
    if op == "add":
        ws.reg_key(m.host_obj(ctx.win, ctx.host), kpath, create=True)
        if "/v" in opts or "/ve" in flags:
            t = (opts.get("/t") or "REG_SZ").upper()
            d = opts.get("/d", "")
            if t in ("REG_DWORD", "REG_QWORD"):
                try:
                    d = int(d, 16) if d.lower().startswith("0x") else int(d)
                except ValueError:
                    return "ERROR: Invalid syntax.\nType \"REG ADD /?\" for usage."
            ws.reg_set(ctx.win, ctx.host, kpath, opts.get("/v", "(Default)"), d, {"REG_DWORD": "DWord", "REG_QWORD": "QWord", "REG_EXPAND_SZ": "ExpandString", "REG_MULTI_SZ": "MultiString"}.get(t, "String"))
            ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": kpath.lower(), "key": opts.get("/v", "").lower(), "value": d})
        ctx.mutated = True
        return "The operation completed successfully."
    if op == "delete":
        if not ws.reg_exists(ctx.win, ctx.host, kpath):
            return "ERROR: The system was unable to find the specified registry key or value."
        if "/v" in opts:
            if not ws.reg_delete_value(ctx.win, ctx.host, kpath, opts["/v"]):
                return "ERROR: The system was unable to find the specified registry key or value."
            ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": kpath.lower(), "key": opts["/v"].lower(), "removed": True})
        elif "/f" in flags or "/va" in flags:
            ws.reg_delete_key(ctx.win, ctx.host, kpath)
            ctx.win.setdefault("registry_changes", []).append({"host": ctx.host, "path": kpath.lower(), "removed": True})
        else:
            return "Permanently delete the registry key (Yes/No)? This lab console cannot answer prompts; add /f."
        ctx.mutated = True
        return "The operation completed successfully."
    return f"REG {op.upper()} is not available in this lab console (QUERY, ADD and DELETE are)."


# ═════ certificates (Cert: provider) ═════════════════════════════════════════════

def _cert_store_path(p: str) -> tuple[str, str] | None:
    mm = re.match(r"^cert:\\(localmachine|currentuser)(?:\\(\w+))?\\?$", p.strip(), re.I)
    if not mm:
        return None
    return mm.group(1).lower(), (mm.group(2) or "")


def _cert_obj(c: dict, win: dict) -> dict:
    return {"_t": "X509Certificate2", "Thumbprint": c["thumbprint"], "Subject": c["subject"], "Issuer": c.get("issuer", c["subject"]), "NotBefore": PSDateTime(c["not_before"]),
            "NotAfter": PSDateTime(c["not_after"]), "FriendlyName": c.get("friendly", ""), "HasPrivateKey": c.get("has_key", True), "DnsNameList": c.get("san", []),
            "SerialNumber": c.get("serial", ""), "EnhancedKeyUsageList": c.get("eku", ["Server Authentication"]), "Expired": win["clock"] > c["not_after"],
            "_cols": ["Thumbprint", "Subject", "NotAfter"]}


VIEWS["X509Certificate2"] = ("table", ["Thumbprint", "Subject", "NotAfter"])


def _cert_gci(ctx: Ctx, p: str) -> list:
    sp = _cert_store_path(p.rstrip("\\"))
    if not sp:
        raise _reg_missing(p, "Get-ChildItem")
    loc, store = sp
    if not store:
        return [_obj("X509Store", Name=s, _cols=["Name"]) for s in ("My", "Root", "CA", "TrustedPeople")]
    h = m.host_obj(ctx.win, ctx.host)
    if store.lower() not in ("my", "root", "ca", "trustedpeople", "webhosting"):
        raise _reg_missing(p, "Get-ChildItem")
    m.record_evidence(ctx.win, "cert_query", host=ctx.host, store=store.lower())
    return [_cert_obj(c, ctx.win) for c in ws.certs(h, {"my": "My", "root": "Root", "ca": "CA", "trustedpeople": "TrustedPeople", "webhosting": "WebHosting"}[store.lower()])]


# ═════ network tools ═════════════════════════════════════════════════════════════

def _listeners(ctx: Ctx, host: str) -> list[tuple[str, int, str, str]]:
    """(proto, port, state, process name) for the host: from services it runs and what the labs declare."""
    h = m.host_obj(ctx.win, host)
    out = [("TCP", 135, "LISTENING", "svchost"), ("TCP", 445, "LISTENING", "System"), ("TCP", 5985, "LISTENING", "System")]
    if h.get("kind") == "dc":
        out += [("TCP", 53, "LISTENING", "dns"), ("TCP", 88, "LISTENING", "lsass"), ("TCP", 389, "LISTENING", "lsass"), ("TCP", 636, "LISTENING", "lsass")]
    if m.find_service(ctx.world, host, "TermService") and m.find_service(ctx.world, host, "TermService")["status"] == "running":
        out.append(("TCP", 3389, "LISTENING", "svchost"))
    for s in h.get("listeners", []):
        out.append((s.get("proto", "TCP"), s["port"], s.get("state", "LISTENING"), s.get("process", "svchost")))
    return out


@external("netstat", "netstat.exe")
def _netstat(ctx, args):
    low = [x.lower() for x in args]
    flags = "".join(x[1:] for x in low if x.startswith("-") and not x.startswith("--"))
    if not flags:
        flags = "".join(x[1:] for x in low if x.startswith("/"))
    ip = m.host_obj(ctx.win, ctx.host)["ip"]
    lines = ["", "Active Connections", "", "  Proto  Local Address          Foreign Address        State" + ("           PID" if "o" in flags else "")]
    pids = {p["ProcessName"]: p["Id"] for p in wb.processes(ctx.world, ctx.host)}
    for proto, port, st, pn in sorted(_listeners(ctx, ctx.host), key=lambda x: x[1]):
        row = f"  {proto:<6} {('0.0.0.0:' + str(port)):<22} {'0.0.0.0:0':<22} {st}"
        if "o" in flags:
            row = row.ljust(68) + str(pids.get(pn, 4))
        lines.append(row)
    m.record_evidence(ctx.win, "netstat", host=ctx.host)
    return "\n".join(lines)


@external("arp", "arp.exe")
def _arp(ctx, args):
    low = [x.lower() for x in args]
    if "-d" in low or "-d" in low:
        h = m.host_obj(ctx.win, ctx.host)
        h["arp"] = []
        ctx.mutated = True
        return ""
    if "-a" not in low and "/a" not in low:
        return "Displays and modifies the IP-to-Physical address translation tables used by address resolution protocol (ARP).\n\nARP -s inet_addr eth_addr [if_addr]\nARP -d inet_addr [if_addr]\nARP -a [inet_addr] [-N if_addr] [-v]"
    h = m.host_obj(ctx.win, ctx.host)
    ip = h["ip"]
    peers = [(x["ip"], "00-50-56-" + "-".join(f"{(int(p) * 7 + 11) % 256:02x}" for p in x["ip"].split(".")[1:])) for k, x in ctx.win["hosts"].items() if k != ctx.host][:4]
    lines = ["", f"Interface: {ip} --- 0x6", "  Internet Address      Physical Address      Type"]
    gw = ip.rsplit(".", 1)[0] + ".1"
    lines.append(f"  {gw:<22}00-50-56-aa-bb-01     dynamic")
    for pip, mac in (h.get("arp") or [(a, b) for a, b in peers[:2]]):
        lines.append(f"  {pip:<22}{mac}     dynamic")
    lines.append(f"  224.0.0.22            01-00-5e-00-00-16     static")
    return "\n".join(lines)


@external("schtasks", "schtasks.exe")
def _schtasks(ctx, args):
    low = [x.lower() for x in args]
    h = m.host_obj(ctx.win, ctx.host)
    if not args or "/query" not in low:
        return "SCHTASKS /Query is the form available in this lab console (use the ScheduledTasks cmdlets for changes)."
    rows = [["TaskName", "Next Run Time", "Status"], ["=" * 40, "=" * 22, "=" * 15]]
    for t in h.get("tasks", []):
        rows.append(["\\" + t["name"], "N/A" if t.get("state") == "Disabled" else m.human(ctx.win["clock"] + 300), t.get("state", "Ready")])
    m.record_evidence(ctx.win, "task_query", host=ctx.host)
    return "\n".join(f"{r[0]:<41}{r[1]:<23}{r[2]}" for r in rows)


wb.BOOT_HOOKS.append(lambda world, win, hn, h: None)
