"""Desktop app only: which voice packs are on this computer, and the one-time download."""

from __future__ import annotations

from django.conf import settings
from django.http import Http404, JsonResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.interviews.services.speech import store


def _language(value) -> str:
    language = str(value or "en").strip().lower()
    if not getattr(settings, "DESKTOP_MODE", False) or language not in store.LANGUAGE_PACKS:
        raise Http404
    return language


class SpeechStatusView(APIView):
    """GET /api/interviews/speech/status/?language=te"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return JsonResponse(store.status(_language(request.query_params.get("language"))))


class SpeechDownloadView(APIView):
    """POST /api/interviews/speech/download/ {"language": "te"}. Only the pinned files in speech/packs.py are fetched."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        language = _language(request.data.get("language"))
        store.start_download(language)
        return JsonResponse(store.status(language))
