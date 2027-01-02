"""Certification-track API.

Public reads (list / detail / verify) are ``AllowAny`` + per-IP throttled and
degrade gracefully (empty payload / 404, never a 500 that blanks the page),
mirroring ``apps.tutorials``. Exam actions are owner-scoped.

Per-objective progress and exam grading read ``UserScenarioProgress`` — the
existing single source of truth for scenario completion. For the *timed mock
exam*, only completions recorded DURING the exam window count, so prior lab
completions can't be cashed in for an exam pass.
"""

from common.identity import public_holder_name
import logging
import random
from uuid import uuid4

from django.db.models import Count
from django.utils import timezone

from apps.billing.subscription_utils import is_desktop_mode
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.account_data.models import LabCompletionEvent
from apps.adminpanel.permissions import IsPlatformAdmin
from apps.progress.models import UserScenarioProgress
from apps.question_bank.models import Scenario

from common.throttles import StrictAnonRateThrottle
from . import openbadge
from .models import (
    CertEarnedCertificate,
    CertificationTrack,
    ExamAttempt,
    OpenBadgeCredential,
)
from .serializers import (
    AdminTrackSerializer,
    CertificateSerializer,
    TrackListSerializer,
)
from .services.access import effective_cert_prices, user_has_cert_track_access

logger = logging.getLogger(__name__)

# How many scenarios per objective to sample into a timed mock exam.
EXAM_SCENARIOS_PER_OBJECTIVE = 2


def _completed_scenario_ids(user, scenario_ids, since=None, until=None):
    """Scenario ids the user has completed (optionally only since a datetime)."""
    if not user or not user.is_authenticated or not scenario_ids:
        return set()
    qs = UserScenarioProgress.objects.filter(
        user=user, completed=True, scenario_id__in=scenario_ids
    )
    if since is None:
        return set(qs.values_list("scenario_id", flat=True))
    window = {"completed_at__gte": since, **({"completed_at__lte": until} if until else {})}
    done = set(qs.filter(**window).values_list("scenario_id", flat=True))
    # ``completed_at`` keeps the FIRST solve, so a lab practised before the exam and
    # solved again during it is only visible in the per-session completion events.
    events = LabCompletionEvent.objects.filter(
        user=user,
        **window,
        scenario_slug__in=Scenario.objects.filter(id__in=scenario_ids).values("slug"),
    ).values("scenario_slug")
    done.update(Scenario.objects.filter(slug__in=events, id__in=scenario_ids).values_list("id", flat=True))
    return done


def _track_objectives_payload(track, user):
    """Build the per-objective progress payload for a track and (optional) user."""
    objectives = list(
        track.objectives.prefetch_related("track_scenarios__scenario").all()
    )
    all_ids = [
        ts.scenario_id
        for obj in objectives
        for ts in obj.track_scenarios.all()
    ]
    completed_ids = _completed_scenario_ids(user, all_ids)
    set_sizes = dict(
        Scenario.objects.filter(practice_set__in=[k for obj in objectives for k in obj.practice_sets])
        .values_list("practice_set").annotate(n=Count("id")).order_by()
    )

    obj_payloads = []
    weighted_sum = 0
    weight_total = 0
    for obj in objectives:
        scenarios = []
        completed = 0
        for ts in obj.track_scenarios.all():
            sc = ts.scenario
            is_done = sc.id in completed_ids
            if is_done:
                completed += 1
            scenarios.append(
                {
                    "slug": sc.slug,
                    "title": sc.title,
                    "difficulty": sc.difficulty,
                    "completed": is_done,
                    # Flag so the UI can render these in a dedicated
                    # "Certification scenarios" group, visually separated from
                    # the lab's normal technology listing (the same lab can also
                    # appear under its regular technology — this just marks the
                    # certification context).
                    "is_certification": True,
                    "in_exam_pool": ts.in_exam_pool,
                }
            )
        total = len(scenarios)
        percent = round(100 * completed / total) if total else 0
        weight = obj.weight or 1
        weighted_sum += percent * weight
        weight_total += weight
        obj_payloads.append(
            {
                "code": obj.code,
                "title": obj.title,
                "description": obj.description,
                "weight": weight,
                "order": obj.order,
                "total_scenarios": total,
                "completed_scenarios": completed,
                "percent": percent,
                "scenarios": scenarios,
                "practice_sets": [{"key": k, "labs": set_sizes[k]} for k in obj.practice_sets if k in set_sizes],
            }
        )

    overall = round(weighted_sum / weight_total) if weight_total else 0
    return obj_payloads, overall


