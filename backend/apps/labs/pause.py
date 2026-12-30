"""Pause and resume an untimed lab.

A lab in containers is frozen with `docker pause`, which keeps its processes and the
injected fault exactly as they were. A simulated lab already lives in the database,
so pausing it only stops the clock.
"""
from __future__ import annotations

import logging

from django.utils import timezone

logger = logging.getLogger(__name__)

MAX_PAUSED = 5  # each paused container lab still holds its memory


class PauseError(Exception):
    pass


class EnvironmentLost(PauseError):
    pass


def _docker_client():
    import docker

    return docker.from_env(timeout=10)


def _containers(session) -> list:
    try:
        return _docker_client().containers.list(all=True, filters={"label": f"fixitlab.session_id={session.id}"})
    except Exception as exc:
        raise PauseError("Docker is not reachable. Start Docker and try again.") from exc


def _has_containers(session) -> bool:
    return session.provider != "simulation" and bool(session.container_id)


def pause(session, by: str) -> None:
    if not session.is_untimed:
        raise PauseError("A timed lab cannot be paused.")
    meta = dict(session.metadata or {})
    if meta.get("paused_at"):
        if by == "user":  # the learner now means to keep it
            session.metadata = {**meta, "paused_by": "user"}
            session.save(update_fields=["metadata"])
        return
    if by == "user":
        others = type(session).objects.filter(user=session.user, status="RUNNING").exclude(pk=session.pk)
        if sum((s.metadata or {}).get("paused_by") == "user" for s in others) >= MAX_PAUSED:
            raise PauseError(f"You can keep {MAX_PAUSED} labs paused. Resume or stop one first.")
    frozen = 0
    if _has_containers(session):
        try:
            found = _containers(session)
            for container in found:
                if container.status == "running":
                    container.pause()
                frozen += container.status in ("running", "paused")
        except PauseError:
            # A lab that was only simulated (no Docker here) has nothing to freeze.
            if by == "user" and _was_real(session):
                raise
        except Exception as exc:
            raise PauseError("The lab's containers could not be paused.") from exc
    meta.update(paused_at=timezone.now().timestamp(), paused_by=by, paused_containers=frozen)
    session.metadata = meta
    session.save(update_fields=["metadata"])


def _was_real(session) -> bool:
    """A Docker container id, as opposed to the built-in simulator's."""
    value = session.container_id or ""
    return len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def resume(session) -> None:
    meta = dict(session.metadata or {})
    since = meta.pop("paused_at", None)
    if not since:
        return
    if meta.pop("paused_containers", 0):
        found = _containers(session)
        if not found or any(c.status not in ("paused", "running") for c in found):
            session.mark_terminated()
            raise EnvironmentLost("The computer or Docker restarted, so this lab's environment is gone. "
                                  "Start the lab again; your history and notes are kept.")
        try:
            for container in found:
                if container.status == "paused":
                    container.unpause()
        except Exception as exc:
            raise PauseError("The lab's containers could not be resumed.") from exc
    meta.pop("paused_by", None)
    meta["paused_seconds"] = float(meta.get("paused_seconds") or 0) + max(0.0, timezone.now().timestamp() - since)
    session.metadata = meta
    session.save(update_fields=["metadata"])
