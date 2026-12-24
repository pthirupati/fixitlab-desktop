"""Persona -> Piper voice mapping, voice availability check, stock-phrase cache."""
import json
import os
from unittest import mock

from django.test import SimpleTestCase

from apps.interviews.services import piper_voices, tts_service, voice_stack

WAV = b"RIFF\x00\x00\x00\x00WAVEfmt "


class _Resp:
    def __init__(self, body):
        self._b = body

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_urlopen(voices, calls):
    """/voices -> the given voice list; /synthesize -> WAV (recording each body)."""
    def fake(req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        if url.endswith("/voices"):
            return _Resp(json.dumps({v: {} for v in voices}).encode())
        calls.append(json.loads(req.data))
        return _Resp(WAV)
    return fake


ALL = ["en_GB-aru-medium", "en_GB-cori-medium", "en_US-libritts_r-medium", "en_US-lessac-medium"]


class PersonaKeyTests(SimpleTestCase):
    def test_app_codes_and_legacy_codes(self):
        k = piper_voices.persona_key
        self.assertEqual(k("indian-female"), "indian-female")
        self.assertEqual(k("uk-male"), "uk-male")
        self.assertEqual(k("US_F_ZIRA"), "us-female")  # legacy default sent by the view
        self.assertEqual(k("en-GB male"), "uk-male")
        self.assertEqual(k("US Female"), "us-female")

    def test_female_is_not_read_as_male(self):
        self.assertEqual(piper_voices.persona_key("uk-female"), "uk-female")

    def test_unknown_codes_have_no_persona(self):
        for code in (None, "", "default", "robot", "indic-hi"):
            self.assertIsNone(piper_voices.persona_key(code))

    def test_every_default_entry_is_complete(self):
        for key, entry in piper_voices.DEFAULT_VOICE_MAP.items():
            self.assertRegex(entry["voice"], r"^en_(GB|US)-")
            self.assertTrue(0.9 <= entry["length_scale"] <= 1.5, key)


class OverrideTests(SimpleTestCase):
    def _map(self, value):
        return mock.patch.dict(os.environ, {"FIXITLAB_PIPER_VOICE_MAP": value})

    def test_override_wins_and_is_validated(self):
        raw = json.dumps({
            "indian-female": {"voice": "en_US-l2arctic-medium", "speaker_id": 2, "length_scale": 1.1},
            "bad-voice": {"voice": "../../etc/passwd"},
            "bad-speaker": {"voice": "en_GB-alba-medium", "speaker_id": True, "length_scale": 99},
        })
        with self._map(raw):
            e = piper_voices.resolve_persona_voice("indian-female")
            self.assertEqual(e, {"voice": "en_US-l2arctic-medium", "speaker_id": 2, "length_scale": 1.1})
            self.assertIsNone(piper_voices.resolve_persona_voice("bad-voice"))
            self.assertEqual(piper_voices.resolve_persona_voice("bad-speaker"), {"voice": "en_GB-alba-medium"})

    def test_garbage_override_is_ignored(self):
        with self._map("{not json"):
            self.assertEqual(
                piper_voices.resolve_persona_voice("uk-female"), piper_voices.DEFAULT_VOICE_MAP["uk-female"],
            )


class SynthesisPathTests(SimpleTestCase):
    def setUp(self):
        piper_voices.reset_voice_cache()
        voice_stack.reset_piper_breaker()
        self.addCleanup(piper_voices.reset_voice_cache)
        self.addCleanup(voice_stack.reset_piper_breaker)
        env = {k: v for k, v in os.environ.items() if not k.startswith("FIXITLAB_PIPER")}
        env["FIXITLAB_PIPER_URL"] = "http://piper:5000"
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_persona_selects_voice_speaker_and_rate(self):
        calls = []
        with mock.patch("urllib.request.urlopen", _fake_urlopen(ALL, calls)):
            tts_service.synthesize("Tell me about the outage.", "uk-female")
        self.assertEqual(calls[0]["voice"], "en_GB-cori-medium")
        self.assertEqual(calls[0]["length_scale"], 1.1)
        self.assertNotIn("speaker_id", calls[0])

    def test_multi_speaker_voice_sends_speaker_id(self):
        calls = []
        with mock.patch("urllib.request.urlopen", _fake_urlopen(ALL, calls)):
            voice_stack.synthesize_piper_http("Hello there.", voice_code="us-male")
        self.assertEqual(calls[0]["voice"], "en_US-libritts_r-medium")
        self.assertEqual(calls[0]["speaker_id"], 666)

    def test_voice_missing_on_server_uses_server_default_not_a_silent_swap(self):
        calls = []
        with mock.patch("urllib.request.urlopen", _fake_urlopen(["en_US-lessac-medium"], calls)):
            voice_stack.synthesize_piper_http("Hello there.", voice_code="uk-female")
        self.assertNotIn("voice", calls[0])
        self.assertNotIn("speaker_id", calls[0])
        self.assertEqual(calls[0]["length_scale"], 1.1)

    def test_voice_list_unreachable_still_sends_mapped_voice(self):
        calls = []

        def fake(req, timeout=None):
            if (req if isinstance(req, str) else req.full_url).endswith("/voices"):
                raise OSError("no listing")
            calls.append(json.loads(req.data))
            return _Resp(WAV)

        with mock.patch("urllib.request.urlopen", fake):
            voice_stack.synthesize_piper_http("Hello there.", voice_code="uk-female")
        self.assertEqual(calls[0]["voice"], "en_GB-cori-medium")

    def test_unknown_code_sends_plain_payload(self):
        calls = []
        with mock.patch("urllib.request.urlopen", _fake_urlopen(ALL, calls)):
            voice_stack.synthesize_piper_http("Hello there.", voice_code="default")
        self.assertEqual(calls[0], {"text": "Hello there."})

    def test_short_phrase_is_cached_per_voice(self):
        calls = []
        with mock.patch("urllib.request.urlopen", _fake_urlopen(ALL, calls)):
            for _ in range(3):
                self.assertEqual(voice_stack.synthesize_piper_http("Thanks, that makes sense.", voice_code="uk-female"), WAV)
            voice_stack.synthesize_piper_http("Thanks, that makes sense.", voice_code="uk-male")
        self.assertEqual(len(calls), 2)  # one per voice

    def test_long_text_is_not_cached(self):
        calls = []
        long_text = "word " * (piper_voices.MAX_CACHED_CHARS // 5 + 5)
        with mock.patch("urllib.request.urlopen", _fake_urlopen(ALL, calls)):
            voice_stack.synthesize_piper_http(long_text, voice_code="uk-female")
            voice_stack.synthesize_piper_http(long_text, voice_code="uk-female")
        self.assertEqual(len(calls), 2)

    def test_cache_is_bounded(self):
        with mock.patch.object(piper_voices, "MAX_CACHE_ENTRIES", 3):
            for i in range(10):
                piper_voices.cache_put({"text": f"phrase {i}"}, "u", WAV)
        self.assertEqual(len(piper_voices._AUDIO_CACHE), 3)
        self.assertEqual(piper_voices._AUDIO_BYTES[0], 3 * len(WAV))

    def test_non_wav_reply_is_not_cached(self):
        def fake(req, timeout=None):
            return _Resp(b"<html>500</html>" if not (req if isinstance(req, str) else req.full_url).endswith("/voices") else b"{}")

        with mock.patch("urllib.request.urlopen", fake):
            self.assertIsNone(voice_stack.synthesize_piper_http("Hello.", voice_code="uk-female"))
        self.assertEqual(len(piper_voices._AUDIO_CACHE), 0)


class WhisperModelIdTests(SimpleTestCase):
    def test_size_names_expand_to_the_server_model_id(self):
        self.assertEqual(voice_stack._whisper_model_id("small"), "Systran/faster-whisper-small")
        self.assertEqual(voice_stack._whisper_model_id("tiny.en"), "Systran/faster-whisper-tiny.en")

    def test_full_ids_pass_through(self):
        self.assertEqual(voice_stack._whisper_model_id("Systran/faster-whisper-base"), "Systran/faster-whisper-base")
        self.assertEqual(voice_stack._whisper_model_id("whisper-1"), "whisper-1")


class SttConfigSegmentedTests(SimpleTestCase):
    def test_segmented_stt_for_whisper_engines(self):
        from apps.interviews.services import stt_service

        base = {k: v for k, v in os.environ.items() if k not in ("FIXITLAB_FASTER_WHISPER_URL", "FIXITLAB_INDIC_WHISPER_URL")}
        with mock.patch.object(stt_service, "_local_ready", return_value=False):
            with mock.patch.dict(os.environ, base, clear=True):
                self.assertFalse(stt_service.stt_config_for_frontend()["segmented_stt"])
            with mock.patch.dict(os.environ, {**base, "FIXITLAB_FASTER_WHISPER_URL": "http://w:8000"}, clear=True):
                self.assertTrue(stt_service.stt_config_for_frontend()["segmented_stt"])
        # The on-device engine decodes pieces too: their words say whether the answer is finished.
        with mock.patch.object(stt_service, "_local_ready", return_value=True), mock.patch.dict(os.environ, base, clear=True):
            self.assertTrue(stt_service.stt_config_for_frontend()["segmented_stt"])


class WhisperTimeoutTests(SimpleTestCase):
    def test_timeout_default_override_and_bounds(self):
        base = {k: v for k, v in os.environ.items() if k != "FIXITLAB_FASTER_WHISPER_TIMEOUT"}
        with mock.patch.dict(os.environ, base, clear=True):
            self.assertEqual(voice_stack._whisper_timeout(), 30.0)
        for raw, want in (("12", 12.0), ("1", 5.0), ("9999", 120.0), ("abc", 30.0)):
            with mock.patch.dict(os.environ, {**base, "FIXITLAB_FASTER_WHISPER_TIMEOUT": raw}, clear=True):
                self.assertEqual(voice_stack._whisper_timeout(), want)

    def test_timeout_reaches_the_request(self):
        base = {k: v for k, v in os.environ.items() if not k.startswith("FIXITLAB_FASTER")}
        env = {**base, "FIXITLAB_FASTER_WHISPER_URL": "http://w:8000", "FIXITLAB_FASTER_WHISPER_API": "openai",
               "FIXITLAB_FASTER_WHISPER_TIMEOUT": "17"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(voice_stack, "_post_multipart_transcription", return_value={"text": "hi"}) as post:
            voice_stack.transcribe_faster_whisper(b"RIFFxxxxWAVE", prompt="")
        self.assertEqual(post.call_args.kwargs["timeout"], 17.0)
        self.assertEqual(post.call_args.kwargs["model"], "Systran/faster-whisper-small")


class PiperBreakerTests(SimpleTestCase):
    def setUp(self):
        piper_voices.reset_voice_cache()
        voice_stack.reset_piper_breaker()
        self.addCleanup(piper_voices.reset_voice_cache)
        self.addCleanup(voice_stack.reset_piper_breaker)
        p = mock.patch.dict(os.environ, {"FIXITLAB_PIPER_URL": "http://piper:5000"})
        p.start()
        self.addCleanup(p.stop)

    def test_dead_server_is_skipped_after_three_failures_then_recovers(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("down")) as up:
            for i in range(3):
                self.assertIsNone(voice_stack.synthesize_piper_http(f"line {i}"))
            calls = up.call_count
            self.assertIsNone(voice_stack.synthesize_piper_http("line 4"))
            self.assertEqual(up.call_count, calls)  # breaker open: no request made
        voice_stack.reset_piper_breaker()
        with mock.patch("urllib.request.urlopen", return_value=_Resp(WAV)):
            self.assertEqual(voice_stack.synthesize_piper_http("line 5"), WAV)

    def test_cached_phrase_is_served_even_while_breaker_is_open(self):
        with mock.patch("urllib.request.urlopen", return_value=_Resp(WAV)):
            voice_stack.synthesize_piper_http("Thanks.")
        voice_stack._PIPER_BREAKER["open_until"] = 1e18
        self.assertEqual(voice_stack.synthesize_piper_http("Thanks."), WAV)

    def test_timeout_env_is_bounded(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_PIPER_TIMEOUT": "0.1"}):
            self.assertEqual(voice_stack._piper_timeout(), 2.0)
        with mock.patch.dict(os.environ, {"FIXITLAB_PIPER_TIMEOUT": "x"}):
            self.assertEqual(voice_stack._piper_timeout(), 8.0)