class TrackListView(APIView):
    """GET /api/certifications/ — active certification tracks."""

    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request):
        try:
            tracks = list(
                CertificationTrack.objects.filter(is_active=True)
                .annotate(
                    objective_count=Count("objectives", distinct=True),
                    scenario_count=Count(
                        "objectives__track_scenarios__scenario", distinct=True
                    ),
                )
                .order_by("order", "name")
            )
        except Exception:
            logger.exception("TrackListView failed — returning empty payload")
            return Response({"tracks": []})
        return Response({"tracks": TrackListSerializer(tracks, many=True).data})


class MyCertDashboardView(APIView):
    """GET /api/certifications/dashboard/ — learner panel: progress + active exams."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        tracks = (
            CertificationTrack.objects.filter(is_active=True)
            .select_related("technology")
            .order_by("order", "name")
        )
        rows = []
        for track in tracks:
            objectives, overall = _track_objectives_payload(track, request.user)
            attempt = (
                ExamAttempt.objects.filter(
                    user=request.user, track=track, status="in_progress"
                )
                .order_by("-started_at")
                .first()
            )
            active = None
            if attempt and not attempt.is_expired:
                remaining = int((attempt.expires_at - timezone.now()).total_seconds())
                active = {
                    "id": str(attempt.id),
                    "seconds_remaining": max(0, remaining),
                    "scenario_count": len(attempt.results.get("scenarios", [])),
                }
            cert = (
                CertEarnedCertificate.objects.filter(user=request.user, track=track)
                .order_by("-issued_at")
                .first()
            )
            pricing = effective_cert_prices(track)
            rows.append(
                {
                    "slug": track.slug,
                    "code": track.code,
                    "name": track.name,
                    "vendor": track.vendor,
                    "overall_percent": overall,
                    "passing_score": track.passing_score,
                    "exam_duration_minutes": track.exam_duration_minutes,
                    "is_free": track.is_free,
                    "price": track.price,
                    "addon_price": track.addon_price,
                    **pricing,
                    "has_track_access": user_has_cert_track_access(request.user, track),
                    "active_exam": active,
                    "earned_certificate": (
                        {"certificate_id": cert.certificate_id, "issued_at": cert.issued_at}
                        if cert
                        else None
                    ),
                    "objective_count": len(objectives),
                }
            )
        return Response({"tracks": rows})


def grade_attempt(attempt):
    """Grade an in-progress attempt, save it, and return the certificate if it passed."""
    scenarios = attempt.results.get("scenarios", [])
    scenario_ids = [s["scenario_id"] for s in scenarios]
    # Exam integrity: only completions DURING this attempt's window count.
    # On the desktop a late submission still counts what was solved before the clock ran out.
    completed_ids = _completed_scenario_ids(
        attempt.user, scenario_ids, since=attempt.started_at,
        until=attempt.expires_at if is_desktop_mode() else None,
    )

    # Re-read objective weights from the DB (don't trust the snapshot) and
    # divide by the FULL track weight, so an untested/failed objective drags
    # the score down — a cert can't be earned on partial objective coverage.
    track_weights = {o.code: (o.weight or 1) for o in attempt.track.objectives.all()}
    by_obj = {}
    for s in scenarios:
        passed = s["scenario_id"] in completed_ids
        s["passed"] = passed
        s["score"] = 100 if passed else 0
        o = by_obj.setdefault(s["objective_code"], {"total": 0, "passed": 0})
        o["total"] += 1
        o["passed"] += 1 if passed else 0

    weighted_sum = sum(
        (o["passed"] / o["total"]) * 100 * track_weights.get(code, 1)
        for code, o in by_obj.items()
        if o["total"]
    )
    weight_total = sum(track_weights.values()) or 1
    overall = round(weighted_sum / weight_total)

    attempt.score = overall
    attempt.submitted_at = min(timezone.now(), attempt.expires_at) if is_desktop_mode() else timezone.now()
    attempt.results["objective_breakdown"] = by_obj
    expired = attempt.is_expired and not is_desktop_mode()

    certificate = None
    if expired:
        attempt.status = "expired"
    elif overall >= attempt.track.passing_score:
        attempt.status = "passed"
        certificate = ExamSubmitView._issue_certificate(attempt.user, attempt, overall)
    else:
        attempt.status = "failed"
    attempt.save(update_fields=["score", "submitted_at", "results", "status"])
    return certificate


def grade_timed_out(user) -> list:
    """Desktop: grade attempts whose clock ran out while nothing was there to submit them."""
    graded = []
    if not (is_desktop_mode() and user and user.is_authenticated):
        return graded
    stale = ExamAttempt.objects.select_related("track", "user").filter(
        user=user, status="in_progress", expires_at__lt=timezone.now())
    for attempt in stale:
        grade_attempt(attempt)
        graded.append(attempt)
    return graded


def exam_covers(user, scenario) -> bool:
    """True while a running exam includes this scenario: no hints or solutions then."""
    if not is_desktop_mode():
        return False
    live = ExamAttempt.objects.filter(user=user, status="in_progress", expires_at__gt=timezone.now())
    return any(s.get("scenario_id") == scenario.id for a in live for s in a.results.get("scenarios", []))


class ActiveExamView(APIView):
    """GET /api/certifications/exam/active/ — running exams, so the lab screen can show the clock."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        finished = [ExamSubmitView._result_payload(a) for a in grade_timed_out(request.user)]
        live = ExamAttempt.objects.select_related("track").filter(
            user=request.user, status="in_progress", expires_at__gt=timezone.now())
        return Response({
            "exams": [{**ExamStartView._attempt_payload(a), "track_name": a.track.name} for a in live],
            "finished": finished,
        })


