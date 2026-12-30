"""The commands a learner is shown in a solution (LB-05, LB-07).

The graded Linux, RHEL and shell-script labs keep their reference fix in the lab registry (``linux_labs.LABS``), the same
lines the lab is verified with. When a solution is revealed those lines are shown in a fenced block, one command per line,
instead of being run together after the explanation. ``commands`` reads the block back, so lab verification
(``tests/labsim/harness.py``) types exactly what the learner sees.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

HEADER = "Commands (type them in the lab terminal, in this order):"
FENCE = "```"
AFTERWARDS = "Expected output afterwards:"

# A lab whose answer differs in every session (the log it reads is generated when the lab starts) cannot print the values;
# it shows how to find them and where they go.
_FIND_OFFENDER = "grep 'Failed password' /var/log/secure | awk '{print $(NF-3)}' | sort | uniq -c | sort -rn | head -3"
_PER_SESSION_NOTE = ("The log is different in every session. Replace <IP> and <COUNT> below with the address and the count "
                     "on the first line that the first command prints.")
_PER_SESSION_LINES = [
    _FIND_OFFENDER,
    "echo '<IP> <COUNT>' > /root/incident.txt",
    "firewall-cmd --permanent --add-rich-rule='rule family=\"ipv4\" source address=\"<IP>\" reject'",
    "firewall-cmd --reload",
]

_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")
_INLINE = re.compile(r"^(.*?Commands, in order:)[ \t]+(\S.*)$", re.M)
_BLOCK = re.compile(rf"^{FENCE}\n(.*?)\n{FENCE}$", re.M | re.S)


def fix_lines(scenario) -> tuple[list[str], str]:
    """(the reference commands of a registry lab, a note to show above them); ([], "") for any other lab."""
    from apps.labs import expected_output
    from apps.labs.provisioner.simulation import linux_labs

    lab = linux_labs.LABS.get(scenario.slug)
    if lab is None:
        return [], ""
    if lab.fix_fn and not lab.script:
        return list(_PER_SESSION_LINES), _PER_SESSION_NOTE
    return expected_output._fix_lines(scenario, None), ""


def render(scenario, explanation: str | None) -> str | None:
    """`explanation` with its commands set out as a block that can be typed as it stands, after the change step the
    fix needs (``apps.itsm.lab_steps``)."""
    from apps.itsm import lab_steps

    text = _render(scenario, explanation)
    slug = getattr(scenario, "slug", "")
    note = lab_steps.note(slug)
    if not note or note in (text or ""):
        return text
    text = (text or "").replace(f"{FENCE}\n", f"{FENCE}\n{lab_steps.command(slug)}\n", 1)
    return f"{note}\n\n{text}" if text else note


def _render(scenario, explanation: str | None) -> str | None:
    text = explanation or ""
    if FENCE in text:
        return explanation
    try:
        lines, note = fix_lines(scenario)
    except Exception:  # noqa: BLE001 - a solution must be shown even if this fails
        logger.warning("commands not set out for %s", getattr(scenario, "slug", "?"), exc_info=True)
        return explanation
    if not lines:
        # two-ticket and topic labs write "Commands, in order: a ; b" at the end of a paragraph
        if not _INLINE.search(text):
            return explanation
        return _INLINE.sub(lambda m: f"{m[1]}\n{FENCE}\n" + "\n".join(_one_per_line(m[2])) + f"\n{FENCE}", text)
    prose, tail = text, ""
    at = text.find("Commands:")
    if at >= 0:
        after = text.find(AFTERWARDS, at)
        prose, tail = text[:at], (text[after:] if after >= 0 else "")
    prose = re.sub(r"(?<=\S)[ \t]+(?=\(\d\) )", "\n", prose.rstrip())
    head = f"{HEADER}\n{note}" if note else HEADER
    block = f"{head}\n{FENCE}\n" + "\n".join(lines) + f"\n{FENCE}"
    return "\n\n".join(part for part in (prose, block, tail.rstrip()) if part)


def _scan(line: str, quote: str | None) -> tuple[str | None, list[str], bool]:
    """(quote still open, heredoc end words opened, line ends in a backslash) after reading one shell line."""
    ends, i = [], 0
    while i < len(line):
        c = line[i]
        if quote == "'":
            quote = None if c == "'" else quote
        elif c == "\\":
            if i == len(line) - 1:
                return quote, ends, True
            i += 1
        elif quote == '"':
            quote = None if c == '"' else quote
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or line[i - 1].isspace()):
            break
        elif line.startswith("<<<", i):
            i += 2
        elif line.startswith("<<", i) and (m := _HEREDOC.match(line, i)):
            ends.append(m[2])
            i = m.end() - 1
        i += 1
    return quote, ends, False


def _one_per_line(line: str) -> list[str]:
    """``a ; b`` as ``a`` and ``b``; a `` ; `` inside quotes (or escaped, as in ``find -exec``) stays where it is."""
    out, start = [], 0
    for m in re.finditer(r" ; ", line):
        quote, _ends, escaped = _scan(line[start:m.start() + 1], None)
        if not quote and not escaped:
            out.append(line[start:m.start()])
            start = m.end()
    out.append(line[start:])
    return out


def split_commands(block: str) -> list[str]:
    """A block of shell text as the commands typed one after another; heredocs and open quotes stay together."""
    out, held, ends, quote, more = [], [], [], None, False
    for line in block.split("\n"):
        held.append(line)
        if ends:
            if line.strip() == ends[0]:
                ends.pop(0)
        else:
            quote, opened, more = _scan(line, quote)
            ends.extend(opened)
        if not ends and not quote and not more:
            out.append("\n".join(held))
            held = []
    if held:
        out.append("\n".join(held))
    return [c for c in out if c.strip()]


def commands(text: str | None) -> list[str]:
    """Every command in the fenced blocks of a shown solution."""
    return [c for block in _BLOCK.findall(text or "") for c in split_commands(block)]
