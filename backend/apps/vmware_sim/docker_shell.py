"""The terminal's shell front end for the Docker lab host.

`run_line` takes one typed line the way bash would: lists (`;` `&&` `||`), pipelines, quoting, `$(...)`/backticks,
`$VAR`, `VAR=x cmd` prefixes, redirects (`>` `>>` `2>/dev/null` `2>&1`), globbing against the project folder and a
useful set of host utilities (grep/head/tail/wc/sort/uniq/cut/awk/sed/tr/tee/xargs/cp/mv/rm/touch/df/du/...).
`docker` and `docker compose` are handed to `docker_cli`. Anything that is not installed fails the way bash says.
"""

from __future__ import annotations

import fnmatch
import posixpath
import re
import shlex

from . import docker_cli as cli
from . import docker_daemon as dmn
from . import docker_rt as rtm
from .docker_cli import Out

PROJECT_DIR = cli.PROJECT_DIR
HOSTNAME = "lab-docker-01"
DEFAULT_ENV = {"HOME": "/home/labuser", "USER": "labuser", "LOGNAME": "labuser", "PWD": PROJECT_DIR, "HOSTNAME": HOSTNAME,
               "SHELL": "/bin/bash", "LANG": "C.UTF-8", "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
               "TERM": "xterm-256color"}


def shell_env(state: dict) -> dict:
    r = rtm.rt(state)
    env = r.setdefault("shell_env", {})
    for k, v in DEFAULT_ENV.items():
        env.setdefault(k, v)
    return env


# ── scanning ────────────────────────────────────────────────────────────────

def _split(line: str, ops: tuple[str, ...]) -> list[tuple[str, str]]:
    """Split on top-level operators (outside quotes, `$(...)` and backticks). -> [(operator before, segment)]."""
    out: list[tuple[str, str]] = []
    buf: list[str] = []
    op = ";"
    i, q, depth, bt = 0, None, 0, False
    n = len(line)
    while i < n:
        ch = line[i]
        if q:
            buf.append(ch)
            if ch == "\\" and q == '"' and i + 1 < n:
                buf.append(line[i + 1])
                i += 2
                continue
            if ch == q:
                q = None
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(line[i:i + 2])
            i += 2
            continue
        if ch in "'\"":
            q = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "`":
            bt = not bt
        if line.startswith("$(", i):
            depth += 1
            buf.append("$(")
            i += 2
            continue
        if ch == ")" and depth:
            depth -= 1
        if depth == 0 and not bt:
            hit = next((o for o in ops if line.startswith(o, i) and not (o == "|" and line.startswith("||", i))), None)
            if hit == "&" and (line.startswith("&&", i) or (i > 0 and line[i - 1] in "<>") or line.startswith("&>", i)):
                hit = None
            if hit:
                out.append((op, "".join(buf)))
                buf, op = [], hit
                i += len(hit)
                continue
        buf.append(ch)
        i += 1
    out.append((op, "".join(buf)))
    return [(o, s) for o, s in out if s.strip() or o != ";"]


def _expand(state: dict, text: str, root: bool, depth: int = 0) -> str:
    """`$(...)`, backticks and `$VAR` expansion (not inside single quotes)."""
    env = shell_env(state)
    out: list[str] = []
    i, n, q = 0, len(text), None
    while i < n:
        ch = text[i]
        if q == "'":
            out.append(ch)
            if ch == "'":
                q = None
            i += 1
            continue
        if ch == "'" and q is None:
            q = "'"
            out.append(ch)
            i += 1
            continue
        if ch == '"':
            q = None if q == '"' else '"'
            out.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            out.append(text[i:i + 2])
            i += 2
            continue
        inner = None
        if text.startswith("$(", i):
            d, j = 1, i + 2
            qq = None
            while j < n and d:
                c2 = text[j]
                if qq:
                    if c2 == qq:
                        qq = None
                elif c2 in "'\"":
                    qq = c2
                elif c2 == "(":
                    d += 1
                elif c2 == ")":
                    d -= 1
                j += 1
            inner, i = text[i + 2:j - 1], j
        elif ch == "`":
            j = text.find("`", i + 1)
            if j > 0:
                inner, i = text[i + 1:j], j + 1
        if inner is not None:
            if depth > 3:
                continue
            res = _exec_list(state, inner, root, depth + 1)
            val = "\n".join(res.lines)
            out.append(val if q == '"' else " ".join(val.split()))
            continue
        if ch == "$" and i + 1 < n:
            m = re.match(r"\$\{(\w+)(?::-([^}]*))?\}|\$(\w+|\?|\$)", text[i:])
            if m:
                name = m.group(1) or m.group(3)
                if name == "?":
                    val = str(rtm.rt(state).get("last_code", 0))
                elif name == "$":
                    val = "4242"
                else:
                    val = env.get(name, "")
                    if not val and m.group(2) is not None:
                        val = m.group(2)
                out.append(val)
                i += m.end()
                continue
        out.append(ch)
        i += 1
    return "".join(out)


_REDIR = re.compile(r"^(\d*>>?|\d*>&\d+|&>>?|<)$")


def _tokenize(text: str) -> list[tuple[str, bool]]:
    """-> [(word, was_quoted)], with unquoted redirect operators as their own tokens."""
    toks: list[tuple[str, bool]] = []
    cur: list[str] = []
    quoted = False
    have = False
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\n":
            if have:
                toks.append(("".join(cur), quoted))
                cur, quoted, have = [], False, False
            i += 1
            continue
        if ch == "#" and not have:
            break
        if ch == "'":
            j = text.find("'", i + 1)
            if j < 0:
                raise ValueError("unterminated single quote")
            cur.append(text[i + 1:j])
            quoted = have = True
            i = j + 1
            continue
        if ch == '"':
            j, buf = i + 1, []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n and text[j + 1] in '"\\$`':
                    buf.append(text[j + 1])
                    j += 2
                    continue
                buf.append(text[j])
                j += 1
            if j >= n:
                raise ValueError("unterminated double quote")
            cur.append("".join(buf))
            quoted = have = True
            i = j + 1
            continue
        if ch == "\\" and i + 1 < n:
            cur.append(text[i + 1])
            have = True
            i += 2
            continue
        if ch in "<>" or (ch == "&" and i + 1 < n and text[i + 1] == ">"):
            # redirect operator, possibly with an fd number glued before it
            digits = ""
            if cur and "".join(cur).isdigit() and not quoted:
                digits, cur, have = "".join(cur), [], False
            j = i
            while j < n and text[j] in "<>&" and (j == i or text[j] in ">&"):
                j += 1
                if text[j - 1] == ">" and j < n and text[j] == ">":
                    j += 1
                    break
                if text[j - 1] == ">" and j < n and text[j] == "&":
                    j += 1
                    while j < n and text[j].isdigit():
                        j += 1
                    break
                if text[j - 1] == "<":
                    break
            if have:
                toks.append(("".join(cur), quoted))
                cur, quoted, have = [], False, False
            toks.append((digits + text[i:j], False))
            i = j
            continue
        cur.append(ch)
        have = True
        i += 1
    if have:
        toks.append(("".join(cur), quoted))
    return toks


# ── host files ──────────────────────────────────────────────────────────────

def cwd(state: dict) -> str:
    return rtm.rt(state).get("cwd") or PROJECT_DIR


def abspath(state: dict, p: str) -> str:
    env = shell_env(state)
    if p.startswith("~"):
        p = env["HOME"] + p[1:]
    return posixpath.normpath(p if p.startswith("/") else posixpath.join(cwd(state), p))


