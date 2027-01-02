"""Routes for the skill map, the after-pass review, the incident export and shift mode. Each answers for one learner."""
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import skills


class SkillMapView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(skills.skill_report(request.user))
