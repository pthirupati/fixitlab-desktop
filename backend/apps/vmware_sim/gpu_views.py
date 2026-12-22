"""HTTP surface for the graded GPU / AI-infrastructure labs: state, action (typed command or file save), release."""

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.labs.models import LabSession

from .gpu_engine import apply_action, drop_session, get_state


def _slug(session) -> str:
    return session.scenario.slug if session and session.scenario_id else ""


class GpuSimStateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        session = LabSession.objects.select_related("scenario").filter(pk=session_id, user=request.user).first()
        if not session:
            return Response({"error": "Session not found"}, status=404)
        try:
            return Response(get_state(session_id, _slug(session) or request.query_params.get("scenario", "")))
        except KeyError:
            return Response({"error": "This scenario has no GPU node model"}, status=404)


class GpuSimActionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        session = LabSession.objects.select_related("scenario").filter(pk=session_id, user=request.user, status="RUNNING").first()
        if not session:
            return Response({"error": "Lab session not running"}, status=400)
        try:
            get_state(session_id, _slug(session))
        except KeyError:
            return Response({"error": "This scenario has no GPU node model"}, status=404)
        result = apply_action(session_id, request.data.get("action", ""), request.data.get("payload") or {})
        if not result.get("ok"):
            return Response(result, status=400)
        return Response({**result, "state": get_state(session_id, _slug(session))})


class GpuSimReleaseView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        if not LabSession.objects.filter(pk=session_id, user=request.user).exists():
            return Response({"error": "Session not found"}, status=404)
        drop_session(session_id)
        return Response({"released": True})