class TrackDetailView(APIView):
    """GET /api/certifications/<slug>/ — track + objectives + per-user progress."""

    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request, slug):
        try:
            track = CertificationTrack.objects.get(slug=slug, is_active=True)
        except CertificationTrack.DoesNotExist:
            return Response({"error": "Track not found"}, status=404)
        except Exception:
            logger.exception("TrackDetailView failed for slug=%s", slug)
            return Response({"error": "Track not found"}, status=404)

        user = request.user if request.user.is_authenticated else None
        timed_out = [a for a in grade_timed_out(user) if a.track_id == track.id]
        objectives, overall = _track_objectives_payload(track, user)

        active_attempt = None
        earned = None
        if user:
            attempt = (
                ExamAttempt.objects.filter(user=user, track=track, status="in_progress")
                .order_by("-started_at")
                .first()
            )
            if attempt and not attempt.is_expired:
                active_attempt = {
                    "id": str(attempt.id),
                    "expires_at": attempt.expires_at,
                }
            cert = (
                CertEarnedCertificate.objects.filter(user=user, track=track)
                .order_by("-issued_at")
                .first()
            )
            if cert:
                earned = {"certificate_id": cert.certificate_id, "issued_at": cert.issued_at}

        pricing = effective_cert_prices(track)
        has_access = user_has_cert_track_access(user, track) if user else track.is_free

        return Response(
            {
                "slug": track.slug,
                "code": track.code,
                "name": track.name,
                "vendor": track.vendor,
                "description": track.description,
                "exam_duration_minutes": track.exam_duration_minutes,
                "passing_score": track.passing_score,
                "price": track.price,
                "addon_price": track.addon_price,
                "is_free": track.is_free,
                "technology_slug": track.technology.slug if track.technology_id else None,
                "technology_name": track.technology.name if track.technology_id else None,
                **pricing,
                "has_track_access": has_access,
                "maintenance_enabled": track.maintenance_enabled,
                "maintenance_message": track.maintenance_message,
                "overall_percent": overall,
                # The track's scenarios are a DISTINCT, certification-scoped
                # group: every entry under `objectives[].scenarios` is flagged
                # is_certification=True so the UI renders them in their own
                # "Certification scenarios" section, separate from the same
                # labs' normal technology listing.
                "scenario_group": "certification",
                "objectives": objectives,
                "active_attempt": active_attempt,
                "earned_certificate": earned,
                "last_result": ExamSubmitView._result_payload(timed_out[-1]) if timed_out else None,
            }
        )


