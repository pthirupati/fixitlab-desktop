"""A tiny shell for the mesh console: `for` loops, `;` and `&&`, pipes, `$(...)`, and the coreutils learners pipe curl into.

Real Istio tutorials are full of `for i in $(seq 1 100); do curl -s http://reviews:9080/reviews/1 | grep -o '"version":"v[0-9]"'; done | sort | uniq -c`.
This module runs exactly that kind of line on top of the console's single-command interpreter (`simple(entry, line) -> (ok, out)`).
Not a general shell: no variables beyond the loop variable, no redirection to files, no functions, no globbing.
"""

from __future__ import annotations

import re

MAX_ITER = 300
MAX_DEPTH = 4


class ShellError(Exception):
    pass


def _scan(line: str, seps: tuple[str, ...]) -> list[str]:
    """Split `line` at top-level occurrences of any separator (outside quotes and $( ))."""
    out, cur, i, depth, q = [], [], 0, 0, None
    while i < len(line):
        ch = line[i]
        if q:
            cur.append(ch)
            if ch == q:
                q = None
            i += 1
            continue
        if ch in "'\"":
            q = ch
            cur.append(ch)
            i += 1
            continue
        if line.startswith("$(", i):
            depth += 1
            cur.append("$(")
            i += 2
            continue
        if ch == ")" and depth:
            depth -= 1
            cur.append(ch)
            i += 1
            continue
        if depth == 0:
            hit = next((s for s in seps if line.startswith(s, i)), None)
            if hit and not (hit == "|" and line.startswith("||", i)) and not (hit == ";" and False):
                out.append("".join(cur))
                cur = []
                i += len(hit)
                continue
        cur.append(ch)
        i += 1
    out.append("".join(cur))
    return out


def _subst(entry: dict, text: str, simple, depth: int) -> str:
    """Expand $(...) (not inside single quotes)."""
    res, i, q = [], 0, None
    while i < len(text):
        ch = text[i]
        if ch == "'" and q in (None, "'"):
            q = None if q == "'" else "'"
            res.append(ch)
            i += 1
            continue
        if ch == '"' and q in (None, '"'):
            q = None if q == '"' else '"'
            res.append(ch)
            i += 1
            continue
        if q != "'" and text.startswith("$(", i):
            j, d = i + 2, 1
            while j < len(text) and d:
                d += text[j] == "("
                d -= text[j] == ")"
                j += 1
            if d:
                raise ShellError("syntax error: unterminated $(")
            ok, out = run(entry, text[i + 2:j - 1], simple, depth + 1)
            if not ok:
                raise ShellError(out)
            res.append(out.rstrip("\n").replace("\n", " "))
            i = j
            continue
        res.append(ch)
        i += 1
    return "".join(res)


def _strip_redirects(stage: str) -> tuple[str, bool]:
    silent = False
    for pat in (r"\s2>\s*&1\b", r"\s2>\s*/dev/null\b"):
        stage = re.sub(pat, "", stage)
    m = re.search(r"\s>\s*/dev/null\b", stage)
    if m:
        silent = True
        stage = stage[:m.start()] + stage[m.end():]
    return stage.strip(), silent


def _words(s: str) -> list[str]:
    import shlex
    try:
        return shlex.split(s)
    except ValueError as exc:
        raise ShellError(f"syntax error: {exc}") from None


# ------------------------------------------------------------------------------------------------ stages

def _grep(args: list[str], lines: list[str]) -> list[str]:
    flags = {a for a in args if a.startswith("-") and not a.startswith("--") and len(a) > 1}
    letters = "".join(f.lstrip("-") for f in flags)
    rest = [a for a in args if a not in flags]
    pat = None
    if "-e" in args:
        pat = args[args.index("-e") + 1]
        rest = [a for a in rest if a not in ("-e", pat)]
    elif rest:
        pat = rest.pop(0)
    if pat is None:
        raise ShellError("usage: grep [-ovicE] pattern")
    if "F" in letters:
        pat = re.escape(pat)
    pat = pat.replace(r"\|", "|") if "E" not in letters else pat
    try:
        rx = re.compile(pat, re.I if "i" in letters else 0)
    except re.error as exc:
        raise ShellError(f"grep: {exc}") from None
    out: list[str] = []
    for ln in lines:
        hit = rx.search(ln)
        if "v" in letters:
            if not hit:
                out.append(ln)
        elif hit:
            out.extend([m.group(0) for m in rx.finditer(ln)] if "o" in letters else [ln])
    return [str(len(out))] if "c" in letters else out


