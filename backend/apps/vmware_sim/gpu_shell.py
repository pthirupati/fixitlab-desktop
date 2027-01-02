"""A small bash-like shell over the GPU node state: quoting, `$VAR`, `$(...)`, pipes, redirects, `;` `&&` `||`, and the
coreutils a GPU operator types. Domain commands (nvidia-smi, docker, kubectl, systemctl, vllm ...) register themselves in
`COMMANDS` from gpu_cli / gpu_ops. Anything unknown answers `command not found`; nothing is pretended.
"""

from __future__ import annotations

import fnmatch
import ast
import operator
import re
import shlex
import time

from . import gpu_model as M


class R:
    """Result of one command: stdout, stderr, exit status."""
    __slots__ = ("out", "err", "code")

    def __init__(self, out: str = "", err: str = "", code: int = 0) -> None:
        self.out, self.err, self.code = out, err, code


def ok(text: str = "") -> R:
    return R(text if text == "" or text.endswith("\n") else text + "\n")


def fail(text: str, code: int = 1) -> R:
    return R("", text if text.endswith("\n") else text + "\n", code)


COMMANDS: dict = {}
INSTALLED: list = []  # fn(S, argv) -> R or None: what installed and removed packages change about a command
MAX_OUT = 60000


def cmd(*names):
    def deco(fn):
        for n in names:
            COMMANDS[n] = fn
        return fn
    return deco


BASE_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "USER": "root",
            "SHELL": "/bin/bash", "LANG": "C.UTF-8"}


def env_of(S: dict, extra: dict | None = None) -> dict:
    e = dict(BASE_ENV)
    e["HOSTNAME"] = S["host"]["name"]
    e["PWD"] = S["cwd"]
    e.update(S["env"])
    if extra:
        e.update(extra)
    return e


# ── paths and files ─────────────────────────────────────────────────────────────────────────────────────────────────────
def norm(S: dict, p: str) -> str:
    if p.startswith("~"):
        p = "/root" + p[1:]
    if not p.startswith("/"):
        p = S["cwd"].rstrip("/") + "/" + p
    out: list[str] = []
    for part in p.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if out:
                out.pop()
        else:
            out.append(part)
    return "/" + "/".join(out)


def is_dir(S: dict, p: str) -> bool:
    return p == "/" or p in S["dirs"] or any(f.startswith(p.rstrip("/") + "/") for f in S["fs"])


def listdir(S: dict, p: str) -> list[str]:
    pre = p.rstrip("/") + "/"
    names = set()
    for f in list(S["fs"]) + list(S["dirs"]):
        if f.startswith(pre) and f != p:
            names.add(f[len(pre):].split("/")[0])
    return sorted(n for n in names if n)


def read_file(S: dict, p: str) -> str | None:
    n = S["fs"].get(norm(S, p))
    return None if n is None else n["c"]


def write_file(S: dict, p: str, content: str, append: bool = False) -> str | None:
    full = norm(S, p)
    if is_dir(S, full) and full not in S["fs"]:
        return f"bash: {p}: Is a directory"
    parent = full.rsplit("/", 1)[0] or "/"
    if not is_dir(S, parent):
        return f"bash: {p}: No such file or directory"
    n = S["fs"].get(full)
    if n is None:
        M.put_file(S, full, "")
        S["fs"][full]["c"] = ""
        n = S["fs"][full]
    n["c"] = (n["c"] + content) if append else content
    M.note(S, "write", full)
    return None


def mode_str(mode: str, d: bool = False) -> str:
    v = int(mode, 8)
    s = ""
    for shift in (6, 3, 0):
        b = (v >> shift) & 7
        s += ("r" if b & 4 else "-") + ("w" if b & 2 else "-") + ("x" if b & 1 else "-")
    return ("d" if d else "-") + s


def stamp(S: dict) -> str:
    return time.strftime("%b %d %H:%M", time.gmtime(S["clock"] - 86400 * 3))