class ExamStartView(APIView):
    """POST /api/certifications/<slug>/exam/start/ — begin a timed mock exam."""

    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        try:
            track = CertificationTrack.objects.get(slug=slug, is_active=True)
        except CertificationTrack.DoesNotExist:
            return Response({"error": "Track not found"}, status=404)

        if track.maintenance_enabled:
            return Response(
                {"error": track.maintenance_message or "This certification track is under maintenance."},
                status=503,
            )

        if not user_has_cert_track_access(request.user, track):
            pricing = effective_cert_prices(track)
            return Response(
                {
                    "error": "Certification track subscription required.",
                    "code": "CERT_SUBSCRIPTION_REQUIRED",
                    "track_slug": track.slug,
                    "standalone_price": pricing["standalone_price"],
                    "addon_price": pricing["addon_price"],
                    "bundled_price": pricing["bundled_price"],
                    "payment_url": f"/payment?cert={track.slug}",
                },
                status=403,
            )

        grade_timed_out(request.user)
        # Reuse an existing live attempt instead of stacking duplicates.
        existing = (
            ExamAttempt.objects.filter(user=request.user, track=track, status="in_progress")
            .order_by("-started_at")
            .first()
        )
        if existing and not existing.is_expired:
            return Response(self._attempt_payload(existing, resumed=True))
        if existing and existing.is_expired:
            existing.status = "expired"
            existing.save(update_fields=["status"])

        # Sample scenarios per objective into the exam pool.
        snapshot = []
        empty_objectives = []
        covered_weight = 0
        total_weight = 0
        for obj in track.objectives.prefetch_related("track_scenarios__scenario").all():
            weight = obj.weight or 1
            total_weight += weight
            pool = [
                ts for ts in obj.track_scenarios.all()
                if ts.in_exam_pool and ts.scenario.is_active
            ]
            if not pool:
                # An objective with an empty pool still counts toward
                # weight_total at grading time (see submit below), so it silently
                # subtracts its full weight from every achievable score.
                empty_objectives.append(obj.code)
                continue
            covered_weight += weight
            picks = (
                random.sample(pool, EXAM_SCENARIOS_PER_OBJECTIVE)
                if len(pool) > EXAM_SCENARIOS_PER_OBJECTIVE
                else pool
            )
            for ts in picks:
                snapshot.append(
                    {
                        "scenario_id": ts.scenario_id,
                        "slug": ts.scenario.slug,
                        "title": ts.scenario.title,
                        "objective_code": obj.code,
                        "passed": False,
                        "score": 0,
                    }
                )

        if not snapshot:
            return Response({"error": "This track has no exam scenarios yet."}, status=400)

        # Grading divides by the FULL track weight, so an objective with no live
        # scenarios caps the best possible score at covered_weight/total_weight.
        # If that ceiling sits under passing_score the exam is unwinnable: the
        # candidate would answer everything correctly and still fail with no
        # explanation. Refuse to start it rather than sell an impossible attempt.
        max_achievable = round(covered_weight / (total_weight or 1) * 100)
        if max_achievable < track.passing_score:
            logger.error(
                "Track %s exam unwinnable: max achievable %s%% < passing %s%%; "
                "objectives with no exam-pool scenarios: %s",
                track.slug,
                max_achievable,
                track.passing_score,
                ", ".join(empty_objectives) or "none",
            )
            return Response(
                {
                    "error": (
                        "This track's exam is temporarily unavailable — some "
                        "objectives have no scenarios, so a passing score is "
                        "not reachable."
                    ),
                    "code": "CERT_EXAM_POOL_INCOMPLETE",
                    "max_achievable_score": max_achievable,
                    "passing_score": track.passing_score,
                },
                status=503,
            )

        attempt = ExamAttempt.objects.create(
            user=request.user,
            track=track,
            expires_at=timezone.now() + timezone.timedelta(minutes=track.exam_duration_minutes),
            results={"scenarios": snapshot},
        )
        return Response(self._attempt_payload(attempt), status=201)

    @staticmethod
    def _attempt_payload(attempt, resumed=False):
        remaining = int((attempt.expires_at - timezone.now()).total_seconds())
        return {
            "id": str(attempt.id),
            "track_slug": attempt.track.slug,
            "status": attempt.status,
            "resumed": resumed,
            "started_at": attempt.started_at,
            "expires_at": attempt.expires_at,
            "seconds_remaining": max(0, remaining),
            "score": attempt.score,
            "scenarios": _review_rows(attempt),
            "proctoring": attempt.results.get("proctoring") or {
                "tab_switches": 0,
                "paste_events": 0,
            },
        }


