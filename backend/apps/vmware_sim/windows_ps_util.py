"""General-purpose cmdlets for the graded Windows console: ForEach-Object, Group-Object, Get-Member, Export-Csv, file writing, Select-String...

They give an administrator the everyday scripting glue (loops over objects, saving a report, searching a log) on top of the model
cmdlets. File content is stored in the host's modelled file tree, so a file the learner writes can be read back, listed and graded.
"""

from __future__ import annotations

import fnmatch
import json
import re

from . import windows_model as m
from .windows_ps import CMDLETS, PSDate, PSError, VIEWS, Ctx, _prop, cmdlet, text
from .windows_ps_cmds import PSSize, _abs, _fs, _obj
from .windows_ps_script import _P, as_list, eval_expr, eval_pipeline_or_expr, run_statements, to_str, truthy, unwrap


def _items(a: dict) -> list:
    return a.get("_pipe") or []


def _block(a: dict, key: str):
    v = a.get(key)
    if isinstance(v, tuple) and v[0] == "block":
        return v[1]
    if isinstance(v, str) and v.strip().startswith("{") and v.strip().endswith("}"):
        return v.strip()[1:-1]
    return None


def run_block(ctx: Ctx, body: str, item) -> list:
    saved = ctx.vars.get("_")
    ctx.vars["_"] = unwrap(item)
    try:
        return run_statements(ctx, body)
    finally:
        if saved is None:
            ctx.vars.pop("_", None)
        else:
            ctx.vars["_"] = saved


def block_value(ctx: Ctx, body: str, item):
    res = unwrap(run_block(ctx, body, item))
    return res[0] if len(res) == 1 else (res if res else None)


# ── pipeline ────────────────────────────────────────────────────────────────────

@cmdlet("ForEach-Object", {"Process": "any", "MemberName": "str", "Begin": "any", "End": "any", "ArgumentList": "list"}, ["Process"], pipeline="InputObject")
def _foreach(ctx, a):
    objs = list(_items(a))
    out: list = []
    begin, end = _block(a, "begin"), _block(a, "end")
    if begin:
        out += run_statements(ctx, begin)
    body = _block(a, "process")
    if body is not None:
        for o in objs:
            out += run_block(ctx, body, o)
    elif a.get("membername") or isinstance(a.get("process"), str):
        name = a.get("membername") or a.get("process")
        for o in objs:
            v = _prop(unwrap(o), name) if isinstance(unwrap(o), dict) else None
            if v is not None:
                out += v if isinstance(v, list) else [v]
    else:
        raise PSError("ForEach-Object needs a script block, for example: ForEach-Object { $_.Name }.", "ForEach-Object", "InvalidArgument")
    if end:
        out += run_statements(ctx, end)
    return out


CMDLETS["%"] = CMDLETS["foreach-object"]
CMDLETS["foreach"] = CMDLETS["foreach-object"]


def _where_new(ctx, a):
    objs = list(_items(a))
    fs = a.get("filterscript")
    body = _block(a, "filterscript")
    if body is not None:
        return [o for o in objs if truthy(block_value(ctx, body, o))]
    return None


@cmdlet("Group-Object", {"Property": "list", "NoElement": "sw", "AsHashTable": "sw"}, ["Property"], pipeline="InputObject")
def _group(ctx, a):
    objs = list(_items(a))
    props = a.get("property") or []
    groups: dict[str, list] = {}
    for o in objs:
        key = ", ".join(to_str(_prop(unwrap(o), p)) if isinstance(unwrap(o), dict) else to_str(o) for p in props) if props else to_str(o)
        groups.setdefault(key, []).append(o)
    out = [_obj("GroupInfo", Count=len(v), Name=k, Group=v) for k, v in groups.items()]
    for o in out:
        o["_cols"] = ["Count", "Name"] if a.get("noelement") else ["Count", "Name", "Group"]
    return out


VIEWS["GroupInfo"] = ("table", ["Count", "Name", "Group"])


@cmdlet("Get-Member", {"MemberType": "str", "Name": "list"}, ["Name"], pipeline="InputObject")
def _get_member(ctx, a):
    objs = [o for o in _items(a) if isinstance(o, dict)]
    if not objs:
        raise PSError("You must specify an object for the Get-Member cmdlet.", "Get-Member", "CloseError", "NoObjectInGetMember")
    o = objs[0]
    t = o.get("_t") or "System.Management.Automation.PSCustomObject"
    rows = []
    for k, v in o.items():
        if k.startswith("_"):
            continue
        typ = "bool" if isinstance(v, bool) else "int" if isinstance(v, int) else "double" if isinstance(v, float) else "string" if isinstance(v, str) else "Object[]" if isinstance(v, list) else "Object"
        rows.append(_obj("MemberInfo", Name=k, MemberType="NoteProperty", Definition=f"{typ} {k}={to_str(v)[:40]}", TypeName=t))
    return [text(f"\n   TypeName: {t}\n")] + rows


