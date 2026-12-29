"""One test per interview requirement fixed on the desktop dialogue engine and its speech helpers."""

import uuid
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from apps.interviews.models import InterviewCampaign, InterviewReport, InterviewRound
from apps.interviews.services import engine, tts_service
from apps.interviews.services.campaign_builder import create_campaign_rounds
from apps.interviews.services.dialogue import adapter, brain, content, intents, talk
from apps.interviews.services.speech.sentences import sentences
from apps.interviews.stt_views import _round_hint

# Every technology in the shipped catalog.
CATALOG = (
    "AI Infrastructure Engineering", "AI / ML / LLM & Agents", "Ansible Automation", "AWS Cloud", "Microsoft Azure",
    "Bare Metal & IPMI", "Commvault Backup & Recovery", "Data Science & Analytics", "Database Administration",
    "Physical Data Center (DCIM)", "Dell EMC Unisphere / PowerMax", "DevOps", "DevSecOps Supply Chain", "Docker & Containers",
    "Google Cloud Platform", "GitOps", "NVIDIA GPU & CUDA", "Grafana Observability", "HTML & Web Servers", "Java Development",
    "JavaScript Development", "Kubernetes", "Linux Administration", "MySQL", "NetApp ONTAP Storage", "Networking",
    "Nmap Network Scanning", "Node.js Development", "OpenStack", "OpenTelemetry", "Oracle PeopleSoft", "PostgreSQL",
    "Prometheus Monitoring", "Prompt Engineering & AI Mastery", "Python Development", "React Development", "RHEL Linux",
    "Security", "Service Mesh", "Shell Scripting", "SOC / SIEM Analyst", "SQLite", "Terraform & IaC", "VMware vSphere",
    "Windows Server", "Wireshark Packet Analysis",
)
SCRIPT = {"hi": r"[\u0900-\u097F]", "te": r"[\u0C00-\u0C7F]"}


class IntentTests(SimpleTestCase):
    def test_only_a_whole_utterance_is_a_request(self):
        answers = (
            "I'm not sure, but I would check the logs.", "I was thinking of using df.", "I'd clarify with the team.",
            "Another way is to use rsync.", "I don't follow that naming convention.", "I don't know why, but df shows it full.",
            "One second timeouts cause that.", "Hold on to the old volume.", "मैं pod को दोबारा restart करूँगा",
            "फिर से deploy करूँगा", "నేను మళ్ళీ restart చేస్తాను", "तो मैं logs देखूँगा, नहीं पता तो पूछूँगा",
            "DNS.", "No.", "Use journalctl.", "Port 443", "I have never skipped a rollback.",
        )
        for text in answers:
            self.assertEqual(intents.intent(text), "answer", text)

    def test_requests_in_three_languages(self):
        for expected, texts in {
            "repeat": ("Sorry, can you repeat that?", "Come again?", "Pardon?", "I didn't catch the question.",
                       "क्या आप सवाल दोबारा पूछ सकते हैं?", "माफ़ कीजिए, फिर से बताइए", "ప్రశ్న మళ్ళీ అడగగలరా?"),
            "rephrase": ("Could you ask that another way? I am not sure how to approach it.", "What do you mean?",
                         "I don't understand the question.", "समझ नहीं आया", "क्या मतलब है?", "అర్థం కాలేదు"),
            "think": ("Let me think about it for a moment.", "Give me a minute.", "एक मिनट", "ఒక్క నిమిషం"),
            "unsure": ("I don't know.", "Sorry, no idea about that.", "I'm not sure about this one.", "I have never used Terraform.",
                       "Can we skip this one please?", "पता नहीं", "తెలియదు"),
        }.items():
            for text in texts:
                self.assertEqual(intents.intent(text), expected, text)

    def test_the_rooms_repeat_and_rephrase_buttons_are_recognised(self):
        for text, expected in (("Could you repeat the question, please?", "repeat"), ("क्या आप सवाल दोबारा पूछ सकते हैं?", "repeat"),
                               ("ప్రశ్న మళ్ళీ అడగగలరా?", "repeat"), ("Could you ask that another way? I am not sure how to approach it.", "rephrase"),
                               ("क्या आप सवाल आसान भाषा में पूछ सकते हैं?", "rephrase"), ("ప్రశ్న సులభంగా అడగగలరా?", "rephrase")):
            self.assertEqual(intents.intent(text), expected, text)

    def test_no_means_nothing_to_ask_only_when_that_is_all(self):
        for text in ("No.", "No, thank you.", "That's all from me.", "Nothing else, thanks.", "नहीं, धन्यवाद", "లేదు"):
            self.assertTrue(intents.is_no(text), text)
        for text in ("No, how big is the team?", "Nothing is documented there, is it?", "Thank you."):
            self.assertFalse(intents.is_no(text), text)