def _sort(args: list[str], lines: list[str]) -> list[str]:
    letters = "".join(a.lstrip("-") for a in args if a.startswith("-"))
    if "n" in letters:
        def key(s):
            m = re.match(r"\s*(-?\d+(?:\.\d+)?)", s)
            return (float(m.group(1)) if m else 0.0, s)
        out = sorted(lines, key=key)
    else:
        out = sorted(lines)
    if "u" in letters:
        out = list(dict.fromkeys(out))
    return out[::-1] if "r" in letters else out


def _uniq(args: list[str], lines: list[str]) -> list[str]:
    groups: list[list] = []
    for ln in lines:
        if groups and groups[-1][0] == ln:
            groups[-1][1] += 1
        else:
            groups.append([ln, 1])
    if "-c" in args:
        return [f"{n:>7} {ln}" for ln, n in groups]
    return [ln for ln, _ in groups]


def _headtail(name: str, args: list[str], lines: list[str]) -> list[str]:
    n = 10
    for i, a in enumerate(args):
        if a == "-n" and i + 1 < len(args):
            n = int(args[i + 1])
        elif re.fullmatch(r"-\d+", a):
            n = int(a[1:])
        elif a.startswith("-n") and a[2:].isdigit():
            n = int(a[2:])
    return lines[:n] if name == "head" else lines[-n:] if n else []


def _awk(args: list[str], lines: list[str]) -> list[str]:
    prog = next((a for a in args if "print" in a), "")
    m = re.search(r"print\s+(.*?)\s*\}", prog)
    if not m:
        raise ShellError("awk: only '{print $N, ...}' is supported in this console")
    sep = None
    if "-F" in args:
        sep = args[args.index("-F") + 1]
    cols = [c.strip() for c in m.group(1).split(",")]
    out = []
    for ln in lines:
        f = ln.split(sep) if sep else ln.split()
        vals = []
        for c in cols:
            if c == "$0":
                vals.append(ln)
            elif re.fullmatch(r"\$\d+", c):
                i = int(c[1:])
                vals.append(f[i - 1] if 0 < i <= len(f) else "")
            elif c == "NF":
                vals.append(str(len(f)))
            else:
                vals.append(c.strip('"'))
        out.append(" ".join(vals))
    return out


def _cut(args: list[str], lines: list[str]) -> list[str]:
    d = "\t"
    f = None
    for i, a in enumerate(args):
        if a == "-d" and i + 1 < len(args):
            d = args[i + 1]
        elif a.startswith("-d") and len(a) > 2:
            d = a[2:]
        elif a == "-f" and i + 1 < len(args):
            f = args[i + 1]
        elif a.startswith("-f") and len(a) > 2:
            f = a[2:]
    if not f:
        raise ShellError("cut: you must specify a list of fields (-f)")
    idx = [int(x) for x in f.split(",") if x.isdigit()]
    return [d.join(p[i - 1] for i in idx if i <= len(p)) for p in (ln.split(d) for ln in lines)]


def _sed(args: list[str], lines: list[str]) -> list[str]:
    expr = next((a for a in args if a.startswith("s") and len(a) > 3), "")
    if not expr or expr[1] in " ":
        raise ShellError("sed: only 's/pattern/replacement/[g]' is supported in this console")
    sep = expr[1]
    parts = expr.split(sep)
    if len(parts) < 3:
        raise ShellError("sed: unterminated `s' command")
    try:
        rx = re.compile(parts[1])
    except re.error as exc:
        raise ShellError(f"sed: {exc}") from None
    g = len(parts) > 3 and "g" in parts[3]
    return [rx.sub(parts[2], ln, count=0 if g else 1) for ln in lines]


def _stage(cmd: str, text: str) -> str:
    words = _words(cmd)
    if not words:
        return text
    name, args = words[0], words[1:]
    lines = text.split("\n") if text != "" else []
    if name == "grep" or name == "egrep":
        out = _grep((["-E"] if name == "egrep" else []) + args, lines)
    elif name == "sort":
        out = _sort(args, lines)
    elif name == "uniq":
        out = _uniq(args, lines)
    elif name in ("head", "tail"):
        out = _headtail(name, args, lines)
    elif name == "wc":
        n = "-w" in args and sum(len(ln.split()) for ln in lines) or ("-c" in args and len(text)) or len(lines)
        out = [str(n)]
    elif name == "awk":
        out = _awk(args, lines)
    elif name == "cut":
        out = _cut(args, lines)
    elif name == "sed":
        out = _sed(args, lines)
    elif name == "cat":
        out = lines
    elif name == "tee":
        out = lines
    else:
        raise ShellError(f"{name}: command not found (this console pipes into grep, sort, uniq, head, tail, wc, awk, cut and sed)")
    return "\n".join(out)


