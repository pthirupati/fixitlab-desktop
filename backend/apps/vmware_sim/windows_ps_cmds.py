"""Core cmdlets and console tools for the graded Windows labs: pipeline, files, services, event logs, remoting, network.

Names, parameters and output property names follow Microsoft Learn. Directory/role cmdlets live in
`windows_ps_roles.py`. Every mutating cmdlet goes through the model, so the GUI consoles and the shell agree.
"""

from __future__ import annotations

import fnmatch
import re

from . import windows_model as m
from .windows_ps import (CMDLETS, PSDate, PSDateTime, PSError, VIEWS, FORMATTER_FN, Ctx, _prop, _val, cmdlet, eval_condition, external,
                         fmt_list, fmt_table, text, run_script, execute)


class PSSize(int):
    def __str__(self) -> str:
        b = int(self)
        if b >= 1 << 30:
            return f"{b / (1 << 30):.2f} GB"
        if b >= 1 << 20:
            return f"{b / (1 << 20):.2f} MB"
        return f"{b / 1024:.2f} KB" if b >= 1024 else f"{b} B"


def _gb(x: float) -> PSSize:
    return PSSize(int(x * (1 << 30)))


def _host(ctx: Ctx, name: str | None) -> str:
    """Resolve a -ComputerName value to a modelled host (WinRM-style failure otherwise)."""
    if not name or name in (".", "localhost"):
        return ctx.host
    hn = m.host_name(ctx.win, name)
    if not hn:
        raise PSError(f"Connecting to remote server {name} failed with the following error message : WinRM cannot process the "
                      "request. The following error occurred while using Kerberos authentication: Cannot find the computer "
                      f"{name}. Verify that the computer exists on the network and that the name provided is spelled correctly.",
                      "", "OpenError", "PSSessionStateBroken")
    if not m.host_obj(ctx.win, hn).get("reachable", True):
        raise PSError(f"Connecting to remote server {name} failed with the following error message : The WinRM client sent a "
                      "request to an HTTP server and got a response saying the requested HTTP URL was not available.",
                      "", "OpenError", "PSSessionStateBroken")
    return hn


def _need_module(ctx: Ctx, module: str, cmd: str) -> None:
    h = m.host_obj(ctx.win, ctx.host) or {}
    if module and module not in h.get("modules", []):
        raise PSError(f"The term '{cmd}' is not recognized as the name of a cmdlet, function, script file, or operable program. "
                      "Check the spelling of the name, or if a path was included, verify that the path is correct and try again.",
                      cmd, "ObjectNotFound", "CommandNotFoundException")


def _obj(t: str, **kw) -> dict:
    d = {"_t": t}
    d.update(kw)
    return d


def _items(a: dict) -> list:
    return a.get("_pipe") or []


# ── pipeline cmdlets ────────────────────────────────────────────────────────────

@cmdlet("Format-Table", {"Property": "list", "AutoSize": "sw", "Wrap": "sw", "Force": "sw", "HideTableHeaders": "sw"},
        ["Property"], pipeline="InputObject")
def _format_table(ctx, a):
    objs = [dict(o) for o in _items(a) if isinstance(o, dict)]
    if not objs:
        return []
    cols = a.get("property")
    if not cols:
        view = VIEWS.get(objs[0].get("_t"))
        cols = objs[0].get("_cols") or (view[1] if view else [k for k in objs[0] if not k.startswith("_")])
    cols = _expand_props(objs[0], cols)
    return [text(fmt_table(objs, cols).rstrip("\n"))]


@cmdlet("Format-List", {"Property": "list", "Force": "sw"}, ["Property"], pipeline="InputObject")
def _format_list(ctx, a):
    objs = [o for o in _items(a) if isinstance(o, dict)]
    if not objs:
        return []
    cols = a.get("property")
    if cols:
        cols = _expand_props(objs[0], cols)
    else:
        view = VIEWS.get(objs[0].get("_t"))
        cols = objs[0].get("_cols") or (view[1] if view else None)
    return [text(fmt_list(objs, cols).strip("\n"))]


def _expand_props(sample: dict, cols: list) -> list:
    out = []
    for c in cols:
        if c == "*":
            out += [k for k in sample if not k.startswith("_")]
        else:
            out += [k for k in sample if k.lower() == c.lower()] or [c]
    return out


@cmdlet("Select-Object", {"Property": "list", "First": "int", "Last": "int", "ExpandProperty": "str", "Unique": "sw",
                          "Skip": "int"}, ["Property"], pipeline="InputObject")
def _select(ctx, a):
    objs = list(_items(a))
    if a.get("skip"):
        objs = objs[a["skip"]:]
    if a.get("first") is not None:
        objs = objs[: a["first"]]
    if a.get("last") is not None:
        objs = objs[-a["last"]:] if a["last"] else []
    if a.get("expandproperty"):
        out = []
        for o in objs:
            v = _prop(o, a["expandproperty"])
            if isinstance(v, list):
                out += v
            elif v is not None:
                out.append(v)
        return out
    props = a.get("property")
    if props:
        from .windows_ps_util import block_value
        out = []
        for o in objs:
            if not isinstance(o, dict):
                out.append(o)
                continue
            row, keys = {}, []
            for p in props:
                if isinstance(p, dict):
                    pl = {str(k).lower(): v for k, v in p.items()}
                    name = pl.get("name") or pl.get("n") or pl.get("label") or pl.get("l")
                    expr = pl.get("expression") or pl.get("e")
                    if name is None or expr is None:
                        raise PSError("Select-Object: a calculated property needs @{Name='...'; Expression={...}}.", "Select-Object", "InvalidArgument")
                    expr = str(expr).strip()
                    val = block_value(ctx, expr[1:-1], o) if expr.startswith("{") else _prop(o, expr)
                    keys.append(str(name))
                    row[str(name)] = val
                else:
                    for k in _expand_props(o, [p]):
                        keys.append(k)
                        row[k] = _prop(o, k)
            out.append(dict({"_t": "Selected", "_cols": keys}, **row))
        return out
    return objs


@cmdlet("Sort-Object", {"Property": "list", "Descending": "sw", "Unique": "sw"}, ["Property"], pipeline="InputObject")
def _sort(ctx, a):
    objs = list(_items(a))
    props = a.get("property") or []

    def key(o):
        vals = []
        for p in props or [None]:
            v = _prop(o, p) if (p and isinstance(o, dict)) else o
            vals.append((0, v) if isinstance(v, (int, float)) else (1, str(v).lower()))
        return vals
    return sorted(objs, key=key, reverse=bool(a.get("descending")))


@cmdlet("Where-Object", {"FilterScript": "any", "Property": "str", "EQ": "any", "NE": "any", "GT": "any", "LT": "any",
                         "Like": "any", "Match": "any"}, ["FilterScript"], pipeline="InputObject")
def _where(ctx, a):
    objs = list(_items(a))
    fs = a.get("filterscript")
    if isinstance(fs, tuple) and fs[0] == "block":
        from .windows_ps_util import block_value
        from .windows_ps_script import truthy
        return [o for o in objs if truthy(block_value(ctx, fs[1], o))]
    if a.get("property"):
        p = a["property"]
        for op, key in (("-eq", "eq"), ("-ne", "ne"), ("-gt", "gt"), ("-lt", "lt"), ("-like", "like"), ("-match", "match")):
            if key in a:
                return [o for o in objs if eval_condition(ctx, f"$_.{p} {op} '{a[key]}'", o)]
    if isinstance(fs, str):
        # `Where-Object Name -eq x` is parsed by the binder as positional only; keep it honest
        raise PSError("Use Where-Object { $_.Property -eq 'value' } (or -Property with -EQ/-NE/-GT/-LT/-Like/-Match).",
                      "Where-Object", "InvalidArgument")
    raise PSError("Where-Object needs a script block such as { $_.Status -eq 'Stopped' }.", "Where-Object", "InvalidArgument")


@cmdlet("Measure-Object", {"Property": "list", "Sum": "sw", "Average": "sw", "Maximum": "sw", "Minimum": "sw"}, ["Property"],
        pipeline="InputObject")
def _measure(ctx, a):
    objs = list(_items(a))
    out = {"_t": "Measure", "Count": len(objs)}
    p = (a.get("property") or [None])[0]
    if p:
        vals = [float(_prop(o, p) or 0) for o in objs]
        sizey = any(isinstance(_prop(o, p), PSSize) or p.lower() == "length" for o in objs)
        conv = (lambda v: PSSize(int(v))) if sizey else (lambda v: v)
        if a.get("sum"):
            out["Sum"] = conv(sum(vals))
        if a.get("average") and vals:
            out["Average"] = sum(vals) / len(vals)
        if a.get("maximum") and vals:
            out["Maximum"] = conv(max(vals))
        if a.get("minimum") and vals:
            out["Minimum"] = conv(min(vals))
        out["Property"] = p
    out["_cols"] = [k for k in out if not k.startswith("_")]
    return [out]


@cmdlet("Out-String", {"Stream": "sw", "Width": "int"}, pipeline="InputObject")
def _out_string(ctx, a):
    from .windows_ps import format_default
    return [text(format_default(_items(a)))]


@cmdlet("Out-Host", {"Paging": "sw"}, pipeline="InputObject")
def _out_host(ctx, a):
    return _items(a)


@cmdlet("Out-Null", {}, pipeline="InputObject")
def _out_null(ctx, a):
    return []


@cmdlet("Write-Output", {"InputObject": "list"}, ["InputObject"], pipeline="InputObject")
def _write_output(ctx, a):
    return [text(str(x)) for x in (a.get("inputobject") or [])] or _items(a)


@cmdlet("Write-Host", {"Object": "list", "ForegroundColor": "str", "NoNewline": "sw"}, ["Object"])
def _write_host(ctx, a):
    return [text(" ".join(str(x) for x in (a.get("object") or [])))]


@cmdlet("Clear-Host", {})
def _clear_host(ctx, a):
    return []