class BankTests(SimpleTestCase):
    def test_every_catalog_technology_has_its_own_questions_at_every_level(self):
        for name in CATALOG:
            topics = brain.topics_for([name])
            self.assertTrue(topics, f"{name} only gets the generic questions")
            for lang in ("en", "hi", "te"):
                pool = brain.build_pool(lang=lang, round_type="technical", level=2, tech_names=[name], seed="s", exclude=set())
                specific = [q for q in pool if q["topic"] != "general"]
                self.assertGreaterEqual(len(specific), 4, name)
            levels = {e[1] for t in topics for e in content.TECH[t]}
            self.assertTrue({1, 2} <= levels, name)

    def test_java_is_not_javascript(self):
        self.assertEqual(brain.topics_for(["JavaScript Development"]), ["javascript"])
        self.assertEqual(brain.topics_for(["Java Development"]), ["java"])

    def test_every_question_has_a_plainer_wording_in_its_language(self):
        for entry in [e for es in content.TECH.values() for e in es] + content.GENERIC + content.BEHAVIOURAL:
            for lang in ("en", "hi", "te"):
                plain = brain._simple(entry[0], lang, "Linux")
                self.assertTrue(plain, f"{entry[0]} {lang}")
                self.assertNotEqual(plain, entry[2][lang][0].replace("{tech}", "Linux"))
                if lang != "en":
                    self.assertRegex(plain, SCRIPT[lang])

    def test_the_wider_english_bank_has_plainer_wording_too(self):
        for topic in brain.EN_TRACKS:
            for entry in brain._en_bank(topic):
                self.assertTrue(entry["simple"], entry["id"])
                self.assertNotEqual(entry["simple"], entry["q"])

    def test_short_terms_match_whole_words_only(self):
        self.assertEqual(brain.matched_keywords("Naturally I would stop the topic", ["nat", "top"]), [])
        self.assertEqual(brain.matched_keywords("check the logs and the permissions", ["log", "permission"]), ["log", "permission"])

    def test_a_tool_outside_the_questions_own_terms_is_followed_up(self):
        self.assertEqual(brain.term_to_follow({}, "I would run tcpdump on the host", ["logs"]), "tcpdump")


class SentenceTests(SimpleTestCase):
    def test_dots_inside_words_and_abbreviations_do_not_split(self):
        self.assertEqual(sentences("Use node.js 3.5 here, e.g. for APIs. Then what?"),
                         ["Use node.js 3.5 here, e.g. for APIs.", "Then what?"])


class VoiceGenderTests(SimpleTestCase):
    def test_server_voice_is_a_woman_unless_a_male_voice_was_chosen(self):
        said = []
        with mock.patch.object(tts_service, "_desktop_voices", return_value=["en"]), \
                mock.patch("apps.interviews.services.speech.tts.synthesize", lambda t, language, gender: said.append(gender) or b"x"):
            for code in ("default", "indian-female", "indian-male", "US_F_ZIRA", "US_M_DAVID"):
                tts_service.synthesize("Hello", code)
        self.assertEqual(said, ["f", "f", "m", "f", "m"])


