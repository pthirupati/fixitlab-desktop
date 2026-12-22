"""Business logic for durable account data (kept out of the views for testing)."""
from __future__ import annotations

import base64
import json
import logging
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

REVOKED_SID_TTL = 16 * 60  # longer than the 15 min access-token lifetime
REVOKED_SID_KEY = "revoked_sid:{sid}"

MAX_NOTE_BODY_BYTES = 65536
MAX_NOTE_TITLE = 200
MAX_LIVE_NOTES = 2000
MAX_PREF_KEYS = 200
MAX_PREF_VALUE_BYTES = 4096


# ── audit ────────────────────────────────────────────────────────────────
def audit(user, action: str, request=None, **metadata):
    """Append a critical-account-change row. Never raises into the caller."""
    try:
        from apps.audit.models import AuditLog

        ip = None
        ua = ""
        if request is not None:
            ip = getattr(request, "client_ip", None) or request.META.get("REMOTE_ADDR") or None
            ua = (request.META.get("HTTP_USER_AGENT") or "")[:300]
        AuditLog.objects.create(
            user=user, action=action, metadata=metadata, ip_address=ip, user_agent=ua,
        )
    except Exception:  # noqa: BLE001
        logger.warning("audit write failed action=%s", action, exc_info=True)


# ── sessions ─────────────────────────────────────────────────────────────
def _payload(token_str: str) -> dict:
    """Read claims of a token WE issued (from our own DB); no trust is derived."""
    try:
        part = token_str.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part))
    except Exception:  # noqa: BLE001
        return {}


def live_refresh_tokens(user):
    from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

    return (
        OutstandingToken.objects.filter(user=user, expires_at__gt=timezone.now())
        .filter(blacklistedtoken__isnull=True)
        .order_by("created_at")
    )


def list_sessions(user, current_sid: str | None):
    sessions: dict[str, dict] = {}
    legacy = 0
    for ot in live_refresh_tokens(user):
        sid = _payload(ot.token).get("sid")
        if not sid:
            legacy += 1
            continue
        row = sessions.setdefault(sid, {"sid": sid, "created_at": ot.created_at, "last_refreshed_at": ot.created_at})
        row["last_refreshed_at"] = max(row["last_refreshed_at"], ot.created_at)
    out = [
        {
            "sid": r["sid"],
            "created_at": r["created_at"].isoformat(),
            "last_refreshed_at": r["last_refreshed_at"].isoformat(),
            "current": r["sid"] == current_sid,
        }
        for r in sessions.values()
    ]
    if legacy:
        out.append({"sid": None, "legacy": True, "count": legacy, "current": current_sid is None})
    return out


def revoke_session(user, sid: str) -> bool:
    """Blacklist every refresh token of ``sid``; True if any token matched."""
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

    matched = False
    for ot in live_refresh_tokens(user):
        if _payload(ot.token).get("sid") == sid:
            BlacklistedToken.objects.get_or_create(token=ot)
            matched = True
    if matched:
        cache.set(REVOKED_SID_KEY.format(sid=sid), user.id, REVOKED_SID_TTL)
    return matched


def revoke_other_sessions(user, keep_sid: str | None) -> int:
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

    n = 0
    sids = set()
    for ot in live_refresh_tokens(user):
        sid = _payload(ot.token).get("sid")
        if sid:
            sids.add(sid)
        elif keep_sid:
            # Pre-sid (legacy) session: cannot be listed individually, but the caller
            # is identifiable by sid, so everything without one is "another session".
            BlacklistedToken.objects.get_or_create(token=ot)
            n += 1
    for sid in sids:
        if sid != keep_sid and revoke_session(user, sid):
            n += 1
    return n


def is_sid_revoked(sid: str) -> bool:
    return bool(sid) and cache.get(REVOKED_SID_KEY.format(sid=sid)) is not None


# ── completions ──────────────────────────────────────────────────────────
def reconcile_completions(user) -> int:
    """Create events for any server-verified completed session lacking one."""
    from apps.labs.models import LabSession

    from .models import LabCompletionEvent
    from .signals import record_completion

    have = set(LabCompletionEvent.objects.filter(user=user).values_list("session_id", flat=True))
    n = 0
    qs = LabSession.objects.filter(user=user, validation_passed=True, status="COMPLETED").select_related("scenario")
    for s in qs.exclude(id__in=have).iterator(chunk_size=200):
        if record_completion(s):
            n += 1
    return n


def summary(user) -> dict:
    from apps.progress.models import UserAchievement, UserScenarioProgress

    from .models import LabCompletionEvent

    rows = list(UserScenarioProgress.objects.filter(user=user).select_related("scenario"))
    return {
        "completed_scenarios": sum(1 for r in rows if r.completed),
        "total_attempts": sum(r.attempts for r in rows),
        "best_scores": {r.scenario.slug: r.best_score for r in rows if r.best_score},
        "achievements": list(UserAchievement.objects.filter(user=user).values_list("achievement", flat=True)),
        "completions_total": LabCompletionEvent.objects.filter(user=user).count(),
    }


