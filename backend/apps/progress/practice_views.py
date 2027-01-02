"""Routes for the skill map, the after-pass review, the incident export and shift mode. Each answers for one learner."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.certifications.views import exam_covers
from apps.labs.models import LabSession

from . import drills, handled, review, shift, skills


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


class ShiftView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(shift.state(request.user))

    def post(self, request):
        action, data = request.data.get("action"), request.data
        key = str(data.get("key") or "")
        technologies = data.get("technologies")
        try:
            if action == "start":
                result = shift.start(request.user, [str(t) for t in technologies] if isinstance(technologies, list) else None)
            elif action == "close_unverified":
                result = shift.close_unverified(request.user, key)
            elif action == "acknowledge":
                result = shift.acknowledge(request.user, key)
            elif action == "end":
                result = shift.end(request.user, str(data.get("note") or ""))
            else:
                return Response({"error": "Unknown action"}, status=400)
        except shift.ShiftError as exc:
            return Response({"error": str(exc)}, status=400)
        return Response(result)


class DrillQueueView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(drills.queue(request.user))


class DrillAttemptView(APIView):
    """``{lines: [...]}`` runs the learner's lines on a fresh host; ``{reveal: true}`` gives the answer instead."""
    permission_classes = [IsAuthenticated]

    def post(self, request, drill_id):
        drill = drills.BY_ID.get(drill_id)
        if drill is None:
            return Response({"error": "There is no such drill."}, status=404)
        if request.data.get("reveal"):
            card = drills.record(request.user, drill, solved=False)
            return Response({"answer": drill.answer, "card": drills.public(drill, card)})
        lines = request.data.get("lines") or []
        if not (isinstance(lines, list) and len(lines) <= drills.MAX_LINES
                and all(isinstance(line, str) and len(line) <= drills.MAX_LINE for line in lines)):
            return Response({"error": f"Send at most {drills.MAX_LINES} lines."}, status=400)
        result = drills.run(drill, lines)
        if result["passed"]:
            result["card"] = drills.public(drill, drills.record(request.user, drill, solved=True))
        return Response(result)