@override_settings(DESKTOP_MODE=True, INTERVIEW_ENGINE="v1", INTERVIEW_DIALOGUE=True)
class RoundTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("req", "req@example.com", "x")
        self.campaign = InterviewCampaign.objects.create(
            user=self.user, title="t", round_count=3,
            profile_snapshot={"primary_technology_name": "Kubernetes", "experience_level": "mid"})
        self.rounds = create_campaign_rounds(self.campaign)

    def start(self, language="en", round_type="technical"):
        round_obj = InterviewRound.objects.get(pk=self.rounds[0].pk)
        round_obj.status, round_obj.language, round_obj.round_type = "ready", language, round_type
        round_obj.save(update_fields=["status", "language", "round_type"])
        return round_obj, engine.start_round(round_obj)

    def say(self, round_obj, text, **meta):
        round_obj.refresh_from_db()
        return engine.submit_answer(round_obj, text, {"input_type": "answer", **meta})

    def test_small_talk_comes_first_and_is_not_scored(self):
        round_obj, started = self.start()
        self.assertIn(started["first_question"].content, talk.LINES["en"]["small_talk"])
        out = self.say(round_obj, "A bit nervous, honestly.")
        self.assertIsNone(out["score"])
        self.assertIn("completely normal", out["reply"])
        self.assertIn("about yourself", out["next_question"].content)

    def test_skipping_the_small_talk_still_reaches_the_introduction(self):
        round_obj, _ = self.start()
        out = self.say(round_obj, "", force_advance=True)
        self.assertIn("about yourself", out["next_question"].content)
        round_obj.refresh_from_db()
        self.assertEqual(round_obj.metadata["dialogue"]["stage"], "warmup")

    def test_english_technical_rounds_never_ask_for_typing(self):
        round_obj, _ = self.start()
        with mock.patch.object(adapter, "_practical_message") as practical:
            for i in range(12):
                out = self.say(round_obj, f"I would check the logs and events for pod number {i} and then roll back.")
                if out["next_question"]:
                    self.assertNotEqual(out["next_question"].message_type, "practical")
        practical.assert_not_called()

    def test_rephrase_gives_plainer_words_not_the_same_sentence(self):
        round_obj, _ = self.start()
        self.say(round_obj, "Good, thanks.")
        question = self.say(round_obj, "I have run clusters for a payments team for four years.")["next_question"].content
        first = self.say(round_obj, "Can you rephrase that?")
        second = self.say(round_obj, "Can you rephrase that?")
        self.assertFalse(first["advanced"] or second["advanced"])
        self.assertNotIn(question, first["reply"])
        self.assertNotEqual(first["reply"], second["reply"])

    def test_candidate_questions_get_an_answer_about_what_was_asked(self):
        round_obj, _ = self.start()
        state = round_obj.metadata["dialogue"]
        for question, expected in (("What is the team like?", "team"), ("When will I hear the result?", "report")):
            round_obj.refresh_from_db()
            state = {**round_obj.metadata["dialogue"], "stage": "candidate_questions", "cq": 0}
            InterviewRound.objects.filter(pk=round_obj.pk).update(metadata={**round_obj.metadata, "dialogue": state})
            self.assertIn(expected, self.say(round_obj, question)["reply"].lower())

    def test_hindi_and_telugu_rounds_speak_and_write_their_own_language(self):
        for language, answer in (("hi", "मैं पहले लॉग्स देखूँगा, फिर पॉड को चेक करूँगा और रोलबैक करूँगा"),
                                 ("te", "ముందుగా లాగ్స్ చూస్తాను, తర్వాత పాడ్ డిస్క్రైబ్ చేసి రోల్‌బ్యాక్ చేస్తాను")):
            with self.subTest(language=language):
                round_obj, started = self.start(language)
                spoken = [started["message"].content, started["first_question"].content]
                for text in (answer, answer + " 1", "अर्थ" if language == "hi" else "అర్థం కాలేదు", answer + " 2"):
                    out = self.say(round_obj, text)
                    spoken.append(out["reply"])
                    if out["score"]:
                        self.assertRegex(out["score"]["feedback"], SCRIPT[language])
                for line in filter(None, spoken):
                    self.assertRegex(line, SCRIPT[language])
                round_obj.refresh_from_db()
                engine.end_round(round_obj)
                report = InterviewReport.objects.get(round=round_obj)
                for line in [report.summary, *report.strengths, *report.improvements]:
                    self.assertRegex(line, SCRIPT[language])
                report.delete()
                InterviewRound.objects.filter(pk=round_obj.pk).update(metadata={})
                round_obj.messages.all().delete()

    def test_recognition_hint_has_the_topic_vocabulary_for_the_owner_only(self):
        round_obj, _ = self.start()
        hint = _round_hint(self.user, str(round_obj.id))
        self.assertIn("Kubernetes", hint)
        self.assertIn("rollback", hint)
        other = get_user_model().objects.create_user("other", "o@example.com", "x")
        self.assertEqual(_round_hint(other, str(round_obj.id)), "")
        self.assertEqual(_round_hint(self.user, "not-an-id"), "")
        self.assertEqual(_round_hint(self.user, str(uuid.uuid4())), "")


