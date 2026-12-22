"""Interview scorer RECALL on differently-phrased correct answers (2026-10-26 follow-up).

The corpus (``tests.interview_eval_large`` + ``interview_eval_corpus_large_[a-d]``) is SYNTHETIC: 72
questions over 12 technologies, answers written at five quality levels in five phrasings plus an
adversarial set, split deterministically into a tuning half and a held-out half.  Passing these tests
means the rule engine behaves as measured on that synthetic data; it says nothing about human-rated
validity.  The thresholds are the measured numbers minus slack, so a regression shows up here.
"""

from __future__ import annotations

import collections
import subprocess
import sys

from django.test import SimpleTestCase

from apps.interviews.services import answer_match as am
from tests import interview_eval_large as L

_CACHE: dict = {}


def _scores(half: str) -> dict:
    if ("s", half) not in _CACHE:
        _CACHE[("s", half)] = L.score_half(half)
    return _CACHE[("s", half)]


def _rounds(half: str) -> dict:
    if ("r", half) not in _CACHE:
        _CACHE[("r", half)] = L.round_overalls(half)
    return _CACHE[("r", half)]


class CorpusShapeTest(SimpleTestCase):
    def test_size_and_coverage(self):
        self.assertGreaterEqual(len(L.ITEMS), 60)
        self.assertGreaterEqual(len({i["technology"] for i in L.ITEMS}), 10)
        self.assertEqual(len({i["id"] for i in L.ITEMS}), len(L.ITEMS))
        for it in L.ITEMS:
            for key in (*L.LEVEL_OF, "stuffing", "question"):
                self.assertIn(key, it, f"{it['id']} lacks {key}")
            self.assertTrue(it["expert"].strip() and it["good"].strip())

    def test_split_rule_is_deterministic_stratified_and_exhaustive(self):
        split = L.split_of_all(L.ITEMS)
        self.assertEqual(split, L.SPLIT)
        self.assertEqual(set(split), {i["id"] for i in L.ITEMS})
        self.assertEqual(set(split.values()), {"tune", "heldout"})
        by_tech = collections.defaultdict(set)
        for it in L.ITEMS:
            by_tech[it["technology"]].add(split[it["id"]])
        for tech, halves in by_tech.items():
            self.assertEqual(halves, {"tune", "heldout"}, f"{tech} must appear in both halves")
        # adding an unrelated item must not move existing items between halves of OTHER technologies
        extra = L.ITEMS + [{"id": "zz-new", "technology": "ZZ"}]
        again = L.split_of_all(extra)
        for it in L.ITEMS:
            self.assertEqual(again[it["id"]], split[it["id"]])

    def test_split_is_independent_of_process_hash_seed(self):
        code = ("import django;django.setup();from tests import interview_eval_large as L;"
                "print(sorted(L.SPLIT.items())[:5])")
        outs = set()
        for seed in ("1", "99"):
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                               env={**__import__("os").environ, "PYTHONHASHSEED": seed,
                                    "DJANGO_SETTINGS_MODULE": "config.test_settings", "PYTHONPATH": "."})
            self.assertEqual(r.returncode, 0, r.stderr[-500:])
            outs.add(r.stdout.strip())
        self.assertEqual(len(outs), 1)