@cmdlet("Import-Module", {"Name": "list", "Force": "sw", "Global": "sw"}, ["Name"])
def _import_module(ctx, a):
    known = {"activedirectory", "dnsserver", "dhcpserver", "grouppolicy", "webadministration", "smbshare", "netsecurity",
             "scheduledtasks", "dnsclient", "storage", "pswindowsupdate", "microsoft.powershell.utility"}
    for n in a.get("name") or []:
        if n.lower() not in known:
            raise PSError(f"The specified module '{n}' was not loaded because no valid module file was found in any module "
                          "directory.", "Import-Module", "ResourceUnavailable", "Modules_ModuleNotFound")
    return []


@cmdlet("Get-Command", {"Name": "list", "Module": "str", "CommandType": "str"}, ["Name"])
def _get_command(ctx, a):
    names = a.get("name")
    if names:
        out = []
        for n in names:
            low = n.lower()
            if low in CMDLETS:
                s = CMDLETS[low]
                out.append(_obj("CommandInfo", CommandType="Cmdlet", Name=s.name, Version="1.0.0.0", Source=s.module or "Microsoft.PowerShell.Management"))
            else:
                raise PSError(f"The term '{n}' is not recognized as the name of a cmdlet, function, script file, or operable program. "
                              "Check the spelling of the name, or if a path was included, verify that the path is correct and try again.",
                              "Get-Command", "ObjectNotFound", "CommandNotFoundException")
        return out
    return [_obj("CommandInfo", CommandType="Cmdlet", Name=s.name, Version="1.0.0.0", Source=s.module or "Microsoft.PowerShell.Management")
            for s in sorted(CMDLETS.values(), key=lambda s: s.name.lower())]


VIEWS["CommandInfo"] = ("table", ["CommandType", "Name", "Version", "Source"])


@cmdlet("Get-Help", {"Name": "str", "Examples": "sw", "Full": "sw"}, ["Name"])
def _get_help(ctx, a):
    raise PSError("Get-Help could not find help files for this command because Update-Help has not been run on this lab host. "
                  "Use Get-Command to see which cmdlets this lab console supports; Microsoft Learn documents their parameters.",
                  "Get-Help", "ObjectNotFound", "HelpNotFound")


@cmdlet("Get-Date", {"Format": "str", "Date": "str", "UFormat": "str"})
def _get_date(ctx, a):
    from .windows_ps import PSDateTime
    t = ctx.win["clock"]
    if a.get("format"):
        from .windows_ps_script import format_datetime
        return [text(format_datetime(t, a["format"]))]
    return [PSDateTime(t)]


@cmdlet("ConvertTo-SecureString", {"String": "str", "AsPlainText": "sw", "Force": "sw"}, ["String"], mandatory=["String"])
def _secure(ctx, a):
    if not (a.get("asplaintext") and a.get("force")):
        raise PSError("ConvertTo-SecureString : Specify -AsPlainText together with -Force to convert a plain-text string.",
                      "ConvertTo-SecureString", "InvalidArgument")
    return [{"_t": "SecureString", "value": a["string"]}]


# ── navigation, files ───────────────────────────────────────────────────────────

def _abs(ctx: Ctx, path: str) -> str:
    p = (path or "").replace("/", "\\")
    if not re.match(r"^[A-Za-z]:", p) and not p.startswith("\\\\"):
        p = ctx.win["cwd"].rstrip("\\") + "\\" + p
    return p


def _fs(ctx: Ctx, host: str | None = None) -> dict:
    return m.host_obj(ctx.win, host or ctx.host)["fs"]


class FileInfoFmt:
    pass


def _fmt_files(objs: list[dict]) -> str:
    out, by_dir = [], {}
    for o in objs:
        by_dir.setdefault(o["Directory"], []).append(o)
    for d, items in by_dir.items():
        rows = [[o["Mode"], str(o["LastWriteTime"]), "" if o["Mode"].startswith("d") else str(o["Length"]), o["Name"]] for o in items]
        w = [max(len(h), max(len(r[i]) for r in rows)) for i, h in enumerate(["Mode", "LastWriteTime", "Length", "Name"])]
        lines = ["", f"    Directory: {d}", "",
                 f"{'Mode'.ljust(w[0])} {'LastWriteTime'.rjust(w[1])} {'Length'.rjust(w[2])} Name",
                 f"{'----'.ljust(w[0])} {'-------------'.rjust(w[1])} {'------'.rjust(w[2])} ----"]
        for r in rows:
            lines.append(f"{r[0].ljust(w[0])} {r[1].rjust(w[1])} {r[2].rjust(w[2])} {r[3]}")
        out.append("\n".join(lines))
    return "\n".join(out) + "\n"


FORMATTER_FN["FileInfo"] = _fmt_files


def _file_obj(path: str, meta: dict) -> dict:
    d, _, n = path.rpartition("\\")
    is_dir = meta.get("type") == "dir"
    return {"_t": "FileInfo", "Mode": "d-----" if is_dir else "-a----", "LastWriteTime": PSDate(meta.get("mtime", 0)),
            "Length": PSSize(meta.get("size", 0)) if not is_dir else 0, "Name": n, "FullName": path, "Directory": d or path}


@cmdlet("Get-ChildItem", {"Path": "str", "Recurse": "sw", "File": "sw", "Directory": "sw", "Filter": "str", "Force": "sw",
                          "Name": "sw", "Include": "list", "Depth": "int", "CodeSigningCert": "sw"}, ["Path"], pipeline="Path")
def _get_childitem(ctx, a):
    fs = _fs(ctx)
    path = _abs(ctx, a.get("path") or ".")
    if path.endswith("\\.") or a.get("path") in (None, "."):
        path = ctx.win["cwd"]
    items: list[tuple[str, dict]] = []
    if "*" in path or "?" in path:
        base = path.rsplit("\\", 1)[0]
        pat = path.rsplit("\\", 1)[1]
        for k, v in fs.items():
            if k.lower().rpartition("\\")[0] == base.lower() and fnmatch.fnmatch(k.rpartition("\\")[2].lower(), pat.lower()):
                items.append((k, v))
    else:
        exact = next((k for k in fs if k.lower() == path.lower().rstrip("\\") and fs[k].get("type") == "file"), None)
        if exact:
            items = [(exact, fs[exact])]
        else:
            has_dir = any(k.lower().startswith(path.lower().rstrip("\\") + "\\") for k in fs) or any(
                k.lower() == path.lower().rstrip("\\") for k in fs)
            if not has_dir and not re.fullmatch(r"[A-Za-z]:\\?", path):
                raise PSError(f"Cannot find path '{path}' because it does not exist.", "Get-ChildItem", "ObjectNotFound",
                              "PathNotFound,Microsoft.PowerShell.Commands.GetChildItemCommand")
            if a.get("recurse"):
                items = [(k, v) for k, v in fs.items() if k.lower().startswith(path.lower().rstrip("\\") + "\\")]
            else:
                items = [(v["path"], v) for _, v in m.fs_dir_entries(fs, path)]
    if a.get("filter"):
        items = [(k, v) for k, v in items if fnmatch.fnmatch(k.rpartition("\\")[2].lower(), a["filter"].lower())]
    if a.get("file"):
        items = [(k, v) for k, v in items if v.get("type") == "file"]
    if a.get("directory"):
        items = [(k, v) for k, v in items if v.get("type") == "dir"]
    items.sort(key=lambda kv: kv[0].lower())
    if a.get("name"):
        return [text(k.rpartition("\\")[2]) for k, _ in items]
    return [_file_obj(k, v) for k, v in items]


@cmdlet("Set-Location", {"Path": "str"}, ["Path"], mandatory=["Path"])
def _set_location(ctx, a):
    p = _abs(ctx, a["path"]).rstrip("\\") or "C:\\"
    if not re.fullmatch(r"[A-Za-z]:", p) and not any(k.lower().startswith(p.lower() + "\\") or k.lower() == p.lower()
                                                     for k in _fs(ctx)):
        raise PSError(f"Cannot find path '{p}' because it does not exist.", "Set-Location", "ObjectNotFound",
                      "PathNotFound,Microsoft.PowerShell.Commands.SetLocationCommand")
    ctx.win["cwd"] = p if len(p) > 2 else p + "\\"
    return []


@cmdlet("Get-Location", {})
def _get_location(ctx, a):
    return [_obj("PathInfo", Path=ctx.win["cwd"])]


VIEWS["PathInfo"] = ("table", ["Path"])


@cmdlet("Get-Content", {"Path": "str", "TotalCount": "int", "Tail": "int"}, ["Path"], mandatory=["Path"])
def _get_content(ctx, a):
    p = _abs(ctx, a["path"])
    f = next((v for k, v in _fs(ctx).items() if k.lower() == p.lower()), None)
    if f is None:
        raise PSError(f"Cannot find path '{p}' because it does not exist.", "Get-Content", "ObjectNotFound",
                      "PathNotFound,Microsoft.PowerShell.Commands.GetContentCommand")
    if "content" not in f:
        raise PSError(f"This lab host does not model the contents of '{p}'.", "Get-Content", "NotImplemented")
    return [text(f["content"])]


@cmdlet("Set-Content", {"Path": "str", "Value": "list"}, ["Path", "Value"])
def _set_content(ctx, a):
    raise PSError("Writing file contents is not available in this lab console.", "Set-Content", "NotImplemented")


@cmdlet("Test-Path", {"Path": "str"}, ["Path"], mandatory=["Path"])
def _test_path(ctx, a):
    p = _abs(ctx, a["path"]).rstrip("\\")
    fs = _fs(ctx)
    ok = any(k.lower() == p.lower() or k.lower().startswith(p.lower() + "\\") for k in fs) or bool(re.fullmatch(r"[A-Za-z]:", p))
    return [ok]


