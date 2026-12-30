"""Everyday commands the Linux lab terminal was missing: rmdir, alias/unalias/unset/set/declare/umask, gzip/gunzip/zcat, expr,
test / [ / [[, yes, base64, od, hexdump, cmp, nohup, logger, lastlog, cal, fuser, ssh-keygen, rsync, passwd, chage, faillock,
timedatectl.

Installed on every RHEL shell (`install_always`), after the lab layer and before the base shell, so a lab command with the same name
keeps priority.  File operations use the same virtual filesystem the strict layer reads; account aging lives in `lx(state)["acct"]`.
"""
from __future__ import annotations

import base64
import calendar
import datetime as _dt
import hashlib
import operator
import re
import shlex
import time
from typing import Callable, Optional

from .lw_core import CmdOut, UsageErr, ap, children, exists, fail, is_dir, is_file, lx, node, ok, parse_opts


# --------------------------------------------------------------------------- helpers
def _read(state, path: str) -> Optional[str]:
    n = node(state, ap(state, path))
    if n is None or n.get("type") != "file":
        return None
    return n.get("content") or ""


def _write(state, path: str, content: str, mode: str = "644", owner: str = "root") -> None:
    p = ap(state, path)
    existed = p in state.vfs
    state.write_file(p, content)
    if not existed:
        try:
            from .lw_fs import new_object
            new_object(state, p, "file", state.current_user)
        except Exception:  # noqa: BLE001
            state.vfs[p].update({"mode": mode, "owner": owner, "group": owner})


