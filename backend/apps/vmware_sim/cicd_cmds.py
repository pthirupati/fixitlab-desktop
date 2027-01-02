"""Shell commands of the CI runner beyond the core ones in `cicd_actions` (grep, sed, tr, jq, git, gh, date, cp, ...).

Each command is `fn(ctx, args, stdin) -> (exit_code, stdout)` and writes diagnostics with `ctx.emit` (its stderr). They work on a
virtual workspace: the files of the checked-out commit plus whatever earlier steps of the same job wrote (`ctx.written`), minus
what was removed (`ctx.deleted`). Nothing here touches a real file system, network or process.
"""

from __future__ import annotations

import fnmatch
import json
import re

from . import cicd_repo as repo

# ── virtual workspace ───────────────────────────────────────────────────────────────────


def _rel(ctx, path: str) -> str:
    return repo.norm_path(ctx.cwd, path) if not path.startswith("/home/runner/work/app/app") else repo.norm_path("", path[len("/home/runner/work/app/app"):])


def fs_all_paths(ctx) -> set[str]:
    deleted = getattr(ctx, "deleted", set())
    return {p for p in set(ctx.files) | set(ctx.written) if p not in deleted and not any(p.startswith(d + "/") for d in deleted)}


def fs_all_dirs(ctx) -> set[str]:
    dirs = set(getattr(ctx, "dirs", set()))
    for p in fs_all_paths(ctx):
        parts = p.split("/")[:-1]
        for k in range(1, len(parts) + 1):
            dirs.add("/".join(parts[:k]))
    return dirs


def fs_isdir(ctx, path: str) -> bool:
    p = _rel(ctx, path)
    return p == "" or p in fs_all_dirs(ctx)


def fs_exists(ctx, path: str) -> bool:
    p = _rel(ctx, path)
    return p in fs_all_paths(ctx) or fs_isdir(ctx, path)


def fs_read(ctx, path: str) -> str | None:
    p = _rel(ctx, path)
    if p in getattr(ctx, "deleted", set()):
        return None
    if p in ctx.written:
        return ctx.written[p]
    return ctx.files.get(p)


def fs_write(ctx, path: str, text: str, mode: str = ">") -> None:
    p = _rel(ctx, path)
    getattr(ctx, "deleted", set()).discard(p)
    ctx.written[p] = (fs_read(ctx, path) or "") + text if mode == ">>" else text


def redirect_write(ctx, target: str, text: str, mode: str) -> None:
    target = target.strip()
    if target in ("/dev/null", "/dev/stdout", "/dev/stderr"):
        if target != "/dev/null" and text:
            ctx.emit(text.rstrip("\n"))
        return
    base = target.rsplit("/", 1)[-1]
    kind = {"set_output": "out", "GITHUB_OUTPUT": "out", "set_env": "env", "GITHUB_ENV": "env",
            "step_summary": "ignore", "GITHUB_STEP_SUMMARY": "ignore", "add_path": "ignore", "GITHUB_PATH": "ignore"}.get(base)
    if kind == "out":
        sid = ctx.env.get("__STEP_ID__", "")
        for k, _eq, v in _kv_lines(text):
            if k and sid:
                ctx.step_state.setdefault(sid, {}).setdefault("outputs", {})[k] = v
        return
    if kind == "env":
        for k, _eq, v in _kv_lines(text):
            if k:
                ctx.env[k] = v
        return
    if kind == "ignore":
        return
    fs_write(ctx, target, text, mode)


def _kv_lines(text: str):
    """`name=value` lines plus the `name<<DELIM ... DELIM` multi-line form."""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = re.match(r"^([^=<]+)<<(\S+)$", ln)
        if m:
            body, i = [], i + 1
            while i < len(lines) and lines[i] != m.group(2):
                body.append(lines[i])
                i += 1
            yield m.group(1), "=", "\n".join(body)
        elif "=" in ln:
            k, _, v = ln.partition("=")
            yield k, "=", v
        i += 1


def _files_or_stdin(ctx, names: list[str], stdin: str, cmd: str) -> tuple[list[tuple[str, str]], int]:
    if not names:
        return [("(standard input)", stdin)], 0
    out, rc = [], 0
    for n in names:
        t = fs_read(ctx, n)
        if t is None:
            ctx.emit(f"{cmd}: {n}: No such file or directory" if not fs_isdir(ctx, n) else f"{cmd}: {n}: Is a directory")
            rc = 1 if cmd != "grep" else 2
            continue
        out.append((n, t))
    return out, rc


def _split_flags(a: list[str], with_arg: str = "") -> tuple[set[str], dict[str, str], list[str]]:
    """Short/long flags: (flag letters, flags with values, positionals). `with_arg` lists letters that take a value."""
    flags: set[str] = set()
    vals: dict[str, str] = {}
    pos: list[str] = []
    i = 0
    while i < len(a):
        x = a[i]
        if x == "--":
            pos += a[i + 1:]
            break
        if x.startswith("--"):
            if "=" in x:
                k, _, v = x[2:].partition("=")
                vals[k] = v
            else:
                flags.add(x[2:])
            i += 1
            continue
        if x.startswith("-") and len(x) > 1 and not re.fullmatch(r"-\d+", x):
            for j, c in enumerate(x[1:], 1):
                if c in with_arg:
                    rest = x[j + 1:]
                    if rest:
                        vals[c] = rest
                    else:
                        i += 1
                        vals[c] = a[i] if i < len(a) else ""
                    break
                flags.add(c)
            i += 1
            continue
        pos.append(x)
        i += 1
    return flags, vals, pos