VIEWS["MemberInfo"] = ("table", ["Name", "MemberType", "Definition"])


@cmdlet("ConvertTo-Json", {"Depth": "int", "Compress": "sw", "InputObject": "any"}, ["InputObject"], pipeline="InputObject")
def _to_json(ctx, a):
    objs = [unwrap(o) for o in _items(a)] or as_list(a.get("inputobject"))

    def clean(v):
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items() if not k.startswith("_")}
        if isinstance(v, list):
            return [clean(x) for x in v]
        if isinstance(v, (PSDate, PSSize)):
            return str(v)
        return v
    data = clean(objs[0] if len(objs) == 1 else objs)
    return [text(json.dumps(data, indent=None if a.get("compress") else 2))]


def _csv_cols(objs: list[dict]) -> list[str]:
    if not objs:
        return []
    o = objs[0]
    return o.get("_cols") or [k for k in o if not k.startswith("_")]


def _csv_text(objs: list[dict], header: bool = True) -> str:
    cols = _csv_cols(objs)

    def q(v):
        s = to_str(v)
        return '"' + s.replace('"', '""') + '"'
    lines = []
    if header:
        lines.append(",".join(q(c) for c in cols))
    for o in objs:
        lines.append(",".join(q(_prop(o, c)) for c in cols))
    return "\n".join(lines)


@cmdlet("ConvertTo-Csv", {"NoTypeInformation": "sw", "Delimiter": "str"}, pipeline="InputObject")
def _to_csv(ctx, a):
    objs = [o for o in _items(a) if isinstance(o, dict)]
    return [text(_csv_text(objs))]


def _write_file(ctx: Ctx, path: str, content: str, append: bool = False) -> None:
    fs = _fs(ctx)
    p = _abs(ctx, path)
    parent = p.rpartition("\\")[0]
    if parent and not re.fullmatch(r"[A-Za-z]:", parent) and not any(k.lower() == parent.lower() or k.lower().startswith(parent.lower() + "\\") for k in fs):
        raise PSError(f"Could not find a part of the path '{p}'.", "Out-File", "OpenError", "FileOpenFailure")
    key = next((k for k in fs if k.lower() == p.lower()), p)
    was_signed = fs.get(key, {}).get("signed")
    old = fs.get(key, {}).get("content", "") if append else ""
    if old and not old.endswith("\n"):
        old += "\n"
    body = old + content + ("" if content.endswith("\n") else "\n")
    prev = fs.get(key, {})
    fs[key] = {"type": "file", "size": len(body.encode()), "mtime": ctx.win["clock"], "content": body}
    for k_ in ("effects", "zone", "tag"):
        if k_ in prev:
            fs[key][k_] = prev[k_]
    if was_signed:
        fs[key].update(signed=True, signed_valid=False, signer=prev.get("signer"))
    vol = p[:2].upper()
    ctx.mutated = True
    ctx.win.setdefault("written", []).append({"path": p, "at": ctx.win["clock"]})
    h = m.host_obj(ctx.win, ctx.host)
    for v in h.get("volumes", []):
        if v["letter"].upper() == vol and m.volume_free_gb(h, vol) <= 0:
            del fs[key]
            raise PSError(f"There is not enough space on the disk. Could not write '{p}'.", "Out-File", "WriteError", "FileOpenFailure")


def _render(objs: list) -> str:
    from .windows_ps import format_default
    return format_default(objs)


@cmdlet("Export-Csv", {"Path": "str", "NoTypeInformation": "sw", "Append": "sw", "Delimiter": "str", "Force": "sw"}, ["Path"], mandatory=["Path"],
        pipeline="InputObject", mutating=True)
def _export_csv(ctx, a):
    objs = [o for o in _items(a) if isinstance(o, dict)]
    _write_file(ctx, a["path"], _csv_text(objs, not a.get("append")), bool(a.get("append")))
    return []


@cmdlet("Import-Csv", {"Path": "str", "Delimiter": "str"}, ["Path"], mandatory=["Path"])
def _import_csv(ctx, a):
    p = _abs(ctx, a["path"])
    f = next((v for k, v in _fs(ctx).items() if k.lower() == p.lower()), None)
    if f is None or "content" not in f:
        raise PSError(f"Cannot find path '{p}' because it does not exist.", "Import-Csv", "ObjectNotFound", "PathNotFound")
    import csv
    import io
    rows = list(csv.DictReader(io.StringIO(f["content"])))
    return [dict({"_t": "Selected", "_cols": list(r)}, **r) for r in rows]