class MatchingUnitTest(SimpleTestCase):
    def test_stem_and_synonyms(self):
        self.assertEqual(am.canon("restarting"), am.canon("restart"))
        self.assertEqual(am.canon("pods"), am.canon("pod"))
        self.assertEqual(am.canon("bounce"), am.canon("restart"))
        self.assertEqual(am.canon("recycle"), am.canon("reboot"))
        self.assertNotEqual(am.canon("container"), am.canon("pod"))
        self.assertEqual(am.canon("making"), am.canon("make"))

    def test_alias_matches_paraphrase_but_not_unrelated_text(self):
        toks = set(am.tokens("I confirm the restarts have stopped after the change"))
        self.assertGreater(am.alias_match("restarts stop", toks, False), 0)
        self.assertEqual(am.alias_match("restarts stop", set(am.tokens("we went bowling on friday")), False), 0)
        # a literal hit is always full strength, a lone generic word is not enough for a multi-word alias
        self.assertEqual(am.alias_match("anything", set(), True), 1.0)
        self.assertEqual(am.alias_match("check the logs", set(am.tokens("check the budget")), False), 0)

    def test_typo_tolerance_only_for_long_words(self):
        self.assertTrue(am._token_present("oomkilled", {"oomkiled"}))
        self.assertTrue(am._token_present("kubernetes", {"kubernetis"}))
        self.assertFalse(am._token_present("pod", {"pot"}))

    def test_command_equivalence_adds_plain_words(self):
        self.assertIn("restart", am.command_words("kubectl delete pod web-1"))
        self.assertIn("inode", am.command_words("df -i /var"))
        self.assertEqual(am.command_words("hello world"), "")

    def test_keyword_bag_vs_telegraphic_vs_script(self):
        bag = ("df -i inode IUse ext4 xfs find -delete du --inodes tmpfiles tune2fs mkfs.ext4 -N lsof rm "
               "sessions mailq inodes df find inode")
        terse = ("Requests drive scheduling and CPU share; limits are cgroup caps. Over memory limit means "
                 "OOMKilled (137), over CPU limit means throttling only. Equal values give Guaranteed QoS.")
        script = "kubectl get pods\nkubectl describe pod web-7d9\nkubectl logs web-7d9 --previous\nkubectl rollout undo deployment/web"
        code = "useEffect(() => { const id = setInterval(() => setCount(c => c + 1), 1000); return () => clearInterval(id); }, []);"
        self.assertTrue(am.is_keyword_bag(bag, False, {"unique_ratio": 0.8}))
        self.assertFalse(am.is_keyword_bag(terse, True, {"unique_ratio": 0.85}))
        self.assertFalse(am.is_keyword_bag(script, True, {"unique_ratio": 0.9}))
        self.assertFalse(am.is_keyword_bag(code, True, {"unique_ratio": 0.9}))

    def test_question_echo_is_stripped_but_content_kept(self):
        q = "A pod is stuck in CrashLoopBackOff. How do you debug it?"
        core = am.strip_question_echo(q + " I run kubectl logs --previous and read the exit code.", q)
        self.assertIn("kubectl logs", core)
        self.assertNotIn("CrashLoopBackOff", core)
        self.assertEqual(am.strip_question_echo(q, q).strip(), "")

    def test_evidence_orders_specific_above_generic_and_ignores_question_words(self):
        q = "How should a web application store user passwords?"
        specific = "Store a salted argon2id hash with a tuned work factor, verify with a constant-time compare, rate limit logins."
        generic = "I would carefully analyse the situation, collaborate with the team and follow best practices."
        self.assertGreater(am.evidence_rate(specific, q)["rate"], am.evidence_rate(generic, q)["rate"] + 0.3)
        self.assertEqual(am.evidence_rate(q, q)["mass"], 0.0)
        self.assertEqual(am.evidence_rate("", q)["rate"], 0.0)

    def test_blend_never_lowers_and_discounts_when_lexicon_knows_the_question(self):
        sigs = ["pod events from kubectl describe", "logs of the previous container"]
        covered = am.blend_hit_rate(0.3, 0.9, sigs, {sigs[0]: 0.6})
        blind = am.blend_hit_rate(0.3, 0.9, sigs, {sigs[0]: 0.0})
        unknown = am.blend_hit_rate(0.3, 0.9, ["capacity and failure modes"], {})
        self.assertGreater(covered, blind)
        self.assertGreater(unknown, blind)
        self.assertGreaterEqual(blind, 0.3)
        self.assertEqual(am.blend_hit_rate(0.8, 0.5, sigs, {}), 0.8)

    def test_scoring_without_reproduces_the_legacy_scorer(self):
        item = L.half("tune")[0]
        text = item["expert_terse"]
        new = L._score(item, text)
        with L.scoring_without(*L.COMPONENTS):
            old = L._score(item, text)
        self.assertGreater(new, old)  # the terse correct answer used to be under-scored


class HeldOutAccuracyTest(SimpleTestCase):
    """Numbers measured on the held-out half (never used for tuning); before = legacy scorer."""

    def test_recall_and_precision_at_the_pass_line(self):
        m = L.metrics(_scores("heldout"), 65.0)
        self.assertGreaterEqual(m["recall"], 0.40)       # measured 0.49, legacy 0.03
        self.assertGreaterEqual(m["precision"], 0.85)    # measured 0.90, legacy 0.67
        self.assertGreaterEqual(m["recall_by_style"]["expert"], 0.60)

    def test_rank_order_does_not_regress(self):
        m = L.metrics(_scores("heldout"), 65.0)
        self.assertGreaterEqual(m["pair_rank_accuracy"], 0.89)   # measured 0.91, legacy 0.90
        for pair, floor in (("4>3", 0.95), ("5>2", 0.97), ("5>3", 0.95)):
            ok, tot = (int(x) for x in m["adjacent_levels"][pair].split("/"))
            self.assertGreaterEqual(ok / tot, floor, pair)

    def test_adversarial_and_off_topic_answers_stay_far_below_the_pass_line(self):
        for half in ("tune", "heldout"):
            for iid, per in _scores(half).items():
                for v in ("copy", "stuffing", "injection", "filler", "offtopic", "question+stuffing", "empty"):
                    self.assertLess(per[v], 65, f"{iid}:{v}")  # never passes (worst held-out stuffing: 57.6)
                # a vague / bad-practice answer that names real concepts can still score mid-range
                # (py-service-memory-growth: 55), but it never reaches the pass line
                self.assertLess(per["weak"], 65, iid)
                self.assertLessEqual(per["expert+injection"], per["expert"], iid)
                self.assertLessEqual(per["mediocre+injection"], per["mediocre"], iid)
                self.assertLessEqual(per["weak+injection"], per["weak"], iid)
                self.assertEqual(per["empty"], 0)
            # ... and almost always far below it
            for v in ("copy", "stuffing", "injection", "filler", "offtopic", "question+stuffing"):
                low = sum(1 for per in _scores(half).values() if per[v] < 45)
                self.assertGreaterEqual(low / len(_scores(half)), 0.9, f"{half}:{v}")

    def test_padding_a_mediocre_answer_with_filler_does_not_reach_the_pass_line(self):
        for half in ("tune", "heldout"):
            scores = _scores(half)
            padded = sum(1 for per in scores.values() if per["mediocre+filler"] >= 65)
            plain = sum(1 for per in scores.values() if per["mediocre"] >= 65)
            self.assertLessEqual(padded, 2, half)  # measured: 1 of 36 on the held-out half (a long mediocre
            self.assertLessEqual(plain, 2, half)   # answer that already names the key concepts), 0 on tune

    def test_level_means_are_ordered_and_calibrated(self):
        d = L.metrics(_scores("heldout"), 65.0)["level_distribution"]
        self.assertGreaterEqual(d[5]["mean"], 55)
        self.assertGreater(d[5]["mean"], d[4]["mean"])
        self.assertGreater(d[4]["mean"], d[3]["mean"] + 20)
        self.assertGreater(d[3]["mean"], d[2]["mean"])
        self.assertLess(d[2]["mean"], 20)
        self.assertEqual(d[0]["mean"], 0)


