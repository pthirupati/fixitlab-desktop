"""
STT API views.
Add to interviews/urls.py:
    path("stt/transcribe/", stt_views.STTTranscribeView.as_view(), name="stt-transcribe"),
    path("stt/config/", stt_views.STTConfigView.as_view(), name="stt-config"),
"""

from __future__ import annotations

import re

from django.http import JsonResponse
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.views import APIView

from apps.interviews.services.stt_service import MAX_AUDIO_BYTES, transcribe_audio, stt_config_for_frontend
from common.throttles import InterviewSTTRateThrottle, StrictAnonRateThrottle

# What MediaRecorder / browsers actually produce.  The declared type is client-controlled,
# so the first bytes are sniffed as well (see ``sniff_audio``).
ALLOWED_AUDIO_TYPES = frozenset({
    "audio/webm", "video/webm", "audio/ogg", "audio/wav", "audio/x-wav", "audio/wave",
    "audio/mpeg", "audio/mp3", "audio/mp4", "audio/x-m4a", "audio/aac",
})
ALLOWED_LANGUAGES = frozenset({"en", "hi", "te"})
MAX_PROMPT_CHARS = 500
MIN_AUDIO_BYTES = 200


def sniff_audio(head: bytes) -> str | None:
    """Container sniff on the first bytes; ``None`` when it is not audio we accept."""
    if head[:4] == b"\x1aE\xdf\xa3":
        return "webm"
    if head[:4] == b"OggS":
        return "ogg"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "mp3"
    if head[4:8] == b"ftyp":
        return "mp4"
    return None


class STTConfigView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [StrictAnonRateThrottle]

    def get(self, request):
        return JsonResponse(stt_config_for_frontend())


class STTTranscribeView(APIView):
    """
    POST /api/interviews/stt/transcribe/
    Multipart: audio_blob (file), mime_type (str), prompt (str, optional)
    Returns a server transcript with filler filtering (self-hosted Whisper only).

    Failure contract (the client must keep working): ``503`` + ``error_code=stt_unavailable``
    means "use the browser recogniser or type"; the answer is never lost server-side.
    """
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]
    throttle_classes = [InterviewSTTRateThrottle]

    def post(self, request):
        audio_file = request.FILES.get("audio_blob")
        if not audio_file:
            return JsonResponse({"error": "audio_blob required"}, status=400)

        if audio_file.size > MAX_AUDIO_BYTES:
            return JsonResponse({"error": "Audio blob too large (max 10 MB)"}, status=400)
        if audio_file.size < MIN_AUDIO_BYTES:
            return JsonResponse({"error": "Audio blob is empty", "error_code": "empty_audio"}, status=400)

        declared = str(request.data.get("mime_type", "") or audio_file.content_type or "audio/webm")
        declared = declared.split(";")[0].strip().lower()
        if declared not in ALLOWED_AUDIO_TYPES:
            return JsonResponse({"error": "Unsupported audio type"}, status=415)

        audio_bytes = audio_file.read()
        if sniff_audio(audio_bytes[:16]) is None:
            return JsonResponse({"error": "File is not recognised audio"}, status=415)

        prompt = re.sub(r"[\x00-\x1f\x7f]+", " ", str(request.data.get("prompt", "") or ""))[:MAX_PROMPT_CHARS]
        language = str(request.data.get("language") or "en").strip().lower()[:5]
        language = language.split("-")[0]
        if language not in ALLOWED_LANGUAGES:
            language = "en"

        result = transcribe_audio(
            audio_bytes, mime_type=declared, prompt=prompt, language=language,
        )
        # Flag a transcript the client should treat as unclear rather than as the answer.
        conf = result.get("confidence")
        result["low_confidence"] = bool(conf is not None and float(conf) < 0.45 and result.get("transcript"))
        # When server STT is configured but Whisper failed, surface 503 so the
        # FE can show a clear error instead of an empty transcript.
        if result.get("error_code") == "stt_unavailable":
            return JsonResponse(result, status=503)
        return JsonResponse(result)