@cmdlet("Remove-Item", {"Path": "list", "Recurse": "sw", "Force": "sw", "Confirm": "sw"}, ["Path"], pipeline="Path", mutating=True)
def _remove_item(ctx, a):
    fs = _fs(ctx)
    paths: list[str] = []
    for p in a.get("path") or []:
        paths.append(_abs(ctx, p))
    for o in _items(a):
        if isinstance(o, dict) and o.get("FullName"):
            paths.append(o["FullName"])
    if not paths:
        if a.get("_pipe") is not None:
            return []
        raise PSError("Cannot bind argument to parameter 'Path' because it is null.", "Remove-Item", "InvalidData")
    for p in paths:
        if "*" in p or "?" in p:
            matches = m.fs_find(fs, p)
        else:
            matches = [k for k in fs if k.lower() == p.lower().rstrip("\\")]
            if not matches and any(k.lower().startswith(p.lower().rstrip("\\") + "\\") for k in fs):
                matches = [p.rstrip("\\")]
        if not matches:
            raise PSError(f"Cannot find path '{p}' because it does not exist.", "Remove-Item", "ObjectNotFound",
                          "PathNotFound,Microsoft.PowerShell.Commands.RemoveItemCommand")
        for k in matches:
            kids = [x for x in fs if x.lower().startswith(k.lower() + "\\")]
            if (fs.get(k, {}).get("type") == "dir" or kids) and kids and not a.get("recurse"):
                raise PSError(f"The item at {k} has children and the Recurse parameter was not specified. Specify -Recurse to remove "
                              "the item and everything below it.", "Remove-Item", "InvalidOperation")
            if k.lower().startswith("c:\\windows\\system32\\winevt\\logs\\") or k.lower().startswith("c:\\windows\\system32\\config"):
                raise PSError(f"Cannot remove item {k}: The process cannot access the file '{k}' because it is being used by another "
                              "process.", "Remove-Item", "WriteError", "RemoveFileSystemItemIOError")
            if k.lower() in ("c:\\windows", "c:\\windows\\system32") or k.lower().startswith("c:\\windows\\system32\\"):
                ctx.win.setdefault("damage", []).append(f"removed {k}")
            for x in kids:
                fs.pop(x, None)
            fs.pop(k, None)
            ctx.win.setdefault("removed", []).append({"path": k, "at": ctx.win["clock"]})
    return []


@cmdlet("Rename-Item", {"Path": "str", "NewName": "str"}, ["Path", "NewName"], mandatory=["Path", "NewName"], mutating=True)
def _rename_item(ctx, a):
    fs = _fs(ctx)
    p = _abs(ctx, a["path"]).rstrip("\\")
    keys = [k for k in fs if k.lower() == p.lower() or k.lower().startswith(p.lower() + "\\")]
    if not keys:
        raise PSError(f"Cannot find path '{p}' because it does not exist.", "Rename-Item", "ObjectNotFound",
                      "PathNotFound,Microsoft.PowerShell.Commands.RenameItemCommand")
    if p.lower().endswith("softwaredistribution"):
        for n in ("wuauserv", "bits"):
            s = m.find_service(ctx.world, ctx.host, n)
            if s and s["status"] == "running":
                raise PSError(f"Rename-Item : The process cannot access the file because it is being used by another process "
                              f"(the {s['display']} service is running).", "Rename-Item", "WriteError", "RenameItemIOError")
    new_base = p.rpartition("\\")[0] + "\\" + a["newname"]
    for k in keys:
        fs[new_base + k[len(p):]] = fs.pop(k)
    ctx.win.setdefault("renamed", []).append({"from": p, "to": new_base})
    return []


# ── Volumes, disks ──────────────────────────────────────────────────────────────

@cmdlet("Get-Volume", {"DriveLetter": "str", "FileSystemLabel": "str"}, ["DriveLetter"], module="")
def _get_volume(ctx, a):
    h = m.host_obj(ctx.win, ctx.host)
    out = []
    m.record_evidence(ctx.win, "volume", host=ctx.host)
    for v in h.get("volumes", []):
        if a.get("driveletter") and v["letter"][0].lower() != a["driveletter"][0].lower():
            continue
        free = m.volume_free_gb(h, v["letter"])
        out.append(_obj("Volume", DriveLetter=v["letter"][0], FriendlyName=v.get("label", ""), FileSystemType=v.get("fs", "NTFS"),
                        DriveType="Fixed", HealthStatus="Healthy", OperationalStatus="OK", SizeRemaining=_gb(free), Size=_gb(v["size_gb"])))
    return out


VIEWS["Volume"] = ("table", ["DriveLetter", "FriendlyName", "FileSystemType", "DriveType", "HealthStatus", "OperationalStatus",
                             "SizeRemaining", "Size"])


@cmdlet("Get-CimInstance", {"ClassName": "str", "Filter": "str", "ComputerName": "str", "Namespace": "str"}, ["ClassName"],
        mandatory=["ClassName"])
def _get_cim(ctx, a):
    host = _host(ctx, a.get("computername"))
    cls = a["classname"].lower()
    flt = a.get("filter") or ""
    if cls == "win32_service":
        out = []
        for s in m.host_services(ctx.world, host):
            row = _obj("Win32_Service", Name=s["name"], DisplayName=s["display"], ProcessId=0 if s["status"] != "running" else 1024,
                       StartMode={"automatic": "Auto", "automatic-delayed": "Auto", "manual": "Manual", "disabled": "Disabled"}[s["startup"]],
                       State="Running" if s["status"] == "running" else "Stopped", Status="OK", ExitCode=0,
                       StartName=s.get("logon") or "LocalSystem", PathName=s.get("binary", f"C:\\Windows\\System32\\svchost.exe -k {s['name']}"))
            out.append(row)
        mm = re.fullmatch(r"\s*(\w+)\s*=\s*'([^']*)'\s*", flt)
        if flt and not mm:
            raise PSError(f"Get-CimInstance : Invalid query \"{flt}\" (this lab console supports Property='value' filters).",
                          "Get-CimInstance", "InvalidArgument", "MI RESULT 7")
        if mm:
            out = [o for o in out if str(_prop(o, mm.group(1))).lower() == mm.group(2).lower()]
        return out
    if cls == "win32_logicaldisk":
        h = m.host_obj(ctx.win, host)
        return [_obj("Win32_LogicalDisk", DeviceID=v["letter"], DriveType=3, ProviderName="", FreeSpace=_gb(m.volume_free_gb(h, v["letter"])),
                     Size=_gb(v["size_gb"]), VolumeName=v.get("label", "")) for v in h.get("volumes", [])]
    raise PSError(f"Get-CimInstance : Invalid class '{a['classname']}' (this lab console models Win32_Service and Win32_LogicalDisk).",
                  "Get-CimInstance", "MetadataError", "HRESULT 0x80041010")


VIEWS["Win32_Service"] = ("table", ["Name", "ProcessId", "StartMode", "State", "Status", "ExitCode"])
VIEWS["Win32_LogicalDisk"] = ("table", ["DeviceID", "DriveType", "ProviderName", "VolumeName", "Size", "FreeSpace"])


# ── services ────────────────────────────────────────────────────────────────────

STARTUP = {"automatic": "automatic", "manual": "manual", "disabled": "disabled", "automaticdelayedstart": "automatic-delayed"}


def _svc_obj(world: dict, host: str, s: dict) -> dict:
    deps = [d for d in s.get("depends_on", [])]
    dependents = [x["name"] for x in m.host_services(world, host) if s["name"].lower() in [d.lower() for d in x.get("depends_on", [])]]
    return _obj("ServiceController", Status="Running" if s["status"] == "running" else "Stopped", Name=s["name"], DisplayName=s["display"],
                ServiceName=s["name"], StartType={"automatic": "Automatic", "automatic-delayed": "Automatic", "manual": "Manual",
                                                   "disabled": "Disabled"}[s["startup"]],
                ServicesDependedOn=deps, DependentServices=dependents, CanStop=s["status"] == "running",
                _cols=["Status", "Name", "DisplayName"])


VIEWS["ServiceController"] = ("table", ["Status", "Name", "DisplayName"])


@cmdlet("Get-Service", {"Name": "list", "DisplayName": "list", "ComputerName": "str", "DependentServices": "sw",
                        "RequiredServices": "sw", "Include": "list", "Exclude": "list"}, ["Name"], pipeline="Name")
def _get_service(ctx, a):
    host = _host(ctx, a.get("computername"))
    svcs = m.host_services(ctx.world, host)
    names = a.get("name") or a.get("displayname")
    out = []
    if names:
        for n in names:
            hits = [s for s in svcs if fnmatch.fnmatch(s["name"].lower(), n.lower()) or fnmatch.fnmatch(s["display"].lower(), n.lower())]
            if not hits and "*" not in n:
                raise PSError(f"Cannot find any service with service name '{n}'.", "Get-Service", "ObjectNotFound",
                              "NoServiceFoundForGivenName,Microsoft.PowerShell.Commands.GetServiceCommand")
            out += hits
    else:
        out = list(svcs)
    m.record_evidence(ctx.win, "service_query", host=host, names=",".join(names or []))
    if a.get("dependentservices") or a.get("requiredservices"):
        rel = []
        for s in out:
            if a.get("requiredservices"):
                rel += [x for x in svcs if x["name"].lower() in [d.lower() for d in s.get("depends_on", [])]]
            else:
                rel += [x for x in svcs if s["name"].lower() in [d.lower() for d in x.get("depends_on", [])]]
        out = rel
    return [_svc_obj(ctx.world, host, s) for s in out]


def _log_scm(ctx, host, eid, level, msg):
    m.add_event(ctx.win, host, "System", eid, level, "Service Control Manager", msg)


def _logon_failure(ctx, host, s) -> str:
    """'' when the service can log on, else the Windows error text."""
    logon = s.get("logon") or "LocalSystem"
    if logon.lower() in ("localsystem", "nt authority\\system", "nt authority\\networkservice", "nt authority\\localservice"):
        return ""
    if s.get("stale_password"):
        return "Logon failure: unknown user name or bad password."
    u = m.find_user(ctx.world, logon)
    if u is None:
        return ""
    if not u.get("enabled"):
        return "Logon failure: account currently disabled."
    if u.get("locked"):
        return "Logon failure: referenced account is currently locked out and may not be logged on to."
    if m.account_expired(ctx.world, u):
        return "Logon failure: account has expired."
    return ""