class ExamProctoringView(APIView):
    """POST /api/certifications/exam/<uuid>/proctoring/ — report-only integrity signals.

    Mirrors interview paste/tab-switch recording: never blocks the attempt.
    Signals live under ``attempt.results['proctoring']`` (no migration).
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, attempt_id):
        try:
            attempt = ExamAttempt.objects.get(id=attempt_id, user=request.user)
        except ExamAttempt.DoesNotExist:
            return Response({"error": "Attempt not found"}, status=404)
        if attempt.status != "in_progress":
            return Response({"error": "Attempt is not in progress"}, status=400)

        event = (request.data.get("event") or "").strip().lower()
        proctor = attempt.results.setdefault(
            "proctoring",
            {"tab_switches": 0, "paste_events": 0, "events": []},
        )
        proctor.setdefault("events", [])
        now = timezone.now().isoformat()
        if event in ("tab_switch", "visibility_hidden", "blur"):
            proctor["tab_switches"] = int(proctor.get("tab_switches") or 0) + 1
            proctor["events"].append({"type": "tab_switch", "at": now})
        elif event in ("paste", "paste_into_page"):
            proctor["paste_events"] = int(proctor.get("paste_events") or 0) + 1
            proctor["events"].append({
                "type": "paste",
                "at": now,
                "source": request.data.get("source") or "page",
            })
        elif event in ("fullscreen_entered", "fullscreen_denied"):
            proctor["events"].append({"type": event, "at": now})
        else:
            return Response(
                {"error": "Unknown event. Use tab_switch, paste, fullscreen_entered, or fullscreen_denied."},
                status=400,
            )
        # Bound the log so a noisy client cannot grow results unboundedly.
        if len(proctor["events"]) > 200:
            proctor["events"] = proctor["events"][-200:]
        attempt.save(update_fields=["results"])
        return Response({
            "ok": True,
            "proctoring": {
                "tab_switches": proctor.get("tab_switches", 0),
                "paste_events": proctor.get("paste_events", 0),
            },
        })


def _review_rows(attempt):
    """The exam's labs with the learner's flags and, while it runs, which are solved so far (for the review screen)."""
    rows = attempt.results.get("scenarios", [])
    flagged = set(attempt.results.get("flagged", []))
    done = None
    if attempt.status == "in_progress":
        done = _completed_scenario_ids(attempt.user, [s["scenario_id"] for s in rows], since=attempt.started_at)
    return [{**s, "flagged": s["slug"] in flagged, **({} if done is None else {"completed": s["scenario_id"] in done})}
            for s in rows]


class ExamFlagView(APIView):
    """POST /api/certifications/exam/<uuid>/flag/ {slug, flagged} - mark a lab to come back to before submitting."""

    permission_classes = [IsAuthenticated]

    def post(self, request, attempt_id):
        attempt = ExamAttempt.objects.filter(id=attempt_id, user=request.user).first()
        if attempt is None:
            return Response({"error": "Attempt not found"}, status=404)
        if attempt.status != "in_progress":
            return Response({"error": "Attempt is not in progress"}, status=400)
        slug = request.data.get("slug")
        if slug not in [s["slug"] for s in attempt.results.get("scenarios", [])]:
            return Response({"error": "That lab is not part of this exam"}, status=400)
        flagged = [s for s in attempt.results.get("flagged", []) if s != slug]
        if request.data.get("flagged", True) is not False:
            flagged.append(slug)
        attempt.results["flagged"] = flagged
        attempt.save(update_fields=["results"])
        return Response({"flagged": flagged})


class ExamHistoryView(APIView):
    """GET /api/certifications/<slug>/attempts/ - this learner's finished attempts, newest first."""

    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        attempts = (ExamAttempt.objects.filter(user=request.user, track__slug=slug)
                    .exclude(status="in_progress").order_by("-started_at")[:50])
        return Response({"attempts": [{
            "id": str(a.id), "status": a.status, "score": a.score, "started_at": a.started_at, "submitted_at": a.submitted_at,
            "scenarios": [{"slug": s["slug"], "title": s["title"], "passed": bool(s.get("passed")),
                           "flagged": s["slug"] in a.results.get("flagged", [])} for s in a.results.get("scenarios", [])],
        } for a in attempts]})