@cmdlet("Out-File", {"FilePath": "str", "Append": "sw", "Encoding": "str", "Force": "sw", "Width": "int"}, ["FilePath"], mandatory=["FilePath"],
        pipeline="InputObject", mutating=True)
def _out_file(ctx, a):
    _write_file(ctx, a["filepath"], _render(_items(a)), bool(a.get("append")))
    return []


@cmdlet("Add-Content", {"Path": "str", "Value": "list"}, ["Path", "Value"], mandatory=["Path"], pipeline="Value", mutating=True)
def _add_content(ctx, a):
    vals = a.get("value") or [to_str(o) for o in _items(a)]
    _write_file(ctx, a["path"], "\n".join(to_str(v) for v in vals), True)
    return []


@cmdlet("Set-Content", {"Path": "str", "Value": "list", "Encoding": "str", "Force": "sw"}, ["Path", "Value"], mandatory=["Path"], pipeline="Value", mutating=True)
def _set_content(ctx, a):
    vals = a.get("value") or [to_str(o) for o in _items(a)]
    _write_file(ctx, a["path"], "\n".join(to_str(v) for v in vals), False)
    return []


@cmdlet("New-Item", {"Path": "str", "Name": "str", "ItemType": "str", "Value": "str", "Force": "sw"}, ["Path"], mutating=True)
def _new_item(ctx, a):
    fs = _fs(ctx)
    base = a.get("path") or "."
    p = _abs(ctx, base + ("\\" + a["name"] if a.get("name") else ""))
    kind = (a.get("itemtype") or "File").lower()
    if any(k.lower() == p.lower() for k in fs) and not a.get("force"):
        raise PSError(f"An item with the specified name {p} already exists.", "New-Item", "ResourceExists", "NewItemIOError")
    if kind in ("directory", "dir"):
        parts = p.split("\\")
        for i in range(2, len(parts) + 1):
            sub = "\\".join(parts[:i])
            if not any(k.lower() == sub.lower() for k in fs):
                fs[sub] = {"type": "dir", "size": 0, "mtime": ctx.win["clock"]}
        return [_file_item(p, fs[p])]
    parent = p.rpartition("\\")[0]
    if not re.fullmatch(r"[A-Za-z]:", parent) and not any(k.lower() == parent.lower() for k in fs):
        raise PSError(f"Could not find a part of the path '{p}'.", "New-Item", "WriteError", "NewItemIOError")
    body = a.get("value") or ""
    fs[p] = {"type": "file", "size": len(body), "mtime": ctx.win["clock"], "content": body + ("\n" if body else "")}
    return [_file_item(p, fs[p])]


def _file_item(p: str, meta: dict):
    from .windows_ps_cmds import _file_obj
    return _file_obj(p, meta)


def _need_parent(fs: dict, target: str, cmd: str) -> None:
    parent = target.rpartition("\\")[0]
    if parent and not re.fullmatch(r"[A-Za-z]:", parent) and not any(k.lower() == parent.lower() for k in fs):
        raise PSError(f"{cmd} : Could not find a part of the path '{target}'.", cmd, "WriteError", "MoveItemIOError")


@cmdlet("Copy-Item", {"Path": "str", "Destination": "str", "Recurse": "sw", "Force": "sw"}, ["Path", "Destination"], mandatory=["Path", "Destination"], mutating=True)
def _copy_item(ctx, a):
    fs = _fs(ctx)
    src = _abs(ctx, a["path"]).rstrip("\\")
    dst = _abs(ctx, a["destination"]).rstrip("\\")
    keys = [k for k in fs if k.lower() == src.lower() or k.lower().startswith(src.lower() + "\\")]
    if not keys:
        raise PSError(f"Cannot find path '{src}' because it does not exist.", "Copy-Item", "ObjectNotFound", "PathNotFound")
    dst_is_dir = any(k.lower() == dst.lower() and fs[k].get("type") == "dir" for k in fs)
    target = dst + "\\" + src.rpartition("\\")[2] if dst_is_dir else dst
    _need_parent(fs, target, "Copy-Item")
    for k in keys:
        fs[target + k[len(src):]] = dict(fs[k], mtime=ctx.win["clock"])
    return []