# ── parsing ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def arithmetic(expr: str, env: dict) -> int | None:
    """Integer $(( )) with + - * / % and brackets; None for anything else."""
    expr = re.sub(r"\$?\b([A-Za-z_]\w*)", lambda m: env.get(m.group(1)) or "0", expr)
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: lambda a, b: int(a / b),
           ast.Mod: lambda a, b: a - b * int(a / b), ast.USub: operator.neg, ast.UAdd: operator.pos}

    def walk(node) -> int:
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.BinOp):
            return ops[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp):
            return ops[type(node.op)](walk(node.operand))
        raise ValueError

    try:
        return walk(ast.parse(expr.strip(), mode="eval").body) if len(expr) < 200 else None
    except (SyntaxError, ValueError, KeyError, ZeroDivisionError, RecursionError, OverflowError):
        return None


def expand_vars(S: dict, line: str, env: dict, depth: int) -> str:
    out, i, sq = [], 0, False
    while i < len(line):
        c = line[i]
        if c == "'":
            sq = not sq
            out.append(c)
        elif c == "$" and not sq:
            if line.startswith("$((", i):
                j = line.find("))", i + 3)
                value = None if j < 0 else arithmetic(line[i + 3:j], env)
                if value is not None:
                    out.append(str(value))
                    i = j + 2
                    continue
            if line.startswith("$(", i):
                j, lvl = i + 2, 1
                while j < len(line) and lvl:
                    lvl += {"(": 1, ")": -1}.get(line[j], 0)
                    j += 1
                inner = line[i + 2:j - 1]
                res = run_line(S, inner, depth + 1, record=False)
                out.append(" ".join(res["out"].split()))
                i = j
                continue
            m = re.match(r"\$\{(\w+)\}|\$(\w+|\?)", line[i:])
            if m:
                name = m.group(1) or m.group(2)
                out.append(str(S.get("last", 0)) if name == "?" else env.get(name, ""))
                i += m.end()
                continue
            out.append(c)
        else:
            out.append(c)
        i += 1
    return "".join(out)


def tokenize(line: str) -> list[str]:
    lex = shlex.shlex(line, posix=True, punctuation_chars=";&|<>")
    lex.whitespace_split = True
    return list(lex)


def split_commands(tokens: list[str]) -> list[tuple[str, list[list[str]]]]:
    """[(connector, [pipeline stage tokens...])]; connector is how this command is joined to the previous one."""
    cmds, cur, stages, conn = [], [], [], ";"
    for t in tokens:
        if t in (";", "&&", "||", "&"):
            if cur:
                stages.append(cur)
            if stages:
                cmds.append((conn, stages))
            cur, stages, conn = [], [], ";" if t == "&" else t
        elif t == "|":
            stages.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        stages.append(cur)
    if stages:
        cmds.append((conn, stages))
    return cmds


def run_stage(S: dict, words: list[str], stdin: str, env: dict, final: bool) -> R:
    # redirections
    out_file = out_app = None
    err_null = err_to_out = False
    in_file = None
    argv: list[str] = []
    i = 0
    while i < len(words):
        w = words[i]
        if w in (">", ">>") and i + 1 < len(words):
            out_file, out_app = words[i + 1], w == ">>"
            i += 2
        elif w == "2" and i + 2 < len(words) and words[i + 1] in (">", ">>"):
            if words[i + 2] == "/dev/null":
                err_null = True
            i += 3
        elif w == "2" and i + 3 < len(words) and words[i + 1] == ">" and words[i + 2] == "&" and words[i + 3] == "1":
            err_to_out = True
            i += 4
        elif w == "<" and i + 1 < len(words):
            in_file = words[i + 1]
            i += 2
        elif w == "&" or (w == ">&" and i + 1 < len(words)):
            err_to_out = err_to_out or w == ">&"
            i += 2 if w == ">&" else 1
        else:
            argv.append(w)
            i += 1
    if in_file:
        stdin = read_file(S, in_file) or ""
    # VAR=value prefixes
    local: dict = {}
    while argv and re.match(r"^[A-Za-z_]\w*=", argv[0]):
        k, _, v = argv.pop(0).partition("=")
        local[k] = v
    if not argv:
        S["env"].update(local)
        return R()
    name, args = argv[0], argv[1:]
    if name == "sudo":
        while args and args[0].startswith("-"):
            args = args[1:]
        if not args:
            return fail("usage: sudo command")
        return run_stage(S, args, stdin, env, final)
    fn = COMMANDS.get(name.split("/")[-1]) if "/" not in name or name.startswith(("/usr/", "/bin/", "/sbin/", "/usr/local/")) else None
    if fn is None and "/" in name:
        fn = COMMANDS.get("__script__")
    for check in INSTALLED:
        taken = check(S, argv)
        if taken is not None:
            fn = lambda *_a, _r=taken: _r  # noqa: E731
    if fn is None:
        res = fail(f"bash: {name}: command not found", 127)
    else:
        try:
            res = fn(S, args if fn is not COMMANDS.get("__script__") else argv, stdin, {**env, **local})
        except SystemExit:
            res = fail("command aborted")
    if err_to_out:
        res = R(res.out + res.err, "", res.code)
    if err_null:
        res = R(res.out, "", res.code)
    if out_file:
        if out_file == "/dev/null":
            res = R("", res.err, res.code)
        else:
            e = write_file(S, out_file, res.out, out_app)
            res = R("", res.err + (e + "\n" if e else ""), res.code if not e else 1)
    return res