def _today() -> int:
    return int(time.time() // 86400)


def _d(days: int) -> str:
    return (_dt.date(1970, 1, 1) + _dt.timedelta(days=days)).strftime("%b %d, %Y")


# --------------------------------------------------------------------------- rmdir
def cmd_rmdir(shell, args):
    st = shell.state
    try:
        o, ops = parse_opts("rmdir", args, "pv", ["parents", "verbose", "ignore-fail-on-non-empty"])
    except UsageErr as e:
        return fail(e.msg, 1)
    if not ops:
        return fail("rmdir: missing operand\nTry 'rmdir --help' for more information.", 1)
    errs, outs = [], []
    for t in ops:
        p = ap(st, t)
        while True:
            if not exists(st, p):
                errs.append(f"rmdir: failed to remove '{t}': No such file or directory")
                break
            if not is_dir(st, p):
                errs.append(f"rmdir: failed to remove '{t}': Not a directory")
                break
            if children(st, p):
                errs.append(f"rmdir: failed to remove '{t}': Directory not empty")
                break
            if p in ("/", "/etc", "/usr", "/var", "/home", "/root", "/tmp"):
                errs.append(f"rmdir: failed to remove '{t}': Device or resource busy")
                break
            st.vfs.pop(p, None)
            if o.get("v") or o.get("verbose"):
                outs.append(f"rmdir: removing directory, '{t}'")
            if not (o.get("p") or o.get("parents")):
                break
            p = p.rsplit("/", 1)[0] or "/"
            if p in ("/", ""):
                break
    return CmdOut("\n".join(outs + errs), 1 if errs else 0)


# --------------------------------------------------------------------------- shell variables, aliases, umask
DEFAULT_ALIASES = {"l.": "ls -d .* --color=auto", "ll": "ls -l --color=auto", "ls": "ls --color=auto", "grep": "grep --color=auto",
                   "egrep": "egrep --color=auto", "fgrep": "fgrep --color=auto", "xzegrep": "xzegrep --color=auto", "zgrep": "zgrep --color=auto"}


def aliases(state) -> dict:
    d = state.__dict__.get("aliases")
    if d is None:
        d = dict(DEFAULT_ALIASES)
        state.__dict__["aliases"] = d
    return d


def expand_alias(state, line: str) -> str:
    """Expand the first word of a command line when it is an alias (only `ll` and `l.` change behaviour; the --color
    aliases are listed by `alias` but not applied)."""
    first = line.split(None, 1)
    if not first:
        return line
    al = aliases(state)
    name = first[0]
    if name in al and name not in ("ls", "grep", "egrep", "fgrep", "xzegrep", "zgrep"):
        body = al[name].replace(" --color=auto", "")
        return body + (" " + first[1] if len(first) > 1 else "")
    if name in al and name in ("ls", "grep", "egrep", "fgrep") and al[name] != DEFAULT_ALIASES[name]:
        return al[name] + (" " + first[1] if len(first) > 1 else "")
    return line


_BLUE, _GREEN, _CYAN, _RED, _OFF = "\x1b[01;34m", "\x1b[01;32m", "\x1b[01;36m", "\x1b[01;31m", "\x1b[0m"


def colorize(shell, line: str, out: str) -> str:
    """Colour `ls`, `grep` and `systemctl` output on its way to the screen; pipes, files and scripts get plain text."""
    from . import shell_lang

    line = line.strip()
    if not out or "\x1b" in out or "\n" in line or shell_lang.is_compound(line) or shell._split_operators(line) is not None:  # noqa: SLF001
        return out
    stages = shell._split_pipes(line)  # noqa: SLF001
    if ">" in re.sub(r"'[^']*'|\"[^\"]*\"", "", stages[-1]):
        return out
    try:
        words = shlex.split(stages[-1])
    except ValueError:
        return out
    if words[:1] == ["sudo"]:
        words = words[1:]
    if not words:
        return out
    if words[0] == "systemctl":
        return _color_systemctl(words[1:], out)
    expansion = shlex.split(aliases(shell.state).get(words[0], words[0])) or [words[0]]
    words = expansion + words[1:]
    mode = next((w for w in reversed(words) if w.startswith("--color")), "")
    if not mode or mode.endswith(("=never", "=none")):
        return out
    if words[0] == "ls" and len(stages) == 1:
        return _color_ls(shell, words[1:], out)
    if words[0] in ("grep", "egrep", "fgrep"):
        return _color_grep(words, out)
    return out


def _paint(state, path: str, name: str) -> str:
    entry = state.vfs.get(path)
    if isinstance(entry, dict) and entry.get("type") in ("link", "symlink"):
        return _CYAN + name + _OFF
    if state.is_dir(path):
        return _BLUE + name + _OFF
    mode = str(entry.get("mode", "")) if isinstance(entry, dict) else ""
    if len(mode) >= 3 and any(c in "1357" for c in mode[-3:]):
        return _GREEN + name + _OFF
    return name


def _color_ls(shell, args: list[str], out: str) -> str:
    state = shell.state
    operands = [a for a in args if not a.startswith("-")]
    long_format = any(a.startswith("-") and not a.startswith("--") and ("l" in a or "n" in a) for a in args)
    here = state.resolve_path(operands[0]) if len(operands) == 1 else state.cwd
    if len(operands) == 1 and not state.is_dir(here):
        here = state.cwd

    def at(name: str) -> str:
        return state.resolve_path(name if name.startswith("/") else f"{here.rstrip('/')}/{name}")

    lines = []
    for text in out.split("\n"):
        if text.endswith(":") and state.is_dir(state.resolve_path(text[:-1])):
            here = state.resolve_path(text[:-1])
        elif long_format:
            found = re.match(r"^([dlbcps-][rwxsStT-]{9}[.+]?\s.*?\s(?:\d{1,2}:\d\d|\d{4})\s)(.+?)( -> .*)?$", text)
            if found:
                head, name, link = found.group(1), found.group(2), found.group(3) or ""
                painted = _CYAN + name + _OFF if link else _paint(state, at(name), name)
                text = head + painted + link
        elif not text.startswith("ls:"):
            text = "".join(t if not t or t.isspace() else _paint(state, at(t), t) for t in re.split(r"(\s+)", text))
        lines.append(text)
    return "\n".join(lines)


def _color_grep(words: list[str], out: str) -> str:
    flags = "".join(w[1:] for w in words[1:] if re.fullmatch(r"-[A-Za-z]+", w))
    if set(flags) & set("vclqL"):
        return out
    given = [words[i + 1] for i, w in enumerate(words[:-1]) if w == "-e"]
    pattern = given[0] if given else next((w for w in words[1:] if not w.startswith("-")), "")
    if not pattern:
        return out
    if "F" in flags or words[0] == "fgrep":
        pattern = re.escape(pattern)
    elif not (set(flags) & set("EP")) and words[0] != "egrep":
        pattern = re.sub(r"\\([|(){}+?])|([|(){}+?])", lambda m: m.group(1) or "\\" + m.group(2), pattern)
    try:
        found = re.compile(pattern, re.I if "i" in flags else 0)
    except re.error:
        return out
    return "\n".join(found.sub(lambda m: _RED + m.group(0) + _OFF if m.group(0) else "", text) for text in out.split("\n"))


def _color_systemctl(args: list[str], out: str) -> str:
    verb = next((a for a in args if not a.startswith("-")), "")
    if verb not in ("", "status", "list-units", "list-unit-files") and "--failed" not in args:
        return out
    out = re.sub(r"\bactive \((?:running|exited|listening|waiting)\)", lambda m: _GREEN + m.group(0) + _OFF, out)
    out = re.sub(r"(?<![\w-])failed(?: \([^)\n]*\))?", lambda m: _RED + m.group(0) + _OFF, out)
    return out


def cmd_alias(shell, args):
    al = aliases(shell.state)
    if not args or args == ["-p"]:
        return ok("\n".join(f"alias {k}='{v}'" for k, v in sorted(al.items())))
    out, code = [], 0
    for a in args:
        if "=" in a:
            k, v = a.split("=", 1)
            if not re.fullmatch(r"[\w.+:!-]+", k):
                out.append(f"bash: alias: `{k}': invalid alias name")
                code = 1
                continue
            al[k] = v
        elif a in al:
            out.append(f"alias {a}='{al[a]}'")
        else:
            out.append(f"bash: alias: {a}: not found")
            code = 1
    return CmdOut("\n".join(out), code)


def cmd_unalias(shell, args):
    al = aliases(shell.state)
    if args == ["-a"]:
        al.clear()
        return ok("")
    errs = []
    for a in args:
        if a in al:
            del al[a]
        else:
            errs.append(f"bash: unalias: {a}: not found")
    return CmdOut("\n".join(errs), 1 if errs else 0)


def cmd_unset(shell, args):
    for a in args:
        if not a.startswith("-"):
            shell.state.env.pop(a, None)
    return ok("")


def cmd_set(shell, args):
    st = shell.state
    flags = [a for a in args if a.startswith(("-", "+"))]
    if not args:
        return ok("\n".join(f"{k}={v}" for k, v in sorted(st.env.items())))
    for f in flags:
        if f in ("-e", "-u", "-x", "-o", "+e", "+u", "+x", "-eu", "-euo", "-o pipefail", "-euo pipefail") or f.startswith(("-o", "+o", "-e", "-u")):
            continue
    return ok("")


def cmd_declare(shell, args):
    st = shell.state
    flags = "".join(a.lstrip("-") for a in args if a.startswith("-"))
    names = [a for a in args if not a.startswith("-")]
    if "p" in flags:
        out = []
        for n in names or sorted(st.env):
            if n in st.env:
                out.append(f'declare -x {n}="{st.env[n]}"')
            else:
                out.append(f"bash: declare: {n}: not found")
        return ok("\n".join(out))
    for a in names:
        if "=" in a:
            k, v = a.split("=", 1)
            st.env[k] = v
    return ok("")


def umask_value(state) -> str:
    return lx(state).get("umask") or ("0022" if state.current_user == "root" else "0002")


def cmd_umask(shell, args):
    st = shell.state
    ops = [a for a in args if not a.startswith("-")]
    sym = "-S" in args
    if not ops:
        v = umask_value(st)
        if sym:
            m = int(v, 8)
            parts = []
            for who, sh in (("u", 6), ("g", 3), ("o", 0)):
                bits = (~m >> sh) & 7
                parts.append(f"{who}=" + ("r" if bits & 4 else "") + ("w" if bits & 2 else "") + ("x" if bits & 1 else ""))
            return ok(",".join(parts))
        return ok(v)
    spec = ops[0]
    if not re.fullmatch(r"[0-7]{1,4}", spec):
        return fail(f"bash: umask: {spec}: octal number out of range" if spec.isdigit() else f"bash: umask: `{spec[0]}': invalid symbolic mode operator", 1)
    lx(st)["umask"] = spec.zfill(4)
    return ok("")


def apply_umask(state, path: str, kind: str) -> None:
    """Called after a file/dir is created by touch/mkdir/redirect: mode = base & ~umask."""
    n = state.vfs.get(path)
    if not isinstance(n, dict):
        return
    um = int(umask_value(state), 8) & 0o777
    base = 0o777 if kind == "dir" else 0o666
    n["mode"] = f"{base & ~um:03o}"


# --------------------------------------------------------------------------- gzip
def _gz_target(src: str) -> str:
    return src + ".gz"


def cmd_gzip(shell, args, mode="gzip"):
    st = shell.state
    try:
        o, ops = parse_opts(mode, args, "dkcfvl123456789t", ["decompress", "keep", "stdout", "force", "verbose", "list", "test", "fast", "best", "uncompress"])
    except UsageErr as e:
        return fail(e.msg, 1)
    decomp = mode in ("gunzip", "zcat") or bool(o.get("d") or o.get("decompress") or o.get("uncompress"))
    to_stdout = mode == "zcat" or bool(o.get("c") or o.get("stdout"))
    keep = bool(o.get("k") or o.get("keep")) or to_stdout
    stdin = getattr(shell, "_stdin", None)
    if not ops:
        if stdin is None:
            return fail(f"{mode}: compressed data not written to a terminal. Use -f to force compression.", 1)
        return ok(stdin)
    outs, errs = [], []
    for f in ops:
        p = ap(st, f)
        n = node(st, p)
        if o.get("l") or o.get("list"):
            if n is None or not n.get("gz"):
                errs.append(f"gzip: {f}: not in gzip format")
                continue
            raw = len(n.get("content") or "")
            outs.append("         compressed        uncompressed  ratio uncompressed_name\n" + f"{max(20, raw // 3):>19} {raw:>19}  {100 - 100 * max(20, raw // 3) // max(raw, 1):.1f}% {f[:-3]}")
            continue
        if n is None or n.get("type") != "file":
            errs.append(f"{mode}: {f}: No such file or directory")
            continue
        if decomp:
            if not n.get("gz"):
                errs.append(f"gzip: {f}: not in gzip format")
                continue
            if to_stdout:
                outs.append((n.get("content") or "").rstrip("\n"))
                continue
            dst = p[:-3] if p.endswith(".gz") else p + ".out"
            if dst in st.vfs and not o.get("f"):
                errs.append(f"gzip: {dst[len('/'):] if False else dst} already exists; not overwritten")
                continue
            st.write_file(dst, n.get("content") or "")
            st.vfs[dst].update({k: v for k, v in n.items() if k in ("mode", "owner", "group", "mtime_days", "selinux_type")})
            st.vfs[dst].pop("gz", None)
            if not keep:
                st.vfs.pop(p, None)
        else:
            if n.get("gz"):
                errs.append(f"gzip: {f} already has .gz suffix -- unchanged")
                continue
            dst = _gz_target(p)
            if to_stdout:
                outs.append("\x1f\x8b(binary gzip data)")
                continue
            if dst in st.vfs and not o.get("f"):
                errs.append(f"gzip: {f}.gz already exists; not overwritten")
                continue
            st.write_file(dst, n.get("content") or "")
            st.vfs[dst].update({k: v for k, v in n.items() if k in ("mode", "owner", "group", "mtime_days", "selinux_type")})
            st.vfs[dst]["gz"] = True
            raw = len(n.get("content") or "")
            st.vfs[dst]["reported_bytes"] = max(20, int(raw * 0.32)) if raw else 20
            if not keep:
                st.vfs.pop(p, None)
        if o.get("v"):
            outs.append(f"{f}:\t 68.0% -- replaced with {dst}")
    return CmdOut("\n".join(outs + errs), 1 if errs else 0)


# --------------------------------------------------------------------------- expr / test
class _ExprError(Exception):
    pass


def cmd_expr(shell, args):
    """POSIX expr: arithmetic, comparisons, |, &, length, substr, index, match and the ':' regex operator."""
    tokens, pos = list(args), [0]
    if not tokens:
        return fail("expr: missing operand\nTry 'expr --help' for more information.", 2)

    def peek():
        return tokens[pos[0]] if pos[0] < len(tokens) else None

    def take():
        if pos[0] >= len(tokens):
            raise _ExprError("expr: syntax error: missing argument")
        pos[0] += 1
        return tokens[pos[0] - 1]

    def number(v):
        if not re.fullmatch(r"-?\d{1,18}", v):
            raise _ExprError("expr: non-integer argument")
        return int(v)

    def match(text, pattern):
        # expr uses anchored basic regular expressions: \( \) group, bare ( ) + ? | { } are literal
        out = re.sub(r"\\([(){}+?|])|([(){}+?|])", lambda m: m.group(1) or "\\" + m.group(2), pattern[:200])
        try:
            found = re.match(out, text)
        except re.error:
            raise _ExprError("expr: invalid regular expression") from None
        if re.compile(out).groups:
            return (found.group(1) or "") if found else ""
        return str(len(found.group(0))) if found else "0"

    def false(v):
        return v == "" or re.fullmatch(r"-?0+", v) is not None

    def primary():
        t = take()
        if t == "(":
            v = either()
            if take() != ")":
                raise _ExprError("expr: syntax error: expecting ')'")
            return v
        if t == "length":
            return str(len(take()))
        if t == "substr":
            text, start, size = take(), number(take()), number(take())
            return text[start - 1:start - 1 + size] if start > 0 and size > 0 else ""
        if t == "index":
            text, chars = take(), take()
            return str(next((i for i, c in enumerate(text, 1) if c in chars), 0))
        if t == "match":
            return match(take(), take())
        return t

    def regex():
        v = primary()
        while peek() == ":":
            take()
            v = match(v, primary())
        return v

    def level(ops, inner):
        def run():
            v = inner()
            while peek() in ops:
                op = take()
                v = ops[op](v, inner())
            return v
        return run

    def arith(fn):
        def run(a, b):
            x, y = number(a), number(b)
            if fn in (operator.floordiv, operator.mod):
                if y == 0:
                    raise _ExprError("expr: division by zero")
                q = abs(x) // abs(y) * (1 if (x < 0) == (y < 0) else -1)   # C truncates toward zero
                return str(q if fn is operator.floordiv else x - y * q)
            return str(fn(x, y))
        return run

    def compare(fn):
        def run(a, b):
            if re.fullmatch(r"-?\d+", a) and re.fullmatch(r"-?\d+", b):
                return str(int(fn(int(a), int(b))))
            return str(int(fn(a, b)))
        return run

    product = level({"*": arith(operator.mul), "/": arith(operator.floordiv), "%": arith(operator.mod)}, regex)
    total = level({"+": arith(operator.add), "-": arith(operator.sub)}, product)
    relation = level({"=": compare(operator.eq), "==": compare(operator.eq), "!=": compare(operator.ne),
                      "<": compare(operator.lt), "<=": compare(operator.le), ">": compare(operator.gt),
                      ">=": compare(operator.ge)}, total)
    both = level({"&": lambda a, b: "0" if false(a) or false(b) else a}, relation)
    either = level({"|": lambda a, b: a if not false(a) else (b if not false(b) else "0")}, both)

    try:
        value = either()
        if peek() is not None:
            raise _ExprError(f"expr: syntax error: unexpected argument '{peek()}'")
    except _ExprError as exc:
        return fail(str(exc), 2)
    return CmdOut(value, 1 if false(value) else 0)


def _truth(shell, toks: list[str]) -> bool:
    st = shell.state
    toks = list(toks)

    def unary(op, a):
        p = ap(st, a)
        if op == "-e":
            return exists(st, p)
        if op == "-f":
            return is_file(st, p)
        if op == "-d":
            return is_dir(st, p)
        if op in ("-r", "-w", "-x"):
            if not exists(st, p):
                return False
            try:
                from .lw_fs import can
                return can(st, st.current_user, p, {"-r": "r", "-w": "w", "-x": "x"}[op])
            except Exception:  # noqa: BLE001
                return True
        if op == "-s":
            n = node(st, p)
            return bool(n and len((n.get("content") or "")) > 0)
        if op in ("-L", "-h"):
            n = node(st, p)
            return bool(n and n.get("symlink"))
        if op == "-z":
            return a == ""
        if op == "-n":
            return a != ""
        return False

    def eval_or(ts):
        if "-o" in ts:
            i = ts.index("-o")
            return eval_or(ts[:i]) or eval_or(ts[i + 1:])
        return eval_and(ts)

    def eval_and(ts):
        if "-a" in ts:
            i = ts.index("-a")
            return eval_and(ts[:i]) and eval_and(ts[i + 1:])
        return prim(ts)

    def prim(ts):
        if not ts:
            return False
        if ts[0] == "!":
            return not prim(ts[1:])
        if len(ts) == 1:
            return ts[0] != ""
        if len(ts) == 2:
            return unary(ts[0], ts[1])
        a, op, b = ts[0], ts[1], ts[2]
        if op in ("=", "=="):
            return a == b
        if op == "!=":
            return a != b
        if op == "=~":
            return re.search(b, a) is not None
        if op in ("-eq", "-ne", "-lt", "-le", "-gt", "-ge"):
            try:
                x, y = int(a), int(b)
            except ValueError:
                raise ValueError(f"integer expression expected: {a if not a.lstrip('-').isdigit() else b}")
            return {"-eq": x == y, "-ne": x != y, "-lt": x < y, "-le": x <= y, "-gt": x > y, "-ge": x >= y}[op]
        if op == "-nt" or op == "-ot":
            na, nb = node(st, ap(st, a)), node(st, ap(st, b))
            if not na or not nb:
                return False
            return (na.get("mtime_days", 0) < nb.get("mtime_days", 0)) == (op == "-nt")
        return False
    return eval_or(toks)


def cmd_test(shell, args, name="test"):
    toks = list(args)
    if name in ("[", "[["):
        closer = "]" if name == "[" else "]]"
        if not toks or toks[-1] != closer:
            return fail(f"bash: {name}: missing `{closer}'", 2)
        toks = toks[:-1]
    if name == "[[":
        toks = [t.replace("&&", "-a").replace("||", "-o") for t in toks]
    try:
        return CmdOut("", 0 if _truth(shell, toks) else 1)
    except ValueError as e:
        return fail(f"bash: {name}: {e}", 2)


# --------------------------------------------------------------------------- small filters
def cmd_yes(shell, args):
    text = " ".join(args) if args else "y"
    piped = bool(getattr(shell, "_piped_stage", False))
    return ok("\n".join([text] * (2000 if piped else 25)))


def cmd_base64(shell, args):
    try:
        o, ops = parse_opts("base64", args, "dw:", ["decode", "wrap="])
    except UsageErr as e:
        return fail(e.msg, 1)
    data = getattr(shell, "_stdin", None)
    if ops:
        data = _read(shell.state, ops[0])
        if data is None:
            return fail(f"base64: {ops[0]}: No such file or directory", 1)
    data = data or ""
    if o.get("d") or o.get("decode"):
        try:
            return ok(base64.b64decode("".join(data.split()), validate=True).decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            return fail("base64: invalid input", 1)
    wrap = int(o.get("w") or o.get("wrap") or 76)
    enc = base64.b64encode(data.encode()).decode()
    return ok("\n".join(enc[i:i + wrap] for i in range(0, len(enc), wrap)) if wrap else enc)


def cmd_od(shell, args):
    ops = [a for a in args if not a.startswith("-")]
    flags = " ".join(a for a in args if a.startswith("-"))
    data = getattr(shell, "_stdin", None) if not ops else _read(shell.state, ops[0])
    if data is None:
        return fail(f"od: {ops[0] if ops else '-'}: No such file or directory", 1)
    b = data.encode()
    lines = []
    esc = {10: "\\n", 9: "\\t", 0: "\\0", 13: "\\r"}
    for off in range(0, len(b), 16):
        chunk = b[off:off + 16]
        if "-c" in flags:
            cells = "".join(f"{(esc.get(x) or (chr(x) if 32 <= x < 127 else f'{x:03o}')):>4}" for x in chunk)
        else:
            cells = "".join(f" {x:02x}" for x in chunk) if "x1" in flags else "".join(f" {int.from_bytes(chunk[i:i + 2].ljust(2, b'\0'), 'little'):06o}" for i in range(0, len(chunk), 2))
        lines.append(f"{off:07o}{cells}" if "-An" not in flags else cells.rstrip())
    lines.append(f"{len(b):07o}") if "-An" not in flags else None
    return ok("\n".join(lines))


def cmd_hexdump(shell, args):
    ops = [a for a in args if not a.startswith("-")]
    data = getattr(shell, "_stdin", None) if not ops else _read(shell.state, ops[0])
    if data is None:
        return fail(f"hexdump: {ops[0] if ops else ''}: No such file or directory", 1)
    b = data.encode()
    lines = []
    for off in range(0, len(b), 16):
        chunk = b[off:off + 16]
        hx = " ".join(f"{x:02x}" for x in chunk[:8]).ljust(23) + "  " + " ".join(f"{x:02x}" for x in chunk[8:]).ljust(23)
        asc = "".join(chr(x) if 32 <= x < 127 else "." for x in chunk)
        lines.append(f"{off:08x}  {hx}  |{asc}|")
    lines.append(f"{len(b):08x}")
    return ok("\n".join(lines))


def cmd_cmp(shell, args):
    ops = [a for a in args if not a.startswith("-")]
    if len(ops) < 2:
        return fail("cmp: missing operand after 'cmp'\ncmp: Try 'cmp --help' for more information.", 2)
    a, b = _read(shell.state, ops[0]), _read(shell.state, ops[1])
    for f, d in zip(ops[:2], (a, b)):
        if d is None:
            return fail(f"cmp: {f}: No such file or directory", 2)
    if a == b:
        return CmdOut("", 0)
    i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    line = a[:i].count("\n") + 1
    if i >= min(len(a), len(b)):
        return CmdOut(f"cmp: EOF on {ops[0] if len(a) < len(b) else ops[1]} after byte {i}, line {line}", 1)
    return CmdOut(f"{ops[0]} {ops[1]} differ: byte {i + 1}, line {line}", 1)


def cmd_nohup(shell, args):
    if not args:
        return fail("nohup: missing operand\nTry 'nohup --help' for more information.", 125)
    out = shell.run(" ".join(args))
    return CmdOut(("nohup: ignoring input and appending output to 'nohup.out'\n" if False else "") + str(out), 0)


def cmd_logger(shell, args):
    st = shell.state
    ops = [a for a in args if not a.startswith("-")]
    tag = "root"
    for i, a in enumerate(args):
        if a in ("-t", "--tag") and i + 1 < len(args):
            tag = args[i + 1]
            ops = [x for x in ops if x != tag]
    msg = " ".join(ops)
    if not msg:
        return ok("")
    if not lx(st).get("active"):
        from . import svc_runtime
        svc_runtime.note(st, tag, f"{tag}[{st.pid_counter}]", msg)
        return ok("")
    ts = time.strftime("%b %e %H:%M:%S", time.gmtime())
    line = f"{ts} {st.hostname} {tag}[{st.pid_counter}]: {msg}\n"
    path = "/var/log/messages"
    cur = _read(st, path) or ""
    st.write_file(path, cur + line)
    try:
        from . import lw_sys
        if lx(st).get("active"):
            lw_sys.jlog(st, tag, f"{tag}[{st.pid_counter}]", msg, 6)
    except Exception:  # noqa: BLE001
        pass
    return ok("")


def cmd_lastlog(shell, args):
    st = shell.state
    lines = ["Username         Port     From             Latest"]
    for u, rec in sorted(st.users.items(), key=lambda kv: kv[1].uid):
        if rec.uid >= 1000 or u == "root":
            if u == st.current_user:
                lines.append(f"{u:<16} pts/0    10.0.0.5         {time.strftime('%a %b %e %H:%M:%S %z %Y', time.gmtime())}")
            else:
                lines.append(f"{u:<16}                                   **Never logged in**")
    return ok("\n".join(lines))


def cmd_cal(shell, args):
    now = _dt.datetime.utcnow()
    year, month = now.year, now.month
    nums = [a for a in args if a.isdigit()]
    if len(nums) == 2:
        month, year = int(nums[0]), int(nums[1])
    elif len(nums) == 1:
        year = int(nums[0])
    cal = calendar.TextCalendar(calendar.SUNDAY)
    return ok(cal.formatmonth(year, month).rstrip("\n"))


def cmd_fuser(shell, args):
    st = shell.state
    ops = [a for a in args if not a.startswith("-")]
    verbose = "-v" in args
    if not ops:
        return fail("No process specification given", 1)
    prefix = ap(st, ops[0]).rstrip("/") + "/"
    procs = {p.pid: p for p in st.processes}
    rows = []
    for h in lx(st).get("open", []):
        if h["path"] == ap(st, ops[0]) or h["path"].startswith(prefix):
            pr = procs.get(h["pid"])
            if pr:
                rows.append((h["pid"], pr.user, pr.command.split()[0].rsplit("/", 1)[-1]))
    if not rows:
        return CmdOut("", 1)
    if verbose:
        return ok(f"{'':<23}USER        PID ACCESS COMMAND\n" + "\n".join(f"{ops[0] + ':':<23}{u:<8} {pid:>6} F.... {c}" for pid, u, c in rows))
    return ok(f"{ops[0]}: " + " ".join(f"{pid}" for pid, _u, _c in rows))


def cmd_ssh_keygen(shell, args):
    st = shell.state
    try:
        o, ops = parse_opts("ssh-keygen", args, "t:f:N:C:b:R:lqy", [])
    except UsageErr as e:
        return fail(e.msg, 1)
    if o.get("R"):
        kh = "/root/.ssh/known_hosts" if st.current_user == "root" else f"/home/{st.current_user}/.ssh/known_hosts"
        cur = _read(st, kh)
        if cur is None:
            return fail(f"{kh} not found.", 1)
        host = o["R"]
        keep = [ln for ln in cur.splitlines() if not ln.split(" ")[0].split(",")[0].strip("[]").split("]:")[0] == host]
        removed = len(cur.splitlines()) - len(keep)
        if not removed:
            return fail(f"Host {host} not found in {kh}", 1)
        st.write_file(kh, "\n".join(keep) + ("\n" if keep else ""))
        _write(st, kh + ".old", cur)
        return ok(f"# Host {host} found: line 1\n{kh} updated.\nOriginal contents retained as {kh}.old")
    if o.get("l"):
        f = o.get("f")
        if not f or _read(st, f) is None:
            return fail(f"{f or ''}: No such file or directory", 1)
        fp = base64.b64encode(hashlib.sha256(_read(st, f).encode()).digest()).decode().rstrip("=")
        return ok(f"256 SHA256:{fp} ({(o.get('t') or 'ED25519').upper()})")
    kt = o.get("t") or "rsa"
    if kt not in ("rsa", "ed25519", "ecdsa", "dsa"):
        return fail(f"unknown key type {kt}", 1)
    home = "/root" if st.current_user == "root" else f"/home/{st.current_user}"
    path = ap(st, o.get("f") or f"{home}/.ssh/id_{kt}")
    if path in st.vfs and "N" not in o:
        return fail(f"{path} already exists.\nOverwrite (y/n)?", 1)
    d = path.rsplit("/", 1)[0]
    if d not in st.vfs:
        st._mkdir(d)  # noqa: SLF001
        st.vfs[d].update({"mode": "700", "owner": st.current_user, "group": st.current_user})
    seed = hashlib.sha256(f"{path}:{st.session_id or st.hostname}".encode()).hexdigest()
    body = base64.b64encode(bytes.fromhex(seed)).decode()
    _write(st, path, "-----BEGIN OPENSSH " + "PRIVATE KEY-----\n" + body + "\n-----END OPENSSH " + "PRIVATE KEY-----\n", "600", st.current_user)
    st.vfs[path]["mode"] = "600"
    _write(st, path + ".pub", f"ssh-{kt} {body} {o.get('C') or st.current_user + '@' + st.hostname}\n", "644", st.current_user)
    fp = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode().rstrip("=")
    return ok(f"Generating public/private {kt} key pair.\nYour identification has been saved in {path}\nYour public key has been saved in {path}.pub\n"
              f"The key fingerprint is:\nSHA256:{fp} {o.get('C') or st.current_user + '@' + st.hostname}")


def cmd_rsync(shell, args):
    st = shell.state
    try:
        o, ops = parse_opts("rsync", args, "avrnzhpPtlHAXe:", ["archive", "verbose", "recursive", "dry-run", "delete", "progress", "stats", "checksum",
                                                               "exclude=", "itemize-changes", "human-readable"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'rsync --help' for more information.", "rsync error: syntax or usage error (code 1)"), 1)
    if len(ops) < 2:
        return fail("rsync error: syntax or usage error (code 1) at main.c(1763) [client=3.2.3]", 1)
    src, dst = ops[0], ops[-1]
    if ":" in src.split("/")[0] or ":" in dst.split("/")[0]:
        return fail("ssh: connect to host failed: remote shells are not available in this lab terminal\nrsync: connection unexpectedly closed (0 bytes received so far) [sender]", 255)
    sp = ap(st, src)
    if not exists(st, sp):
        return fail(f'rsync: [sender] link_stat "{sp}" failed: No such file or directory (2)\nrsync error: some files/attrs were not transferred (see previous errors) (code 23) at main.c(1338) [sender=3.2.3]', 23)
    recursive = bool(o.get("a") or o.get("archive") or o.get("r") or o.get("recursive"))
    dry = bool(o.get("n") or o.get("dry-run"))
    contents_only = src.endswith("/")
    dp = ap(st, dst)
    pairs = []
    if is_dir(st, sp):
        if not recursive:
            return ok(f"skipping directory {src.rstrip('/') or '.'}")
        base = dp if contents_only else dp.rstrip("/") + "/" + sp.rstrip("/").rsplit("/", 1)[-1]
        for k, n in sorted(st.vfs.items()):
            if k == sp or k.startswith(sp.rstrip("/") + "/"):
                rel = k[len(sp):].lstrip("/")
                pairs.append((k, (base + "/" + rel).rstrip("/") if rel else base, n))
    else:
        tgt = dp.rstrip("/") + "/" + sp.rsplit("/", 1)[-1] if (is_dir(st, dp) or dst.endswith("/")) else dp
        pairs.append((sp, tgt, st.vfs[sp]))
    sent = []
    for s, d, n in pairs:
        cur = st.vfs.get(d)
        if n.get("type") == "dir":
            if d not in st.vfs:
                sent.append(d)
                if not dry:
                    st._mkdir(d)  # noqa: SLF001
                    st.vfs[d].update({k: v for k, v in n.items() if k != "entries"})
            continue
        if cur is not None and cur.get("content") == n.get("content"):
            continue
        sent.append(d)
        if not dry:
            parent = d.rsplit("/", 1)[0]
            if parent and parent not in st.vfs:
                st._mkdir(parent)  # noqa: SLF001
                st.vfs[parent].update({"mode": "755", "owner": "root", "group": "root"})
            st.write_file(d, n.get("content") or "")
            st.vfs[d].update({k: v for k, v in n.items() if k in ("mode", "owner", "group", "reported_bytes", "selinux_type")})
    lines = ["sending incremental file list"] if (o.get("v") or o.get("verbose")) else []
    if o.get("v") or o.get("verbose"):
        lines += [d[len(dp.rstrip("/")) + 1:] or "./" for d in sent]
        total = sum(len(st.vfs[d].get("content") or "") if d in st.vfs else 0 for d in sent)
        lines += ["", f"sent {total + 90 * len(sent) + 60:,} bytes  received {35 + 20 * len(sent):,} bytes  {(total + 200):,.2f} bytes/sec",
                  f"total size is {total:,}  speedup is {1.0:.2f}" + (" (DRY RUN)" if dry else "")]
    return ok("\n".join(lines))


# --------------------------------------------------------------------------- accounts: passwd / chage / faillock
def acct(state, user: str) -> dict:
    a = lx(state).setdefault("acct", {})
    if user not in a:
        a[user] = {"locked": False, "changed": _today() - 20, "min": 0, "max": 99999, "warn": 7, "inactive": -1, "expire": None, "must_change": False, "fail": 0}
    return a[user]


def password_state(state, user: str) -> str:
    a = acct(state, user)
    return "LK" if a["locked"] else "PS"


def aging(state, user: str) -> dict:
    """Derived view: password expiry day, account expiry day, whether login is allowed now and why not."""
    a = acct(state, user)
    today = _today()
    pw_exp = None if a["max"] in (-1, 99999) or a["max"] >= 99999 else a["changed"] + a["max"]
    if a["must_change"]:
        pw_exp = today - 1
    acc_exp = a["expire"]
    inactive_day = None if pw_exp is None or a["inactive"] in (-1, None) else pw_exp + a["inactive"]
    reason = None
    if acc_exp is not None and acc_exp <= today:
        reason = "Your account has expired; please contact your system administrator."
    elif inactive_day is not None and inactive_day <= today:
        reason = "Your account has expired; please contact your system administrator."
    elif pw_exp is not None and pw_exp <= today:
        reason = "Authentication token is no longer valid; new one required"
    return {"pw_exp": pw_exp, "acc_exp": acc_exp, "inactive_day": inactive_day, "reason": reason, "rec": a}


def cmd_passwd(shell, args):
    st = shell.state
    try:
        o, ops = parse_opts("passwd", args, "lunedSxwiaqkf", ["stdin", "lock", "unlock", "status", "delete", "expire", "all"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'passwd --help' for more information.", "").strip(), 2)
    user = ops[0] if ops else st.current_user
    if user not in st.users:
        return fail(f"passwd: user '{user}' does not exist", 1)
    if st.current_user != "root" and user != st.current_user:
        return fail("passwd: You may not view or modify password information for " + user + ".", 1)
    a = acct(st, user)
    if o.get("S") or o.get("status"):
        if a["locked"]:
            tail = "(Password locked.)"
            code = "LK"
        else:
            tail = "(Password set, SHA512 crypt.)"
            code = "PS"
        return ok(f"{user} {code} {time.strftime('%Y-%m-%d', time.gmtime(a['changed'] * 86400))} {a['min']} {a['max']} {a['warn']} {a['inactive']} {tail}")
    if st.current_user != "root":
        if o.get("l") or o.get("u") or o.get("e") or o.get("d"):
            return fail("passwd: Permission denied.", 1)
    if o.get("l") or o.get("lock"):
        a["locked"] = True
        return ok(f"Locking password for user {user}.\npasswd: Success")
    if o.get("u") or o.get("unlock"):
        a["locked"] = False
        return ok(f"Unlocking password for user {user}.\npasswd: Success")
    if o.get("e") or o.get("expire"):
        a["must_change"] = True
        return ok(f"Expiring password for user {user}.\npasswd: Success")
    if o.get("d") or o.get("delete"):
        a["locked"] = False
        return ok(f"Removing password for user {user}.\npasswd: Success")
    if o.get("stdin"):
        pw = (getattr(shell, "_stdin", None) or "").strip()
        if not pw:
            return fail("passwd: Authentication token manipulation error", 1)
        a["changed"], a["must_change"] = _today(), False
        return ok(f"Changing password for user {user}.\npasswd: all authentication tokens updated successfully.")
    for flag, key in (("n", "min"), ("x", "max"), ("w", "warn"), ("i", "inactive")):
        if o.get(flag):
            return fail("passwd: this option needs a value; use chage instead on this host", 1) if not ops else fail("passwd: use chage to change aging values", 1)
    return fail("New password: \npasswd: this lab terminal cannot read a password interactively; use `echo 'NewPass-123' | passwd --stdin " + user + "`", 1)


def cmd_chage(shell, args):
    st = shell.state
    try:
        o, ops = parse_opts("chage", args, "lm:M:W:I:E:d:h", ["list", "mindays=", "maxdays=", "warndays=", "inactive=", "expiredate=", "lastday=", "help"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'chage --help' for more information.", "").strip(), 2)
    if not ops:
        return fail("Usage: chage [options] LOGIN", 2)
    user = ops[0]
    if user not in st.users:
        return fail(f"chage: user '{user}' does not exist", 1)
    if st.current_user != "root" and not (o.get("l") or o.get("list")):
        return fail("chage: Permission denied.", 1)
    a = acct(st, user)
    if o.get("l") or o.get("list"):
        v = aging(st, user)
        pe = "never" if v["pw_exp"] is None else _d(v["pw_exp"])
        pi = "never" if v["inactive_day"] is None else _d(v["inactive_day"])
        ae = "never" if v["acc_exp"] is None else _d(v["acc_exp"])
        last = "password must be changed" if a["must_change"] else _d(a["changed"])
        return ok(f"Last password change\t\t\t\t\t: {last}\nPassword expires\t\t\t\t\t: {pe}\nPassword inactive\t\t\t\t\t: {pi}\n"
                  f"Account expires\t\t\t\t\t\t: {ae}\nMinimum number of days between password change\t\t: {a['min']}\n"
                  f"Maximum number of days between password change\t\t: {a['max']}\nNumber of days of warning before password expires\t: {a['warn']}")
    changed = False
    for flag, key in (("m", "min"), ("M", "max"), ("W", "warn"), ("I", "inactive")):
        val = o.get(flag) or o.get({"m": "mindays", "M": "maxdays", "W": "warndays", "I": "inactive"}[flag])
        if val is not None:
            if not re.fullmatch(r"-?\d+", str(val)):
                return fail(f"chage: invalid numeric argument '{val}'", 1)
            a[key] = int(val)
            changed = True
    ev = o.get("E") or o.get("expiredate")
    if ev is not None:
        if str(ev) == "-1":
            a["expire"] = None
        elif re.fullmatch(r"\d{4}-\d\d-\d\d", str(ev)):
            a["expire"] = (_dt.date.fromisoformat(str(ev)) - _dt.date(1970, 1, 1)).days
        elif re.fullmatch(r"\d+", str(ev)):
            a["expire"] = int(ev)
        else:
            return fail(f"chage: invalid date '{ev}'", 1)
        changed = True
    dv = o.get("d") or o.get("lastday")
    if dv is not None:
        if str(dv) == "0":
            a["must_change"] = True
        elif re.fullmatch(r"\d{4}-\d\d-\d\d", str(dv)):
            a["changed"] = (_dt.date.fromisoformat(str(dv)) - _dt.date(1970, 1, 1)).days
            a["must_change"] = False
        else:
            return fail(f"chage: invalid date '{dv}'", 1)
        changed = True
    if not changed:
        return fail("Usage: chage [options] LOGIN", 2)
    return ok("")


def cmd_faillock(shell, args):
    st = shell.state
    try:
        o, ops = parse_opts("faillock", args, "", ["user=", "reset", "dir=", "conf="])
    except UsageErr as e:
        return fail(e.msg, 2)
    user = o.get("user")
    if not user:
        return fail("faillock: Missing user name", 2)
    if user not in st.users:
        return fail(f"faillock: No such user {user}", 2)
    a = acct(st, user)
    if o.get("reset"):
        a["fail"] = 0
        return ok("")
    if not a.get("fail"):
        return ok(f"{user}:\nWhen                Type  Source                                           Valid")
    rows = "\n".join(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(time.time() - 60 * (a['fail'] - i)))} RHOST 10.0.0.77{'':<33}V" for i in range(a["fail"]))
    return ok(f"{user}:\nWhen                Type  Source                                           Valid\n{rows}")


# --------------------------------------------------------------------------- timedatectl
ZONES = ["UTC", "Europe/Berlin", "Europe/London", "Europe/Paris", "Europe/Madrid", "Europe/Rome", "Europe/Amsterdam", "America/New_York", "America/Chicago",
         "America/Denver", "America/Los_Angeles", "America/Sao_Paulo", "Asia/Kolkata", "Asia/Tokyo", "Asia/Singapore", "Asia/Dubai", "Australia/Sydney", "Africa/Johannesburg"]


def tz_name(state) -> str:
    return lx(state).get("tz") or "UTC"


def local_now(state):
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo(tz_name(state)))
    except Exception:  # noqa: BLE001
        return _dt.datetime.now(_dt.timezone.utc)


def _ntp(state) -> tuple[bool, bool]:
    svc = state.services.get("chronyd")
    enabled = bool(lx(state).get("ntp", True)) and bool(svc is None or svc.active == "active")
    synced = enabled and (lx(state).get("ntp_synced", True))
    return enabled, synced


def cmd_timedatectl(shell, args):
    st = shell.state
    words = [a for a in args if not a.startswith("-")]
    verb = words[0] if words else "status"
    now = local_now(st)
    utc = now.astimezone(_dt.timezone.utc)
    if verb in ("status", "show"):
        en, sync = _ntp(st)
        if verb == "show":
            return ok(f"Timezone={tz_name(st)}\nLocalRTC=no\nCanNTP=yes\nNTP={'yes' if en else 'no'}\nNTPSynchronized={'yes' if sync else 'no'}")
        off = now.strftime("%z")
        return ok(f"               Local time: {now.strftime('%a %Y-%m-%d %H:%M:%S %Z')}\n           Universal time: {utc.strftime('%a %Y-%m-%d %H:%M:%S UTC')}\n"
                  f"                 RTC time: {utc.strftime('%a %Y-%m-%d %H:%M:%S')}\n                Time zone: {tz_name(st)} ({now.strftime('%Z')}, {off})\n"
                  f"System clock synchronized: {'yes' if sync else 'no'}\n              NTP service: {'active' if en else 'inactive'}\n          RTC in local TZ: no")
    if verb == "list-timezones":
        return ok("\n".join(sorted(ZONES)))
    if st.current_user != "root":
        return fail("Failed to set time zone: Interactive authentication required.", 1)
    if verb == "set-timezone":
        if len(words) < 2:
            return fail("timedatectl: Too few arguments.", 1)
        z = words[1]
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(z)
        except Exception:  # noqa: BLE001
            return fail(f"Failed to set time zone: Invalid time zone '{z}'", 1)
        lx(st)["tz"] = z
        st.write_file("/etc/localtime", f"TZif2 {z}\n")
        return ok("")
    if verb == "set-ntp":
        if len(words) < 2 or words[1] not in ("true", "false", "yes", "no", "1", "0", "on", "off"):
            return fail("Failed to parse NTP setting", 1)
        on = words[1] in ("true", "yes", "1", "on")
        lx(st)["ntp"] = on
        svc = st.services.get("chronyd")
        if svc is not None:
            svc.active, svc.sub_state = ("active", "running") if on else ("inactive", "dead")
            svc.enabled = "enabled" if on else "disabled"
        return ok("")
    if verb == "set-time":
        return fail("Failed to set time: Automatic time synchronization is enabled" if _ntp(st)[0] else "Failed to set time: not modelled by this lab terminal", 1)
    return fail(f"Unknown command verb {verb}.", 1)


# --------------------------------------------------------------------------- registry
HANDLERS: dict[str, Callable] = {
    "rmdir": cmd_rmdir, "alias": cmd_alias, "unalias": cmd_unalias, "unset": cmd_unset, "set": cmd_set, "declare": cmd_declare, "umask": cmd_umask,
    "gzip": cmd_gzip, "gunzip": lambda sh, a: cmd_gzip(sh, a, "gunzip"), "zcat": lambda sh, a: cmd_gzip(sh, a, "zcat"),
    "expr": cmd_expr, "test": cmd_test, "[": lambda sh, a: cmd_test(sh, a, "["), "[[": lambda sh, a: cmd_test(sh, a, "[["),
    "yes": cmd_yes, "base64": cmd_base64, "od": cmd_od, "hexdump": cmd_hexdump, "cmp": cmd_cmp, "nohup": cmd_nohup, "logger": cmd_logger,
    "lastlog": cmd_lastlog, "cal": cmd_cal, "fuser": cmd_fuser, "ssh-keygen": cmd_ssh_keygen, "rsync": cmd_rsync,
    "passwd": cmd_passwd, "chage": cmd_chage, "faillock": cmd_faillock, "timedatectl": cmd_timedatectl,
}


def make_handler(shell) -> Callable:
    import shlex

    def handler(parts: list[str], line: str):
        if not parts:
            return None
        cmd = parts[0].rsplit("/", 1)[-1] if parts[0] not in ("[", "[[") else parts[0]
        fn = HANDLERS.get(cmd)
        if fn is None:
            return None
        if cmd in ("passwd", "chage", "faillock", "timedatectl", "umask") and not lx(shell.state).get("active"):
            return None  # outside graded labs the older lenient implementations keep their behaviour
        if cmd == "set" and parts[1:] and not parts[1].startswith(("-", "+")) and not lx(shell.state).get("active"):
            return None  # `set <path>` is a network OS configuration command, not the shell builtin
        try:
            return fn(shell, parts[1:])
        except RecursionError:
            return fail(f"{cmd}: internal limit reached", 1)
    _ = shlex
    return handler


def install_always(shell) -> None:
    if getattr(shell, "_lw_misc_installed", False):
        return
    shell._lw_misc_installed = True
    shell._extra_handlers.append(make_handler(shell))
