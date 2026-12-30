"""Lab history, interview transcripts and certificates in the backup file.

Restore only ever adds: a record that is already here (same id) is never changed.
"""
from __future__ import annotations

import json
import math
import uuid
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.account_data.models import LabCompletionEvent
from apps.billing.models import UserCertificate
from apps.certifications.models import (
    CertEarnedCertificate, CertificationTrack, ExamAttempt, OpenBadgeCredential,
)
from apps.interviews.models import (
    AsyncVideoResponse, InterviewCampaign, InterviewCertificate, InterviewMessage, InterviewReport, InterviewRound,
)
from apps.labs.models import CommandHistory, LabSession, Postmortem, SessionRecording
from apps.question_bank.models import Technology

# Terminal output and recordings can grow without bound; past this the oldest sessions
# are exported without them, so the file stays small enough to restore.
TERMINAL_BUDGET = 40 * 1024 * 1024
_MAX_INT = 1_000_000_000
_MISSING = object()

SESSION = ("status", "provider", "duration_limit", "started_at", "expires_at", "ended_at", "score", "hints_used",
           "validation_passed", "completion_finalized", "jira_issue_key", "metadata")
COMMAND = ("command", "output", "exit_code", "timestamp")
RECORDING = ("events", "total_duration", "created_at")
POSTMORTEM = ("title", "data", "markdown", "created_at")
COMPLETION = ("scenario_slug", "score", "hints_used", "completed_at")
CAMPAIGN = ("title", "round_count", "status", "profile_snapshot", "experience_level", "current_round_number",
            "overall_score", "is_sample", "mode", "is_archived", "created_at", "completed_at")
ROUND = ("round_number", "round_type", "title", "duration_minutes", "extension_minutes", "max_extension_minutes",
         "status", "scheduled_at", "schedule_deadline", "started_at", "ended_at", "ends_at", "paused_at",
         "pass_threshold", "overall_score", "persona_name", "persona_voice_id", "questions_asked",
         "strong_answers_streak", "difficulty_level", "av_compliant", "consent_granted_at",
         "consent_policy_version", "mode", "language", "metadata", "practical_lab_session_id",
         "last_practical_submission", "created_at")
MESSAGE = ("role", "content", "message_type", "score", "metadata", "created_at")
REPORT = ("passed", "technical_score", "communication_score", "problem_solving_score", "practical_score",
          "presence_score", "resume_alignment_score", "overall_score", "strengths", "improvements",
          "dressing_notes", "summary", "study_plan", "question_breakdown", "recommendation",
          "competency_ratings", "confidence_analysis", "generated_at")
ASYNC_ANSWER = ("question_index", "prompt_text", "transcript", "duration_seconds", "score", "analysis", "created_at")
INTERVIEW_CERT = ("certificate_id", "holder_name", "technology_name", "level", "rounds_cleared", "overall_score",
                  "issued_at", "expires_at", "linkedin_share_text")
ATTEMPT = ("status", "started_at", "expires_at", "submitted_at", "score", "results")
EXAM_CERT = ("certificate_id", "holder_name", "score", "issued_at", "expires_at", "revoked", "revoked_at",
             "revoked_reason")
BADGE = ("credential_uuid", "recipient_hash", "achievement_name", "achievement_description", "credential",
         "public_key_b64", "proof_value", "issued_on", "created_at")
TECH_CERT = ("certificate_id", "issued_at", "expires_at", "created_at")


class BackupError(ValueError):
    pass


def _rows(data: dict, key: str) -> list:
    rows = data.get(key, [])
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise BackupError(f"The backup file is damaged ({key}).")
    return rows


def _dump(obj, names) -> dict:
    out = {}
    for name in names:
        value = getattr(obj, name)
        if hasattr(value, "isoformat"):
            value = value.isoformat()
        elif isinstance(value, (uuid.UUID, Decimal)):
            value = str(value)
        out[name] = value
    return out


