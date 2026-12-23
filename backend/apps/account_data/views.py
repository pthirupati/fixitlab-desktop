"""Durable account-data API (see docs/account-sync-architecture.md section 3).

Every query is filtered by ``request.user``; another user's object is a 404.
"""
from __future__ import annotations

import uuid

from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services as svc
from .models import BookmarkTombstone, LabCompletionEvent, UserNote, UserPreference


def err(message, code, http=400, **extra):
    return Response({"error": message, "code": code, **extra}, status=http)


def _sid(request):
    auth = getattr(request, "auth", None)
    return auth.get("sid") if auth is not None and hasattr(auth, "get") else None


# ── sessions ─────────────────────────────────────────────────────────────
class SessionListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"sessions": svc.list_sessions(request.user, _sid(request))})


class SessionDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, sid):
        if not svc.revoke_session(request.user, sid):
            return err("No such session.", "session_not_found", 404)
        svc.audit(request.user, "session_revoked", request, sid=sid, self_revoke=(sid == _sid(request)))
        return Response(status=status.HTTP_204_NO_CONTENT)


class SessionRevokeOthersView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        n = svc.revoke_other_sessions(request.user, _sid(request))
        svc.audit(request.user, "session_revoked", request, revoked_others=n)
        return Response({"revoked": n})


# ── notes ────────────────────────────────────────────────────────────────
def _note_response(note, http=200):
    r = Response(svc.note_dict(note), status=http)
    r["ETag"] = f'"{note.version}"'
    return r


class NoteListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = UserNote.objects.filter(user=request.user)
        if request.query_params.get("include_deleted") != "1":
            qs = qs.filter(deleted_at__isnull=True)
        slug = request.query_params.get("scenario")
        if slug:
            qs = qs.filter(scenario_slug=slug)
        return Response({"notes": [svc.note_dict(n) for n in qs.order_by("-updated_at")[:2000]]})


def _parse_uuid(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise Http404 from None


class NoteDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, note_id):
        try:
            n = UserNote.objects.get(user=request.user, id=_parse_uuid(note_id))
        except UserNote.DoesNotExist:
            return err("Note not found.", "not_found", 404)
        r = Response(svc.note_dict(n))
        r["ETag"] = f'"{n.version}"'
        return r

    def put(self, request, note_id):
        nid = _parse_uuid(note_id)
        try:
            data = svc.clean_note_input(request.data)
            if_match = svc.parse_if_match(request.META.get("HTTP_IF_MATCH"))
        except svc.ValidationFailure as e:
            return err(e.message, e.code, e.status)
        create_only = request.META.get("HTTP_IF_NONE_MATCH", "").strip() == "*"
        fork = request.query_params.get("on_conflict") == "fork"

        with transaction.atomic():
            note = UserNote.objects.select_for_update().filter(id=nid).first()
            if note is not None and note.user_id != request.user.id:
                # Never reveal that the uuid exists for someone else.
                return err("Note not found.", "not_found", 404)

            if note is None:
                if if_match is not None:
                    return err("Note not found.", "not_found", 404)
                live = UserNote.objects.filter(user=request.user, deleted_at__isnull=True).count()
                if live >= svc.MAX_LIVE_NOTES:
                    return err("Note limit reached.", "note_limit_reached", 409)
                try:
                    with transaction.atomic():
                        note = UserNote.objects.create(
                            id=nid, user=request.user, title=data["title"], body=data["body"],
                            scenario_slug=data["scenario_slug"], last_mutation_id=data["mutation_id"],
                        )
                except IntegrityError:
                    return err("Note not found.", "not_found", 404)
                return _note_response(note, 201)

            if create_only:
                return err("Note already exists.", "version_conflict", 409, server=svc.note_dict(note))
            if data["mutation_id"] and note.last_mutation_id == data["mutation_id"]:
                return _note_response(note, 200)  # retried request, already applied
            if if_match is None:
                return err("If-Match header required.", "precondition_required", 428)
            if if_match != note.version:
                if fork:
                    copy = UserNote.objects.create(
                        user=request.user, title=(data["title"] + " (conflict copy)")[:200],
                        body=data["body"], scenario_slug=data["scenario_slug"],
                        last_mutation_id=data["mutation_id"],
                    )
                    r = Response({"forked_from": str(note.id), "note": svc.note_dict(copy)}, status=201)
                    r["ETag"] = f'"{copy.version}"'
                    return r
                return err("Note changed on the server.", "version_conflict", 409, server=svc.note_dict(note))
            note.title, note.body, note.scenario_slug = data["title"], data["body"], data["scenario_slug"]
            note.deleted_at = None
            note.version += 1
            note.last_mutation_id = data["mutation_id"]
            note.save()
            return _note_response(note, 200)

    def delete(self, request, note_id):
        try:
            if_match = svc.parse_if_match(request.META.get("HTTP_IF_MATCH"))
        except svc.ValidationFailure as e:
            return err(e.message, e.code, e.status)
        with transaction.atomic():
            note = UserNote.objects.select_for_update().filter(user=request.user, id=_parse_uuid(note_id)).first()
            if note is None:
                return err("Note not found.", "not_found", 404)
            if note.deleted_at:
                return Response(status=204)
            if if_match is None:
                return err("If-Match header required.", "precondition_required", 428)
            if if_match != note.version:
                return err("Note changed on the server.", "version_conflict", 409, server=svc.note_dict(note))
            note.deleted_at = timezone.now()
            note.version += 1
            note.save()
        return Response(status=204)


