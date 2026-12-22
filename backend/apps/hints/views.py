"""Learner thumbs up/down on a revealed lab hint."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.labs.models import LabSession
from common.throttles import UgcLightThrottle

from .models import Hint, HintFeedback


class LabHintFeedbackView(APIView):
    """POST /api/labs/<session_id>/hints/<order>/feedback/ {"value": "up"|"down"}

    One vote per (user, hint); a second POST overwrites the first, so the call
    is idempotent. DELETE retracts the vote. The session must belong to the
    caller (404 otherwise, never leaking existence) and the hint must already
    have been revealed in that session.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [UgcLightThrottle]

    @staticmethod
    def _hint(request, session_id, order):
        session = get_object_or_404(LabSession, pk=session_id, user=request.user)
        hint = get_object_or_404(
            Hint, scenario=session.scenario, order=order, is_active=True
        )
        return session, hint

    def post(self, request, session_id, order):
        value = request.data.get("value") if hasattr(request.data, "get") else None
        if value not in (HintFeedback.VALUE_UP, HintFeedback.VALUE_DOWN):
            return Response(
                {"error": "value must be 'up' or 'down'", "code": "BAD_VALUE"}, status=400
            )
        session, hint = self._hint(request, session_id, order)
        if hint.order > session.hints_used:
            return Response(
                {"error": "Reveal this hint before rating it.", "code": "HINT_NOT_REVEALED"},
                status=400,
            )
        with transaction.atomic():
            HintFeedback.objects.update_or_create(
                user=request.user, hint=hint, defaults={"value": value}
            )
        return Response({"order": hint.order, "value": value})

    def delete(self, request, session_id, order):
        _session, hint = self._hint(request, session_id, order)
        HintFeedback.objects.filter(user=request.user, hint=hint).delete()
        return Response({"order": hint.order, "value": ""})
