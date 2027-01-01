"""``chg``: change management from any terminal, and the terminal's door to the change policy."""
from __future__ import annotations

import logging
import re
import shlex

from . import change, policy, product_labs
from . import constants as C

logger = logging.getLogger(__name__)

_USAGE = """usage: chg raise [--wait] [--emergency] [actions=A,B] [ci=NAME] [justification='..'] [plan='..']
                 [backout='..'] [verify='..'] [impact='..'] [start='YYYY-MM-DDTHH:MM' end='..']
       chg status            changes of this lab and who they wait for
       chg show CHG          one change with its approvals
       chg start [CHG]       begin implementing an approved change
       chg close CHG 'what you checked' [--failed]
       chg cancel CHG
       chg std               the pre-approved standard changes"""
_STAGES = {"authorize": "waiting for approval", "scheduled": "approved, not started", "implement": "implementing",
           "rejected": "not approved", "closed": "closed", "cancelled": "cancelled"}
_KEYS = {"justification": "justification", "plan": "implementation_plan", "backout": "backout_plan",
         "verify": "verification_plan", "impact": "impact", "start": "planned_start", "end": "planned_end"}
# Consoles that are not a logged-in shell on a running system: repairing a boot is not a change to a running service.
_RECOVERY_PROMPT = re.compile(r"grub|initramfs|dracut|emergency|rescue|switch_root|^sh-\d", re.I)


def terminal_door(session, line: str, prompt: str = "", shell=None) -> str | None:
    """Text to show instead of running ``line`` (a ``chg`` command, or a refusal), or None to let it run."""
    words = line.split()
    try:
        if words[:1] == ["chg"] or words[:2] == ["sudo", "chg"]:
            said = run(session, line.split("chg", 1)[1])
            if "close" in words:  # a product lab's incident waits for its change to be closed
                product_labs.observe(getattr(shell, "state", None), force=True)
            return said
        if not change.scope(session.id)["controlled"]:
            return None
        state = getattr(shell, "state", None)
        files = getattr(state, "vfs", None)

        def read(path):
            node = files.get(path) if files is not None else None
            return node.get("content") if isinstance(node, dict) and node.get("type") == "file" else None

        actions = policy.classify_command(line, getattr(state, "cwd", "") or "/root", read)
        actions += [a for a in product_labs.terminal_classes(state, line) if a not in actions]
        if _RECOVERY_PROMPT.search(prompt or ""):
            actions = [a for a in actions if a not in ("reboot", "poweroff")]
        return change.require(session.id, actions)
    except Exception:  # noqa: BLE001 - a fault in change control must not freeze the terminal
        logger.warning("change control failed for session %s", getattr(session, "id", "?"), exc_info=True)
        return None


def _describe(record) -> str:
    info = change.data_of(record)
    out = [f"{record.number}  {info.get('change_type', 'normal')}  risk {info.get('risk', '-')}  "
           f"{_STAGES.get(info.get('stage'), info.get('stage'))}",
           f"  covers: {', '.join(info.get('actions') or [])}"]
    if info.get("policy"):
        out.append(f"  pre-approved policy: {info['policy']}")
    out += [f"  warning: {w}" for w in info.get("warnings") or []]
    if info.get("assessed_impact"):
        out.append(f"  impact: {info['assessed_impact']}")
    for a in info.get("approvals") or []:
        state = a["decision"] if info.get("stage") != change.STAGE_AUTHORIZE else "pending"
        out.append(f"  {a['role']}: {a['name']} (simulated) - {state}")
    if info.get("stage") == change.STAGE_REJECTED:
        out += [f"  - {reason}" for reason in info.get("cab_reasons") or []]
    return "\n".join(out)


def _next_step(record) -> str:
    stage = change.data_of(record).get("stage")
    return {"authorize": "The approvers answer in a few seconds: `chg status`, then `chg start`.",
            "scheduled": f"`chg start {record.number}` when you are ready.",
            "implement": f"Do the work, check it, then `chg close {record.number} 'what you checked'`.",
            "rejected": "Fix the points above and run `chg raise` again."}.get(stage, "")


def run(session, arguments: str) -> str:
    """One ``chg`` command for this lab session."""
    try:
        words = shlex.split(arguments)
    except ValueError:
        return "chg: unfinished quote"
    verb, rest = (words[0], words[1:]) if words else ("help", [])
    if verb in ("help", "-h", "--help"):
        return _USAGE
    if verb == "std":
        return "\n".join(f"{ident}  {entry}" for ident, entry in policy.STANDARD.values())
    if not change.scope(session.id)["controlled"]:
        return "This lab is a sandbox: nothing here needs a change."
    try:
        if verb == "raise":
            return _raise(session, rest)
        records = change.session_changes(session.id)
        if verb in ("status", "list"):
            return "\n".join(_describe(r) for r in records) or "No changes raised in this lab."
        wanted = next((w for w in rest if w.upper().startswith("CHG")), "").upper()
        record = next((r for r in records if r.number == wanted), None)
        if record is None and not wanted and verb == "start":
            record = next((r for r in reversed(records)
                           if change.data_of(r).get("stage") in ("scheduled", "authorize")), None)
        if record is None:
            return "chg: no such change in this lab (see `chg status`)"
        if verb == "show":
            return _describe(record)
        if verb in ("start", "close", "cancel"):
            notes = " ".join(w for w in rest if w.upper() != wanted and w != "--failed")
            change.advance(record, {"close": "complete"}.get(verb, verb), user=session.user, notes=notes,
                           outcome="failed" if "--failed" in rest else "successful")
            return f"{_describe(record)}\n{_next_step(record)}".rstrip()
    except ValueError as exc:
        return f"chg: {exc}"
    return _USAGE


def _raise(session, rest: list[str]) -> str:
    payload: dict = {}
    for word in rest:
        key, eq, value = word.partition("=")
        if not eq:
            continue
        if key == "actions":
            unknown = [a for a in value.split(",") if a and a not in change.ACTIONS]
            if unknown:
                raise ValueError(f"unknown class {unknown[0]}. Classes: {', '.join(change.ACTIONS)}.")
            payload["actions"] = [a for a in value.split(",") if a]
        elif key == "ci":
            payload["cis"] = [c for c in value.split(",") if c]
        elif key in _KEYS:
            payload[_KEYS[key]] = value
        else:
            raise ValueError(f"unknown field {key}")
    if "--emergency" in rest:
        payload["change_type"] = "emergency"
    wait = "--wait" in rest
    record = change.raise_for_session(session.id, payload, user=session.user, wait=wait, start=wait)
    priority = dict(C.PRIORITIES).get(record.priority, record.priority)
    return f"Incident {record.parent.number} ({priority})\n{_describe(record)}\n{_next_step(record)}".rstrip()