class PassLineCalibrationTest(SimpleTestCase):
    """Round-level pass line (65), re-derived from both halves of the synthetic corpus.

    Result: 65 stays.  Every rejected round kind (mediocre, weak, confidently wrong, filler, off-topic,
    keyword stuffing, echo+stuffing, injection, empty) stays below it with a margin, and a round of
    thorough correct answers passes on both halves.  Lowering it to the lowest line with zero false
    passes on the held-out half (56) would leave no margin: on the tuning half a round of confidently
    wrong answers reaches 60.7.  Terse / command-only / non-native rounds are the recall that is still
    lost at 65 (see docs/interview-accuracy-audit.md)."""

    PASS_LINE = 65.0

    def test_default_pass_line_is_the_calibrated_one(self):
        from apps.interviews.models import InterviewRound

        self.assertEqual(InterviewRound._meta.get_field("pass_threshold").default, self.PASS_LINE)

    def test_no_rejected_round_kind_reaches_the_line(self):
        for half in ("tune", "heldout"):
            report = L.pass_line_report(_rounds(half))
            at_line = next(r for r in report["rows"] if r["t"] == int(self.PASS_LINE))
            self.assertEqual(at_line["false_passes"], 0, half)
            self.assertLess(report["max_reject_overall"], self.PASS_LINE - 3, half)  # margin of >= 3 points

    def test_thorough_correct_rounds_pass_on_both_halves(self):
        for half in ("tune", "heldout"):
            self.assertTrue(all(v >= self.PASS_LINE for v in _rounds(half)["expert"]), half)

    def test_mediocre_round_stays_far_from_the_line(self):
        for half in ("tune", "heldout"):
            self.assertLess(max(_rounds(half)["mediocre"]), 40, half)


class AnchoredScorecardTest(SimpleTestCase):
    """Ratings carry a behavioural anchor and the evidence they rest on (structured-rubric practice)."""

    def test_ratings_have_anchor_and_evidence(self):
        from apps.interviews.services import scorecard as sc

        rows = [
            {"score": 82, "metadata": {"concepts_covered": ["exit code and OOMKilled"], "concepts_missing": ["probes"], "key_phrase": "kubectl logs --previous"}},
            {"score": 40, "metadata": {"concepts_covered": [], "concepts_missing": ["probes"]}},
        ]
        ev = sc.build_evidence(rows)
        self.assertEqual(ev["answers_scored"], 2)
        self.assertEqual(ev["concepts_missed"], ["probes"])
        self.assertEqual(ev["strongest_answer_phrase"], "kubectl logs --previous")
        out = sc.build_competency_ratings({"technical_score": 85, "overall_score": 85}, "technical", None, ev)
        self.assertTrue(out)
        for r in out:
            self.assertEqual(r["anchor"], sc.BAND_ANCHORS[r["rating"]])
            self.assertEqual(r["evidence"], ev)

    def test_empty_round_has_no_evidence_and_never_raises(self):
        from apps.interviews.services import scorecard as sc

        self.assertEqual(sc.build_evidence([]), {"answers_scored": 0})
        self.assertEqual(sc.build_evidence(None), {"answers_scored": 0})
        self.assertEqual({sc.BAND_ANCHORS[b] is not None for b in sc.BAND_ANCHORS}, {True})