class ExamDetailView(APIView):
    """GET /api/certifications/exam/<uuid>/ — live attempt state (owner only)."""

    permission_classes = [IsAuthenticated]

    def get(self, request, attempt_id):
        try:
            attempt = ExamAttempt.objects.get(id=attempt_id, user=request.user)
        except ExamAttempt.DoesNotExist:
            return Response({"error": "Attempt not found"}, status=404)
        return Response(ExamStartView._attempt_payload(attempt))


class ExamSubmitView(APIView):
    """POST /api/certifications/exam/<uuid>/submit/ — grade + maybe issue a cert."""

    permission_classes = [IsAuthenticated]

    def post(self, request, attempt_id):
        try:
            attempt = ExamAttempt.objects.select_related("track").get(
                id=attempt_id, user=request.user
            )
        except ExamAttempt.DoesNotExist:
            return Response({"error": "Attempt not found"}, status=404)

        if attempt.status != "in_progress":
            # Already graded — return the stored result idempotently.
            return Response(self._result_payload(attempt))

        certificate = grade_attempt(attempt)
        return Response(self._result_payload(attempt, certificate))

    @staticmethod
    def _issue_certificate(user, attempt, score):
        track = attempt.track
        # Never expose the user's email on a public certificate.
        holder = public_holder_name(
            (user.get_full_name() or "").strip() or getattr(user, "username", "")
        )
        expires = timezone.now() + timezone.timedelta(days=30 * (track.validity_months or 36))
        # One certificate per (user, track); a re-pass at >= the stored score
        # updates it in place. certificate_id carries a random component so it is
        # NOT enumerable from public track code + user id + date.
        cert, created = CertEarnedCertificate.objects.get_or_create(
            user=user,
            track=track,
            defaults={
                "certificate_id": f"FIXIT-{track.code}-{uuid4().hex[:12].upper()}",
                "attempt": attempt,
                "holder_name": holder,
                "score": score,
                "expires_at": expires,
            },
        )
        if not created and score >= cert.score:
            cert.attempt = attempt
            cert.score = score
            cert.holder_name = holder
            cert.issued_at = timezone.now()
            cert.expires_at = expires
            # Re-earning clears a prior revocation. The grader-defect revocation
            # reason tells the holder to "re-take the exam to earn it again", and
            # there is only one row per (user, track) — so without this the holder
            # follows those instructions, passes, gets a freshly-dated
            # certificate, and it still verifies as invalid forever. Admin
            # reinstate was the only way out, which is not a self-serve path.
            cert.revoked = False
            cert.revoked_at = None
            cert.revoked_reason = ""
            cert.save(update_fields=[
                "attempt", "score", "holder_name", "issued_at", "expires_at",
                "revoked", "revoked_at", "revoked_reason",
            ])

        # Mint the verifiable Open Badge 3.0 credential from the earned cert.
        # Non-fatal: a signing/keystore failure must never block earning the
        # certificate itself.
        try:
            openbadge.issue_for_certificate(cert)
        except Exception:
            logger.exception("Open Badge 3.0 minting failed for cert %s", cert.certificate_id)
        return cert

    @staticmethod
    def _result_payload(attempt, certificate=None):
        if certificate is None and attempt.status == "passed":
            certificate = (
                CertEarnedCertificate.objects.filter(
                    user=attempt.user, track=attempt.track
                ).first()
            )
        return {
            "id": str(attempt.id),
            "status": attempt.status,
            "score": attempt.score,
            "passing_score": attempt.track.passing_score,
            "passed": attempt.status == "passed",
            "expired": attempt.status == "expired",
            "objective_breakdown": attempt.results.get("objective_breakdown", {}),
            "proctoring": attempt.results.get("proctoring") or {
                "tab_switches": 0,
                "paste_events": 0,
            },
            "certificate": CertificateSerializer(certificate).data if certificate else None,
        }


