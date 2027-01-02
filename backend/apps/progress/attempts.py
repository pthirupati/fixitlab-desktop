"""What actually happened in a graded lab, kept on the session: every check and what it said, and console actions.

The skill map, the after-pass review and the incident export read only these records. Nothing is inferred for a session
that has none (labs run before this was recorded).
"""
from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

MAX_CHECKS = 50
MAX_FAILED_TASKS = 10
MAX_ACTIONS = 300
# What names the thing acted on. Values are never kept: a payload can carry a password.
_TARGETS = ("vm_name", "name", "host", "hostname", "node", "ci", "instance_id", "volume", "service", "path")
_LINES = ("line", "command", "cmd")


def _append(session_id, key: str, entry: dict, limit: int) -> dict | None:
    """Add ``entry`` to a list in the session's metadata, under a row lock. Returns the stored metadata."""
    from apps.labs.models import LabSession

    with transaction.atomic():
        row = LabSession.objects.select_for_update().filter(pk=session_id).only("id", "metadata").first()
        if row is None:
            return None
        meta = dict(row.metadata or {})
        meta[key] = [*(meta.get(key) or []), entry][-limit:]
        LabSession.objects.filter(pk=session_id).update(metadata=meta)
    return meta


def record_check(session, passed: bool, results: list | None = None) -> None:
    """One press of Check (or Submit). Never stops the check being answered."""
    entry = {"at": timezone.now().isoformat(), "passed": bool(passed)}
    if results:
        entry["total"] = len(results)
        entry["done"] = sum(1 for r in results if r.get("done"))
        entry["failed"] = [str(r.get("text") or "")[:200] for r in results if not r.get("done")][:MAX_FAILED_TASKS]
    try:
        meta = _append(session.pk, "checks", entry, MAX_CHECKS)
        if meta is not None:
            session.metadata = meta  # a later full save of this object must not drop what was just written
    except Exception:  # noqa: BLE001 - a record that cannot be written must not fail the check
        logger.warning("check not recorded for session %s", getattr(session, "pk", "?"), exc_info=True)


def checks(session) -> list[dict]:
    return list((session.metadata or {}).get("checks") or [])


def record_action(env_id, console: str, action: str, payload: dict) -> None:
    """A console action that changed something (or a command typed into a console's terminal). Labs only."""
    try:
        entry = {"at": timezone.now().isoformat(), "console": console or "vmware", "action": str(action)[:80],
                 "target": next((str(payload[k])[:120] for k in _TARGETS if payload.get(k)), "")}
        line = next((payload[k] for k in _LINES if isinstance(payload.get(k), str)), "")
        if line:
            entry["line"] = line[:500]
        _append(env_id, "console_actions", entry, MAX_ACTIONS)
    except Exception:  # noqa: BLE001 - recording must not change what the console does
        logger.warning("console action not recorded for %s", env_id, exc_info=True)


def console_actions(session) -> list[dict]:
    return list((session.metadata or {}).get("console_actions") or [])