# ------------------------------------------------------------------------------------------------ for loops

_FOR = re.compile(r"^\s*for\s+(\w+)\s+in\s+(.+?)\s*;\s*do\s+(.+)$", re.S)


def _expand_list(entry: dict, spec: str, simple, depth: int) -> list[str]:
    spec = _subst(entry, spec, simple, depth)
    out: list[str] = []
    for w in _words(spec):
        m = re.fullmatch(r"\{(-?\d+)\.\.(-?\d+)\}", w)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out.extend(str(i) for i in (range(a, b + 1) if a <= b else range(a, b - 1, -1)))
        else:
            out.extend(w.split("\n"))
    # `seq` output arrives as "1 2 3": already split by _words
    return out


def _seq(args: list[str]) -> str:
    nums = [int(x) for x in args if re.fullmatch(r"-?\d+", x)]
    if len(nums) == 1:
        a, s, b = 1, 1, nums[0]
    elif len(nums) == 2:
        a, s, b = nums[0], 1, nums[1]
    elif len(nums) == 3:
        a, s, b = nums
    else:
        raise ShellError("seq: missing operand")
    if s == 0:
        raise ShellError("seq: invalid zero increment")
    return "\n".join(str(i) for i in (range(a, b + 1, s) if s > 0 else range(a, b - 1, s)))


def run(entry: dict, line: str, simple, depth: int = 0) -> tuple[bool, str]:
    """Run one console line. `simple(entry, line) -> (ok, out)` executes a single command without shell syntax."""
    if depth > MAX_DEPTH:
        return False, "syntax error: command substitution nested too deeply"
    line = line.strip()
    try:
        return _run(entry, line, simple, depth)
    except ShellError as exc:
        return False, str(exc)


def _run(entry: dict, line: str, simple, depth: int) -> tuple[bool, str]:
    if line.startswith("seq "):
        return True, _seq(_words(line)[1:])
    m = _FOR.match(line)
    if m:
        var, spec, rest = m.group(1), m.group(2), m.group(3)
        j = rest.rfind("done")
        if j < 0 or not re.search(r";\s*$", rest[:j]):
            return False, "syntax error: expected `; done` to close the for loop"
        body = re.sub(r";\s*$", "", rest[:j])
        tail = rest[j + 4:].strip()
        values = _expand_list(entry, spec, simple, depth)
        if len(values) > MAX_ITER:
            return False, f"this console runs at most {MAX_ITER} iterations per loop"
        outs, ok = [], True
        for v in values:
            b = re.sub(r"\$\{%s\}|\$%s\b" % (var, var), v, body)
            ok, out = _run_seq(entry, b, simple, depth)
            if out != "":
                outs.append(out)
        text = "\n".join(outs)
        if tail.startswith("|"):
            return _pipe_tail(text, tail[1:], ok)
        return ok, text
    return _run_seq(entry, line, simple, depth)


def _pipe_tail(text: str, stages: str, ok: bool) -> tuple[bool, str]:
    for st in _scan(stages, ("|",)):
        text = _stage(st.strip(), text)
        ok = True
    return ok, text


def _run_seq(entry: dict, line: str, simple, depth: int) -> tuple[bool, str]:
    outs, ok = [], True
    parts = _scan(line, ("&&", ";"))
    for i, part in enumerate(parts):
        part = part.strip()
        if not part:
            continue
        ok, out = _run_pipeline(entry, part, simple, depth)
        if out != "":
            outs.append(out)
        if not ok and i + 1 < len(parts) and "&&" in line:
            break
    return ok, "\n".join(outs)


def _run_pipeline(entry: dict, line: str, simple, depth: int) -> tuple[bool, str]:
    stages = [s.strip() for s in _scan(line, ("|",))]
    first, silent = _strip_redirects(stages[0])
    first = _subst(entry, first, simple, depth)
    if first.startswith("seq "):
        ok, out = True, _seq(_words(first)[1:])
    elif first.startswith("echo"):
        ok, out = True, " ".join(_words(first)[1:])
    else:
        ok, out = simple(entry, first)
    if silent:
        out = ""
    for st in stages[1:]:
        st, _ = _strip_redirects(st)
        out = _stage(_subst(entry, st, simple, depth), out)
        ok = True
    return ok, out