def run_line(S: dict, line: str, depth: int = 0, record: bool = True) -> dict:
    """Run one typed line. Returns {"out": combined text, "exit": code}."""
    line = (line or "").strip()
    if not line:
        return {"out": "", "exit": 0}
    if depth > 3:
        return {"out": "bash: command substitution nested too deep", "exit": 1}
    if record:
        S["history"].append(line)
        del S["history"][:-200]
        M.advance(S, 2)
    env = env_of(S)
    try:
        expanded = expand_vars(S, line, env, depth)
        cmds = split_commands(tokenize(expanded))
    except ValueError:
        return {"out": "bash: unexpected EOF while looking for matching quote", "exit": 2}
    buf: list[str] = []
    code = 0
    was_off = bool(S.get("powered_off"))
    for conn, stages in cmds:
        if S.get("powered_off") and not was_off:
            break  # the machine went off under this line: the rest of it never runs
        if conn == "&&" and code != 0:
            continue
        if conn == "||" and code == 0:
            continue
        data, res = "", R()
        for n, st in enumerate(stages):
            res = run_stage(S, st, data, env_of(S), n == len(stages) - 1)
            if res.err:
                buf.append(res.err.rstrip("\n"))
            data = res.out
        if data:
            buf.append(data.rstrip("\n"))
        code = res.code
        S["last"] = code
    text = "\n".join(b for b in buf if b != "")
    if len(text) > MAX_OUT:
        text = text[:MAX_OUT] + "\n... output truncated"
    return {"out": text, "exit": code}


# ── coreutils ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def flags_and_args(args: list[str], valued: str = "") -> tuple[set, dict, list[str]]:
    fl, val, pos = set(), {}, []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            pos += args[i + 1:]
            break
        if a.startswith("--"):
            fl.add(a)
            i += 1
        elif a.startswith("-") and len(a) > 1 and not a[1:].isdigit():
            for k, ch in enumerate(a[1:]):
                if ch in valued:
                    rest = a[2 + k:]
                    if rest:
                        val[ch] = rest
                    elif i + 1 < len(args):
                        i += 1
                        val[ch] = args[i]
                    break
                fl.add(ch)
            i += 1
        else:
            pos.append(a)
            i += 1
    return fl, val, pos


@cmd("echo")
def c_echo(S, args, stdin, env):
    nl = True
    if args and args[0] == "-n":
        nl, args = False, args[1:]
    text = " ".join(args)
    if args and args[0] == "-e":
        text = " ".join(args[1:]).encode().decode("unicode_escape")
    return R(text + ("\n" if nl else ""))


@cmd("printf")
def c_printf(S, args, stdin, env):
    if not args:
        return fail("printf: usage: printf format [arguments]")
    fmt, rest = args[0].encode().decode("unicode_escape"), list(args[1:])
    out = re.sub(r"%[sd]", lambda m: str(rest.pop(0)) if rest else "", fmt)
    return R(out)


@cmd("true", ":")
def c_true(S, args, stdin, env):
    return R()


@cmd("false")
def c_false(S, args, stdin, env):
    return R("", "", 1)


@cmd("clear", "cd", "history", "export", "unset", "source", ".", "alias", "set", "umask")
def _noop(S, args, stdin, env):
    return R()


