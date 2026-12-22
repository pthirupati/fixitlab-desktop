"""`terraform fmt` for the lab console: canonical HCL layout without touching the meaning of the file.

Rules implemented (the ones `terraform fmt` applies to ordinary files): two-space indentation by bracket depth, one space
around `=` in attributes with the `=` signs of consecutive single-line attributes aligned, a space before an opening
`{`, no trailing whitespace, no blank lines at the start or end of a file and at most one blank line in a row. Comments and
heredoc bodies are left as written. Not implemented: re-spacing of operators inside expressions and wrapping of long lines.
"""

from __future__ import annotations

import re

_ATTR = re.compile(r'^([A-Za-z_][\w\-]*)\s*=(?![=>])\s*(.*)$')
_OPEN_BRACE = re.compile(r'^(.*[^\s{])\{\s*$')
_HEREDOC = re.compile(r'<<-?\s*([A-Za-z_][\w]*)\s*$')


def _scan(line: str) -> tuple[int, int, bool]:
    """(net bracket change, leading closers, in unterminated block comment) for one line, skipping strings and comments."""
    net, lead, seen_other = 0, 0, False
    i, n, in_str = 0, len(line), False
    while i < n:
        ch = line[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str, seen_other = True, True
        elif ch == "#" or line.startswith("//", i):
            break
        elif ch in "{[(":
            net += 1
            seen_other = True
        elif ch in "}])":
            net -= 1
            if not seen_other:
                lead += 1
        elif not ch.isspace():
            seen_other = True
        i += 1
    return net, lead, False


def _spacing(line: str) -> str:
    """Space after commas and around `=`, `=>`, `==`, `!=`, `&&`, `||` outside strings and comments."""
    out: list[str] = []
    i, n, in_str = 0, len(line), False
    while i < n:
        ch = line[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(line[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
        elif ch == "#" or line.startswith("//", i):
            out.append(line[i:])
            break
        elif ch == "{" and i + 1 < n and line[i + 1] not in " \t}":
            out.append("{ ")
        elif ch == "}" and out and out[-1] not in " \t{" and "{" in "".join(out) and "".join(out).count("{") > "".join(out).count("}"):
            out.append(" }")
        elif ch == ",":
            out.append(",")
            if i + 1 < n and line[i + 1] not in " \t":
                out.append(" ")
        else:
            op = next((o for o in ("==", "!=", "=>", "&&", "||", "<=", ">=", "=") if line.startswith(o, i)), None)
            if op is None or (op == "=" and i > 0 and line[i - 1] in "!<>="):
                out.append(ch)
            else:
                while out and out[-1] == " ":
                    out.pop()
                out.append(f" {op} ")
                i += len(op)
                while i < n and line[i] == " ":
                    i += 1
                continue
        i += 1
    return "".join(out).rstrip()


def format_hcl(text: str) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    protected: set[int] = set()
    groups: list[int] = []     # one entry per indented level: how many brackets that line left open
    heredoc: str | None = None
    in_block_comment = False
    for raw in lines:
        if heredoc is not None:
            protected.add(len(out))
            out.append(raw.rstrip("\n"))
            if raw.strip() == heredoc:
                heredoc = None
            continue
        line = raw.strip()
        if in_block_comment:
            protected.add(len(out))
            out.append(("  " * len(groups) + " " + line) if line else "")
            if "*/" in line:
                in_block_comment = False
            continue
        if not line:
            out.append("")
            continue
        if line.startswith("/*"):
            out.append("  " * len(groups) + line)
            in_block_comment = "*/" not in line
            continue
        if line.startswith("#") or line.startswith("//"):
            out.append("  " * len(groups) + line)
            continue
        line = _spacing(line)
        m = _ATTR.match(line)
        if m:
            line = f"{m.group(1)} = {m.group(2)}"
        else:
            mb = _OPEN_BRACE.match(line)
            if mb:
                line = f"{mb.group(1).rstrip()} {{"
        net, lead, _ = _scan(line)
        for _ in range(lead):
            if groups:
                groups[-1] -= 1
                if groups[-1] <= 0:
                    groups.pop()
        out.append("  " * len(groups) + line)
        rest = net + lead
        if rest > 0:
            groups.append(rest)
        while rest < 0 and groups:
            groups[-1] -= 1
            rest += 1
            if groups[-1] <= 0:
                groups.pop()
        hm = _HEREDOC.search(line)
        if hm:
            heredoc = hm.group(1)
    # align `=` in runs of single-line attributes that share an indent
    i = 0
    while i < len(out):
        m = _ATTR.match(out[i].strip()) if out[i].strip() and i not in protected else None
        if not m or not _single_line_attr(out[i]):
            i += 1
            continue
        ind = len(out[i]) - len(out[i].lstrip())
        j = i
        while j < len(out) and j not in protected and out[j].strip() and (len(out[j]) - len(out[j].lstrip())) == ind and _ATTR.match(out[j].strip()) and _single_line_attr(out[j]):
            j += 1
        width = max(len(_ATTR.match(out[k].strip()).group(1)) for k in range(i, j))
        for k in range(i, j):
            mk = _ATTR.match(out[k].strip())
            out[k] = " " * ind + f"{mk.group(1).ljust(width)} = {mk.group(2)}"
        i = j
    while out and out[0] == "":
        out.pop(0)
    while out and out[-1] == "":
        out.pop()
    collapsed: list[str] = []
    for ln in out:
        if ln == "" and collapsed and collapsed[-1] == "":
            continue
        collapsed.append(ln.rstrip())
    return "\n".join(collapsed) + "\n" if collapsed else ""


def _single_line_attr(line: str) -> bool:
    net, _lead, _ = _scan(line.strip())
    return net == 0 and not _HEREDOC.search(line)