class MyCertificatesView(APIView):
    """GET /api/certifications/certificates/ — the current user's earned certs."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        certs = CertEarnedCertificate.objects.filter(user=request.user).select_related("track")
        return Response({"certificates": CertificateSerializer(certs, many=True).data})


# ─── Admin certification-track management ────────────────────────────────
#
# Mirrors how ``adminpanel`` manages ``Technology``: staff (IsPlatformAdmin) can
# list every track (including inactive ones) and edit each track's commercial /
# exam settings — active toggle, maintenance, pricing, free flag, passing score,
# exam duration, coming-soon. These live in the certifications app (not in
# adminpanel) so the cert domain owns its own admin surface.


class AdminTrackListView(APIView):
    """GET /api/certifications/admin/tracks/ — every track, with counts."""

    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        tracks = (
            CertificationTrack.objects.annotate(
                objective_count=Count("objectives", distinct=True),
                scenario_count=Count(
                    "objectives__track_scenarios__scenario", distinct=True
                ),
            )
            .select_related("technology")
            .order_by("order", "name")
        )
        return Response({"tracks": AdminTrackSerializer(tracks, many=True).data})


class AdminTrackDetailView(APIView):
    """GET/PUT /api/certifications/admin/tracks/<pk>/ — read + update settings."""

    permission_classes = [IsPlatformAdmin]

    def _get_track(self, pk):
        return (
            CertificationTrack.objects.annotate(
                objective_count=Count("objectives", distinct=True),
                scenario_count=Count(
                    "objectives__track_scenarios__scenario", distinct=True
                ),
            )
            .select_related("technology")
            .get(pk=pk)
        )

    def get(self, request, pk):
        try:
            track = self._get_track(pk)
        except CertificationTrack.DoesNotExist:
            return Response({"error": "Not found"}, status=404)
        return Response(AdminTrackSerializer(track).data)

    def put(self, request, pk):
        try:
            track = self._get_track(pk)
        except CertificationTrack.DoesNotExist:
            return Response({"error": "Not found"}, status=404)
        serializer = AdminTrackSerializer(track, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            # Re-read with counts so the response carries the annotated fields.
            return Response(AdminTrackSerializer(self._get_track(pk)).data)
        return Response(serializer.errors, status=400)


class AdminTrackScenariosView(APIView):
    """GET /api/certifications/admin/tracks/<pk>/scenarios/ — the labs mapped
    into a track, grouped by objective (the admin's view of track membership)."""

    permission_classes = [IsPlatformAdmin]

    def get(self, request, pk):
        try:
            track = CertificationTrack.objects.get(pk=pk)
        except CertificationTrack.DoesNotExist:
            return Response({"error": "Not found"}, status=404)

        objectives = []
        total = 0
        for obj in track.objectives.prefetch_related(
            "track_scenarios__scenario__technology"
        ).all():
            scenarios = []
            for ts in obj.track_scenarios.all():
                sc = ts.scenario
                scenarios.append(
                    {
                        "slug": sc.slug,
                        "title": sc.title,
                        "difficulty": sc.difficulty,
                        "technology": getattr(sc.technology, "name", "") if sc.technology_id else "",
                        "in_exam_pool": ts.in_exam_pool,
                        "order": ts.order,
                    }
                )
            total += len(scenarios)
            objectives.append(
                {
                    "code": obj.code,
                    "title": obj.title,
                    "weight": obj.weight,
                    "order": obj.order,
                    "scenario_count": len(scenarios),
                    "scenarios": scenarios,
                }
            )
        return Response(
            {
                "track": {"slug": track.slug, "code": track.code, "name": track.name},
                "scenario_count": total,
                "objectives": objectives,
            }
        )


class CertVerifyView(APIView):
    """GET /api/certifications/certificate/verify/?id=... — public verification."""

    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request):
        cert_id = (request.query_params.get("id") or "").strip()
        if not cert_id:
            return Response({"valid": False, "error": "Missing certificate id"}, status=400)
        try:
            cert = CertEarnedCertificate.objects.select_related("track").get(
                certificate_id=cert_id
            )
        except CertEarnedCertificate.DoesNotExist:
            return Response({"valid": False, "error": "Certificate not found"}, status=404)
        # Revocation beats expiry. Report it explicitly rather than 404ing -- a
        # "not found" is indistinguishable from a typo and invites the holder (or
        # an employer checking it) to assume a bug rather than a withdrawal.
        payload = {
            "valid": cert.is_valid,
            "certificate": CertificateSerializer(cert).data,
        }
        if cert.revoked:
            payload["revoked"] = True
            payload["error"] = "Certificate has been revoked"
        return Response(payload)