class RepeatPhrasingTests(SimpleTestCase):
    """Ordinary ways of asking to hear the question again, in the three interview languages."""

    REPEAT = (
        "Repeat please.", "Can you say the question again?", "Could you please ask that once more?", "Say again?", "Once more, please.",
        "Sorry, what was your question?", "I missed the question.", "Sorry, I couldn't hear you.", "Can I hear that again?",
        "फिर से बोलिए।", "एक बार और बताइए।", "एक बार फिर से पूछिए।", "दोबारा।", "दुबारा बोलिए", "क्या आप दोहरा सकते हैं?",
        "सवाल दोहराइए।", "सवाल रिपीट कर दीजिए।", "प्लीज़ repeat कीजिए", "क्या आप फिर से बता सकते हैं?", "ज़रा फिर से बोलिए",
        "जरा दोबारा बोलिये", "सुनाई नहीं दिया, दोबारा बोलिए।", "आवाज़ नहीं आई।", "आपने क्या कहा?", "कैन यू रिपीट द क्वेश्चन", "वन्स मोर प्लीज़",
        "మళ్ళీ చెప్పండి.", "ఇంకోసారి చెప్పగలరా?", "ఒకసారి మళ్ళీ చెప్పండి", "దయచేసి ప్రశ్న మళ్ళీ చెప్పండి", "మరోసారి చెప్తారా?",
        "ప్రశ్న రిపీట్ చేయండి", "నాకు వినబడలేదు.", "వినిపించడం లేదు", "మీరు ఏమన్నారు?",
    )
    ANSWERS = (
        "फिर मैं logs देखूँगा", "फिर बताऊँगा", "दोबारा deploy करने से पहले test करूँगा", "एक बार और check करूँगा",
        "మళ్ళీ deploy చేస్తాను", "ఇంకోసారి test చేస్తాను", "I would run it again.", "Once more replicas are up I check the logs.",
    )

    def test_requests_to_repeat(self):
        for text in self.REPEAT:
            self.assertEqual(intents.intent(text), "repeat", text)

    def test_answers_that_say_again_are_answers(self):
        for text in self.ANSWERS:
            self.assertEqual(intents.intent(text), "answer", text)

    def test_a_recogniser_that_drops_the_t_still_hears_not_knowing(self):
        for text in ("I don know.", "I don't know much about Kubernetes."):
            self.assertEqual(intents.intent(text), "unsure", text)


class CandidateQuestionTests(SimpleTestCase):
    def test_questions_for_the_interviewer(self):
        for text in ("What does your team work on?", "Sorry, what tools do you use?", "Are you a real person?", "Who are you?",
                     "How did I do?", "Can you tell me about the team?", "आपकी टीम किस पर काम करती है?", "आप कौन हैं?",
                     "మీ టీమ్ దేనిపై పని చేస్తుంది?"):
            self.assertTrue(intents.asks_interviewer(text), text)

    def test_answers_and_questions_about_the_question_are_not(self):
        for text in ("What I would do is ask your team for the logs.", "When the team is paged, I check the logs.",
                     "How we handle it is that the company has a runbook.", "What is the role of a Service?",
                     "Should I check the logs first?", "I would restart the pod.", "मैं आपकी टीम को बताऊँगा कि क्या हुआ"):
            self.assertFalse(intents.asks_interviewer(text), text)


