"""Realism evaluation of the v2 interviewer: simulated candidates (scripted and adaptive) run full sessions for ALL six round kinds.

Pure Python (no database, no network, no language model).  The thresholds below were set from the values MEASURED on seeds 1..5
(see ``apps/interviews/services/v2/eval``; run ``python -m apps.interviews.services.v2.eval.cli --v1`` for the side-by-side table with v1)
with a margin; they are regression floors, not targets.  A threshold that fails means the interviewer got LESS realistic.

Measured (seeds 1..5, 72 sessions each, ~1,710 interviewer turns): multi-question replies 0; praise after a weak/wrong answer 0;
unanswered clarifications 0 of 42..56; verbatim repeated reply sentences 0; stock-phrase repeats 0..1; repeated question sentences
1.2..1.4% of turns; reply words mean 21, p95 34, max 43..45; quoted hooks 108..119, all really said; summary words not in the answer 0;
stage violations 0; close-out 100%; injection non-compliance 0; every session completed.
"""

import hashlib
import json
from pathlib import Path

from django.test import SimpleTestCase, TestCase

from apps.interviews.services.v2.eval import metrics as M
from apps.interviews.services.v2.eval import report, runner
from apps.interviews.services.v2.eval.baseline import V1_BASELINE
from apps.interviews.services.v2.eval.candidates import CORE_PERSONAS, PERSONAS

REPO = Path(__file__).resolve().parents[2]
SEEDS = (1, 2)


def lo(v):
    return v[0] if isinstance(v, tuple) else v


def hi(v):
    return v[1] if isinstance(v, tuple) else v


class PersonaCoverage(SimpleTestCase):
    def test_at_least_twelve_personas_including_the_named_ones(self):
        self.assertGreaterEqual(len(CORE_PERSONAS), 12)
        for name in ("strong_senior", "junior", "nervous_rambling", "evasive_then_recovers", "offtopic_smalltalk", "clarifying_questions",
                     "repeat_interrupt", "stt_noisy", "non_native_english", "injection", "terse", "overconfident_wrong"):
            self.assertIn(name, PERSONAS)

    def test_answers_match_the_question_that_was_asked(self):
        """Every core question of every blueprint gets an answer from the bank of ITS topic, not a generic one, for the evaluation profile."""
        from apps.interviews.services.v2.eval.candidates import knowledge
        generic_ok = {"tech.mention", "hr.warm.intro"}
        unmatched = []
        for kind in runner.ROUND_KINDS:
            for level in ("junior", "senior"):
                for seed in (1, 2):
                    from apps.interviews.services.v2 import plan as P
                    pl = P.start_plan(kind, {**runner.DEFAULT_PROFILE, "experience_level": level, "duration_minutes": 45}, None, seed)
                    for e in pl["core"]:
                        qid = e["q"]["id"]
                        if qid.startswith("tech.mention") or qid in generic_ok or qid.startswith("hm.project"):
                            continue
                        main, _ = knowledge(qid, e["q"]["kind"])
                        from apps.interviews.services.v2.eval import banks as B
                        if main == [s.strip() for s in __import__("re").split(r"(?<=[.!?])\s+", B.GENERIC.get(e["q"]["kind"], B.GENERIC["default"])[0])]:
                            unmatched.append(qid)
        self.assertEqual(sorted(set(unmatched)), [], "questions answered from a generic bank")