# ── bookmarks ────────────────────────────────────────────────────────────
class BookmarkListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.question_bank.models import Bookmark

        marks = Bookmark.objects.filter(user=request.user).select_related("scenario")
        tombs = BookmarkTombstone.objects.filter(user=request.user)
        return Response({
            "bookmarks": [{"scenario_slug": b.scenario.slug, "added_at": b.created_at.isoformat()} for b in marks],
            "tombstones": [{"scenario_slug": t.scenario_slug, "removed_at": t.removed_at.isoformat()} for t in tombs],
        })


class BookmarkDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def _scenario(self, slug):
        from apps.question_bank.models import Scenario

        s = Scenario.objects.filter(Scenario.browsable_q(), slug=slug).first()
        return s

    def put(self, request, slug):
        s = self._scenario(slug)
        if s is None:
            return err("Scenario not found.", "not_found", 404)
        ts = None
        raw = request.data.get("client_ts") if hasattr(request.data, "get") else None
        if raw:
            ts = parse_datetime(str(raw))
            if ts is None:
                return err("client_ts must be ISO-8601.", "validation_error")
            if timezone.is_naive(ts):
                ts = timezone.make_aware(ts, timezone.utc)
        if svc.add_bookmark(request.user, s, ts):
            return Response({"bookmarked": True})
        return Response({"bookmarked": False, "stale": True})

    def delete(self, request, slug):
        s = self._scenario(slug)
        if s is None:
            return err("Scenario not found.", "not_found", 404)
        svc.remove_bookmark(request.user, s)
        return Response({"bookmarked": False})


# ── preferences ──────────────────────────────────────────────────────────
import json  # noqa: E402
import re  # noqa: E402

_KEY_RE = re.compile(r"^[a-z0-9_.-]{1,64}$")


def _pref_dict(qs):
    return {p.key: {"value": p.value, "version": p.version, "updated_at": p.updated_at.isoformat()} for p in qs}


class PreferencesView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"preferences": _pref_dict(UserPreference.objects.filter(user=request.user))})

    def put(self, request):
        prefs = request.data.get("preferences") if hasattr(request.data, "get") else None
        if not isinstance(prefs, dict) or not prefs:
            return err("preferences object required.", "validation_error")
        if len(prefs) > 50:
            return err("At most 50 keys per request.", "validation_error")
        for key, item in prefs.items():
            if not isinstance(key, str) or not _KEY_RE.match(key) or not isinstance(item, dict) or "value" not in item:
                return err(f"Invalid preference entry {key!r}.", "validation_error")
            if len(json.dumps(item["value"]).encode()) > svc.MAX_PREF_VALUE_BYTES:
                return err(f"Value for {key!r} too large.", "payload_too_large", 413)
            bv = item.get("base_version")
            if bv is not None and (not isinstance(bv, int) or isinstance(bv, bool) or bv < 0):
                return err("base_version must be a non-negative integer.", "validation_error")
        applied, superseded = {}, []
        with transaction.atomic():
            existing = {p.key: p for p in UserPreference.objects.select_for_update().filter(user=request.user)}
            new_keys = [k for k in prefs if k not in existing]
            if len(existing) + len(new_keys) > svc.MAX_PREF_KEYS:
                return err("Preference key limit reached.", "validation_error")
            for key, item in prefs.items():
                row = existing.get(key)
                if row is None:
                    row = UserPreference.objects.create(user=request.user, key=key, value=item["value"])
                else:
                    bv = item.get("base_version")
                    if bv is not None and bv != row.version:
                        superseded.append(key)
                    row.value = item["value"]
                    row.version += 1
                    row.save()
                applied[key] = row.version
        return Response({"applied": applied, "superseded": superseded})


class PreferenceDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, key):
        UserPreference.objects.filter(user=request.user, key=key).delete()
        return Response(status=204)


# ── history / summary / entitlements / security log ──────────────────────
class CompletionListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        svc.reconcile_completions(request.user)
        try:
            after = int(request.query_params.get("after", 0))
            limit = max(1, min(int(request.query_params.get("limit", 100)), 500))
        except ValueError:
            return err("after/limit must be integers.", "validation_error")
        rows = list(LabCompletionEvent.objects.filter(user=request.user, id__gt=after).order_by("id")[: limit + 1])
        more = len(rows) > limit
        rows = rows[:limit]
        return Response({
            "events": [
                {
                    "id": e.id, "session_id": str(e.session_id), "scenario_slug": e.scenario_slug,
                    "score": e.score, "hints_used": e.hints_used, "completed_at": e.completed_at.isoformat(),
                }
                for e in rows
            ],
            "next_after": rows[-1].id if more and rows else None,
        })


class SummaryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        svc.reconcile_completions(request.user)
        return Response(svc.summary(request.user))


class EntitlementsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        r = Response(svc.entitlements(request.user))
        r["Cache-Control"] = "no-store"
        return r


class SecurityLogView(APIView):
    permission_classes = [IsAuthenticated]
    ACTIONS = ("session_revoked", "account_export", "password_changed", "entitlement_changed", "refund_applied")

    def get(self, request):
        from apps.audit.models import AuditLog

        rows = AuditLog.objects.filter(user=request.user, action__in=self.ACTIONS).order_by("-created_at")[:100]
        return Response({"events": [
            {"action": a.action, "at": a.created_at.isoformat(), "metadata": a.metadata} for a in rows
        ]})
