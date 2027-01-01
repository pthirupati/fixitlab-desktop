"""Interview Studio REST API."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.interviews.models import (
    CandidateProfile,
    InterviewCampaign,
    InterviewCertificate,
    InterviewPlanTier,
    InterviewRound,
)
from apps.interviews.serializers import (
    CandidateProfileSerializer,
    InterviewCampaignDetailSerializer,
    InterviewCampaignListSerializer,
    InterviewCertificateSerializer,
    InterviewMessageSerializer,
    InterviewPlanTierSerializer,
    InterviewReportSerializer,
    InterviewRoundSerializer,
    safe_message_data,
    safe_report_data,
    safe_round_data,
    sanitize_client_metadata,
)
from apps.interviews.services.campaign_builder import create_campaign_rounds
from apps.interviews.services.entitlements import (
    consume_interview_credit,
    ensure_interview_defaults,
    entitlement_fallback_payload,
    get_entitlement_payload,
    user_has_interview_access,
)
from apps.interviews.services import engine
from apps.interviews.services.resume_parser import (
    build_profile_from_inputs,
    extract_text_from_upload,
    parse_resume_text,
    score_resume,
)
from common.throttles import InterviewRateThrottle, StrictAnonRateThrottle


def _profile_has_resume(profile) -> bool:
    return bool(
        profile.resume_file
        or (profile.resume_text or "").strip()
        or (profile.resume_parsed or {}).get("has_resume")
    )


def _profile_resume_score(profile, *, target_technology="", target_role="", experience_level=""):
    """Score a candidate profile's resume against its (or override) targets."""
    if not _profile_has_resume(profile):
        return {
            "has_resume": False,
            "overall_score": None,
            "subscores": {},
            "matched_keywords": [],
            "missing_keywords": [],
            "tips": [
                "Upload a resume (PDF or DOCX) to see your resume score and get tailored improvement tips.",
            ],
            "message": "No resume uploaded",
            "vocabulary": "",
        }
    tech_name = target_technology
    if not tech_name and getattr(profile, "primary_technology_id", None):
        tech_name = getattr(profile.primary_technology, "name", "") or ""
    return score_resume(
        profile.resume_parsed or {},
        resume_text=profile.resume_text or "",
        target_technology=tech_name,
        target_role=target_role or profile.target_role or "",
        experience_level=experience_level or profile.experience_level or "mid",
        years_experience=profile.years_experience or 0,
    )


class InterviewPlansView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request):
        try:
            ensure_interview_defaults()
            tiers = InterviewPlanTier.objects.filter(is_active=True).exclude(code="admin-demo")
            return Response({"plans": InterviewPlanTierSerializer(tiers, many=True).data})
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception("Failed to list interview plans")
            return Response({"plans": []})


class InterviewEntitlementView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # The Interview hub loads this on mount (in a Promise.all with the
        # campaign list). A raw 500 here rejects the whole group and surfaces
        # "Could not load interviews", so degrade gracefully to a safe default.
        try:
            return Response(get_entitlement_payload(request.user))
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).exception(
                "Failed to build interview entitlement for user %s", request.user.pk
            )
            return Response(entitlement_fallback_payload())


