"""Routes for the skill map, the after-pass review, the incident export and shift mode. Each answers for one learner."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.certifications.views import exam_covers
from apps.labs.models import LabSession

from . import handled, review, skills


class SkillMapView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(skills.skill_report(request.user))


class ReviewView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        session = get_object_or_404(LabSession.objects.select_related("scenario", "scenario__technology"),
                                    pk=session_id, user=request.user)
        if not session.validation_passed:
            return Response({"error": "The review opens after the lab passes its check."}, status=403)
        if exam_covers(request.user, session.scenario):
            return Response({"error": "Solutions are off while this lab is part of a running exam."}, status=403)
        return Response(review.build(session))


class HandledView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = handled.incidents(request.user)
        return Response({"statement": handled.STATEMENT, "summary": handled.summary(rows), "incidents": rows})


class HandledExportView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # "as", not "format": DRF reads ?format= itself.
        markdown = request.query_params.get("as") == "md"
        name = " ".join(request.query_params.get("name", "").split())[:80]
        rows = handled.incidents(request.user)
        build, kind, suffix = ((handled.as_markdown, "text/markdown", "md") if markdown
                               else (handled.as_html, "text/html", "html"))
        response = HttpResponse(build(rows, name), content_type=f"{kind}; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="practice-incident-record.{suffix}"'
        return response
