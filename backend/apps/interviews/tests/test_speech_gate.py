"""Noise is not an answer: the voice-activity endpoint and the filtering of invented transcripts."""
import io
import wave
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.interviews import stt_views
from apps.interviews.services import local_whisper
from apps.interviews.services.speech import gate


def segment(text, no_speech=0.05, logprob=-0.2, ratio=1.2):
    return SimpleNamespace(text=text, start=0.0, end=1.0, no_speech_prob=no_speech,
                           avg_logprob=logprob, compression_ratio=ratio)


def one_second_wav() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(bytes(32000))
    return out.getvalue()


class InventedTextTests(SimpleTestCase):
    def heard(self, *segments):
        model = SimpleNamespace(transcribe=lambda *a, **k: (iter(segments), None))
        with mock.patch.object(local_whisper, "_load", return_value=model):
            return local_whisper.transcribe(one_second_wav())["text"]

    def test_text_made_up_from_noise_is_dropped(self):
        self.assertEqual(self.heard(segment(" Thank you.", no_speech=0.8, logprob=-0.9)), "")
        self.assertEqual(self.heard(segment(" grr grr grr", no_speech=0.9, logprob=-1.2)), "")

    def test_short_confident_answers_survive(self):
        self.assertEqual(self.heard(segment(" Thank you.")), "Thank you.")
        self.assertEqual(self.heard(segment(" DNS.", no_speech=0.3, logprob=-0.9)), "DNS.")


class VoiceGateModelTests(SimpleTestCase):
    def test_silence_and_hiss_are_not_speech(self):
        import numpy as np

        hiss = (np.random.default_rng(7).uniform(-0.2, 0.2, 24000) * 32767).astype("<i2").tobytes()
        self.assertLess(gate.speech_probability(bytes(48000)), 0.35)
        self.assertLess(gate.speech_probability(hiss), 0.35)


@override_settings(DESKTOP_MODE=True)
class VoiceGateViewTests(TestCase):
    def post(self, data: bytes):
        request = APIRequestFactory().post(
            "/api/interviews/stt/vad/", {"pcm": SimpleUploadedFile("a.pcm", data)}, format="multipart")
        force_authenticate(request, get_user_model().objects.create_user(
            username=f"gate{len(data)}", email=f"gate{len(data)}@example.com", password="x"))
        return stt_views.STTVoiceGateView.as_view()(request)

    def test_returns_the_probability(self):
        with mock.patch.object(gate, "speech_probability", return_value=0.91234):
            response = self.post(bytes(3200))
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'"probability": 0.912', response.content)

    def test_oversized_audio_is_refused(self):
        self.assertEqual(self.post(bytes(gate.MAX_BYTES + 2)).status_code, 400)

    def test_a_broken_model_is_503_so_the_room_falls_back(self):
        with mock.patch.object(gate, "speech_probability", side_effect=RuntimeError("no model")):
            self.assertEqual(self.post(bytes(1600)).status_code, 503)