class CandidateProfileView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        try:
            profile, _ = CandidateProfile.objects.get_or_create(user=request.user)
        except Exception:
            profile = CandidateProfile(user=request.user)
        return Response(CandidateProfileSerializer(profile).data)

    def put(self, request):
        import json

        if not isinstance(request.data, Mapping):
            return Response({"error": "Send the profile as an object."}, status=status.HTTP_400_BAD_REQUEST)
        profile, _ = CandidateProfile.objects.get_or_create(user=request.user)
        # A plain dict, never the QueryDict of a multipart upload: given one, DRF reads every JSON field as
        # JSON text, and the lists coerced below would be refused with "Value must be valid JSON."
        data = {key: request.data.get(key) for key in request.data if key not in request.FILES}
        if hasattr(request.data, "getlist"):
            for key in ("secondary_technologies", "target_companies"):
                if len(request.data.getlist(key)) > 1:  # one form field per item
                    data[key] = request.data.getlist(key)
        if data.get("primary_technology") in ("", "null", "undefined"):
            data["primary_technology"] = None
        elif data.get("primary_technology") is not None:
            try:
                data["primary_technology"] = int(data["primary_technology"])
            except (TypeError, ValueError):
                data["primary_technology"] = None
        # A field the request did not send stays as stored.
        for empty_field in ("current_package_lpa", "notice_period_days", "years_experience"):
            if empty_field in data and data[empty_field] in ("", "null", "undefined", None):
                data[empty_field] = None
        if data.get("current_package_lpa") is not None:
            try:
                data["current_package_lpa"] = str(data["current_package_lpa"]).strip() or None
            except (TypeError, ValueError):
                data["current_package_lpa"] = None
        if data.get("notice_period_days") is not None:
            try:
                data["notice_period_days"] = int(data["notice_period_days"])
            except (TypeError, ValueError):
                data["notice_period_days"] = None
        if data.get("years_experience") is not None:
            try:
                data["years_experience"] = int(data["years_experience"])
            except (TypeError, ValueError):
                data["years_experience"] = 0

        def _coerce_json_field(raw, *, expect_list: bool):
            default = [] if expect_list else {}
            if raw is None or raw == "":
                return default
            if expect_list and isinstance(raw, list):
                return raw
            if not expect_list and isinstance(raw, dict):
                return raw
            if isinstance(raw, str):
                raw = raw.strip()
                if not raw:
                    return default
                try:
                    parsed = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    if expect_list and "," in raw:
                        return [p.strip() for p in raw.split(",") if p.strip()]
                    return default
                if expect_list:
                    if isinstance(parsed, list):
                        return parsed
                    if isinstance(parsed, str) and parsed.strip():
                        return [parsed.strip()]
                    return default
                if isinstance(parsed, dict):
                    return parsed
                return default
            if expect_list:
                return [str(raw).strip()] if str(raw).strip() else default
            return default

        for json_field, expect_list in (
            ("secondary_technologies", True),
            ("target_companies", True),
            ("resume_parsed", False),
        ):
            if json_field in data:
                data[json_field] = _coerce_json_field(data.get(json_field), expect_list=expect_list)
        resume = request.FILES.get("resume")
        if resume:
            ALLOWED_TYPES = ('application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'text/plain')
            if resume.content_type not in ALLOWED_TYPES:
                return Response({'error': 'Only PDF, DOCX, or TXT files are accepted for resume'}, status=400)
            if resume.size > 10 * 1024 * 1024:
                return Response({'error': 'Resume file must be under 10 MB'}, status=400)
        if resume:
            from common.media_utils import force_safe_extension
            force_safe_extension(resume, {'.pdf', '.docx', '.txt'}, '.txt')
            profile.resume_file = resume
            text = extract_text_from_upload(resume)
            profile.resume_text = text
            profile.resume_parsed = parse_resume_text(text)
        ser = CandidateProfileSerializer(profile, data=data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        if profile.resume_file and not profile.resume_parsed:
            profile.resume_parsed = parse_resume_text(profile.resume_text)
            profile.save(update_fields=["resume_parsed"])
        elif not profile.resume_file and not (profile.resume_parsed or {}).get("has_resume"):
            tech_name = ""
            if profile.primary_technology_id:
                tech_name = getattr(profile.primary_technology, "name", "") or ""
            profile.resume_parsed = build_profile_from_inputs(
                target_role=profile.target_role,
                experience_level=profile.experience_level,
                years_experience=profile.years_experience,
                current_company=profile.current_company,
                secondary_technologies=profile.secondary_technologies or [],
                primary_technology_name=tech_name,
            )
            profile.save(update_fields=["resume_parsed"])
        payload = CandidateProfileSerializer(profile).data
        if _profile_has_resume(profile):
            try:
                payload["resume_score"] = _profile_resume_score(profile)
            except Exception:  # noqa: BLE001
                import logging

                logging.getLogger(__name__).exception("resume scoring failed for user %s", request.user.pk)
        else:
            payload["resume_score"] = {
                "has_resume": False,
                "overall_score": None,
                "message": "No resume uploaded",
            }
        return Response(payload)


class CandidateResumeScoreView(APIView):
    """Resume score + improvement tips (deterministic, local — no paid API).

    GET  — score the saved profile against its own target role/technology.
    POST — score against an override technology/role/level (live setup preview),
           optionally over inline resume_text without persisting it.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        profile, _ = CandidateProfile.objects.get_or_create(user=request.user)
        return Response(_profile_resume_score(profile))

    def post(self, request):
        if not isinstance(request.data, Mapping):
            return Response({"error": "Send the fields as an object."}, status=status.HTTP_400_BAD_REQUEST)
        profile, _ = CandidateProfile.objects.get_or_create(user=request.user)
        inline_text = request.data.get("resume_text")
        if inline_text:
            resume_text = str(inline_text)[:20000]
            parsed = parse_resume_text(resume_text)
        elif not _profile_has_resume(profile):
            return Response({
                "has_resume": False,
                "overall_score": None,
                "message": "No resume uploaded",
                "tips": [
                    "Upload a resume (PDF or DOCX) to see your resume score and get tailored improvement tips.",
                ],
            })
        else:
            parsed = profile.resume_parsed or {}
            resume_text = profile.resume_text or ""
        tech_name = str(request.data.get("target_technology") or "").strip()
        # Allow passing a primary_technology id (as the setup form holds) and
        # resolve it to the technology name for keyword matching.
        tech_id = request.data.get("primary_technology")
        if not tech_name and tech_id not in (None, "", "null", "undefined"):
            try:
                from apps.question_bank.models import Technology

                tech = Technology.objects.filter(pk=int(tech_id)).first()
                tech_name = getattr(tech, "name", "") or ""
            except (TypeError, ValueError):
                tech_name = ""
        try:
            years = int(request.data.get("years_experience") or profile.years_experience or 0)
        except (TypeError, ValueError):
            return Response({"error": "years_experience must be a whole number."}, status=status.HTTP_400_BAD_REQUEST)
        result = score_resume(
            parsed,
            resume_text=resume_text,
            target_technology=tech_name,
            target_role=(request.data.get("target_role") or profile.target_role or ""),
            experience_level=(request.data.get("experience_level") or profile.experience_level or "mid"),
            years_experience=years,
        )
        return Response(result)


class InterviewSampleView(APIView):
    """POST — create or resume the one-time free sample interview."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.interviews.services.sample_interview import get_or_resume_sample_campaign, sample_available_for_user

        try:
            existing = get_or_resume_sample_campaign(request.user)
            ent = get_entitlement_payload(request.user)
            return Response({
                "sample_available": sample_available_for_user(request.user),
                "sample_interview_used": ent.get("sample_interview_used"),
                "sample_duration_minutes": ent.get("sample_duration_minutes", 10),
                "active_sample_campaign_id": str(existing.id) if existing else None,
                "instructions": SAMPLE_INSTRUCTIONS,
            })
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception(
                "Failed to load sample interview info for user %s", request.user.pk
            )
            return Response({
                "sample_available": False,
                "sample_interview_used": False,
                "sample_duration_minutes": 10,
                "active_sample_campaign_id": None,
                "instructions": SAMPLE_INSTRUCTIONS,
            })

    def post(self, request):
        from apps.interviews.services.sample_interview import create_sample_campaign, sample_available_for_user

        try:
            if not sample_available_for_user(request.user):
                ent = get_entitlement_payload(request.user)
                if ent.get("sample_interview_used"):
                    return Response(
                        {"error": "Free sample already used. Start a full interview instead.", "code": "SAMPLE_USED"},
                        status=403,
                    )
                return Response({"error": "Sample not available", "code": "SAMPLE_UNAVAILABLE"}, status=403)

            campaign = create_sample_campaign(request.user)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=400)
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception(
                "Failed to create sample interview for user %s", request.user.pk
            )
            return Response(
                {"error": "Could not start sample interview. Please try again.", "code": "SAMPLE_START_FAILED"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        try:
            payload = InterviewCampaignDetailSerializer(campaign).data
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception(
                "Failed to serialize sample campaign %s", getattr(campaign, "id", None)
            )
            return Response(
                {"error": "Sample started but response could not be loaded. Refresh the hub.", "code": "SERIALIZE_FAILED"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(payload, status=status.HTTP_201_CREATED)


SAMPLE_INSTRUCTIONS = [
    "Find a quiet place with stable internet — treat it like a real video call.",
    "Allow microphone and camera when prompted; both must stay on during the session.",
    "You have about 10 minutes for 3–4 quick technical questions.",
    "Answer by voice (mic button) or type in the answer box — same as a paid interview.",
    "At the end you get mini feedback and scores. Full interviews have 3–5 rounds and a certificate.",
]


class InterviewCampaignListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # The Interview hub loads this on mount; a raw 500 here surfaces as
        # "Could not load interviews". Never let a data edge (bad snapshot,
        # serialization quirk) turn into a 500 — degrade to an empty list.
        try:
            qs = (
                InterviewCampaign.objects.filter(user=request.user, is_archived=False)
                .exclude(title="Admin Demo Interview")
                .select_related("primary_technology")
            )
            data = InterviewCampaignListSerializer(qs, many=True).data
            return Response({"campaigns": data})
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception(
                "Failed to list interview campaigns for user %s", request.user.pk
            )
            return Response({"campaigns": []})

    def post(self, request):
        if not user_has_interview_access(request.user):
            return Response(
                {"error": "Interview subscription required", "code": "SUBSCRIPTION_REQUIRED"},
                status=403,
            )
        profile, _ = CandidateProfile.objects.get_or_create(user=request.user)
        round_count = int(request.data.get("round_count", 3))
        round_count = max(3, min(5, round_count))

        tier = InterviewPlanTier.objects.filter(code="pro", is_active=True).first()
        max_rounds = tier.max_rounds if tier else 5
        if round_count > max_rounds and not request.user.is_staff:
            round_count = max_rounds

        if not consume_interview_credit(request.user):
            return Response({"error": "No interview credits remaining this period"}, status=403)

        snap = CandidateProfileSerializer(profile).data
        title = request.data.get("title") or f"{profile.target_role or 'Mock Interview'} — {profile.experience_level}"

        campaign = InterviewCampaign.objects.create(
            user=request.user,
            title=title,
            round_count=round_count,
            status="scheduled",
            profile_snapshot=snap,
            primary_technology=profile.primary_technology,
            experience_level=profile.experience_level,
            plan_tier=tier,
        )
        create_campaign_rounds(campaign, round_kinds=request.data.get("round_kinds"))
        return Response(
            InterviewCampaignDetailSerializer(campaign).data,
            status=status.HTTP_201_CREATED,
        )


class InterviewCampaignDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, campaign_id):
        campaign = get_object_or_404(
            InterviewCampaign.objects.prefetch_related("rounds__messages", "rounds__report"),
            id=campaign_id,
            user=request.user,
        )
        try:
            return Response(InterviewCampaignDetailSerializer(campaign).data)
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception(
                "Failed to serialize interview campaign %s", campaign_id
            )
            return Response(
                {
                    "id": str(campaign.id),
                    "title": campaign.title or "",
                    "status": campaign.status,
                    "rounds": [safe_round_data(r) for r in campaign.rounds.all()],
                    "error": "partial_campaign_payload",
                },
                status=200,
            )

    def delete(self, request, campaign_id):
        campaign = get_object_or_404(InterviewCampaign, id=campaign_id, user=request.user)
        # Archive finished interviews (remove from history view)
        if campaign.status in ("completed", "failed", "cancelled"):
            campaign.is_archived = True
            campaign.save(update_fields=["is_archived", "updated_at"])
            return Response({"status": "archived", "id": str(campaign.id)})
        # Cancel active/scheduled interviews
        if campaign.status in ("in_progress", "scheduled"):
            return Response({"error": "Cannot delete an ongoing or scheduled interview"}, status=400)
        # Draft campaigns: archive without sending a cancellation email
        if campaign.status == "draft":
            campaign.is_archived = True
            campaign.save(update_fields=["is_archived", "updated_at"])
            return Response({"status": "archived", "id": str(campaign.id)})
        campaign.status = "cancelled"
        campaign.save(update_fields=["status", "updated_at"])
        campaign.rounds.exclude(status__in=("passed", "completed")).update(status="abandoned")
        try:
            from apps.notifications.tasks import send_notification_email
            send_notification_email.delay(
                subject=f"Interview cancelled — {campaign.title}",
                to_email=request.user.email,
                template="emails/interview_cancelled.html",
                context={"campaign_title": campaign.title, "frontend_url": settings.FRONTEND_URL},
            )
        except Exception:
            pass
        return Response({"status": "cancelled", "id": str(campaign.id)})


class InterviewHistoryDeleteView(APIView):
    """WS8 — History delete: DELETE /api/interviews/<interview_id>/.

    Deletes a COMPLETED/past interview owned by the requesting user. Returns
    HTTP 409 with {"error": ...} when the interview is ongoing/in_progress or
    scheduled (those cannot be deleted). Scoped to ``user=request.user`` so a
    caller can never touch another user's interview (no IDOR). The existing
    list/detail endpoints (and the campaigns/<id>/ archive endpoint) are left
    intact — this is the contract-named history-delete surface.
    """

    permission_classes = [IsAuthenticated]

    # Statuses that block deletion (live or upcoming work).
    BLOCKING_STATUSES = ("in_progress", "scheduled")

    def delete(self, request, interview_id):
        # Ownership filter on the queryset itself prevents IDOR: a campaign owned
        # by another user simply isn't found (404), never deleted.
        campaign = get_object_or_404(
            InterviewCampaign, id=interview_id, user=request.user
        )
        if campaign.status in self.BLOCKING_STATUSES:
            return Response(
                {
                    "error": (
                        "Cannot delete an ongoing or scheduled interview. "
                        "End or cancel it first."
                    ),
                    "status": campaign.status,
                },
                status=status.HTTP_409_CONFLICT,
            )
        deleted_id = str(campaign.id)
        campaign.delete()
        return Response({"deleted": True, "id": deleted_id}, status=status.HTTP_200_OK)


class InterviewRoundScheduleView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        if round_obj.status not in ("schedulable", "scheduled", "ready"):
            return Response({"error": f"Round cannot be scheduled (status={round_obj.status})"}, status=400)

        scheduled_at = request.data.get("scheduled_at")
        if scheduled_at:
            from django.utils.dateparse import parse_datetime

            dt = parse_datetime(scheduled_at)
            if dt and dt < timezone.now():
                return Response({'error': 'Scheduled time must be in the future'}, status=400)
            if dt:
                round_obj.scheduled_at = dt
        else:
            round_obj.scheduled_at = timezone.now() + timedelta(hours=1)

        from apps.billing.subscription_utils import is_desktop_mode

        # One learner, one computer: there is nobody to hold a slot for.
        if (not is_desktop_mode() and round_obj.schedule_deadline
                and round_obj.scheduled_at > round_obj.schedule_deadline):
            return Response({"error": "Schedule within 48 hours of previous round pass"}, status=400)

        round_obj.status = "scheduled"
        round_obj.save(update_fields=["scheduled_at", "status"])

        try:
            from apps.interviews.services.notify import notify_round_scheduled
            notify_round_scheduled(round_obj)
        except Exception:
            pass

        try:
            from apps.notifications.tasks import send_notification_email

            send_notification_email.delay(
                subject=f"FixitLab interview scheduled — {round_obj.title}",
                to_email=request.user.email,
                template="emails/interview_invite.html",
                context={
                    "round_title": round_obj.title,
                    "persona": round_obj.persona_name,
                    "scheduled_at": round_obj.scheduled_at.strftime("%B %d, %Y %H:%M UTC"),
                    "join_url": f"{settings.FRONTEND_URL}/interviews/room/{round_obj.id}",
                    "duration": round_obj.duration_minutes,
                },
            )
            round_obj.invite_email_sent = True
            round_obj.save(update_fields=["invite_email_sent"])
        except Exception:
            pass

        return Response(InterviewRoundSerializer(round_obj).data)


# Bump when the camera/mic/transcript consent text in InterviewRoom.jsx changes, so
# a stored consent still identifies the exact wording it was given against.
CONSENT_POLICY_VERSION = "2026-08-07"


class InterviewRoundStartView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [InterviewRateThrottle]

    def post(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )

        if not (request.user.is_staff or request.user.is_superuser):
            # Platform maintenance check
            try:
                from apps.adminpanel.platform_config import is_maintenance_active
                if is_maintenance_active():
                    from apps.adminpanel.models import PlatformSettings
                    row = PlatformSettings.objects.filter(pk=1).first()
                    msg = (row.maintenance_message if row else None) or "FixitLab is currently under maintenance. Interviews are temporarily unavailable."
                    return Response({"error": "maintenance", "message": msg}, status=503)
            except Exception:
                pass
            # Interview-specific maintenance check
            try:
                from apps.interviews.models import InterviewPlatformSettings
                isettings = InterviewPlatformSettings.objects.filter(pk=1).first()
                if isettings and isettings.maintenance_enabled:
                    msg = isettings.maintenance_message or "Interview Studio is currently under maintenance."
                    return Response({"error": "interview_maintenance", "message": msg}, status=503)
            except Exception:
                pass

        if round_obj.status not in ("scheduled", "ready", "schedulable", "in_progress"):
            return Response({"error": "Round not ready to start"}, status=400)

        # Entitlement is re-checked here, not only at campaign creation (hardening
        # pass 2). The credit was consumed at creation, so a campaign made while
        # entitled stays startable for INTERVIEW_START_GRACE_DAYS and a round
        # already in progress can always be resumed; otherwise current access is
        # required. The platform kill switch blocks non-staff entirely.
        if not (request.user.is_staff or request.user.is_superuser):
            from django.conf import settings as _dj
            from datetime import timedelta as _td

            from apps.interviews.services.interview_settings import get_platform_settings

            denied = not get_platform_settings().enabled
            if not denied and not user_has_interview_access(request.user):
                grace = _td(days=int(getattr(_dj, "INTERVIEW_START_GRACE_DAYS", 7)))
                within_grace = round_obj.campaign.created_at >= timezone.now() - grace
                denied = not (round_obj.status == "in_progress" or within_grace)
            if denied:
                return Response(
                    {"error": "Interview subscription required", "code": "SUBSCRIPTION_REQUIRED"},
                    status=403,
                )

        # DPDP §6(4) — honour profile-level withdrawal of interview processing.
        try:
            profile = getattr(request.user, "profile", None)
            if profile is not None and not profile.interview_processing_consent:
                return Response(
                    {
                        "error": "interview_processing_withdrawn",
                        "message": (
                            "You withdrew consent to process interview data. "
                            "Re-enable it under Profile → Privacy, or delete existing "
                            "interview history from Interview Studio."
                        ),
                    },
                    status=403,
                )
        except Exception:
            pass

        lang = (request.data.get("language") or "").strip().lower()
        if lang in ("en", "hi", "te") and lang != (round_obj.language or "en"):
            round_obj.language = lang
            round_obj.save(update_fields=["language"])

        # Record camera/mic/transcript consent (audit Z4-5). The UI has always
        # required the checkbox before enabling this call, but nothing persisted it,
        # so we had no evidence consent was given for biometric-adjacent processing.
        # Recorded on FIRST start only — a reconnect must not overwrite the original
        # timestamp, which is the thing that has to be defensible.
        if round_obj.consent_granted_at is None:
            round_obj.consent_granted_at = timezone.now()
            round_obj.consent_policy_version = str(
                request.data.get("consent_policy_version") or ""
            ).strip()[:32] or CONSENT_POLICY_VERSION
            round_obj.save(
                update_fields=["consent_granted_at", "consent_policy_version"]
            )

        # The interview must work with the free rule-based engine and no paid API.
        # Wrap the engine calls so any optional/edge failure degrades gracefully
        # to a 400 (or a usable payload) instead of a raw 500 "Server error".
        try:
            result = engine.start_round(round_obj)
        except Exception:  # noqa: BLE001 - never surface a 500 from start
            import logging

            logging.getLogger(__name__).exception("start_round failed for %s", round_id)
            return Response(
                {"error": "Could not start the interview. Please try again."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if result.get("not_startable"):
            return Response(
                {"error": f"Round not ready to start (status={result.get('status')})"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        intro_msg = result.get("message")
        if intro_msg is None:
            # Defensive: start_round should always return a message here, but if a
            # concurrent/edge path didn't, fetch the latest intro rather than 500.
            intro_msg = (
                round_obj.messages.filter(role="interviewer", message_type="introduction")
                .order_by("-created_at")
                .first()
            )

        # The first question is optional — if the question bank is empty or
        # selection fails for any reason, the room still opens with the intro and
        # the candidate can proceed; the next /message/ call will fetch a question.
        first_q = None
        if result.get("already_started"):
            # Resuming an in-progress round (e.g. a page reload): reuse the last
            # unanswered question instead of generating a duplicate.
            first_q = (
                round_obj.messages.filter(
                    role="interviewer", message_type__in=("question", "practical")
                )
                .order_by("-created_at")
                .first()
            )
        else:
            # Prefer the warm-up / first question already produced by start_round.
            # Calling ask_next_question again orphans the warm-up and makes the
            # room speak intro + a *second* question (feels like half/skipped Qs).
            first_q = result.get("first_question")
            if first_q is None:
                try:
                    first_q = engine.ask_next_question(round_obj)
                except Exception:  # noqa: BLE001
                    import logging

                    logging.getLogger(__name__).exception("ask_next_question failed for %s", round_id)

        payload = safe_round_data(round_obj)
        if intro_msg is not None:
            payload["intro"] = safe_message_data(intro_msg)
        if first_q:
            payload["first_question"] = safe_message_data(first_q)
        try:
            from apps.interviews.services.engine import _speech_hints_for_round
            from apps.interviews.services.persona_style import speech_profile

            payload["speech_profile"] = speech_profile(
                round_obj.round_type, round_obj.persona_voice_id or ""
            )
            payload.update(_speech_hints_for_round(round_obj, first_q))
        except Exception:  # noqa: BLE001
            pass
        # optional v2 keys (chunks, pause_ms_before, backchannel, answer_summary, stage, round_kind, time_budget); absent on v1
        payload.update(result.get("v2_extra") or {})
        return Response(payload)


# An answer already in flight when the clock hits zero is still accepted for this long.
ANSWER_GRACE_SECONDS = 90


def _clamp_confidence(raw):
    """STT confidence is client-reported: accept a finite number in 0..1, else None."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return max(0.0, min(1.0, v))


def _expire_if_overdue(round_obj):
    """Server-side clock: the countdown lived only in the browser, so a round whose time
    was up stayed ``in_progress`` forever and kept accepting (and scoring) answers.  Past
    ``ends_at`` plus a grace window, finish the round and tell the client."""
    if round_obj.paused_at or not round_obj.ends_at:
        return None
    if timezone.now() <= round_obj.ends_at + timedelta(seconds=ANSWER_GRACE_SECONDS):
        return None
    result = engine.end_round(round_obj, reason="time_expired")
    report = result.get("report") or getattr(round_obj, "report", None)
    round_obj.refresh_from_db()
    return Response(
        {
            "error": "The time for this round has ended.",
            "code": "time_expired",
            "ended": True,
            "passed": bool(result.get("passed", round_obj.status == "passed")),
            "report": safe_report_data(report),
        },
        status=status.HTTP_409_CONFLICT,
    )


class InterviewRoundMessageView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [InterviewRateThrottle]

    def post(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        if round_obj.status != "in_progress":
            return Response({"error": "Round not in progress"}, status=400)

        expired = _expire_if_overdue(round_obj)
        if expired is not None:
            return expired

        answer = request.data.get("answer", "")
        if answer is None:
            answer = ""
        if not isinstance(answer, str):
            return Response({"error": "answer must be text"}, status=400)
        if len(answer) > 8000:
            return Response({'error': 'Answer is too long (max 8000 characters)'}, status=400)
        # SHARED API CONTRACT: input_type is "answer" (default) when the candidate
        # is answering, or "question" when they're asking/interrupting the
        # interviewer. We pass it straight through to the engine; "question" turns
        # must NOT advance to a new question (the bot re-asks the same one).
        input_type = request.data.get("input_type", "answer")
        if input_type not in ("answer", "question"):
            input_type = "answer"
        is_candidate_question = input_type == "question"
        meta = {
            "input_type": input_type,
            # command_validated is set server-side only (practical_lab validation bucket).
            "practice": bool(request.data.get("practice", False)),
            "force_advance": bool(request.data.get("force_advance")),
            "user_skip": bool(request.data.get("user_skip")),
            "audio_unclear": bool(request.data.get("audio_unclear")),
            "transcription_confidence": _clamp_confidence(request.data.get("transcription_confidence")),
            "barge_in": bool(request.data.get("barge_in")),
        }
        # One answer is processed at a time per round.  A double-click / retry racing the
        # first request used to create two candidate messages and two replies (and double
        # the answer's weight in the report).
        from django.core.cache import cache

        lock_key = f"iv:answer-lock:{round_obj.id}"
        if not cache.add(lock_key, "1", timeout=25):
            return Response(
                {"error": "Your previous answer is still being processed.", "code": "answer_in_progress"},
                status=status.HTTP_409_CONFLICT,
            )
        # The whole answer/score/reply cycle runs on the free rule-based engine.
        # A malformed question (e.g. non-string expected_keywords) or any edge in
        # scoring must never 500 the live interview ("interviewer not working").
        try:
            result = engine.submit_answer(round_obj, answer, meta)
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception(
                "submit_answer failed for round %s", round_id
            )
            return Response(
                {"error": "Could not process that answer. Please try again."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        finally:
            cache.delete(lock_key)

        next_q = result.get("next_question")
        score_result = result.get("score") or {}
        interviewer_reply = result.get("interviewer_reply")
        # Prefer engine's advanced flag (probe ladder) over recomputing from next_q.
        if "advanced" in result:
            advanced = bool(result.get("advanced"))
        else:
            advanced = bool(next_q) and not is_candidate_question
        correctness = self._correctness_for(score_result, round_obj, is_candidate_question)
        try:
            payload = {
                "candidate_message": safe_message_data(result.get("candidate_message"), reveal_gaps=advanced),
                "interviewer_reply": safe_message_data(interviewer_reply),
                "score": sanitize_client_metadata(score_result, reveal_gaps=advanced),
                "next_question": safe_message_data(next_q),
                "coaching": result.get("coaching"),
                "advanced": advanced,
                "reply": (interviewer_reply.content if interviewer_reply else result.get("reply") or ""),
                "correctness": correctness,
                "input_type": input_type,
                "host_mode": bool(result.get("host_mode")),
                "ai_paused": bool(result.get("ai_paused")),
                "speech_profile": result.get("speech_profile"),
                "thinking_delay_ms": result.get("thinking_delay_ms"),
                "candidate_tone": result.get("candidate_tone"),
            }
            # optional v2 keys (chunks, pause_ms_before, backchannel, answer_summary, stage, round_kind, time_budget); absent on v1
            payload.update(result.get("v2_extra") or {})
            return Response(payload)
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception(
                "Failed to build message response for round %s", round_id
            )
            return Response(
                {
                    "error": "Could not process that answer. Please try again.",
                    "reply": result.get("reply") or "",
                    "advanced": advanced,
                    "correctness": correctness,
                },
                status=status.HTTP_200_OK,
            )

    @staticmethod
    def _correctness_for(score_result, round_obj, is_candidate_question):
        """Resolve the contract "correctness" verdict for the prior answer.

        When the candidate ASKED a question (didn't answer), there's nothing to
        judge → "unknown". Otherwise reuse a verdict the scorer already produced,
        or derive one from the free scoring signals via correctness_signal().
        """
        from apps.interviews.services.scoring import (
            CORRECTNESS_UNKNOWN,
            correctness_signal,
        )

        if is_candidate_question:
            return CORRECTNESS_UNKNOWN
        if not isinstance(score_result, dict):
            return CORRECTNESS_UNKNOWN
        existing = score_result.get("correctness")
        if existing:
            return existing
        try:
            keyword_hits = score_result.get("keyword_hits") or 0
            return correctness_signal(
                answer_text="",
                quality=score_result.get("quality", ""),
                keyword_hit_rate=score_result.get("keyword_hit_rate", 0.0),
                has_keywords=bool(keyword_hits) or bool(score_result.get("keyword_hit_rate")),
                topic_detected=score_result.get("topic_detected"),
                command_validated=bool(score_result.get("command_validated")),
                relevance_score=score_result.get("relevance_score"),
            )
        except Exception:  # noqa: BLE001 - verdict is best-effort, never 500
            return CORRECTNESS_UNKNOWN


class InterviewRoundAvStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        mic_on = bool(request.data.get("mic_on"))
        camera_on = bool(request.data.get("camera_on"))
        result = engine.record_av_status(round_obj, mic_on, camera_on)
        if result.get("report") or result.get("action") == "end":
            report = result.get("report") or getattr(round_obj, "report", None)
            return Response({
                "ended": True,
                "report": InterviewReportSerializer(report).data if report else None,
            })
        return Response(result)


class InterviewTimerRateThrottle(InterviewRateThrottle):
    """Own bucket for the timer endpoints, at the `interview` rate.

    These were originally given plain `InterviewRateThrottle`, which shares ONE
    cache key per user with start/message. That scope is 200/day (settings.py),
    not per-minute, so the two uses compete for a finite daily budget — and
    pause/resume is not user-initiated. `InterviewRoom.jsx` fires pause on every
    `visibilitychange` to hidden and resume on every return (debounced only
    400ms, which stops focus blips, not sustained alt-tabbing). A candidate who
    switches tabs 100 times to read docs therefore spends half the allowance
    that *answering questions* draws from, and the 429 lands on `message` —
    killing the interview mid-answer, which is far worse than the clock-farming
    this throttle exists to bound.

    Subclassing to re-key rather than registering a new scope keeps the rate
    configured in one place and needs no `DEFAULT_THROTTLE_RATES` entry, which
    must otherwise be added to BOTH settings modules (test_settings replaces the
    dict wholesale) or every request 500s.
    """

    def get_cache_key(self, request, view):
        key = super().get_cache_key(request, view)
        # None when unauthenticated — leave it as the no-throttle signal.
        return f"{key}:timer" if key else key


class InterviewRoundExtendView(APIView):
    permission_classes = [IsAuthenticated]
    # Timer-mutating endpoint: unthrottled, these let a client hammer
    # pause/resume/extend to farm clock. Separate bucket from start/message so
    # background pause/resume cannot 429 a real answer — see the class docstring.
    throttle_classes = [InterviewTimerRateThrottle]

    def post(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        minutes = max(1, min(int(request.data.get("minutes", 10)), 60))
        ok = engine.extend_round(round_obj, minutes)
        if not ok:
            return Response({"error": "Extension limit reached"}, status=400)
        return Response(InterviewRoundSerializer(round_obj).data)


class InterviewRoundPauseView(APIView):
    permission_classes = [IsAuthenticated]
    # Fired automatically by the room on tab-hide, so it must not share the
    # start/message bucket. See InterviewTimerRateThrottle.
    throttle_classes = [InterviewTimerRateThrottle]

    def post(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        if not engine.pause_round(round_obj):
            return Response({"error": "Cannot pause this round"}, status=400)
        round_obj.refresh_from_db()
        return Response(safe_round_data(round_obj))


class InterviewRoundResumeView(APIView):
    permission_classes = [IsAuthenticated]
    # Fired automatically by the room on tab-return. See InterviewTimerRateThrottle.
    throttle_classes = [InterviewTimerRateThrottle]

    def post(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        engine.resume_round(round_obj)
        round_obj.refresh_from_db()
        return Response(safe_round_data(round_obj))


class InterviewRoundPasteView(APIView):
    """Record paste-into-answer for proctoring (report-only; never blocks)."""

    permission_classes = [IsAuthenticated]
    # Same automatic-fire bucket as pause/resume — must not share start/message.
    throttle_classes = [InterviewTimerRateThrottle]

    def post(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        source = str(request.data.get("source") or "answer")[:40]
        state = engine.record_paste(round_obj, source=source)
        return Response({"paste_events": state["count"]})


class InterviewRoundEndView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        # Only the server decides av_timeout / time_expired; a client-supplied reason is
        # limited to harmless labels (it used to be passed straight through).
        reason = request.data.get("reason", "completed")
        if reason not in ("completed", "candidate_ended", "time_up"):
            reason = "completed"
        import logging
        logging.getLogger(__name__).info("interview round %s ended by the room: %s", round_obj.id, reason)
        result = engine.end_round(round_obj, reason=reason)
        # Concurrent end (double-click, or AV-timeout racing a manual end) returns
        # {"already_ended": True} with no report — return the existing report
        # instead of KeyError-ing into a 500.
        if result.get("already_ended") or "report" not in result:
            existing = getattr(round_obj, "report", None)
            payload = {
                "passed": round_obj.status == "passed",
                "reason": "already_ended",
                "report": safe_report_data(existing),
            }
            return Response(payload)
        data = {
            "passed": result["passed"],
            "reason": result.get("reason"),
            "report": safe_report_data(result.get("report")),
        }
        if result.get("next_round"):
            data["next_round"] = safe_round_data(result["next_round"])
        if result.get("closing_remark"):
            data["closing_remark"] = result["closing_remark"]
        return Response(data)


class InterviewRoundDetailView(APIView):
    permission_classes = [IsAuthenticated]

    # Finished / abandoned rounds can be removed from a campaign. Live rounds
    # (scheduled / in progress) must be cancelled at the campaign level first.
    DELETABLE_STATUSES = (
        "completed",
        "passed",
        "failed",
        "abandoned",
        "locked",
        "schedulable",
        "ready",
    )

    def get(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.prefetch_related("messages", "report").select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        # Serialize defensively: a missing column (unapplied migration) or a bad
        # data edge would otherwise 500 here, which the client mislabels as
        # "Round not found". Log the real traceback for diagnosis.
        try:
            return Response(safe_round_data(round_obj))
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).exception(
                "Failed to serialize interview round %s", round_id
            )
            return Response(
                {
                    "id": str(round_obj.id),
                    "status": round_obj.status,
                    "title": round_obj.title or "",
                    "error": "partial_round_payload",
                    "messages": [],
                },
                status=200,
            )

    def patch(self, request, round_id):
        """Before a round starts: its language (en|hi|te) and/or its interview style (``v2_kind``, "" for the usual one)."""
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        style = request.data.get("v2_kind")
        typed = request.data.get("typed_task")
        if typed is not None and not isinstance(typed, bool):
            return Response({"error": "typed_task must be true or false"}, status=400)
        lang = str(request.data.get("language") or "").strip().lower()
        if ((style is None and typed is None) or lang) and lang not in ("en", "hi", "te"):
            return Response({"error": "language must be en, hi, or te"}, status=400)
        if round_obj.status in ("completed", "passed", "failed", "abandoned"):
            return Response({"error": "Round is finished"}, status=400)
        fields = []
        if lang:
            round_obj.language = lang
            fields.append("language")
        if style is not None:
            from apps.interviews.services.v2.adapter import ROUND_STYLES

            if style != "" and style not in ROUND_STYLES:
                return Response({"error": "Unknown interview style"}, status=400)
            if round_obj.status == "in_progress":
                return Response({"error": "The style cannot change once the round has started"}, status=400)
            meta = dict(round_obj.metadata or {})
            meta.pop("v2_kind", None)
            if style:
                meta["v2_kind"] = style
            round_obj.metadata = meta
            fields.append("metadata")
        if typed is not None:
            if round_obj.status == "in_progress":
                return Response({"error": "The hands-on task cannot change once the round has started"}, status=400)
            round_obj.metadata = {**(round_obj.metadata or {}), "typed_task": typed}
            fields.append("metadata")
        round_obj.save(update_fields=list(dict.fromkeys(fields)))
        return Response(InterviewRoundSerializer(round_obj).data)

    def delete(self, request, round_id):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        if round_obj.status in ("in_progress", "scheduled"):
            return Response(
                {
                    "error": (
                        "Cannot delete a scheduled or in-progress round. "
                        "Cancel the interview or finish the round first."
                    ),
                    "status": round_obj.status,
                },
                status=status.HTTP_409_CONFLICT,
            )
        if round_obj.status not in self.DELETABLE_STATUSES:
            return Response(
                {"error": f"Round cannot be deleted (status={round_obj.status})"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        deleted_id = str(round_obj.id)
        round_obj.delete()
        return Response({"deleted": True, "id": deleted_id}, status=status.HTTP_200_OK)


class InterviewRoundJoinView(APIView):
    """Join via email invite token (same user must own campaign)."""

    permission_classes = [IsAuthenticated]

    def get(self, request, invite_token):
        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            invite_token=invite_token,
            campaign__user=request.user,
        )
        return Response(InterviewRoundSerializer(round_obj).data)


class InterviewCertificateVerifyView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request):
        cert_id = request.query_params.get("certificate_id", "").strip()
        if not cert_id:
            return Response({"error": "certificate_id required"}, status=400)
        cert = InterviewCertificate.objects.filter(certificate_id=cert_id).select_related("user", "campaign").first()
        if not cert:
            return Response({"valid": False, "error": "Certificate not found"})
        if cert.expires_at < timezone.now():
            return Response({"valid": False, "error": "Certificate expired", "certificate_id": cert_id})
        return Response({
            "valid": True,
            "type": "interview",
            **InterviewCertificateSerializer(cert).data,
        })


class InterviewVoicesView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request):
        from apps.interviews.services.voice_service import voice_config_payload
        payload = voice_config_payload()
        return Response({
            "voices": payload.get("voices", []),
            "default_voice_code": payload.get("default_voice_code"),
        })


class InterviewPracticalLabView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, round_id):
        from apps.interviews.services.practical_lab import start_practical_lab

        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        if round_obj.status != "in_progress":
            return Response({"error": "Round must be in progress"}, status=400)
        try:
            result = start_practical_lab(request.user, round_obj)
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).exception("practical lab failed for %s", round_id)
            return Response(
                {
                    "error": "Could not start the lab environment. Try again or open the full lab.",
                    "code": "PROVISION_FAILED",
                },
                status=400,
            )
        if result.get("error"):
            return Response(result, status=400)
        return Response(result)


class InterviewPracticalNarrationView(APIView):
    """What the interviewer says about the commands typed in the practical lab since ``?after=<id>``."""

    permission_classes = [IsAuthenticated]

    def get(self, request, round_id):
        from apps.interviews.services.practical_narration import narrate

        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"), id=round_id, campaign__user=request.user)
        try:
            after = max(0, int(request.query_params.get("after") or 0))
        except ValueError:
            after = 0
        if round_obj.status != "in_progress":
            return Response({"last_id": after, "note": ""})
        return Response(narrate(round_obj, after))


class InterviewRoundPracticalValidateView(APIView):
    """Validate a candidate's inline practical command/code answer (P2.4).

    Deterministic + free (no paid API). Reuses the labs grading engines:
      * command answers → the same SIMULATION validator the terminal labs use
        (or configured accepted-command patterns), and
      * code answers → ``apps.labs.code_exec.grade_submission`` (the coding-IDE
        sandbox grader).
    On a pass we stamp the round so the candidate's next /message/ answer is
    scored with the practical (+15) bonus.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [InterviewRateThrottle]

    def post(self, request, round_id):
        from apps.interviews.services.practical_lab import validate_practical_answer

        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        if round_obj.status != "in_progress":
            return Response({"error": "Round not in progress"}, status=400)

        answer = request.data.get("answer", "")
        if answer is None:
            answer = ""
        if not isinstance(answer, str):
            return Response({"error": "answer must be text"}, status=400)
        if len(answer) > 8000:
            return Response({"error": "Answer is too long (max 8000 characters)"}, status=400)

        # Grading is fully guarded so a malformed scenario/config can never 500 a
        # live interview — degrade to an unverified result the candidate can retry.
        try:
            result = validate_practical_answer(round_obj, answer)
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception(
                "practical validate failed for round %s", round_id
            )
            return Response(
                {
                    "validated": False,
                    "method": "unverified",
                    "feedback": "Couldn't check that just now — try again or describe your approach.",
                },
                status=200,
            )

        # WS7: on a PASS, persist the submitted command/code text + a detected
        # topic onto the round so the conversation brain can QUOTE it in the next
        # generated question ("you ran `kubectl rollout undo` — what would you
        # check next?"). Free/local: raw text + a heuristic topic. Best-effort —
        # persistence must never turn a successful validation into a 500.
        if result.get("validated"):
            try:
                topic = self._detect_topic(round_obj, result.get("question_id"), answer)
                submission = {
                    "text": (answer or "")[:2000],
                    "topic": topic,
                    "method": result.get("method"),
                    "question_id": result.get("question_id"),
                    "validated_at": timezone.now().isoformat(),
                }
                round_obj.last_practical_submission = submission
                round_obj.save(update_fields=["last_practical_submission"])
                # Surface the persisted context so the client (and the next-turn
                # question generator) can reference exactly what was accepted.
                result["persisted"] = True
                result["submission"] = submission
                result["detected_topic"] = topic
            except Exception:  # noqa: BLE001 - never 500 a passed validation
                import logging

                logging.getLogger(__name__).exception(
                    "could not persist practical submission for round %s", round_id
                )
        return Response(result)

    @staticmethod
    def _detect_topic(round_obj, question_id, answer):
        """Heuristic, free topic detection for the passed practical submission.

        Prefers the scorer's topic detector against the active practical
        question text; falls back to a few well-known tool keywords in the
        submitted command/code so the next question still has something to quote.
        """
        # 1) Reuse the active practical question's text for a strong topic signal.
        try:
            q_msg = (
                round_obj.messages.filter(
                    role="interviewer", message_type__in=("practical", "question")
                )
                .order_by("-created_at")
                .first()
            )
            question_text = q_msg.content if q_msg else ""
            if question_text:
                from apps.interviews.services.scoring import score_answer  # noqa: F401
                from apps.interviews.services.interview_ai import compute_answer_scores

                breakdown = compute_answer_scores(
                    candidate_answer=answer or "",
                    question_text=question_text,
                    round_type=round_obj.round_type,
                    expected_keywords=None,
                )
                topic = (breakdown or {}).get("topic_detected")
                if topic:
                    return topic
        except Exception:  # noqa: BLE001
            pass
        # 2) Cheap fallback: first recognised tool/command token in the answer.
        low = (answer or "").lower()
        for token in (
            "kubectl", "docker", "terraform", "ansible", "git", "systemctl",
            "vmware", "esxcli", "vmkfstools", "psql", "mysql", "redis",
            "grep", "awk", "sed", "iptables", "curl", "helm",
        ):
            if token in low:
                return token
        return ""


class InterviewCertificatesListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        certs = InterviewCertificate.objects.filter(user=request.user).order_by("-issued_at")
        return Response({
            "certificates": [
                {
                    "certificate_id": c.certificate_id,
                    "holder_name": c.holder_name,
                    "technology_name": c.technology_name,
                    "level": c.level,
                    "rounds_cleared": c.rounds_cleared,
                    "overall_score": c.overall_score,
                    "issued_at": c.issued_at.isoformat(),
                    "expires_at": c.expires_at.isoformat(),
                    "linkedin_share_text": c.linkedin_share_text,
                    "verify_url": f"/verify-certificate?certificate_id={c.certificate_id}",
                }
                for c in certs
            ]
        })


class InterviewRoundIcalView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, round_id):
        from django.http import HttpResponse

        round_obj = get_object_or_404(
            InterviewRound.objects.select_related("campaign"),
            id=round_id,
            campaign__user=request.user,
        )
        if not round_obj.scheduled_at:
            return Response({"error": "Round not scheduled"}, status=400)
        start = round_obj.scheduled_at.strftime("%Y%m%dT%H%M%SZ")
        end = (round_obj.scheduled_at + timedelta(minutes=round_obj.duration_minutes)).strftime("%Y%m%dT%H%M%SZ")
        uid = f"interview-{round_obj.id}@fixitlab"
        body = "\r\n".join([
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//FixitLab//Interview Studio//EN",
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTART:{start}",
            f"DTEND:{end}",
            f"SUMMARY:FixitLab Interview — {round_obj.title}",
            f"DESCRIPTION:Mock interview round with {round_obj.persona_name}. Camera and mic required.",
            "END:VEVENT",
            "END:VCALENDAR",
        ])
        response = HttpResponse(body, content_type="text/calendar")
        response["Content-Disposition"] = f'attachment; filename="interview-round-{round_obj.round_number}.ics"'
        return response