SERVICE_START_HOOKS: dict = {}
SERVICE_STOP_HOOKS: dict = {}


def start_service(ctx: Ctx, host: str, s: dict, depth: int = 0) -> None:
    """Start with SCM rules; raises PSError with the real wording on failure."""
    if s["status"] == "running":
        return
    disp = s["display"]
    if s["startup"] == "disabled":
        raise PSError(f"Service '{disp} ({s['name']})' cannot be started due to the following error: Cannot start service {s['name']} on computer '.'.",
                      "Start-Service", "OpenError", "CouldNotStartService")
    svcs = m.host_services(ctx.world, host)
    for dn in s.get("depends_on", []):
        dep = next((x for x in svcs if x["name"].lower() == dn.lower()), None)
        if dep and dep["status"] != "running":
            if dep["startup"] == "disabled":
                _log_scm(ctx, host, 7001, "Error", f"The {disp} service depends on the {dep['display']} service which failed to start because "
                         "of the following error: \nThe service cannot be started, either because it is disabled or because it has no enabled devices associated with it.")
                _log_scm(ctx, host, 7000, "Error", f"The {disp} service failed to start due to the following error: \nThe dependency service or group failed to start.")
                raise PSError(f"Service '{disp} ({s['name']})' cannot be started due to the following error: Cannot start service {s['name']} on computer '.'.",
                              "Start-Service", "OpenError", "CouldNotStartService")
            start_service(ctx, host, dep, depth + 1)
    why = _logon_failure(ctx, host, s)
    if why:
        _log_scm(ctx, host, 7038, "Error", f"The {s['name']} service was unable to log on as {s.get('logon')} with the currently configured password "
                 f"due to the following error: \n{why}\n\nTo ensure that the service is configured properly, use the Services snap-in in Microsoft Management Console (MMC).")
        _log_scm(ctx, host, 7000, "Error", f"The {disp} service failed to start due to the following error: \nThe service did not start due to a logon failure.")
        raise PSError(f"Service '{disp} ({s['name']})' cannot be started due to the following error: Cannot start service {s['name']} on computer '.'.",
                      "Start-Service", "OpenError", "CouldNotStartService")
    if s.get("check_binary"):
        from . import windows_boot as _wb
        exe = _wb.resolve_service_exe(m.host_obj(ctx.win, host), s.get("binary", ""))
        if not exe:
            _log_scm(ctx, host, 7000, "Error", f"The {disp} service failed to start due to the following error: \nThe system cannot find the file specified.")
            raise PSError(f"Service '{disp} ({s['name']})' cannot be started due to the following error: Cannot start service {s['name']} on computer '.'.",
                          "Start-Service", "OpenError", "CouldNotStartService")
        s["resolved_exe"] = exe
    s["status"] = "running"
    s["started_at"] = ctx.win["clock"]
    if s["name"].lower() == "dhcpserver":
        ctx.win["dhcp"]["service_aware"] = bool(ctx.win["dhcp"].get("authorized"))
    hook = SERVICE_START_HOOKS.get(s["name"].lower())
    if hook:
        hook(ctx, host, s)
    _log_scm(ctx, host, 7036, "Information", f"The {disp} service entered the running state.")


def stop_service(ctx: Ctx, host: str, s: dict, force: bool) -> None:
    svcs = m.host_services(ctx.world, host)
    dependents = [x for x in svcs if s["name"].lower() in [d.lower() for d in x.get("depends_on", [])] and x["status"] == "running"]
    if dependents and not force:
        raise PSError(f"Cannot stop service '{s['display']} ({s['name']})' because it has dependent services. It can only be stopped if the Force flag is set.",
                      "Stop-Service", "InvalidOperation", "ServiceHasDependentServices")
    for d in dependents:
        stop_service(ctx, host, d, True)
    if s["status"] == "running":
        s["status"] = "stopped"
        hook = SERVICE_STOP_HOOKS.get(s["name"].lower())
        if hook:
            hook(ctx, host, s)
        _log_scm(ctx, host, 7036, "Information", f"The {s['display']} service entered the stopped state.")


def _svc_names(a: dict) -> list[str]:
    names = list(a.get("name") or [])
    for o in _items(a):
        if isinstance(o, dict) and o.get("Name"):
            names.append(o["Name"])
    return names


def _each_service(ctx, a, cmd, fn):
    host = _host(ctx, a.get("computername"))
    names = _svc_names(a)
    if not names:
        raise PSError("Cannot bind argument to parameter 'Name' because it is null.", cmd, "InvalidData")
    for n in names:
        s = m.find_service(ctx.world, host, n)
        if not s:
            raise PSError(f"Cannot find any service with service name '{n}'.", cmd, "ObjectNotFound",
                          f"NoServiceFoundForGivenName,Microsoft.PowerShell.Commands.{cmd.replace('-', '')}Command")
        fn(host, s)
    return [_svc_obj(ctx.world, host, m.find_service(ctx.world, host, names[0]))] if a.get("passthru") else []


@cmdlet("Start-Service", {"Name": "list", "PassThru": "sw", "ComputerName": "str"}, ["Name"], pipeline="Name", mutating=True)
def _start_service(ctx, a):
    return _each_service(ctx, a, "Start-Service", lambda h, s: start_service(ctx, h, s))


@cmdlet("Stop-Service", {"Name": "list", "Force": "sw", "PassThru": "sw", "ComputerName": "str"}, ["Name"], pipeline="Name", mutating=True)
def _stop_service(ctx, a):
    return _each_service(ctx, a, "Stop-Service", lambda h, s: stop_service(ctx, h, s, bool(a.get("force"))))


@cmdlet("Restart-Service", {"Name": "list", "Force": "sw", "PassThru": "sw", "ComputerName": "str"}, ["Name"], pipeline="Name", mutating=True)
def _restart_service(ctx, a):
    def go(h, s):
        stop_service(ctx, h, s, True)
        start_service(ctx, h, s)
    return _each_service(ctx, a, "Restart-Service", go)


@cmdlet("Set-Service", {"Name": "str", "StartupType": "str", "Status": "str", "ComputerName": "str", "PassThru": "sw",
                        "DisplayName": "str", "Description": "str"}, ["Name"], mandatory=["Name"], mutating=True)
def _set_service(ctx, a):
    host = _host(ctx, a.get("computername"))
    s = m.find_service(ctx.world, host, a["name"])
    if not s:
        raise PSError(f"Cannot find any service with service name '{a['name']}'.", "Set-Service", "ObjectNotFound",
                      "NoServiceFoundForGivenName,Microsoft.PowerShell.Commands.SetServiceCommand")
    if a.get("startuptype"):
        key = a["startuptype"].lower()
        if key not in STARTUP:
            raise PSError(f"Cannot validate argument on parameter 'StartupType'. The argument \"{a['startuptype']}\" does not belong to the set "
                          "\"Automatic,Manual,Disabled\" specified by the ValidateSet attribute. Supply an argument that is in the set and then try the command again.",
                          "Set-Service", "InvalidData")
        s["startup"] = STARTUP[key]
        _log_scm(ctx, host, 7040, "Information", f"The start type of the {s['display']} service was changed to {a['startuptype']}.")
    if a.get("status"):
        st = a["status"].lower()
        if st == "running":
            start_service(ctx, host, s)
        elif st == "stopped":
            stop_service(ctx, host, s, False)
        else:
            raise PSError("Set-Service supports -Status Running or Stopped here.", "Set-Service", "InvalidData")
    return [_svc_obj(ctx.world, host, s)] if a.get("passthru") else []


@external("sc.exe", "sc.exe")
def _sc(ctx: Ctx, args: list[str]) -> str:
    if not args:
        return "DESCRIPTION:\n        SC is a command line program used for communicating with the\n        Service Control Manager and services."
    verb = args[0].lower()
    if len(args) < 2:
        return f"[SC] {verb} needs a service name."
    name = args[1]
    s = m.find_service(ctx.world, ctx.host, name)
    if not s:
        return {"qc": "[SC] OpenService FAILED 1060:\n\nThe specified service does not exist as an installed service.\n"}.get(
            verb, "[SC] OpenService FAILED 1060:\n\nThe specified service does not exist as an installed service.\n")
    if verb in ("qc", "query"):
        m.record_evidence(ctx.win, "service_query", host=ctx.host, names=s["name"])
    if verb == "qc":
        start = {"automatic": "2   AUTO_START", "automatic-delayed": "2   AUTO_START  (DELAYED)", "manual": "3   DEMAND_START", "disabled": "4   DISABLED"}[s["startup"]]
        deps = s.get("depends_on", [])
        dep_lines = (f"DEPENDENCIES       : {deps[0]}" + "".join(f"\n                   : {d}" for d in deps[1:])) if deps else "DEPENDENCIES       :"
        return ("[SC] QueryServiceConfig SUCCESS\n\n" + f"SERVICE_NAME: {s['name']}\n        TYPE               : 10  WIN32_OWN_PROCESS\n"
                f"        START_TYPE         : {start}\n        ERROR_CONTROL      : 1   NORMAL\n"
                f"        BINARY_PATH_NAME   : {s.get('binary', 'C:\\Windows\\System32\\svchost.exe')}\n        LOAD_ORDER_GROUP   :\n"
                f"        TAG                : 0\n        DISPLAY_NAME       : {s['display']}\n        {dep_lines}\n"
                f"        SERVICE_START_NAME : {s.get('logon') or 'LocalSystem'}")
    if verb == "query":
        state = "4  RUNNING" if s["status"] == "running" else "1  STOPPED"
        return f"\nSERVICE_NAME: {s['name']}\n        TYPE               : 10  WIN32_OWN_PROCESS\n        STATE              : {state}\n        WIN32_EXIT_CODE    : 0  (0x0)"
    if verb == "config":
        opts: dict[str, str] = {}
        rest = args[2:]
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok.endswith("="):
                if i + 1 < len(rest):
                    opts[tok[:-1].lower()] = rest[i + 1]
                    i += 2
                    continue
            elif "=" in tok:
                k, _, v = tok.partition("=")
                opts[k.lower()] = v
            i += 1
        ctx.mutated = True
        if "start" in opts:
            mp = {"auto": "automatic", "demand": "manual", "disabled": "disabled", "delayed-auto": "automatic-delayed"}
            if opts["start"].lower() not in mp:
                return "[SC] ChangeServiceConfig FAILED 87:\n\nThe parameter is incorrect.\n"
            s["startup"] = mp[opts["start"].lower()]
        if "obj" in opts:
            s["logon"] = opts["obj"]
            if "password" in opts or opts["obj"].endswith("$") or opts["obj"].lower() in ("localsystem",):
                s["stale_password"] = False
        if "depend" in opts:
            s["depends_on"] = [d for d in opts["depend"].split("/") if d]
        return "[SC] ChangeServiceConfig SUCCESS"
    if verb in ("start", "stop"):
        ctx.mutated = True
        try:
            (start_service(ctx, ctx.host, s) if verb == "start" else stop_service(ctx, ctx.host, s, True))
        except PSError:
            logon = "logon failure" if any(e["id"] == 7038 for e in ctx.win["hosts"][ctx.host]["events"].get("System", [])[:2]) else ""
            if s["startup"] == "disabled":
                return "[SC] StartService FAILED 1058:\n\nThe service cannot be started, either because it is disabled or because it has no enabled devices associated with it.\n"
            if logon:
                return "[SC] StartService FAILED 1069:\n\nThe service did not start due to a logon failure.\n"
            return "[SC] StartService FAILED 1068:\n\nThe dependency service or group failed to start.\n"
        return f"\nSERVICE_NAME: {s['name']}\n        TYPE               : 10  WIN32_OWN_PROCESS\n        STATE              : {'2  START_PENDING' if verb == 'start' else '3  STOP_PENDING'}"
    return f"[SC] '{verb}' is not supported in this lab console."


