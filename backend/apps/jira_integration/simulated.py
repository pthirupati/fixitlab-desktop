"""
In-app Jira simulation — the ONLY Jira backend. Full ticket lifecycle in FixitLab's own
database; there is no connection to Atlassian.
"""

from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from typing import Optional

from django.conf import settings
from django.db import connection, transaction
from django.db.models.functions import Length
from django.utils import timezone

from common.delayed import call_later
from .helpers import is_jira_closed
from .models import JiraCommentLog, JiraTicketLog, JiraTicketRun, UserScenarioJiraTicket

logger = logging.getLogger(__name__)

SIMULATED_STATUSES = ("To Do", "In Progress", "On Hold", "Done", "Closed")

ALLOWED_TRANSITIONS = {
    "To Do": {"In Progress", "On Hold"},
    "In Progress": {"On Hold", "Done", "To Do"},
    "On Hold": {"In Progress", "To Do"},
    "Done": {"Closed", "In Progress"},
    "Closed": {"To Do"},
}


# Arbitrary constant: the Postgres advisory-lock id that serialises issue-key allocation.
_ISSUE_KEY_LOCK_ID = 7_310_001


@contextmanager
def _issue_key_lock():
    """Hold a transaction-scoped lock while a new key is allocated AND saved.

    ``issue_key`` has no unique constraint (blank keys are legitimate while a row is
    being created), so two requests creating tickets at once used to read the same
    "last key" and hand out duplicates. The lock must span allocation *and* the save
    that records the key; releasing it after computing the number (as an inner atomic
    block would) leaves the race open. SQLite serialises writers itself.
    """
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [_ISSUE_KEY_LOCK_ID])
        yield


def _next_issue_key() -> str:
    """Next KAN-<n>. Call inside ``_issue_key_lock()``."""
    prefix = getattr(settings, "JIRA_SIMULATION_PREFIX", "KAN")
    # Longest key, then lexically largest, is the numerically largest (no zero padding) —
    # unlike "most recently inserted", which is wrong after a deleted/re-created ticket.
    last = (
        UserScenarioJiraTicket.objects.filter(issue_key__startswith=f"{prefix}-")
        .annotate(_len=Length("issue_key"))
        .order_by("-_len", "-issue_key")
        .values_list("issue_key", flat=True)
        .first()
    )
    num = 1
    if last and "-" in last:
        try:
            num = int(last.split("-", 1)[1]) + 1
        except ValueError:
            num = UserScenarioJiraTicket.objects.filter(issue_key__startswith=f"{prefix}-").count() + 1
    return f"{prefix}-{num}"


def _build_summary(scenario, user) -> str:
    return f"[FixitLab] {scenario.title} — {user.username}"


def _build_description(session=None, user=None, scenario=None) -> str:
    from .sync import _build_issue_body
    return _build_issue_body(session=session, user=user, scenario=scenario)


def _log(session, issue_key, issue_url, action, jira_status="", details=None):
    if session is None:
        return
    JiraTicketLog.objects.create(
        session=session,
        issue_key=issue_key,
        issue_url=issue_url,
        action=action,
        jira_status=jira_status,
        details=details or {},
    )


def _ticket_url(issue_key: str) -> str:
    from .helpers import in_app_jira_url
    return in_app_jira_url(issue_key)


def ensure_scenario_ticket(user, scenario) -> dict:
    mapping, created = UserScenarioJiraTicket.objects.get_or_create(
        user=user,
        scenario=scenario,
        defaults={"issue_key": "", "issue_url": "", "simulated": True},
    )

    needs_create = created or not mapping.issue_key
    if needs_create:
        summary = _build_summary(scenario, user)
        description = _build_description(user=user, scenario=scenario)
        with _issue_key_lock():
            issue_key = _next_issue_key()
            mapping.issue_key = issue_key
            mapping.issue_url = _ticket_url(issue_key)
            mapping.summary = summary
            mapping.description = description
            mapping.priority = getattr(scenario, "jira_priority", "") or "Medium"
            mapping.jira_status = "To Do"
            mapping.simulated = True
            if mapping.run_count < 1:
                mapping.run_count = 1
            mapping.save()

    return {
        "jira_issue_key": mapping.issue_key,
        "jira_issue_url": mapping.issue_url,
        "jira_enabled": True,
        "jira_status": mapping.jira_status,
        "jira_run_count": mapping.run_count,
        "jira_created": needs_create,
        "simulated": True,
    }


