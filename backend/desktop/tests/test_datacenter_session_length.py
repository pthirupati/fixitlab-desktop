from datetime import timedelta
from types import SimpleNamespace

from django.test import SimpleTestCase
from django.utils import timezone

from apps.labs.completion import compute_score


def session(elapsed, limit, window=None):
    return SimpleNamespace(
        metadata={"score_window": window} if window else {}, hints_used=0, duration_limit=limit,
        started_at=timezone.now() - timedelta(seconds=elapsed), time_remaining=max(0, limit - elapsed))


class DatacenterScoreWindowTests(SimpleTestCase):
    def test_a_longer_session_does_not_inflate_the_time_bonus(self):
        self.assertAlmostEqual(compute_score(session(600, 7200, window=1200)), compute_score(session(600, 1200)), delta=1)

    def test_no_bonus_after_the_scenario_limit(self):
        self.assertEqual(compute_score(session(3000, 7200, window=1200)), 100)