# ── event logs ──────────────────────────────────────────────────────────────────

LEVELS = {"Critical": 1, "Error": 2, "Warning": 3, "Information": 4}


def _events(ctx: Ctx, host: str, log: str) -> list[dict]:
    h = m.host_obj(ctx.win, host)
    return h["events"].get(log, [])


def _event_obj(ev: dict, host: str) -> dict:
    return _obj("EventLogRecord", TimeCreated=PSDate(ev["ts"]), ProviderName=ev["source"], Id=ev["id"], LevelDisplayName=ev["level"],
                Message=ev["msg"], LogName=ev["log"], MachineName=f"{host}.{m.DOMAIN}", RecordId=ev.get("rid", 0), _cols=["TimeCreated", "Id", "LevelDisplayName", "Message"])


VIEWS["EventLogRecord"] = ("table", ["TimeCreated", "Id", "LevelDisplayName", "Message"])


def _cfg(ctx: Ctx, host: str, log: str) -> dict | None:
    return ctx.win["eventlog_cfg"].get(host, {}).get(log)


def log_full(cfg: dict) -> bool:
    return bool(cfg["retention"] and not cfg["autobackup"] and cfg["size"] >= cfg["max"])


@cmdlet("Get-WinEvent", {"LogName": "list", "FilterHashtable": "hash", "MaxEvents": "int", "ComputerName": "str", "ListLog": "list",
                         "ProviderName": "list", "Oldest": "sw"}, ["LogName"])
def _get_winevent(ctx, a):
    host = _host(ctx, a.get("computername"))
    if a.get("listlog"):
        out = []
        for lg in a["listlog"]:
            cfg = _cfg(ctx, host, lg)
            if not cfg:
                if lg in ("Application", "System", "Security"):
                    cfg = {"max": 20 << 20, "retention": False, "autobackup": False, "size": 1 << 20}
                else:
                    raise PSError(f"There is not an event log on the {host} computer that matches \"{lg}\".", "Get-WinEvent", "ObjectNotFound",
                                  "NoMatchingLogsFound,Microsoft.PowerShell.Commands.GetWinEventCommand")
            mode = "AutoBackup" if cfg["autobackup"] else ("Retain" if cfg["retention"] else "Circular")
            count = len(_events(ctx, host, lg))
            out.append(_obj("EventLogConfiguration", LogMode=mode, MaximumSizeInBytes=cfg["max"], RecordCount=count, LogName=lg,
                            FileSize=cfg["size"], IsLogFull=log_full(cfg), IsEnabled=True, LogFilePath=cfg.get("file", ""),
                            _cols=["LogMode", "MaximumSizeInBytes", "RecordCount", "LogName"]))
        m.record_evidence(ctx.win, "eventlog_list", host=host, log=",".join(a["listlog"]))
        return out
    flt = dict(a.get("filterhashtable") or {})
    logs = a.get("logname") or ([flt["LogName"]] if flt.get("LogName") else [])
    prov = a.get("providername") or ([flt["ProviderName"]] if flt.get("ProviderName") else [])
    if not logs and not prov and not flt.get("Path"):
        raise PSError("The parameter is incorrect. (A -FilterHashtable needs LogName, ProviderName or Path.)", "Get-WinEvent", "InvalidArgument",
                      "System.Diagnostics.Eventing.Reader.EventLogException,Microsoft.PowerShell.Commands.GetWinEventCommand")
    ids = flt.get("Id")
    ids = [int(x) for x in (ids if isinstance(ids, list) else str(ids).split(","))] if ids not in (None, "") else None
    level = flt.get("Level")
    start = flt.get("StartTime")
    evs = []
    avail = list(m.host_obj(ctx.win, host)["events"].keys())
    for lg in logs or avail:
        if logs and lg not in avail:
            raise PSError(f"There is not an event log on the {host} computer that matches \"{lg}\".", "Get-WinEvent", "ObjectNotFound",
                          "NoMatchingLogsFound,Microsoft.PowerShell.Commands.GetWinEventCommand")
        evs += _events(ctx, host, lg)
    if ids:
        evs = [e for e in evs if e["id"] in ids]
    if prov:
        evs = [e for e in evs if any(fnmatch.fnmatch(e["source"].lower(), p.lower()) for p in prov)]
    if level:
        evs = [e for e in evs if LEVELS.get(e["level"]) == int(level)]
    evs.sort(key=lambda e: e["ts"], reverse=not a.get("oldest"))
    if a.get("maxevents"):
        evs = evs[: a["maxevents"]]
    m.record_evidence(ctx.win, "event", host=host, log=",".join(logs), ids=",".join(str(i) for i in (ids or [])), count=len(evs))
    if not evs:
        raise PSError("No events were found that match the specified selection criteria.", "Get-WinEvent", "ObjectNotFound",
                      "NoMatchingEventsFound,Microsoft.PowerShell.Commands.GetWinEventCommand")
    return [_event_obj(e, host) for e in evs]


@cmdlet("Get-EventLog", {"LogName": "str", "Newest": "int", "InstanceId": "list", "EntryType": "list", "ComputerName": "str", "List": "sw"},
        ["LogName"])
def _get_eventlog(ctx, a):
    host = _host(ctx, a.get("computername"))
    lg = a.get("logname")
    if a.get("list") or not lg:
        return [_obj("EventLogList", Max_KB=20480, Retain=0, OverflowAction="OverwriteAsNeeded", Entries=len(_events(ctx, host, n)), Log=n)
                for n in ("Application", "Security", "System")]
    if lg not in ("Application", "Security", "System"):
        raise PSError(f"The event log '{lg}' on computer '.' does not exist.", "Get-EventLog", "ObjectNotFound", "System.InvalidOperationException")
    evs = _events(ctx, host, lg)
    if a.get("instanceid"):
        ids = [int(i) for i in a["instanceid"]]
        evs = [e for e in evs if e["id"] in ids]
    if a.get("entrytype"):
        evs = [e for e in evs if e["level"].lower() in [x.lower() for x in a["entrytype"]]]
    evs = sorted(evs, key=lambda e: e["ts"], reverse=True)
    if a.get("newest"):
        evs = evs[: a["newest"]]
    m.record_evidence(ctx.win, "event", host=host, log=lg, ids=",".join(str(e["id"]) for e in evs[:20]), count=len(evs))
    return [_obj("EventLogEntry", Index=e.get("rid", 0), Time=PSDate(e["ts"]), EntryType=e["level"], Source=e["source"], InstanceID=e["id"],
                 Message=e["msg"]) for e in evs]


VIEWS["EventLogEntry"] = ("table", ["Index", "Time", "EntryType", "Source", "InstanceID", "Message"])
VIEWS["EventLogList"] = ("table", ["Max_KB", "Retain", "OverflowAction", "Entries", "Log"])
VIEWS["EventLogConfiguration"] = ("table", ["LogMode", "MaximumSizeInBytes", "RecordCount", "LogName"])


def _apply_log_state(ctx: Ctx, host: str, log: str) -> None:
    """Keep the log file in the file tree and the 'full' flag consistent."""
    cfg = _cfg(ctx, host, log)
    if not cfg:
        return
    fs = m.host_obj(ctx.win, host)["fs"]
    if cfg.get("file") in fs:
        fs[cfg["file"]]["size"] = cfg["size"]
        fs[cfg["file"]]["mtime"] = ctx.win["clock"]


def clear_log(ctx: Ctx, host: str, log: str, backup: str = "") -> None:
    cfg = _cfg(ctx, host, log)
    h = m.host_obj(ctx.win, host)
    if backup:
        export_log(ctx, host, log, backup, overwrite=True)
    elif log == "Security" and not any(e["log"] == "Security" for e in ctx.win.get("log_exports", [])):
        ctx.win.setdefault("unarchived_loss", []).append(f"cleared the Security log on {host} with no archive")
    if cfg:
        cfg["size"] = 69632
        _apply_log_state(ctx, host, log)
    h["events"][log] = []
    ctx.win.setdefault("log_clears", []).append({"host": host, "log": log, "backup": backup, "at": ctx.win["clock"]})
    if log == "Security":
        m.add_event(ctx.win, host, "Security", 1102, "Information", "Microsoft-Windows-Eventlog",
                    "The audit log was cleared.\nSubject:\n\tAccount Name:\tAdministrator\n\tDomain Name:\tCORP")
    else:
        m.add_event(ctx.win, host, "System", 104, "Information", "Microsoft-Windows-Eventlog", f"The {log} log file was cleared.")


