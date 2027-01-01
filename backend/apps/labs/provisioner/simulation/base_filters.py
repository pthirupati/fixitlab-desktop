"""Small text filters of the base lab shell: nl, tac, rev, paste, comm, column, fold, expand."""
from __future__ import annotations

import re

from .lw_core import CmdOut, ok, fail
from .shell_limits import MAX_FIELD_WIDTH


def _number(value, default: int, name: str, minimum: int = 0):
    """(number, error) for an option value."""
    if value is None:
        return default, None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None, fail(f"{name}: invalid number: '{value}'", 1)
    if not minimum <= number <= MAX_FIELD_WIDTH:
        return None, fail(f"{name}: invalid number: '{value}': Numerical result out of range", 1)
    return number, None


def _read(shell, name: str, files: list[str]):
    """(texts, error) for the file operands, or piped/redirected input when there are none."""
    stdin = getattr(shell, "_stdin", None)
    if not files:
        files = ["-"]
    texts = []
    for f in files:
        if f == "-":
            if stdin is None:
                return None, fail(f"{name}: waiting for input is not possible here; give a file or pipe data in", 1)
            texts.append(stdin)
            continue
        content = shell.state.read_file(f)
        if content is None:
            why = "Is a directory" if shell.state.is_dir(shell.state.resolve_path(f)) else "No such file or directory"
            return None, fail(f"{name}: {f}: {why}", 1)
        texts.append(content)
    return texts, None


def _split_flags(args: list[str], with_value: str = ""):
    flags, operands, i = {}, [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("-") and len(a) > 1:
            for at, ch in enumerate(a[1:], 1):  # a value may follow other letters: -sd+
                if ch in with_value:
                    flags[ch] = a[at + 1:] or (args[i + 1] if i + 1 < len(args) else "")
                    i += 0 if a[at + 1:] else 1
                    break
                flags[ch] = True
        else:
            operands.append(a)
        i += 1
    return flags, operands


def cmd_nl(shell, args):
    flags, files = _split_flags(args, "bwsv")
    texts, err = _read(shell, "nl", files)
    if err:
        return err
    every = flags.get("b") == "a"                       # default is -bt: blank lines are not numbered
    width, err = _number(flags.get("w"), 6, "nl", 1)
    if err:
        return err
    sep = flags.get("s", "\t")
    n, err = _number(flags.get("v"), 1, "nl", -MAX_FIELD_WIDTH)
    if err:
        return err
    out = []
    for line in "".join(texts).splitlines():
        if line or every:
            out.append(f"{n:>{width}}{sep}{line}")
            n += 1
        else:
            out.append(" " * (width + 1))
    return ok("\n".join(out))


def cmd_tac(shell, args):
    _, files = _split_flags(args)
    texts, err = _read(shell, "tac", files)
    return err or ok("\n".join(ln for t in texts for ln in reversed(t.splitlines())))


def cmd_rev(shell, args):
    _, files = _split_flags(args)
    texts, err = _read(shell, "rev", files)
    return err or ok("\n".join(ln[::-1] for t in texts for ln in t.splitlines()))


def cmd_paste(shell, args):
    flags, files = _split_flags(args, "d")
    texts, err = _read(shell, "paste", files)
    if err:
        return err
    delim = str(flags.get("d") or "\t").replace("\\t", "\t").replace("\\n", "\n")[0]
    cols = [t.splitlines() for t in texts]
    if flags.get("s"):
        return ok("\n".join(delim.join(c) for c in cols))
    height = max((len(c) for c in cols), default=0)
    return ok("\n".join(delim.join(c[i] if i < len(c) else "" for c in cols) for i in range(height)))


def cmd_comm(shell, args):
    flags, files = _split_flags(args)
    if len(files) != 2:
        return fail("comm: missing operand\nTry 'comm --help' for more information.", 1)
    texts, err = _read(shell, "comm", files)
    if err:
        return err
    a, b = texts[0].splitlines(), texts[1].splitlines()
    shown = [c for c in "123" if c not in flags]
    out, i, j = [], 0, 0
    while i < len(a) or j < len(b):
        if j >= len(b) or (i < len(a) and a[i] < b[j]):
            col, line, i = "1", a[i], i + 1
        elif i >= len(a) or b[j] < a[i]:
            col, line, j = "2", b[j], j + 1
        else:
            col, line, i, j = "3", a[i], i + 1, j + 1
        if col in shown:
            out.append("\t" * shown.index(col) + line)
    return ok("\n".join(out))


def cmd_column(shell, args):
    flags, files = _split_flags(args, "soc")
    texts, err = _read(shell, "column", files)
    if err:
        return err
    lines = [ln for ln in "".join(texts).splitlines() if ln.strip()]
    if not flags.get("t"):
        return ok("\n".join(lines))
    sep = flags.get("s")
    rows = [re.split("[" + re.escape(sep) + "]", ln) if sep else ln.split() for ln in lines]
    widths = [max((len(r[i]) for r in rows if i < len(r)), default=0) for i in range(max(map(len, rows), default=0))]
    join = flags.get("o", "  ")
    return ok("\n".join(join.join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip() for r in rows))


def cmd_fold(shell, args):
    flags, files = _split_flags(args, "w")
    texts, err = _read(shell, "fold", files)
    if err:
        return err
    width, err = _number(flags.get("w"), 80, "fold", 1)
    if err:
        return err
    return ok("\n".join(ln[i:i + width] for t in texts for ln in t.splitlines() for i in range(0, max(1, len(ln)), width)))


def cmd_expand(shell, args):
    flags, files = _split_flags(args, "t")
    texts, err = _read(shell, "expand", files)
    tab, bad = _number(flags.get("t"), 8, "expand", 1)
    return bad or err or ok("\n".join(ln.expandtabs(tab) for t in texts for ln in t.splitlines()))


COMMANDS = {"nl": cmd_nl, "tac": cmd_tac, "rev": cmd_rev, "paste": cmd_paste, "comm": cmd_comm, "column": cmd_column,
            "fold": cmd_fold, "expand": cmd_expand}
