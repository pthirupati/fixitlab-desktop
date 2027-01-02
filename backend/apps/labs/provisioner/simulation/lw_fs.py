"""Filesystem, permission, ACL, disk-usage and log-rotation commands for the Linux-lab world (strict grammar)."""
from __future__ import annotations

import fnmatch
import math
import re
import shlex
from typing import Optional

from .lw_core import (
    CmdOut, UsageErr, ap, basename, bulk, bulk_count, children, dirname, exists, fail, file_bytes, group_gid,
    is_dir, is_file, lx, mode_of, mode_string, node, ok, owner_of, parse_mode, parse_opts, tree_bytes, user_groups,
)

EPOCH_NOW = 1793023320  # fixed "now" for ls/stat dates (2026-10-26 14:02 UTC, matching the journal clock); only relative ages matter
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# --------------------------------------------------------------------------- permission engine
def _bits(s: str) -> int:
    return (4 if "r" in s else 0) | (2 if "w" in s else 0) | (1 if "x" in s else 0)


def acl_of(state, path: str) -> Optional[dict]:
    return lx(state).get("acl", {}).get(ap(state, path))


def effective_access(state, user: str, path: str) -> int:
    """rwx bits (4/2/1) `user` has on exactly this inode, POSIX.1e rules (owner, named users, groups, mask, other)."""
    if user == "root":
        return 7
    p = ap(state, path)
    mode = mode_of(state, p)[-3:]
    owner, group = owner_of(state, p)
    acl = acl_of(state, p)
    u_bits, g_bits, o_bits = int(mode[0]), int(mode[1]), int(mode[2])
    uid, gid, gnames = user_groups(state, user)
    if uid is None:
        return o_bits
    if user == owner:
        return u_bits
    mask = _bits(acl["mask"]) if acl and acl.get("mask") else 7
    if acl and user in acl.get("user", {}):
        return _bits(acl["user"][user]) & mask
    matched = False
    granted = 0
    if group in gnames:
        matched = True
        if acl and acl.get("ogroup") is not None:
            granted |= _bits(acl["ogroup"]) & mask
        else:
            granted |= g_bits & (mask if acl else 7)
    if acl:
        for g, perms in acl.get("group", {}).items():
            if g in gnames:
                matched = True
                granted |= _bits(perms) & mask
    return granted if matched else o_bits


def can_traverse(state, user: str, path: str) -> bool:
    p = ap(state, path)
    cur = dirname(p)
    while cur and cur != "/":
        if not effective_access(state, user, cur) & 1:
            return False
        cur = dirname(cur)
    return True


def can(state, user: str, path: str, want: str) -> bool:
    if user == "root":
        return True
    if not can_traverse(state, user, path):
        return False
    have = effective_access(state, user, path)
    return have & _bits(want) == _bits(want)


def denied(cmd: str, what: str, verb: str, path: str) -> CmdOut:
    return fail(f"{cmd}: cannot {verb} '{path}': Permission denied", 1)


def write_gate(state, path: str):
    """Redirection hook: (error text, snapshot) — error when the current user may not write `path`."""
    if not lx(state).get("active"):
        return None, None
    user = state.current_user
    p = ap(state, path)
    n = node(state, p)
    snap = None
    if n and n.get("type") == "file":
        snap = {k: n.get(k) for k in ("mode", "owner", "group")}
        if not can(state, user, p, "w"):
            return f"-bash: {path}: Permission denied", None
    elif user != "root":
        parent = dirname(p)
        if not (can(state, user, parent, "w") and can(state, user, parent, "x")):
            return f"-bash: {path}: Permission denied", None
    if not (n and n.get("type") == "file"):
        full = _fs_full(state, dirname(p))
        if full:
            return f"-bash: {path}: No space left on device", None
    elif _fs_full(state, p) == "blocks" and n is not None and False:
        return f"-bash: {path}: No space left on device", None
    return None, snap


def after_write(state, path: str, snap: Optional[dict]) -> None:
    """After `>`/`>>` created or rewrote a file: keep ownership/mode, apply setgid + default-ACL inheritance."""
    if not lx(state).get("active"):
        return
    p = ap(state, path)
    n = node(state, p)
    if not n or n.get("type") != "file":
        return
    if snap:
        for k, v in snap.items():
            if v is not None:
                n[k] = v
        return
    new_object(state, p, "file", state.current_user)


def new_object(state, p: str, kind: str, user: str) -> None:
    """Set owner/group/mode/ACL/SELinux label of a freshly created inode from its parent and the creator.

    Follows the kernel: with a default ACL on the parent the create mode is masked by the default entries instead of
    the umask; a setgid parent passes its group on; the new inode inherits the parent's SELinux type."""
    n = state.vfs.get(p)
    if not isinstance(n, dict):
        return
    uid, gid, gnames = user_groups(state, user)
    n["owner"] = user
    n["group"] = gnames[0] if gnames else user
    n["mode"] = "755" if kind == "dir" else "644"
    parent = dirname(p)
    try:
        from .lw_sec import actual_type
        n["selinux_type"] = actual_type(state, parent)
    except Exception:  # noqa: BLE001
        pass
    pm = mode_of(state, parent)
    if len(pm) == 4 and int(pm[0]) & 2:
        n["group"] = owner_of(state, parent)[1]
        if kind == "dir":
            n["mode"] = "2" + n["mode"][-3:]
    pacl = acl_of(state, parent)
    if pacl and pacl.get("default"):
        d = pacl["default"]
        base = d.get("base") or {}
        create = (6, 6, 6) if kind == "file" else (7, 7, 7)
        ub = _bits(base.get("user", "rwx")) & create[0]
        ob = _bits(base.get("other", "---")) & create[2]
        mask_bits = _bits(d.get("mask") or "rwx") & create[1]
        mode = f"{ub}{mask_bits}{ob}"
        n["mode"] = ("2" + mode) if n["mode"].startswith("2") else mode
        acl = {"user": dict(d.get("user", {})), "group": dict(d.get("group", {})), "mask": _fmt_perm(_perm_str(mask_bits)),
               "ogroup": base.get("group", "r-x")}
        if kind == "dir":
            acl["default"] = {"user": dict(d.get("user", {})), "group": dict(d.get("group", {})), "mask": d.get("mask"),
                              "base": dict(base)}
        if acl["user"] or acl["group"]:
            lx(state).setdefault("acl", {})[p] = acl
        else:
            n["mode"] = f"{ub}{_bits(base.get('group', 'r-x')) & create[1]}{ob}"


def _perm_str(v: int) -> str:
    return ("r" if v & 4 else "-") + ("w" if v & 2 else "-") + ("x" if v & 1 else "-")


# --------------------------------------------------------------------------- formatting
def human(kb: float, *, ceil: bool = True) -> str:
    units = ["K", "M", "G", "T", "P"]
    v = float(kb)
    i = 0
    while v >= 1024 and i < len(units) - 1:
        v /= 1024
        i += 1
    if v < 10 and i > 0 or (v < 10 and i == 0 and False):
        val = math.ceil(v * 10) / 10 if ceil else round(v, 1)
        s = f"{val:.1f}"
    else:
        val = math.ceil(v) if ceil else round(v)
        s = str(int(val))
    return s + units[i]


def _date_str(age_days: float) -> str:
    sec = EPOCH_NOW - int(age_days * 86400)
    import time
    t = time.gmtime(sec)
    if age_days > 180:
        return f"{MONTHS[t.tm_mon - 1]} {t.tm_mday:>2}  {t.tm_year}"
    return f"{MONTHS[t.tm_mon - 1]} {t.tm_mday:>2} {t.tm_hour:02d}:{t.tm_min:02d}"


def _age(n: Optional[dict]) -> float:
    return float(n.get("mtime_days", 0)) if n else 0.0


def _label_of(state, p: str) -> str:
    from .lw_sec import actual_type
    typ = actual_type(state, p)
    user = "unconfined_u" if p.startswith(("/srv", "/home", "/data", "/opt", "/tmp", "/root", "/mnt")) else "system_u"
    return f"{user}:object_r:{typ}:s0"


# --------------------------------------------------------------------------- ls
_NEEDS_QUOTE = re.compile(r"[ !\"#$&'()*;<=>?\[\\\]^`{|}~\t\n]")


def _ls_name(name: str, tty: bool) -> str:
    """GNU ls quotes names containing spaces or shell metacharacters when writing to a terminal."""
    if not tty or not (_NEEDS_QUOTE.search(name) or name.startswith("-") and False):
        return name
    if "'" in name:
        return '"' + name.replace('"', '\\"') + '"' if '"' not in name else "'" + name.replace("'", "'\\''") + "'"
    return f"'{name}'"