# ── text utilities ──────────────────────────────────────────────────────────────────────

def cmd_echo(ctx, a, stdin):
    nl, esc = True, False
    while a and re.fullmatch(r"-[neE]+", a[0]):
        nl = nl and "n" not in a[0]
        esc = esc or "e" in a[0]
        a = a[1:]
    text = " ".join(a)
    if esc:
        text = text.replace("\\n", "\n").replace("\\t", "\t")
    return 0, text + ("\n" if nl else "")


def cmd_printf(ctx, a, stdin):
    if not a:
        return 1, ""
    fmt = a[0].replace("\\n", "\n").replace("\\t", "\t")
    args = list(a[1:])
    specs = re.findall(r"%[-0-9.]*[sdxfc%]", fmt)
    n_specs = sum(1 for s in specs if s != "%%")
    out, i = "", 0
    while True:
        k = 0

        def sub(m):
            nonlocal k
            if m.group(0) == "%%":
                return "%"
            v = args[i + k] if i + k < len(args) else ""
            k += 1
            conv = m.group(0)[-1]
            try:
                return (m.group(0) % int(v or 0)) if conv in "dx" else (m.group(0) % float(v or 0)) if conv == "f" else (m.group(0) % str(v))
            except (TypeError, ValueError):
                return str(v)
        out += re.sub(r"%[-0-9.]*[sdxfc%]", sub, fmt)
        i += k
        if i >= len(args) or n_specs == 0:
            break
    return 0, out


def cmd_cat(ctx, a, stdin):
    flags, _v, names = _split_flags(a)
    if not names:
        return 0, stdin
    out, rc = "", 0
    for n in names:
        t = fs_read(ctx, n) if n != "-" else stdin
        if t is None:
            ctx.emit(f"cat: {n}: No such file or directory" if not fs_isdir(ctx, n) else f"cat: {n}: Is a directory")
            rc = 1
            continue
        out += t if t.endswith("\n") or not t else t + "\n"
    if "n" in flags:
        out = "".join(f"{i:6d}\t{ln}\n" for i, ln in enumerate(out.splitlines(), 1))
    return rc, out


def cmd_head(ctx, a, stdin, tail=False):
    n = 10
    names = []
    nbytes = None
    i = 0
    while i < len(a):
        x = a[i]
        if x == "-c" and i + 1 < len(a) and a[i + 1].isdigit():
            nbytes = int(a[i + 1])
            i += 2
            continue
        if x == "-n" and i + 1 < len(a):
            n = int(a[i + 1]) if re.fullmatch(r"-?\d+", a[i + 1]) else 10
            i += 2
            continue
        if re.fullmatch(r"-n-?\d+", x):
            n = int(x[2:])
        elif re.fullmatch(r"-\d+", x):
            n = int(x[1:])
        elif not x.startswith("-"):
            names.append(x)
        i += 1
    srcs, rc = _files_or_stdin(ctx, names, stdin, "tail" if tail else "head")
    out = ""
    for _name, text in srcs:
        if nbytes is not None:
            out += text[-nbytes:] if tail else text[:nbytes]
            continue
        lines = text.splitlines()
        out += "\n".join(lines[-n:] if tail else lines[:n]) + ("\n" if lines else "")
    return rc, out


def cmd_tail(ctx, a, stdin):
    return cmd_head(ctx, a, stdin, tail=True)


def cmd_wc(ctx, a, stdin):
    flags, _v, names = _split_flags(a)
    srcs, rc = _files_or_stdin(ctx, names, stdin, "wc")
    out = ""
    for name, text in srcs:
        counts = {"l": text.count("\n"), "w": len(text.split()), "c": len(text.encode())}
        sel = [k for k in "lwc" if k in flags] or ["l", "w", "c"]
        out += " ".join(str(counts[k]) for k in sel) + ("" if name == "(standard input)" else f" {name}") + "\n"
    return rc, out


def cmd_grep(ctx, a, stdin):
    flags, vals, pos = _split_flags(a, with_arg="ef")
    pats = [vals["e"]] if "e" in vals else []
    if not pats:
        if not pos:
            ctx.emit("Usage: grep [OPTION]... PATTERNS [FILE]...")
            return 2, ""
        pats = [pos.pop(0)]
    names = pos
    icase = "i" in flags
    recursive = bool({"r", "R"} & flags)
    fixed = "F" in flags

    def compile_one(p: str):
        if fixed:
            p = re.escape(p)
        elif "E" not in flags and "P" not in flags:
            p = re.sub(r"\\([|+?(){}])", r"\1", re.sub(r"(?<!\\)([|+?(){}])", r"\\\1", p))
        try:
            return re.compile(p, re.I if icase else 0)
        except re.error:
            ctx.emit(f"grep: Invalid regular expression: {p}")
            return None
    rxs = [compile_one(p) for p in pats]
    if any(r is None for r in rxs):
        return 2, ""
    if recursive and names:
        expanded = []
        for n in names:
            if fs_isdir(ctx, n):
                base = _rel(ctx, n)
                expanded += sorted(p for p in fs_all_paths(ctx) if (p.startswith(base + "/") if base else True))
            else:
                expanded.append(n)
        names = expanded
    srcs, rc_files = _files_or_stdin(ctx, names, stdin, "grep")
    multi = len(srcs) > 1 or recursive
    out, total, matched_any = "", 0, False
    for name, text in srcs:
        count = 0
        for ln_no, ln in enumerate(text.splitlines(), 1):
            hit = any(r.search(ln) for r in rxs)
            if hit != ("v" in flags):
                count += 1
                matched_any = True
                if "q" in flags:
                    return 0, ""
                if "o" in flags and hit:
                    for r in rxs:
                        for m in r.finditer(ln):
                            out += (f"{name}:" if multi and "h" not in flags else "") + m.group(0) + "\n"
                elif "c" not in flags and "l" not in flags:
                    out += (f"{name}:" if multi and "h" not in flags else "") + (f"{ln_no}:" if "n" in flags else "") + ln + "\n"
        total += count
        if "c" in flags:
            out += (f"{name}:" if multi else "") + f"{count}\n"
        if "l" in flags and count:
            out += name + "\n"
    if rc_files == 2 and not matched_any:
        return 2, out
    return (0 if matched_any else 1), out


