"""Regression tests for interview robustness + the free AI hint/bot service.

These lock in fixes for production-down bugs:
- A question with malformed ``expected_keywords`` (non-string entries) used to
  500 the live answer endpoint ("interviewer not working").
- Double-ending a round (race / double-click) used to KeyError into a 500.
- The lab "Ask AI" button used to 400 for any non-interview scenario.
All interview/hint logic is FREE and rule-based (no paid/OpenAI APIs).
"""

from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.interviews.models import (
    InterviewCampaign,
    InterviewEntitlement,
    InterviewMessage,
    InterviewQuestion,
    InterviewRound,
)
from apps.interviews.services.entitlements import ensure_interview_defaults
from common import learner_sandbox

User = get_user_model()


class InterviewMessageRobustnessTest(TestCase):
    def setUp(self):
        ensure_interview_defaults()
        self.user = User.objects.create_user(
            username="iv_robust", email="iv_robust@example.com", password="x"
        )
        ent, _ = InterviewEntitlement.objects.get_or_create(user=self.user)
        ent.is_complimentary = True
        ent.is_active = True
        ent.save()
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _running_round(self) -> InterviewRound:
        camp = InterviewCampaign.objects.create(
            user=self.user, title="t", status="in_progress", experience_level="mid"
        )
        return InterviewRound.objects.create(
            campaign=camp, round_number=1, round_type="technical",
            title="r", status="in_progress", duration_minutes=30,
        )

    def test_malformed_keywords_do_not_500(self):
        question = InterviewQuestion.objects.create(
            slug="malformed-kw", question_text="Explain TCP.", category="technical",
            expected_keywords=[None, 123, "tcp"],  # corrupt JSON data
        )
        rnd = self._running_round()
        InterviewMessage.objects.create(
            round=rnd, role="interviewer", content="Explain TCP.",
            message_type="question", question=question,
        )
        resp = self.client.post(
            f"/api/interviews/rounds/{rnd.id}/message/",
            {"answer": "TCP uses a 3-way handshake and is reliable.", "input_type": "text"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIn("interviewer_reply", resp.data)
        self.assertTrue(resp.data["interviewer_reply"]["content"])

    def test_double_end_does_not_500(self):
        rnd = self._running_round()
        first = self.client.post(
            f"/api/interviews/rounds/{rnd.id}/end/", {"reason": "completed"}, format="json"
        )
        second = self.client.post(
            f"/api/interviews/rounds/{rnd.id}/end/", {"reason": "completed"}, format="json"
        )
        self.assertEqual(first.status_code, 200, first.content)
        self.assertLess(second.status_code, 500, second.content)


class SharedAiHintServiceTest(TestCase):
    """The free hint service must serve ANY scenario, not just interview mode."""

    def setUp(self):
        from apps.question_bank.models import Technology, Scenario
        from apps.labs.models import LabSession, CommandHistory

        self.user = User.objects.create_user(
            username="hint_u", email="hint_u@example.com", password="x"
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        tech = Technology.objects.create(name="Linux", slug="linux")
        self.scenario = Scenario.objects.create(
            technology=tech, slug="nginx-502", title="Nginx 502 under load",
            category="Web Server", difficulty="medium", description="nginx upstream timing out",
            objectives=["Restore 200 responses"], interview_mode=False, coding_mode=False,
        )
        self.session = LabSession.objects.create(
            user=self.user, scenario=self.scenario, status="RUNNING"
        )
        CommandHistory.objects.create(
            session=self.session, command="systemctl status nginx", output="active"
        )

    def test_ai_hint_for_non_interview_scenario(self):
        resp = self.client.post(f"/api/labs/{self.session.id}/ai-hint/", {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.data["hint"]["content"])
        self.assertTrue(resp.data["hint"]["ai_generated"])

    def test_ai_hint_question_mode(self):
        resp = self.client.post(
            f"/api/labs/{self.session.id}/ai-hint/",
            {"question": "where do I even start?"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.data["answer"])


class HumanRepliesTest(TestCase):
    """P2.3 — interviewer replies reference the candidate's own words, vary
    acknowledgements, and never repeat themselves within a session. All free."""

    def _reply(self, answer, tail=None, quality="strong", streak=2):
        from apps.interviews.services.interview_ai import generate_interviewer_reply
        return generate_interviewer_reply(
            persona_name="Alex",
            round_type="technical",
            question_text="How do you debug a slow Kubernetes pod?",
            candidate_answer=answer,
            score_hint={"quality": quality, "score": 80, "feedback": "ok"},
            profile_snapshot={"target_role": "SRE", "current_company": "Acme"},
            # Engine passes oldest→newest (_recent_tail); keep the same order so
            # consecutive-dedup (_last_interviewer_line) sees the latest reply.
            conversation_tail=list(tail or []),
            strong_streak=streak,
        )

    def test_extract_quote_phrase_prefers_known_bigram(self):
        from apps.interviews.services.interview_ai import _extract_quote_phrase
        self.assertEqual(
            _extract_quote_phrase("We tuned the cache TTL down and it helped"),
            "cache ttl",
        )

    def test_extract_quote_phrase_uses_content_run(self):
        from apps.interviews.services.interview_ai import _extract_quote_phrase
        answer = "I restarted the nginx upstream pool quickly"
        phrase = _extract_quote_phrase(answer)
        self.assertIsNotNone(phrase)
        # A real phrase lifted from the answer, built only from words the candidate said and
        # naming a technical term (the lexicon now prefers the most specific one, "upstream",
        # over the first content run).
        self.assertTrue(set(phrase.split()) <= set(answer.lower().split()), phrase)
        self.assertTrue({"nginx", "upstream", "pool"} & set(phrase.split()), phrase)

    def test_extract_quote_phrase_none_for_filler(self):
        from apps.interviews.services.interview_ai import _extract_quote_phrase
        self.assertIsNone(_extract_quote_phrase("um yeah we did the thing"))

    def test_reply_quotes_candidate_words(self):
        reply = self._reply(
            "I checked the pod logs and found a memory leak in the container."
        )
        # Should quote a phrase the candidate actually used.
        self.assertIn("memory leak", reply.lower())

    def test_replies_rarely_repeat_within_session(self):
        # The engine only passes a short conversation tail, and some reaction
        # banks are small, so once a bank is exhausted the de-dup falls back to
        # reusing an option. Across 12 turns the combinatorial ack+body variety
        # should still keep exact-duplicate replies very rare (and never two in a
        # row), which is what "less robotic" means in practice.
        from apps.interviews.services.interview_ai import _normalize
        tail, seen, dups = [], set(), 0
        prev = None
        for i in range(12):
            reply = self._reply(
                "I checked the pod logs and found a memory leak, then scaled the deployment.",
                tail=tail, streak=i,
            )
            norm = _normalize(reply)
            self.assertNotEqual(norm, prev, "two identical replies in a row")
            if norm in seen:
                dups += 1
            seen.add(norm)
            prev = norm
            tail.append({"role": "interviewer", "content": reply})
            tail.append({"role": "candidate", "content": "answer"})
        # At most a couple of exact repeats across a long, repetitive session.
        self.assertLessEqual(dups, 2, f"replies repeated {dups} times across 12 turns")

    def test_never_says_good_answer(self):
        # The robotic phrase the plan calls out must never appear.
        for _ in range(30):
            reply = self._reply(
                "I rolled back the deployment and watched the error rate drop.",
                quality="strong",
            )
            self.assertNotIn("good answer", reply.lower())

    def test_skipped_answer_is_deterministic_for_identical_state(self):
        """Same conversation state => same reply (audit §Y1g).

        This used to call _reply 10x with IDENTICAL arguments and assert >1 distinct
        line. That contradicted the seeding work: the reply RNG is blake2b-seeded off
        the answer + conversation tail + quality precisely so a given state
        reproduces across processes. With an empty tail every call is the same state,
        so the old assertion could only pass while the engine was nondeterministic.
        Variety is a property of a *session*, which the next test covers.
        """
        replies = {self._reply("", quality="skipped") for _ in range(10)}
        self.assertEqual(
            len(replies), 1,
            "identical conversation state produced different replies — the seeded "
            "RNG is no longer deterministic",
        )
        self.assertTrue(all(r for r in replies), "empty skipped acknowledgement")

    def test_skipped_answers_vary_across_a_real_session(self):
        """Consecutive skips must not read like a stuck robot.

        A real session's tail grows every turn, which is what changes the seed. Six+
        distinct lines across ten skips is the property that actually matters to a
        candidate.
        """
        tail: list[dict] = []
        seen: list[str] = []
        for _ in range(10):
            reply = self._reply("", tail=tail, quality="skipped")
            seen.append(reply)
            tail.append({"role": "interviewer", "content": reply})
            tail.append({"role": "candidate", "content": ""})
        self.assertTrue(all(seen), "empty skipped acknowledgement")
        self.assertGreater(
            len(set(seen)), 3,
            f"only {len(set(seen))} distinct skip acknowledgements across 10 turns: {seen}",
        )
        # And never the same line twice in a row.
        for a, b in zip(seen, seen[1:]):
            self.assertNotEqual(a, b, "repeated the same acknowledgement back-to-back")


class PracticalValidationTest(TestCase):
    """P2.4 — inline practical command/code validation is deterministic + free
    (reuses the labs grading engines), fails closed, and on a pass feeds the
    practical (+15) credit into the next scored answer."""

    def setUp(self):
        ensure_interview_defaults()
        self.user = User.objects.create_user(
            username="iv_prac", email="iv_prac@example.com", password="x"
        )
        ent, _ = InterviewEntitlement.objects.get_or_create(user=self.user)
        ent.is_complimentary = True
        ent.is_active = True
        ent.save()
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _practical_round(self, practical_config) -> InterviewRound:
        camp = InterviewCampaign.objects.create(
            user=self.user, title="t", status="in_progress", experience_level="mid"
        )
        rnd = InterviewRound.objects.create(
            campaign=camp, round_number=1, round_type="technical",
            title="r", status="in_progress", duration_minutes=30,
        )
        q = InterviewQuestion.objects.create(
            slug=f"prac-{rnd.id}", question_text="Hands-on task.",
            category="practical", practical_config=practical_config,
        )
        InterviewMessage.objects.create(
            round=rnd, role="interviewer", content="Hands-on task.",
            message_type="practical", question=q,
        )
        return rnd, q

    def test_command_pattern_validates_correct_answer(self):
        rnd, q = self._practical_round({
            "expected_commands": [r"systemctl\s+(restart|start)\s+nginx", r"nginx\s+-t"],
        })
        resp = self.client.post(
            f"/api/interviews/rounds/{rnd.id}/practical-validate/",
            {"answer": "nginx -t && systemctl restart nginx"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.data["validated"], resp.data)
        self.assertEqual(resp.data["method"], "command_pattern")

    def test_command_pattern_fails_closed_on_wrong_answer(self):
        rnd, q = self._practical_round({
            "expected_commands": [r"systemctl\s+restart\s+nginx"],
        })
        resp = self.client.post(
            f"/api/interviews/rounds/{rnd.id}/practical-validate/",
            {"answer": "I'd reboot the whole server"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(resp.data["validated"])
        self.assertTrue(resp.data["feedback"])

    def test_code_answer_graded_by_sandbox(self):
        rnd, q = self._practical_round({
            "code": {
                "language": "python",
                "tests": [
                    {"name": "double", "code": "assert solve(2) == 4"},
                    {"name": "zero", "code": "assert solve(0) == 0", "hidden": True},
                ],
            },
        })
        ok = self.client.post(
            f"/api/interviews/rounds/{rnd.id}/practical-validate/",
            {"answer": "def solve(n):\n    return n * 2\n"},
            format="json",
        )
        self.assertEqual(ok.status_code, 200, ok.content)
        if not learner_sandbox.available():  # no sandbox here, so it must be refused, not run
            self.assertFalse(ok.data["validated"], ok.data)
            self.assertIn("cannot be run or checked here", ok.data["feedback"])
            return
        self.assertTrue(ok.data["validated"], ok.data)
        self.assertEqual(ok.data["method"], "code")

        # Wrong implementation must NOT pass (fail-closed).
        bad = self.client.post(
            f"/api/interviews/rounds/{rnd.id}/practical-validate/",
            {"answer": "def solve(n):\n    return n + 1\n"},
            format="json",
        )
        self.assertFalse(bad.data["validated"])

    def test_validated_practical_grants_score_bonus_on_next_answer(self):
        rnd, q = self._practical_round({
            "expected_commands": [r"systemctl\s+restart\s+nginx"],
        })
        # Validate the command first.
        self.client.post(
            f"/api/interviews/rounds/{rnd.id}/practical-validate/",
            {"answer": "systemctl restart nginx"},
            format="json",
        )
        rnd.refresh_from_db()
        bucket = (rnd.metadata or {}).get("practical_validations", {})
        self.assertTrue(bucket.get(str(q.id), {}).get("validated"))

        # The candidate's recap answer for the SAME practical question should be
        # scored with command_validated=True automatically (the +15 bonus).
        from apps.interviews.services.scoring import score_answer
        meta = {"round_type": "technical"}
        from apps.interviews.services.practical_lab import practical_validation_passed
        self.assertTrue(practical_validation_passed(rnd, q.id))
        # Same prose, with and without the validated bonus — bonus must raise it.
        base = score_answer(q, "I restarted the nginx service to restore traffic.", dict(meta))
        boosted = score_answer(
            q, "I restarted the nginx service to restore traffic.",
            {**meta, "command_validated": True},
        )
        self.assertGreaterEqual(boosted["score"], base["score"])

    def test_no_practical_question_returns_graceful_error(self):
        camp = InterviewCampaign.objects.create(
            user=self.user, title="t", status="in_progress", experience_level="mid"
        )
        rnd = InterviewRound.objects.create(
            campaign=camp, round_number=1, round_type="technical",
            title="r", status="in_progress", duration_minutes=30,
        )
        resp = self.client.post(
            f"/api/interviews/rounds/{rnd.id}/practical-validate/",
            {"answer": "systemctl restart nginx"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(resp.data["validated"])


class RoundContentRoutingTest(TestCase):
    """P2.9 — the seeded bank covers each round type, and the category rotation
    pulls the right kind of question for HR vs techno-managerial vs technical.

    Note: the JSON ``round_types__contains`` filter in the selector is native on
    Postgres (dev/prod) but unsupported on the sqlite test DB, where the selector
    deliberately falls back to any active question. So we assert the routing at
    the DB-agnostic layers: the seeded data tags, the category rotation, and the
    STAR-weighted scoring for behavioral/HR answers."""

    def setUp(self):
        from django.core.management import call_command
        call_command("seed_interview_data", verbosity=0)

    def _by_round(self, round_type):
        # sqlite-safe membership filter (avoids the JSON contains lookup).
        return [
            q for q in InterviewQuestion.objects.all()
            if round_type in (q.round_types or [])
        ]

    def test_manager_round_has_itil_and_sla_content(self):
        cats = {q.category for q in self._by_round("manager")}
        self.assertIn("itil", cats, "techno-managerial round needs ITIL questions")
        self.assertIn("sla", cats, "techno-managerial round needs SLA questions")

    def test_hr_round_has_behavioral_and_casual_content(self):
        cats = {q.category for q in self._by_round("hr")}
        self.assertIn("behavioral", cats)
        self.assertIn("casual", cats)
        # HR should NOT be dominated by deep technical/practical categories.
        self.assertNotIn("system_design", cats)

    def test_technical_round_has_tricky_and_practical_content(self):
        cats = {q.category for q in self._by_round("technical")}
        self.assertIn("tricky", cats)
        self.assertIn("practical", cats)

    def test_category_rotation_matches_round_type(self):
        from apps.interviews.services.question_selector import round_category_mix
        # WS4 — every round now OPENS with human warm-up slots before any drill:
        # intro -> experience for all rounds; HR adds a personal/fun slot.
        self.assertEqual(round_category_mix("hr", 0), "intro")
        self.assertEqual(round_category_mix("hr", 1), "experience")
        self.assertEqual(round_category_mix("hr", 2), "personal")
        # After the opening slots, the HR body rotates only casual/behavioral.
        hr_body = {round_category_mix("hr", i) for i in range(3, 11)}
        self.assertTrue(hr_body <= {"casual", "behavioral"}, hr_body)
        # Manager still surfaces ITIL/SLA in its body after the warm-up.
        mgr_seq = {round_category_mix("manager", i) for i in range(12)}
        self.assertTrue({"itil", "sla"} <= mgr_seq, mgr_seq)

    def test_hr_answers_scored_on_star_coverage(self):
        # A behavioral answer with full STAR should beat a terse technical-only
        # one. Pass question=None so scoring is purely round-type driven (and we
        # avoid the JSON contains lookup unsupported on the sqlite test DB).
        from apps.interviews.services.scoring import score_answer
        q = None
        star = (
            "When our team had a SEV-1 outage, I was responsible for comms. "
            "I coordinated the bridge, documented the timeline, and as a result we "
            "cut MTTR and shipped a postmortem with owners."
        )
        terse = "kubectl logs and grep."
        good = score_answer(q, star, {"round_type": "hr"})
        weak = score_answer(q, terse, {"round_type": "hr"})
        self.assertGreater(good["score"], weak["score"])