@cmdlet("Move-Item", {"Path": "str", "Destination": "str", "Force": "sw"}, ["Path", "Destination"], mandatory=["Path", "Destination"], mutating=True)
def _move_item(ctx, a):
    fs = _fs(ctx)
    src = _abs(ctx, a["path"]).rstrip("\\")
    dst = _abs(ctx, a["destination"]).rstrip("\\")
    keys = [k for k in fs if k.lower() == src.lower() or k.lower().startswith(src.lower() + "\\")]
    if not keys:
        raise PSError(f"Cannot find path '{src}' because it does not exist.", "Move-Item", "ObjectNotFound", "PathNotFound")
    if src.lower().startswith("c:\\windows\\system32\\winevt\\logs\\"):
        raise PSError(f"The process cannot access the file '{src}' because it is being used by another process.", "Move-Item", "WriteError", "MoveItemIOError")
    dst_is_dir = any(k.lower() == dst.lower() and fs[k].get("type") == "dir" for k in fs)
    target = dst + "\\" + src.rpartition("\\")[2] if dst_is_dir else dst
    _need_parent(fs, target, "Move-Item")
    for k in keys:
        fs[target + k[len(src):]] = fs.pop(k)
    return []


@cmdlet("Start-Sleep", {"Seconds": "int", "Milliseconds": "int"}, ["Seconds"])
def _sleep(ctx, a):
    m.advance(ctx.win, (a.get("seconds") or 0) + (a.get("milliseconds") or 0) / 1000.0)
    m.settle(ctx.world)
    return []


@cmdlet("Join-Path", {"Path": "str", "ChildPath": "str"}, ["Path", "ChildPath"], mandatory=["Path", "ChildPath"])
def _join_path(ctx, a):
    return [text(a["path"].rstrip("\\") + "\\" + a["childpath"].lstrip("\\"))]


@cmdlet("Split-Path", {"Path": "str", "Leaf": "sw", "Parent": "sw", "Qualifier": "sw"}, ["Path"], mandatory=["Path"])
def _split_path(ctx, a):
    p = a["path"].rstrip("\\")
    if a.get("leaf"):
        return [text(p.rpartition("\\")[2])]
    if a.get("qualifier"):
        return [text(p[:2])]
    return [text(p.rpartition("\\")[0] or p)]


@cmdlet("Select-String", {"Pattern": "list", "Path": "list", "SimpleMatch": "sw", "CaseSensitive": "sw", "NotMatch": "sw"}, ["Pattern", "Path"],
        mandatory=["Pattern"], pipeline="InputObject")
def _select_string(ctx, a):
    pats = a.get("pattern") or []
    flags = 0 if a.get("casesensitive") else re.I
    sources: list[tuple[str, str]] = []
    for p in a.get("path") or []:
        ap = _abs(ctx, p)
        for k, v in _fs(ctx).items():
            if fnmatch.fnmatch(k.lower(), ap.lower()) and "content" in v:
                sources.append((k, v["content"]))
        if not any(s[0].lower() == ap.lower() or fnmatch.fnmatch(s[0].lower(), ap.lower()) for s in sources):
            raise PSError(f"Cannot find path '{ap}' because it does not exist.", "Select-String", "ObjectNotFound", "PathNotFound")
    for o in _items(a):
        sources.append(("InputStream", to_str(unwrap(o))))
    out = []
    for name, body in sources:
        for n, line in enumerate(body.splitlines(), 1):
            hit = any((p.lower() in line.lower() if a.get("simplematch") else re.search(p, line, flags)) for p in pats)
            if hit != bool(a.get("notmatch")):
                out.append(text(f"{name + ':' + str(n) + ':' if name != 'InputStream' else ''}{line}"))
    return out


@cmdlet("Write-Warning", {"Message": "str"}, ["Message"])
def _write_warning(ctx, a):
    return [text("WARNING: " + a.get("message", ""))]


@cmdlet("Write-Verbose", {"Message": "str"}, ["Message"])
def _write_verbose(ctx, a):
    return []


@cmdlet("Write-Error", {"Message": "str", "ErrorAction": "str"}, ["Message"])
def _write_error(ctx, a):
    raise PSError(a.get("message", ""), "Write-Error", "NotSpecified", "Microsoft.PowerShell.Commands.WriteErrorException")


@cmdlet("Get-Unique", {"AsString": "sw"}, pipeline="InputObject")
def _get_unique(ctx, a):
    seen, out = set(), []
    for o in _items(a):
        k = to_str(o)
        if k not in seen:
            seen.add(k)
            out.append(o)
    return out


@cmdlet("Tee-Object", {"FilePath": "str", "Variable": "str"}, ["FilePath"], pipeline="InputObject", mutating=True)
def _tee(ctx, a):
    objs = _items(a)
    if a.get("filepath"):
        _write_file(ctx, a["filepath"], _render(objs))
    if a.get("variable"):
        ctx.vars[a["variable"].lower()] = unwrap(objs)
    return objs
