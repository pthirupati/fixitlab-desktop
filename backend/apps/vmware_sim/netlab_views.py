"""REST views for the network lab simulator (netlab): state, console action, release. Same shape as the other simulators."""

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.labs.models import LabSession

from .netlab_engine import apply_action, drop_session, get_state


class NetlabSimStateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        session = LabSession.objects.select_related("scenario", "scenario__technology").filter(pk=session_id, user=request.user).first()
        if not session:
            return Response({"error": "Session not found"}, status=404)
        slug = session.scenario.slug if session.scenario_id else (request.query_params.get("scenario", "") or "")
        return Response(get_state(session_id, slug))


class NetlabSimActionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        session = LabSession.objects.filter(pk=session_id, user=request.user, status="RUNNING").first()
        if not session:
            return Response({"error": "Lab session not running"}, status=400)
        action = request.data.get("action", "")
        payload = request.data.get("payload") or {}
        slug = session.scenario.slug if session.scenario_id else ""
        get_state(session_id, slug)  # make sure the cache entry exists before acting
        result = apply_action(session_id, action, payload)
        if not result.get("ok"):
            return Response(result, status=400)
        return Response({**result, "state": get_state(session_id, slug)})


class NetlabSimReleaseView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        if not LabSession.objects.filter(pk=session_id, user=request.user).exists():
            return Response({"error": "Session not found"}, status=404)
        drop_session(session_id)
        return Response({"released": True})
