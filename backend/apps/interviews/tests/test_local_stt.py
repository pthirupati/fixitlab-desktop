"""On-device speech-to-text used by the desktop app."""
import io
import wave
from unittest import mock, skipUnless

from django.test import SimpleTestCase, override_settings

from apps.interviews.services import local_whisper, stt_service


def make_wav(seconds=1.0, rate=16000, channels=1, width=2) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(bytes(int(seconds * rate) * channels * width))
    return out.getvalue()


@override_settings(DESKTOP_MODE=True, FIXITLAB_FASTER_WHISPER_URL="")
@mock.patch.object(local_whisper, "available", return_value=True)
class DesktopSpeechRoutingTests(SimpleTestCase):
    def test_config_offers_local_server_stt(self, _):
        config = stt_service.stt_config_for_frontend()
        self.assertEqual(config["stt_provider"], "local_whisper")
        self.assertTrue(config["uses_server_stt"])
        self.assertFalse(config["segmented_stt"])
        self.assertEqual(config["stt_audio_format"], "wav")

    def test_transcript_is_returned(self, _):
        heard = {"text": "um, restart the pod", "confidence": 0.8, "avg_logprob": -0.2,
                 "no_speech_prob": 0.01, "duration": 2.0}
        with mock.patch.object(local_whisper, "transcribe", return_value=heard):
            result = stt_service.transcribe_audio(make_wav(), mime_type="audio/wav")
        self.assertEqual(result["provider"], "local_whisper")
        self.assertEqual(result["filtered_text"], "restart the pod")

    def test_other_languages_are_refused_not_mistranscribed(self, _):
        with mock.patch.object(local_whisper, "transcribe") as engine:
            result = stt_service.transcribe_audio(make_wav(), language="hi")
        self.assertEqual(result["error_code"], "stt_unavailable")
        engine.assert_not_called()

    def test_unreadable_audio_is_an_error_not_a_crash(self, _):
        result = stt_service.transcribe_audio(b"\x1aE\xdf\xa3" + bytes(500), mime_type="audio/webm")
        self.assertEqual(result["error_code"], "stt_unavailable")


class ServerBuildUnaffectedTests(SimpleTestCase):
    @override_settings(DESKTOP_MODE=False, FIXITLAB_FASTER_WHISPER_URL="")
    def test_web_edition_keeps_browser_recognition(self):
        self.assertFalse(stt_service.stt_config_for_frontend()["uses_server_stt"])


class WavDecodingTests(SimpleTestCase):
    def test_stereo_48k_becomes_mono_16k(self):
        audio = local_whisper._decode_wav(make_wav(seconds=2, rate=48000, channels=2))
        self.assertEqual(audio.size, 2 * local_whisper.SAMPLE_RATE)

    def test_eight_bit_and_garbage_are_rejected(self):
        for data in (make_wav(width=1), b"RIFFxxxxWAVE", b"not audio"):
            with self.assertRaises(local_whisper.UnreadableAudio):
                local_whisper._decode_wav(data)


@skipUnless(local_whisper.available(), "speech model not fetched (packaging/fetch_stt_model.py)")
class RealModelTests(SimpleTestCase):
    def test_silence_gives_no_words(self):
        self.assertEqual(local_whisper.transcribe(make_wav(seconds=3))["text"], "")