class QuotedTermTests(SimpleTestCase):
    def test_not_knowing_is_never_quoted_back_as_a_term(self):
        from apps.interviews.services.interview_ai import _extract_quote_phrase

        for answer in ("I don't know.", "I don\u2019t know, I am not sure.", "I dont know that, I didn't try it.", "I don know"):
            phrase = _extract_quote_phrase(answer) or ""
            self.assertNotRegex(phrase, r"\b(don|dont|know|didn)\b", answer)

    def test_everyday_words_are_not_said_back(self):
        self.assertTrue({"project", "problem", "production", "team"} <= brain.EVERYDAY)
        self.assertIsNone(brain.term_to_follow({}, "I would describe the events and dig in", ["describe", "events"]))


class SqliteAndOpenStackTests(SimpleTestCase):
    def test_each_gets_only_its_own_questions(self):
        for name, topic in (("SQLite", "sqlite"), ("OpenStack", "openstack")):
            self.assertEqual(brain.topics_for([name]), [topic])
            for lang in ("en", "hi", "te"):
                pool = brain.build_pool(lang=lang, round_type="technical", level=2, tech_names=[name], seed="s", exclude=set())
                self.assertEqual({q["topic"] for q in pool}, {topic})
                self.assertGreaterEqual(len(pool), 7)

    def test_database_servers_are_unchanged(self):
        for name in ("MySQL", "PostgreSQL", "Database Administration", "SQL"):
            self.assertIn("database", brain.topics_for([name]), name)


@override_settings(DESKTOP_MODE=True, INTERVIEW_ENGINE="v1", INTERVIEW_DIALOGUE=True)
class AskedAndRepeatedInARoundTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("ask", "ask@example.com", "x")
        campaign = InterviewCampaign.objects.create(user=user, title="t", round_count=3,
                                                    profile_snapshot={"primary_technology_name": "Kubernetes"})
        self.rounds = create_campaign_rounds(campaign)

    def start(self, language="en"):
        round_obj = InterviewRound.objects.get(pk=self.rounds[0].pk)
        round_obj.status, round_obj.language, round_obj.round_type = "ready", language, "technical"
        round_obj.save(update_fields=["status", "language", "round_type"])
        engine.start_round(round_obj)
        return round_obj

    def say(self, round_obj, text, **meta):
        round_obj.refresh_from_db()
        return engine.submit_answer(round_obj, text, {"input_type": "answer", **meta})

    def test_their_question_is_answered_and_ours_stays(self):
        round_obj = self.start()
        question = self.say(round_obj, "Good, thanks.")["next_question"].content
        for meta in ({}, {"input_type": "question"}):
            out = self.say(round_obj, "What does your team work on?", **meta)
            self.assertFalse(out["advanced"])
            self.assertIsNone(out["score"])
            self.assertIn("practice interviewer", out["reply"])
            self.assertIn(question, out["reply"])

    def test_their_question_during_small_talk_is_answered(self):
        round_obj = self.start()
        out = self.say(round_obj, "What does your team work on?")
        self.assertIn("practice interviewer", out["reply"])
        self.assertIsNotNone(out["next_question"])

    def test_repeat_in_hindi_and_telugu_rounds(self):
        for language, request in (("hi", "एक बार और बताइए"), ("te", "ఇంకోసారి చెప్పగలరా?")):
            with self.subTest(language=language):
                round_obj = self.start(language)
                question = self.say(round_obj, "ठीक" if language == "hi" else "బాగున్నాను")["next_question"].content
                out = self.say(round_obj, request)
                self.assertFalse(out["advanced"])
                self.assertIsNone(out["score"])
                self.assertIn(question, out["reply"])
                InterviewRound.objects.filter(pk=round_obj.pk).update(metadata={})
                round_obj.messages.all().delete()