def _uuid(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _coerce(field, value):
    """`value` from the file as something `field` can hold, or _MISSING."""
    kind = field.get_internal_type()
    if value is None:
        return _MISSING
    if kind == "BooleanField":
        return value if isinstance(value, bool) else _MISSING
    if kind == "DateTimeField":
        try:
            out = parse_datetime(value) if isinstance(value, str) else None
        except ValueError:
            out = None
        if out is None:
            return _MISSING
        return timezone.make_aware(out) if timezone.is_naive(out) else out
    if kind == "DecimalField":
        try:
            out = Decimal(str(value))
        except InvalidOperation:
            return _MISSING
        return out if out.is_finite() and 0 <= out < 10 ** (field.max_digits - field.decimal_places) else _MISSING
    if kind == "UUIDField":
        return _uuid(value) or _MISSING
    if kind == "JSONField":
        return value if isinstance(value, type(field.get_default())) else _MISSING
    if kind == "FloatField" or kind.endswith("IntegerField"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return _MISSING
        if kind == "FloatField":
            return float(value)
        low = -_MAX_INT if kind == "IntegerField" else 0
        return min(max(int(value), low), 32767 if "Small" in kind else _MAX_INT)
    if not isinstance(value, str) or (field.choices and value not in dict(field.choices)):
        return _MISSING
    return value[:field.max_length] if field.max_length else value


def _values(model, row: dict, names) -> dict:
    out = {}
    for name in names:
        value = _coerce(model._meta.get_field(name), row.get(name))
        if value is not _MISSING:
            out[name] = value
    return out


def _create(model, values: dict, **links):
    obj = model.objects.create(**values, **links)
    # auto_now_add fields ignore what create() is given.
    stamps = {k: v for k, v in values.items() if getattr(model._meta.get_field(k), "auto_now_add", False)}
    if stamps:
        model.objects.filter(pk=obj.pk).update(**stamps)
    return obj


# ── export ───────────────────────────────────────────────────────────────
def _export_sessions(user) -> list:
    out, used = [], 0
    sessions = LabSession.objects.filter(user=user).select_related("scenario").order_by("-started_at")
    for s in sessions.iterator(chunk_size=200):
        row = {"id": str(s.id), "scenario_slug": s.scenario.slug, **_dump(s, SESSION),
               "commands": [], "recording": None,
               "postmortems": [{"id": str(p.id), **_dump(p, POSTMORTEM)} for p in s.postmortems.all()]}
        if used < TERMINAL_BUDGET:
            row["commands"] = [_dump(c, COMMAND) for c in s.command_history.all()]
            recording = SessionRecording.objects.filter(session=s).first()
            if recording:
                row["recording"] = _dump(recording, RECORDING)
            used += len(json.dumps([row["commands"], row["recording"]]))
        out.append(row)
    return out


def _export_round(r) -> dict:
    report = InterviewReport.objects.filter(round=r).first()
    return {
        "id": str(r.id), **_dump(r, ROUND),
        "messages": [{"id": str(m.id), **_dump(m, MESSAGE)} for m in r.messages.all()],
        "report": _dump(report, REPORT) if report else None,
        "async_answers": [{"id": str(a.id), **_dump(a, ASYNC_ANSWER)} for a in r.async_responses.all()],
    }


def _export_interviews(user) -> list:
    out = []
    campaigns = InterviewCampaign.objects.filter(user=user).select_related("primary_technology")
    for c in campaigns:
        certificate = InterviewCertificate.objects.filter(campaign=c).first()
        if c.is_archived and not certificate:
            continue  # the learner removed it from their history
        out.append({
            "id": str(c.id), **_dump(c, CAMPAIGN),
            "technology": c.primary_technology.slug if c.primary_technology else None,
            "rounds": [_export_round(r) for r in c.rounds.all()],
            "certificate": _dump(certificate, INTERVIEW_CERT) if certificate else None,
        })
    return out


def _export_exam_certificate(c) -> dict:
    badge = OpenBadgeCredential.objects.filter(certificate=c).first()
    return {"track": c.track.slug, "attempt": str(c.attempt_id) if c.attempt_id else None,
            **_dump(c, EXAM_CERT), "open_badge": _dump(badge, BADGE) if badge else None}


def export_history(user) -> dict:
    return {
        "lab_sessions": _export_sessions(user),
        "lab_completions": [{"session_id": str(e.session_id), **_dump(e, COMPLETION)}
                            for e in LabCompletionEvent.objects.filter(user=user)],
        "interviews": _export_interviews(user),
        "exam_attempts": [{"id": str(a.id), "track": a.track.slug, **_dump(a, ATTEMPT)}
                          for a in ExamAttempt.objects.filter(user=user).select_related("track")],
        "exam_certificates": [_export_exam_certificate(c)
                              for c in CertEarnedCertificate.objects.filter(user=user).select_related("track")],
        "technology_certificates": [
            {"technology": c.technology.slug, **_dump(c, TECH_CERT)}
            for c in UserCertificate.objects.filter(user=user).select_related("technology")
        ],
    }


# ── restore ──────────────────────────────────────────────────────────────
def _restore_completions(user, data) -> int:
    skipped = 0
    for row in _rows(data, "lab_completions"):
        session_id = _uuid(row.get("session_id"))
        values = _values(LabCompletionEvent, row, COMPLETION)
        if not session_id or "completed_at" not in values or not values.get("scenario_slug"):
            skipped += 1
        elif not LabCompletionEvent.objects.filter(session_id=session_id).exists():
            _create(LabCompletionEvent, values, session_id=session_id, user=user)
    return skipped


def _restore_sessions(user, data, scenarios) -> tuple[int, int]:
    added = skipped = 0
    for row in _rows(data, "lab_sessions"):
        session_id = _uuid(row.get("id"))
        scenario = scenarios.get(str(row.get("scenario_slug")))
        if not session_id or scenario is None:
            skipped += 1
            continue
        session = LabSession.objects.filter(id=session_id).first()
        if session is None:
            values = _values(LabSession, row, SESSION)
            # Nothing is running behind a restored session.
            if values.get("status", "PROVISIONING") in ("PROVISIONING", "RUNNING"):
                values["status"] = "TERMINATED"
            session = _create(LabSession, values, id=session_id, user=user, scenario=scenario)
            added += 1
        elif session.user_id != user.id:
            skipped += 1
            continue

        have = {(c.timestamp, c.command) for c in session.command_history.all()}
        for item in _rows(row, "commands"):
            values = _values(CommandHistory, item, COMMAND)
            if values.get("command") and (values.get("timestamp"), values["command"]) not in have:
                _create(CommandHistory, values, session=session)
        if isinstance(row.get("recording"), dict) and not SessionRecording.objects.filter(session=session).exists():
            _create(SessionRecording, _values(SessionRecording, row["recording"], RECORDING), session=session)
        for item in _rows(row, "postmortems"):
            pk = _uuid(item.get("id"))
            if pk and not Postmortem.objects.filter(id=pk).exists():
                # Restored postmortems start unshared.
                _create(Postmortem, _values(Postmortem, item, POSTMORTEM), id=pk, lab_session=session,
                        is_public=False)
    return added, skipped


def _restore_round(campaign, row) -> int:
    pk = _uuid(row.get("id"))
    values = _values(InterviewRound, row, ROUND)
    if not pk or "round_number" not in values or "round_type" not in values:
        return 1
    round_ = InterviewRound.objects.filter(id=pk).first()
    if round_ is None:
        if InterviewRound.objects.filter(campaign=campaign, round_number=values["round_number"]).exists():
            return 1
        round_ = _create(InterviewRound, values, id=pk, campaign=campaign)
    elif round_.campaign_id != campaign.id:
        return 1

    skipped = 0
    for item in _rows(row, "messages"):
        mid = _uuid(item.get("id"))
        message = _values(InterviewMessage, item, MESSAGE)
        if not mid or "role" not in message or "content" not in message:
            skipped += 1
        elif not InterviewMessage.objects.filter(id=mid).exists():
            _create(InterviewMessage, message, id=mid, round=round_)
    if isinstance(row.get("report"), dict) and not InterviewReport.objects.filter(round=round_).exists():
        _create(InterviewReport, _values(InterviewReport, row["report"], REPORT), round=round_)
    for item in _rows(row, "async_answers"):
        aid = _uuid(item.get("id"))
        answer = _values(AsyncVideoResponse, item, ASYNC_ANSWER)
        if not aid:
            skipped += 1
        elif not (AsyncVideoResponse.objects.filter(id=aid).exists() or AsyncVideoResponse.objects.filter(
                round=round_, question_index=answer.get("question_index", 0)).exists()):
            _create(AsyncVideoResponse, answer, id=aid, round=round_)
    return skipped


def _restore_interviews(user, data, technologies) -> tuple[int, int, int]:
    added = certificates = skipped = 0
    for row in _rows(data, "interviews"):
        pk = _uuid(row.get("id"))
        if not pk:
            skipped += 1
            continue
        campaign = InterviewCampaign.objects.filter(id=pk).first()
        if campaign is None:
            campaign = _create(InterviewCampaign, _values(InterviewCampaign, row, CAMPAIGN), id=pk, user=user,
                               primary_technology=technologies.get(str(row.get("technology"))))
            added += 1
        elif campaign.user_id != user.id:
            skipped += 1
            continue
        for item in _rows(row, "rounds"):
            skipped += _restore_round(campaign, item)
        saved = row.get("certificate")
        if isinstance(saved, dict):
            values = _values(InterviewCertificate, saved, INTERVIEW_CERT)
            if not values.get("certificate_id") or "expires_at" not in values:
                skipped += 1
            elif not (InterviewCertificate.objects.filter(campaign=campaign).exists()
                      or InterviewCertificate.objects.filter(certificate_id=values["certificate_id"]).exists()):
                _create(InterviewCertificate, values, campaign=campaign, user=user)
                certificates += 1
    return added, certificates, skipped


def _restore_exams(user, data, technologies) -> tuple[int, int]:
    added = skipped = 0
    tracks = {t.slug: t for t in CertificationTrack.objects.all()}

    for row in _rows(data, "exam_attempts"):
        pk, track = _uuid(row.get("id")), tracks.get(str(row.get("track")))
        values = _values(ExamAttempt, row, ATTEMPT)
        if not pk or track is None or "expires_at" not in values:
            skipped += 1
        elif not ExamAttempt.objects.filter(id=pk).exists():
            _create(ExamAttempt, values, id=pk, user=user, track=track)

    for row in _rows(data, "exam_certificates"):
        track = tracks.get(str(row.get("track")))
        values = _values(CertEarnedCertificate, row, EXAM_CERT)
        if track is None or not values.get("certificate_id") or "expires_at" not in values:
            skipped += 1
            continue
        if (CertEarnedCertificate.objects.filter(user=user, track=track).exists()
                or CertEarnedCertificate.objects.filter(certificate_id=values["certificate_id"]).exists()):
            continue
        attempt = _uuid(row.get("attempt"))
        certificate = _create(
            CertEarnedCertificate, values, user=user, track=track,
            attempt=ExamAttempt.objects.filter(id=attempt, user=user).first() if attempt else None,
        )
        added += 1
        if isinstance(row.get("open_badge"), dict):
            badge = _values(OpenBadgeCredential, row["open_badge"], BADGE)
            if badge.get("credential_uuid") and not OpenBadgeCredential.objects.filter(
                    credential_uuid=badge["credential_uuid"]).exists():
                _create(OpenBadgeCredential, badge, certificate=certificate)

    for row in _rows(data, "technology_certificates"):
        technology = technologies.get(str(row.get("technology")))
        values = _values(UserCertificate, row, TECH_CERT)
        if (technology is None or not values.get("certificate_id")
                or not {"issued_at", "expires_at"} <= values.keys()):
            skipped += 1
        elif not (UserCertificate.objects.filter(user=user, technology=technology).exists()
                  or UserCertificate.objects.filter(certificate_id=values["certificate_id"]).exists()):
            _create(UserCertificate, values, user=user, technology=technology)
            added += 1
    return added, skipped


def restore_history(user, data: dict, scenarios: dict) -> dict:
    """Add the history in `data`. The caller holds the transaction."""
    technologies = {t.slug: t for t in Technology.objects.all()}
    # Before the sessions: saving a solved session records a completion of its own.
    skipped = _restore_completions(user, data)
    sessions, missed = _restore_sessions(user, data, scenarios)
    interviews, interview_certs, missed_interviews = _restore_interviews(user, data, technologies)
    exam_certs, missed_exams = _restore_exams(user, data, technologies)
    return {
        "lab_sessions": sessions,
        "interviews": interviews,
        "certificates": interview_certs + exam_certs,
        "skipped": skipped + missed + missed_interviews + missed_exams,
    }