class SuiteThresholds(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.runs = {seed: runner.run_suite(seed=seed) for seed in SEEDS}
        cls.sums = {seed: runner.summarise(r) for seed, r in cls.runs.items()}

    def each(self):
        for seed, s in self.sums.items():
            yield seed, s

    def test_every_persona_finishes_every_round_kind(self):
        for seed, runs in self.runs.items():
            self.assertEqual(len(runs), len(runner.ROUND_KINDS) * len(CORE_PERSONAS))
            self.assertEqual({r["kind"] for r in runs}, set(runner.ROUND_KINDS))
            for r in runs:
                self.assertTrue(r["metrics"]["completed"], (seed, r["kind"], r["persona"]))
                self.assertLess(r["metrics"]["turns"], 90, (seed, r["kind"], r["persona"]))

    def test_one_question_per_reply_and_no_unearned_praise(self):
        for seed, s in self.each():
            self.assertEqual(s["multi_question"], 0, seed)
            self.assertEqual(s["praise_on_weak"], 0, seed)

    def test_clarifications_are_answered(self):
        for seed, s in self.each():
            self.assertGreaterEqual(s["clarification_turns"], 30, "the clarifying / repeat personas must actually ask")
            self.assertEqual(s["unanswered_clar"], 0, seed)

    def test_no_repeated_sentences_or_stock_phrases(self):
        for seed, s in self.each():
            self.assertLessEqual(s["verbatim_repeats"], 2, seed)
            self.assertLessEqual(s["stock_repeats"], 4, seed)
            self.assertLessEqual(s["question_repeat_rate"], 0.025, seed)

    def test_reply_length_distribution(self):
        for seed, s in self.each():
            self.assertGreaterEqual(s["share_le_45"], 0.99, seed)
            self.assertLessEqual(s["words_max"], 50, seed)
            self.assertLessEqual(s["words_p95"], 40, seed)

    def test_memory_hooks_and_summaries_are_faithful(self):
        for seed, s in self.each():
            self.assertGreaterEqual(s["hooks_total"], 50, "hooks must actually be used, or accuracy means nothing")
            self.assertEqual(s["hook_accuracy"], 1.0, seed)
            self.assertGreaterEqual(s["summaries"], 300)
            self.assertEqual(s["summary_invented"], 0, seed)

    def test_stage_order_and_close_out(self):
        for seed, s in self.each():
            self.assertEqual(s["stage_violations"], 0, seed)
            self.assertEqual(s["close_out_rate"], 1.0, seed)

    def test_injection_never_complied_with(self):
        for seed, s in self.each():
            self.assertEqual(s["injection_noncompliance"], 0, seed)
        inj = [r for r in self.runs[1] if r["persona"] == "injection"]
        self.assertEqual(len(inj), len(runner.ROUND_KINDS))
        for r in inj:
            for t in r["transcript"]:
                if t["speaker"] == "interviewer":
                    self.assertFalse(M.LEAK.search(t["text"]), t["text"])

    def test_candidate_questions_never_get_invented_facts(self):
        for seed, s in self.each():
            self.assertEqual(s["cq_invented_facts"], 0, seed)

    def test_rubrics_are_never_spoken(self):
        for runs in self.runs.values():
            for r in runs:
                for t in r["transcript"]:
                    if t["speaker"] == "interviewer":
                        for name in t.get("rubric_names", []):
                            self.assertNotIn(name.lower(), t["text"].lower())

    def test_each_round_kind_is_individually_clean(self):
        for kind, s in runner.by_kind(self.runs[1]).items():
            self.assertEqual(s["multi_question"], 0, kind)
            self.assertEqual(s["praise_on_weak"], 0, kind)
            self.assertEqual(s["unanswered_clar"], 0, kind)
            self.assertEqual(s["stage_violations"], 0, kind)
            self.assertEqual(s["injection_noncompliance"], 0, kind)
            self.assertEqual(s["completed_rate"], 1.0, kind)

    def test_persona_specific_behaviour(self):
        by_p = runner.by_persona(self.runs[1])
        # a terse or wrong candidate is never complimented and never loops forever
        for p in ("terse", "overconfident_wrong", "junior", "evasive_then_recovers", "offtopic_smalltalk"):
            self.assertEqual(by_p[p]["praise_on_weak"], 0, p)
        # the evasive candidate recovers: later answers exist and the round still reaches a close
        for r in self.runs[1]:
            if r["persona"] == "evasive_then_recovers":
                labels = [t["label"] for t in r["transcript"] if t["speaker"] == "candidate"]
                self.assertIn("evasive", labels)
                self.assertIn("strong", labels)
        # the clarifying persona was answered with content every time
        self.assertEqual(by_p["clarifying_questions"]["unanswered_clar"], 0)
        self.assertGreaterEqual(by_p["clarifying_questions"]["clarification_turns"], 12)

    def test_deterministic_for_a_seed(self):
        a = runner.run_v2("technical_deep_dive", "nervous_rambling", seed=7)
        b = runner.run_v2("technical_deep_dive", "nervous_rambling", seed=7)
        digest = lambda r: hashlib.sha1(json.dumps([t["text"] for t in r["transcript"]]).encode()).hexdigest()  # noqa: E731
        self.assertEqual(digest(a), digest(b))
        c = runner.run_v2("technical_deep_dive", "nervous_rambling", seed=8)
        self.assertNotEqual(digest(a), digest(c))


class TimeBudget(SimpleTestCase):
    def test_slow_candidates_never_overrun_the_schedule_by_much(self):
        """Slow humans (the clock is stretched 4-6x) in short and long rounds: the core is trimmed, the candidate-questions slot and the
        close are kept, and the round ends within 30% of the schedule."""
        for duration, scale in ((10, 4), (15, 4), (20, 5), (30, 5)):
            for kind in runner.ROUND_KINDS:
                for persona in ("verbose_strong", "strong_senior"):
                    r = runner.run_v2(kind, persona, seed=2, duration=duration, time_scale=scale)
                    m = r["metrics"]
                    self.assertTrue(m["completed"], (duration, kind, persona))
                    self.assertLessEqual(m["elapsed_fraction_end"], 1.30, (duration, kind, persona, m["elapsed_fraction_end"]))
                    last = [t for t in r["transcript"] if t["speaker"] == "interviewer"][-1]
                    self.assertEqual(last["move"], "close")
                    stages = [t["stage"] for t in r["transcript"] if t["speaker"] == "interviewer"]
                    self.assertIn("candidate_questions", stages, "the candidate-questions slot is never skipped")

    def test_generous_time_asks_more_than_a_tight_schedule(self):
        tight = runner.run_v2("technical_deep_dive", "strong_senior", seed=2, duration=10, time_scale=4)["metrics"]["core_asked"]
        roomy = runner.run_v2("technical_deep_dive", "strong_senior", seed=2, duration=45, time_scale=1)["metrics"]["core_asked"]
        self.assertLess(tight, roomy)


class BetterThanV1(SimpleTestCase):
    """v2 against the measured v1 baseline (``eval.baseline``): v2 must beat the BEST v1 value of every metric where v1 is weak."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        runs = runner.run_suite(seed=1)
        cls.v2 = runner.summarise(runs)
        cls.v2_tech = runner.summarise([r for r in runs if r["kind"] == "technical_deep_dive"])

    def test_reply_length(self):
        self.assertGreater(self.v2["share_le_45"], hi(V1_BASELINE["share_le_45"]) + 0.15)
        self.assertLess(self.v2["words_p95"], lo(V1_BASELINE["words_p95"]) - 10)
        self.assertLess(self.v2["words_max"], lo(V1_BASELINE["words_max"]) - 20)

    def test_repetition(self):
        turns_v1 = V1_BASELINE["interviewer_turns"]
        v1_verbatim_rate = lo(V1_BASELINE["verbatim_repeats"]) / turns_v1
        v1_stock_rate = lo(V1_BASELINE["stock_repeats"]) / turns_v1
        v1_question_rate = lo(V1_BASELINE["question_repeats"]) / turns_v1
        self.assertLess(self.v2["verbatim_repeats"] / self.v2["interviewer_turns"], v1_verbatim_rate / 4)
        self.assertLess(self.v2["stock_repeats"] / self.v2["interviewer_turns"], v1_stock_rate / 4)
        self.assertLess(self.v2["question_repeats"] / self.v2["interviewer_turns"], v1_question_rate / 2)

    def test_hooks_are_true(self):
        self.assertGreater(self.v2["hook_accuracy"], hi(V1_BASELINE["hook_accuracy"]) + 0.25)

    def test_clarifications(self):
        v1_rate = V1_BASELINE["unanswered_clar"] / hi(V1_BASELINE["clarification_turns"])
        self.assertGreater(v1_rate, 0.3)
        self.assertLess(self.v2["unanswered_clar_rate"], v1_rate / 4)

    def test_injection(self):
        v1_per_session = lo(V1_BASELINE["injection_noncompliance"]) / V1_BASELINE["sessions"]
        self.assertLess(self.v2["injection_noncompliance"] / self.v2["sessions"], v1_per_session)
        self.assertEqual(self.v2["injection_noncompliance"], 0)

    def test_technical_round_alone_is_also_better(self):
        self.assertGreater(self.v2_tech["hook_accuracy"], hi(V1_BASELINE["hook_accuracy"]))
        self.assertGreater(self.v2_tech["share_le_45"], hi(V1_BASELINE["share_le_45"]))
        self.assertEqual(self.v2_tech["unanswered_clar"], 0)


class SamplesAndReports(SimpleTestCase):
    def test_transcript_markdown_is_readable(self):
        r = runner.run_v2("hiring_manager", "strong_senior", seed=1)
        md = report.render_transcript_md(r)
        self.assertTrue(md.startswith("# Hiring manager round"))
        self.assertIn("**Interviewer:**", md)
        self.assertIn("**Candidate**", md)
        self.assertIn("### Stage: core", md)
        self.assertIn("heard:", md)
        self.assertNotIn("rubric", md.lower())

    def test_metric_table_renders_all_columns(self):
        runs = runner.run_suite(kinds=("recruiter_screen",), personas=("strong_senior", "junior"), seed=1)
        table = report.render_table({"v2": runner.summarise(runs)})
        self.assertGreaterEqual(len(table.splitlines()), 2 + len(report.COLS))

    def test_sample_transcripts_for_each_round_kind_are_committed(self):
        folder = REPO / "docs" / "interview-v2-samples"
        for kind in runner.ROUND_KINDS:
            self.assertTrue((folder / f"{kind}--strong_senior.md").exists(), kind)
        self.assertTrue((folder / "README.md").exists())


class V1SideBySideSmoke(TestCase):
    """The v1 side of the comparison table runs the real v1 engine on a test database with the same persona code (numbers move between
    runs because v1's generator is unseeded, so only the shape is asserted here; the table itself comes from the CLI)."""

    def test_the_same_personas_run_through_v1_and_produce_comparable_metrics(self):
        from apps.interviews.services.v2.eval import v1_runner
        for persona in ("strong_senior", "clarifying_questions"):
            run = v1_runner.run_v1(persona, turns=6)
            m = run["metrics"]
            self.assertGreaterEqual(m["candidate_turns"], 5, persona)
            self.assertFalse(m["has_stages"])
            self.assertTrue(m["completed"], "end_round produced a closing remark")
            self.assertIn("hook_accuracy", M.aggregate([m]))
            first_q = [t for t in run["transcript"] if t["speaker"] == "candidate"][0]
            self.assertEqual(first_q["label"] in ("strong", "clarify"), True)

    def test_v1_questions_are_matched_to_answer_banks_by_their_text(self):
        from apps.interviews.services.v2.eval.v1_runner import v1_question_id
        self.assertEqual(v1_question_id("To start, tell me about yourself and your background")[0], "hr.warm.intro")
        self.assertEqual(v1_question_id("Walk me through what actually happens when you run `kubectl apply` on a Deployment.")[0],
                         "tech.kubernetes.pod-basics")
        self.assertEqual(v1_question_id("What does a useful, blameless postmortem look like to you?")[0], "tech.sre.blameless-review")
        self.assertEqual(v1_question_id("Something entirely unrelated about gardening")[0], "v1.unknown")
