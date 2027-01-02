"""Routes for the skill map, the after-pass review, the incident export and shift mode. Each answers for one learner."""
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.certifications.views import exam_covers
from apps.labs.models import LabSession

from . import review, skills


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
