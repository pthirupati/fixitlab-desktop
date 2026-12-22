"""Shared helpers for the Linux-lab world model (lw_*.py).

The Linux labs (rhel-linux / linux / shell-script technologies) run in the simulated RHEL shell.  The base shell is
deliberately lenient; the modules next to this one add a stricter layer, active only in sessions whose lab sets
`lx(state)["active"]`, that follows the real command grammar (man pages / RHEL 9 docs) and FAILS HONESTLY on what it
does not model: an unknown option prints the tool's own error, an unmodelled subcommand says so.

World state lives in two places so that it survives the engine snapshot (sim_persistence): the virtual filesystem
(`state.vfs`, files and dirs with mode/owner/group/mtime_days) and the JSON-safe dict `lx(state)`.
"""
from __future__ import annotations

import fnmatch
import re
from typing import Iterable, Optional


class CmdOut(str):
    """Command output that also carries an exit status (the shell's handler hook reads `.code`)."""

    code: int = 0

    def __new__(cls, text: str = "", code: int = 0):
        obj = super().__new__(cls, text)
        obj.code = code
        return obj


def ok(text: str = "") -> CmdOut:
    return CmdOut(text, 0)


def fail(text: str, code: int = 1) -> CmdOut:
    return CmdOut(text, code)


class UsageErr(Exception):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.msg = msg
        self.code = code


def lx(state) -> dict:
    d = state.__dict__.get("lx")
    if d is None:
        d = {}
        state.__dict__["lx"] = d
    return d


def active(state) -> bool:
    return bool(state.__dict__.get("lx", {}).get("active"))


def parse_opts(cmd: str, args: list[str], short: str = "", long: Iterable[str] = (), *,
               stop_at_operand: bool = False) -> tuple[dict, list[str]]:
    """getopt-style parsing.  `short` like "abc:d" (colon = takes a value); `long` like ["help", "name="].

    Returns ({flag: value-or-True (repeat flags: list in `_all`)}, operands).  Unknown options raise UsageErr with the
    message GNU tools print.  `--` ends options.  Option clustering (-rf) and attached values (-n5, --name=x) work.
    """
    takes = {c for i, c in enumerate(short) if c != ":" and i + 1 < len(short) and short[i + 1] == ":"}
    known = {c for c in short if c != ":"}
    lng = {}
    for item in long:
        if item.endswith("="):
            lng[item[:-1]] = True
        else:
            lng[item] = False
    out: dict = {"_all": []}
    operands: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            operands.extend(args[i + 1:])
            break
        if a.startswith("--") and len(a) > 2:
            name, eq, val = a[2:].partition("=")
            cand = [n for n in lng if n == name] or [n for n in lng if n.startswith(name)]
            if len(cand) != 1:
                raise UsageErr(f"{cmd}: unrecognized option '--{name}'\nTry '{cmd} --help' for more information.")
            real = cand[0]
            if lng[real]:
                if not eq:
                    if i + 1 >= len(args):
                        raise UsageErr(f"{cmd}: option '--{real}' requires an argument\nTry '{cmd} --help' for more information.")
                    i += 1
                    val = args[i]
                out[real] = val
                out["_all"].append((real, val))
            else:
                out[real] = True
                out["_all"].append((real, True))
        elif a.startswith("-") and len(a) > 1 and not re.fullmatch(r"-\d+", a):
            j = 1
            while j < len(a):
                c = a[j]
                if c not in known:
                    raise UsageErr(f"{cmd}: invalid option -- '{c}'\nTry '{cmd} --help' for more information.")
                if c in takes:
                    val = a[j + 1:]
                    if not val:
                        if i + 1 >= len(args):
                            raise UsageErr(f"{cmd}: option requires an argument -- '{c}'\nTry '{cmd} --help' for more information.")
                        i += 1
                        val = args[i]
                    out[c] = val
                    out["_all"].append((c, val))
                    break
                out[c] = True
                out["_all"].append((c, True))
                j += 1
        else:
            operands.append(a)
            if stop_at_operand:
                operands.extend(args[i + 1:])
                break
        i += 1
    return out, operands


# --------------------------------------------------------------------------- filesystem accessors
def ap(state, path: str) -> str:
    return state.resolve_path(path)


def node(state, path: str) -> Optional[dict]:
    n = state.vfs.get(state.resolve_path(path))
    return n if isinstance(n, dict) else None


def bulk(state) -> dict:
    return lx(state).setdefault("bulk", {})


def exists(state, path: str) -> bool:
    p = state.resolve_path(path)
    return p in state.vfs or is_dir(state, p) or p in bulk(state)


def is_dir(state, path: str) -> bool:
    p = state.resolve_path(path)
    n = state.vfs.get(p)
    if isinstance(n, dict):
        return n.get("type") == "dir"
    if p in bulk(state):
        return True
    prefix = p.rstrip("/") + "/"
    return p == "/" or any(k.startswith(prefix) for k in state.vfs)


def is_file(state, path: str) -> bool:
    n = node(state, path)
    return bool(n and n.get("type") == "file")


def dirname(p: str) -> str:
    return p.rsplit("/", 1)[0] or "/"


def basename(p: str) -> str:
    return p.rstrip("/").rsplit("/", 1)[-1] or "/"