def _archive_run(ticket: UserScenarioJiraTicket) -> None:
    """Keep a copy of the run that is about to be cleared. Does nothing when there is no history."""
    comments = list(JiraCommentLog.objects.filter(issue_key=ticket.issue_key).order_by("created_at"))
    logs = list(JiraTicketLog.objects.filter(issue_key=ticket.issue_key).order_by("created_at", "id"))
    if not comments and not logs:
        return
    session = ticket.last_session
    JiraTicketRun.objects.create(
        user_id=ticket.user_id,
        scenario_id=ticket.scenario_id,
        issue_key=ticket.issue_key,
        run_number=ticket.run_count,
        final_status=ticket.jira_status or "To Do",
        summary=ticket.summary,
        priority=ticket.priority,
        solved=bool(session and session.validation_passed) or any(log.action == "validated" for log in logs),
        session_id=str(ticket.last_session_id or ""),
        comments=[
            {"author": c.author, "text": c.text, "created_at": c.created_at.isoformat()}
            for c in comments[-100:]
        ],
        activity=[
            {"action": log.action, "jira_status": log.jira_status, "created_at": log.created_at.isoformat()}
            for log in logs[-100:]
        ],
    )


def _clear_ticket_history(ticket: UserScenarioJiraTicket) -> None:
    """Remove prior run comments/activity so relaunch shows a fresh ticket.

    The run is archived first, so closed work stays visible on the board.
    """
    _archive_run(ticket)
    JiraCommentLog.objects.filter(issue_key=ticket.issue_key).delete()
    JiraTicketLog.objects.filter(issue_key=ticket.issue_key).delete()


def reset_ticket_to_open(ticket: UserScenarioJiraTicket) -> None:
    """Clear Jira history and set ticket back to open (To Do) after lab ends."""
    _clear_ticket_history(ticket)
    ticket.jira_status = "To Do"
    ticket.last_session = None
    ticket.save(update_fields=["jira_status", "last_session", "updated_at"])


def _run_reset_later(session_id: str) -> None:
    from django.db import close_old_connections

    from celery_app.tasks import reset_jira_ticket_after_lab_close

    try:
        reset_jira_ticket_after_lab_close.apply(args=[session_id])
    finally:
        close_old_connections()


def schedule_jira_reset_after_lab_close(session) -> None:
    """Schedule comment/history clear + open status 2 minutes after lab close."""
    if not session or not session.jira_issue_key:
        return
    try:
        from celery_app.tasks import reset_jira_ticket_after_lab_close

        if getattr(settings, "DESKTOP_MODE", False):
            call_later(120, _run_reset_later, str(session.id))
            return
        reset_jira_ticket_after_lab_close.apply_async(
            args=[str(session.id)],
            countdown=120,
        )
    except Exception as exc:
        logger.warning("Could not schedule Jira reset for session %s: %s", session.id, exc)


def sync_lab_started(session) -> dict:
    scenario = session.scenario
    user = session.user
    is_reset = False

    mapping, created = UserScenarioJiraTicket.objects.get_or_create(
        user=user,
        scenario=scenario,
        defaults={"issue_key": "", "issue_url": "", "simulated": True},
    )

    if created or not mapping.issue_key:
        summary = _build_summary(scenario, user)
        description = _build_description(session=session)
        with _issue_key_lock():
            issue_key = _next_issue_key()
            mapping.issue_key = issue_key
            mapping.issue_url = _ticket_url(issue_key)
            mapping.summary = summary
            mapping.description = description
            mapping.priority = getattr(scenario, "jira_priority", "") or "Medium"
            mapping.run_count = 1
            mapping.jira_status = "In Progress"
            mapping.simulated = True
            mapping.last_session = session
            mapping.save()
        _log(session, issue_key, mapping.issue_url, "created", "In Progress", {"run": 1})
    else:
        is_reset = True
        _clear_ticket_history(mapping)
        mapping.run_count += 1
        mapping.last_session = session
        mapping.jira_status = "In Progress"
        mapping.description = _build_description(session=session)
        mapping.save()
        add_comment(
            mapping,
            user,
            f"Lab attempt #{mapping.run_count} started.\nSession: {session.id}",
            session=session,
        )
        _log(session, mapping.issue_key, mapping.issue_url, "reset", "In Progress", {"run_count": mapping.run_count})

    session.jira_issue_key = mapping.issue_key
    session.jira_issue_url = mapping.issue_url
    session.save(update_fields=["jira_issue_key", "jira_issue_url"])

    _log(session, mapping.issue_key, mapping.issue_url, "in_progress", mapping.jira_status, {"reset": is_reset})

    return {
        "jira_issue_key": mapping.issue_key,
        "jira_issue_url": mapping.issue_url,
        "jira_enabled": True,
        "jira_run_count": mapping.run_count,
        "jira_reset": is_reset,
        "simulated": True,
    }