def cmd_sed(ctx, a, stdin):
    flags, vals, pos = _split_flags(a, with_arg="e")
    exprs = [vals["e"]] if "e" in vals else []
    if not exprs and pos:
        exprs = [pos.pop(0)]
    srcs, rc = _files_or_stdin(ctx, pos, stdin, "sed")
    out = ""
    in_place = "i" in flags
    for name, text in srcs:
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        result = []
        for idx, ln in enumerate(lines, 1):
            keep = True
            for ex in exprs:
                m = re.fullmatch(r"(?:(\d+|\$)(?:,(\d+|\$))?)?([sdp])(.*)", ex.strip(), re.S)
                if not m:
                    ctx.emit(f"sed: -e expression #1, char {len(ex)}: unsupported expression in this lab")
                    return 1, ""
                lo, hi, cmd, rest = m.groups()
                in_range = True
                if lo:
                    a0 = len(lines) if lo == "$" else int(lo)
                    b0 = (len(lines) if hi == "$" else int(hi)) if hi else a0
                    in_range = a0 <= idx <= b0
                if cmd == "d" and in_range:
                    keep = False
                elif cmd == "p" and in_range and "n" in flags:
                    result.append(ln)
                elif cmd == "s" and in_range and rest:
                    d = rest[0]
                    parts = rest[1:].split(d)
                    if len(parts) < 2:
                        ctx.emit("sed: -e expression #1: unterminated `s' command")
                        return 1, ""
                    pat, rep, fl = parts[0], parts[1], (parts[2] if len(parts) > 2 else "")
                    try:
                        rx = re.compile(re.sub(r"(?<!\\)([|+?(){}])", r"\\\1", pat) if "E" not in flags and "r" not in flags else pat,
                                        re.I if "i" in fl.lower() else 0)
                        ln = rx.sub(re.sub(r"\\(\d)", r"\\\1", rep).replace("&", r"\g<0>"), ln, count=0 if "g" in fl else 1)
                    except re.error:
                        ctx.emit("sed: -e expression #1: invalid regular expression")
                        return 1, ""
            if keep and "n" not in flags:
                result.append(ln)
        rendered = "".join(x + "\n" for x in result)
        if in_place and name != "(standard input)":
            fs_write(ctx, name, rendered)
        else:
            out += rendered
    return rc, out


def cmd_tr(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)

    def expand(s: str) -> str:
        s = s.replace("\\n", "\n").replace("\\t", "\t").replace("[:lower:]", "a-z").replace("[:upper:]", "A-Z").replace("[:digit:]", "0-9").replace("[:space:]", " \t\n")
        return re.sub(r"(.)-(.)", lambda m: "".join(chr(c) for c in range(ord(m.group(1)), ord(m.group(2)) + 1)), s)
    if "d" in flags and pos:
        drop = set(expand(pos[0]))
        return 0, "".join(c for c in stdin if c not in drop)
    if len(pos) >= 2:
        src, dst = expand(pos[0]), expand(pos[1])
        dst = (dst + dst[-1:] * len(src))[:len(src)] if dst else dst
        text = stdin.translate({ord(s): d for s, d in zip(src, dst)})
        if "s" in flags and dst:
            text = re.sub("([" + re.escape(dst) + "])\\1+", r"\1", text)
        return 0, text
    ctx.emit("tr: missing operand")
    return 1, ""


def cmd_cut(ctx, a, stdin):
    flags, vals, pos = _split_flags(a, with_arg="dfc")
    srcs, rc = _files_or_stdin(ctx, pos, stdin, "cut")
    delim = vals.get("d", "\t")
    out = ""
    for _n, text in srcs:
        for ln in text.splitlines():
            if "c" in vals:
                m = re.fullmatch(r"(\d*)-?(\d*)", vals["c"])
                lo, hi = (int(m.group(1) or 1), int(m.group(2) or len(ln))) if m else (1, len(ln))
                out += ln[lo - 1:hi] + "\n"
                continue
            cols = ln.split(delim)
            sel = []
            for part in vals.get("f", "1").split(","):
                if "-" in part:
                    lo, _, hi = part.partition("-")
                    sel += range(int(lo or 1), int(hi or len(cols)) + 1)
                elif part.isdigit():
                    sel.append(int(part))
            out += delim.join(cols[i - 1] for i in sel if 0 < i <= len(cols)) + "\n"
    return rc, out