def fkey(state: dict, p: str) -> str:
    """Key into the project file table: relative inside /srv/app, absolute elsewhere."""
    a = abspath(state, p)
    if a == PROJECT_DIR:
        return ""
    if a.startswith(PROJECT_DIR + "/"):
        return a[len(PROJECT_DIR) + 1:]
    return a


def files(state: dict) -> dict:
    return rtm.rt(state).setdefault("files", {})


def _root_only(path: str) -> bool:
    return any(path == r or path.startswith(r + "/") for r in dmn.ROOT_ONLY)


def _virtual_dir(state: dict, a: str) -> list[str] | None:
    """Listing of a modelled host directory outside the project folder."""
    if a == "/var/lib/docker/containers":
        return [cli.full_id(c) for c in state.get("containers", [])]
    for c in state.get("containers", []):
        if a == f"/var/lib/docker/containers/{cli.full_id(c)}":
            return [f"{cli.full_id(c)}-json.log", "config.v2.json", "hostconfig.json", "hostname", "hosts", "resolv.conf"]
    if a == "/var/lib/docker/volumes":
        return [v["name"] for v in state.get("volumes", [])]
    for v in state.get("volumes", []):
        if a == f"/var/lib/docker/volumes/{v['name']}":
            return ["_data"]
        if a == f"/var/lib/docker/volumes/{v['name']}/_data":
            return sorted({p.lstrip("/").split("/")[0] for p in (v.get("fs") or {}) if p != "/"})
    if a == "/var/lib/docker":
        return ["containers", "image", "network", "overlay2", "volumes", "buildkit"]
    if a == "/etc/docker":
        return ["daemon.json"] if dmn.DAEMON_JSON in files(state) else ["key.json"]
    if a in ("/", "/etc", "/var", "/var/lib", "/srv", "/home", "/tmp", "/home/labuser"):
        return {"/": ["bin", "etc", "home", "srv", "tmp", "var"], "/etc": ["docker", "hosts", "hostname", "os-release"],
                "/var": ["lib", "log"], "/var/lib": ["docker"], "/srv": ["app"], "/home": ["labuser"], "/tmp": [], "/home/labuser": []}[a]
    return None


def _virtual_file_size(state: dict, a: str) -> int | None:
    for c in state.get("containers", []):
        if a == f"/var/lib/docker/containers/{cli.full_id(c)}/{cli.full_id(c)}-json.log":
            return dmn.log_bytes(c)
        if a.startswith(f"/var/lib/docker/containers/{cli.full_id(c)}/"):
            return 1024
    return None


def _human_size(n: float, human: bool) -> str:
    if not human:
        return str(int(n))
    for unit_, div in (("G", 1 << 30), ("M", 1 << 20), ("K", 1 << 10)):
        if n >= div:
            v = n / div
            return f"{v:.1f}{unit_}" if v < 10 else f"{int(round(v))}{unit_}"
    return f"{int(n)}"


# ── command execution ───────────────────────────────────────────────────────

def run_line(state: dict, line: str) -> dict:
    r = rtm.rt(state)
    r.setdefault("clock", 0)
    line = (line or "").strip()
    if not line:
        return Out().result()
    hist = r.setdefault("history", [])
    hist.append(line)
    del hist[:-200]
    o = _exec_list(state, line, False, 0)
    r["last_code"] = o.code
    rtm.advance(state, 2)
    return o.result()


def _exec_list(state: dict, line: str, root: bool, depth: int) -> Out:
    final = Out()
    code = 0
    for op, seg in _split(line, ("&&", "||", ";")):
        if op == "&&" and code != 0:
            continue
        if op == "||" and code == 0:
            continue
        o = _exec_pipeline(state, seg, root, depth)
        final.lines += o.lines
        code = o.code
        rtm.rt(state)["last_code"] = code
    final.code = code
    return final


def _exec_pipeline(state: dict, seg: str, root: bool, depth: int) -> Out:
    stages = [s for _, s in _split(seg, ("|",))]
    if not any(s.strip() for s in stages):
        return Out()
    carry: list[str] | None = None
    stray: list[str] = []
    o = Out()
    for idx, st in enumerate(stages):
        o = _exec_stage(state, st, carry, root, depth)
        last = idx == len(stages) - 1
        if not last:
            keep = [seg for i, ln in enumerate(o.lines) if i not in o.elines for seg in ln.split("\n")]
            stray += [ln for i, ln in enumerate(o.lines) if i in o.elines]
            carry = keep
    if stray:
        merged = Out()
        merged.lines = stray + o.lines
        merged.elines = set(range(len(stray))) | {len(stray) + i for i in o.elines}
        merged.code = o.code
        return merged
    return o


def _glob(state: dict, tok: str) -> list[str]:
    d = abspath(state, posixpath.dirname(tok) or ".")
    pat = posixpath.basename(tok)
    names: list[str] = []
    if d == PROJECT_DIR:
        names = sorted({k.split("/")[0] for k in files(state) if not k.startswith("/")})
    else:
        names = [n for n in (_virtual_dir(state, d) or [])]
    hits = [n for n in names if fnmatch.fnmatch(n, pat) and (not n.startswith(".") or pat.startswith("."))]
    prefix = posixpath.dirname(tok)
    return [posixpath.join(prefix, h) if prefix else h for h in hits]


def _exec_stage(state: dict, stage: str, stdin: list[str] | None, root: bool, depth: int) -> Out:
    o = Out()
    text = _expand(state, stage, root, depth)
    try:
        toks = _tokenize(text)
    except ValueError:
        return o.err("bash: unexpected EOF while looking for matching quote", 2)
    # redirects
    words: list[tuple[str, bool]] = []
    out_file = None
    err_mode = None   # None | "null" | file tuple
    stdin_file = None
    i = 0
    while i < len(toks):
        t, q = toks[i]
        if not q and _REDIR.match(t):
            if re.match(r"^\d*>&\d+$", t):
                i += 1
                continue
            tgt = toks[i + 1][0] if i + 1 < len(toks) else ""
            if t == "<":
                stdin_file = tgt
            elif t.startswith("2>"):
                err_mode = "null" if tgt == "/dev/null" else ("file", tgt, ">>" in t)
            elif t.startswith("&>"):
                out_file = ("/dev/null", False) if tgt == "/dev/null" else (tgt, ">>" in t)
                err_mode = "null"
            else:
                out_file = (tgt, ">>" in t)
            i += 2
            continue
        words.append((t, q))
        i += 1
    # env prefix assignments
    env = shell_env(state)
    prefix: dict[str, str] = {}
    while words and not words[0][1] and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0][0]):
        k, _, v = words.pop(0)[0].partition("=")
        prefix[k] = v
    if not words:
        env.update(prefix)
        return o
    argv: list[str] = []
    for t, q in words:
        if not q and any(ch in t for ch in "*?[") and not t.startswith("-"):
            hits = _glob(state, t)
            argv += hits if hits else [t]
        else:
            argv.append(t)
    if stdin_file is not None:
        node = files(state).get(fkey(state, stdin_file))
        if node is None:
            return o.err(f"bash: {stdin_file}: No such file or directory", 1)
        stdin = node["content"].splitlines()
    sudo = False
    while argv and argv[0] == "sudo":
        sudo = True
        argv = [a for a in argv[1:]]
        while argv and argv[0].startswith("-") and argv[0] in ("-E", "-n", "-S", "-H"):
            argv = argv[1:]
    is_root = root or sudo
    if not argv:
        return o.err("usage: sudo -h | -K | -k | -V", 1)
    r = rtm.rt(state)
    r["_cmd_env"], r["_root"], r["_stdin"] = dict(prefix), is_root, stdin
    try:
        o = run_command(state, argv, stdin, is_root)
    finally:
        r["_cmd_env"], r["_root"], r["_stdin"] = {}, False, None
    # redirects of this stage's stdout / stderr
    if err_mode == "null":
        keep = [(ln) for idx, ln in enumerate(o.lines) if idx not in o.elines]
        if o.code != 0 or o.elines:
            o.lines, o.elines = keep, set()
    elif isinstance(err_mode, tuple):
        errtxt = [ln for idx, ln in enumerate(o.lines) if idx in o.elines]
        o.lines = [ln for idx, ln in enumerate(o.lines) if idx not in o.elines]
        o.elines = set()
        if errtxt:
            _write_host(state, err_mode[1], "\n".join(errtxt) + "\n", err_mode[2], root, o)
    if out_file is not None:
        path, append = out_file
        outl = [ln for idx, ln in enumerate(o.lines) if idx not in o.elines]
        errl = [ln for idx, ln in enumerate(o.lines) if idx in o.elines]
        if path != "/dev/null":
            body = "\n".join(outl) + ("\n" if outl else "")
            cur_o = Out()
            if _write_host(state, path, body, append, root, cur_o):
                o.lines, o.elines = errl, set(range(len(errl)))
            else:
                o.lines, o.elines = errl + cur_o.lines, set(range(len(errl) + len(cur_o.lines)))
                o.code = cur_o.code
        else:
            o.lines, o.elines = errl, set(range(len(errl)))
    return o