# ── entitlements ─────────────────────────────────────────────────────────
def entitlements(user) -> dict:
    from apps.billing.models import Subscription
    from apps.billing.subscription_utils import (
        active_tech_subscriptions_qs,
        is_tech_subscription_in_grace,
        user_has_complimentary_access,
    )

    techs = []
    active_ids = set(active_tech_subscriptions_qs(user).values_list("id", flat=True))
    for sub in user.tech_subscriptions.select_related("technology"):
        in_grace = is_tech_subscription_in_grace(sub)
        if sub.id in active_ids or in_grace:
            techs.append({
                "technology_slug": sub.technology.slug,
                "expires_at": sub.expires_at.isoformat() if sub.expires_at else None,
                "cancelled": sub.cancelled_at is not None,
                "in_grace": bool(in_grace and sub.id not in active_ids),
            })
    plan = "free"
    row = Subscription.objects.filter(user=user, is_active=True).select_related("plan").first()
    if row and (row.expires_at is None or row.expires_at > timezone.now()):
        plan = row.plan.code
    interview = None
    try:
        from apps.interviews.models import InterviewEntitlement

        ent = InterviewEntitlement.objects.filter(user=user).select_related("plan_tier").first()
        if ent:
            interview = {
                "plan": ent.plan_tier.code if ent.plan_tier_id else None,
                "active": bool(ent.is_active),
                "period_end": ent.period_end.isoformat() if ent.period_end else None,
            }
    except Exception:  # noqa: BLE001
        interview = None
    return {
        "as_of": timezone.now().isoformat(),
        "plan": plan,
        "complimentary": bool(user_has_complimentary_access(user)),
        "technologies": techs,
        "interview": interview,
    }


# ── notes ────────────────────────────────────────────────────────────────
class ValidationFailure(Exception):
    def __init__(self, message, code="validation_error", status=400):
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


def clean_note_input(data) -> dict:
    title = data.get("title", "")
    body = data.get("body", "")
    slug = data.get("scenario_slug", "") or ""
    if not all(isinstance(x, str) for x in (title, body, slug)):
        raise ValidationFailure("title, body and scenario_slug must be strings")
    if len(title) > MAX_NOTE_TITLE or len(slug) > 200:
        raise ValidationFailure("title or scenario_slug too long")
    if len(body.encode("utf-8")) > MAX_NOTE_BODY_BYTES:
        raise ValidationFailure("note body exceeds 64 KiB", "payload_too_large", 413)
    mid = data.get("mutation_id", "") or ""
    if not isinstance(mid, str) or len(mid) > 64:
        raise ValidationFailure("mutation_id must be a string up to 64 chars")
    return {"title": title, "body": body, "scenario_slug": slug, "mutation_id": mid}


def note_dict(n) -> dict:
    return {
        "id": str(n.id),
        "scenario_slug": n.scenario_slug,
        "title": n.title,
        "body": "" if n.deleted_at else n.body,
        "version": n.version,
        "created_at": n.created_at.isoformat(),
        "updated_at": n.updated_at.isoformat(),
        "deleted": n.deleted_at is not None,
    }


def parse_if_match(header: str | None):
    if header is None:
        return None
    h = header.strip()
    if h.startswith("W/"):
        h = h[2:]
    h = h.strip('"')
    if not h.isdigit():
        raise ValidationFailure("If-Match must be a quoted version number", "invalid_if_match")
    return int(h)


# ── bookmarks ────────────────────────────────────────────────────────────
def add_bookmark(user, scenario, client_ts=None) -> bool:
    """Set-union add. Returns False when a newer tombstone makes the add stale."""
    from apps.question_bank.models import Bookmark

    from .models import BookmarkTombstone

    now = timezone.now()
    ts = client_ts or now
    ts = min(max(ts, now - timedelta(days=30)), now)
    with transaction.atomic():
        tomb = BookmarkTombstone.objects.select_for_update().filter(user=user, scenario_slug=scenario.slug).first()
        if tomb and tomb.removed_at > ts:
            return False
        if tomb:
            tomb.delete()
        Bookmark.objects.get_or_create(user=user, scenario=scenario)
    return True


def remove_bookmark(user, scenario):
    from apps.question_bank.models import Bookmark

    from .models import BookmarkTombstone

    with transaction.atomic():
        Bookmark.objects.filter(user=user, scenario=scenario).delete()
        BookmarkTombstone.objects.update_or_create(
            user=user, scenario_slug=scenario.slug, defaults={"removed_at": timezone.now()}
        )