def cmd_awk(ctx, a, stdin):
    flags, vals, pos = _split_flags(a, with_arg="F")
    if not pos:
        return 1, ""
    prog = pos.pop(0)
    m = re.fullmatch(r"\s*(?:/(.*?)/)?\s*\{\s*print\s*(.*?)\s*;?\s*\}\s*", prog)
    if not m:
        ctx.emit("awk: only `awk '{print $N}'` programs are available in this lab")
        return 2, ""
    pat, items = m.group(1), m.group(2)
    srcs, rc = _files_or_stdin(ctx, pos, stdin, "awk")
    out = ""
    sep = vals.get("F")
    for _n, text in srcs:
        for ln in text.splitlines():
            if pat and not re.search(pat, ln):
                continue
            cols = ln.split(sep) if sep else ln.split()
            vals_out = []
            for it in re.split(r"\s*,\s*|\s+(?=\$)", items) if items else ["$0"]:
                mm = re.fullmatch(r"\$(\d+|NF)", it.strip())
                if mm:
                    k = len(cols) if mm.group(1) == "NF" else int(mm.group(1))
                    vals_out.append(ln if k == 0 else cols[k - 1] if 0 < k <= len(cols) else "")
                else:
                    vals_out.append(it.strip().strip('"'))
            out += " ".join(vals_out) + "\n"
    return rc, out


def cmd_sort(ctx, a, stdin):
    flags, vals, pos = _split_flags(a, with_arg="k")
    srcs, rc = _files_or_stdin(ctx, pos, stdin, "sort")
    lines = [ln for _n, t in srcs for ln in t.splitlines()]
    if "n" in flags:
        lines.sort(key=lambda s: float(re.match(r"\s*(-?\d+(?:\.\d+)?)", s).group(1)) if re.match(r"\s*(-?\d+(?:\.\d+)?)", s) else 0.0)
    elif "V" in flags:
        lines.sort(key=lambda s: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)])
    else:
        lines.sort()
    if "r" in flags:
        lines.reverse()
    if "u" in flags:
        seen, uniq = set(), []
        for ln in lines:
            if ln not in seen:
                seen.add(ln)
                uniq.append(ln)
        lines = uniq
    return rc, "".join(x + "\n" for x in lines)


def cmd_uniq(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)
    srcs, rc = _files_or_stdin(ctx, pos, stdin, "uniq")
    out, prev, n = [], None, 0
    for ln in [x for _n, t in srcs for x in t.splitlines()]:
        if ln == prev:
            n += 1
        else:
            if prev is not None:
                out.append((n, prev))
            prev, n = ln, 1
    if prev is not None:
        out.append((n, prev))
    return rc, "".join((f"{c:7d} {ln}\n" if "c" in flags else f"{ln}\n") for c, ln in out)


def cmd_tee(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)
    for n in pos:
        redirect_write(ctx, n, stdin, ">>" if "a" in flags else ">")
    return 0, stdin


def cmd_basename(ctx, a, stdin):
    if not a:
        return 1, ""
    name = a[0].rstrip("/").rsplit("/", 1)[-1]
    if len(a) > 1 and name.endswith(a[1]):
        name = name[:-len(a[1])]
    return 0, name + "\n"


def cmd_dirname(ctx, a, stdin):
    p = (a[0] if a else "").rstrip("/")
    return 0, (p.rsplit("/", 1)[0] if "/" in p else ".") + "\n"


def cmd_date(ctx, a, stdin):
    import time
    from . import cicd_actions as A
    ts = A.BASE_TIME + int(ctx.state.get("clock", 0))
    t = time.gmtime(ts)
    fmt = next((x[1:] for x in a if x.startswith("+")), "%a %b %e %H:%M:%S UTC %Y")
    return 0, time.strftime(fmt.replace("%s", str(ts)), t) + "\n"


def cmd_unset(ctx, a, stdin):
    for n in a:
        ctx.env.pop(n, None)
    return 0, ""


def cmd_export(ctx, a, stdin):
    for item in a:
        if item.startswith("-"):
            continue
        k, eq, v = item.partition("=")
        if eq:
            ctx.env[k] = v
        else:
            ctx.env.setdefault(k, "")
    return 0, ""


def cmd_exit(ctx, a, stdin):
    from . import cicd_shell as S
    raise S.Abort(int(a[0]) if a and re.fullmatch(r"-?\d+", a[0]) else 0)


def cmd_which(ctx, a, stdin):
    from . import cicd_actions as A
    names = [x for x in a if not x.startswith("-")]
    if a[:1] == ["-v"]:
        names = a[1:]
    rc, out = 0, ""
    for n in names:
        if (n in A.COMMANDS and n not in ("[", ":")) or n in ctx.__dict__.get("package_bins", ()):
            out += f"/usr/bin/{n}\n"
        else:
            rc = 1
    return rc, out


def cmd_uname(ctx, a, stdin):
    return 0, ("Linux" if "-s" in a or not a else "Linux fv-az-1 6.8.0 x86_64") + ("\n" if True else "")


# ── test / [ / [[ ──────────────────────────────────────────────────────────────────────

def cmd_test(ctx, a, stdin):
    args = list(a)
    if args and args[-1] == "]":
        args = args[:-1]
    if args and args[0] == "[":
        args = args[1:]
    try:
        return (0 if _test_expr(ctx, args) else 1), ""
    except ValueError as exc:
        ctx.emit(f"bash: [: {exc}")
        return 2, ""