def sync_lab_completed(session, score=0, time_taken=0) -> dict:
    """Add resolution comment only — ticket status must be updated manually by the engineer."""
    if not session.jira_issue_key:
        return {}
    ticket = UserScenarioJiraTicket.objects.filter(
        user=session.user, issue_key=session.jira_issue_key
    ).first()
    if not ticket:
        return {}
    minutes = time_taken // 60 if time_taken else 0
    add_comment(
        ticket,
        session.user,
        (
            f"Lab validation passed.\n"
            f"Score: {score}{'/100' if score <= 100 else ' (includes time bonus)'}\n"
            f"Time: {minutes} min\n"
            f"Session: {session.id}\n\n"
            f"Please update the ticket status and close it when the incident is resolved."
        ),
        session=session,
    )
    _log(session, ticket.issue_key, ticket.issue_url, "validated", ticket.jira_status, {"score": score})
    return {"jira_issue_key": ticket.issue_key, "jira_issue_url": ticket.issue_url, "jira_enabled": True}


def sync_lab_stopped(session, reason="Lab stopped") -> dict:
    """Lab stopped — log only; Jira status stays under engineer control."""
    if not session.jira_issue_key:
        return {}
    ticket = UserScenarioJiraTicket.objects.filter(
        user=session.user, issue_key=session.jira_issue_key
    ).first()
    if not ticket:
        return {}
    add_comment(
        ticket,
        session.user,
        f"Lab session ended: {reason}. Session: {session.id}.",
        session=session,
    )
    _log(session, ticket.issue_key, ticket.issue_url, "lab_stopped", ticket.jira_status, {"reason": reason})
    return {"jira_issue_key": ticket.issue_key, "jira_issue_url": ticket.issue_url, "jira_enabled": True}


def sync_lab_expired(session) -> dict:
    """Auto-close Jira ticket when lab session times out."""
    if not session.jira_issue_key:
        return {}
    ticket = UserScenarioJiraTicket.objects.filter(
        user=session.user, issue_key=session.jira_issue_key
    ).first()
    if not ticket:
        return {}
    minutes = session.duration_limit // 60 if session.duration_limit else 0
    add_comment(
        ticket,
        session.user,
        (
            f"Lab session auto-expired after {minutes} minutes.\n"
            f"Session: {session.id}\n"
            f"Closing ticket due to lab timeout."
        ),
        session=session,
    )
    close_status = "Closed" if "Closed" in ALLOWED_TRANSITIONS.get(ticket.jira_status or "In Progress", set()) else "Done"
    try:
        transition_ticket(ticket, session.user, close_status, session=session)
    except ValueError:
        ticket.jira_status = "Closed"
        ticket.save(update_fields=["jira_status", "updated_at"])
        from .completion import finalize_lab_completion_if_ready
        finalize_lab_completion_if_ready(session)
    _log(session, ticket.issue_key, ticket.issue_url, "expired", ticket.jira_status, {})
    return {"jira_issue_key": ticket.issue_key, "jira_issue_url": ticket.issue_url, "jira_enabled": True}


def sync_lab_in_progress(session) -> dict:
    if not session.jira_issue_key:
        return {}
    ticket = UserScenarioJiraTicket.objects.filter(
        user=session.user, issue_key=session.jira_issue_key
    ).first()
    if ticket:
        transition_ticket(ticket, session.user, "In Progress", session=session)
    return {"jira_issue_key": session.jira_issue_key, "jira_issue_url": session.jira_issue_url, "jira_enabled": True}


def get_ticket_for_user(issue_key: str, user) -> Optional[UserScenarioJiraTicket]:
    """Return ticket if owned by user, or any ticket when viewer is platform staff."""
    qs = UserScenarioJiraTicket.objects.filter(
        issue_key=issue_key,
    ).select_related("scenario", "last_session", "user")
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return qs.first()
    return qs.filter(user=user).first()


def ticket_detail_payload(ticket: UserScenarioJiraTicket) -> dict:
    session_filter = {"session": ticket.last_session} if ticket.last_session_id else {}
    comments = (
        JiraCommentLog.objects.filter(issue_key=ticket.issue_key, **session_filter)
        .order_by("-created_at")[:20]
    )
    logs = (
        JiraTicketLog.objects.filter(issue_key=ticket.issue_key, **session_filter)
        .order_by("-created_at")[:15]
    )
    return {
        "issue_key": ticket.issue_key,
        "issue_url": ticket.issue_url,
        "summary": ticket.summary or _build_summary(ticket.scenario, ticket.user),
        "description": ticket.description or "",
        "jira_status": ticket.jira_status or "To Do",
        "priority": ticket.priority or "Medium",
        "simulated": ticket.simulated,
        "is_closed": is_jira_closed(ticket.jira_status),
        "run_count": ticket.run_count,
        "created_at": ticket.created_at.isoformat(),
        "allowed_transitions": sorted(ALLOWED_TRANSITIONS.get(ticket.jira_status or "To Do", set())),
        "scenario": {
            "id": ticket.scenario_id,
            "slug": ticket.scenario.slug,
            "title": ticket.scenario.title,
        },
        "owner": {
            "id": ticket.user_id,
            "username": ticket.user.username,
            "email": ticket.user.email,
        },
        "last_session_id": str(ticket.last_session_id) if ticket.last_session_id else None,
        "updated_at": ticket.updated_at.isoformat(),
        "comments": [
            {"author": c.author, "text": c.text, "created_at": c.created_at.isoformat()}
            for c in comments
        ],
        "activity": [
            {
                "action": log.action,
                "jira_status": log.jira_status,
                "created_at": log.created_at.isoformat(),
            }
            for log in logs
        ],
    }