def cmd_ls(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("ls", ["--one" if a == "-1" else a for a in args], "alhdRZ1tSrfiFAn", ["all", "almost-all", "human-readable", "directory", "recursive",
                                                              "context", "reverse", "classify", "color=", "full-time", "one"])
        if o.get("one"):
            o["1"] = True
    except UsageErr as e:
        return fail(e.msg, 2)
    numeric = bool(o.get("n"))                     # -n: the long listing with user and group numbers
    long_f, show_all = bool(o.get("l") or numeric), bool(o.get("a") or o.get("all"))
    almost = bool(o.get("A") or o.get("almost-all"))
    dir_self, ctxf = bool(o.get("d") or o.get("directory")), bool(o.get("Z") or o.get("context"))
    hum = bool(o.get("h") or o.get("human-readable"))
    targets = operands or ["."]
    piped = bool(getattr(shell, "_piped_stage", False)) or getattr(shell, "_stdin", None) is not None
    out_lines: list[str] = []
    code = 0
    multi = len(targets) > 1

    def fmt_row(name: str, p: str) -> str:
        n = node(state, p)
        d = is_dir(state, p)
        mode = mode_of(state, p)
        owner, group = owner_of(state, p)
        if numeric:
            owner, group = _number(state, "/etc/passwd", owner), _number(state, "/etc/group", group)
        acl = bool(acl_of(state, p))
        size = 4096 if d else (file_bytes(n) if n else 0)
        size_s = human(size / 1024, ceil=True) if hum else str(size)
        if hum and size < 1024:
            size_s = str(size)
        perm = mode_string(mode, d, acl=acl)
        n = state.vfs.get(p) or n  # the name itself, not what a link points at
        if n and n.get("type") == "symlink" and long_f:
            perm, size_s, name = "lrwxrwxrwx", str(len(n["target"])), f"{name} -> {n['target']}"
        if ctxf and not long_f:
            return f"{_label_of(state, p)} {name}"
        shown = _ls_name(name, not piped)
        base = f"{perm} {2 if d else 1} {owner:<8} {group:<8} {size_s:>7} {_date_str(_age(n))} {shown}"
        if ctxf:
            base = f"{perm} 1 {owner} {group} {_label_of(state, p)} {size_s:>7} {_date_str(_age(n))} {name}"
        return base

    for t in targets:
        p = ap(state, t)
        if not exists(state, p):
            out_lines.append(f"ls: cannot access '{t}': No such file or directory")
            code = 2
            continue
        if state.current_user != "root" and not can(state, state.current_user, p, "r" if is_dir(state, p) else ""):
            out_lines.append(f"ls: cannot open directory '{t}': Permission denied")
            code = 2
            continue
        if not is_dir(state, p) or dir_self:
            out_lines.append(fmt_row(t if not dir_self else t, p) if (long_f or ctxf) else t)
            continue
        if state.current_user != "root" and not can(state, state.current_user, p, "r"):
            out_lines.append(f"ls: cannot open directory '{t}': Permission denied")
            code = 2
            continue
        names = children(state, p)
        if not (show_all or almost):
            names = [n_ for n_ in names if not n_.startswith(".")]
        extra = bulk_count(state, p)
        if multi:
            out_lines.append(f"{t}:")
        if extra and not piped:
            total = extra + len(names)
            out_lines.append(f"ls: output truncated by the lab terminal after 200 of {total} entries; pipe it "
                             f"(ls | wc -l, ls | head) to work with directories this large")
            names = names[:200]
            extra = 0
        rows_names = ([".", ".."] if show_all and not almost else []) + names
        if long_f:
            total_blocks = 0
            body = []
            for nm in rows_names:
                fp = p if nm == "." else dirname(p) if nm == ".." else ap(state, p.rstrip("/") + "/" + nm)
                body.append(fmt_row(nm, fp))
                total_blocks += 4
            out_lines.append(f"total {total_blocks}")
            out_lines.extend(body)
        elif ctxf:
            out_lines.extend(fmt_row(nm, ap(state, p.rstrip("/") + "/" + nm)) for nm in rows_names)
        else:
            sep = "\n" if (piped or o.get("1")) else "  "
            if sep == "  " and extra == 0:
                out_lines.append("  ".join(_ls_name(x, not piped) for x in rows_names))
            else:
                out_lines.extend(_ls_name(x, not piped) for x in rows_names)
        if extra:
            groups = bulk(state)[p]
            idx = 0
            for g in groups:
                for i in range(g["count"]):
                    out_lines.append(f"{g.get('prefix', 'f')}{idx:06d}")
                    idx += 1
        if multi:
            out_lines.append("")
    return CmdOut("\n".join(out_lines).rstrip("\n"), code)


def _number(state, table: str, name: str) -> str:
    """The id of `name` in /etc/passwd or /etc/group (third field); the name itself when it has no entry."""
    entry = node(state, table) or {}
    for line in str(entry.get("content") or "").splitlines():
        fields = line.split(":")
        if len(fields) > 2 and fields[0] == name:
            return fields[2]
    return "0" if name == "root" else name


# --------------------------------------------------------------------------- stat
def cmd_stat(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("stat", args, "c:Lf", ["format=", "printf=", "file-system", "dereference"])
    except UsageErr as e:
        return fail(e.msg, 1)
    fmt = o.get("c") or o.get("format")
    if not operands:
        return fail("stat: missing operand\nTry 'stat --help' for more information.", 1)
    outs, code = [], 0
    for f in operands:
        p = ap(state, f)
        if not exists(state, p):
            outs.append(f"stat: cannot statx '{f}': No such file or directory")
            code = 1
            continue
        n = node(state, p)
        d = is_dir(state, p)
        mode = mode_of(state, p)
        owner, group = owner_of(state, p)
        uid = state.users[owner].uid if owner in state.users else 0
        gid = group_gid(state, group) if group_gid(state, group) is not None else 0
        size = 4096 if d else (file_bytes(n) if n else 0)
        acl = bool(acl_of(state, p))
        if fmt:
            def sub(m):
                c = m.group(1)
                return {"n": f, "s": str(size), "a": mode[-3:] if len(mode) == 3 else mode.lstrip("0") or "0",
                        "A": mode_string(mode, d, acl=acl, selinux=False), "U": owner, "G": group, "u": str(uid),
                        "g": str(gid), "F": "directory" if d else "regular file", "i": str(100000 + abs(hash(p)) % 90000),
                        "h": "1", "C": _label_of(state, p), "Y": str(EPOCH_NOW - int(_age(n) * 86400)),
                        "y": "2026-10-14 10:00:00.000000000 +0000", "%": "%"}.get(c, "?")
            outs.append(re.sub(r"%([a-zA-Z%])", sub, fmt))
        else:
            sym = mode_string(mode, d, acl=acl, selinux=False)
            octal = mode if len(mode) == 4 else "0" + mode
            outs.append(
                f"  File: {f}\n  Size: {size:<9}      Blocks: {max(8, (size + 4095) // 4096 * 8):<10} IO Block: 4096   "
                f"{'directory' if d else 'regular file'}\nDevice: fd00h/64768d    Inode: {100000 + abs(hash(p)) % 90000:<10} "
                f" Links: {2 if d else 1}\nAccess: ({octal}/{sym})  Uid: ({uid:>5}/{owner:>8})   Gid: ({gid:>5}/{group:>8})\n"
                f"Context: {_label_of(state, p)}\nAccess: 2026-10-14 10:00:00.000000000 +0000\n"
                f"Modify: 2026-10-14 10:00:00.000000000 +0000\nChange: 2026-10-14 10:00:00.000000000 +0000\n Birth: -")
    return CmdOut("\n".join(outs), code)


# --------------------------------------------------------------------------- touch / mkdir / rm / cp / mv / truncate
def _creating(state, p: str, cmd: str, kind: str):
    """Common create checks. Returns error text or None."""
    parent = dirname(p)
    if not is_dir(state, parent):
        return f"{cmd}: cannot {'create directory' if kind == 'dir' else 'touch'} '{p}': No such file or directory"
    if state.current_user != "root":
        if not (can(state, state.current_user, parent, "w") and can(state, state.current_user, parent, "x")):
            return f"{cmd}: cannot {'create directory' if kind == 'dir' else 'touch'} '{p}': Permission denied"
    full = _fs_full(state, parent)
    if full == "inodes":
        return f"{cmd}: cannot {'create directory' if kind == 'dir' else 'touch'} '{p}': No space left on device"
    return None


def _fs_full(state, path: str) -> str:
    """'inodes' / 'blocks' when the filesystem holding `path` cannot take a new file, else ''."""
    mp = mount_of(state, path)
    if mp not in fs_table(state):
        return ""
    size, used, avail, it, iu = fs_usage(state, mp)
    if iu >= it:
        return "inodes"
    if avail <= 0:
        return "blocks"
    return ""


def cmd_touch(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("touch", args, "acmr:d:t:", ["no-create"])
    except UsageErr as e:
        return fail(e.msg, 1)
    if not operands:
        return fail("touch: missing file operand\nTry 'touch --help' for more information.", 1)
    errs = []
    for f in operands:
        p = ap(state, f)
        if exists(state, p):
            n = node(state, p)
            if state.current_user != "root" and not can(state, state.current_user, p, "w"):
                errs.append(f"touch: cannot touch '{f}': Permission denied")
            elif n:
                n["mtime_days"] = 0
            continue
        if o.get("c"):
            continue
        e = _creating(state, p, "touch", "file")
        if e:
            errs.append(e.replace(f"'{p}'", f"'{f}'"))
            continue
        state.write_file(p, "")
        new_object(state, p, "file", state.current_user)
    return CmdOut("\n".join(errs), 1 if errs else 0)


def cmd_mkdir(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("mkdir", args, "pvm:", ["parents", "mode=", "verbose"])
    except UsageErr as e:
        return fail(e.msg, 1)
    if not operands:
        return fail("mkdir: missing operand\nTry 'mkdir --help' for more information.", 1)
    errs = []
    for d in operands:
        p = ap(state, d)
        if exists(state, p):
            if not (o.get("p") or o.get("parents")):
                errs.append(f"mkdir: cannot create directory '{d}': File exists")
            continue
        if o.get("p") or o.get("parents"):
            chain, cur = [], p
            while cur != "/" and not exists(state, cur):
                chain.append(cur)
                cur = dirname(cur)
            for c in reversed(chain):
                e = _creating(state, c, "mkdir", "dir")
                if e:
                    errs.append(e.replace(f"'{c}'", f"'{d}'"))
                    break
                state._mkdir(c)
                new_object(state, c, "dir", state.current_user)
            continue
        e = _creating(state, p, "mkdir", "dir")
        if e:
            errs.append(e.replace(f"'{p}'", f"'{d}'"))
            continue
        state._mkdir(p)
        new_object(state, p, "dir", state.current_user)
        m = o.get("m") or o.get("mode")
        if m:
            nm = parse_mode(m, mode_of(state, p), True)
            if nm:
                state.vfs[p]["mode"] = nm
    return CmdOut("\n".join(errs), 1 if errs else 0)


def _holders(state, p: str) -> list[dict]:
    return [h for h in lx(state).get("open", []) if h["path"] == p]


def remove_node(state, p: str) -> None:
    """Delete `p` (and its subtree).  A file a live process holds open is only unlinked: its blocks stay allocated."""
    prefix = p.rstrip("/") + "/"
    for k in [k for k in state.vfs if k == p or k.startswith(prefix)]:
        n = state.vfs.pop(k)
        held = _holders(state, k)
        if held and isinstance(n, dict) and n.get("type") == "file":
            for h in held:
                lx(state).setdefault("deleted_open", []).append(
                    {"pid": h["pid"], "path": k, "bytes": file_bytes(n), "mount": mount_of(state, k)})
            lx(state)["open"] = [h for h in lx(state).get("open", []) if h["path"] != k]
        state.file_contexts.pop(k, None)
        lx(state).get("acl", {}).pop(k, None)
    for b in [b for b in bulk(state) if b == p or b.startswith(prefix)]:
        bulk(state).pop(b)


def cmd_rm(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("rm", args, "rRfdiv", ["recursive", "force", "dir", "verbose", "no-preserve-root",
                                                         "one-file-system", "interactive"])
    except UsageErr as e:
        return fail(e.msg, 1)
    rec = bool(o.get("r") or o.get("R") or o.get("recursive"))
    force = bool(o.get("f") or o.get("force"))
    if not operands:
        return fail("" if force else "rm: missing operand\nTry 'rm --help' for more information.", 0 if force else 1)
    errs: list[str] = []
    for t in operands:
        if t.endswith("/*") or t.endswith("/.[!.]*") or t == "*":
            parent = ap(state, t.rsplit("/", 1)[0] if "/" in t else ".")
            if bulk_count(state, parent) > 130000:
                return fail("-bash: /usr/bin/rm: Argument list too long", 126)
        p = ap(state, t)
        if p == "/":
            errs.append("rm: it is dangerous to operate recursively on '/'\nrm: use --no-preserve-root to override this failsafe")
            continue
        if not exists(state, p):
            if not force:
                errs.append(f"rm: cannot remove '{t}': No such file or directory")
            continue
        if is_dir(state, p) and not rec and not o.get("d"):
            errs.append(f"rm: cannot remove '{t}': Is a directory")
            continue
        parent = dirname(p)
        if state.current_user != "root" and not (can(state, state.current_user, parent, "w")):
            errs.append(f"rm: cannot remove '{t}': Permission denied")
            continue
        pm = mode_of(state, parent)
        if state.current_user != "root" and len(pm) == 4 and int(pm[0]) & 1:
            if owner_of(state, p)[0] != state.current_user and owner_of(state, parent)[0] != state.current_user:
                errs.append(f"rm: cannot remove '{t}': Operation not permitted")
                continue
        remove_node(state, p)
    return CmdOut("\n".join(errs), 1 if errs else 0)


def cmd_cp(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("cp", args, "rRapfiuvT", ["recursive", "archive", "preserve=", "force", "verbose",
                                                           "no-clobber", "update"])
    except UsageErr as e:
        return fail(e.msg, 1)
    rec = bool(o.get("r") or o.get("R") or o.get("a") or o.get("recursive") or o.get("archive"))
    if len(operands) < 2:
        return fail(f"cp: missing {'destination ' if operands else ''}file operand\nTry 'cp --help' for more information.", 1)
    *srcs, dst = operands
    dp = ap(state, dst)
    errs = []
    for s in srcs:
        sp = ap(state, s)
        if not exists(state, sp):
            errs.append(f"cp: cannot stat '{s}': No such file or directory")
            continue
        if state.current_user != "root" and not can(state, state.current_user, sp, "r"):
            errs.append(f"cp: cannot open '{s}' for reading: Permission denied")
            continue
        if is_dir(state, sp) and not rec:
            errs.append(f"cp: -r not specified; omitting directory '{s}'")
            continue
        target = dp.rstrip("/") + "/" + basename(sp) if is_dir(state, dp) else dp
        e = _creating(state, target, "cp", "file")
        if e:
            errs.append(e.replace("cannot touch", "cannot create regular file").replace(f"'{target}'", f"'{dst}'"))
            continue
        if is_dir(state, sp):
            prefix = sp.rstrip("/") + "/"
            state._mkdir(target)
            new_object(state, target, "dir", state.current_user)
            for k in sorted(state.vfs):
                if k.startswith(prefix):
                    nk = target + "/" + k[len(prefix):]
                    src_n = state.vfs[k]
                    if src_n.get("type") == "dir":
                        state._mkdir(nk)
                    else:
                        state.write_file(nk, src_n.get("content", ""))
                        if src_n.get("reported_bytes"):
                            state.vfs[nk]["reported_bytes"] = src_n["reported_bytes"]
                    new_object(state, nk, "dir" if src_n.get("type") == "dir" else "file", state.current_user)
        else:
            sn = state.vfs[sp]
            state.write_file(target, sn.get("content", ""))
            if sn.get("reported_bytes"):
                state.vfs[target]["reported_bytes"] = sn["reported_bytes"]
            new_object(state, target, "file", state.current_user)
            if o.get("p") or o.get("a") or o.get("archive"):
                for k in ("mode", "owner", "group", "mtime_days"):
                    if sn.get(k) is not None:
                        state.vfs[target][k] = sn[k]
            if sn.get("mode") and not (o.get("p") or o.get("a")):
                state.vfs[target]["mode"] = sn["mode"][-3:]
    return CmdOut("\n".join(errs), 1 if errs else 0)


def cmd_mv(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("mv", args, "fivnT", ["force", "verbose", "no-clobber", "interactive"])
    except UsageErr as e:
        return fail(e.msg, 1)
    if len(operands) < 2:
        return fail(f"mv: missing {'destination ' if operands else ''}file operand\nTry 'mv --help' for more information.", 1)
    *srcs, dst = operands
    dp = ap(state, dst)
    errs = []
    for s in srcs:
        sp = ap(state, s)
        if not exists(state, sp):
            errs.append(f"mv: cannot stat '{s}': No such file or directory")
            continue
        target = dp.rstrip("/") + "/" + basename(sp) if is_dir(state, dp) else dp
        if state.current_user != "root" and not (can(state, state.current_user, dirname(target), "w")
                                                 and can(state, state.current_user, dirname(sp), "w")):
            errs.append(f"mv: cannot move '{s}' to '{dst}': Permission denied")
            continue
        held = _holders(state, sp)
        prefix = sp.rstrip("/") + "/"
        for k in sorted([k for k in state.vfs if k == sp or k.startswith(prefix)]):
            nk = target + k[len(sp):]
            state.vfs[nk] = state.vfs.pop(k)
            for h in lx(state).get("open", []):
                if h["path"] == k:
                    h["path"] = nk  # a held-open file keeps its inode across rename
            if k in lx(state).get("acl", {}):
                lx(state)["acl"][nk] = lx(state)["acl"].pop(k)
        del held
    return CmdOut("\n".join(errs), 1 if errs else 0)


def cmd_truncate(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("truncate", args, "cs:r:", ["no-create", "size=", "reference="])
    except UsageErr as e:
        return fail(e.msg, 1)
    size = o.get("s") or o.get("size")
    if size is None:
        return fail("truncate: you must specify either '--size' or '--reference'\nTry 'truncate --help' for more information.", 1)
    if not operands:
        return fail("truncate: missing file operand\nTry 'truncate --help' for more information.", 1)
    m = re.fullmatch(r"([+\-<>/%]?)(\d+)([KMGT]?)", str(size))
    if not m:
        return fail(f"truncate: Invalid number: '{size}'", 1)
    mult = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(3)]
    want = int(m.group(2)) * mult
    errs = []
    for f in operands:
        p = ap(state, f)
        n = node(state, p)
        if n is None:
            if not o.get("c"):
                state.write_file(p, "")
                new_object(state, p, "file", state.current_user)
                n = node(state, p)
            else:
                continue
        if state.current_user != "root" and not can(state, state.current_user, p, "w"):
            errs.append(f"truncate: cannot open '{f}' for writing: Permission denied")
            continue
        cur = file_bytes(n)
        new = want if not m.group(1) else cur + want if m.group(1) == "+" else max(0, cur - want) if m.group(1) == "-" else want
        n["content"] = "" if new == 0 else n.get("content", "")[:new]
        n["reported_bytes"] = new if new else 0
        if new == 0:
            n.pop("reported_bytes", None)
    return CmdOut("\n".join(errs), 1 if errs else 0)


# --------------------------------------------------------------------------- chmod / chown / chgrp
def _walk(state, p: str, recursive: bool):
    yield p
    if recursive and is_dir(state, p):
        prefix = p.rstrip("/") + "/"
        for k in sorted(state.vfs):
            if k.startswith(prefix):
                yield k


def cmd_chmod(shell, args: list[str]) -> CmdOut:
    state = shell.state
    # a symbolic mode that starts with '-' (chmod -x file, chmod -R -w,o-r dir) is the MODE operand, not an option
    cut = next((i for i, a in enumerate(args) if a.startswith("-") and not a.startswith("--") and not set(a[1:]) <= set("Rcfv")
                and re.fullmatch(r"-[augorwxXst,+=-]+", a)), None)
    try:
        if cut is not None:
            o, operands = parse_opts("chmod", args[:cut], "Rcfv", ["recursive", "changes", "silent", "quiet", "verbose", "reference="])
            operands = operands + list(args[cut:])
        else:
            o, operands = parse_opts("chmod", args, "Rcfv", ["recursive", "changes", "silent", "quiet", "verbose", "reference="])
    except UsageErr as e:
        return fail(e.msg, 1)
    if not operands:
        return fail("chmod: missing operand\nTry 'chmod --help' for more information.", 1)
    if len(operands) == 1:
        return fail(f"chmod: missing operand after '{operands[0]}'\nTry 'chmod --help' for more information.", 1)
    mode_spec, files = operands[0], operands[1:]
    if not files:
        return fail(f"chmod: missing operand after '{mode_spec}'\nTry 'chmod --help' for more information.", 1)
    errs = []
    for f in files:
        p = ap(state, f)
        if not exists(state, p):
            errs.append(f"chmod: cannot access '{f}': No such file or directory")
            continue
        for q in _walk(state, p, bool(o.get("R") or o.get("recursive"))):
            n = node(state, q)
            if n is None:
                n = {"type": "dir", "entries": {}}
                state.vfs[q] = n
            if state.current_user != "root" and owner_of(state, q)[0] != state.current_user:
                errs.append(f"chmod: changing permissions of '{f}': Operation not permitted")
                break
            newm = parse_mode(mode_spec, mode_of(state, q), is_dir(state, q))
            if newm is None:
                return fail(f"chmod: invalid mode: '{mode_spec}'\nTry 'chmod --help' for more information.", 1)
            n["mode"] = newm
    return CmdOut("\n".join(errs), 1 if errs else 0)


def cmd_chown(shell, args: list[str], group_only: bool = False) -> CmdOut:
    state = shell.state
    cmd = "chgrp" if group_only else "chown"
    try:
        o, operands = parse_opts(cmd, args, "Rhfv", ["recursive", "verbose", "dereference", "no-dereference"])
    except UsageErr as e:
        return fail(e.msg, 1)
    if len(operands) < 2:
        return fail(f"{cmd}: missing operand{' after ' + repr(operands[0]) if operands else ''}\n"
                    f"Try '{cmd} --help' for more information.", 1)
    spec, files = operands[0], operands[1:]
    owner = group = None
    if group_only:
        group = spec
    elif ":" in spec or "." in spec and spec.count(".") == 1 and spec.split(".")[0] in state.users:
        owner, _, group = spec.replace(".", ":").partition(":")
        owner, group = owner or None, group or None
    else:
        owner = spec
    if owner is not None and owner not in state.users:
        return fail(f"{cmd}: invalid user: '{spec}'", 1)
    if group is not None and group not in state.groups:
        return fail(f"{cmd}: invalid group: '{spec}'", 1)
    if state.current_user != "root":
        return fail(f"{cmd}: changing ownership of '{files[0]}': Operation not permitted", 1)
    errs = []
    for f in files:
        p = ap(state, f)
        if not exists(state, p):
            errs.append(f"{cmd}: cannot access '{f}': No such file or directory")
            continue
        for q in _walk(state, p, bool(o.get("R") or o.get("recursive"))):
            n = node(state, q)
            if n is None:
                n = {"type": "dir", "entries": {}}
                state.vfs[q] = n
            if owner:
                n["owner"] = owner
            if group:
                n["group"] = group
            m = n.get("mode")
            if m and len(m) == 4 and (owner or group) and n.get("type") == "file":
                n["mode"] = "0" + m[1:] if m[0] in "46" else m  # chown clears setuid/setgid on files
    return CmdOut("\n".join(errs), 1 if errs else 0)


# --------------------------------------------------------------------------- ACLs
def _fmt_perm(s: str) -> str:
    return "".join(c if c in s else "-" for c in "rwx")


def _norm_perm(s: str, existing: str = "") -> Optional[str]:
    if re.fullmatch(r"[0-7]", s):
        v = int(s)
        return ("r" if v & 4 else "-") + ("w" if v & 2 else "-") + ("x" if v & 1 else "-")
    if re.fullmatch(r"[rwxX-]{1,3}", s):
        out = ""
        for i, c in enumerate("rwx"):
            has = c in s or (c == "x" and "X" in s)
            out += c if has else "-"
        return out
    return None


def _norm_perm_x(s: str, allow_x: bool) -> Optional[str]:
    if re.fullmatch(r"[0-7]", s):
        return _perm_str(int(s))
    if re.fullmatch(r"[rwxX-]{1,3}", s):
        out = ""
        for c in "rwx":
            has = c in s or (c == "x" and "X" in s and allow_x)
            out += c if has else "-"
        return out
    return None


def _recalc_mask(state, q: str, acl: dict) -> None:
    og = acl.get("ogroup") if acl.get("ogroup") is not None else _perm_str(int(mode_of(state, q)[-2]))
    acl["ogroup"] = og
    union = _bits(og)
    for v in list(acl["user"].values()) + list(acl["group"].values()):
        union |= _bits(v)
    acl["mask"] = _perm_str(union)


def _sync_mode_with_mask(state, q: str, acl: dict) -> None:
    cur = mode_of(state, q)
    n = state.vfs.setdefault(q, {"type": "dir", "entries": {}})
    n["mode"] = cur[:-2] + str(_bits(acl["mask"])) + cur[-1]


def cmd_setfacl(shell, args: list[str]) -> CmdOut:
    state = shell.state
    usage = "Usage: setfacl [-bkndRLP] { -m|-M|-x|-X ... } file ...\nTry `setfacl --help' for more information."
    try:
        o, operands = parse_opts("setfacl", args, "m:x:bkndRLPM:X:", ["modify=", "remove=", "remove-all", "remove-default",
                                                                    "default", "recursive", "no-mask", "test"])
    except UsageErr as e:
        return fail(e.msg, 2)
    specs = [v for k, v in o["_all"] if k in ("m", "modify")]
    rm_specs = [v for k, v in o["_all"] if k in ("x", "remove")]
    if not (specs or rm_specs or o.get("b") or o.get("remove-all") or o.get("k") or o.get("remove-default")) or not operands:
        return fail(usage, 1)
    default_flag = bool(o.get("d") or o.get("default"))
    recursive = bool(o.get("R") or o.get("recursive"))
    no_mask = bool(o.get("n") or o.get("no-mask"))
    # parse every entry once
    parsed: list[tuple] = []
    for removing, spec_list in ((False, specs), (True, rm_specs)):
        for spec in spec_list:
            for ent in spec.split(","):
                d_flag = default_flag
                e2 = ent
                if e2.startswith(("d:", "default:")):
                    d_flag, e2 = True, e2.split(":", 1)[1]
                parts = e2.split(":")
                kinds = {"u": "user", "user": "user", "g": "group", "group": "group", "m": "mask", "mask": "mask", "o": "other", "other": "other"}
                if parts[0] not in kinds or len(parts) < (2 if removing else 3) and not (len(parts) == 2 and parts[0] in ("m", "mask", "o", "other")):
                    return fail(f"setfacl: Option -{'x' if removing else 'm'} incorrect entry in argument: {ent}"[:200], 1)
                kind = kinds[parts[0]]
                name = parts[1] if len(parts) >= 3 or (removing and len(parts) == 2) else ""
                perm = "" if removing else parts[-1]
                if kind in ("mask", "other") and len(parts) == 2:
                    name, perm = "", parts[1]
                if name and kind == "user" and name not in state.users:
                    return fail(f"setfacl: {name}: Invalid argument near character {e2.find(name) + 1}", 1)
                if name and kind == "group" and name not in state.groups:
                    return fail(f"setfacl: {name}: Invalid argument near character {e2.find(name) + 1}", 1)
                parsed.append((removing, d_flag, kind, name, perm))
    errs = []
    for f in operands:
        p = ap(state, f)
        if not exists(state, p):
            errs.append(f"setfacl: {f}: No such file or directory")
            continue
        for q in _walk(state, p, recursive):
            isdir = is_dir(state, q)
            if (default_flag or any(x[1] for x in parsed)) and not isdir:
                if recursive and q != p:
                    continue
                errs.append(f"setfacl: {q}: Invalid argument")
                continue
            if state.current_user != "root" and owner_of(state, q)[0] != state.current_user:
                errs.append(f"setfacl: {f}: Operation not permitted")
                break
            store = lx(state).setdefault("acl", {})
            acl = store.setdefault(q, {"user": {}, "group": {}, "mask": None, "ogroup": None, "default": None})
            if o.get("b") or o.get("remove-all"):
                acl.update({"user": {}, "group": {}, "mask": None, "ogroup": None, "default": None})
                if q in store and q in store:
                    pass
            if o.get("k") or o.get("remove-default"):
                acl["default"] = None
            allow_x = isdir or any(int(c) & 1 for c in mode_of(state, q)[-3:])
            touched_access = touched_default = False
            explicit_mask_a = explicit_mask_d = False
            for removing, d_flag, kind, name, perm in parsed:
                if d_flag:
                    if acl.get("default") is None:
                        cur = mode_of(state, q)[-3:]
                        g_base = acl["ogroup"] if acl.get("ogroup") is not None else _perm_str(int(cur[1]))
                        acl["default"] = {"user": {}, "group": {}, "mask": None,
                                          "base": {"user": _perm_str(int(cur[0])), "group": g_base, "other": _perm_str(int(cur[2]))}}
                    tgt = acl["default"]
                    touched_default = True
                else:
                    tgt = acl
                    touched_access = True
                np_ = None if removing else _norm_perm_x(perm, allow_x)
                if not removing and np_ is None:
                    return fail(f"setfacl: Option -m incorrect entry in argument: {perm}", 1)
                if kind in ("user", "group") and name:
                    if removing:
                        tgt[kind].pop(name, None)
                    else:
                        tgt[kind][name] = np_
                elif kind == "mask":
                    tgt["mask"] = np_
                    if d_flag:
                        explicit_mask_d = True
                    else:
                        explicit_mask_a = True
                elif not removing:  # base entries (user::, group::, other::)
                    if d_flag:
                        tgt["base"][kind] = np_
                    elif kind == "group" and acl.get("ogroup") is not None or kind == "group" and (acl["user"] or acl["group"]):
                        acl["ogroup"] = np_
                    else:
                        cur = mode_of(state, q)
                        digit = {"user": 0, "group": 1, "other": 2}[kind]
                        m3 = cur[-3:]
                        nm = m3[:digit] + str(_bits(np_)) + m3[digit + 1:]
                        state.vfs.setdefault(q, {"type": "dir", "entries": {}})["mode"] = (cur[0] if len(cur) == 4 else "") + nm
            if touched_access and not no_mask and not explicit_mask_a and (acl["user"] or acl["group"]):
                _recalc_mask(state, q, acl)
            if touched_default and not no_mask and not explicit_mask_d and acl["default"] and (acl["default"]["user"] or acl["default"]["group"]):
                d = acl["default"]
                union = _bits(d["base"].get("group", "r-x"))
                for v in list(d["user"].values()) + list(d["group"].values()):
                    union |= _bits(v)
                d["mask"] = _perm_str(union)
            if acl["user"] or acl["group"]:
                if acl["mask"] is None:
                    _recalc_mask(state, q, acl)
                _sync_mode_with_mask(state, q, acl)
            else:
                if acl.get("ogroup") is not None and q in store:
                    cur = mode_of(state, q)
                    state.vfs[q]["mode"] = cur[:-2] + str(_bits(acl["ogroup"])) + cur[-1]
                acl["mask"], acl["ogroup"] = None, None
            if not (acl["user"] or acl["group"] or acl.get("default")):
                store.pop(q, None)
    return CmdOut("\n".join(errs), 1 if errs else 0)


def cmd_getfacl(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("getfacl", args, "aedRLPcnpt", ["access", "default", "omit-header", "recursive",
                                                                 "absolute-names", "numeric", "tabular"])
    except UsageErr as e:
        return fail(e.msg, 1)
    if not operands:
        return fail("Usage: getfacl [-aceEsRLPtpndvh] file ...\nTry `getfacl --help' for more information.", 1)
    outs, errs = [], []
    for f in operands:
        p = ap(state, f)
        if not exists(state, p):
            errs.append(f"getfacl: {f}: No such file or directory")
            continue
        mode = mode_of(state, p)
        owner, group = owner_of(state, p)
        acl = acl_of(state, p) or {}
        lines = []
        if not (o.get("c") or o.get("omit-header")):
            lines.append(f"# file: {p.lstrip('/') if not o.get('p') else p}")
            lines.append(f"# owner: {owner}")
            lines.append(f"# group: {group}")
            if len(mode) == 4 and int(mode[0]):
                s = int(mode[0])
                lines.append(f"# flags: {'s' if s & 4 else '-'}{'s' if s & 2 else '-'}{'t' if s & 1 else '-'}")
        m = mode[-3:]
        bits = lambda d: _fmt_perm(("r" if int(d) & 4 else "") + ("w" if int(d) & 2 else "") + ("x" if int(d) & 1 else ""))  # noqa: E731
        if not o.get("d") and not o.get("default"):
            lines.append(f"user::{bits(m[0])}")
            og = acl.get("ogroup")
            for u, pm in sorted(acl.get("user", {}).items()):
                eff = _fmt_perm("".join(c for c, b in zip("rwx", (4, 2, 1)) if _bits(pm) & b and _bits(acl.get('mask') or 'rwx') & b))
                lines.append(f"user:{u}:{pm}" + (f"\t\t#effective:{eff}" if eff != pm and acl.get("mask") else ""))
            lines.append(f"group::{og if og is not None else bits(m[1])}")
            for g, pm in sorted(acl.get("group", {}).items()):
                eff = _fmt_perm("".join(c for c, b in zip("rwx", (4, 2, 1)) if _bits(pm) & b and _bits(acl.get('mask') or 'rwx') & b))
                lines.append(f"group:{g}:{pm}" + (f"\t\t#effective:{eff}" if eff != pm and acl.get("mask") else ""))
            if acl.get("user") or acl.get("group"):
                lines.append(f"mask::{acl.get('mask') or bits(m[1])}")
            lines.append(f"other::{bits(m[2])}")
        if acl.get("default") and not o.get("a") and not o.get("access"):
            d = acl["default"]
            base = d.get("base", {})
            lines.append(f"default:user::{base.get('user') or bits(m[0])}")
            for u, pm in sorted(d.get("user", {}).items()):
                lines.append(f"default:user:{u}:{pm}")
            lines.append(f"default:group::{base.get('group') or bits(m[1])}")
            for g, pm in sorted(d.get("group", {}).items()):
                lines.append(f"default:group:{g}:{pm}")
            lines.append(f"default:mask::{d.get('mask') or 'rwx'}")
            lines.append(f"default:other::{base.get('other') or bits(m[2])}")
        outs.append("\n".join(lines) + "\n")
    return CmdOut("\n".join(outs + errs).rstrip("\n") + ("\n" if outs and not errs else ""), 1 if errs else 0)


# --------------------------------------------------------------------------- find
def _size_match(spec: str, nbytes: int) -> bool:
    m = re.fullmatch(r"([+-]?)(\d+)([cwbkMGT]?)", spec)
    if not m:
        raise UsageErr(f"find: invalid argument `{spec}' to `-size'", 1)
    sign, num, unit = m.groups()
    mult = {"c": 1, "w": 2, "b": 512, "k": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4, "": 512}[unit]
    n = int(num)
    blocks = math.ceil(nbytes / mult) if mult else nbytes
    return blocks > n if sign == "+" else blocks < n if sign == "-" else blocks == n


def _num_match(spec: str, val: float, unit_days: bool = True) -> bool:
    m = re.fullmatch(r"([+-]?)(\d+)", spec)
    if not m:
        raise UsageErr(f"find: invalid argument `{spec}' to `-mtime'", 1)
    sign, num = m.groups()
    n = int(num)
    whole = int(val)
    return whole > n if sign == "+" else whole < n if sign == "-" else whole == n


def cmd_find(shell, args: list[str]) -> CmdOut:
    state = shell.state
    i = 0
    paths: list[str] = []
    while i < len(args) and not args[i].startswith(("-", "!", "(")):
        paths.append(args[i])
        i += 1
    if not paths:
        paths = ["."]
    preds: list[tuple[str, str]] = []
    action = "print"
    exec_cmd: list[str] = []
    maxdepth = mindepth = None
    negate = False
    known_tests = {"-name", "-iname", "-type", "-mtime", "-mmin", "-size", "-user", "-group", "-perm", "-path", "-ipath",
                   "-newer", "-empty", "-maxdepth", "-mindepth", "-xdev", "-mount", "-regex", "-atime", "-ctime", "-nouser",
                   "-nogroup", "-readable", "-writable", "-executable", "-links", "-samefile", "-delete", "-print",
                   "-print0", "-ls", "-exec", "-ok", "-prune", "-depth", "-not", "!", "-a", "-and", "-o", "-or"}
    while i < len(args):
        t = args[i]
        if t not in known_tests:
            return fail(f"find: unknown predicate `{t}'", 1)
        if t in ("-o", "-or", "(", ")", "-prune"):
            return fail(f"find: the expression operator '{t}' is not supported by this lab terminal; "
                        f"run separate find commands", 1)
        if t in ("-a", "-and"):
            i += 1
            continue
        if t in ("-not", "!"):
            negate = True
            i += 1
            continue
        if t in ("-delete", "-print", "-print0", "-ls", "-depth", "-xdev", "-mount"):
            if t in ("-delete", "-print", "-print0", "-ls"):
                action = t[1:]
            i += 1
            continue
        if t in ("-exec", "-ok"):
            j = i + 1
            while j < len(args) and args[j] not in (";", "+", "\\;"):
                exec_cmd.append(args[j])
                j += 1
            if j >= len(args):
                return fail("find: missing argument to `-exec'", 1)
            action = "exec+" if args[j] == "+" else "exec"
            i = j + 1
            continue
        if t in ("-empty", "-nouser", "-nogroup", "-readable", "-writable", "-executable"):
            preds.append((("!" if negate else "") + t, ""))
            negate = False
            i += 1
            continue
        if i + 1 >= len(args):
            return fail(f"find: missing argument to `{t}'", 1)
        val = args[i + 1]
        if t == "-maxdepth":
            maxdepth = int(val)
        elif t == "-mindepth":
            mindepth = int(val)
        else:
            preds.append((("!" if negate else "") + t, val))
        negate = False
        i += 2
    results: list[str] = []
    deleted_any = False
    for root in paths:
        rp = ap(state, root)
        if not exists(state, rp):
            results.append(f"find: ‘{root}’: No such file or directory")
            continue
        entries: list[tuple[str, str, int]] = []  # (display, abs, depth)

        def walk(p: str, disp: str, depth: int):
            entries.append((disp, p, depth))
            if is_dir(state, p) and (maxdepth is None or depth < maxdepth):
                for nm in children(state, p):
                    walk(ap(state, p.rstrip("/") + "/" + nm), disp.rstrip("/") + "/" + nm, depth + 1)

        walk(rp, root, 0)
        for disp, p, depth in entries:
            if mindepth is not None and depth < mindepth:
                continue
            if _find_match(state, p, disp, preds):
                results.append((disp, p))  # type: ignore[arg-type]
        # bulk groups under this root (virtual files)
        for bdir, groups in list(bulk(state).items()):
            if not (bdir == rp or bdir.startswith(rp.rstrip("/") + "/")):
                continue
            base_depth = bdir[len(rp):].count("/") + (0 if bdir == rp else 0)
            if maxdepth is not None and base_depth + 1 > maxdepth:
                continue
            for g in groups:
                if _bulk_match(g, preds):
                    if action == "delete":
                        g["count_deleted"] = g["count"]
                        deleted_any = True
                    elif action in ("print", "print0"):
                        results.append(("__BULK__", f"{bdir}|{g['count']}"))  # type: ignore[arg-type]
                    else:
                        results.append(("__BULK__", f"{bdir}|{g['count']}"))  # type: ignore[arg-type]
    errs = [r for r in results if isinstance(r, str)]
    hits = [r for r in results if not isinstance(r, str)]
    if action == "delete":
        for bdir, groups in list(bulk(state).items()):
            bulk(state)[bdir] = [g for g in groups if not g.get("count_deleted")]
        for disp, p in sorted([h for h in hits if h[0] != "__BULK__"], key=lambda h: -len(h[1])):
            if p == ap(state, paths[0]) and False:
                continue
            if exists(state, p):
                if state.current_user != "root" and not can(state, state.current_user, dirname(p), "w"):
                    errs.append(f"find: cannot delete ‘{disp}’: Permission denied")
                    continue
                remove_node(state, p)
        return CmdOut("\n".join(errs), 1 if errs else 0)
    lines: list[str] = []
    cap = 0
    for disp, p in hits:
        if disp == "__BULK__":
            bdir, cnt = p.split("|")
            piped = bool(getattr(shell, "_piped_stage", False))
            n = int(cnt)
            if not piped and n > 200:
                lines.append(f"find: output truncated by the lab terminal ({n} entries under {bdir}); pipe it to wc -l / head")
            else:
                g = next(gg for gg in bulk(state).get(bdir, []) if gg["count"] == n)
                for k in range(n):
                    lines.append(f"{bdir}/{g.get('prefix', 'f')}{k:06d}")
            continue
        lines.append(disp)
    if action in ("exec", "exec+") and exec_cmd:
        outs = []
        if action == "exec+":
            outs.append(shell.run(" ".join(shlex.quote(c) if c != "{}" else "" for c in exec_cmd[:-1] if c != "{}") + " " + " ".join(shlex.quote(h[0]) for h in hits if h[0] != "__BULK__")))
        else:
            for disp, p in hits:
                if disp == "__BULK__":
                    continue
                outs.append(shell.run(" ".join(shlex.quote(disp) if c == "{}" else shlex.quote(c) for c in exec_cmd)))
        return CmdOut("\n".join(o for o in outs if o), 0)
    if action == "print0":
        return CmdOut("\0".join(lines), 0)
    if action == "ls":
        rows = []
        for disp, p in hits:
            if disp == "__BULK__":
                continue
            d = is_dir(state, p)
            owner, group = owner_of(state, p)
            n = node(state, p)
            rows.append(f"{100000 + abs(hash(p)) % 90000:>8} {4 if d else max(1, file_bytes(n) // 1024) if n else 0:>4} "
                        f"{mode_string(mode_of(state, p), d, selinux=False)} 1 {owner} {group} "
                        f"{4096 if d else (file_bytes(n) if n else 0):>8} {_date_str(_age(n))} {disp}")
        return CmdOut("\n".join(rows), 0)
    return CmdOut("\n".join(errs + lines), 1 if errs else 0)


def _bulk_match(g: dict, preds: list[tuple[str, str]]) -> bool:
    for name, val in preds:
        neg = name.startswith("!")
        t = name.lstrip("!")
        if t == "-type":
            r = val == "f"
        elif t == "-mtime":
            r = _num_match(val, g.get("age_days", 0))
        elif t == "-mmin":
            r = _num_match(val, g.get("age_days", 0) * 1440)
        elif t == "-name":
            pat = val
            r = fnmatch.fnmatchcase(f"{g.get('prefix', 'f')}000000", pat) or pat in ("*",) or fnmatch.fnmatchcase(
                g.get("prefix", "f") + "123456", pat)
        elif t == "-iname":
            r = fnmatch.fnmatchcase((g.get("prefix", "f") + "000000").lower(), val.lower())
        elif t == "-size":
            r = _size_match(val, g.get("bytes", 0))
        elif t == "-empty":
            r = g.get("bytes", 0) == 0
        elif t == "-user":
            r = g.get("owner", "root") == val
        else:
            r = True
        if neg:
            r = not r
        if not r:
            return False
    return True


def _find_match(state, p: str, disp: str, preds: list[tuple[str, str]]) -> bool:
    n = node(state, p)
    d = is_dir(state, p)
    for name, val in preds:
        neg = name.startswith("!")
        t = name.lstrip("!")
        if t == "-name":
            r = fnmatch.fnmatchcase(basename(p), val)
        elif t == "-iname":
            r = fnmatch.fnmatchcase(basename(p).lower(), val.lower())
        elif t == "-path":
            r = fnmatch.fnmatchcase(disp, val)
        elif t == "-ipath":
            r = fnmatch.fnmatchcase(disp.lower(), val.lower())
        elif t == "-regex":
            r = bool(re.fullmatch(val, disp))
        elif t == "-type":
            link = (state.vfs.get(p) or {}).get("type") == "symlink"
            r = {"f": not d and not link, "d": d and not link, "l": link}.get(val, False)
        elif t == "-mtime":
            r = _num_match(val, _age(n))
        elif t == "-atime" or t == "-ctime":
            r = _num_match(val, _age(n))
        elif t == "-mmin":
            r = _num_match(val, _age(n) * 1440)
        elif t == "-size":
            r = _size_match(val, 0 if d else file_bytes(n) if n else 0)
        elif t == "-user":
            r = owner_of(state, p)[0] == val
        elif t == "-group":
            r = owner_of(state, p)[1] == val
        elif t == "-perm":
            cur = mode_of(state, p).zfill(4)  # the special bits (setuid 4000, setgid 2000, sticky 1000) are part of -perm
            if val.startswith("-"):
                want = int(val[1:].zfill(4), 8)
                r = int(cur, 8) & want == want
            elif val.startswith("/"):
                want = int(val[1:].zfill(4), 8)
                r = bool(int(cur, 8) & want)
            else:
                r = cur == val.zfill(4)
        elif t == "-empty":
            r = (not children(state, p) and bulk_count(state, p) == 0) if d else (n is not None and file_bytes(n) == 0)
        elif t in ("-executable",):
            r = bool(int(mode_of(state, p)[-3:], 8) & 0o111)
        elif t in ("-readable", "-writable"):
            r = True
        elif t in ("-nouser", "-nogroup"):
            r = False
        elif t == "-newer":
            r = False
        else:
            r = True
        if neg:
            r = not r
        if not r:
            return False
    return True


# --------------------------------------------------------------------------- df / du / mounts
def fs_table(state) -> dict:
    return lx(state).setdefault("fs", {})


def mount_of(state, path: str) -> str:
    p = ap(state, path)
    best = "/"
    for mp in fs_table(state):
        if (p == mp or p.startswith(mp.rstrip("/") + "/")) and len(mp) >= len(best):
            best = mp
    return best


def fs_usage(state, mp: str) -> tuple[int, int, int, int, int]:
    """(size_kb, used_kb, avail_kb, inodes_total, inodes_used) for mount `mp`."""
    fs = fs_table(state)[mp]
    used = fs.get("base_used_kb", 0)
    inodes = fs.get("base_inodes", 0)
    for k, n in state.vfs.items():
        if mount_of(state, k) != mp or not isinstance(n, dict):
            continue
        inodes += int(n.get("inodes", 1))
        if n.get("type") == "file":
            used += max(4, math.ceil(file_bytes(n) / 4096) * 4)
    for d, groups in bulk(state).items():
        if mount_of(state, d) == mp:
            for g in groups:
                inodes += g["count"]
                used += g["count"] * max(4, math.ceil(g["bytes"] / 4096) * 4)
    for h in lx(state).get("deleted_open", []):
        if h.get("mount") == mp:
            used += math.ceil(h["bytes"] / 1024)
    from .lw_mount import shadow_usage
    sh_kb, sh_ino = shadow_usage(state, mp)
    used += sh_kb
    inodes += sh_ino
    size = fs["size_kb"]
    used = min(used, size)
    return size, used, max(0, size - used), fs.get("inodes", 1_000_000), min(inodes, fs.get("inodes", 1_000_000))


def cmd_df(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("df", args, "hHkiTPaxt:l", ["human-readable", "inodes", "print-type", "portability",
                                                             "local", "all", "exclude-type=", "type=", "total", "block-size="])
    except UsageErr as e:
        return fail(e.msg, 1)
    hum = bool(o.get("h") or o.get("human-readable"))
    inode = bool(o.get("i") or o.get("inodes"))
    typ = bool(o.get("T") or o.get("print-type"))
    table = fs_table(state)
    if not table:
        return fail("df: no filesystems are modelled in this lab", 1)
    if operands:
        mps, errs = [], []
        for t in operands:
            if not exists(state, t):
                errs.append(f"df: {t}: No such file or directory")
            else:
                mp = mount_of(state, t)
                if mp not in mps:
                    mps.append(mp)
        if errs and not mps:
            return fail("\n".join(errs), 1)
    else:
        errs = []
        mps = sorted(table, key=lambda m: (m != "/", m))
    rows = []
    if inode:
        header = ["Filesystem", "Inodes", "IUsed", "IFree", "IUse%", "Mounted on"]
        if typ:
            header.insert(1, "Type")
        for mp in mps:
            size, used, avail, it, iu = fs_usage(state, mp)
            pct = f"{math.ceil(iu * 100 / it) if it else 0}%"
            if hum:
                cells = [table[mp]["dev"], human_count(it), human_count(iu), human_count(it - iu), pct, mp]
            else:
                cells = [table[mp]["dev"], str(it), str(iu), str(it - iu), pct, mp]
            if typ:
                cells.insert(1, table[mp]["fstype"])
            rows.append(cells)
    else:
        header = ["Filesystem", "Size" if hum else "1K-blocks", "Used", "Avail" if hum or not o.get("P") else "Available",
                  "Use%", "Mounted on"]
        if o.get("P") and not hum:
            header[3] = "Available"
            header[4] = "Capacity"
        if typ:
            header.insert(1, "Type")
        for mp in mps:
            size, used, avail, it, iu = fs_usage(state, mp)
            pct = f"{math.ceil(used * 100 / size) if size else 0}%"
            cells = [table[mp]["dev"], human(size) if hum else str(size), human(used) if hum else str(used),
                     human(avail, ceil=False) if hum else str(avail), pct, mp]
            if typ:
                cells.insert(1, table[mp]["fstype"])
            rows.append(cells)
    widths = [max(len(header[c]), *(len(r[c]) for r in rows)) if rows else len(header[c]) for c in range(len(header))]
    lines = []
    for r in [header] + rows:
        parts = []
        for c, cell in enumerate(r):
            if c == 0 or (typ and c == 1):
                parts.append(cell.ljust(widths[c]))
            elif c == len(r) - 1:
                parts.append(cell)
            else:
                parts.append(cell.rjust(widths[c]))
        lines.append(" ".join(parts))
    return CmdOut("\n".join(lines + errs), 1 if errs else 0)


def human_count(n: int) -> str:
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        v = n / 1000
        return (f"{math.ceil(v * 10) / 10:.1f}" if v < 10 else str(math.ceil(v))) + "K"
    v = n / 1_000_000
    return (f"{math.ceil(v * 10) / 10:.1f}" if v < 10 else str(math.ceil(v))) + "M"


def cmd_du(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("du", args, "shackxd:B:", ["summarize", "human-readable", "all", "total", "max-depth=",
                                                            "apparent-size", "one-file-system", "block-size="])
    except UsageErr as e:
        return fail(e.msg, 1)
    hum = bool(o.get("h") or o.get("human-readable"))
    summ = bool(o.get("s") or o.get("summarize"))
    allf = bool(o.get("a") or o.get("all"))
    md = o.get("max-depth") if o.get("max-depth") is not None else o.get("d")
    maxd = int(md) if md is not None and str(md).isdigit() else None
    if o.get("B") or o.get("block-size"):
        return fail("du: --block-size is not modelled in this lab terminal; use -h or -k", 1)
    if summ and maxd is not None:
        return fail("du: summarizing conflicts with --max-depth=%s" % maxd, 1)
    targets = operands or ["."]
    out, errs, grand = [], [], 0

    def fmt(nbytes: int) -> str:
        kb = max(4, math.ceil(nbytes / 4096) * 4) if nbytes else 0
        return human(kb) if hum else str(kb)

    def size_of(p: str) -> int:
        n = node(state, p)
        if n and n.get("type") == "file":
            return file_bytes(n)
        return tree_bytes(state, p)

    for t in targets:
        p = ap(state, t)
        if not exists(state, p):
            errs.append(f"du: cannot access '{t}': No such file or directory")
            continue
        if state.current_user != "root" and not can(state, state.current_user, p, "r"):
            errs.append(f"du: cannot read directory '{t}': Permission denied")
            continue
        if not is_dir(state, p):
            out.append(f"{fmt(size_of(p))}\t{t}")
            continue
        lines: list[tuple[str, int]] = []

        def walk(q: str, disp: str, depth: int) -> int:
            total = 4096
            for nm in children(state, q):
                cp = ap(state, q.rstrip("/") + "/" + nm)
                cd = disp.rstrip("/") + "/" + nm
                if is_dir(state, cp):
                    total += walk(cp, cd, depth + 1)
                else:
                    sz = size_of(cp)
                    total += sz
                    if allf and not summ and (maxd is None or depth + 1 <= maxd):
                        lines.append((cd, sz))
            total += sum(g["count"] * g["bytes"] for g in bulk(state).get(q, []))
            if not summ and (maxd is None or depth <= maxd):
                lines.append((disp, total))
            return total

        total = walk(p, t, 0)
        if summ:
            lines = [(t, total)]
        grand += total
        for disp, sz in lines:
            out.append(f"{fmt(sz)}\t{disp}")
    if o.get("c"):
        out.append(f"{fmt(grand)}\ttotal")
    return CmdOut("\n".join(out + errs), 1 if errs else 0)


# --------------------------------------------------------------------------- lsof
def cmd_lsof(shell, args: list[str]) -> CmdOut:
    state = shell.state
    opens = lx(state).get("open", [])
    deleted = lx(state).get("deleted_open", [])
    procs = {p.pid: p for p in state.processes}
    hdr = "COMMAND   PID   USER   FD   TYPE DEVICE   SIZE/OFF NLINK     NODE NAME"

    def row(pid, path, size, nlink, fd="4w", suffix=""):
        pr = procs.get(pid)
        cmd = (pr.command.split()[0].rsplit("/", 1)[-1] if pr else "?")[:9]
        user = pr.user if pr else "root"
        return f"{cmd:<9} {pid:>5} {user:<6} {fd:<4} REG  253,0 {size:>10} {nlink:>5} {100000 + abs(hash(path)) % 90000:>8} {path}{suffix}"

    if args == ["+L1"] or args[:1] == ["+L1"]:
        rows = [row(d["pid"], d["path"], d["bytes"], 0, "5w", " (deleted)") for d in deleted]
        return CmdOut("\n".join([hdr] + rows) if rows else "", 0 if rows else 1)
    if "-p" in args and args.index("-p") + 1 < len(args):
        pid = int(args[args.index("-p") + 1]) if args[args.index("-p") + 1].isdigit() else -1
        rows = []
        for h in opens:
            if h["pid"] == pid:
                n = node(state, h["path"])
                rows.append(row(pid, h["path"], file_bytes(n) if n else 0, 1))
        for d in deleted:
            if d["pid"] == pid:
                rows.append(row(pid, d["path"], d["bytes"], 0, "5w", " (deleted)"))
        return CmdOut("\n".join([hdr] + rows) if rows else "", 0 if rows else 1)
    paths = [a for a in args if not a.startswith("-") and not a.startswith("+")]
    if paths and not any(a.startswith(("-i", "+")) for a in args):
        p = ap(state, paths[0])
        rows = []
        for h in opens:
            if h["path"] == p or (is_dir(state, p) and h["path"].startswith(p.rstrip("/") + "/")):
                n = node(state, h["path"])
                rows.append(row(h["pid"], h["path"], file_bytes(n) if n else 0, 1))
        return CmdOut("\n".join([hdr] + rows) if rows else "", 0 if rows else 1)
    return fail("lsof: this lab terminal models `lsof +L1`, `lsof -p PID` and `lsof FILE`; other forms are not available", 1)


# --------------------------------------------------------------------------- logrotate
LOGROTATE_DIRECTIVES = {
    "daily", "weekly", "monthly", "yearly", "rotate", "size", "maxsize", "minsize", "compress", "nocompress",
    "delaycompress", "nodelaycompress", "missingok", "nomissingok", "notifempty", "ifempty", "copytruncate",
    "nocopytruncate", "create", "nocreate", "dateext", "nodateext", "sharedscripts", "nosharedscripts", "su", "olddir",
    "compresscmd", "uncompresscmd", "compressext", "maxage", "copy", "nocopy", "start", "dateformat", "shred",
    "noshred", "mail", "nomail", "include", "tabooext", "extension", "prerotate", "postrotate", "firstaction",
    "lastaction", "endscript", "nomissingok", "renamecopy", "createolddir", "nocreateolddir",
}


def _parse_logrotate(state, path: str):
    """([{paths, opts, post}], [error lines]) from a logrotate config file."""
    text = state.read_file(path)
    if text is None:
        return None, [f"error: cannot stat {path}: No such file or directory"]
    blocks, errs = [], []
    cur = None
    in_script = None
    lines = text.splitlines()
    for ln_no, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if in_script:
            if line == "endscript":
                in_script = None
            else:
                cur["scripts"][in_script].append(line)
            continue
        if cur is None:
            if line.endswith("{"):
                pats = line[:-1].split()
                cur = {"paths": pats, "opts": {}, "scripts": {"postrotate": [], "prerotate": [], "firstaction": [],
                                                              "lastaction": []}}
                blocks.append(cur)
            elif line == "{":
                errs.append(f"error: {path}:{ln_no} missing end of log pattern")
            else:
                errs.append(f"error: {path}:{ln_no} unexpected text")
            continue
        if line == "}":
            cur = None
            continue
        word = line.split()[0]
        if word in ("postrotate", "prerotate", "firstaction", "lastaction"):
            in_script = word
            continue
        if word not in LOGROTATE_DIRECTIVES:
            errs.append(f"error: {path}:{ln_no} unknown option '{word}' -- ignoring line")
            continue
        parts = line.split()
        cur["opts"][word] = parts[1:] if len(parts) > 1 else True
    if cur is not None:
        errs.append(f"error: {path}:{len(lines)} missing end of log pattern")
    return blocks, errs


def _size_bytes(spec: str) -> int:
    m = re.fullmatch(r"(\d+)([kKmMgG]?)", spec)
    if not m:
        return 0
    return int(m.group(1)) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[m.group(2).lower()]


def _expand_log_patterns(state, pats: list[str]) -> list[str]:
    out = []
    for pat in pats:
        base = dirname(pat)
        for nm in children(state, base):
            full = base.rstrip("/") + "/" + nm
            if fnmatch.fnmatchcase(full, pat) and is_file(state, full):
                out.append(full)
    return sorted(out)


def cmd_logrotate(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("logrotate", args, "dfvs:m:l:", ["debug", "force", "verbose", "state=", "mail=", "log="])
    except UsageErr as e:
        return fail(e.msg, 1)
    if not operands:
        return fail("logrotate 3.18.0 - Copyright (C) 1995-2001 Red Hat, Inc.\n\nUsage: logrotate [-dfv?] [-d|--debug] [-f|--force] "
                    "[-m|--mail=command] [-s|--state=statefile] [-v|--verbose] [-l|--log=logfile] <config_file>+", 1)
    debug = bool(o.get("d") or o.get("debug"))
    force = bool(o.get("f") or o.get("force"))
    verbose = bool(o.get("v") or o.get("verbose") or debug)
    out: list[str] = []
    code = 0
    status = lx(state).setdefault("logrotate_status", {})
    for cfg in operands:
        blocks, errs = _parse_logrotate(state, ap(state, cfg))
        if blocks is None:
            return fail(f"error: failed to read config file {cfg}" if False else errs[0], 1)
        if verbose:
            out.append(f"reading config file {cfg}")
        out.extend(errs)
        if errs:
            code = 1
        for b in blocks:
            logs = _expand_log_patterns(state, b["paths"])
            opts = b["opts"]
            if verbose:
                interval = "daily" if "daily" in opts else "weekly" if "weekly" in opts else "monthly" if "monthly" in opts else ""
                out.append(f"\nrotating pattern: {' '.join(b['paths'])}  "
                           f"{('after 1 days' if interval == 'daily' else interval) if interval else ''}"
                           f"{'' if 'size' not in opts else ' ' + str(opts['size'][0]) + ' bytes'}"
                           f" ({(opts.get('rotate') or ['0'])[0]} rotations)")
                out.append(f"empty log files are {'not ' if 'notifempty' in opts else ''}rotated, old logs are removed")
            if not logs:
                if verbose:
                    out.append(f"{'' if 'missingok' in opts else 'error: '}log {b['paths'][0]} does not exist -- skipping")
                continue
            for lg in logs:
                n = node(state, lg)
                size = file_bytes(n) if n else 0
                _pdir = dirname(lg)
                _pm = mode_of(state, _pdir)
                _pgrp = owner_of(state, _pdir)[1]
                if "su" not in opts and exists(state, _pdir) and ((int(_pm[-1]) & 2) or ((int(_pm[-2]) & 2) and _pgrp != "root")):
                    out.append(f'error: skipping "{lg}" because parent directory has insecure permissions (It\'s world writable or writable by group which is not "root") '
                               f'Set "su" directive in config file to tell logrotate which user/group should be used for rotation.')
                    code = 1
                    continue
                if verbose:
                    out.append(f"considering log {lg}")
                need = force
                reason = "forced from command line" if force else ""
                if not need and ("size" in opts or "maxsize" in opts):
                    lim = _size_bytes(str((opts.get("size") or opts.get("maxsize"))[0]))
                    if size >= lim:
                        need, reason = True, f"log size is {size}, over threshold {lim}"
                    else:
                        reason = f"log does not need rotating (log size is below the 'size' threshold)"
                if not need and any(k in opts for k in ("daily", "weekly", "monthly")) and "size" not in opts:
                    last = status.get(lg)
                    if last is None:
                        status[lg] = 0
                        reason = "log does not need rotating (first run; state recorded)"
                    else:
                        need, reason = True, "log last rotated more than one interval ago"
                if need and "notifempty" in opts and size == 0:
                    need, reason = False, "log is empty, notifempty is set"
                if verbose:
                    out.append(f"  {'log needs rotating' if need else reason or 'log does not need rotating'}"
                               + (f" ({reason})" if need and reason else ""))
                if not need:
                    continue
                if debug:
                    out.append(f"rotating log {lg}, log->rotateCount is {(opts.get('rotate') or ['0'])[0]}")
                    out.append("(not rotating: debug mode)" if False else "")
                    continue
                if verbose:
                    out.append(f"rotating log {lg}, log->rotateCount is {(opts.get('rotate') or ['0'])[0]}")
                keep = int((opts.get("rotate") or ["0"])[0]) if str((opts.get("rotate") or ["0"])[0]).isdigit() else 0
                suffix = "-20261014" if "dateext" in opts else ".1"
                rotated = lg + suffix
                n_orig = state.vfs[lg]
                if "copytruncate" in opts:
                    state.vfs[rotated] = dict(n_orig)
                    n_orig["content"] = ""
                    n_orig.pop("reported_bytes", None)
                else:
                    state.vfs[rotated] = state.vfs.pop(lg)
                    held = _holders(state, lg)
                    for h in held:
                        h["path"] = rotated
                    owner, group = owner_of(state, rotated)
                    cr = opts.get("create")
                    cm = cr[0] if isinstance(cr, list) and cr else n_orig.get("mode", "644")
                    cown = cr[1] if isinstance(cr, list) and len(cr) > 1 else owner
                    cgrp = cr[2] if isinstance(cr, list) and len(cr) > 2 else group
                    if "nocreate" not in opts:
                        state.write_file(lg, "")
                        state.vfs[lg].update({"mode": cm, "owner": cown, "group": cgrp})
                    for s in b["scripts"]["postrotate"]:
                        shell.run(s)
                if "compress" in opts and "delaycompress" not in opts:
                    node_r = state.vfs.pop(rotated)
                    node_r["reported_bytes"] = max(100, file_bytes(node_r) // 12)
                    node_r["content"] = "(gzip data)"
                    state.vfs[rotated + ".gz"] = node_r
                status[lg] = 1
                # prune old rotations beyond `rotate N`
                base = lg
                olds = sorted(k for k in state.vfs if k.startswith(base + "-") or k.startswith(base + "."))
                olds = [k for k in olds if k != lg]
                if keep and len(olds) > keep:
                    for k in olds[:-keep]:
                        remove_node(state, k)
    return CmdOut("\n".join(x for x in out if x != "").strip("\n"), code)
