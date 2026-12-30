"""Endpoints for the learner's own insights (see ``insights.py``) and for clearing lab history."""

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.labs.models import LabSession

from . import insights
from .models import LearningGoal

MAX_WEEKLY_LABS = 100
_FINISHED = ("COMPLETED", "FAILED", "TERMINATED", "EXPIRED")


class InsightsView(APIView):
    """GET /api/progress/insights/ - review queue, weekly goal and skill map in one call."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"review_queue": insights.review_queue(request.user), "goal": insights.goal_status(request.user),
                         "skill_map": insights.skill_map(request.user),
                         "history_count": LabSession.objects.filter(user=request.user, status__in=_FINISHED).count()})


class LearningGoalView(APIView):
    """GET/PUT /api/progress/goal/ - how many labs a week, and whether to be reminded."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(insights.goal_status(request.user))

    def put(self, request):
        try:
            weekly = int(request.data.get("weekly_labs"))
        except (TypeError, ValueError):
            weekly = -1
        if not 0 <= weekly <= MAX_WEEKLY_LABS:
            return Response({"error": f"weekly_labs must be a number from 0 to {MAX_WEEKLY_LABS}"}, status=400)
        remind = request.data.get("remind", True)
        LearningGoal.objects.update_or_create(user=request.user,
                                              defaults={"weekly_labs": weekly, "remind": remind is not False})
        return Response(insights.goal_status(request.user))


class ProgressReportView(APIView):
    """GET /api/progress/report/ - the progress report as CSV, to hand to a trainer."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        response = HttpResponse(insights.progress_report_csv(request.user), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="fixitlab-progress.csv"'
        return response


class LabHistoryClearView(APIView):
    """POST /api/progress/history/clear/ - delete finished lab sessions and their command logs. Solves and scores stay."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        finished = LabSession.objects.filter(user=request.user, status__in=_FINISHED)
        count = finished.count()
        finished.delete()
        return Response({"cleared": count})