def _test_expr(ctx, a: list[str]) -> bool:
    if not a:
        return False
    for i, tok in enumerate(a):
        if tok in ("-o", "||") and i:
            return _test_expr(ctx, a[:i]) or _test_expr(ctx, a[i + 1:])
    for i, tok in enumerate(a):
        if tok in ("-a", "&&") and i:
            return _test_expr(ctx, a[:i]) and _test_expr(ctx, a[i + 1:])
    if a[0] == "!":
        return not _test_expr(ctx, a[1:])
    if a[0] == "(" and a[-1] == ")":
        return _test_expr(ctx, a[1:-1])
    if len(a) == 1:
        return bool(a[0])
    if len(a) == 2:
        op, v = a
        if op == "-n":
            return bool(v)
        if op == "-z":
            return not v
        if op == "-f":
            return _rel(ctx, v) in fs_all_paths(ctx)
        if op == "-d":
            return fs_isdir(ctx, v)
        if op in ("-e", "-r", "-w"):
            return fs_exists(ctx, v)
        if op == "-s":
            t = fs_read(ctx, v)
            return bool(t)
        if op == "-x":
            return fs_exists(ctx, v)
        raise ValueError(f"{op}: unary operator expected")
    if len(a) == 3:
        l, op, r = a
        if op in ("=", "==", "!="):
            if op == "!=":
                return l != r
            return l == r
        if op in ("-eq", "-ne", "-gt", "-lt", "-ge", "-le"):
            try:
                x, y = int(l), int(r)
            except ValueError:
                raise ValueError(f"{l if not l.lstrip('-').isdigit() else r}: integer expression expected")
            return {"-eq": x == y, "-ne": x != y, "-gt": x > y, "-lt": x < y, "-ge": x >= y, "-le": x <= y}[op]
        if op == "=~":
            return bool(re.search(r, l))
        if op in ("<", ">"):
            return (l < r) if op == "<" else (l > r)
    raise ValueError("too many arguments")


def cmd_dbl_bracket(ctx, a, stdin):
    args = list(a)
    if args and args[-1] == "]]":
        args = args[:-1]
    else:
        ctx.emit("bash: conditional binary operator expected")
        return 2, ""
    # [[ ]] does glob matching on the right side of == / != and regex on =~
    for i, tok in enumerate(args):
        if tok in ("==", "!=") and 0 < i < len(args) - 1 and i == 1 and len(args) == 3:
            m = fnmatch.fnmatchcase(args[0], args[2])
            return (0 if (m if tok == "==" else not m) else 1), ""
    try:
        return (0 if _test_expr(ctx, args) else 1), ""
    except ValueError as exc:
        ctx.emit(f"bash: {exc}")
        return 2, ""


# ── files ───────────────────────────────────────────────────────────────────────────────

def cmd_mkdir(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)
    for n in pos:
        p = _rel(ctx, n)
        if fs_exists(ctx, n) and "p" not in flags:
            ctx.emit(f"mkdir: cannot create directory '{n}': File exists")
            return 1, ""
        parent = p.rsplit("/", 1)[0] if "/" in p else ""
        if "p" not in flags and parent and not fs_isdir(ctx, parent):
            ctx.emit(f"mkdir: cannot create directory '{n}': No such file or directory")
            return 1, ""
        ctx.dirs.add(p)
    return 0, ""


def cmd_touch(ctx, a, stdin):
    for n in [x for x in a if not x.startswith("-")]:
        if fs_read(ctx, n) is None:
            fs_write(ctx, n, "")
    return 0, ""


def cmd_rm(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)
    for n in pos:
        p = _rel(ctx, n)
        if not fs_exists(ctx, n):
            if "f" not in flags:
                ctx.emit(f"rm: cannot remove '{n}': No such file or directory")
                return 1, ""
            continue
        if fs_isdir(ctx, n) and not ({"r", "R"} & flags):
            ctx.emit(f"rm: cannot remove '{n}': Is a directory")
            return 1, ""
        ctx.deleted.add(p)
        for k in [k for k in ctx.written if k == p or k.startswith(p + "/")]:
            del ctx.written[k]
        ctx.dirs.discard(p)
    return 0, ""


def cmd_cp(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)
    if len(pos) < 2:
        ctx.emit("cp: missing destination file operand")
        return 1, ""
    *srcs, dst = pos
    for s in srcs:
        sp = _rel(ctx, s)
        if fs_isdir(ctx, s):
            if not ({"r", "R", "a"} & flags):
                ctx.emit(f"cp: -r not specified; omitting directory '{s}'")
                return 1, ""
            base = dst.rstrip("/") + ("/" + sp.rsplit("/", 1)[-1] if fs_isdir(ctx, dst) else "")
            for p in sorted(fs_all_paths(ctx)):
                if p.startswith(sp + "/"):
                    fs_write(ctx, base + "/" + p[len(sp) + 1:], fs_read(ctx, "/home/runner/work/app/app/" + p) or "")
            continue
        t = fs_read(ctx, s)
        if t is None:
            ctx.emit(f"cp: cannot stat '{s}': No such file or directory")
            return 1, ""
        target = dst.rstrip("/") + "/" + s.rsplit("/", 1)[-1] if fs_isdir(ctx, dst) or dst.endswith("/") else dst
        fs_write(ctx, target, t)
    return 0, ""


def cmd_mv(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)
    rc, _ = cmd_cp(ctx, ["-r"] + pos, stdin)
    if rc:
        return rc, ""
    for s in pos[:-1]:
        cmd_rm(ctx, ["-rf", s], "")
    return 0, ""


def cmd_ls(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)
    out = ""
    for n in pos or ["."]:
        p = _rel(ctx, n)
        if not fs_exists(ctx, n):
            ctx.emit(f"ls: cannot access '{n}': No such file or directory")
            return 2, ""
        if not fs_isdir(ctx, n):
            out += n + "\n"
            continue
        prefix = p + "/" if p else ""
        names = sorted({x[len(prefix):].split("/")[0] for x in fs_all_paths(ctx) | fs_all_dirs(ctx) if x.startswith(prefix) and x != p})
        if "a" in flags:
            names = [".", ".."] + names
        out += ("\n".join(f"-rw-r--r-- 1 runner docker 1024 Oct 14 18:13 {x}" for x in names) if "l" in flags else "\n".join(names)) + "\n"
    return 0, out