def _write_host(state: dict, path: str, body: str, append: bool, root: bool, o: Out) -> bool:
    a = abspath(state, path)
    if _root_only(a) and not root:
        o.err(f"bash: {path}: Permission denied", 1)
        return False
    if a.startswith("/dev/"):
        return True
    key = fkey(state, path)
    if "/" in key and not key.startswith("/"):
        o.err(f"bash: {path}: No such file or directory", 1)
        return False
    fs = files(state)
    node = fs.get(key)
    if node is None:
        node = fs[key] = {"content": "", "mode": "0644"}
    node["content"] = (node["content"] + body) if append else body
    cli.evidence(state, "write", key)
    return True


def run_command(state: dict, words: list[str], stdin: list[str] | None, root: bool) -> Out:
    o = Out()
    prog, args = words[0], words[1:]
    r = rtm.rt(state)
    if prog == "docker":
        return docker_command(state, args, stdin)
    if prog == "docker-compose":
        return o.err("bash: docker-compose: command not found (this host has Compose v2: use `docker compose`)", 127)
    if prog in ("sh", "bash") and len(args) >= 2 and args[0] == "-c":
        return _exec_list(state, args[1], root, 1)
    handler = FILTERS.get(prog) or HOST.get(prog)
    if handler is None:
        return o.err(f"bash: {prog}: command not found", 127)
    handler(state, args, stdin, o, root)
    return o


def docker_command(state: dict, args: list[str], stdin: list[str] | None) -> Out:
    o = Out()
    # global client flags
    i = 0
    while i < len(args) and args[i].startswith("-") and args[i] not in ("-h", "--help"):
        a = args[i]
        if a in ("-v", "--version"):
            return o.err("Docker version 24.0.7, build afdd53b", 0)
        if a in ("-H", "--host", "--context", "-c", "-l", "--log-level", "--config", "--tlscacert", "--tlscert", "--tlskey"):
            if a in ("-H", "--host") and i + 1 < len(args) and args[i + 1] not in ("unix:///var/run/docker.sock", "unix:///run/docker.sock"):
                host = args[i + 1]
                return o.err(f"Cannot connect to the Docker daemon at {host}. Is the docker daemon running?", 1)
            if a in ("--context", "-c") and i + 1 < len(args) and args[i + 1] != "default":
                return o.err(f"context \"{args[i + 1]}\": context not found: open /home/labuser/.docker/contexts/meta/{args[i + 1]}/meta.json: no such file or directory", 1)
            i += 2
            continue
        if a.startswith(("--host=", "--context=", "--log-level=", "--config=")):
            i += 1
            continue
        if a in ("-D", "--debug", "--tls", "--tlsverify"):
            i += 1
            continue
        return o.err(f"unknown flag: {a}\nSee 'docker --help'.", 125)
    args = args[i:]
    sub, rest = (args[0], args[1:]) if args else ("", [])
    return cli.dispatch_top(state, sub, rest)


# ── filters (read stdin or files) ───────────────────────────────────────────

def _input_lines(state: dict, args: list[str], stdin: list[str] | None, o: Out, name: str) -> list[str] | None:
    """Lines from file arguments or stdin. Sets an error and returns None when a file cannot be read."""
    paths = [a for a in args if not a.startswith("-") or a == "-"]
    if not paths or paths == ["-"]:
        return list(stdin or []) if stdin is not None else []
    lines: list[str] = []
    for p in paths:
        node = files(state).get(fkey(state, p))
        if node is None:
            o.err(f"{name}: {p}: No such file or directory", 1)
            return None
        lines += node["content"].splitlines()
    return lines


def f_cat(state, args, stdin, o, root):
    paths = [a for a in args if not a.startswith("-")]
    if not paths:
        for ln in stdin or []:
            o.p(ln)
        return
    for p in paths:
        a = abspath(state, p)
        if _root_only(a) and not root and _virtual_file_size(state, a) is not None:
            o.err(f"cat: {p}: Permission denied", 1)
            continue
        node = files(state).get(fkey(state, p))
        if node is not None:
            if _root_only(a) and not root:
                pass  # daemon.json is world-readable
            if "-n" in args:
                for k, ln in enumerate(node["content"].rstrip("\n").splitlines(), 1):
                    o.p(f"{k:>6}\t{ln}")
            else:
                o.p(node["content"].rstrip("\n"))
        elif _virtual_dir(state, a) is not None:
            o.err(f"cat: {p}: Is a directory", 1)
        elif a == "/etc/hostname":
            o.p(HOSTNAME)
        elif a == "/etc/hosts":
            o.p("127.0.0.1 localhost\n127.0.1.1 lab-docker-01")
        elif a == "/etc/os-release":
            o.p('PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nNAME="Debian GNU/Linux"\nVERSION_ID="12"')
        elif _virtual_file_size(state, a) is not None:
            o.err(f"cat: {p}: Permission denied" if not root else f"cat: {p}: binary container metadata is not modelled", 1)
        else:
            o.err(f"cat: {p}: No such file or directory", 1)


def f_head_tail(which: str):
    def run(state, args, stdin, o, root):
        n, rest, i = 10, [], 0
        follow = False
        while i < len(args):
            a = args[i]
            if a == "-n" and i + 1 < len(args):
                n = int(args[i + 1]) if args[i + 1].lstrip("+").isdigit() else 10
                i += 1
            elif re.fullmatch(r"-n\d+", a):
                n = int(a[2:])
            elif re.fullmatch(r"-\d+", a):
                n = int(a[1:])
            elif a in ("-f", "-F", "--follow"):
                follow = True
            elif a.startswith("-"):
                pass
            else:
                rest.append(a)
            i += 1
        lines = _input_lines(state, rest, stdin, o, which)
        if lines is None:
            return
        for ln in (lines[:n] if which == "head" else lines[-n:] if n else []):
            o.p(ln)
    return run