def _builtin_cd(S, args, stdin, env):
    tgt = norm(S, args[0] if args else "/root")
    if not is_dir(S, tgt):
        return fail(f"bash: cd: {args[0] if args else ''}: No such file or directory")
    S["cwd"] = tgt
    return R()


COMMANDS["cd"] = _builtin_cd


def _builtin_export(S, args, stdin, env):
    for a in args:
        if "=" in a:
            k, _, v = a.partition("=")
            S["env"][k] = v
        elif a not in S["env"] and a in env:
            S["env"][a] = env[a]
    if not args:
        return ok("\n".join(f"declare -x {k}=\"{v}\"" for k, v in sorted(env_of(S).items())))
    return R()


COMMANDS["export"] = _builtin_export


def _builtin_unset(S, args, stdin, env):
    for a in args:
        S["env"].pop(a, None)
    return R()


COMMANDS["unset"] = _builtin_unset


def _builtin_history(S, args, stdin, env):
    return ok("\n".join(f"{i + 1:>5}  {h}" for i, h in enumerate(S["history"][-50:])))


COMMANDS["history"] = _builtin_history


def _source(S, args, stdin, env):
    if not args:
        return fail("bash: source: filename argument required")
    txt = read_file(S, args[0])
    if txt is None:
        return fail(f"bash: {args[0]}: No such file or directory")
    for ln in txt.splitlines():
        ln = ln.strip()
        m = re.match(r"^(?:export\s+)?([A-Za-z_]\w*)=(.*)$", ln)
        if m:
            S["env"][m.group(1)] = m.group(2).strip().strip("'\"")
    M.note(S, "source", norm(S, args[0]))
    return R()


COMMANDS["source"] = COMMANDS["."] = _source


@cmd("env", "printenv")
def c_env(S, args, stdin, env):
    e = env_of(S)
    if args and "=" not in args[0]:
        v = e.get(args[0])
        return ok(v) if v is not None else R("", "", 1)
    return ok("\n".join(f"{k}={v}" for k, v in sorted(e.items())))


@cmd("pwd")
def c_pwd(S, args, stdin, env):
    return ok(S["cwd"])


@cmd("whoami")
def c_whoami(S, args, stdin, env):
    return ok("root")


@cmd("id")
def c_id(S, args, stdin, env):
    return ok("uid=0(root) gid=0(root) groups=0(root)")


@cmd("hostname")
def c_hostname(S, args, stdin, env):
    return ok(S["host"]["name"])


@cmd("uname")
def c_uname(S, args, stdin, env):
    k = S["host"]["kernel"]
    if "-r" in args:
        return ok(k)
    if "-a" in args:
        return ok(f"Linux {S['host']['name']} {k} #107-Ubuntu SMP x86_64 x86_64 x86_64 GNU/Linux")
    return ok("Linux")


@cmd("date")
def c_date(S, args, stdin, env):
    return ok(time.strftime("%a %b %d %H:%M:%S UTC %Y", time.gmtime(S["clock"])))


def uptime_s(S: dict) -> int:
    return S["uptime0"] + (S["clock"] - M.BASE_CLOCK)


@cmd("uptime")
def c_uptime(S, args, stdin, env):
    u = uptime_s(S)
    if "-p" in args:
        return ok(f"up {u // 86400} days, {u % 86400 // 3600} hours, {u % 3600 // 60} minutes")
    return ok(f" {time.strftime('%H:%M:%S', time.gmtime(S['clock']))} up {u // 86400} days, {u % 86400 // 3600}:{u % 3600 // 60:02d},  1 user,  load average: 0.31, 0.38, 0.42")


@cmd("sleep")
def c_sleep(S, args, stdin, env):
    try:
        M.advance(S, int(float(args[0])))
    except (IndexError, ValueError):
        return fail("sleep: missing operand")
    return R()