CUSTOMER_AUTHOR = "Customer (Reporter)"


def _customer_persona_name(scenario) -> str:
    return getattr(scenario, "subtitle", None) or scenario.title.split("—")[0].strip() or "End User"


def generate_customer_bot_reply(ticket, user_text: str) -> str:
    """Simulated end-user reply — acts as the customer who reported the incident."""
    scenario = ticket.scenario
    text = (user_text or "").lower()
    created = ticket.created_at.strftime("%B %d, %Y at %H:%M UTC")
    impact = (scenario.description or "")[:400]
    error_detail = (scenario.initial_state or scenario.description or "The service is not working as expected.")[:500]
    persona = _customer_persona_name(scenario)

    if any(w in text for w in ("when", "created", "raised", "reported", "opened")):
        return (
            f"Hi, this was reported on {created}. "
            f"I noticed the problem during our morning checks and raised it immediately.\n\n— {persona}"
        )
    if any(w in text for w in ("impact", "affect", "business", "users", "severity")):
        return (
            f"The impact is significant — {impact}\n\n"
            f"Our team is blocked until this is resolved. Please treat this as urgent.\n\n— {persona}"
        )
    if any(w in text for w in ("error", "symptom", "issue", "problem", "detail", "describe", "log")):
        return (
            f"Here is what we are seeing:\n\n{error_detail}\n\n"
            f"Let me know if you need more logs or screenshots.\n\n— {persona}"
        )
    if any(w in text for w in ("hold", "waiting", "customer", "update")):
        return (
            f"We are waiting on your update. The issue is still affecting us. "
            f"Can you share an ETA?\n\n— {persona}"
        )
    return (
        f"Thanks for looking into this. To recap: {error_detail[:300]}\n\n"
        f"Please keep me posted on progress.\n\n— {persona}"
    )


def transition_ticket(ticket, user, new_status: str, session=None) -> UserScenarioJiraTicket:
    current = ticket.jira_status or "To Do"
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new_status not in allowed and new_status != current:
        raise ValueError(f"Cannot transition from '{current}' to '{new_status}'")

    ticket.jira_status = new_status
    ticket.save(update_fields=["jira_status", "updated_at"])
    _log(session or ticket.last_session, ticket.issue_key, ticket.issue_url, "webhook", new_status, {"by": user.username})

    if is_jira_closed(new_status):
        from .completion import finalize_lab_completion_if_ready
        target_session = session or ticket.last_session
        if target_session is None:
            # The link is cleared when a ticket is reset (v0.1.3 did so as soon
            # as the lab ended), but a solve still waiting for this close counts.
            from apps.labs.models import LabSession

            target_session = (
                LabSession.objects.filter(
                    user_id=ticket.user_id,
                    scenario_id=ticket.scenario_id,
                    jira_issue_key=ticket.issue_key,
                    validation_passed=True,
                    completion_finalized=False,
                )
                .order_by("-started_at")
                .first()
            )
        if target_session:
            finalize_lab_completion_if_ready(target_session)

    return ticket


def add_comment(ticket, user, text: str, session=None, author: str | None = None) -> JiraCommentLog:
    # jira_comment_id is unique. A millisecond timestamp collided whenever two comments
    # landed in the same ms — e.g. the user's comment and the customer bot's immediate
    # reply in JiraIssueCommentView — turning a normal comment into a 500.
    comment_id = f"sim-{ticket.issue_key}-{uuid.uuid4().hex[:12]}"
    if author:
        author_name = author
    elif user is None:
        author_name = CUSTOMER_AUTHOR
    else:
        author_name = user.get_full_name() or user.username
    return JiraCommentLog.objects.create(
        session=session or ticket.last_session,
        issue_key=ticket.issue_key,
        jira_comment_id=comment_id,
        author=author_name,
        text=text[:8000],
        created_at=timezone.now(),
    )


def add_customer_reply(ticket, user_text: str, session=None) -> JiraCommentLog:
    reply = generate_customer_bot_reply(ticket, user_text)
    return add_comment(ticket, None, reply, session=session, author=CUSTOMER_AUTHOR)
