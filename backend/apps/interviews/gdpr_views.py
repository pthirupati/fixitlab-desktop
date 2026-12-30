"""GDPR self-service: resume delete and transcript export."""

from __future__ import annotations

import json

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.interviews.models import CandidateProfile, InterviewCampaign, InterviewMessage, InterviewRound


# What a profile snapshot copies from the resume.
_SNAPSHOT_RESUME_KEYS = ("resume_text", "resume_parsed", "has_resume", "resume_name")


def remove_resume(profile) -> None:
    """Delete the stored file and everything read from it, for this profile's user only.

    Interviews keep their transcripts and reports; the copies of the resume they hold, and question plans prepared from
    it for rounds not yet started, are dropped.
    """
    with transaction.atomic():
        if profile.resume_file:
            profile.resume_file.delete(save=False)
        profile.resume_file = None
        profile.resume_text = ""
        profile.resume_parsed = {}
        profile.save(update_fields=["resume_file", "resume_text", "resume_parsed", "updated_at"])
        for campaign in InterviewCampaign.objects.filter(user=profile.user):
            snap = campaign.profile_snapshot
            if not isinstance(snap, dict) or not any(k in snap for k in _SNAPSHOT_RESUME_KEYS):
                continue
            campaign.profile_snapshot = {k: v for k, v in snap.items() if k not in _SNAPSHOT_RESUME_KEYS}
            campaign.save(update_fields=["profile_snapshot", "updated_at"])
        unstarted = InterviewRound.objects.filter(
            campaign__user=profile.user, status__in=("locked", "schedulable", "scheduled", "ready"))
        for round_obj in unstarted:
            meta = round_obj.metadata
            if not isinstance(meta, dict) or not ({"topic_agenda", "async_prompts"} & meta.keys()):
                continue
            round_obj.metadata = {k: v for k, v in meta.items() if k not in ("topic_agenda", "async_prompts")}
            round_obj.save(update_fields=["metadata"])


class InterviewDeleteResumeView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request):
        profile = get_object_or_404(CandidateProfile, user=request.user)
        remove_resume(profile)
        return Response({"ok": True, "message": "Resume data removed from your profile."})


class _IgnoreFormatParam(DefaultContentNegotiation):
    """``?format=download`` is this view's own parameter; DRF would answer 404 looking for such a renderer."""

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], renderers[0].media_type


class InterviewExportTranscriptsView(APIView):
    permission_classes = [IsAuthenticated]
    content_negotiation_class = _IgnoreFormatParam

    def get(self, request):
        fmt = request.query_params.get("format", "json")
        campaigns = InterviewCampaign.objects.filter(user=request.user).prefetch_related(
            "rounds__messages"
        ).order_by("-created_at")

        export = {
            "user_id": request.user.id,
            "exported_at": timezone.now().isoformat(),
            "campaigns": [],
        }
        for c in campaigns:
            rounds_data = []
            for r in c.rounds.all():
                rounds_data.append({
                    "round_id": str(r.id),
                    "title": r.title,
                    "status": r.status,
                    "score": r.overall_score,
                    "messages": [
                        {
                            "role": m.role,
                            "content": m.content,
                            "score": m.score,
                            "created_at": m.created_at.isoformat(),
                        }
                        for m in r.messages.all()
                    ],
                })
            export["campaigns"].append({
                "campaign_id": str(c.id),
                "title": c.title,
                "status": c.status,
                "rounds": rounds_data,
            })

        if fmt == "download":
            response = HttpResponse(
                json.dumps(export, indent=2),
                content_type="application/json",
            )
            response["Content-Disposition"] = 'attachment; filename="fixitlab-interview-transcripts.json"'
            return response
        return Response(export)