def cmd_noop(ctx, a, stdin):
    return 0, ""


def cmd_sha256sum(ctx, a, stdin):
    import hashlib
    out = ""
    for n in [x for x in a if not x.startswith("-")] or [None]:
        t = stdin if n is None else fs_read(ctx, n)
        if t is None:
            ctx.emit(f"sha256sum: {n}: No such file or directory")
            return 1, ""
        out += hashlib.sha256(t.encode()).hexdigest() + ("  -" if n is None else f"  {n}") + "\n"
    return 0, out


def cmd_tar(ctx, a, stdin):
    flags, vals, pos = _split_flags(a, with_arg="fCT")
    archive = vals.get("f") or next((x for x in pos if x.endswith((".tgz", ".tar", ".gz", ".tar.gz"))), "")
    if "c" in flags or "czf" in "".join(a):
        members = [x for x in pos if x != archive]
        missing = [m for m in members if not fs_exists(ctx, m)]
        if missing:
            ctx.emit(f"tar: {missing[0]}: Cannot stat: No such file or directory\ntar: Exiting with failure status due to previous errors")
            return 2, ""
        fs_write(ctx, archive, "TAR:" + ",".join(members))
        return 0, ""
    if "x" in flags:
        t = fs_read(ctx, archive)
        if t is None:
            ctx.emit(f"tar: {archive}: Cannot open: No such file or directory\ntar: Error is not recoverable: exiting now")
            return 2, ""
        return 0, ""
    return 0, ""


def cmd_zip(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)
    if len(pos) < 2:
        ctx.emit("zip error: Nothing to do!")
        return 12, ""
    arch, *members = pos
    missing = [m for m in members if not fs_exists(ctx, m)]
    if missing:
        ctx.emit(f"\tzip warning: name not matched: {missing[0]}\n\nzip error: Nothing to do! ({arch})")
        return 12, ""
    fs_write(ctx, arch, "ZIP:" + ",".join(members))
    return 0, ""


# ── node / jq / package metadata ───────────────────────────────────────────────────────

def _json_path(obj, path: str):
    cur = obj
    for tok in re.findall(r"\.?([A-Za-z_][\w-]*|\[\d+\]|\[\])", path):
        if tok == "[]":
            return cur
        if tok.startswith("["):
            i = int(tok[1:-1])
            cur = cur[i] if isinstance(cur, list) and i < len(cur) else None
        else:
            cur = cur.get(tok) if isinstance(cur, dict) else None
        if cur is None:
            return None
    return cur


def cmd_jq(ctx, a, stdin):
    flags, _v, pos = _split_flags(a)
    if not pos:
        ctx.emit("Usage:\tjq [OPTIONS] FILTER [FILES...]")
        return 2, ""
    flt = pos.pop(0)
    srcs, rc = _files_or_stdin(ctx, pos, stdin, "jq")
    out = ""
    for _n, text in srcs:
        try:
            data = json.loads(text)
        except ValueError as exc:
            ctx.emit(f"jq: error (at <stdin>:0): Cannot parse input: {exc}")
            return 2, ""
        if re.fullmatch(r"\.", flt.strip()):
            val = data
        elif re.fullmatch(r"(\.[A-Za-z_][\w-]*|\[\d+\]|\.\[\d+\])+(\[\])?", flt.strip().replace("?", "")):
            val = _json_path(data, flt.strip())
        elif m := re.fullmatch(r"\.([A-Za-z_]\w*)\s*\|\s*length", flt.strip()):
            v = _json_path(data, "." + m.group(1))
            val = len(v) if v is not None else 0
        elif m := re.fullmatch(r"keys", flt.strip()):
            val = sorted(data) if isinstance(data, dict) else list(range(len(data)))
        else:
            ctx.emit(f"jq: error: filter '{flt}' is not supported by the lab's jq (paths like .a.b, .a[0], .a | length)")
            return 3, ""
        if "e" in flags and val in (None, False):
            return 1, "null\n" if val is None else "false\n"
        items = val if (flt.strip().endswith("[]") and isinstance(val, list)) else [val]
        for it in items:
            out += (str(it) if "r" in flags and isinstance(it, str) else json.dumps(it, indent=2 if isinstance(it, (dict, list)) else None)) + "\n" if it is not None or "r" not in flags else ("null\n")
    return rc, out


def cmd_node(ctx, a, stdin):
    flags, vals, pos = _split_flags(a, with_arg="pe")
    code = vals.get("p") or vals.get("e")
    if code is None:
        script = pos[0] if pos else ""
        t = fs_read(ctx, script) if script else None
        if t is None:
            ctx.emit(f"node:internal/modules/cjs/loader:1228\n  throw err;\n  ^\n\nError: Cannot find module '/home/runner/work/app/app/{script}'")
            return 1, ""
        ctx.emit(f"(the lab does not execute JavaScript: {script} was not run)")
        return 0, ""
    m = re.fullmatch(r"\s*require\(['\"]\.?/?([^'\"]+\.json)['\"]\)((?:\.[A-Za-z_]\w*|\[['\"]?[\w-]+['\"]?\])*)\s*", code)
    if m:
        t = fs_read(ctx, m.group(1))
        if t is None:
            ctx.emit(f"Error: Cannot find module './{m.group(1)}'")
            return 1, ""
        try:
            data = json.loads(t)
        except ValueError:
            ctx.emit("SyntaxError: Unexpected token in JSON")
            return 1, ""
        path = re.sub(r"\[['\"]?([\w-]+)['\"]?\]", r".\1", m.group(2))
        val = _json_path(data, path) if path else data
        if "p" in vals:
            return 0, (val if isinstance(val, str) else "undefined" if val is None else json.dumps(val)) + "\n"
        return 0, ""
    if "p" in vals and re.fullmatch(r"\s*process\.version\s*", code):
        return 0, f"v{ctx.node_version or '20'}.0.0\n"
    ctx.emit("node: only `node -p \"require('./file.json').key\"` and `node -p process.version` are available in this lab")
    return 1, ""