class OpenBadgeVerifyView(APIView):
    """GET /api/certifications/verify/<credential_id>/ — public OB 3.0 verify.

    Re-checks the stored credential's Ed25519 proof against its stored public
    key (offline, no network) and returns ``verified: true/false`` plus a
    human-readable achievement summary. AllowAny + strict anon throttle;
    outside the admin-IP gate (which only covers /django-admin/ + /api/admin/).
    """

    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request, credential_id):
        try:
            ob = OpenBadgeCredential.objects.select_related(
                "certificate__track"
            ).get(credential_uuid=credential_id)
        except (OpenBadgeCredential.DoesNotExist, ValueError, TypeError):
            return Response(
                {"verified": False, "error": "Credential not found"}, status=404
            )

        verified = openbadge.verify(ob.credential, ob.public_key_b64)
        cert = ob.certificate
        # The signature stays cryptographically valid forever -- that is the point
        # of a signed credential, and exactly why revocation has to be reported
        # here. `verified` answers "was this really issued by us"; `valid` answers
        # "does it still stand". A consumer that only reads `verified` would accept
        # a withdrawn badge, so surface both and make `valid` the one that folds in
        # revocation and expiry.
        return Response(
            {
                "verified": verified,
                "valid": bool(verified) and cert.is_valid,
                "revoked": cert.revoked,
                "revoked_at": cert.revoked_at,
                "revoked_reason": cert.revoked_reason,
                "expired": cert.is_expired,
                "credential_id": str(ob.credential_uuid),
                "achievement": {
                    "name": ob.achievement_name,
                    "description": ob.achievement_description,
                    "track_code": cert.track.code,
                    "track_name": cert.track.name,
                    "issuer": "FixitLab",
                    "holder_name": public_holder_name(cert.holder_name),
                    "score": cert.score,
                    "issued_on": ob.issued_on,
                    "expires_at": cert.expires_at,
                    "certificate_id": cert.certificate_id,
                },
            }
        )


class OpenBadgeCredentialJSONView(APIView):
    """GET /api/certifications/verify/<credential_id>/credential.json — the raw
    signed OB 3.0 JSON-LD, for import into a wallet / LinkedIn / third-party
    verifier. AllowAny + throttled; the private key is never included."""

    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request, credential_id):
        try:
            ob = OpenBadgeCredential.objects.get(credential_uuid=credential_id)
        except (OpenBadgeCredential.DoesNotExist, ValueError, TypeError):
            return Response({"error": "Credential not found"}, status=404)
        # Return the signed credential document verbatim (contains public key +
        # proof only). Content-type is JSON-LD so wallets recognize it.
        return Response(
            ob.credential,
            content_type="application/ld+json",
        )
