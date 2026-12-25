"""
TTS API views — called by InterviewRoom.jsx for server-side voice synthesis.
Add these URLs to interviews/urls.py:
    path("tts/synthesize/", tts_views.TTSSynthesizeView.as_view(), name="tts-synthesize"),
    path("tts/config/", tts_views.TTSConfigView.as_view(), name="tts-config"),
"""

from __future__ import annotations

import logging
import time

from django.http import JsonResponse
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.views import APIView

from apps.interviews.services.tts_service import synthesize, tts_config_for_frontend
from common.throttles import InterviewTTSRateThrottle, StrictAnonRateThrottle

logger = logging.getLogger(__name__)


class TTSConfigView(APIView):
    """GET /api/interviews/tts/config/ — returns provider capabilities."""
    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request):
        return JsonResponse(tts_config_for_frontend())


class TTSSynthesizeView(APIView):
    """
    POST /api/interviews/tts/synthesize/
    Body: { "text": "...", "voice_code": "US_F_ZIRA" }
    Response: { "provider": "browser",
                "audio_b64": "<base64 MP3>"|null,
                "mime": "audio/mpeg" }
    Paid providers (ElevenLabs/Polly) are not used; frontend falls back to SpeechSynthesis.
    """
    permission_classes = [IsAuthenticated]
    throttle_classes = [InterviewTTSRateThrottle]

    MAX_CHARS = 1000

    def post(self, request):
        raw = request.data.get("text")
        if raw is not None and not isinstance(raw, str):
            return JsonResponse({"error": "text must be a string"}, status=400)
        text = (raw or "").strip()
        voice_code = request.data.get("voice_code") or "US_F_ZIRA"
        if not isinstance(voice_code, str) or len(voice_code) > 64:
            voice_code = "US_F_ZIRA"

        language = str(request.data.get("language") or "en").strip().lower().split("-")[0]
        if language not in ("en", "hi", "te"):
            language = "en"

        if not text:
            return JsonResponse({"error": "text required"}, status=400)
        if len(text) > self.MAX_CHARS:
            # Cut on a sentence/word boundary rather than mid-word.
            cut = text[: self.MAX_CHARS]
            for sep in (". ", "? ", "! ", "। ", "; ", ", ", " "):
                i = cut.rfind(sep)
                if i > self.MAX_CHARS * 0.5:
                    cut = cut[: i + 1]
                    break
            text = cut.strip()

        # Server TTS is an optimisation: any failure must degrade to the browser voice
        # (audio_b64 null), never to a 500 that stalls the interview loop.
        started = time.monotonic()
        try:
            result = synthesize(text, voice_code, language=language)
            logger.info("tts: %d characters, %s, %.0f ms", len(text), language, (time.monotonic() - started) * 1000)
            provider, audio, mime = result.provider, result.audio_b64, result.mime_type
        except Exception:  # noqa: BLE001
            logger.warning("server TTS failed; browser fallback", exc_info=True)
            provider, audio, mime = "browser", None, "audio/mpeg"
        return JsonResponse({
            "provider": provider,
            "audio_b64": audio,
            # Piper/IndicF5 return WAV; labelling it audio/mpeg made strict
            # decoders reject the clip.
            "mime": mime,
        })