def export_log(ctx: Ctx, host: str, log: str, dest: str, overwrite: bool = False) -> None:
    h = m.host_obj(ctx.win, host)
    cfg = _cfg(ctx, host, log) or {"size": 1 << 20}
    letter = dest[:2]
    vol = next((v for v in h.get("volumes", []) if v["letter"].lower() == letter.lower()), None)
    parent = dest.rpartition("\\")[0]
    if not vol or not any(k.lower().startswith(parent.lower() + "\\") or k.lower() == parent.lower() for k in h["fs"]):
        raise PSError("The system cannot find the path specified. (3)", "wevtutil", "NotSpecified")
    if dest.lower() in [k.lower() for k in h["fs"]] and not overwrite:
        raise PSError("Cannot create a file when that file already exists. (183)", "wevtutil", "NotSpecified")
    need = cfg["size"] / 1e9
    if m.volume_free_gb(h, letter) < need:
        raise PSError("There is not enough space on the disk. (112)", "wevtutil", "NotSpecified")
    h["fs"][dest] = {"type": "file", "size": cfg["size"], "mtime": ctx.win["clock"], "export_of": log}
    ctx.win.setdefault("log_exports", []).append({"host": host, "log": log, "dest": dest, "at": ctx.win["clock"], "events": len(h["events"].get(log, []))})


@external("wevtutil", "wevtutil.exe")
def _wevtutil(ctx: Ctx, args: list[str]) -> str:
    if not args:
        return "Windows Events Command Line Utility."
    verb = args[0].lower()
    host = ctx.host
    flags = {}
    pos = []
    for t in args[1:]:
        if t.startswith("/") and ":" in t:
            k, _, v = t[1:].partition(":")
            flags[k.lower()] = v
        else:
            pos.append(t)
    try:
        if verb in ("el", "enum-logs"):
            return "\n".join(sorted(set(m.host_obj(ctx.win, host)["events"].keys())))
        if not pos:
            return f"Invalid argument: the {verb} command needs a log name."
        log = pos[0]
        cfg = _cfg(ctx, host, log)
        if verb in ("gl", "get-log"):
            if not cfg:
                return "Failed to retrieve log configuration. The specified channel could not be found. (15007)"
            return (f"name: {log}\nenabled: true\ntype: Admin\nowningPublisher: \nisolation: {'Custom' if log == 'Security' else log}\n"
                    f"logging:\n  logFileName: {cfg.get('file', '')}\n  retention: {str(cfg['retention']).lower()}\n  autoBackup: {str(cfg['autobackup']).lower()}\n"
                    f"  maxSize: {cfg['max']}\npublishing:\n  fileMax: 1")
        if verb in ("gli", "get-loginfo"):
            if not cfg:
                return "Failed to retrieve log information. The specified channel could not be found. (15007)"
            return (f"creationTime: 2026-01-12T08:15:00.000Z\nlastAccessTime: {m.iso(ctx.win['clock'])}\nlastWriteTime: {m.iso(ctx.win['clock'])}\n"
                    f"fileSize: {cfg['size']}\nattributes: 32\nnumberOfLogRecords: {len(_events(ctx, host, log))}\noldestRecordNumber: 1")
        if verb in ("sl", "set-log"):
            if not cfg:
                return "Failed to set log configuration. The specified channel could not be found. (15007)"
            ctx.mutated = True
            if "rt" in flags:
                cfg["retention"] = flags["rt"].lower() == "true"
                if not cfg["retention"]:
                    cfg["autobackup"] = False
            if "ab" in flags:
                if flags["ab"].lower() == "true" and not cfg["retention"]:
                    return "The parameter is incorrect. (87)\n(AutoBackup requires retention to be true.)"
                cfg["autobackup"] = flags["ab"].lower() == "true"
            if "ms" in flags:
                try:
                    ms = int(flags["ms"])
                except ValueError:
                    return "The parameter is incorrect. (87)"
                if ms < 1048576:
                    return "The parameter is incorrect. (87)"
                cfg["max"] = ms
                if not cfg["retention"] and cfg["size"] > ms:
                    if log == "Security" and cfg["size"] - ms > (1 << 30) and not any(e["log"] == "Security" for e in ctx.win.get("log_exports", [])):
                        ctx.win.setdefault("unarchived_loss", []).append("shrank the Security log with no archive")
                    cfg["size"] = ms
                    _apply_log_state(ctx, host, log)
            return ""
        if verb in ("epl", "export-log"):
            if len(pos) < 2:
                return "Invalid argument: export-log needs a log name and a destination file."
            ctx.mutated = True
            export_log(ctx, host, log, pos[1], overwrite=flags.get("ow", "false").lower() == "true")
            return ""
        if verb in ("cl", "clear-log"):
            if not cfg and log not in m.host_obj(ctx.win, host)["events"]:
                return "Failed to clear log. The specified channel could not be found. (15007)"
            ctx.mutated = True
            clear_log(ctx, host, log, flags.get("bu", ""))
            return ""
        if verb in ("qe", "query-events"):
            evs = _events(ctx, host, log)
            n = int(flags.get("c", "5"))
            return "\n\n".join(f"Event[{i}]:\n  Log Name: {e['log']}\n  Source: {e['source']}\n  Date: {m.iso(e['ts'])}\n  Event ID: {e['id']}\n  Level: {e['level']}\n  Description:\n{e['msg']}"
                               for i, e in enumerate(evs[:n]))
    except PSError as e:
        return e.message
    return f"Invalid argument: '{verb}' is not supported in this lab console."


@cmdlet("Limit-EventLog", {"LogName": "list", "MaximumSize": "any", "OverflowAction": "str", "RetentionDays": "int", "ComputerName": "list"},
        ["LogName"], mandatory=["LogName"], mutating=True)