def children(state, path: str) -> list[str]:
    """Names directly under `path` (explicit nodes plus implicit parents), sorted, no bulk files."""
    p = state.resolve_path(path)
    prefix = "/" if p == "/" else p.rstrip("/") + "/"
    names: set[str] = set()
    for k in state.vfs:
        if k != p and k.startswith(prefix):
            names.add(k[len(prefix):].split("/", 1)[0])
    for b in bulk(state):
        if b != p and b.startswith(prefix):
            names.add(b[len(prefix):].split("/", 1)[0])
    return sorted(names)


def bulk_count(state, path: str) -> int:
    return sum(g["count"] for g in bulk(state).get(state.resolve_path(path), []))


def mode_of(state, path: str) -> str:
    n = node(state, path)
    if n and n.get("mode"):
        m = str(n["mode"])
        return m.zfill(3) if len(m) < 4 else m
    return "755" if is_dir(state, path) else "644"


def owner_of(state, path: str) -> tuple[str, str]:
    n = node(state, path)
    if n:
        o = n.get("owner", "root")
        return o, n.get("group", o if o != "root" else "root")
    return "root", "root"


def file_bytes(n: dict) -> int:
    if n.get("reported_bytes"):
        return int(n["reported_bytes"])
    return len(n.get("content", "") or "")


def tree_bytes(state, path: str) -> int:
    p = state.resolve_path(path)
    prefix = p.rstrip("/") + "/"
    total = 0
    for k, n in state.vfs.items():
        if (k == p or k.startswith(prefix)) and isinstance(n, dict) and n.get("type") == "file":
            total += file_bytes(n)
    for d, groups in bulk(state).items():
        if d == p or d.startswith(prefix):
            total += sum(g["count"] * g["bytes"] for g in groups)
    return total


def mode_string(mode: str, is_directory: bool, acl: bool = False, selinux: bool = True) -> str:
    m = mode.zfill(3) if len(mode) < 4 else mode
    special = int(m[0]) if len(m) == 4 else 0
    bits = m[-3:]
    out = ["d" if is_directory else "-"]
    for idx, d in enumerate(bits):
        v = int(d)
        r, w, x = "r" if v & 4 else "-", "w" if v & 2 else "-", "x" if v & 1 else "-"
        if idx == 0 and special & 4:
            x = "s" if x == "x" else "S"
        if idx == 1 and special & 2:
            x = "s" if x == "x" else "S"
        if idx == 2 and special & 1:
            x = "t" if x == "x" else "T"
        out.append(r + w + x)
    return "".join(out) + ("+" if acl else ("." if selinux else ""))


def parse_mode(spec: str, current: str, is_directory: bool = False) -> Optional[str]:
    """Apply a chmod mode spec (octal or symbolic) to `current` (octal string); None when the spec is invalid."""
    cur = current.zfill(3) if len(current) < 4 else current
    cur_special = int(cur[0]) if len(cur) == 4 else 0
    cur_bits = [int(c) for c in cur[-3:]]
    if re.fullmatch(r"[0-7]{1,4}", spec):
        s = spec.zfill(3)
        return s if len(s) == 4 and s[0] != "0" else s[-3:] if len(s) == 3 else s.lstrip("0").zfill(3)
    special = cur_special
    bits = list(cur_bits)
    for clause in spec.split(","):
        m = re.fullmatch(r"([ugoa]*)([-+=])([rwxXst]*|[ugo])", clause)
        if not m:
            return None
        who, op, perms = m.groups()
        who = who or "a"
        targets = {"u": 0, "g": 1, "o": 2}
        idxs = [targets[c] for c in ("ugo" if "a" in who else who)]
        for idx in idxs:
            if perms in ("u", "g", "o"):
                val = bits[{"u": 0, "g": 1, "o": 2}[perms]]
            else:
                val = 0
                for c in perms:
                    if c == "r":
                        val |= 4
                    elif c == "w":
                        val |= 2
                    elif c == "x":
                        val |= 1
                    elif c == "X" and (is_directory or any(b & 1 for b in cur_bits)):
                        val |= 1
            if op == "+":
                bits[idx] |= val
            elif op == "-":
                bits[idx] &= ~val
            else:
                bits[idx] = val
        if "s" in perms:
            if "u" in who or "a" in who:
                special = special | 4 if op != "-" else special & ~4
            if "g" in who or "a" in who:
                special = special | 2 if op != "-" else special & ~2
        if "t" in perms:
            special = special | 1 if op != "-" else special & ~1
    core = "".join(str(b) for b in bits)
    return f"{special}{core}" if special else core


# --------------------------------------------------------------------------- identities
def user_groups(state, user: str) -> tuple[Optional[int], Optional[int], list[str]]:
    """(uid, primary gid, [group names]) with the primary group first; None uid for an unknown user."""
    u = state.users.get(user)
    if not u:
        return None, None, []
    names = []
    for gname, gids in state.groups.items():
        if gids and gids[0] == u.gid:
            names.append(gname)
    primary = names[0] if names else user
    names = [primary] + [g for g, gids in state.groups.items() if g != primary and u.uid in gids[1:]]
    return u.uid, u.gid, names


def group_gid(state, name: str) -> Optional[int]:
    g = state.groups.get(name)
    return g[0] if g else None


# --------------------------------------------------------------------------- globbing helper
def glob_names(pattern: str, names: list[str]) -> list[str]:
    return [n for n in names if fnmatch.fnmatchcase(n, pattern)]


def can_state_read(state, path: str, write: bool = False) -> bool:
    """Permission check used by the text tools (root always passes)."""
    from .lw_fs import can
    return can(state, state.current_user, path, "w" if write else "r")
