"""Persistent Piper server path (FIXITLAB_PIPER_URL)."""
import base64
import os
from unittest import mock

from django.test import SimpleTestCase

from apps.interviews.services import piper_voices, tts_service, voice_stack


class _Resp:
    def __init__(self, body):
        self._b = body

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


WAV = b"RIFF\x00\x00\x00\x00WAVEfmt "


class PiperHttpTests(SimpleTestCase):
    def setUp(self):
        # the stock-phrase cache is process-wide; keep tests independent
        piper_voices.reset_voice_cache()
        voice_stack.reset_piper_breaker()
        self.addCleanup(piper_voices.reset_voice_cache)
        self.addCleanup(voice_stack.reset_piper_breaker)

    def test_http_synthesis_returns_wav(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_PIPER_URL": "http://piper:5000/"}), \
                mock.patch("urllib.request.urlopen", return_value=_Resp(WAV)) as up:
            self.assertEqual(voice_stack.synthesize_piper_http("hello"), WAV)
            req = up.call_args[0][0]
            self.assertEqual(req.full_url, "http://piper:5000/synthesize")
            self.assertEqual(req.get_header("Content-type"), "application/json")

    def test_non_wav_response_is_rejected(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_PIPER_URL": "http://piper:5000"}), \
                mock.patch("urllib.request.urlopen", return_value=_Resp(b"<html>500</html>")):
            self.assertIsNone(voice_stack.synthesize_piper_http("hello"))

    def test_server_down_falls_back_to_none(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_PIPER_URL": "http://piper:5000"}), \
                mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
            self.assertIsNone(voice_stack.synthesize_piper_http("hello"))

    def test_unconfigured_makes_no_request(self):
        env = {k: v for k, v in os.environ.items() if k != "FIXITLAB_PIPER_URL"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("urllib.request.urlopen") as up:
            self.assertIsNone(voice_stack.synthesize_piper_http("hello"))
            up.assert_not_called()

    def test_tts_service_uses_piper_url_and_reports_wav(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_PIPER_URL": "http://piper:5000"}), \
                mock.patch("urllib.request.urlopen", return_value=_Resp(WAV)):
            r = tts_service.synthesize("Tell me about an outage.")
            self.assertEqual(r.provider, "piper")
            self.assertFalse(r.use_browser)
            self.assertEqual(r.mime_type, "audio/wav")
            self.assertEqual(base64.b64decode(r.audio_b64), WAV)
            self.assertTrue(tts_service.tts_config_for_frontend()["uses_server_tts"])