@cmd("ls")
def c_ls(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    out: list[str] = []
    for t in pos or ["."]:
        p = norm(S, t)
        if p in S["fs"]:
            names, base = [p.rsplit("/", 1)[1]], p.rsplit("/", 1)[0]
        elif is_dir(S, p):
            names, base = listdir(S, p), p
            if len(pos) > 1:
                out.append(f"{t}:")
        else:
            return fail(f"ls: cannot access '{t}': No such file or directory", 2)
        if "l" in fl:
            out.append(f"total {len(names) * 4}")
        for n in names:
            full = (base.rstrip("/") + "/" + n)
            f = S["fs"].get(full)
            if "l" in fl:
                own = (f["o"] if f else "root:root").replace(":", " ")
                out.append(f"{mode_str(f['m'] if f else '0755', f is None)} 1 {own} {len(f['c']) if f else 4096:>6} {stamp(S)} {n}")
            else:
                out.append(n)
    return ok("\n".join(out)) if "l" in fl or "1" in fl else ok("  ".join(out) if out else "")


@cmd("cat")
def c_cat(S, args, stdin, env):
    if not args:
        return R(stdin)
    out, err, code = [], [], 0
    for a in args:
        t = read_file(S, a)
        if t is None:
            err.append(f"cat: {a}: " + ("Is a directory" if is_dir(S, norm(S, a)) else "No such file or directory"))
            code = 1
        else:
            out.append(t)
            M.note(S, "cat", norm(S, a))
    return R("".join(out), "\n".join(err) + ("\n" if err else ""), code)


def _lines(text: str) -> list[str]:
    return text.splitlines()


@cmd("head", "tail")
def c_head_tail(S, args, stdin, env):
    raise NotImplementedError


def _head_tail(which):
    def fn(S, args, stdin, env):
        n, files, i = 10, [], 0
        while i < len(args):
            a = args[i]
            if a == "-n" and i + 1 < len(args):
                n, i = int(args[i + 1].lstrip("+")), i + 2
                continue
            if re.fullmatch(r"-\d+", a):
                n = int(a[1:])
            elif a.startswith("-n") and a[2:].isdigit():
                n = int(a[2:])
            else:
                files.append(a)
            i += 1
        text = stdin
        if files:
            text = read_file(S, files[0])
            if text is None:
                return fail(f"{which}: cannot open '{files[0]}' for reading: No such file or directory")
        ls = _lines(text)
        return ok("\n".join(ls[:n] if which == "head" else ls[-n:]))
    return fn


COMMANDS["head"], COMMANDS["tail"] = _head_tail("head"), _head_tail("tail")


@cmd("grep", "egrep", "fgrep")
def c_grep(S, args, stdin, env):
    fl, val, pos = flags_and_args(args, "e")
    pats = [val["e"]] if "e" in val else pos[:1]
    files = pos if "e" in val else pos[1:]
    if not pats:
        return fail("Usage: grep [OPTION]... PATTERNS [FILE]...", 2)
    flags = re.I if "i" in fl else 0
    try:
        rx = re.compile("|".join(re.escape(p) if "F" in fl else p for p in pats), flags)
    except re.error:
        return fail("grep: Unmatched ( or \\(", 2)
    srcs: list[tuple[str, str]] = []
    if files:
        for f in files:
            p = norm(S, f)
            if p in S["fs"]:
                srcs.append((f, S["fs"][p]["c"]))
            elif is_dir(S, p) and ("r" in fl or "R" in fl):
                srcs += [(k, v["c"]) for k, v in sorted(S["fs"].items()) if k.startswith(p.rstrip("/") + "/")]
            else:
                return fail(f"grep: {f}: No such file or directory", 2)
    else:
        srcs = [("", stdin)]
    out, hits = [], 0
    multi = len(srcs) > 1
    for name, text in srcs:
        for n, ln in enumerate(_lines(text), 1):
            if bool(rx.search(ln)) != ("v" in fl):
                hits += 1
                if "q" not in fl and "c" not in fl and "l" not in fl:
                    out.append((f"{name}:" if multi else "") + (f"{n}:" if "n" in fl else "") + ln)
        if "l" in fl and hits:
            out.append(name)
    if "c" in fl:
        return R(f"{hits}\n", "", 0 if hits else 1)
    return R(("\n".join(out) + "\n") if out else "", "", 0 if hits else 1)


@cmd("wc")
def c_wc(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    text = read_file(S, pos[0]) if pos else stdin
    if text is None:
        return fail(f"wc: {pos[0]}: No such file or directory")
    if "l" in fl:
        return ok(str(len(_lines(text))))
    return ok(f"{len(_lines(text))} {len(text.split())} {len(text)}")


@cmd("sort")
def c_sort(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    ls = _lines(read_file(S, pos[0]) if pos else stdin)
    if "n" in fl:
        ls.sort(key=lambda s: float((re.findall(r"-?\d+\.?\d*", s) or ["0"])[0]))
    else:
        ls.sort()
    if "r" in fl:
        ls.reverse()
    if "u" in fl:
        ls = list(dict.fromkeys(ls))
    return ok("\n".join(ls))


@cmd("uniq")
def c_uniq(S, args, stdin, env):
    out, prev = [], None
    for ln in _lines(stdin):
        if ln != prev:
            out.append(ln)
        prev = ln
    return ok("\n".join(out))


@cmd("cut")
def c_cut(S, args, stdin, env):
    fl, val, pos = flags_and_args(args, "df")
    d, f = val.get("d", "\t"), int(val.get("f", "1").split(",")[0])
    text = read_file(S, pos[0]) if pos else stdin
    return ok("\n".join((ln.split(d) + [""] * f)[f - 1] for ln in _lines(text)))


@cmd("awk")
def c_awk(S, args, stdin, env):
    sep, prog, files = None, "", []
    i = 0
    while i < len(args):
        if args[i] == "-F" and i + 1 < len(args):
            sep, i = args[i + 1], i + 2
        elif args[i].startswith("-F"):
            sep, i = args[i][2:], i + 1
        elif not prog:
            prog, i = args[i], i + 1
        else:
            files.append(args[i])
            i += 1
    m = re.fullmatch(r"\s*(?:/(.*?)/\s*)?\{\s*print\s*(.*?)\s*\}\s*", prog)
    if not m:
        return fail("awk: this lab shell supports only '/regex/ {print $N, $M}' programs")
    text = read_file(S, files[0]) if files else stdin
    out = []
    for ln in _lines(text):
        if m.group(1) and not re.search(m.group(1), ln):
            continue
        fields = ln.split(sep) if sep else ln.split()
        exprs = [e.strip() for e in m.group(2).split(",")] if m.group(2) else ["$0"]
        vals = []
        for e in exprs:
            mm = re.fullmatch(r"\$(\d+|NF)", e)
            if mm:
                k = mm.group(1)
                vals.append(ln if k == "0" else (fields[-1] if k == "NF" and fields else (fields[int(k) - 1] if k != "NF" and int(k) <= len(fields) else "")))
            else:
                vals.append(e.strip('"'))
        out.append(" ".join(vals))
    return ok("\n".join(out))


@cmd("sed")
def c_sed(S, args, stdin, env):
    fl, _, pos = flags_and_args(args, "e")
    if not pos:
        return fail("Usage: sed [OPTION]... {script} [input-file]...")
    script, files = pos[0], pos[1:]
    m = re.fullmatch(r"s(.)(.*?)(?<!\\)\1(.*?)(?<!\\)\1([gp]*)", script)
    pr = re.fullmatch(r"(\d+)p", script)
    dl = re.fullmatch(r"/(.*)/d", script)
    if not m and not pr and not dl:
        return fail("sed: this lab shell supports only 's/old/new/[g]', '/regex/d' and 'Np'")

    def apply(text: str) -> str:
        if dl:
            return "\n".join(ln for ln in _lines(text) if not re.search(dl.group(1), ln)) + "\n"
        if pr:
            ls = _lines(text)
            k = int(pr.group(1))
            return ls[k - 1] if k <= len(ls) else ""
        pat, rep, g = m.group(2), m.group(3).replace("\\/", "/"), "g" in m.group(4)
        return "\n".join(re.sub(pat, rep.replace("&", r"\g<0>"), ln, count=0 if g else 1) for ln in _lines(text)) + "\n"
    if "i" in fl and files:
        for f in files:
            t = read_file(S, f)
            if t is None:
                return fail(f"sed: can't read {f}: No such file or directory")
            write_file(S, f, apply(t))
        return R()
    text = read_file(S, files[0]) if files else stdin
    if text is None:
        return fail(f"sed: can't read {files[0]}: No such file or directory")
    return ok(apply(text).rstrip("\n"))


@cmd("tee")
def c_tee(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    for f in pos:
        e = write_file(S, f, stdin, "a" in fl)
        if e:
            return fail(e)
    return R(stdin)


def _test(S, args):
    a = list(args)
    if a and a[-1] == "]":
        a.pop()
    neg = a and a[0] == "!"
    if neg:
        a = a[1:]
    r = False
    if len(a) == 2:
        op, v = a
        p = norm(S, v)
        r = {"-f": p in S["fs"], "-e": p in S["fs"] or is_dir(S, p), "-d": is_dir(S, p) and p not in S["fs"],
             "-z": v == "", "-n": v != "", "-s": bool(S["fs"].get(p, {}).get("c"))}.get(op, False)
    elif len(a) == 3:
        x, op, y = a
        try:
            r = {"=": x == y, "==": x == y, "!=": x != y, "-eq": int(x) == int(y), "-ne": int(x) != int(y),
                 "-gt": int(x) > int(y), "-lt": int(x) < int(y), "-ge": int(x) >= int(y), "-le": int(x) <= int(y)}.get(op, False)
        except ValueError:
            r = False
    elif len(a) == 1:
        r = a[0] != ""
    return R("", "", 0 if (r != bool(neg)) else 1)


COMMANDS["test"] = COMMANDS["["] = lambda S, args, stdin, env: _test(S, args)


@cmd("stat")
def c_stat(S, args, stdin, env):
    fl, val, pos = flags_and_args(args, "c")
    out = []
    for a in pos:
        p = norm(S, a)
        f = S["fs"].get(p)
        if f is None and not is_dir(S, p):
            return fail(f"stat: cannot statx '{a}': No such file or directory")
        mode, own = (f["m"], f["o"]) if f else ("0755", "root:root")
        u, g = own.split(":")
        if "c" in val:
            out.append(val["c"].replace("%a", mode.lstrip("0") or "0").replace("%U", u).replace("%G", g).replace("%n", a)
                       .replace("%s", str(len(f["c"]) if f else 4096)))
        else:
            out.append(f"  File: {a}\n  Size: {len(f['c']) if f else 4096}\nAccess: ({mode}/{mode_str(mode, f is None)})  Uid: (    0/ {u})   Gid: (    0/ {g})")
    return ok("\n".join(out))


def _apply_mode(old: str, spec: str, is_d: bool = False) -> str | None:
    if re.fullmatch(r"[0-7]{3,4}", spec):
        return spec.zfill(4)
    ok_ = True
    v = int(old, 8)
    for part in spec.split(","):
        m = re.fullmatch(r"([ugoa]*)([+\-=])([rwxX]+)", part)
        if not m:
            return None
        who, op, perm = m.groups()
        who = who or "a"
        bits = 0
        for c in perm:
            bits |= {"r": 4, "w": 2, "x": 1}.get(c, 1 if (c == "X" and (is_d or v & 0o111)) else 0)
        for ch in "ugo" if "a" in who else who:
            sh = {"u": 6, "g": 3, "o": 0}[ch]
            v = (v | bits << sh) if op == "+" else (v & ~(bits << sh)) if op == "-" else ((v & ~(7 << sh)) | bits << sh)
    return f"{v:04o}" if ok_ else None


def _under(S: dict, p: str) -> tuple[list[str], list[str]]:
    pre = p.rstrip("/") + "/"
    files = [k for k in S["fs"] if k.startswith(pre)]
    dirs = [d for d in S["dirs"] if d == p or d.startswith(pre)]
    return files, dirs


@cmd("chmod")
def c_chmod(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    if len(pos) < 2:
        return fail("chmod: missing operand")
    for t in pos[1:]:
        p = norm(S, t)
        recur = "R" in fl
        files, dirs = _under(S, p) if recur and is_dir(S, p) else ([], [])
        if p in S["fs"]:
            files = [p]
        elif is_dir(S, p):
            dirs = list(dict.fromkeys(dirs + [p]))
        else:
            return fail(f"chmod: cannot access '{t}': No such file or directory")
        for k in files:
            new = _apply_mode(S["fs"][k]["m"], pos[0])
            if new is None:
                return fail(f"chmod: invalid mode: '{pos[0]}'")
            S["fs"][k]["m"] = new
            M.note(S, "chmod", k)
        for d in dirs:
            new = _apply_mode(S.setdefault("dirmode", {}).get(d, "0755"), pos[0], True)
            if new is None:
                return fail(f"chmod: invalid mode: '{pos[0]}'")
            S["dirmode"][d] = new
            M.note(S, "chmod", d)
    return R()


@cmd("chown")
def c_chown(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    if len(pos) < 2:
        return fail("chown: missing operand")
    u, _, g = pos[0].partition(":")
    for t in pos[1:]:
        p = norm(S, t)
        files, dirs = _under(S, p) if "R" in fl and is_dir(S, p) else ([], [])
        if p in S["fs"]:
            files = [p]
        elif is_dir(S, p):
            dirs = list(dict.fromkeys(dirs + [p]))
        else:
            return fail(f"chown: cannot access '{t}': No such file or directory")
        for k in files:
            ou, og = S["fs"][k]["o"].split(":")
            S["fs"][k]["o"] = f"{u or ou}:{(g or u) if ':' in pos[0] else og}"
            M.note(S, "chown", k)
        for d in dirs:
            ou, og = S.setdefault("dirown", {}).get(d, "root:root").split(":")
            S["dirown"][d] = f"{u or ou}:{(g or u) if ':' in pos[0] else og}"
            M.note(S, "chown", d)
    return R()


@cmd("mkdir")
def c_mkdir(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    for t in pos:
        p = norm(S, t)
        if "p" not in fl and not is_dir(S, p.rsplit("/", 1)[0] or "/"):
            return fail(f"mkdir: cannot create directory '{t}': No such file or directory")
        parts = p.split("/")
        for i in range(2, len(parts) + 1):
            q = "/".join(parts[:i])
            if q not in S["dirs"]:
                S["dirs"].append(q)
    return R()


@cmd("touch")
def c_touch(S, args, stdin, env):
    for t in args:
        if norm(S, t) not in S["fs"]:
            e = write_file(S, t, "")
            if e:
                return fail(e)
    return R()


@cmd("cp", "mv")
def c_cp(S, args, stdin, env):
    raise NotImplementedError


def _cpmv(which):
    def fn(S, args, stdin, env):
        _, _, pos = flags_and_args(args)
        if len(pos) < 2:
            return fail(f"{which}: missing file operand")
        src, dst = norm(S, pos[0]), norm(S, pos[-1])
        if src not in S["fs"]:
            return fail(f"{which}: cannot stat '{pos[0]}': No such file or directory")
        if is_dir(S, dst) and dst not in S["fs"]:
            dst = dst.rstrip("/") + "/" + src.rsplit("/", 1)[1]
        M.put_file(S, dst, "")
        S["fs"][dst] = dict(S["fs"][src])
        if which == "mv":
            del S["fs"][src]
        M.note(S, "write", dst)
        return R()
    return fn


COMMANDS["cp"], COMMANDS["mv"] = _cpmv("cp"), _cpmv("mv")


@cmd("rm")
def c_rm(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    for t in pos:
        p = norm(S, t)
        if p in S["fs"]:
            del S["fs"][p]
            M.note(S, "rm", p)
        elif is_dir(S, p) and ("r" in fl or "R" in fl):
            for k in [k for k in S["fs"] if k.startswith(p.rstrip("/") + "/")]:
                del S["fs"][k]
        elif "f" not in fl:
            return fail(f"rm: cannot remove '{t}': No such file or directory")
    return R()


@cmd("which", "type", "command")
def c_which(S, args, stdin, env):
    names = [a for a in args if not a.startswith("-")]
    out = [f"/usr/bin/{n}" for n in names if n in COMMANDS]
    return R("\n".join(out) + ("\n" if out else ""), "", 0 if out and len(out) == len(names) else 1)


@cmd("free")
def c_free(S, args, stdin, env):
    return ok("               total        used        free      shared  buff/cache   available\nMem:      2113690Mi    38211Mi  2051022Mi       412Mi    24457Mi  2064931Mi\nSwap:          0B          0B          0B")


@cmd("nano", "vi", "vim", "emacs")
def c_editor(S, args, stdin, env):
    return fail("this lab terminal has no full-screen editor: edit the file in the Files tab (or use sed -i / tee)")


def match_glob(S: dict, pat: str) -> list[str]:
    return sorted(k for k in S["fs"] if fnmatch.fnmatch(k, norm(S, pat)))
