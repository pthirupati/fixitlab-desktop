"""The interviewer's remarks on commands typed in the practical lab. Rule based: it reads the command name and exit
code, never the output, and says nothing about whether the task is solved (that is what "Check answer" does)."""
from __future__ import annotations

import re

from apps.labs.models import CommandHistory, LabSession

_RULES = (
    (r"\brm\s+-\w*[rf]|\bmkfs|\bdd\b.*\bof=|\breboot\b|\bshutdown\b|\bkill\s+-9|systemctl\s+(stop|disable)|"
     r"kubectl\s+delete|\bdrop\s+(table|database)\b|\biptables\s+-F|\bterraform\s+destroy",
     "{cmd} is hard to undo. What would you check before running it on a production server?"),
    (r"systemctl\s+(re)?start|systemctl\s+(enable|reload)|\bchmod\b|\bchown\b|\bsed\s+-i|kubectl\s+(apply|scale|rollout|set|edit|patch)|"
     r"\b(apt|apt-get|dnf|yum)\s+\w*\s*install|\bmount\b\s+\S|\busermod\b|\bterraform\s+apply|\bansible-playbook\b",
     "You are changing something with {cmd}. How will you confirm it did what you wanted?"),
    (r"journalctl|\bdmesg\b|\b(tail|less)\b|kubectl\s+logs|/var/log",
     "You went to the logs with {cmd}. What are you hoping to find there?"),
    (r"\b(df|du|lsblk|findmnt)\b", "Checking storage with {cmd}. What number would worry you?"),
    (r"\b(ps|top|htop|free|uptime|vmstat|iostat)\b", "Looking at load with {cmd}. What tells you which process matters?"),
    (r"\b(ss|netstat|ip|ping|curl|dig|nslookup|traceroute)\b", "Testing the network with {cmd}. Which layer does that rule out?"),
    (r"systemctl\s+status|kubectl\s+(get|describe)", "{cmd} shows the current state. What stands out to you?"),
    (r"^\s*(man|help)\b|--help", "Checking the manual is fine. Which option are you after?"),
)


def remark(command: str, exit_code) -> str:
    text = " ".join(command.split())
    if not text:
        return ""
    shown = f"`{text[:60]}{'…' if len(text) > 60 else ''}`"
    if exit_code not in (None, 0):
        return f"{shown} did not succeed. What is the error telling you?"
    for pattern, wording in _RULES:
        if re.search(pattern, text, re.IGNORECASE):
            return wording.format(cmd=shown)
    return ""


def narrate(round_obj, after: int) -> dict:
    """{"last_id", "note"}: the newest remark worth making about commands after ``after``."""
    session = LabSession.objects.filter(
        id=round_obj.practical_lab_session_id, user=round_obj.campaign.user).first() if round_obj.practical_lab_session_id else None
    if session is None:
        return {"last_id": after, "note": ""}
    rows = list(CommandHistory.objects.filter(session=session, id__gt=after).order_by("-id")
                .values_list("id", "command", "exit_code")[:20])
    if not rows:
        return {"last_id": after, "note": ""}
    note = next((n for n in (remark(command, code) for _id, command, code in rows) if n), "")
    return {"last_id": rows[0][0], "note": note}