def f_grep(state, args, stdin, o, root):
    flags, pat, paths, i = set(), None, [], 0
    patterns: list[str] = []
    after = before = 0
    while i < len(args):
        a = args[i]
        if a == "-e" and i + 1 < len(args):
            patterns.append(args[i + 1])
            i += 1
        elif re.fullmatch(r"-[ABC]\d*", a):
            n = a[2:] or (args[i + 1] if i + 1 < len(args) and args[i + 1].isdigit() else "0")
            if not a[2:]:
                i += 1
            n = int(n) if str(n).isdigit() else 0
            if a[1] in "AC":
                after = n
            if a[1] in "BC":
                before = n
        elif a.startswith("-") and len(a) > 1 and not a.startswith("--"):
            flags |= set(a[1:])
        elif a.startswith("--"):
            m = {"--ignore-case": "i", "--invert-match": "v", "--count": "c", "--line-number": "n", "--extended-regexp": "E", "--recursive": "r", "--quiet": "q", "--only-matching": "o", "--files-with-matches": "l"}.get(a)
            if m:
                flags.add(m)
        elif pat is None and not patterns:
            pat = a
        else:
            paths.append(a)
        i += 1
    if pat is not None:
        patterns.append(pat)
    if not patterns:
        o.err("Usage: grep [OPTION]... PATTERNS [FILE]...", 2)
        return
    if paths and "r" in flags and any(p in (".", PROJECT_DIR) for p in paths):
        paths = sorted(k for k in files(state) if not k.startswith("/"))
    lines_src: list[tuple[str, str]] = []
    if paths:
        for p in paths:
            node = files(state).get(fkey(state, p))
            if node is None:
                o.err(f"grep: {p}: No such file or directory", 2)
                continue
            lines_src += [(p, ln) for ln in node["content"].splitlines()]
    else:
        lines_src = [("", ln) for ln in (stdin or [])]
    try:
        regs = [re.compile(p if ("E" in flags or True) else re.escape(p), re.I if "i" in flags else 0) for p in patterns]
    except re.error:
        regs = [re.compile(re.escape(p), re.I if "i" in flags else 0) for p in patterns]
    multi = len(paths) > 1 or ("r" in flags and bool(paths))
    hits = []
    for src, ln in lines_src:
        m = any(rg.search(ln) for rg in regs)
        if m != ("v" in flags):
            hits.append((src, ln))
    if (after or before) and hits and not ({"c", "l", "q", "o"} & flags):
        want: set[int] = set()
        hit_idx = [k for k, (src, ln) in enumerate(lines_src) if any(rg.search(ln) for rg in regs) != ("v" in flags)]
        for k in hit_idx:
            want.update(range(max(0, k - before), min(len(lines_src), k + after + 1)))
        prev = -2
        for k in sorted(want):
            if prev != -2 and k != prev + 1:
                o.p("--")
            o.p((f"{lines_src[k][0]}:" if multi else "") + lines_src[k][1])
            prev = k
        o.code = 0
        return
    if "q" in flags:
        o.code = 0 if hits else 1
        return
    if "c" in flags:
        o.p(str(len(hits)))
    elif "l" in flags:
        for s in dict.fromkeys(s for s, _ in hits):
            o.p(s)
    else:
        for k, (src, ln) in enumerate(hits):
            if "o" in flags:
                for rg in regs:
                    mm = rg.search(ln)
                    if mm:
                        o.p(mm.group(0))
                        break
                continue
            o.p((f"{src}:" if multi else "") + ln)
    o.code = 0 if hits else 1


def f_wc(state, args, stdin, o, root):
    paths = [a for a in args if not a.startswith("-")]
    lines = _input_lines(state, paths, stdin, o, "wc")
    if lines is None:
        return
    text = "\n".join(lines) + ("\n" if lines else "")
    flags = "".join(a[1:] for a in args if a.startswith("-"))
    if "l" in flags:
        o.p(str(len(lines)))
    elif "w" in flags:
        o.p(str(len(text.split())))
    elif "c" in flags:
        o.p(str(len(text.encode())))
    else:
        o.p(f"{len(lines):>7} {len(text.split()):>7} {len(text.encode()):>7}" + (f" {paths[0]}" if paths else ""))


def f_sort(state, args, stdin, o, root):
    paths = [a for a in args if not a.startswith("-")]
    lines = _input_lines(state, paths, stdin, o, "sort")
    if lines is None:
        return
    flags = "".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--"))
    if "n" in flags:
        def key(s):
            m = re.match(r"\s*(-?\d+(?:\.\d+)?)", s)
            return (float(m.group(1)) if m else 0.0, s)
        lines = sorted(lines, key=key)
    else:
        lines = sorted(lines, key=lambda s: s.lower() if "f" in flags else s)
    if "r" in flags:
        lines.reverse()
    if "u" in flags:
        lines = list(dict.fromkeys(lines))
    for ln in lines:
        o.p(ln)


def f_uniq(state, args, stdin, o, root):
    lines = _input_lines(state, [a for a in args if not a.startswith("-")], stdin, o, "uniq")
    if lines is None:
        return
    out: list[tuple[str, int]] = []
    for ln in lines:
        if out and out[-1][0] == ln:
            out[-1] = (ln, out[-1][1] + 1)
        else:
            out.append((ln, 1))
    for ln, n in out:
        o.p(f"{n:>7} {ln}" if "-c" in args else ln)


def f_cut(state, args, stdin, o, root):
    delim, fields, chars, i = "\t", None, None, 0
    rest = []
    while i < len(args):
        a = args[i]
        if a == "-d" and i + 1 < len(args):
            delim = args[i + 1]
            i += 1
        elif a.startswith("-d") and len(a) > 2:
            delim = a[2:]
        elif a == "-f" and i + 1 < len(args):
            fields = args[i + 1]
            i += 1
        elif a.startswith("-f"):
            fields = a[2:]
        elif a.startswith("-c"):
            chars = a[2:] or (args[i + 1] if i + 1 < len(args) else "")
        else:
            rest.append(a)
        i += 1
    lines = _input_lines(state, rest, stdin, o, "cut")
    if lines is None:
        return

    def sel(spec: str, n: int) -> list[int]:
        idx: list[int] = []
        for part in spec.split(","):
            if "-" in part:
                a, _, b = part.partition("-")
                lo = int(a) if a else 1
                hi = int(b) if b else n
                idx += list(range(lo, hi + 1))
            elif part.isdigit():
                idx.append(int(part))
        return idx
    for ln in lines:
        if fields:
            parts = ln.split(delim)
            o.p(delim.join(parts[k - 1] for k in sel(fields, len(parts)) if 0 < k <= len(parts)))
        elif chars:
            o.p("".join(ln[k - 1] for k in sel(chars, len(ln)) if 0 < k <= len(ln)))
        else:
            o.p(ln)


def f_awk(state, args, stdin, o, root):
    sep, prog, paths, i = None, None, [], 0
    while i < len(args):
        a = args[i]
        if a == "-F" and i + 1 < len(args):
            sep = args[i + 1]
            i += 1
        elif a.startswith("-F"):
            sep = a[2:]
        elif prog is None:
            prog = a
        else:
            paths.append(a)
        i += 1
    lines = _input_lines(state, paths, stdin, o, "awk")
    if lines is None or prog is None:
        return
    m = re.fullmatch(r"\s*(?:/(.*?)/\s*)?\{\s*print\s*(.*?)\s*;?\s*\}\s*", prog)
    if not m:
        o.err("awk: this lab terminal supports `awk '{print $1, $3}'`, `awk -F: '{print $2}'` and `awk '/pat/ {print $1}'` only", 2)
        return
    pat, expr = m.group(1), m.group(2)
    for ln in lines:
        if pat and not re.search(pat, ln):
            continue
        fields = ln.split(sep) if sep else ln.split()
        if not expr:
            o.p(ln)
            continue
        out = []
        for part in [p.strip() for p in expr.split(",")]:
            if part == "$0":
                out.append(ln)
            elif re.fullmatch(r"\$\d+", part):
                k = int(part[1:])
                out.append(fields[k - 1] if 0 < k <= len(fields) else "")
            elif part == "$NF":
                out.append(fields[-1] if fields else "")
            elif part.startswith('"') and part.endswith('"'):
                out.append(part[1:-1])
            else:
                out.append(part)
        o.p((sep or " ").join(out) if sep else " ".join(out))


