"""The Indian English voice: the text it is given, and when it is chosen."""

from unittest import mock

from django.test import SimpleTestCase

from apps.interviews.services.speech import indian_english as ie
from apps.interviews.services.speech import packs, store, tts


class TextTest(SimpleTestCase):
    def test_numbers_symbols_and_tool_names_are_written_as_said(self):
        said = ie.normalize("Run kubectl on v1.28: 5% of 2048 MB, via CI/CD & nginx.")
        self.assertEqual(said, "Run cube control on v one point two eight: five percent of two thousand forty eight "
                               "M B, via C I C D and engine x.")
        self.assertNotRegex(said, r"[0-9%&/]")

    def test_every_character_has_an_id_with_blanks_between(self):
        symbols = ["<blank>", "<unk>", "c: ", "c:a", "c:b"]
        self.assertEqual(ie.token_ids("ab☃", symbols), [0, 3, 0, 4, 0, 2, 0])

    def test_long_text_is_split_into_sentences(self):
        parts = ie.chunks(ie.normalize("First one. " + "and then we check, " * 30 + "done?"))
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(len(p) <= 250 for p in parts))


class VoiceChoiceTest(SimpleTestCase):
    def test_english_needs_only_the_indian_voice_and_older_downloads_still_speak(self):
        self.assertEqual(packs.LANGUAGE_PACKS["en"], ["voice-en-in"])
        with mock.patch.object(store, "installed", side_effect=lambda p: p == "voice-en-hi"):
            self.assertTrue(tts.ready("en"))
        with mock.patch.object(store, "installed", side_effect=lambda p: p == "voice-en-in"):
            self.assertTrue(tts.ready("en"))
            self.assertFalse(tts.ready("hi"))
            self.assertFalse(tts.ready("te"))