def cmd_npx(ctx, a, stdin):
    from . import cicd_actions as A
    rest = [x for x in a if x not in ("--yes", "-y", "--no-install")]
    if rest and rest[0] in ("jest", "vitest"):
        return A._cmd_npm(ctx, ["test", "--"] + rest[1:], stdin)
    ctx.emit(f"npx: '{rest[0] if rest else ''}' is not available in this lab")
    return 1, ""


def cmd_python(ctx, a, stdin):
    ctx.emit("python: the lab runner does not execute Python; use shell commands, npm or the supported actions")
    return 127, ""


# ── git ─────────────────────────────────────────────────────────────────────────────────

def _ancestors(r: dict, sha: str) -> list[str]:
    out = []
    while sha and sha in r["commits"] and len(out) < 500:
        out.append(sha)
        sha = r["commits"][sha]["parent"]
    return out


def cmd_git(ctx, a, stdin):
    from . import cicd_actions as A
    r = ctx.state["repo"]
    sub = a[0] if a else ""
    rest = a[1:]
    if sub in ("config", "fetch", "pull", "checkout", "switch", "add", "reset", "remote", "submodule", "clean", "stash"):
        if sub == "fetch" and not ctx.checked_out:
            ctx.emit("fatal: not a git repository (or any of the parent directories): .git")
            return 128, ""
        if sub == "config" and "--get" in rest:
            return 1, ""
        return 0, ""
    if sub in ("rev-parse", "describe", "log", "tag", "status", "diff", "push", "commit", "show", "rev-list") and not ctx.checked_out:
        ctx.emit("fatal: not a git repository (or any of the parent directories): .git\n(add an actions/checkout step first)")
        return 128, ""
    if sub == "rev-parse":
        flags, _v, pos = _split_flags(rest)
        ref = pos[0] if pos else "HEAD"
        if "abbrev-ref" in flags or "abbrev-ref" in _v or "--abbrev-ref" in rest:
            return 0, ctx.branch + "\n"
        sha = ctx.sha if ref == "HEAD" else A.resolve_ref(ctx, ref)
        if not sha:
            ctx.emit(f"fatal: ambiguous argument '{ref}': unknown revision or path not in the working tree.")
            return 128, ""
        return 0, (sha[:7] if "short" in flags or any(x.startswith("--short") for x in rest) else A.full_sha(sha)) + "\n"
    if sub == "describe":
        tags = {**r.get("tags", {}), **getattr(ctx, "local_tags", {})}
        anc = _ancestors(r, ctx.sha)
        by_commit: dict[str, list[str]] = {}
        for t, s in tags.items():
            by_commit.setdefault(s, []).append(t)
        for dist, s in enumerate(anc):
            if s in by_commit:
                name = sorted(by_commit[s], key=lambda x: [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", x)])[-1]
                if "--abbrev=0" in rest or dist == 0:
                    return 0, name + "\n"
                return 0, f"{name}-{dist}-g{ctx.sha[:7]}\n"
        if "--always" in rest:
            return 0, ctx.sha[:7] + "\n"
        ctx.emit("fatal: No names found, cannot describe anything.")
        return 128, ""
    if sub == "log":
        n = 1
        for x in rest:
            if re.fullmatch(r"-\d+", x):
                n = int(x[1:])
        fmt = next((x.split("=", 1)[1] for x in rest if x.startswith(("--pretty=", "--format="))), "%H %s")
        fmt = fmt.removeprefix("format:").removeprefix("tformat:")
        out = ""
        for s in _ancestors(r, ctx.sha)[:n]:
            c = r["commits"][s]
            out += (fmt.replace("%H", A.full_sha(s)).replace("%h", s).replace("%s", c["message"]).replace("%an", c["author"])
                    .replace("%ae", c["author"] + "@users.noreply.github.com").replace("%cn", c["author"])) + "\n"
        return 0, out
    if sub == "tag":
        flags, _v, pos = _split_flags(rest, with_arg="m")
        local = ctx.__dict__.setdefault("local_tags", {})
        if not pos or "l" in flags:
            names = sorted({**r.get("tags", {}), **local})
            return 0, "".join(x + "\n" for x in names)
        name = pos[0]
        if name in r.get("tags", {}) or name in local:
            ctx.emit(f"fatal: tag '{name}' already exists")
            return 128, ""
        local[name] = ctx.sha
        return 0, ""
    if sub == "status":
        return 0, ("" if "--porcelain" in rest or "-s" in rest else "On branch " + ctx.branch + "\nnothing to commit, working tree clean\n")
    if sub == "diff":
        return 0, ""
    if sub == "rev-list":
        return 0, str(len(_ancestors(r, ctx.sha))) + "\n" if "--count" in rest else "".join(A.full_sha(s) + "\n" for s in _ancestors(r, ctx.sha)[:10])
    if sub == "show":
        c = r["commits"].get(ctx.sha, {})
        return 0, f"commit {A.full_sha(ctx.sha)}\nAuthor: {c.get('author', '')}\n\n    {c.get('message', '')}\n"
    if sub == "commit":
        ctx.emit("nothing to commit, working tree clean")
        return 1, ""
    if sub == "push":
        return A.git_push(ctx, rest)
    ctx.emit(f"git: unsupported command '{sub}' in this lab")
    return 1, ""


# ── gh ──────────────────────────────────────────────────────────────────────────────────

def cmd_gh(ctx, a, stdin):
    if not (ctx.env.get("GH_TOKEN") or ctx.env.get("GITHUB_TOKEN")):
        ctx.emit("gh: To use GitHub CLI in a GitHub Actions workflow, set the GH_TOKEN environment variable. Example:\n"
                 "  env:\n    GH_TOKEN: ${{ github.token }}")
        return 4, ""
    r = ctx.state["repo"]
    group, sub = (a[0] if a else ""), (a[1] if len(a) > 1 else "")
    if group == "release" and sub == "create":
        flags, vals, pos = _split_flags(a[2:], with_arg="tnF")
        if not pos:
            ctx.emit("gh: tag required")
            return 1, ""
        if ctx.perms.get("contents") != "write":
            ctx.emit(f"HTTP 403: Resource not accessible by integration (https://api.github.com/repos/{r['name']}/releases)")
            return 1, ""
        tag = pos[0]
        for asset in pos[1:]:
            if fs_read(ctx, asset.split("#")[0]) is None:
                ctx.emit(f"open {asset}: no such file or directory")
                return 1, ""
        rel = ctx.state.setdefault("releases", [])
        if any(x["tag"] == tag for x in rel):
            ctx.emit(f"HTTP 422: Validation Failed (https://api.github.com/repos/{r['name']}/releases)\nrelease.tag_name already exists")
            return 1, ""
        created_tag = tag not in r.setdefault("tags", {})
        if created_tag:
            r["tags"][tag] = ctx.sha
        rel.append({"tag": tag, "title": vals.get("title") or vals.get("t") or tag, "sha": r["tags"][tag], "by": ctx.run.get("actor", ""),
                    "run_id": ctx.run["id"], "assets": [p for p in pos[1:]], "notes": bool({"generate-notes"} & flags)})
        ctx.run.setdefault("meta", {}).setdefault("releases", []).append(tag)
        ctx.emit(f"https://github.com/{r['name']}/releases/tag/{tag}")
        return 0, ""
    if group == "release" and sub == "list":
        return 0, "".join(f"{x['title']}\tLatest\t{x['tag']}\n" for x in ctx.state.get("releases", []))
    ctx.emit(f"gh: unsupported command '{group} {sub}' in this lab")
    return 1, ""


def cmd_seq(ctx, a, stdin):
    nums = [x for x in a if re.fullmatch(r"-?\d+", x)]
    if not nums:
        ctx.emit("seq: missing operand")
        return 1, ""
    vals = [int(x) for x in nums]
    lo, step, hi = (1, 1, vals[0]) if len(vals) == 1 else (vals[0], 1, vals[1]) if len(vals) == 2 else (vals[0], vals[1], vals[2])
    if step == 0:
        ctx.emit("seq: invalid Zero increment value: '0'")
        return 1, ""
    out = []
    n = lo
    while (n <= hi if step > 0 else n >= hi) and len(out) < 1000:
        out.append(str(n))
        n += step
    return 0, "".join(x + "\n" for x in out)


COMMANDS = {
    "seq": cmd_seq, "echo": cmd_echo, "printf": cmd_printf, "cat": cmd_cat, "head": cmd_head, "tail": cmd_tail, "wc": cmd_wc, "grep": cmd_grep,
    "egrep": lambda c, a, s: cmd_grep(c, ["-E"] + a, s), "fgrep": lambda c, a, s: cmd_grep(c, ["-F"] + a, s),
    "sed": cmd_sed, "tr": cmd_tr, "cut": cmd_cut, "awk": cmd_awk, "sort": cmd_sort, "uniq": cmd_uniq, "tee": cmd_tee,
    "basename": cmd_basename, "dirname": cmd_dirname, "date": cmd_date, "unset": cmd_unset, "export": cmd_export, "exit": cmd_exit,
    "which": cmd_which, "command": cmd_which, "uname": cmd_uname, "test": cmd_test, "[": cmd_test, "[[": cmd_dbl_bracket,
    "mkdir": cmd_mkdir, "touch": cmd_touch, "rm": cmd_rm, "cp": cmd_cp, "mv": cmd_mv, "ls": cmd_ls, "sha256sum": cmd_sha256sum,
    "chmod": cmd_noop, "chown": cmd_noop, "ln": cmd_noop, "trap": cmd_noop, "wait": cmd_noop, "umask": cmd_noop, "hash": cmd_noop,
    "source": lambda c, a, s: (c.emit("bash: source is not supported by the lab runner") or 1, ""),
    "tar": cmd_tar, "zip": cmd_zip, "jq": cmd_jq, "node": cmd_node, "npx": cmd_npx, "python": cmd_python, "python3": cmd_python,
    "git": cmd_git, "gh": cmd_gh,
    "whoami": lambda c, a, s: (0, "runner\n"), "id": lambda c, a, s: (0, "uid=1001(runner) gid=118(docker)\n"),
    "hostname": lambda c, a, s: (0, "fv-az-1\n"), "nproc": lambda c, a, s: (0, "4\n"),
    "yes": lambda c, a, s: (0, "y\n"), "sync": cmd_noop, "xargs": lambda c, a, s: (c.emit("xargs: not available in this lab") or 127, ""),
}
