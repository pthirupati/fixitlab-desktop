"""Interview v2 round plans: stage machine, timing, determinism, rubric privacy, level targeting, end-to-end sessions."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

from apps.interviews.services.v2 import plan as P
from apps.interviews.services.v2.blueprints import BLUEPRINTS, behavioural, hiring_manager, recruiter_screen, system_design, technical_deep_dive
from apps.interviews.services.v2.types import ROUND_KINDS, STAGES, Memory, Move, Understanding, question_from_dict

BACKEND = Path(__file__).resolve().parent.parent
TRACKS = ["linux", "sre", "devops", "kubernetes", "cloud", "networking", "security", "database", "fde", "backend"]
TRACK_PROFILE = {"linux": "RHEL Linux", "sre": "SRE observability", "devops": "Jenkins CI/CD", "kubernetes": "Kubernetes",
                 "cloud": "AWS cloud", "networking": "Cisco network BGP", "security": "DevSecOps security", "database": "PostgreSQL database",
                 "fde": "Forward Deployed Engineer", "backend": "Python backend developer"}


def _profile(level="mid", tech="Kubernetes", minutes=30, **extra):
    d = {"experience_level": level, "primary_technology_name": tech, "duration_minutes": minutes}
    d.update(extra)
    return d


def _u(**kw):
    base = dict(intent="answer", text="x", depth=0.5, specificity=0.5, correctness=0.5)
    base.update(kw)
    return Understanding(**base)


def _all_banks():
    out = []
    out += technical_deep_dive.all_questions()
    out += system_design.all_questions()
    out += behavioural.all_questions()
    out += hiring_manager.all_questions()
    from apps.interviews.services.v2.blueprints import bar_raiser
    out += bar_raiser.all_questions()
    out += [q for q, *_ in recruiter_screen.CORE]
    return out


def _run_to_end(plan, understanding=None, memory=None, clock=None, probes=False):
    """Drive a whole round; returns [(stage, question)].  ``clock`` maps question index -> elapsed fraction."""
    seen = []
    n = 0
    while True:
        frac = clock(n, plan) if clock else None
        q = P.next_question(plan, memory, understanding, elapsed_fraction=frac)
        if q is None:
            break
        seen.append((P.stage(plan), q))
        n += 1
        if probes and P.stage(plan) == "core":
            for _ in range(3):
                pr = P.pick_probe(plan, q, understanding or _u(depth=0.9, specificity=0.9, correctness=0.9))
                if not pr:
                    break
                P.advance(plan, Move(type="probe", question=pr))
                seen.append(("probe", pr))
        if P.stage(plan) == "candidate_questions":
            P.advance(plan, Move(type="answer_candidate_question", stage_after="candidate_questions"))
        assert n < 200, "round never ends"
    return seen


class PlanStructureTests(SimpleTestCase):
    def test_every_kind_runs_the_full_stage_machine(self):
        for kind in ROUND_KINDS:
            with self.subTest(kind=kind):
                plan = P.start_plan(kind, _profile(), None, 7)
                self.assertEqual(P.stage(plan), "opening")
                seen = _run_to_end(plan, _u())
                stages = [s for s, _ in seen]
                order = [STAGES.index(s) for s in stages]
                self.assertEqual(order, sorted(order), "stages must never go backwards")
                self.assertEqual(stages[0], "opening")
                self.assertEqual(seen[0][1].id, "open.greet")
                self.assertEqual(seen[1][1].id, "open.agenda")
                self.assertIn("core", stages)
                self.assertIn("candidate_questions", stages)
                self.assertEqual(stages[-1], "closing")
                self.assertEqual(seen[-1][1].id, "close.thanks")
                self.assertEqual(P.stage(plan), "done")
                self.assertIsNone(P.next_question(plan))
                self.assertIsNone(P.current_question(plan))

    def test_plan_is_json_safe_and_roundtrips(self):
        for kind in ROUND_KINDS:
            plan = P.start_plan(kind, _profile(), {"name": "Asha", "style": "direct"}, "s")
            blob = json.dumps(plan)
            again = json.loads(blob)
            self.assertEqual(again, plan)
            P.next_question(again)
            self.assertEqual(P.current_question(again).id, "open.greet")

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            P.start_plan("coffee_chat", {}, None, 1)

    def test_no_repeated_question_ids_even_with_probes(self):
        for kind in ROUND_KINDS:
            for level in ("junior", "senior"):
                with self.subTest(kind=kind, level=level):
                    plan = P.start_plan(kind, _profile(level, minutes=60), None, 3)
                    seen = _run_to_end(plan, _u(depth=0.9, specificity=0.9, correctness=0.9), probes=True)
                    ids = [q.id for _, q in seen]
                    self.assertEqual(len(ids), len(set(ids)))

    def test_opening_uses_persona_and_duration(self):
        plan = P.start_plan("hiring_manager", _profile(minutes=40), {"name": "Meera", "role_title": "Director", "company": "Acme"}, 1)
        self.assertIn("Meera", P.next_question(plan).text)
        agenda = P.next_question(plan)
        self.assertIn("40 minutes", agenda.text)
        self.assertIn("your questions", agenda.text)

    def test_closing_names_candidate_only_when_given(self):
        a = P.start_plan("behavioural", _profile(candidate_name="Ravi Kumar"), None, 1)
        b = P.start_plan("behavioural", _profile(), None, 1)
        self.assertIn("Ravi", a["lists"]["closing"][1]["text"])
        self.assertNotIn(",", b["lists"]["closing"][1]["text"].split("today")[1][:3])


class TimingTests(SimpleTestCase):
    def _core_ids(self, kind, fraction, level="mid", minutes=30):
        plan = P.start_plan(kind, _profile(level, minutes=minutes), None, 5)
        seen = _run_to_end(plan, _u(), clock=lambda n, p: fraction)
        return [q.id for s, q in seen if s == "core"], [s for s, _ in seen]

    def test_late_start_trims_core_but_keeps_close(self):
        for kind in ROUND_KINDS:
            with self.subTest(kind=kind):
                early, _ = self._core_ids(kind, 0.0)
                late, stages = self._core_ids(kind, 0.7)
                self.assertLess(len(late), len(early))
                self.assertIn("candidate_questions", stages)
                self.assertEqual(stages[-1], "closing")

    def test_past_core_window_goes_straight_to_candidate_questions(self):
        for kind in ROUND_KINDS:
            core, stages = self._core_ids(kind, 0.95)
            self.assertEqual(core, [])
            self.assertEqual(stages[-3:], ["candidate_questions", "closing", "closing"])

    def test_overrun_still_closes_properly(self):
        plan = P.start_plan("technical_deep_dive", _profile(), None, 5)
        seen = _run_to_end(plan, _u(), clock=lambda n, p: 1.3)
        ids = [q.id for _, q in seen]
        self.assertIn("cq.invite", ids)
        self.assertNotIn("cq.more", ids)
        self.assertEqual(ids[-2:], ["close.next_steps", "close.thanks"])

    def test_tier3_questions_are_trimmed_before_tier1(self):
        plan = P.start_plan("system_design", _profile("junior", tech="", minutes=30), None, 2)
        seen = [q.id.split(".")[-1] for s, q in _run_to_end(plan, _u(), clock=lambda n, p: 0.3) if s == "core"]
        self.assertIn("open", seen)
        self.assertIn("failure", seen)
        self.assertNotIn("estimates", seen)

    def test_core_follows_a_realistic_clock(self):
        """With each question costing its estimate, the core finishes inside the core window and the close is reached."""
        for kind in ROUND_KINDS:
            with self.subTest(kind=kind):
                plan = P.start_plan(kind, _profile("senior", minutes=30), None, 9)
                spent = {"min": 0.0}
                est = {e["q"]["id"]: e["est"] for e in plan["core"]}

                def clock(n, p, spent=spent, est=est):
                    cur = P.current_question(p)
                    if cur is not None:
                        spent["min"] += est.get(cur.id, 1.0 if P.stage(p) != "core" else 3.0)
                    return spent["min"] / p["duration_min"]

                seen = _run_to_end(plan, _u(), clock=clock)
                core = [q for s, q in seen if s == "core"]
                self.assertTrue(core)
                self.assertEqual(seen[-1][1].id, "close.thanks")
                self.assertLessEqual(sum(est.get(q.id, 3.0) for q in core), plan["minutes"]["core"] + 5.0)

    def test_time_budget_reports_reserve_for_the_close(self):
        plan = P.start_plan("behavioural", _profile(minutes=30), None, 1)
        tb = P.time_budget(plan)
        self.assertEqual(tb["duration_min"], 30)
        self.assertGreaterEqual(tb["reserve_min"], 3.5)
        self.assertAlmostEqual(tb["core_end_fraction"], 1 - tb["reserve_min"] / 30, places=3)
        P.update_clock(plan, 0.5)
        self.assertEqual(P.time_budget(plan)["elapsed_min"], 15.0)
        P.update_clock(plan, 0.2)  # the clock never runs backwards
        self.assertEqual(plan["elapsed_fraction"], 0.5)

    def test_short_rounds_drop_warmup_and_long_rounds_get_more_core(self):
        short = P.start_plan("technical_deep_dive", _profile(minutes=12), None, 1)
        long_ = P.start_plan("technical_deep_dive", _profile(minutes=60), None, 1)
        self.assertEqual(short["lists"]["warmup"], [])
        self.assertGreater(len(long_["core"]), len(short["core"]))


class DeterminismTests(SimpleTestCase):
    def test_same_seed_same_plan_and_seed_changes_order(self):
        a = P.start_plan("behavioural", _profile(), None, "abc")
        b = P.start_plan("behavioural", _profile(), None, "abc")
        self.assertEqual(a, b)
        orders = {tuple(e["q"]["id"] for e in P.start_plan("behavioural", _profile(), None, s)["core"]) for s in range(8)}
        self.assertGreater(len(orders), 1)

    def test_identical_across_processes_with_different_hash_seeds(self):
        code = (
            "import json;"
            "from apps.interviews.services.v2 import plan as P;"
            "out=[];"
            "[out.append(P.start_plan(k,{'experience_level':'senior','primary_technology_name':'Kubernetes','duration_minutes':45,"
            "'resume_parsed':{'skills_detected':['aws','postgres']}},None,'seed-1')) for k in "
            "('recruiter_screen','hiring_manager','technical_deep_dive','system_design','behavioural','bar_raiser')];"
            "print(json.dumps(out,sort_keys=True))"
        )
        outputs = []
        for hs in ("1", "2", "random"):
            env = dict(os.environ, PYTHONHASHSEED=hs)
            res = subprocess.run([sys.executable, "-c", code], cwd=str(BACKEND), env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(res.returncode, 0, res.stderr[-500:])
            outputs.append(res.stdout)
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], outputs[2])

    def test_candidate_question_answers_are_deterministic(self):
        plan = P.start_plan("hiring_manager", _profile(), None, 4)
        self.assertEqual(P.answer_candidate_question(plan, "What's the salary range?"), P.answer_candidate_question(plan, "What's the salary range?"))


class PrivacyAndStyleTests(SimpleTestCase):
    def _texts(self, q):
        yield q.text
        yield from q.clarifications.values()
        for p in q.probes:
            yield p["text"]

    def test_rubric_never_leaks_into_spoken_text_or_clarifications(self):
        banks = _all_banks()
        self.assertGreater(len(banks), 150)
        spoken = " || ".join(t.lower() for q in banks for t in self._texts(q))
        for q in banks:
            sigs = (q.rubric.get("signals") or {})
            for name in sigs:
                self.assertNotIn(name.lower(), spoken, f"signal name leaked: {name}")
            for anti in q.rubric.get("anti_signals") or []:
                self.assertNotIn(anti.lower(), spoken, f"anti-signal leaked: {anti}")

    def test_rendered_plan_texts_do_not_include_rubric_blobs(self):
        for kind in ROUND_KINDS:
            plan = P.start_plan(kind, _profile(), None, 1)
            for s, q in _run_to_end(plan, _u(), probes=True):
                for t in self._texts(q):
                    self.assertNotRegex(t, r"signal|anti_signal|rubric|keyword", t)

    def test_spoken_style_rules(self):
        for q in _all_banks():
            for t in self._texts(q):
                self.assertLessEqual(len(t.split()), 35, t)
                self.assertNotRegex(t, r"[*#`_\[\]]", t)
                self.assertNotRegex(t, r"(?i)\bquestion\s*\d", t)
                self.assertNotRegex(t, r"^\s*\d+[.)]", t)
                self.assertTrue(t.rstrip().endswith(("?", ".")), t)
        for kind in ROUND_KINDS:
            plan = P.start_plan(kind, _profile(candidate_name="Sam"), None, 1)
            for s, q in _run_to_end(plan, _u()):
                self.assertLessEqual(len(q.text.split()), 40, q.text)
                self.assertLessEqual(q.text.count("?"), 1, q.text)

    def test_at_most_one_question_mark_in_core_and_probe_texts(self):
        for q in _all_banks():
            self.assertLessEqual(q.text.count("?"), 1, q.text)
            for p in q.probes:
                self.assertLessEqual(p["text"].count("?"), 1, p["text"])

    def test_probes_are_distinct_from_their_opener(self):
        for q in _all_banks():
            texts = [q.text] + [p["text"] for p in q.probes]
            self.assertEqual(len(texts), len(set(texts)), q.id)


class CoverageTests(SimpleTestCase):
    def test_every_track_has_twelve_openers_with_ladders_and_private_rubrics(self):
        for track in TRACKS:
            qs = [q for q in technical_deep_dive.all_questions() if q.topic == track]
            self.assertGreaterEqual(len(qs), 12, track)
            self.assertEqual({q.difficulty for q in qs}, {1, 2, 3, 4}, track)
            for q in qs:
                self.assertEqual(len(q.probes), 3, q.id)
                self.assertEqual([p["when"] for p in q.probes], ["shallow", "strong", "very_strong"])
                self.assertGreaterEqual(len(q.rubric["signals"]), 3)
                self.assertTrue(q.rubric["anti_signals"])
                self.assertTrue(q.clarifications)
                self.assertEqual(q.kind, "tech_opener")

    def test_question_ids_are_globally_unique(self):
        ids = []
        for q in _all_banks():
            ids.append(q.id)
            ids.extend(p["id"] for p in q.probes)
        self.assertEqual(len(ids), len(set(ids)))

    def test_at_least_25_behavioural_hr_and_manager_questions(self):
        n = (len(behavioural.all_questions()) + len(recruiter_screen.CORE) + len(hiring_manager.all_questions()))
        from apps.interviews.services.v2.blueprints import bar_raiser
        n += len(bar_raiser.all_questions())
        self.assertGreaterEqual(n, 25)

    def test_system_design_has_several_full_prompts(self):
        self.assertGreaterEqual(len(system_design.prompt_ids()), 5)
        for pid in ("url_shortener", "rate_limiter", "log_pipeline", "cicd_platform", "multi_region"):
            self.assertIn(pid, system_design.prompt_ids())
        for stage in system_design.STAGES:
            self.assertEqual(len([q for q in system_design.all_questions() if q.id.endswith("." + stage)]), len(system_design.prompt_ids()))

    def test_each_track_is_selected_from_the_profile(self):
        for track, tech in TRACK_PROFILE.items():
            with self.subTest(track=track):
                plan = P.start_plan("technical_deep_dive", _profile(tech=tech, minutes=45), None, 1)
                ids = [e["q"]["id"] for e in plan["core"] if not e["dynamic"]]
                counts = {}
                for i in ids:
                    counts[i.split(".")[1]] = counts.get(i.split(".")[1], 0) + 1
                self.assertEqual(max(counts, key=counts.get), track, counts)
                self.assertGreater(len(counts), 1, "one-technology profiles still get neighbouring topics")
                self.assertTrue(any(i.startswith(f"tech.{track}.") for i in ids[:3]), ids[:3])

    def test_hr_covers_required_topics(self):
        topics = {q.topic for q, *_ in recruiter_screen.CORE}
        for t in ("current_role", "motivation", "why_leaving", "notice_period", "compensation", "work_auth", "location", "culture", "availability"):
            self.assertIn(t, topics)

    def test_compensation_is_asked_tactfully(self):
        q = next(q for q, *_ in recruiter_screen.CORE if q.topic == "compensation")
        self.assertRegex(q.text.lower(), r"range|rough|ballpark")
        self.assertIn("compensation", q.clarifications)


class LevelTests(SimpleTestCase):
    def _mean_difficulty(self, level, tech="Kubernetes"):
        plan = P.start_plan("technical_deep_dive", _profile(level, tech=tech, minutes=45), None, 11)
        d = [e["q"]["difficulty"] for e in plan["core"] if e["tier"] <= 2 and not e["dynamic"]]
        return sum(d) / len(d)

    def test_openers_scale_with_experience(self):
        for tech in ("Kubernetes", "Linux", "AWS", "PostgreSQL"):
            j, m, s, p = (self._mean_difficulty(lv, tech) for lv in ("junior", "mid", "senior", "principal"))
            self.assertLess(j, m, tech)
            self.assertLess(m, s, tech)
            self.assertLessEqual(s, p, tech)
            self.assertLessEqual(j, 2.0)
            self.assertGreaterEqual(p, 3.0)

    def test_behavioural_wording_and_scope_follow_level(self):
        junior = P.start_plan("behavioural", _profile("junior"), None, 1)["core"][0]["q"]
        principal = P.start_plan("behavioural", _profile("principal"), None, 1)["core"][0]["q"]
        self.assertNotEqual(junior["text"], principal["text"])
        self.assertLess(junior["difficulty"], principal["difficulty"])

    def test_system_design_prompt_matches_level(self):
        junior = P.start_plan("system_design", _profile("junior"), None, 1)["design_prompt"]
        principal = P.start_plan("system_design", _profile("principal"), None, 1)["design_prompt"]
        self.assertIn(junior, ("url_shortener", "rate_limiter"))
        self.assertEqual(principal, "multi_region")

    def test_years_of_experience_used_when_no_level(self):
        plan = P.start_plan("technical_deep_dive", {"years_experience": "12 years", "primary_technology_name": "Linux"}, None, 1)
        self.assertEqual(plan["level"], 4)
        plan = P.start_plan("technical_deep_dive", {"primary_technology_name": "Linux"}, None, 1)
        self.assertEqual(plan["level"], 2)

    def test_strong_answers_raise_and_weak_answers_lower_the_next_difficulty(self):
        def next_difficulty(u):
            plan = P.start_plan("technical_deep_dive", _profile("mid", tech="Linux", minutes=60), None, 6)
            plan["stage"] = "core"
            first = P.next_question(plan)
            second = P.next_question(plan, None, u)
            return first.difficulty, second.difficulty

        f_strong, s_strong = next_difficulty(_u(depth=0.95, correctness=0.95))
        f_weak, s_weak = next_difficulty(_u(depth=0.1, correctness=0.1, specificity=0.1))
        self.assertGreaterEqual(s_strong, s_weak)


class SelectionTests(SimpleTestCase):
    def test_covered_hr_topics_are_not_asked_again(self):
        plan = P.start_plan("recruiter_screen", _profile(), None, 1)
        mem = Memory(topics_covered=["notice_period"], facts=[{"kind": "compensation", "value": "x", "turn": 1, "source_q": "q"}])
        ids = [q.id for s, q in _run_to_end(plan, _u(), memory=mem) if s == "core"]
        self.assertNotIn("hr.notice_period", ids)
        self.assertNotIn("hr.compensation", ids)
        self.assertIn("hr.motivation", ids)

    def test_already_asked_ids_in_memory_are_skipped(self):
        plan = P.start_plan("behavioural", _profile(), None, 1)
        first = plan["core"][0]["q"]["id"]
        ids = [q.id for s, q in _run_to_end(plan, _u(), memory=Memory(asked_ids=[first])) if s == "core"]
        self.assertNotIn(first, ids)

    def test_hiring_manager_project_deep_dive_uses_a_memory_hook(self):
        mem = Memory(facts=[{"kind": "project", "value": "the Kafka migration at Zeta", "turn": 2, "source_q": "x"}])
        plan = P.start_plan("hiring_manager", _profile(), None, 1)
        qs = [q for s, q in _run_to_end(plan, _u(), memory=mem) if s == "core"]
        project = next(q for q in qs if q.kind == "hm_project")
        self.assertIn("the Kafka migration at Zeta", project.text)
        self.assertEqual(len(project.probes), 3)

    def test_project_question_falls_back_without_a_hook_and_rejects_garbled_hooks(self):
        plan = P.start_plan("hiring_manager", _profile(), None, 1)
        qs = [q for s, q in _run_to_end(plan, _u(), memory=Memory()) if s == "core"]
        self.assertIn("hm.project", [q.id for q in qs])
        junk = Memory(facts=[{"kind": "project", "value": "so um i was like you know the thing " * 3}], open_threads=[{"hook": "x " * 30}])
        plan = P.start_plan("hiring_manager", _profile(), None, 1)
        qs = [q for s, q in _run_to_end(plan, _u(), memory=junk) if s == "core"]
        self.assertIn("hm.project", [q.id for q in qs])

    def test_technical_mention_uses_a_tech_fact_and_is_skipped_without_one(self):
        with_fact = Memory(facts=[{"kind": "tech", "value": "Terraform", "turn": 1, "source_q": "q"}])
        plan = P.start_plan("technical_deep_dive", _profile(minutes=60), None, 1)
        qs = [q for s, q in _run_to_end(plan, _u(), memory=with_fact) if s == "core"]
        self.assertTrue(any(q.kind == "tech_mention" and "Terraform" in q.text for q in qs))
        plan = P.start_plan("technical_deep_dive", _profile(minutes=60), None, 1)
        qs = [q for s, q in _run_to_end(plan, _u(), memory=Memory()) if s == "core"]
        self.assertFalse(any(q.kind == "tech_mention" for q in qs))

    def test_memory_may_be_a_plain_dict(self):
        plan = P.start_plan("recruiter_screen", _profile(), None, 1)
        ids = [q.id for s, q in _run_to_end(plan, _u(), memory={"topics_covered": ["motivation"]}) if s == "core"]
        self.assertNotIn("hr.motivation", ids)


class ProbeLadderTests(SimpleTestCase):
    def _tech(self):
        plan = P.start_plan("technical_deep_dive", _profile(tech="Linux", minutes=60), None, 1)
        plan["stage"] = "core"
        return plan, P.next_question(plan)

    def _ladder(self, plan, q, u):
        out = []
        for _ in range(5):
            pr = P.pick_probe(plan, q, u)
            if not pr:
                break
            P.advance(plan, Move(type="probe", question=pr))
            out.append(pr)
        return out

    def test_weak_one_rung_medium_two_strong_two(self):
        for u, n in ((_u(depth=0.1, specificity=0.1, correctness=0.1), 1), (_u(depth=0.5, correctness=0.5), 2), (_u(depth=0.9, correctness=0.9), 2)):
            plan, q = self._tech()
            probes = self._ladder(plan, q, u)
            self.assertEqual(len(probes), n)
            diffs = [p.difficulty for p in probes]
            self.assertEqual(diffs, sorted(diffs))

    def test_strong_answer_skips_the_easy_rung_and_ends_on_the_edge_case(self):
        plan, q = self._tech()
        probes = self._ladder(plan, q, _u(depth=0.95, correctness=0.95))
        self.assertEqual([p.id.rsplit(".", 1)[-1] for p in probes], ["p2", "p3"])

    def test_probe_carries_private_rubric_and_clarifications_for_later_turns(self):
        plan, q = self._tech()
        pr = P.pick_probe(plan, q, _u(depth=0.3, correctness=0.3))
        self.assertEqual(pr.kind, "probe")
        self.assertEqual(pr.clarifications, q.clarifications)

    def test_non_answers_get_no_probe(self):
        plan, q = self._tech()
        for intent in ("clarify_request", "repeat_request", "smalltalk", "off_topic", "refusal", "silence"):
            self.assertIsNone(P.pick_probe(plan, q, _u(intent=intent)))

    def test_star_probe_asks_for_the_missing_part(self):
        plan = P.start_plan("behavioural", _profile(), None, 1)
        plan["stage"] = "core"
        q = P.next_question(plan)
        self.assertEqual(q.kind, "star")
        u = _u(star={"situation": True, "task": True, "action": True, "result": False})
        pr = P.pick_probe(plan, q, u)
        self.assertTrue(pr.id.endswith(".p4"))
        self.assertRegex(pr.text, r"(?i)outcome|turn out|result")
        done = _u(star={"situation": True, "task": True, "action": True, "result": True}, depth=0.1, specificity=0.1, correctness=None)
        nxt = P.pick_probe(plan, q, done)
        self.assertTrue(nxt is None or "star_missing" not in next(p["when"] for p in q.probes if p["id"] == nxt.id))

    def test_probe_not_repeated(self):
        plan, q = self._tech()
        seen = set()
        for _ in range(6):
            pr = P.pick_probe(plan, q, _u(depth=0.95, correctness=0.95))
            if not pr:
                break
            self.assertNotIn(pr.id, seen)
            seen.add(pr.id)
            P.advance(plan, Move(type="probe", question=pr))


class CandidateQuestionTests(SimpleTestCase):
    def setUp(self):
        self.plan = P.start_plan("hiring_manager", _profile(), None, 1)

    def test_topics_are_recognised(self):
        cases = {
            "What is the salary range for this role?": "compensation",
            "How big is the team and who would I work with?": "team",
            "What does the tech stack look like?": "stack",
            "Is the role remote or hybrid?": "remote",
            "What does career growth look like here?": "growth",
            "Is there an on-call rotation?": "oncall",
            "What are the next steps?": "next_steps",
            "How did I do?": "feedback",
            "Why is the role open?": "why_open",
            "What would my first three months look like?": "role",
            "How would you describe the culture?": "culture",
            "Tell me about the weather on Mars": "other",
        }
        for text, topic in cases.items():
            self.assertEqual(P.classify_candidate_question(text), topic, text)

    def test_answers_are_generic_and_never_invent_specifics(self):
        for text in ("What is the salary?", "How big is the team?", "What tech stack do you use?", "Is it remote?", "Is there on-call?",
                     "When will I hear back?", "Why is the role open?", "How's the culture?", "What's the roadmap?", "Random thing?"):
            ans = P.answer_candidate_question(self.plan, text)
            self.assertTrue(ans["generic"])
            self.assertFalse(re.search(r"\d", ans["text"]), ans["text"])
            self.assertLessEqual(len(ans["text"].split()), 45, ans["text"])
            self.assertNotRegex(ans["text"], r"[*#`_]")

    def test_candidate_questions_stage_invites_then_asks_for_more_after_an_answer(self):
        plan = P.start_plan("hiring_manager", _profile(), None, 1)
        plan["stage"] = "candidate_questions"
        self.assertEqual(P.next_question(plan).id, "cq.invite")
        P.advance(plan, Move(type="answer_candidate_question"))
        self.assertEqual(P.next_question(plan).id, "cq.more")

    def test_no_candidate_questions_goes_straight_to_closing(self):
        plan = P.start_plan("hiring_manager", _profile(), None, 1)
        plan["stage"] = "candidate_questions"
        P.next_question(plan)
        P.advance(plan, Move(type="transition", stage_after="closing"))
        self.assertEqual(P.stage(plan), "closing")
        self.assertEqual(P.next_question(plan).id, "close.next_steps")

    def test_stage_cannot_go_backwards_and_close_move_finishes(self):
        plan = P.start_plan("hiring_manager", _profile(), None, 1)
        plan["stage"] = "closing"
        P.advance(plan, Move(type="transition", stage_after="core"))
        self.assertEqual(P.stage(plan), "closing")
        P.advance(plan, Move(type="close"))
        self.assertEqual(P.stage(plan), "done")


class EndToEndTests(SimpleTestCase):
    def test_every_blueprint_produces_a_complete_session_with_a_stub_understanding(self):
        for kind in ROUND_KINDS:
            for level in ("junior", "mid", "senior", "principal"):
                with self.subTest(kind=kind, level=level):
                    plan = P.start_plan(kind, _profile(level, tech="AWS", minutes=40, resume_parsed={"skills_detected": ["terraform", "python"]}),
                                        {"name": "Priya"}, f"{kind}-{level}")
                    mem = Memory()
                    seen = []
                    for _ in range(80):
                        q = P.next_question(plan, mem, _u())
                        if q is None:
                            break
                        mem.asked_ids.append(q.id)
                        seen.append((P.stage(plan), q))
                        if P.stage(plan) == "core":
                            pr = P.pick_probe(plan, q, _u(depth=0.8, specificity=0.8, correctness=0.8))
                            if pr:
                                P.advance(plan, Move(type="probe", question=pr))
                        if P.stage(plan) == "candidate_questions" and q.id == "cq.invite":
                            ans = P.answer_candidate_question(plan, "What does growth look like?")
                            self.assertTrue(ans["generic"])
                            P.advance(plan, Move(type="answer_candidate_question"))
                    else:
                        self.fail("round never ended")
                    stages = [s for s, _ in seen]
                    for needed in ("opening", "core", "candidate_questions", "closing"):
                        self.assertIn(needed, stages)
                    self.assertGreaterEqual(stages.count("core"), 3 if kind != "system_design" else 4)
                    self.assertEqual(P.stage(plan), "done")
                    self.assertEqual(len({q.id for _, q in seen}), len(seen))

    def test_dict_questions_round_trip(self):
        plan = P.start_plan("system_design", _profile(), None, 1)
        q = P.next_question(plan)
        self.assertEqual(question_from_dict(plan["current"]), q)

    def test_blueprint_registry_matches_round_kinds(self):
        self.assertEqual(set(BLUEPRINTS), set(ROUND_KINDS))
