"""GET /api/interviews/trend/ - the learner's answer scores per topic over time."""

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .services.trend import topic_trend


class InterviewTrendView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"topics": topic_trend(request.user)})
