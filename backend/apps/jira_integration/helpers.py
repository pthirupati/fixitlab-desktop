"""Shared Jira status helpers."""

from django.conf import settings

CLOSED_STATUSES = frozenset({
    "done", "closed", "resolved", "cancelled", "complete", "completed",
})


def is_jira_closed(status: str) -> bool:
    if not status:
        return False
    normalized = status.strip().lower()
    return normalized in CLOSED_STATUSES or any(
        word in normalized for word in ("done", "closed", "resolved", "cancelled")
    )


def in_app_jira_url(issue_key: str) -> str:
    """Always return the in-app Jira simulation URL for a ticket key."""
    if not issue_key:
        return ""
    return f"{settings.SITE_URL.rstrip('/')}/jira/{issue_key}"


def resolve_jira_issue_url(issue_key: str, stored_url: str = "") -> str:
    """URL shown for a ticket: always the in-app simulation page.

    ``stored_url`` is accepted for backwards compatibility with callers but is ignored — rows
    written while a real Jira Cloud integration existed may hold an Atlassian URL, and that
    must never be surfaced now that the integration is removed.
    """
    return in_app_jira_url(issue_key)