def f_tr(state, args, stdin, o, root):
    pos = [a for a in args if not a.startswith("-")]
    text = "\n".join(stdin or [])
    if "-d" in args and pos:
        text = "".join(ch for ch in text if ch not in _tr_set(pos[0]))
    elif len(pos) >= 2:
        a, b = _tr_set(pos[0]), _tr_set(pos[1])
        b = (b * len(a))[:len(a)] if b else b
        text = text.translate({ord(x): y for x, y in zip(a, b)})
    for ln in text.split("\n"):
        o.p(ln)


def _tr_set(s: str) -> str:
    s = s.replace("[:lower:]", "abcdefghijklmnopqrstuvwxyz").replace("[:upper:]", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    out, i = "", 0
    while i < len(s):
        if i + 2 < len(s) and s[i + 1] == "-":
            out += "".join(chr(c) for c in range(ord(s[i]), ord(s[i + 2]) + 1))
            i += 3
        else:
            out += s[i]
            i += 1
    return out


def f_sed(state, args, stdin, o, root):
    inplace = any(a.startswith("-i") for a in args)
    quiet = "-n" in args
    pos = [a for a in args if not a.startswith("-")]
    exprs = []
    i = 0
    rest = []
    while i < len(args):
        a = args[i]
        if a == "-e" and i + 1 < len(args):
            exprs.append(args[i + 1])
            i += 1
        elif not a.startswith("-"):
            rest.append(a)
        i += 1
    if not exprs and rest:
        exprs, rest = [rest[0]], rest[1:]
    if not exprs:
        o.err("sed: no script command has been specified", 1)
        return
    lines = _input_lines(state, rest, stdin, o, "sed")
    if lines is None:
        return
    out = []
    for ln in lines:
        keep = True
        for ex in exprs:
            m = re.fullmatch(r"(?:(\d+)(?:,(\d+))?)?s(.)(.*?)(?<!\\)\3(.*?)(?<!\\)\3([gpI]*)", ex)
            d = re.fullmatch(r"/(.*)/d", ex)
            p = re.fullmatch(r"(\d+)(?:,(\d+))?p", ex)
            if m:
                pat, rep, fl = m.group(4), m.group(5), m.group(6)
                try:
                    ln = re.sub(pat, re.sub(r"\\(\d)", r"\\\1", rep.replace("&", r"\g<0>")), ln, count=0 if "g" in fl else 1, flags=re.I if "I" in fl else 0)
                except re.error:
                    o.err("sed: -e expression #1: invalid regex", 1)
                    return
            elif d and re.search(d.group(1), ln):
                keep = False
            elif not (p or d):
                o.err(f"sed: -e expression #1, char 1: unknown command: `{ex[:1]}'", 1)
                return
        if keep:
            out.append(ln)
    if inplace and rest:
        node = files(state).get(fkey(state, rest[0]))
        if node is not None:
            if _root_only(abspath(state, rest[0])) and not root:
                o.err(f"sed: couldn't open temporary file {posixpath.dirname(rest[0])}/sedXXXX: Permission denied", 4)
                return
            node["content"] = "\n".join(out) + "\n"
        return
    if not quiet:
        for ln in out:
            o.p(ln)


def f_tee(state, args, stdin, o, root):
    append = "-a" in args
    paths = [a for a in args if not a.startswith("-")]
    body = "\n".join(stdin or []) + ("\n" if stdin else "")
    for p in paths:
        cur = Out()
        a = abspath(state, p)
        if _root_only(a) and not root:
            o.err(f"tee: {p}: Permission denied", 1)
            continue
        if not _write_host(state, p, body, append, True, cur):
            for ln in cur.lines:
                o.err(ln.replace("bash:", "tee:"), 1)
    for ln in stdin or []:
        o.p(ln)


def f_xargs(state, args, stdin, o, root):
    one_per, repl, cmd, i = False, None, [], 0
    while i < len(args):
        a = args[i]
        if a in ("-n1", "-n", "-L1"):
            one_per = True
            if a == "-n":
                i += 1
        elif a == "-I" and i + 1 < len(args):
            repl = args[i + 1]
            i += 1
        elif a.startswith("-I") and len(a) > 2:
            repl = a[2:]
        elif a in ("-r", "--no-run-if-empty", "-0", "-t"):
            pass
        else:
            cmd = args[i:]
            break
        i += 1
    items = [w for ln in (stdin or []) for w in ln.split()]
    if not cmd:
        cmd = ["echo"]
    if not items and ("-r" in args or "--no-run-if-empty" in args):
        return
    runs: list[list[str]] = []
    if repl:
        runs = [[c.replace(repl, it) for c in cmd] for it in items]
    elif one_per:
        runs = [cmd + [it] for it in items]
    else:
        runs = [cmd + items]
    code = 0
    for argv in runs:
        res = run_command(state, argv, None, root)
        base = len(o.lines)
        o.lines += res.lines
        o.elines |= {base + k for k in res.elines}
        if res.code:
            code = res.code
    o.code = code


# ── host builtins ───────────────────────────────────────────────────────────

def h_echo(state, args, stdin, o, root):
    interp = "-e" in args
    nonl = "-n" in args
    words = [a for a in args if a not in ("-e", "-n", "-ne", "-en")]
    text = " ".join(words)
    if interp:
        text = text.replace("\\n", "\n").replace("\\t", "\t")
    if nonl:
        o.lines.append(text)
    else:
        o.p(text)


def h_printf(state, args, stdin, o, root):
    if not args:
        return
    fmt, vals = args[0].replace("\\n", "\n").replace("\\t", "\t"), args[1:]
    try:
        n_spec = len(re.findall(r"%[sd]", fmt))
        if n_spec:
            chunks = [vals[k:k + n_spec] for k in range(0, max(len(vals), 1), n_spec)] or [[]]
            text = "".join(re.sub(r"%([sd])", lambda m, it=iter(ch): str(next(it, "")), fmt) for ch in chunks)
        else:
            text = fmt
    except Exception:
        text = fmt
    for ln in text.rstrip("\n").split("\n") if text else []:
        o.p(ln)


def h_ls(state, args, stdin, o, root):
    long = any(a.startswith("-") and not a.startswith("--") and "l" in a for a in args)
    allf = any(a.startswith("-") and not a.startswith("--") and "a" in a for a in args)
    human = any(a.startswith("-") and not a.startswith("--") and "h" in a for a in args)
    tgt = [a for a in args if not a.startswith("-")] or ["."]
    for t in tgt:
        a = abspath(state, t)
        key = fkey(state, t)
        node = files(state).get(key)
        if node is not None:
            o.p(_ls_file(t, node, long, len(node["content"]), human))
            continue
        if _root_only(a) and not root and _virtual_dir(state, a) is not None and a != "/etc/docker":
            o.err(f"ls: cannot open directory '{t}': Permission denied", 2)
            continue
        size = _virtual_file_size(state, a)
        if size is not None:
            o.p(f"-rw-r----- 1 root root {_human_size(size, human):>6} Oct  9 12:00 {a}" if long else a)
            continue
        hd = rtm.rt(state).get("hostdirs", {}).get(a)
        if hd is not None:
            if len(tgt) > 1:
                o.p(f"{t}:")
            for k in sorted(hd):
                if k != "/":
                    o.p(rtm._ls_line(k.lstrip("/"), hd[k], False) if long else k.lstrip("/"))
            continue
        vd = _virtual_dir(state, a)
        if vd is not None:
            if long:
                o.p(f"total {len(vd)}")
                for n in vd:
                    sz = _virtual_file_size(state, posixpath.join(a, n)) if a != "/etc/docker" else len(files(state).get(dmn.DAEMON_JSON, {}).get("content", ""))
                    o.p(f"-rw-r--r-- 1 root root {_human_size(sz or 4096, human):>6} Oct  9 12:00 {n}")
            else:
                for n in vd:
                    o.p(n)
            continue
        if a == PROJECT_DIR or key == "":
            names = sorted({k.split("/")[0] for k in files(state) if not k.startswith("/")})
            if not allf:
                names = [n for n in names if not n.startswith(".")]
            if long:
                o.p(f"total {len(names)}")
            for n in names:
                nd = files(state).get(n)
                o.p(_ls_file(n, nd, True, len(nd["content"]), human) if (long and nd) else n)
            continue
        o.err(f"ls: cannot access '{t}': No such file or directory", 2)


def _ls_file(name: str, node: dict, long: bool, size: int, human: bool) -> str:
    if not long:
        return name
    mode = int(node.get("mode", "0644")[-3:], 8)
    rwx = "".join(("r" if mode & b else "-") + ("w" if mode & (b >> 1) else "-") + ("x" if mode & (b >> 2) else "-") for b in (0o400, 0o040, 0o004))
    return f"-{rwx} 1 labuser labuser {_human_size(size, human):>6} Oct  9 12:00 {name}"


def h_touch(state, args, stdin, o, root):
    for p in [a for a in args if not a.startswith("-")]:
        if _root_only(abspath(state, p)) and not root:
            o.err(f"touch: cannot touch '{p}': Permission denied", 1)
            continue
        key = fkey(state, p)
        if "/" in key and not key.startswith("/"):
            o.err(f"touch: cannot touch '{p}': No such file or directory", 1)
            continue
        files(state).setdefault(key, {"content": "", "mode": "0644"})


def h_rm(state, args, stdin, o, root):
    force = any(a.startswith("-") and "f" in a for a in args)
    for p in [a for a in args if not a.startswith("-")]:
        if _root_only(abspath(state, p)) and not root:
            o.err(f"rm: cannot remove '{p}': Permission denied", 1)
            continue
        key = fkey(state, p)
        if key in files(state):
            del files(state)[key]
            cli.evidence(state, "rm", key)
        elif not force:
            o.err(f"rm: cannot remove '{p}': No such file or directory", 1)


def h_cp(state, args, stdin, o, root):
    pos = [a for a in args if not a.startswith("-")]
    if len(pos) < 2:
        o.err("cp: missing destination file operand", 1)
        return
    dst = pos[-1]
    for s in pos[:-1]:
        node = files(state).get(fkey(state, s))
        if node is None:
            o.err(f"cp: cannot stat '{s}': No such file or directory", 1)
            continue
        key = fkey(state, dst)
        if key == "" or (key in files(state) and False):
            key = posixpath.basename(s)
        if abspath(state, dst) != PROJECT_DIR and _is_projdir(state, dst):
            key = posixpath.join(key, posixpath.basename(s))
        if _root_only(abspath(state, dst)) and not root:
            o.err(f"cp: cannot create regular file '{dst}': Permission denied", 1)
            continue
        files(state)[key] = {"content": node["content"], "mode": node.get("mode", "0644")}


def _is_projdir(state: dict, p: str) -> bool:
    return abspath(state, p) == PROJECT_DIR


def h_mv(state, args, stdin, o, root):
    pos = [a for a in args if not a.startswith("-")]
    if len(pos) != 2:
        o.err("mv: missing destination file operand after '" + (pos[0] if pos else "") + "'", 1)
        return
    s, d = pos
    node = files(state).get(fkey(state, s))
    if node is None:
        o.err(f"mv: cannot stat '{s}': No such file or directory", 1)
        return
    key = fkey(state, d)
    if _is_projdir(state, d) or key == "":
        key = posixpath.basename(s)
    files(state)[key] = node
    if fkey(state, s) != key:
        del files(state)[fkey(state, s)]


def h_mkdir(state, args, stdin, o, root):
    for p in [a for a in args if not a.startswith("-")]:
        full = abspath(state, p)
        if _root_only(full) and not root:
            o.err(f"mkdir: cannot create directory '{p}': Permission denied", 1)
            continue
        rtm.rt(state).setdefault("hostdirs", {}).setdefault(full, {"/": {"dir": True, "mode": "0755", "uid": 1000, "gid": 1000}})


def h_id(state, args, stdin, o, root):
    if root:
        o.p("uid=0(root) gid=0(root) groups=0(root)")
    else:
        o.p("uid=1000(labuser) gid=1000(labuser) groups=1000(labuser),27(sudo),998(docker)")


def h_whoami(state, args, stdin, o, root):
    o.p("root" if root else "labuser")


def h_env(state, args, stdin, o, root):
    for k, v in sorted(shell_env(state).items()):
        o.p(f"{k}={v}")


def h_printenv(state, args, stdin, o, root):
    env = shell_env(state)
    if args:
        for a in args:
            if a in env:
                o.p(env[a])
            else:
                o.code = 1
    else:
        h_env(state, args, stdin, o, root)


def h_export(state, args, stdin, o, root):
    env = shell_env(state)
    for a in args:
        if "=" in a:
            k, _, v = a.partition("=")
            env[k] = v
        elif a not in env:
            env[a] = ""


def h_unset(state, args, stdin, o, root):
    for a in args:
        shell_env(state).pop(a, None)


def h_which(state, args, stdin, o, root):
    known = {"docker": "/usr/bin/docker", "curl": "/usr/bin/curl", "ls": "/usr/bin/ls", "cat": "/usr/bin/cat", "grep": "/usr/bin/grep",
             "systemctl": "/usr/bin/systemctl", "sudo": "/usr/bin/sudo", "sh": "/usr/bin/sh", "bash": "/usr/bin/bash", "dockerd": "/usr/bin/dockerd",
             "containerd": "/usr/bin/containerd", "runc": "/usr/bin/runc"}
    for a in args:
        if a in known:
            o.p(known[a])
        else:
            o.code = 1


def h_type(state, args, stdin, o, root):
    for a in args:
        o.p(f"{a} is /usr/bin/{a}" if a in FILTERS or a in HOST or a == "docker" else f"bash: type: {a}: not found")


def h_uname(state, args, stdin, o, root):
    if "-r" in args:
        o.p("6.1.0-21-amd64")
    elif "-m" in args:
        o.p("x86_64")
    elif "-n" in args:
        o.p(HOSTNAME)
    else:
        o.p(f"Linux {HOSTNAME} 6.1.0-21-amd64 #1 SMP PREEMPT_DYNAMIC Debian 6.1.90-1 (2024-05-03) x86_64 GNU/Linux" if "-a" in args else "Linux")


def h_date(state, args, stdin, o, root):
    import time
    t = time.gmtime(rtm.BASE_EPOCH + rtm.rt(state).get("clock", 0))
    o.p(time.strftime("%a %b %d %H:%M:%S UTC %Y", t))


def h_hostname(state, args, stdin, o, root):
    o.p(HOSTNAME)


def h_uptime(state, args, stdin, o, root):
    o.p(" 12:00:00 up 41 days,  3:12,  1 user,  load average: 0.12, 0.08, 0.05")


def h_df(state, args, stdin, o, root):
    cli.evidence(state, "df", "")
    human = any("h" in a for a in args if a.startswith("-") and not a.startswith("--"))
    u = dmn.host_usage_gb(state)
    tot = u["total"]
    rows = [("Filesystem", "Size", "Used", "Avail", "Use%", "Mounted on"),
            ("/dev/vda1", f"{tot:.0f}G", f"{u['used']:.1f}G", f"{max(tot - u['used'], 0):.1f}G", f"{u['pct']}%", "/"),
            ("tmpfs", "3.9G", "0", "3.9G", "0%", "/dev/shm")]
    if not human:
        rows = [("Filesystem", "1K-blocks", "Used", "Available", "Use%", "Mounted on")] + [
            (r[0], str(int(float(r[1].rstrip("G")) * 1048576)), str(int(float(r[2].rstrip("G")) * 1048576) if r[2] != "0" else 0),
             str(int(float(r[3].rstrip("G")) * 1048576)), r[4], r[5]) for r in rows[1:]]
    w = [max(len(r[i]) for r in rows) for i in range(6)]
    for r in rows:
        o.p("  ".join(r[i].ljust(w[i]) if i in (0, 5) else r[i].rjust(w[i]) for i in range(6)))


def h_free(state, args, stdin, o, root):
    mb = "-m" in args or "-h" not in args
    o.p("               total        used        free      shared  buff/cache   available")
    o.p("Mem:            7957        1840        3911          24        2205        5846" if "-m" in args else
        "Mem:           7.8Gi       1.8Gi       3.8Gi        24Mi       2.2Gi       5.7Gi")
    o.p("Swap:              0           0           0")


def h_du(state, args, stdin, o, root):
    cli.evidence(state, "du", " ".join(args))
    human = any(a.startswith("-") and not a.startswith("--") and "h" in a for a in args)
    summ = any(a.startswith("-") and not a.startswith("--") and "s" in a for a in args)
    paths = [a for a in args if not a.startswith("-")] or ["."]
    for p in paths:
        a = abspath(state, p)
        if _root_only(a) and not root:
            o.err(f"du: cannot read directory '{p}': Permission denied" if _virtual_dir(state, a) is not None else f"du: cannot access '{p}': Permission denied", 1)
            continue
        sz = _virtual_file_size(state, a)
        if sz is None:
            for c in state.get("containers", []):
                if a == f"/var/lib/docker/containers/{cli.full_id(c)}":
                    sz = dmn.log_bytes(c) + 4096
            for v in state.get("volumes", []):
                if a in (f"/var/lib/docker/volumes/{v['name']}", f"/var/lib/docker/volumes/{v['name']}/_data"):
                    sz = int(v.get("sizeMb", 0) * 1048576) + 4096
            if a == "/var/lib/docker/containers":
                sz = sum(dmn.log_bytes(c) + 8192 for c in state.get("containers", []))
            if a == "/var/lib/docker/volumes":
                sz = sum(int(v.get("sizeMb", 0) * 1048576) for v in state.get("volumes", []))
            if a == "/var/lib/docker":
                u = dmn.host_usage_gb(state)
                sz = int((u["used"] - dmn.disk(state)["other_used_gb"]) * 1073741824)
        if sz is None:
            node = files(state).get(fkey(state, p))
            sz = len(node["content"]) if node else None
        if sz is None:
            o.err(f"du: cannot access '{p}': No such file or directory", 1)
            continue
        o.p(f"{_human_size(sz, human) if human else max(1, sz // 1024)}\t{p}")


def h_history(state, args, stdin, o, root):
    for k, ln in enumerate(rtm.rt(state).get("history", [])[-50:], 1):
        o.p(f"{k:>5}  {ln}")


def h_systemctl(state, args, stdin, o, root):
    dmn.systemctl(state, args, o, rtm.rt(state).get("_root", False))
    verb = next((a for a in args if not a.startswith("-")), "")
    cli.evidence(state, "systemctl-status" if verb in ("status", "is-active", "is-enabled", "cat", "list-units") else "systemctl",
                 " ".join(a for a in args if not a.startswith("-")))


def h_journalctl(state, args, stdin, o, root):
    dmn.journalctl(state, args, o, rtm.rt(state).get("_root", False))
    cli.evidence(state, "journalctl", " ".join(args))


def h_dockerd(state, args, stdin, o, root):
    if any(a.startswith("--validate") for a in args) or "--validate" in args:
        cfg_file = next((a.split("=", 1)[1] for a in args if a.startswith("--config-file=")), dmn.DAEMON_JSON)
        if cfg_file != dmn.DAEMON_JSON:
            o.err(f"unable to configure the Docker daemon with file {cfg_file}: open {cfg_file}: no such file or directory", 1)
            return
        errs, _ = dmn.validate(state)
        if errs:
            o.err(errs[0].replace("unable to configure the Docker daemon with file", "unable to configure the Docker daemon with file"), 1)
        else:
            o.p("configuration OK")
        cli.evidence(state, "dockerd-validate", "")
    elif "--version" in args or "-v" in args:
        o.p("Docker version 24.0.7, build 311b9ff")
    else:
        o.err("dockerd: this host runs dockerd under systemd; use `sudo systemctl restart docker` (dockerd --validate checks daemon.json)", 1)


def h_editor(state, args, stdin, o, root):
    o.err("This terminal is a line shell: edit files in the Files tab (or write with `echo ... | sudo tee path`), then re-run your command.", 1)


def h_find(state, args, stdin, o, root):
    name = next((args[i + 1] for i, a in enumerate(args) if a == "-name" and i + 1 < len(args)), None)
    for k in sorted(k for k in files(state) if not k.startswith("/")):
        if name is None or fnmatch.fnmatch(posixpath.basename(k), name):
            o.p("./" + k)


def h_test(state, args, stdin, o, root):
    a = [x for x in args if x != "]"]
    ok = False
    if len(a) == 2 and a[0] in ("-f", "-e", "-s", "-d", "-x"):
        node = files(state).get(fkey(state, a[1]))
        if a[0] == "-x":
            ok = bool(node) and int(node.get("mode", "0644")[-3:], 8) & 0o111 != 0
        elif a[0] == "-d":
            ok = _is_projdir(state, a[1]) or _virtual_dir(state, abspath(state, a[1])) is not None
        else:
            ok = node is not None or (a[0] == "-e" and _virtual_dir(state, abspath(state, a[1])) is not None)
    elif len(a) == 3 and a[1] in ("=", "=="):
        ok = a[0] == a[2]
    elif len(a) == 3 and a[1] == "!=":
        ok = a[0] != a[2]
    elif len(a) == 2 and a[0] == "-z":
        ok = a[1] == ""
    elif len(a) == 2 and a[0] == "-n":
        ok = a[1] != ""
    o.code = 0 if ok else 1


def h_ip(state, args, stdin, o, root):
    sub = args[0] if args else ""
    if sub in ("a", "addr", "address"):
        o.p("1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN\n    inet 127.0.0.1/8 scope host lo")
        o.p("2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP\n    inet 10.116.0.2/20 brd 10.116.15.255 scope global eth0")
        bip = dmn.bridge_subnet(state)
        o.p(f"3: docker0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP\n    inet {bip} brd {bip.rsplit('.', 1)[0]}.255 scope global docker0")
        for n in state.get("networks", []):
            if n["name"] not in rtm.DEFAULT_NETS and n.get("subnet"):
                o.p(f"{4 + state['networks'].index(n)}: br-{n['id'][:12]}: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP\n    inet {n.get('gateway', '')}/{n['subnet'].split('/')[1]} scope global br-{n['id'][:12]}")
    elif sub in ("r", "route"):
        o.p("default via 10.116.0.1 dev eth0 proto dhcp src 10.116.0.2")
        o.p("10.116.0.0/20 dev eth0 proto kernel scope link src 10.116.0.2")
        o.p(f"{dmn.bridge_subnet(state).split('.')[0]}.{dmn.bridge_subnet(state).split('.')[1]}.0.0/{dmn.bridge_subnet(state).split('/')[1]} dev docker0 proto kernel scope link src {dmn.bridge_subnet(state).split('/')[0]}")
        for n in state.get("networks", []):
            if n["name"] not in rtm.DEFAULT_NETS and n.get("subnet"):
                o.p(f"{n['subnet']} dev br-{n['id'][:12]} proto kernel scope link src {n.get('gateway', '')}")
        for rt_ in rtm.rt(state).get("host_routes", []):
            o.p(rt_)
    else:
        o.err("Usage: ip [ OPTIONS ] OBJECT { COMMAND | help }  (this lab terminal supports `ip addr` and `ip route`)", 1)


def h_pwd(state, args, stdin, o, root):
    o.p(cwd(state))


def h_cd(state, args, stdin, o, root):
    t = args[0] if args else "~"
    a = abspath(state, t)
    if a == PROJECT_DIR or _virtual_dir(state, a) is not None or a in rtm.rt(state).get("hostdirs", {}):
        rtm.rt(state)["cwd"] = a
        shell_env(state)["PWD"] = a
    else:
        o.err(f"bash: cd: {t}: No such file or directory", 1)


def h_true(state, args, stdin, o, root):
    return


def h_false(state, args, stdin, o, root):
    o.code = 1


def h_exit(state, args, stdin, o, root):
    return


def h_sleep(state, args, stdin, o, root):
    try:
        n = int(float(args[0])) if args else 0
    except ValueError:
        o.err(f"sleep: invalid time interval '{args[0]}'", 1)
        return
    rtm.advance(state, n)


def h_clear(state, args, stdin, o, root):
    return


def h_chmod(state, args, stdin, o, root):
    pos = [a for a in args if not a.startswith("-")]
    if len(pos) < 2:
        o.err("chmod: missing operand", 1)
        return
    rec = any(a.startswith("-") and "R" in a for a in args)
    for p in pos[1:]:
        key = fkey(state, p)
        r = rtm.rt(state)
        node = files(state).get(key)
        hd = r.get("hostdirs", {}).get(abspath(state, p))
        keys = [key] if node else []
        if rec and (key == "" or _is_projdir(state, p)):
            keys = [k for k in files(state) if not k.startswith("/")]
        for k in keys:
            if not rtm._mode_apply(files(state)[k], pos[0]):
                o.err(f"chmod: invalid mode: '{pos[0]}'", 1)
                return
        if not keys:
            tgt = (hd or {}).get("/")
            if tgt is None:
                o.err(f"chmod: cannot access '{p}': No such file or directory", 1)
                continue
            if _root_only(abspath(state, p)) and not root:
                o.err(f"chmod: changing permissions of '{p}': Operation not permitted", 1)
                continue
            if not rtm._mode_apply(tgt, pos[0]):
                o.err(f"chmod: invalid mode: '{pos[0]}'", 1)
        elif _root_only(abspath(state, p)) and not root:
            o.err(f"chmod: changing permissions of '{p}': Operation not permitted", 1)


def h_chown(state, args, stdin, o, root):
    pos = [a for a in args if not a.startswith("-")]
    if len(pos) < 2:
        o.err("chown: missing operand", 1)
        return
    u, _, g = pos[0].partition(":")
    if not (u.isdigit() or u in ("root", "labuser", "")) or (g and not (g.isdigit() or g in ("root", "labuser", "docker"))):
        o.err(f"chown: invalid user: '{pos[0]}'", 1)
        return
    num = lambda v: int(v) if v.isdigit() else 0 if v == "root" else 1000
    for p in pos[1:]:
        hd = rtm.rt(state).get("hostdirs", {}).get(abspath(state, p))
        if hd is None:
            if fkey(state, p) in files(state):
                if not root:
                    o.err(f"chown: changing ownership of '{p}': Operation not permitted", 1)
                continue
            o.err(f"chown: cannot access '{p}': No such file or directory", 1)
            continue
        if not root and u and num(u) != 1000:
            o.err(f"chown: changing ownership of '{p}': Operation not permitted", 1)
            continue
        for k, nd in hd.items():
            if u:
                nd["uid"] = num(u)
            if g:
                nd["gid"] = num(g)


def h_ss(state, args, stdin, o, root):
    o.p(cli.host_ss(state))
    cli.evidence(state, "ss", "host")


def h_curl(state, args, stdin, o, root):
    cli.host_curl(state, args, o)


def h_ps(state, args, stdin, o, root):
    o.p("    PID TTY          TIME CMD")
    o.p("   4001 pts/0    00:00:00 bash")
    o.p("   4410 pts/0    00:00:00 ps")


def h_less(state, args, stdin, o, root):
    f_cat(state, args, stdin, o, root)


def h_basename(state, args, stdin, o, root):
    if args:
        o.p(posixpath.basename(args[0].rstrip("/")))


FILTERS = {
    "grep": f_grep, "egrep": f_grep, "head": f_head_tail("head"), "tail": f_head_tail("tail"), "wc": f_wc, "sort": f_sort,
    "uniq": f_uniq, "cut": f_cut, "awk": f_awk, "tr": f_tr, "sed": f_sed, "tee": f_tee, "xargs": f_xargs,
}
HOST = {
    "cat": f_cat, "echo": h_echo, "printf": h_printf, "ls": h_ls, "ll": lambda s, a, i, o, r: h_ls(s, ["-l"] + a, i, o, r),
    "touch": h_touch, "rm": h_rm, "cp": h_cp, "mv": h_mv, "mkdir": h_mkdir, "id": h_id, "whoami": h_whoami,
    "env": h_env, "printenv": h_printenv, "export": h_export, "unset": h_unset, "which": h_which, "type": h_type,
    "uname": h_uname, "date": h_date, "hostname": h_hostname, "uptime": h_uptime, "df": h_df, "free": h_free, "du": h_du,
    "history": h_history, "systemctl": h_systemctl, "journalctl": h_journalctl, "dockerd": h_dockerd,
    "vi": h_editor, "vim": h_editor, "nano": h_editor, "emacs": h_editor, "find": h_find, "test": h_test, "[": h_test,
    "ip": h_ip, "pwd": h_pwd, "cd": h_cd, "true": h_true, "false": h_false, "exit": h_exit, "sleep": h_sleep, "clear": h_clear,
    "chmod": h_chmod, "chown": h_chown, "ss": h_ss, "netstat": h_ss, "curl": h_curl, "ps": h_ps, "less": h_less, "more": h_less,
    "basename": h_basename, ":": h_true,
}
