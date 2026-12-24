"""The desktop conversation engine: English, Hindi and Telugu, no repeats, no dead ends."""

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from apps.interviews.models import InterviewCampaign, InterviewRound
from apps.interviews.services import engine
from apps.interviews.services.campaign_builder import create_campaign_rounds
from apps.interviews.services.dialogue import brain, content
from apps.interviews.services.speech import onnx_compat
from apps.interviews.services.speech.terms import speakable, to_latin


@override_settings(DESKTOP_MODE=True, INTERVIEW_ENGINE="v1", INTERVIEW_DIALOGUE=True)
class DialogueRoundTest(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("dlg", "dlg@example.com", "x")
        self.campaign = InterviewCampaign.objects.create(
            user=user, title="t", round_count=3,
            profile_snapshot={"primary_technology_name": "Kubernetes", "experience_level": "mid"})
        self.rounds = create_campaign_rounds(self.campaign)

    def start(self, index=0, language="en"):
        round_obj = InterviewRound.objects.get(pk=self.rounds[index].pk)
        round_obj.status, round_obj.language = "ready", language
        round_obj.save(update_fields=["status", "language"])
        return round_obj, engine.start_round(round_obj)

    def say(self, round_obj, text, **meta):
        round_obj.refresh_from_db()
        return engine.submit_answer(round_obj, text, {"input_type": "answer", **meta})

    def run_to_end(self, round_obj, answer):
        questions, stage = [], ""
        for _ in range(40):
            out = self.say(round_obj, answer)
            stage = out["v2_extra"]["stage"]
            if out["next_question"]:
                questions.append(out["next_question"].content)
            if stage == "done":
                break
        return questions, stage

    def test_each_language_reaches_the_end_without_repeating(self):
        for language, answer in (
            ("en", "I would check the logs and describe the pod, then look at events and resource limits before a rollback."),
            ("hi", "मैं पहले लॉग्स देखूँगा, फिर पॉड को चेक करके इवेंट्स पढ़ूँगा और ज़रूरत हो तो रोलबैक करूँगा"),
            ("te", "ముందుగా లాగ్స్ చూస్తాను, తర్వాత పాడ్ డిస్క్రైబ్ చేసి ఈవెంట్స్ పరిశీలిస్తాను, అవసరమైతే రోల్‌బ్యాక్ చేస్తాను"),
        ):
            with self.subTest(language=language):
                round_obj, started = self.start(0, language)
                self.assertIn("first_question", started)
                questions, stage = self.run_to_end(round_obj, answer)
                self.assertEqual(stage, "done")
                self.assertGreaterEqual(len(questions), 3)
                self.assertEqual(len(questions), len(set(questions)))
                if language != "en":
                    script = r"[\u0900-\u097F]" if language == "hi" else r"[\u0C00-\u0C7F]"
                    for q in questions:
                        self.assertRegex(q, script)
                InterviewRound.objects.filter(pk=round_obj.pk).update(status="completed", metadata={})
                round_obj.messages.all().delete()

    def test_repeat_and_thinking_do_not_advance(self):
        round_obj, _ = self.start()
        question = self.say(round_obj, "I run Kubernetes clusters for a payments team and have done so for four years.")["next_question"]
        for text in ("Can you repeat the question?", "Let me think for a moment"):
            out = self.say(round_obj, text)
            self.assertFalse(out["advanced"])
            self.assertIsNone(out["score"])
        self.assertIn(question.content, self.say(round_obj, "please repeat")["reply"])

    def test_skip_and_unclear_audio(self):
        round_obj, _ = self.start()
        self.assertFalse(self.say(round_obj, "", audio_unclear=True)["advanced"])
        self.assertTrue(self.say(round_obj, "", user_skip=True)["skipped"])

    def test_later_round_asks_different_questions(self):
        first, _ = self.start(0)
        self.run_to_end(first, "I would read the logs, check the events and then roll the deployment back safely.")
        first.refresh_from_db()
        InterviewRound.objects.filter(pk=first.pk).update(status="completed")
        second = InterviewRound.objects.get(pk=self.rounds[1].pk)
        second.round_type = "technical"
        second.save(update_fields=["round_type"])
        second, _ = self.start(1)
        self.run_to_end(second, "I would read the logs, check the events and then roll the deployment back safely.")
        second.refresh_from_db()
        self.assertFalse(set(first.metadata["dialogue"]["asked"]) & set(second.metadata["dialogue"]["asked"]))

    def test_ending_early_says_goodbye_in_the_round_language(self):
        round_obj, _ = self.start(0, "te")
        round_obj.refresh_from_db()
        self.assertRegex(engine.end_round(round_obj)["closing_remark"], r"[\u0C00-\u0C7F]")


class DialogueTextTest(TestCase):
    def test_every_question_and_phrase_exists_in_all_languages(self):
        entries = [e for es in content.TECH.values() for e in es] + content.GENERIC + content.BEHAVIOURAL
        self.assertEqual(len({e[0] for e in entries}), len(entries))
        for e in entries:
            self.assertEqual(set(e[2]), {"en", "hi", "te"}, e[0])
        for language in ("hi", "te"):
            self.assertEqual(set(content.PHRASES["en"]) - set(content.PHRASES[language]), {"practical"})

    def test_telugu_voice_gets_no_latin_letters_or_digits(self):
        texts = [t for es in content.TECH.values() for e in es for t in e[2]["te"]]
        texts += [t for e in content.GENERIC for t in e[2]["te"]] + ["AWS Cloud, Priya 45, CrashLoopBackOff, CI/CD"]
        for text in texts:
            self.assertNotRegex(speakable(text, "te"), r"[A-Za-z0-9]")

    def test_transliterated_terms_count_as_keywords(self):
        self.assertIn("kubernetes", to_latin("मैं कुबेरनेटीज़ देखता हूँ"))
        self.assertEqual(brain.matched_keywords("లాగ్స్ చూసి రోల్‌బ్యాక్ చేస్తాను", ["logs", "rollback"]), ["logs", "rollback"])

    def test_model_follow_up_is_filtered(self):
        self.assertEqual(brain.clean_follow_up('"Which metric told you the node was under pressure?"'),
                         "Which metric told you the node was under pressure?")
        for bad in ("Great answer!", "As an AI, what did you do then?", "A? B? Why did it happen that way?", None):
            self.assertIsNone(brain.clean_follow_up(bad))


@override_settings(DESKTOP_MODE=True)
class CameraOptionalTest(TestCase):
    def test_microphone_alone_is_compliant_on_desktop(self):
        user = get_user_model().objects.create_user("cam", "cam@example.com", "x")
        campaign = InterviewCampaign.objects.create(user=user, title="t", round_count=3, profile_snapshot={})
        round_obj = create_campaign_rounds(campaign)[0]
        self.assertEqual(engine.record_av_status(round_obj, True, False)["action"], "ok")
        self.assertEqual(engine.record_av_status(round_obj, False, False)["action"], "warn")


class ConvWeightTest(SimpleTestCase):
    """The int8 recognition models must load on the ONNX Runtime that runs on macOS 13."""

    def test_int8_conv_weights_become_uint8_with_the_same_offsets(self):
        msg = onnx_compat._message
        key = onnx_compat._encode

        def tensor(name, dtype, raw):
            return key(2 << 3) + key(dtype) + msg(8, name) + msg(9, raw)

        node = msg(1, b"x") + msg(1, b"w") + msg(1, b"xz") + msg(1, b"wz") + msg(4, b"ConvInteger")
        graph = (msg(1, node) + msg(5, tensor(b"w", 3, bytes([128, 0, 127])))
                 + msg(5, tensor(b"wz", 3, bytes([0]))) + msg(5, tensor(b"other", 3, bytes([5]))))
        out = onnx_compat.unsigned_conv_weights(msg(7, graph))
        self.assertIn(msg(8, b"w") + key(2 << 3) + key(2) + msg(9, bytes([0, 128, 255])), out)
        self.assertIn(msg(8, b"wz") + key(2 << 3) + key(2) + msg(9, bytes([128])), out)
        self.assertIn(msg(5, tensor(b"other", 3, bytes([5]))), out)


class AnswersAreNotCommandsTests(SimpleTestCase):
    """Short answers that merely contain "repeat", "skip" or "pass" are answers."""

    def test_intent(self):
        from apps.interviews.services.dialogue import brain

        for answer in ("I would repeat the deployment after fixing it.", "I never skip the tests before a release.",
                       "Then I check that the health checks pass."):
            self.assertEqual(brain.intent(answer), "answer", answer)
        self.assertEqual(brain.intent("Could you repeat the question, please?"), "repeat")
        self.assertEqual(brain.intent("Please skip this one."), "unsure")
        self.assertEqual(brain.intent("I don't know."), "unsure")

    def test_follow_up_names_what_was_said_once(self):
        from apps.interviews.services.dialogue import brain

        state = {}
        self.assertEqual(brain.term_to_follow(state, "I would read journalctl for the unit", ["journalctl", "unit"]), "journalctl")
        self.assertIsNone(brain.term_to_follow(state, "journalctl again", ["journalctl"]))