def _limit_eventlog(ctx, a):
    for lg in a["logname"]:
        cfg = _cfg(ctx, ctx.host, lg)
        if not cfg:
            raise PSError(f"The event log '{lg}' on computer '.' does not exist.", "Limit-EventLog", "ObjectNotFound", "System.InvalidOperationException")
        if a.get("maximumsize") is not None:
            raw = str(a["maximumsize"]).upper()
            mm = re.fullmatch(r"(\d+)\s*(KB|MB|GB)?", raw)
            if not mm:
                raise PSError("Cannot convert value to type System.Int64 for -MaximumSize.", "Limit-EventLog", "InvalidData")
            val = int(mm.group(1)) * {None: 1, "KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30}[mm.group(2)]
            if val < 64 * 1024 or val > 4 * (1 << 30):
                raise PSError("The MaximumSize parameter must be between 64KB and 4GB.", "Limit-EventLog", "InvalidArgument")
            cfg["max"] = val
        if a.get("overflowaction"):
            oa = a["overflowaction"].lower()
            if oa not in ("overwriteasneeded", "overwriteolder", "donotoverwrite"):
                raise PSError("Cannot validate argument on parameter 'OverflowAction'.", "Limit-EventLog", "InvalidData")
            cfg["retention"] = oa == "donotoverwrite"
            if oa != "donotoverwrite":
                cfg["autobackup"] = False
    return []


@cmdlet("Clear-EventLog", {"LogName": "list", "ComputerName": "list"}, ["LogName"], mandatory=["LogName"], mutating=True)
def _clear_eventlog(ctx, a):
    for lg in a["logname"]:
        if lg not in m.host_obj(ctx.win, ctx.host)["events"] and not _cfg(ctx, ctx.host, lg):
            raise PSError(f"The event log '{lg}' on computer '.' does not exist.", "Clear-EventLog", "ObjectNotFound", "System.InvalidOperationException")
        clear_log(ctx, ctx.host, lg)
    return []


# ── remoting ────────────────────────────────────────────────────────────────────

@cmdlet("Invoke-Command", {"ComputerName": "list", "ScriptBlock": "any", "Credential": "any", "ArgumentList": "list", "Session": "any"},
        ["ComputerName", "ScriptBlock"], mandatory=["ScriptBlock"])
def _invoke_command(ctx, a):
    sb = a["scriptblock"]
    if not (isinstance(sb, tuple) and sb[0] == "block"):
        raise PSError("Cannot process argument transformation on parameter 'ScriptBlock'. Cannot convert the value to type System.Management.Automation.ScriptBlock.",
                      "Invoke-Command", "InvalidData")
    hosts = a.get("computername") or [ctx.host]
    out: list = []
    for hn in hosts:
        host = _host(ctx, hn)
        if host.lower() != ctx.host.lower():
            from .windows_ps_ops import winrm_check
            winrm_check(ctx, host)
        sub = Ctx(ctx.world, host, vars=ctx.vars)
        res = run_script(sub, sb[1])
        ctx.mutated = ctx.mutated or sub.mutated
        for r in res:
            if isinstance(r, dict) and r.get("_t") != "Text":
                r = dict(r)
                r["PSComputerName"] = host
            out.append(r)
    return out


@cmdlet("Test-NetConnection", {"ComputerName": "str", "Port": "int", "InformationLevel": "str", "CommonTCPPort": "str"}, ["ComputerName"])
def _test_netconnection(ctx, a):
    target = a.get("computername") or "internetbeacon.msedge.net"
    port = a.get("port")
    if a.get("commontcpport", "").upper() == "RDP":
        port = 3389
    hn = m.host_name(ctx.win, target)
    ip = None
    if hn:
        ip = m.host_obj(ctx.win, hn)["ip"]
    elif m.valid_ip(target):
        ip = target
        hn = next((k for k, v in ctx.win["hosts"].items() if v["ip"] == target), None)
    else:
        ans, _ = m.dns_resolve(ctx.win, target if "." in target else f"{target}.{m.DOMAIN}")
        ips = [x["data"] for x in ans if x["type"] == "A"]
        ip = ips[0] if ips else None
        hn = next((k for k, v in ctx.win["hosts"].items() if v["ip"] == ip), None)
    out = []
    if not ip:
        out.append(text(f"WARNING: Name resolution of {target} failed"))
        out.append(_obj("NetConnection", ComputerName=target, RemoteAddress="", PingSucceeded=False, _cols=["ComputerName", "RemoteAddress", "PingSucceeded"]))
        return out
    src_ip = m.host_obj(ctx.win, ctx.host)["ip"]
    if port:
        ok, why = m.tcp_test(ctx.world, ctx.host, hn, port) if hn else (False, "unreachable")
        m.record_evidence(ctx.win, "tcp_test", src=ctx.host, dst=hn or target, port=port, ok=ok)
        if not ok:
            out.append(text(f"WARNING: TCP connect to ({ip} : {port}) failed"))
        out.append(_obj("NetConnection", ComputerName=target, RemoteAddress=ip, RemotePort=port, InterfaceAlias="Ethernet0", SourceAddress=src_ip,
                        TcpTestSucceeded=ok, _cols=["ComputerName", "RemoteAddress", "RemotePort", "InterfaceAlias", "SourceAddress", "TcpTestSucceeded"]))
        if a.get("informationlevel", "").lower() == "quiet":
            return [ok]
        return out
    up = bool(hn and m.host_obj(ctx.win, hn).get("reachable", True))
    return [_obj("NetConnection", ComputerName=target, RemoteAddress=ip, InterfaceAlias="Ethernet0", SourceAddress=src_ip, PingSucceeded=up,
                 PingReplyDetails="1 ms" if up else "", _cols=["ComputerName", "RemoteAddress", "InterfaceAlias", "SourceAddress", "PingSucceeded", "PingReplyDetails (RTT)"])]


@cmdlet("Resolve-DnsName", {"Name": "str", "Type": "str", "Server": "str", "DnsOnly": "sw", "NoHostsFile": "sw", "CacheOnly": "sw"}, ["Name", "Type"],
        mandatory=["Name"])
def _resolve_dnsname(ctx, a):
    win = ctx.win
    name = a["name"]
    fq = name if "." in name else f"{name}.{m.DOMAIN}"
    rtype = (a.get("type") or "A").upper()
    if a.get("server"):
        sv = m.host_name(win, a["server"]) or next((k for k, v in win["hosts"].items() if v["ip"] == a["server"]), None)
        if not sv:
            raise PSError(f"{name} : DNS server {a['server']} did not respond (timeout).", "Resolve-DnsName", "ResourceUnavailable", "DNS_ERROR_RCODE_SERVER_FAILURE,Microsoft.DnsClient.Commands.ResolveDnsName")
        ans, cached = m.dns_query(win, fq, rtype), False
    else:
        ans, cached = m.dns_resolve(win, fq, rtype, use_cache=not a.get("dnsonly") or True)
    m.record_evidence(win, "dns_resolve", name=fq.lower(), cached=cached, ips=",".join(x["data"] for x in ans if x["type"] == "A"))
    if not ans:
        d = win["dns"]
        if "forwarders" in d and m.zone_of(win, fq)[0] is None and fq.lower() in d.get("external", {}):
            raise PSError(f"{name} : DNS server failure" if d.get("recursion", True) else f"{name} : DNS server refused the query (recursion is disabled)", "Resolve-DnsName", "ResourceUnavailable",
                          "DNS_ERROR_RCODE_SERVER_FAILURE,Microsoft.DnsClient.Commands.ResolveDnsName" if d.get("recursion", True) else "DNS_ERROR_RCODE_REFUSED,Microsoft.DnsClient.Commands.ResolveDnsName")
        raise PSError(f"{name} : DNS name does not exist", "Resolve-DnsName", "ResourceUnavailable",
                      "DNS_ERROR_RCODE_NAME_ERROR,Microsoft.DnsClient.Commands.ResolveDnsName")
    return [_obj("DnsRecord", Name=r["name"] if "." in r["name"] else f"{r['name']}.{m.DOMAIN}", Type=r["type"], TTL=r.get("ttl", 3600), Section="Answer",
                 IPAddress=r["data"] if r["type"] == "A" else "", NameHost=r["data"] if r["type"] == "CNAME" else "",
                 _cols=["Name", "Type", "TTL", "Section", "IPAddress" if r["type"] == "A" else "NameHost"]) for r in ans]


VIEWS["DnsRecord"] = ("table", ["Name", "Type", "TTL", "Section", "IPAddress"])


@cmdlet("Clear-DnsClientCache", {}, mutating=True)
def _clear_dnsclientcache(ctx, a):
    ctx.win["dns"]["cache"] = {}
    return []


@cmdlet("Get-DnsClientCache", {"Name": "str"}, ["Name"])
def _get_dnsclientcache(ctx, a):
    out = []
    for k, v in ctx.win["dns"]["cache"].items():
        if v["exp"] > ctx.win["clock"]:
            for ip in v["data"]:
                out.append(_obj("DnsClientCache", Entry=k, Name=k, Type=1, Status="Success", Section="Answer", TimeToLive=int(v["exp"] - ctx.win["clock"]),
                                DataLength=4, Data=ip))
    return out


VIEWS["DnsClientCache"] = ("table", ["Entry", "Name", "Type", "Status", "Section", "TimeToLive", "DataLength", "Data"])


@cmdlet("Get-ComputerInfo", {"Property": "list"}, ["Property"])
def _get_computerinfo(ctx, a):
    w = ctx.world
    return [_obj("ComputerInfo", CsName=ctx.host, OsName=w.get("os", "Windows Server 2022 Datacenter"), CsDomain=m.DOMAIN, CsPartOfDomain=True,
                 WindowsVersion="2009", OsBuildNumber="20348")]


@cmdlet("Get-HotFix", {"Id": "str"}, ["Id"])
def _get_hotfix(ctx, a):
    out = []
    for u in ctx.world.get("updates", []):
        if u["status"] != "installed":
            continue
        if a.get("id") and u["kb"].lower() != a["id"].lower():
            continue
        out.append(_obj("HotFix", Source=ctx.host, Description="Security Update" if u["severity"] == "Critical" else "Update", HotFixID=u["kb"],
                        InstalledBy="NT AUTHORITY\\SYSTEM", InstalledOn=PSDate(ctx.win["clock"] - 30 * m.DAY)))
    if a.get("id") and not out:
        raise PSError(f"Cannot find the requested hotfix on the 'localhost' computer. Verify the input and run the command again.", "Get-HotFix",
                      "ObjectNotFound", "GetHotFixNoEntriesFound,Microsoft.PowerShell.Commands.GetHotFixCommand")
    return out


VIEWS["HotFix"] = ("table", ["Source", "Description", "HotFixID", "InstalledBy", "InstalledOn"])


# ── cmd-style tools ─────────────────────────────────────────────────────────────

@external("hostname", "hostname.exe")
def _hostname(ctx, args):
    return ctx.host


@external("whoami", "whoami.exe")
def _whoami(ctx, args):
    return f"{m.NETBIOS.lower()}\\administrator"


@external("ipconfig", "ipconfig.exe")
def _ipconfig(ctx, args):
    flags = [x.lower() for x in args]
    if "/flushdns" in flags:
        ctx.win["dns"]["cache"] = {}
        ctx.mutated = True
        return "\nWindows IP Configuration\n\nSuccessfully flushed the DNS Resolver Cache."
    if "/displaydns" in flags:
        lines = ["", "Windows IP Configuration", ""]
        for k, v in ctx.win["dns"]["cache"].items():
            if v["exp"] > ctx.win["clock"]:
                for ip in v["data"]:
                    lines += [f"    {k}", "    ----------------------------------------", "    Record Name . . . . . : " + k,
                              "    Record Type . . . . . : 1", f"    Time To Live  . . . . : {int(v['exp'] - ctx.win['clock'])}",
                              "    Data Length . . . . . : 4", "    Section . . . . . . . : Answer", f"    A (Host) Record . . . : {ip}", ""]
        return "\n".join(lines)
    h = m.host_obj(ctx.win, ctx.host)
    return (f"\nWindows IP Configuration\n\nEthernet adapter Ethernet0:\n\n   Connection-specific DNS Suffix  . : {m.DOMAIN}\n"
            f"   IPv4 Address. . . . . . . . . . . : {h['ip']}\n   Subnet Mask . . . . . . . . . . . : 255.255.255.0\n"
            f"   Default Gateway . . . . . . . . . : {h['ip'].rsplit('.', 1)[0]}.1")


@external("nslookup", "nslookup.exe")
def _nslookup(ctx, args):
    if not args:
        return "Interactive nslookup is not available in this lab console. Use: nslookup <name> [server]"
    win = ctx.win
    name = args[0]
    server = args[1] if len(args) > 1 else "DC01"
    svh = m.host_name(win, server) or next((k for k, v in win["hosts"].items() if v["ip"] == server), "DC01")
    fq = name if "." in name else f"{name}.{m.DOMAIN}"
    ans = [r for r in m.dns_query(win, fq, "A") if r["type"] == "A"]
    head = f"Server:  {svh.lower()}.{m.DOMAIN}\nAddress:  {m.host_obj(win, svh)['ip']}\n\n"
    m.record_evidence(win, "nslookup", name=fq.lower(), ips=",".join(r["data"] for r in ans))
    if not ans:
        return head + f"*** {svh.lower()}.{m.DOMAIN} can't find {name}: Non-existent domain"
    body = f"Name:    {fq.lower()}\n" + (f"Address:  {ans[0]['data']}" if len(ans) == 1 else
                                       "Addresses:  " + ans[0]["data"] + "".join(f"\n          {r['data']}" for r in ans[1:]))
    return head + body


@external("ping", "ping.exe")
def _ping(ctx, args):
    if not args:
        return "Usage: ping [-t] [-a] ... target_name"
    target = args[-1]
    win = ctx.win
    hn = m.host_name(win, target)
    ip = m.host_obj(win, hn)["ip"] if hn else (target if m.valid_ip(target) else None)
    if not ip:
        ans, _ = m.dns_resolve(win, target if "." in target else f"{target}.{m.DOMAIN}")
        ips = [x["data"] for x in ans if x["type"] == "A"]
        ip = ips[0] if ips else None
        if not ip:
            return f"Ping request could not find host {target}. Please check the name and try again."
    owner = next((k for k, v in win["hosts"].items() if v["ip"] == ip), None)
    up = bool(owner and m.host_obj(win, owner).get("reachable", True))
    lines = [f"\nPinging {target} [{ip}] with 32 bytes of data:" if not m.valid_ip(target) else f"\nPinging {ip} with 32 bytes of data:"]
    for _ in range(4):
        lines.append(f"Reply from {ip}: bytes=32 time<1ms TTL=128" if up else "Request timed out.")
    sent = 4
    rec = 4 if up else 0
    lines += ["", f"Ping statistics for {ip}:", f"    Packets: Sent = {sent}, Received = {rec}, Lost = {sent - rec} ({100 * (sent - rec) // sent}% loss),"]
    return "\n".join(lines)


@external("net", "net.exe")
def _net(ctx, args):
    if len(args) >= 2 and args[0].lower() == "user":
        u = m.find_user(ctx.world, args[1])
        if not u:
            return "The user name could not be found.\n\nMore help is available by typing NET HELPMSG 2221."
        win = ctx.win
        exp = u.get("account_expires")
        pwexp = "Never" if u.get("password_never_expires") else m.human(float(u["pwd_last_set"]) + win["policy"]["max_age_days"] * m.DAY)
        active = "Locked" if u.get("locked") else ("Yes" if u.get("enabled") else "No")
        groups = "".join(f"*{g}  " for g in u.get("groups", []))
        m.record_evidence(win, "net_user", user=u["name"].lower())
        return (f"User name                    {u['name']}\nFull Name                    {u.get('display', '')}\nComment\nCountry/region code          000 (System Default)\n"
                f"Account active               {active}\nAccount expires              {m.human(exp) if exp else 'Never'}\n\n"
                f"Password last set            {m.human(float(u['pwd_last_set']))}\nPassword expires             {pwexp}\nPassword changeable          {m.human(float(u['pwd_last_set']) + m.DAY)}\n"
                f"Password required            Yes\nUser may change password     Yes\n\nLocal Group Memberships\nGlobal Group memberships     {groups}\n"
                "The command completed successfully.")
    return "The syntax of this command is:\n\nNET USER [username [/DOMAIN]]  (only this form is available in this lab console)"


@external("systeminfo", "systeminfo.exe")
def _systeminfo(ctx, args):
    return (f"Host Name:                 {ctx.host}\nOS Name:                   Microsoft Windows Server 2022 Datacenter\nOS Version:                10.0.20348 N/A Build 20348\n"
            f"Domain:                    {m.DOMAIN}")


@external("icacls", "icacls.exe")
def _icacls(ctx, args):
    if not args:
        return "ICACLS name /save aclfile [/T] [/C] [/L] [/Q]"
    path = args[0]
    acl = ctx.win["acl"].get(path)
    if acl is None:
        return f"{path}: The system cannot find the file specified.\nSuccessfully processed 0 files; Failed processing 1 files"
    if len(args) > 1:
        return "Changing ACLs with icacls is not supported in this lab console (use group membership or the documented cmdlets)."
    flag = {"FullControl": "F", "Modify": "M", "Read": "R", "ReadAndExecute": "RX", "Write": "W"}
    lines = []
    for i, ace in enumerate(acl["aces"]):
        tag = ("(I)" if ace.get("inherited") else "") + ("(DENY)" if ace["type"] == "Deny" else "") + "(OI)(CI)" + f"({flag.get(ace['rights'], 'R')})"
        who = ace["principal"] if "\\" in ace["principal"] or ace["principal"] in ("Everyone", "BUILTIN\\Administrators") else f"{m.NETBIOS}\\{ace['principal']}"
        lines.append(f"{path} {who}:{tag}" if i == 0 else f"{' ' * (len(path) + 1)}{who}:{tag}")
    m.record_evidence(ctx.win, "acl", path=path)
    return "\n".join(lines) + "\n\nSuccessfully processed 1 files; Failed processing 0 files"


@external("gpupdate", "gpupdate.exe")
def _gpupdate(ctx, args):
    comp = m.host_name(ctx.win, ctx.host)
    if comp not in ctx.win["computers"]:
        return "Updating policy...\n\nComputer Policy update has completed successfully.\nUser Policy update has completed successfully."
    m.gpupdate(ctx.world, comp)
    ctx.mutated = True
    m.record_evidence(ctx.win, "gpupdate", host=comp)
    return "Updating policy...\n\nComputer Policy update has completed successfully.\nUser Policy update has completed successfully."


def _gpresult(ctx: Ctx, args: list[str]) -> str:
    win = ctx.win
    comp = m.host_name(win, ctx.host)
    if comp not in win["computers"]:
        return "INFO: gpresult is modelled on member computers (clients and servers). Run it on the affected computer, e.g. through Invoke-Command."
    flags = [a.lower() for a in args]
    c = win["computers"][comp]
    snap = c.get("applied") or {"applied": [], "denied": [], "settings": {}}
    lines = ["", "Microsoft (R) Windows (R) Operating System Group Policy Result tool v2.0", "© Microsoft Corporation. All rights reserved.", "",
             f"Created on {m.human(win['clock'])}", "", "", f"RSOP data for {m.NETBIOS}\\Administrator on {comp} : Logging Mode",
             "-" * 61, "", "OS Configuration:            Member Workstation" if m.host_obj(win, comp)["kind"] == "client" else "OS Configuration:            Member Server",
             "OS Version:                  10.0.20348", "Site Name:                   Default-First-Site-Name", "Roaming Profile:             N/A",
             "Connected over a slow link?: No", "", "", "COMPUTER SETTINGS", "------------------", f"    {c['dn']}",
             f"    Last time Group Policy was applied: {m.human(c['applied_at']) if c.get('applied_at') else 'Never'}",
             "    Group Policy was applied from:      DC01.corp.fixitlab.local", "    Domain Name:                        CORP",
             "    Domain Type:                        Windows 2008 or later", "", "    Applied Group Policy Objects", "    -----------------------------"]
    lines += [f"        {g['name']}" for g in reversed(snap["applied"])] or ["        N/A"]
    lines += ["", "    The following GPOs were not applied because they were filtered out", "    -------------------------------------------------------------------"]
    for d in snap["denied"]:
        lines += [f"        {d['name']}", f"            Filtering:  {d['reason']}", ""]
    if not snap["denied"]:
        lines += ["        N/A", ""]
    lines += ["    The computer is a part of the following security groups", "    -------------------------------------------------------",
              "        Domain Computers", "        Everyone", "        Authenticated Users"] + [f"        {g}" for g in c.get("groups", [])]
    if "/v" in flags or "/z" in flags:
        lines += ["", "    Resultant Set Of Policies for Computer", "    ---------------------------------------"]
        for k, v in sorted(snap["settings"].items()):
            lines += [f"        Policy:            {k}", f"        Computer Setting:  {v['value']}", f"        GPO:               {v['gpo']}", ""]
    m.record_evidence(win, "gpresult", host=comp, verbose="/v" in flags or "/z" in flags)
    return "\n".join(lines)


external("gpresult", "gpresult.exe")(_gpresult)


@external("sfc", "sfc.exe")
def _sfc(ctx, args):
    if not args or args[0].lower() != "/scannow":
        return "Microsoft (R) Windows (R) Resource Checker Version 6.0\n\nUsage: sfc /scannow"
    d = ctx.win["dism"]
    ctx.mutated = True
    head = "\nBeginning system scan.  This process will take some time.\n\nBeginning verification phase of system scan.\nVerification 100% complete.\n\n"
    d["sfc_ran"] = True
    if d.get("store_corrupt"):
        d["sfc_unable"] = True
        return head + "Windows Resource Protection found corrupt files but was unable to fix some of them.\nFor online repairs, details are included in the CBS log file."
    if d.get("sfc_dirty"):
        d["sfc_dirty"] = False
        d["sfc_fixed"] = True
        return head + "Windows Resource Protection found corrupt files and successfully repaired them."
    return head + "Windows Resource Protection did not find any integrity violations."


@external("dism", "dism.exe")
def _dism(ctx, args):
    flags = [a.lower() for a in args]
    d = ctx.win["dism"]
    ctx.mutated = True
    hdr = "\nDeployment Image Servicing and Management tool\nVersion: 10.0.20348.1\n\nImage Version: 10.0.20348.2113\n\n"
    bar = "[==========================100.0%==========================] "
    if "/online" not in flags or "/cleanup-image" not in flags:
        return hdr + "Error: 87\n\nThe cleanup-image option is unknown or this lab console only supports: dism /online /cleanup-image /checkhealth|/scanhealth|/restorehealth"
    if "/checkhealth" in flags:
        d["checked"] = True
        return hdr + ("The component store is repairable." if d.get("store_corrupt") else "No component store corruption detected.") + "\nThe operation completed successfully."
    if "/scanhealth" in flags:
        d["scanned"] = True
        return hdr + bar + "\n" + ("The component store is repairable." if d.get("store_corrupt") else "No component store corruption detected.") + "\nThe operation completed successfully."
    if "/restorehealth" in flags:
        if d.get("source_unreachable"):
            return hdr + bar + "\nError: 0x800f081f\n\nThe source files could not be found.\nUse the \"Source\" option to specify the location of the files that are required to restore the feature."
        d["restored"] = True
        d["store_corrupt"] = False
        return hdr + bar + "\nThe restore operation completed successfully.\nThe operation completed successfully."
    return hdr + "Error: 87\n\nThis lab console supports /checkhealth, /scanhealth and /restorehealth."
