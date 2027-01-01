import json
from unittest import mock

from django.test import SimpleTestCase

from apps.interviews.services import semantic_judge as sj

ANSWER = "the kernel takes whatever process is eating the most and just ends it to free room"


def _raw(*pairs):
    return json.dumps({"covered": [{"idea": i, "quote": q} for i, q in pairs]})


class JudgeTests(SimpleTestCase):
    def test_only_quotes_that_are_really_in_the_answer_count(self):
        ideas = ["oom killer", "memory", "score"]
        self.assertEqual(sj.verified(_raw(("oom killer", "just ends it to free")), ANSWER, ideas), ["oom killer"])
        self.assertEqual(sj.verified(_raw(("memory", "out of memory condition")), ANSWER, ideas), [])
        self.assertEqual(sj.verified(_raw(("memory", "free room")), ANSWER, ideas), [])
        twice = _raw(("oom killer", "just ends it"), ("memory", "just ends it"))
        self.assertEqual(sj.verified(twice, ANSWER, ideas), ["oom killer"])
        self.assertEqual(sj.verified("nonsense", ANSWER, ideas), [])

    def test_without_a_local_model_nothing_changes(self):
        result = {"score": 30, "flags": []}
        with mock.patch.dict("os.environ", {"INTERVIEW_LLM_PROVIDER": "off"}):
            self.assertIs(sj.second_opinion(result, "q", ANSWER, ["oom killer"], "k"), result)

    def test_score_rises_only_within_bounds_and_flagged_answers_are_left_alone(self):
        cfg = mock.Mock(enabled=True, send_transcript=True)
        with mock.patch.object(sj.LLMConfig, "from_env", return_value=cfg), mock.patch.object(sj, "get_provider"), \
                mock.patch.object(sj, "complete_guarded", return_value=_raw(("oom killer", "just ends it to free"))):
            self.assertEqual(sj.second_opinion({"score": 30, "flags": []}, "q", ANSWER, ["oom killer"], "k")["score"], 75)
            self.assertEqual(sj.second_opinion({"score": 60, "flags": []}, "q", ANSWER, ["oom killer"], "k")["score"], 80)
            flagged = {"score": 10, "flags": ["off_topic"]}
            self.assertIs(sj.second_opinion(flagged, "q", ANSWER, ["oom killer"], "k"), flagged)
