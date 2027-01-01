"""Text-processing commands for the Linux-lab world: grep, sed, awk, sort, with POSIX regex semantics.

The base shell's `awk` silently printed its input for any program it did not understand and its `sed` only knew
`s/a/b/ file`.  These implementations follow GNU grep/sed/gawk grammar for the subset below and reject everything else
with the tool's own error text.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from .shell_limits import ShellLimit
from .lw_core import CmdOut, UsageErr, ap, can_state_read, exists, fail, is_dir, node, ok, parse_opts

POSIX_CLASSES = {
    "alpha": "a-zA-Z", "digit": "0-9", "alnum": "a-zA-Z0-9", "upper": "A-Z", "lower": "a-z", "space": r" \t\n\r\f\v",
    "blank": r" \t", "punct": r"!-/:-@\[-`{-~", "xdigit": "0-9A-Fa-f", "word": r"\w", "cntrl": r"\x00-\x1f", "print": r" -~",
    "graph": r"!-~",
}


def to_py_regex(pat: str, ere: bool) -> str:
    """Translate a POSIX BRE/ERE (GNU flavour) into a Python regex."""
    out: list[str] = []
    i, n = 0, len(pat)
    while i < n:
        c = pat[i]
        if c == "[":
            j = i + 1
            neg = ""
            if j < n and pat[j] == "^":
                neg = "^"
                j += 1
            body = ""
            if j < n and pat[j] == "]":
                body += r"\]"
                j += 1
            while j < n and pat[j] != "]":
                if pat[j] == "[" and j + 1 < n and pat[j + 1] == ":":
                    end = pat.find(":]", j + 2)
                    if end != -1:
                        body += POSIX_CLASSES.get(pat[j + 2:end], "")
                        j = end + 2
                        continue
                if pat[j] == "\\":
                    body += r"\\"
                elif pat[j] in "[]^" and not (pat[j] == "^" and j == i + 1):
                    body += "\\" + pat[j]
                else:
                    body += pat[j]
                j += 1
            out.append("[" + neg + body + "]")
            i = j + 1
            continue
        if c == "\\" and i + 1 < n:
            d = pat[i + 1]
            if not ere and d in "(){}|+?":
                out.append(d if d in "(){}|+?" else re.escape(d))
            elif d == "<" or d == ">":
                out.append(r"\b")
            elif d in "wWsSbB":
                out.append("\\" + d)
            elif d in "123456789":
                out.append("\\" + d)
            elif d == "n":
                out.append("\n")
            elif d == "t":
                out.append("\t")
            else:
                out.append(re.escape(d))
            i += 2
            continue
        if not ere and c in "(){}|+?":
            out.append("\\" + c)
        elif c == "*" and (not out or out[-1] in ("(", "|", "^")) and not ere:
            out.append(r"\*")
        elif not ere and c == "$" and not (i == n - 1 or pat[i + 1:i + 3] in ("\\)", "\\|")):
            out.append(r"\$")  # a BRE `$` is an anchor only at the end of the pattern or a group
        elif not ere and c == "^" and not (i == 0 or pat[max(0, i - 2):i] in ("\\(", "\\|")):
            out.append(r"\^")
        elif c == "." or c in "^$*" or ere and c in "(){}|+?":
            out.append(c)
        else:
            out.append(re.escape(c) if not c.isalnum() and c not in " _-,:;=@%&!#~/<>'\"" else c)
        i += 1
    return "".join(out)


def _compile(pat: str, ere: bool, ignore: bool = False, fixed: bool = False):
    if fixed:
        return re.compile(re.escape(pat), re.I if ignore else 0)
    try:
        return re.compile(to_py_regex(pat, ere), re.I if ignore else 0)
    except re.error:
        raise UsageErr("Unmatched ( or \\(" if "(" in pat else "Invalid regular expression", 2)


# --------------------------------------------------------------------------- input helpers
def read_inputs(shell, cmd: str, files: list[str], *, allow_dirs: bool = False) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """[(name, lines)] for each file (or stdin), plus error lines."""
    st = shell.state
    errs: list[str] = []
    if not files:
        data = getattr(shell, "_stdin", None)
        return [("(standard input)", (data or "").splitlines())], errs
    res = []
    for f in files:
        if f == "-":
            res.append(("(standard input)", (getattr(shell, "_stdin", None) or "").splitlines()))
            continue
        p = ap(st, f)
        n = node(st, p)
        if n is None or n.get("type") != "file":
            if is_dir(st, p):
                errs.append(f"{cmd}: {f}: Is a directory")
            else:
                errs.append(f"{cmd}: {f}: No such file or directory")
            continue
        if not can_state_read(st, p):
            errs.append(f"{cmd}: {f}: Permission denied")
            continue
        res.append((f, (n.get("content") or "").split("\n")[:-1] if (n.get("content") or "").endswith("\n")
                    else (n.get("content") or "").split("\n") if n.get("content") else []))
    return res, errs


# --------------------------------------------------------------------------- grep
def cmd_grep(shell, args: list[str], prog: str = "grep") -> CmdOut:
    st = shell.state
    try:
        o, operands = parse_opts(prog, args, "EFGPivcnolLqsrRhHwxe:f:A:B:C:m:Z", [
            "extended-regexp", "fixed-strings", "ignore-case", "invert-match", "count", "line-number", "only-matching",
            "files-with-matches", "files-without-match", "quiet", "silent", "recursive", "no-filename", "with-filename",
            "word-regexp", "line-regexp", "regexp=", "file=", "after-context=", "before-context=", "context=", "max-count=",
            "no-messages", "color=", "colour=", "text", "include=", "exclude=", "null", "basic-regexp", "binary-files="])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'grep --help'", "Usage: grep [OPTION]... PATTERNS [FILE]...\nTry 'grep --help'"), 2)
    if prog == "egrep":
        o["E"] = True
    if o.get("P"):
        return fail("grep: Perl regular expressions (-P) are not available in this lab terminal; use -E", 2)
    pats = [v for k, v in o["_all"] if k in ("e", "regexp")]
    from_file = False
    for k, v in o["_all"]:
        if k in ("f", "file"):
            text = st.read_file(ap(st, v))
            if text is None:
                return fail(f"grep: {v}: No such file or directory", 2)
            from_file = True
            pats.extend(text.splitlines())
    if not pats and not from_file:
        if not operands:
            return fail("Usage: grep [OPTION]... PATTERNS [FILE]...\nTry 'grep --help' for more information.", 2)
        pats = [operands.pop(0)]
    ere = bool(o.get("E") or o.get("extended-regexp"))
    fixed = bool(o.get("F") or o.get("fixed-strings"))
    ign = bool(o.get("i") or o.get("ignore-case"))
    try:
        rxs = []
        for p in pats:
            for part in p.split("\n"):
                rxs.append(_compile(part, ere, ign, fixed))
    except UsageErr as e:
        return fail(f"grep: {e.msg}", 2)
    word, linex = bool(o.get("w") or o.get("word-regexp")), bool(o.get("x") or o.get("line-regexp"))
    inv, count, num = bool(o.get("v") or o.get("invert-match")), bool(o.get("c") or o.get("count")), bool(o.get("n") or o.get("line-number"))
    only, lfiles = bool(o.get("o") or o.get("only-matching")), bool(o.get("l") or o.get("files-with-matches"))
    lnofiles = bool(o.get("L") or o.get("files-without-match"))
    quiet = bool(o.get("q") or o.get("quiet") or o.get("silent"))
    recursive = bool(o.get("r") or o.get("R") or o.get("recursive"))
    after = int(o.get("A") or o.get("after-context") or o.get("C") or o.get("context") or 0)
    before = int(o.get("B") or o.get("before-context") or o.get("C") or o.get("context") or 0)
    maxc = int(o.get("m") or o.get("max-count") or 0)
    files = operands
    if recursive and not files:
        files = ["."]
    expanded: list[str] = []
    for f in files:
        p = ap(st, f)
        if recursive and is_dir(st, p):
            pre = p.rstrip("/") + "/"
            # GNU grep names each file by the operand as typed; with no operand there is no "./".
            shown = f.rstrip("/") + "/" if operands else ""
            for k in sorted(st.vfs):
                if k.startswith(pre) and st.vfs[k].get("type") == "file":
                    expanded.append(shown + k[len(pre):])
        else:
            expanded.append(f)
    inputs, errs = read_inputs(shell, "grep", expanded)
    if o.get("s") or o.get("no-messages"):
        errs = []
    with_name = (len(inputs) > 1 or recursive) and not (o.get("h") or o.get("no-filename"))
    if o.get("H") or o.get("with-filename"):
        with_name = True

    def matches(line: str) -> list[re.Match]:
        out = []
        for rx in rxs:
            if linex:
                m = rx.fullmatch(line)
                if m:
                    out.append(m)
            elif word:
                for m in rx.finditer(line):
                    s, e = m.span()
                    if (s == 0 or not (line[s - 1].isalnum() or line[s - 1] == "_")) and (
                            e == len(line) or not (line[e].isalnum() or line[e] == "_")):
                        out.append(m)
            else:
                out.extend(rx.finditer(line))
        return out

    out_lines: list[str] = []
    any_match = False
    for name, lines in inputs:
        cnt = 0
        last_printed = -1
        pending_after = 0
        file_hit = False
        for idx, line in enumerate(lines):
            ms = matches(line)
            hit = bool(ms) != inv
            if hit:
                cnt += 1
                file_hit = True
                any_match = True
                if quiet:
                    return CmdOut("", 0)
                if maxc and cnt > maxc:
                    cnt -= 1
                    break
                if not (count or lfiles or lnofiles):
                    for b in range(max(last_printed + 1, idx - before), idx):
                        pre = f"{name}-" if with_name else ""
                        out_lines.append(f"{pre}{(str(b + 1) + '-') if num else ''}{lines[b]}")
                    pre = f"{name}:" if with_name else ""
                    if only and not inv:
                        for m in ms:
                            if m.group(0):
                                out_lines.append(f"{pre}{(str(idx + 1) + ':') if num else ''}{m.group(0)}")
                    else:
                        out_lines.append(f"{pre}{(str(idx + 1) + ':') if num else ''}{line}")
                    last_printed = idx
                    pending_after = after
            elif pending_after and not (count or lfiles or lnofiles):
                pre = f"{name}-" if with_name else ""
                out_lines.append(f"{pre}{(str(idx + 1) + '-') if num else ''}{line}")
                last_printed = idx
                pending_after -= 1
        if count:
            out_lines.append(f"{name + ':' if with_name else ''}{cnt}")
        if lfiles and file_hit:
            out_lines.append(name)
        if lnofiles and not file_hit:
            out_lines.append(name)
    code = 0 if (any_match if not lnofiles else bool(out_lines)) else 1
    if errs:
        code = 2
    if quiet:
        return CmdOut("", 0 if any_match else code)
    return CmdOut("\n".join(out_lines + errs), code)


# --------------------------------------------------------------------------- sort
def _human_num(s: str) -> float:
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)([KMGTPE]?)", s)
    if not m:
        return 0.0
    return float(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4, "P": 1024 ** 5, "E": 1024 ** 6}[m.group(2)]


def _num(s: str) -> float:
    m = re.match(r"\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)", s)
    return float(m.group(1)) if m else 0.0


def cmd_sort(shell, args: list[str]) -> CmdOut:
    try:
        o, operands = parse_opts("sort", args, "nrhfubVk:t:o:sMgcz", ["zero-terminated", "numeric-sort", "reverse", "human-numeric-sort",
                                                                     "ignore-case", "unique", "key=", "field-separator=",
                                                                     "output=", "stable", "version-sort", "check"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'sort --help'", "Try 'sort --help'"), 2)
    sep = o.get("t") or o.get("field-separator")
    keys = [v for k, v in o["_all"] if k in ("k", "key")]
    inputs, errs = read_inputs(shell, "sort", operands)
    lines = [ln for _n, ls in inputs for ln in ls]
    nul = bool(o.get("z") or o.get("zero-terminated"))          # records end in NUL, as find -print0 writes them
    if nul:
        lines = [r for r in "\n".join(lines).split("\0") if r]
    glob_flags = {c for c in "nrhfbVM" if o.get(c)} | ({"n"} if o.get("numeric-sort") else set()) | (
        {"r"} if o.get("reverse") else set()) | ({"h"} if o.get("human-numeric-sort") else set()) | (
        {"f"} if o.get("ignore-case") else set())

    def field(line: str, spec: str) -> str:
        m = re.fullmatch(r"(\d+)(?:\.(\d+))?(?:,(\d+)(?:\.(\d+))?)?([bnrhfV]*)", spec)
        if not m:
            raise UsageErr(f"sort: invalid number at field start: invalid count at start of '{spec}'", 2)
        s_f, s_c, e_f, e_c, _fl = m.groups()
        parts = line.split(sep) if sep else re.findall(r"\s*\S+", line)
        s_i = int(s_f) - 1
        e_i = int(e_f) if e_f else len(parts)
        seg = (sep or "").join(parts[s_i:e_i]) if sep else "".join(parts[s_i:e_i])
        return seg.strip() if not sep and True else seg

    def key_fn(line: str):
        if not keys:
            return _typed(line, glob_flags)
        tup = []
        for spec in keys:
            fl = set(re.findall(r"[bnrhfV]", re.sub(r"^\d+(\.\d+)?(,\d+(\.\d+)?)?", "", spec))) or glob_flags
            seg = field(line, spec)
            tup.append(_typed(seg, fl))
        return tuple(tup)

    def _typed(s: str, fl: set):
        if "h" in fl:
            return (_human_num(s),)
        if "n" in fl:
            return (_num(s),)
        if "V" in fl:
            return tuple(int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s))
        return (s.lower() if "f" in fl else s,)

    try:
        reverse = "r" in glob_flags
        # GNU sort breaks ties by comparing the whole line, unless -s or -u is given.
        keep_ties = o.get("s") or o.get("stable") or o.get("u") or o.get("unique")
        res = sorted(lines if keep_ties else sorted(lines, reverse=reverse), key=key_fn, reverse=reverse)
    except UsageErr as e:
        return fail(e.msg, 2)
    if o.get("u") or o.get("unique"):
        seen, uniq = set(), []
        for ln in res:
            k = key_fn(ln)
            if k not in seen:
                seen.add(k)
                uniq.append(ln)
        res = uniq
    text = "".join(r + "\0" for r in res) if nul else "\n".join(res)
    out_path = o.get("o") or o.get("output")
    if out_path:
        shell.state.write_file(out_path, text + "\n" if text else "")
        return CmdOut("", 2 if errs else 0)
    return CmdOut("\n".join([text] if text else [] + errs), 2 if errs else 0)


# --------------------------------------------------------------------------- sed
class SedError(Exception):
    pass


def _sed_parse(script: str, ere: bool):
    """Parse a sed script into a list of command dicts (blocks nest via 'block')."""
    i, n = 0, len(script)

    def skip_ws(j):
        while j < n and script[j] in " \t":
            j += 1
        return j

    def parse_addr(j):
        j = skip_ws(j)
        if j < n and script[j].isdigit():
            k = j
            while k < n and script[k].isdigit():
                k += 1
            return ("line", int(script[j:k])), k
        if j < n and script[j] == "$":
            return ("last", None), j + 1
        if j < n and script[j] == "/":
            k = j + 1
            buf = ""
            while k < n and script[k] != "/":
                if script[k] == "\\" and k + 1 < n:
                    buf += script[k:k + 2] if script[k + 1] != "/" else "/"
                    k += 2
                    continue
                buf += script[k]
                k += 1
            if k >= n:
                raise SedError("unterminated address regex")
            k += 1
            flag_i = False
            if k < n and script[k] == "I":
                flag_i = True
                k += 1
            return ("re", _compile(buf, ere, flag_i)), k
        return None, j

    def parse_block(j, in_block):
        cmds = []
        while j < n:
            j = skip_ws(j)
            while j < n and script[j] in ";\n":
                j += 1
                j = skip_ws(j)
            if j >= n:
                break
            if script[j] == "}":
                if not in_block:
                    raise SedError("unexpected `}'")
                return cmds, j + 1
            a1, j = parse_addr(j)
            a2 = None
            if a1 is not None and j < n and script[j] == ",":
                a2, j = parse_addr(j + 1)
                if a2 is None:
                    raise SedError("unexpected `,'")
            elif a1 is not None and j < n and script[j] == "~":
                k = j + 1
                s = k
                while k < n and script[k].isdigit():
                    k += 1
                a1 = ("step", (a1[1], int(script[s:k])))
                j = k
            j = skip_ws(j)
            neg = False
            while j < n and script[j] == "!":
                neg = True
                j = skip_ws(j + 1)
            if j >= n:
                raise SedError("missing command")
            c = script[j]
            j += 1
            cmd = {"a1": a1, "a2": a2, "neg": neg, "c": c, "state": 0}
            if c == "{":
                sub, j = parse_block(j, True)
                cmd["block"] = sub
            elif c == "s":
                delim = script[j]
                j += 1
                parts, buf = [], ""
                while j < n and len(parts) < 2:
                    ch = script[j]
                    if ch == "\\" and j + 1 < n:
                        if script[j + 1] == delim:
                            buf += delim
                        else:
                            buf += script[j:j + 2]
                        j += 2
                        continue
                    if ch == delim:
                        parts.append(buf)
                        buf = ""
                        j += 1
                        continue
                    buf += ch
                    j += 1
                if len(parts) < 2:
                    raise SedError("unterminated `s' command")
                flags = ""
                while j < n and script[j] not in ";\n}" and script[j] != " ":
                    flags += script[j]
                    j += 1
                gi = "I" in flags or "i" in flags
                try:
                    cmd["rx"] = _compile(parts[0], ere, gi)
                except UsageErr:
                    raise SedError("Invalid preceding regular expression")
                cmd["repl"] = parts[1]
                cmd["g"] = "g" in flags
                cmd["p"] = "p" in flags
                cmd["nth"] = int(re.sub(r"\D", "", flags.replace("g", ""))) if re.search(r"\d", flags) else 0
                if "w" in flags:
                    raise SedError("`w' flag is not supported")
            elif c == "y":
                delim = script[j]
                j += 1
                a_b = script[j:].split(delim, 2)
                if len(a_b) < 3:
                    raise SedError("unterminated `y' command")
                src, dst = a_b[0], a_b[1]
                if len(src) != len(dst):
                    raise SedError("strings for `y' command are different lengths")
                cmd["map"] = str.maketrans(src, dst)
                j += len(src) + len(dst) + 2
            elif c in "aic":
                k = j
                if k < n and script[k] == "\\":
                    k += 1
                    if k < n and script[k] == "\n":
                        k += 1
                k = skip_ws(k) if script[j - 1:j + 1] != "\\\n" else k
                end = script.find("\n", k)
                text = script[k:end if end != -1 else n]
                cmd["text"] = text.replace("\\\n", "\n")
                j = end if end != -1 else n
            elif c in "dpqQnNg=hHxlDP":
                if c in "gGhHxDNPl" and c not in "p":
                    raise SedError(f"command `{c}' is not supported by this lab terminal")
            else:
                raise SedError(f"unknown command: `{c}'")
            cmds.append(cmd)
        if in_block:
            raise SedError("unmatched `{'")
        return cmds, j

    cmds, _ = parse_block(0, False)
    return cmds


def _sed_repl(m: re.Match, repl: str) -> str:
    out, i = [], 0
    while i < len(repl):
        c = repl[i]
        if c == "\\" and i + 1 < len(repl):
            d = repl[i + 1]
            if d.isdigit():
                out.append(m.group(int(d)) if int(d) <= (m.re.groups) else "")
            elif d == "n":
                out.append("\n")
            elif d == "t":
                out.append("\t")
            elif d == "&":
                out.append("&")
            else:
                out.append(d)
            i += 2
            continue
        if c == "&":
            out.append(m.group(0))
        else:
            out.append(c)
        i += 1
    return "".join(out)


def cmd_sed(shell, args: list[str]) -> CmdOut:
    st = shell.state
    inplace_arg = None
    rest: list[str] = []
    for a in args:
        if a == "-i" or (a.startswith("-i") and not a.startswith("-in") and not a.startswith("--") and len(a) > 2):
            inplace_arg = a[2:]
        elif a == "--in-place" or a.startswith("--in-place="):
            inplace_arg = a.partition("=")[2]
        else:
            rest.append(a)
    args = rest
    try:
        o, operands = parse_opts("sed", args, "nre:f:Esz", ["quiet", "silent", "expression=", "regexp-extended", "in-place=",
                                                               "file=", "separate", "null-data", "posix", "debug"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'sed --help' for more information.",
                                  "Usage: sed [OPTION]... {script-only-if-no-other-script} [input-file]...") + "", 1)
    if o.get("f") or o.get("file"):
        return fail("sed: -f script files are not available in this lab terminal; use -e", 1)
    if o.get("z") or o.get("s") or o.get("null-data") or o.get("separate"):
        return fail("sed: -z/-s are not available in this lab terminal", 1)
    scripts = [v for k, v in o["_all"] if k in ("e", "expression")]
    if not scripts:
        if not operands:
            return fail("Usage: sed [OPTION]... {script-only-if-no-other-script} [input-file]...", 1)
        scripts = [operands.pop(0)]
    inplace = inplace_arg is not None
    suffix = inplace_arg or ""
    ere = bool(o.get("E") or o.get("r") or o.get("regexp-extended"))
    quiet = bool(o.get("n") or o.get("quiet") or o.get("silent"))
    try:
        cmds = _sed_parse("\n".join(scripts), ere)
    except SedError as e:
        return fail(f"sed: -e expression #1, char {len('\n'.join(scripts))}: {e}", 1)
    if inplace and not operands:
        return fail("sed: no input files", 1)
    inputs, errs = read_inputs(shell, "sed", operands)
    errs = [e.replace("sed: ", "sed: can't read ").replace(": No such file or directory", ": No such file or directory")
            if "No such file" in e else e for e in errs]
    errs = [re.sub(r"^sed: can't read (\S+): (No such file or directory)$", r"sed: can't read \1: \2", e) for e in errs]
    out_chunks: list[str] = []
    code = 1 if errs else 0

    def run_cmds(cmds_, lines, idx, last, ctx):
        """Process one line through command list; returns (line|None, deleted, quit)."""
        line = ctx["line"]
        for cmd in cmds_:
            if ctx["deleted"] or ctx["quit"]:
                break
            if not _addr_match(cmd, line, idx, last):
                continue
            c = cmd["c"]
            if c == "{":
                run_cmds(cmd["block"], lines, idx, last, ctx)
                line = ctx["line"]
            elif c == "s":
                cnt = [0]
                def repl_fn(m):
                    cnt[0] += 1
                    if cmd["nth"] and cnt[0] != cmd["nth"] and not cmd["g"]:
                        return m.group(0)
                    if cmd["nth"] and cmd["g"] and cnt[0] < cmd["nth"]:
                        return m.group(0)
                    return _sed_repl(m, cmd["repl"])
                new = cmd["rx"].sub(repl_fn, line, count=0 if (cmd["g"] or cmd["nth"]) else 1)
                if new != line or cnt[0]:
                    if cnt[0] and cmd["p"]:
                        ctx["extra"].append(new)
                    line = new
                    ctx["line"] = line
            elif c == "d":
                ctx["deleted"] = True
            elif c == "p":
                ctx["extra"].append(line)
            elif c == "q":
                ctx["quit"] = True
            elif c == "Q":
                ctx["quit"] = True
                ctx["deleted"] = True
            elif c == "=":
                ctx["extra"].append(str(idx + 1))
            elif c == "y":
                line = line.translate(cmd["map"])
                ctx["line"] = line
            elif c == "a":
                ctx["after"].append(cmd["text"])
            elif c == "i":
                ctx["before"].append(cmd["text"])
            elif c == "c":
                ctx["before"].append(cmd["text"])
                ctx["deleted"] = True
        return ctx

    def process(lines: list[str]) -> list[str]:
        out: list[str] = []
        total = len(lines)
        for idx, ln in enumerate(lines):
            for cmd in _flatten(cmds):
                if "state" in cmd and cmd["a2"] is None:
                    cmd["state"] = 0
            ctx = {"line": ln, "deleted": False, "quit": False, "extra": [], "after": [], "before": []}
            run_cmds(cmds, lines, idx, idx == total - 1, ctx)
            out.extend(ctx["before"])
            out.extend(ctx["extra"])
            if not ctx["deleted"] and not quiet:
                out.append(ctx["line"])
            out.extend(ctx["after"])
            if ctx["quit"]:
                break
        return out

    for name, lines in inputs:
        res = process(lines)
        if inplace and name != "(standard input)":
            p = ap(st, name)
            if not can_state_read(st, p, write=True):
                errs.append(f"sed: couldn't open temporary file {p.rsplit('/', 1)[0]}/sedXXXXXX: Permission denied")
                code = 4
                continue
            if suffix:
                st.write_file(p + suffix if "*" not in suffix else suffix.replace("*", p.rsplit("/", 1)[-1]),
                              st.read_file(p) or "")
            n = st.vfs[p]
            n["content"] = "\n".join(res) + ("\n" if res else "")
            n.pop("reported_bytes", None)
        else:
            out_chunks.extend(res)
    return CmdOut("\n".join(out_chunks + errs), code)


def _flatten(cmds):
    for c in cmds:
        yield c
        if "block" in c:
            yield from _flatten(c["block"])


def _addr_match(cmd, line, idx, last) -> bool:
    a1, a2 = cmd["a1"], cmd["a2"]
    if a1 is None:
        r = True
    elif a2 is None:
        r = _single(a1, line, idx, last)
    else:
        if cmd["state"] == 0:
            if _single(a1, line, idx, last):
                cmd["state"] = 1
                r = True
                if a2[0] == "line" and a2[1] <= idx + 1:
                    cmd["state"] = 0
            else:
                r = False
        else:
            r = True
            if _single(a2, line, idx, last):
                cmd["state"] = 0
    return (not r) if cmd["neg"] else r


def _single(a, line, idx, last) -> bool:
    kind, val = a
    if kind == "line":
        return idx + 1 == val
    if kind == "last":
        return last
    if kind == "re":
        return bool(val.search(line))
    if kind == "step":
        first, step = val
        return idx + 1 >= first and (idx + 1 - first) % step == 0 if step else idx + 1 == first
    return False


# --------------------------------------------------------------------------- awk (a real subset, gawk semantics)
class AwkError(Exception):
    pass


class StrNum(str):
    """A string that came from input and compares numerically when it looks like a number."""


_NUMRE = re.compile(r"^\s*[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?\s*$")


def _tonum(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    m = re.match(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)", v or "")
    return float(m.group(1)) if m else 0.0


def _tostr(v) -> str:
    if isinstance(v, float):
        if v == int(v) and abs(v) < 1e16:
            return str(int(v))
        return ("%.6g" % v)
    return str(v) if v is not None else ""


def _truthy(v) -> bool:
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, StrNum) and _NUMRE.match(v):
        return float(v) != 0
    return v != ""


def _cmp(a, b) -> int:
    an = isinstance(a, (int, float)) or (isinstance(a, StrNum) and _NUMRE.match(a))
    bn = isinstance(b, (int, float)) or (isinstance(b, StrNum) and _NUMRE.match(b))
    if an and bn:
        x, y = _tonum(a), _tonum(b)
    else:
        x, y = _tostr(a), _tostr(b)
    return (x > y) - (x < y)


_AWK_TOK = re.compile(r"""
    (?P<ws>[ \t]+|\\\n|\#[^\n]*)
  | (?P<nl>\n)
  | (?P<num>\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+)
  | (?P<str>"(?:[^"\\]|\\.)*")
  | (?P<id>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>\+\+|--|\+=|-=|\*=|/=|%=|\^=|==|!=|<=|>=|&&|\|\||!~|>>|[-+*/%^<>=!~?:,;(){}\[\]$|])
""", re.X)


def _awk_lex(src: str):
    pos, toks = 0, []
    prev_val = False  # whether a regex literal is allowed (after operator) or division
    while pos < len(src):
        if src[pos] == "/" and not prev_val:
            j = pos + 1
            buf = ""
            while j < len(src) and src[j] != "/":
                if src[j] == "\\" and j + 1 < len(src):
                    buf += src[j:j + 2]
                    j += 2
                    continue
                if src[j] == "\n":
                    raise AwkError("non-terminated regular expression")
                buf += src[j]
                j += 1
            if j >= len(src):
                raise AwkError("non-terminated regular expression")
            toks.append(("regex", buf))
            pos = j + 1
            prev_val = True
            continue
        m = _AWK_TOK.match(src, pos)
        if not m:
            raise AwkError(f"syntax error at source line 1\n context is\n\t>>> {src[pos:pos + 20]} <<<")
        kind = m.lastgroup
        text = m.group()
        pos = m.end()
        if kind == "ws":
            continue
        if kind == "str":
            toks.append(("str", bytes(text[1:-1], "utf-8").decode("unicode_escape")))
            prev_val = True
        elif kind == "num":
            toks.append(("num", float(text)))
            prev_val = True
        elif kind == "id":
            toks.append(("id", text))
            prev_val = text not in ("print", "printf", "in", "if", "else", "while", "for", "return", "delete", "getline")
        elif kind == "nl":
            toks.append(("nl", "\n"))
            prev_val = False
        else:
            toks.append(("op", text))
            prev_val = text in (")", "]")
    return toks


class _Awk:
    def __init__(self, program: str, fs: Optional[str], assigns: dict):
        self.toks = _awk_lex(program)
        self.i = 0
        self.vars: dict = {"NR": 0.0, "NF": 0.0, "FS": fs if fs is not None else " ", "OFS": " ", "ORS": "\n", "RS": "\n",
                           "FNR": 0.0, "FILENAME": "", "SUBSEP": "\x1c"}
        self.vars.update(assigns)
        self.arrays: dict[str, dict] = {}
        self.fields: list = []
        self.record = ""
        self.out: list[str] = []
        self.rules: list = []
        self.begin: list = []
        self.end: list = []
        self._parse_program()
        self.exiting = False
        self.steps = 0

    # ---- token helpers
    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else ("eof", "")

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def is_op(self, v):
        t = self.peek()
        return t[0] == "op" and t[1] == v

    def expect(self, v):
        t = self.take()
        if t[1] != v:
            raise AwkError(f"syntax error at source line 1\n context is\n\t>>> {t[1]} <<<")

    def skip_terms(self):
        while self.peek()[0] == "nl" or (self.peek()[0] == "op" and self.peek()[1] == ";"):
            self.i += 1

    # ---- program
    def _parse_program(self):
        self.skip_terms()
        while self.peek()[0] != "eof":
            t = self.peek()
            if t[0] == "id" and t[1] == "BEGIN":
                self.take()
                self.begin.append(self._block())
            elif t[0] == "id" and t[1] == "END":
                self.take()
                self.end.append(self._block())
            else:
                pat = None
                if not self.is_op("{"):
                    pat = self._expr()
                    if self.is_op(","):
                        raise AwkError("range patterns are not supported by this lab terminal")
                body = self._block() if self.is_op("{") else [("print", [])]
                self.rules.append((pat, body))
            self.skip_terms()

    def _block(self):
        self.expect("{")
        stmts = []
        self.skip_terms()
        while not self.is_op("}"):
            if self.peek()[0] == "eof":
                raise AwkError("syntax error at source line 1: unexpected end of program")
            stmts.append(self._stmt())
            self.skip_terms()
        self.expect("}")
        return stmts

    def _simple_or_block(self):
        self.skip_terms()
        if self.is_op("{"):
            return ("block", self._block())
        return self._stmt()

    def _stmt(self):
        t = self.peek()
        if t[0] == "id":
            kw = t[1]
            if kw in ("print", "printf"):
                self.take()
                args = []
                if not (self.peek()[0] in ("nl", "eof") or self.is_op(";") or self.is_op("}")):
                    paren = self.is_op("(")
                    args.append(self._expr(no_gt=True))
                    while self.is_op(","):
                        self.take()
                        args.append(self._expr(no_gt=True))
                if self.is_op(">") or self.is_op(">>") or self.is_op("|"):
                    raise AwkError("output redirection is not supported by this lab terminal; use the shell's > and |")
                return (kw, args)
            if kw == "if":
                self.take()
                self.expect("(")
                cond = self._expr()
                self.expect(")")
                then = self._simple_or_block()
                self.skip_terms_peek_else()
                els = None
                if self.peek() == ("id", "else"):
                    self.take()
                    els = self._simple_or_block()
                return ("if", cond, then, els)
            if kw == "while":
                self.take()
                self.expect("(")
                cond = self._expr()
                self.expect(")")
                return ("while", cond, self._simple_or_block())
            if kw == "for":
                self.take()
                self.expect("(")
                if self.peek()[0] == "id" and self.toks[self.i + 1] == ("id", "in") and self.toks[self.i + 3] == ("op", ")"):
                    var = self.take()[1]
                    self.take()
                    arr = self.take()[1]
                    self.expect(")")
                    return ("forin", var, arr, self._simple_or_block())
                init = self._stmt() if not self.is_op(";") else None
                self.expect(";")
                cond = self._expr() if not self.is_op(";") else None
                self.expect(";")
                step = self._stmt() if not self.is_op(")") else None
                self.expect(")")
                return ("for", init, cond, step, self._simple_or_block())
            if kw == "next":
                self.take()
                return ("next",)
            if kw == "exit":
                self.take()
                code = None
                if not (self.peek()[0] in ("nl", "eof") or self.is_op(";") or self.is_op("}")):
                    code = self._expr()
                return ("exit", code)
            if kw == "delete":
                self.take()
                name = self.take()[1]
                if self.is_op("["):
                    self.take()
                    idx = self._expr()
                    self.expect("]")
                    return ("delete", name, idx)
                return ("delete", name, None)
            if kw in ("getline", "return", "function", "do", "switch", "break", "continue"):
                raise AwkError(f"`{kw}' is not supported by this lab terminal")
        if self.is_op("{"):
            return ("block", self._block())
        return ("expr", self._expr())

    def skip_terms_peek_else(self):
        j = self.i
        while j < len(self.toks) and (self.toks[j][0] == "nl" or self.toks[j] == ("op", ";")):
            j += 1
        if j < len(self.toks) and self.toks[j] == ("id", "else"):
            self.i = j

    # ---- expressions (precedence climbing)
    def _expr(self, no_gt=False):
        return self._ternary(no_gt)

    def _ternary(self, no_gt):
        cond = self._assign(no_gt)
        if self.is_op("?"):
            self.take()
            a = self._ternary(no_gt)
            self.expect(":")
            b = self._ternary(no_gt)
            return ("tern", cond, a, b)
        return cond

    def _assign(self, no_gt):
        left = self._or(no_gt)
        t = self.peek()
        if t[0] == "op" and t[1] in ("=", "+=", "-=", "*=", "/=", "%=", "^=") and left[0] in ("var", "field", "index"):
            self.take()
            right = self._assign(no_gt)
            return ("assign", t[1], left, right)
        return left

    def _or(self, no_gt):
        left = self._and(no_gt)
        while self.is_op("||"):
            self.take()
            left = ("or", left, self._and(no_gt))
        return left

    def _and(self, no_gt):
        left = self._in(no_gt)
        while self.is_op("&&"):
            self.take()
            left = ("and", left, self._in(no_gt))
        return left

    def _in(self, no_gt):
        left = self._match(no_gt)
        while self.peek() == ("id", "in"):
            self.take()
            arr = self.take()[1]
            left = ("in", left, arr)
        return left

    def _match(self, no_gt):
        left = self._cmp(no_gt)
        while self.peek()[0] == "op" and self.peek()[1] in ("~", "!~"):
            op = self.take()[1]
            right = self._cmp(no_gt)
            left = ("match", left, right, op == "!~")
        return left

    def _cmp(self, no_gt):
        left = self._concat(no_gt)
        t = self.peek()
        if t[0] == "op" and t[1] in ("<", "<=", "==", "!=", ">=", ">") and not (no_gt and t[1] == ">"):
            self.take()
            right = self._concat(no_gt)
            return ("cmp", t[1], left, right)
        return left

    def _concat(self, no_gt):
        left = self._additive(no_gt)
        while True:
            t = self.peek()
            starts = (t[0] in ("num", "str", "regex") or (t[0] == "id" and t[1] not in (
                "in", "else", "if", "while", "for", "print", "printf")) or (t[0] == "op" and t[1] in ("$", "(", "!", "-", "+")
                                                                          and t[1] not in ("-", "+")) )
            if t[0] == "op" and t[1] in ("-", "+"):
                break
            if not starts:
                break
            left = ("concat", left, self._additive(no_gt))
        return left

    def _additive(self, no_gt):
        left = self._mul(no_gt)
        while self.peek()[0] == "op" and self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            left = ("bin", op, left, self._mul(no_gt))
        return left

    def _mul(self, no_gt):
        left = self._unary(no_gt)
        while self.peek()[0] == "op" and self.peek()[1] in ("*", "/", "%"):
            op = self.take()[1]
            left = ("bin", op, left, self._unary(no_gt))
        return left

    def _unary(self, no_gt):
        t = self.peek()
        if t[0] == "op" and t[1] in ("!", "-", "+"):
            self.take()
            return ("un", t[1], self._unary(no_gt))
        return self._pow(no_gt)

    def _pow(self, no_gt):
        base = self._incdec(no_gt)
        if self.is_op("^"):
            self.take()
            return ("bin", "^", base, self._unary(no_gt))
        return base

    def _incdec(self, no_gt):
        if self.peek()[0] == "op" and self.peek()[1] in ("++", "--"):
            op = self.take()[1]
            target = self._primary(no_gt)
            return ("preinc", op, target)
        e = self._primary(no_gt)
        if self.peek()[0] == "op" and self.peek()[1] in ("++", "--") and e[0] in ("var", "field", "index"):
            op = self.take()[1]
            return ("postinc", op, e)
        return e

    def _primary(self, no_gt):
        t = self.take()
        if t[0] == "num":
            return ("num", t[1])
        if t[0] == "str":
            return ("str", t[1])
        if t[0] == "regex":
            return ("regex", re.compile(to_py_regex(t[1], True)))
        if t[0] == "op" and t[1] == "(":
            e = self._expr()
            self.expect(")")
            return ("group", e)
        if t[0] == "op" and t[1] == "$":
            return ("field", self._incdec(no_gt))
        if t[0] == "id":
            name = t[1]
            if self.is_op("(") and name in ("length", "substr", "index", "split", "sub", "gsub", "tolower", "toupper",
                                            "sprintf", "int", "sqrt", "match", "rand", "srand", "systime", "sin", "cos",
                                            "exp", "log", "atan2"):
                self.take()
                args = []
                if not self.is_op(")"):
                    args.append(self._expr())
                    while self.is_op(","):
                        self.take()
                        args.append(self._expr())
                self.expect(")")
                if name in ("system",):
                    raise AwkError("system() is not available in this lab terminal")
                return ("call", name, args)
            if name == "length" and not self.is_op("("):
                return ("call", "length", [])
            if name == "system":
                raise AwkError("system() is not available in this lab terminal")
            if self.is_op("["):
                self.take()
                idx = [self._expr()]
                while self.is_op(","):
                    self.take()
                    idx.append(self._expr())
                self.expect("]")
                return ("index", name, idx)
            return ("var", name)
        raise AwkError(f"syntax error at source line 1\n context is\n\t>>> {t[1]} <<<")

    # ---- evaluation
    def set_record(self, line: str):
        self.record = line
        fs = self.vars["FS"]
        if fs == " ":
            parts = line.split()
        elif len(fs) == 1 and fs != "\\":
            parts = line.split(fs)
        else:
            parts = re.split(to_py_regex(fs, True), line)
        self.fields = [StrNum(p) for p in parts] if line != "" else []
        self.vars["NF"] = float(len(self.fields))

    def get_field(self, n: int):
        if n == 0:
            return StrNum(self.record)
        if n < 0:
            raise AwkError(f"attempt to access field {n}")
        return self.fields[n - 1] if n <= len(self.fields) else StrNum("")

    def set_field(self, n: int, value):
        if n == 0:
            self.set_record(_tostr(value))
            return
        while len(self.fields) < n:
            self.fields.append(StrNum(""))
        self.fields[n - 1] = StrNum(_tostr(value))
        self.vars["NF"] = float(len(self.fields))
        self.record = self.vars["OFS"].join(str(f) for f in self.fields)

    def ev(self, e):
        self.steps += 1
        if self.steps > 2_000_000:
            raise AwkError("program exceeded the lab terminal's step limit")
        k = e[0]
        if k == "num":
            return e[1]
        if k == "str":
            return e[1]
        if k == "group":
            return self.ev(e[1])
        if k == "regex":
            return 1.0 if e[1].search(self.record) else 0.0
        if k == "var":
            name = e[1]
            if name == "NF":
                return float(len(self.fields))
            return self.vars.get(name, StrNum(""))
        if k == "field":
            return self.get_field(int(_tonum(self.ev(e[1]))))
        if k == "index":
            key = self.vars["SUBSEP"].join(_tostr(self.ev(x)) for x in e[2])
            arr = self.arrays.setdefault(e[1], {})
            if key not in arr:
                arr[key] = StrNum("")
            return arr[key]
        if k == "assign":
            op, target, rhs = e[1], e[2], e[3]
            val = self.ev(rhs)
            if op != "=":
                cur = _tonum(self.ev(target))
                v = _tonum(val)
                val = cur + v if op == "+=" else cur - v if op == "-=" else cur * v if op == "*=" else (
                    cur / v if v else self._div0()) if op == "/=" else cur % v if op == "%=" else cur ** v
            self._store(target, val)
            return val
        if k in ("preinc", "postinc"):
            cur = _tonum(self.ev(e[2]))
            new = cur + (1 if e[1] == "++" else -1)
            self._store(e[2], new)
            return new if k == "preinc" else cur
        if k == "bin":
            a, b = _tonum(self.ev(e[2])), _tonum(self.ev(e[3]))
            op = e[1]
            if op == "+":
                return a + b
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            if op == "/":
                return a / b if b else self._div0()
            if op == "%":
                return a % b if b else self._div0()
            return a ** b
        if k == "un":
            v = self.ev(e[2])
            return (0.0 if _truthy(v) else 1.0) if e[1] == "!" else (-_tonum(v) if e[1] == "-" else _tonum(v))
        if k == "cmp":
            c = _cmp(self.ev(e[2]), self.ev(e[3]))
            op = e[1]
            return 1.0 if ((op == "<" and c < 0) or (op == "<=" and c <= 0) or (op == "==" and c == 0)
                           or (op == "!=" and c != 0) or (op == ">=" and c >= 0) or (op == ">" and c > 0)) else 0.0
        if k == "and":
            return 1.0 if _truthy(self.ev(e[1])) and _truthy(self.ev(e[2])) else 0.0
        if k == "or":
            return 1.0 if _truthy(self.ev(e[1])) or _truthy(self.ev(e[2])) else 0.0
        if k == "tern":
            return self.ev(e[2]) if _truthy(self.ev(e[1])) else self.ev(e[3])
        if k == "concat":
            return _tostr(self.ev(e[1])) + _tostr(self.ev(e[2]))
        if k == "match":
            left = _tostr(self.ev(e[1]))
            rhs = e[2]
            rx = rhs[1] if rhs[0] == "regex" else re.compile(to_py_regex(_tostr(self.ev(rhs)), True))
            hit = bool(rx.search(left))
            return 1.0 if hit != e[3] else 0.0
        if k == "in":
            return 1.0 if _tostr(self.ev(e[1])) in self.arrays.get(e[2], {}) else 0.0
        if k == "call":
            return self._call(e[1], e[2])
        raise AwkError(f"internal error: {k}")

    def _div0(self):
        raise AwkError("division by zero")

    def _store(self, target, val):
        if target[0] == "var":
            if target[1] == "NF":
                n = int(_tonum(val))
                self.fields = (self.fields + [StrNum("")] * n)[:n]
                self.record = self.vars["OFS"].join(str(f) for f in self.fields)
            else:
                self.vars[target[1]] = val
        elif target[0] == "field":
            self.set_field(int(_tonum(self.ev(target[1]))), val)
        elif target[0] == "index":
            key = self.vars["SUBSEP"].join(_tostr(self.ev(x)) for x in target[2])
            self.arrays.setdefault(target[1], {})[key] = val

    def _call(self, name, args):
        vals = [self.ev(a) for a in args] if name not in ("sub", "gsub", "split") else None
        if name == "length":
            if not args:
                return float(len(self.record))
            a = args[0]
            if a[0] == "var" and a[1] in self.arrays:
                return float(len(self.arrays[a[1]]))
            return float(len(_tostr(vals[0])))
        if name == "substr":
            s = _tostr(vals[0])
            start = int(_tonum(vals[1]))
            ln = int(_tonum(vals[2])) if len(vals) > 2 else len(s)
            first = max(start, 1)
            end = start + ln
            return s[first - 1:max(end - 1, 0)]
        if name == "index":
            return float(_tostr(vals[0]).find(_tostr(vals[1])) + 1)
        if name == "tolower":
            return _tostr(vals[0]).lower()
        if name == "toupper":
            return _tostr(vals[0]).upper()
        if name == "int":
            return float(int(_tonum(vals[0])))
        if name == "sqrt":
            return _tonum(vals[0]) ** 0.5
        if name == "sprintf":
            return _awk_format(_tostr(vals[0]), vals[1:])
        if name == "split":
            s = _tostr(self.ev(args[0]))
            arr_name = args[1][1]
            sep = _tostr(self.ev(args[2])) if len(args) > 2 else self.vars["FS"]
            parts = s.split() if sep == " " else (s.split(sep) if len(sep) == 1 else re.split(to_py_regex(sep, True), s))
            self.arrays[arr_name] = {str(i + 1): StrNum(p) for i, p in enumerate(parts)} if s else {}
            return float(len(parts) if s else 0)
        if name in ("sub", "gsub"):
            rx_node = args[0]
            rx = rx_node[1] if rx_node[0] == "regex" else re.compile(to_py_regex(_tostr(self.ev(rx_node)), True))
            repl = _tostr(self.ev(args[1]))
            target = args[2] if len(args) > 2 else ("field", ("num", 0.0))
            cur = _tostr(self.ev(target))
            cnt = [0]

            def rf(m):
                cnt[0] += 1
                return re.sub(r"\\&", "&", re.sub(r"(?<!\\)&", m.group(0).replace("\\", "\\\\"), repl))
            new = rx.sub(rf, cur, count=0 if name == "gsub" else 1)
            if cnt[0]:
                self._store(target, new)
            return float(cnt[0])
        if name == "match":
            m = re.compile(to_py_regex(_tostr(vals[1]), True)).search(_tostr(vals[0]))
            self.vars["RSTART"] = float(m.start() + 1) if m else 0.0
            self.vars["RLENGTH"] = float(m.end() - m.start()) if m else -1.0
            return self.vars["RSTART"]
        raise AwkError(f"function {name} is not supported by this lab terminal")

    # ---- statements
    def run_stmts(self, stmts):
        for s in stmts:
            r = self.run_stmt(s)
            if r in ("next", "exit"):
                return r
        return None

    def run_stmt(self, s):
        k = s[0]
        if k == "expr":
            self.ev(s[1])
        elif k == "print":
            if not s[1]:
                self.out.append(self.record)
            else:
                self.out.append(self.vars["OFS"].join(_tostr(self.ev(a)) for a in s[1]))
        elif k == "printf":
            vals = [self.ev(a) for a in s[1]]
            if not vals:
                raise AwkError("printf: no format")
            self.out.append(_awk_format(_tostr(vals[0]), vals[1:]) if False else "")
            self.out.pop()
            self.out.append("\x00RAW" + _awk_format(_tostr(vals[0]), vals[1:]))
        elif k == "if":
            if _truthy(self.ev(s[1])):
                return self.run_stmt(s[2])
            if s[3]:
                return self.run_stmt(s[3])
        elif k == "block":
            return self.run_stmts(s[1])
        elif k == "while":
            n = 0
            while _truthy(self.ev(s[1])):
                r = self.run_stmt(s[2])
                if r:
                    return r
                n += 1
                if n > 1_000_000:
                    raise AwkError("loop exceeded the lab terminal's step limit")
        elif k == "for":
            if s[1]:
                self.run_stmt(s[1])
            n = 0
            while s[2] is None or _truthy(self.ev(s[2])):
                r = self.run_stmt(s[4])
                if r:
                    return r
                if s[3]:
                    self.run_stmt(s[3])
                n += 1
                if n > 1_000_000:
                    raise AwkError("loop exceeded the lab terminal's step limit")
        elif k == "forin":
            for key in list(self.arrays.get(s[2], {})):
                self.vars[s[1]] = StrNum(key)
                r = self.run_stmt(s[3])
                if r:
                    return r
        elif k == "next":
            return "next"
        elif k == "exit":
            if s[1] is not None:
                self.exit_code = int(_tonum(self.ev(s[1])))
            self.exiting = True
            return "exit"
        elif k == "delete":
            if s[2] is None:
                self.arrays[s[1]] = {}
            else:
                self.arrays.setdefault(s[1], {}).pop(_tostr(self.ev(s[2])), None)
        return None


def _awk_format(fmt: str, vals: list) -> str:
    out, i, vi = [], 0, 0
    while i < len(fmt):
        c = fmt[i]
        if c != "%":
            out.append(c)
            i += 1
            continue
        m = re.match(r"%([-+ #0]*)(\d+|\*)?(?:\.(\d+))?([diouxXeEfgGcs%])", fmt[i:])
        if not m:
            out.append(c)
            i += 1
            continue
        flags, width, prec, conv = m.groups()
        i += m.end()
        if conv == "%":
            out.append("%")
            continue
        v = vals[vi] if vi < len(vals) else ""
        vi += 1
        spec = "%" + (flags or "") + (width or "") + ("." + prec if prec is not None else "")
        if conv in "di":
            out.append((spec + "d") % int(_tonum(v)))
        elif conv in "ouxX":
            out.append((spec + conv) % int(_tonum(v)))
        elif conv in "eEfgG":
            out.append((spec + conv) % _tonum(v))
        elif conv == "c":
            out.append(chr(int(_tonum(v))) if isinstance(v, (int, float)) else _tostr(v)[:1])
        else:
            out.append((spec + "s") % _tostr(v))
    return "".join(out)


def cmd_awk(shell, args: list[str]) -> CmdOut:
    st = shell.state
    fs = None
    assigns: dict = {}
    program = None
    files: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "-F":
            if i + 1 >= len(args):
                return fail("awk: option requires an argument -- F\nUsage: awk [POSIX or GNU style options] -f progfile [--] file ...\n"
                            "Usage: awk [POSIX or GNU style options] [--] 'program' file ...", 2)
            fs = args[i + 1]
            i += 2
            continue
        if a.startswith("-F") and len(a) > 2:
            fs = a[2:]
            i += 1
            continue
        if a == "-v" and i + 1 < len(args):
            k, _, v = args[i + 1].partition("=")
            assigns[k] = StrNum(v)
            i += 2
            continue
        if a == "-f":
            return fail("awk: -f program files are not available in this lab terminal", 2)
        if a.startswith("-") and len(a) > 1 and program is None and a != "-":
            return fail(f"awk: invalid option -- '{a.lstrip('-')[:1]}'\nUsage: awk [POSIX or GNU style options] -f progfile [--] file ...", 2)
        if program is None:
            program = a
        else:
            files.append(a)
        i += 1
    if program is None:
        return fail("Usage: awk [POSIX or GNU style options] -f progfile [--] file ...\nUsage: awk [POSIX or GNU style options] [--] "
                    "'program' file ...", 2)
    if fs == "t":
        fs = "\t"
    try:
        awk = _Awk(program, fs, assigns)
    except AwkError as e:
        return fail(f"awk: {e}", 2)
    except (IndexError, ValueError):
        return fail("awk: syntax error at source line 1", 2)
    inputs, errs = read_inputs(shell, "awk", files)
    errs = [e.replace("awk: ", "awk: fatal: cannot open file `").replace(": No such file or directory",
                                                                         "' for reading: No such file or directory")
            if "No such file" in e else e for e in errs]
    awk.exit_code = 0
    try:
        for stmts in awk.begin:
            if awk.run_stmts(stmts) == "exit":
                break
        if not awk.exiting:
            for name, lines in inputs:
                awk.vars["FILENAME"] = name if name != "(standard input)" else ""
                for line in lines:
                    awk.vars["NR"] = awk.vars["NR"] + 1
                    awk.set_record(line)
                    for pat, body in awk.rules:
                        if pat is not None:
                            pv = awk.ev(pat)
                            if not _truthy(pv):
                                continue
                        r = awk.run_stmts(body)
                        if r == "next":
                            break
                        if r == "exit":
                            break
                    if awk.exiting:
                        break
                if awk.exiting:
                    break
        for stmts in awk.end:
            awk.exiting = False
            if awk.run_stmts(stmts) == "exit":
                break
    except AwkError as e:
        return fail(f"awk: {e}", 2)
    except (ZeroDivisionError, ValueError, TypeError, IndexError) as e:
        return fail(f"awk: {e}", 2)
    chunks = []
    for o_ in awk.out:
        chunks.append(o_[4:] if o_.startswith("\x00RAW") else o_ + "\n")
    text = "".join(chunks)
    return CmdOut(text.rstrip("\n") if not any(o_.startswith("\x00RAW") for o_ in awk.out) else text.rstrip("\n"),
                  awk.exit_code or (2 if errs else 0)) if not errs else CmdOut(
        (text + "\n".join(errs)).rstrip("\n"), 2)


# --------------------------------------------------------------------------- echo / printf (builtins)
_ESC = {"n": "\n", "t": "\t", "\\": "\\", "a": "\a", "b": "\b", "r": "\r", "f": "\f", "v": "\v", "e": "\x1b", '"': '"', "'": "'"}


def _unescape(s: str, stop_c: bool = False) -> tuple[str, bool]:
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            d = s[i + 1]
            if d == "c" and stop_c:
                return "".join(out), True
            if d == "0":
                m = re.match(r"[0-7]{1,3}", s[i + 2:])
                out.append(chr(int(m.group(), 8)) if m else "\0")
                i += 2 + (len(m.group()) if m else 0)
                continue
            if d == "x":
                m = re.match(r"[0-9a-fA-F]{1,2}", s[i + 2:])
                if m:
                    out.append(chr(int(m.group(), 16)))
                    i += 2 + len(m.group())
                    continue
            out.append(_ESC.get(d, "\\" + d))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out), False


def cmd_echo(shell, args: list[str]) -> CmdOut:
    nl, esc = True, False
    i = 0
    while i < len(args) and re.fullmatch(r"-[neE]+", args[i]):
        if "n" in args[i]:
            nl = False
        if "e" in args[i]:
            esc = True
        if "E" in args[i]:
            esc = False
        i += 1
    text = " ".join(args[i:])
    if esc:
        text, stop = _unescape(text, stop_c=True)
        if stop:
            nl = False
    return CmdOut(text if nl else text + "\x00NONL", 0) if False else CmdOut(text, 0)


def cmd_printf(shell, args: list[str]) -> CmdOut:
    if not args:
        return fail("printf: usage: printf [-v var] format [arguments]", 2)
    fmt, vals = args[0], list(args[1:])
    if fmt.startswith("-") and fmt != "-" and len(fmt) > 1 and not fmt.startswith("--"):
        return fail(f"bash: printf: {fmt}: invalid option\nprintf: usage: printf [-v var] format [arguments]", 2)
    out: list[str] = []
    vi = 0

    def one_pass() -> bool:
        nonlocal vi
        consumed = False
        i = 0
        while i < len(fmt):
            c = fmt[i]
            if c == "\\":
                seg, _ = _unescape(fmt[i:i + 2] if fmt[i + 1:i + 2] not in "0x" else fmt[i:i + 5])
                if fmt[i + 1:i + 2] in "0x":
                    m = re.match(r"\\(?:0[0-7]{0,3}|x[0-9a-fA-F]{1,2})", fmt[i:])
                    out.append(_unescape(m.group())[0] if m else "\\")
                    i += len(m.group()) if m else 1
                else:
                    out.append(seg)
                    i += 2
                continue
            if c != "%":
                out.append(c)
                i += 1
                continue
            m = re.match(r"%([-+ #0]*)(\d+|\*)?(?:\.(\d+))?([diouxXeEfgGcsb%])", fmt[i:])
            if not m:
                out.append(c)
                i += 1
                continue
            flags, width, prec, conv = m.groups()
            if any(v and v.isdigit() and int(v) > 4096 for v in (width, prec)):
                raise ShellLimit("printf: field width is too large")
            i += m.end()
            if conv == "%":
                out.append("%")
                continue
            consumed = True
            v = vals[vi] if vi < len(vals) else ""
            vi += 1
            spec = "%" + (flags or "") + (width or "") + ("." + prec if prec is not None else "")
            try:
                if conv in "di":
                    out.append((spec + "d") % int(v or 0))
                elif conv in "ouxX":
                    out.append((spec + conv) % int(v or 0))
                elif conv in "eEfgG":
                    out.append((spec + conv) % float(v or 0))
                elif conv == "c":
                    out.append(v[:1])
                elif conv == "b":
                    out.append(_unescape(v)[0])
                else:
                    out.append((spec + "s") % v)
            except ValueError:
                return_msgs.append(f"bash: printf: {v}: invalid number")
                out.append("0" if conv not in "sbc" else "")
        return consumed

    return_msgs: list[str] = []
    consumed = one_pass()
    while consumed and vi < len(vals):
        consumed = one_pass()
    text = "".join(out)
    return CmdOut(text.rstrip("\n") if text.endswith("\n") else text, 1 if return_msgs else 0) if not return_msgs else CmdOut(
        "\n".join(return_msgs), 1)
