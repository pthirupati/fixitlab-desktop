"""Practice labs have no clock on the desktop, and can be paused and resumed."""
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.labs import pause
from apps.labs.completion import compute_score
from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology
from celery_app.tasks import cleanup_expired_labs
from desktop import lifecycle
from desktop.local_user import ensure_local_user


class _Container:
    def __init__(self):
        self.status = "running"

    def pause(self):
        self.status = "paused"

    def unpause(self):
        self.status = "running"


def _docker(*containers):
    client = mock.Mock()
    client.containers.list.return_value = list(containers)
    return mock.patch.object(pause, "_docker_client", return_value=client)


@override_settings(ROOT_URLCONF="config.urls_desktop", DESKTOP_MODE=True, FIXITLAB_UNTIMED_PRACTICE=True)
class UntimedLabTests(TestCase):
    def setUp(self):
        tech = Technology.objects.create(slug="untimed", name="Untimed")
        self.scenario = Scenario.objects.create(slug="untimed-lab", title="Lab", technology=tech, description="d")
        self.user = ensure_local_user()

    def _lab(self, hours_ago=5, **extra):
        session = LabSession.objects.create(user=self.user, scenario=self.scenario, status="RUNNING",
                                            duration_limit=600, **extra)
        LabSession.objects.filter(pk=session.pk).update(started_at=timezone.now() - timedelta(hours=hours_ago))
        return LabSession.objects.get(pk=session.pk)

    def test_a_practice_lab_never_expires_but_a_timed_one_does(self):
        practice, timed = self._lab(), self._lab(metadata={"timed": True})
        practice.save()
        timed.save()
        cleanup_expired_labs()
        practice.refresh_from_db()
        timed.refresh_from_db()
        self.assertEqual((practice.status, practice.expires_at, practice.is_expired), ("RUNNING", None, False))
        self.assertEqual(timed.status, "EXPIRED")

    def test_time_away_is_not_counted(self):
        lab = self._lab(hours_ago=0, provider="simulation")
        pause.pause(lab, by="user")
        lab.metadata["paused_at"] -= 3600
        LabSession.objects.filter(pk=lab.pk).update(started_at=timezone.now() - timedelta(seconds=3700))
        lab.refresh_from_db(fields=["started_at"])
        self.assertLess(lab.elapsed_seconds(), 200)
        pause.resume(lab)
        self.assertFalse(lab.is_paused)
        self.assertLess(lab.elapsed_seconds(), 200)
        self.assertGreater(compute_score(lab), 150)

    def test_quitting_freezes_containers_and_resume_thaws_them(self):
        lab = self._lab(container_id="a" * 64)
        box = _Container()
        with _docker(box):
            self.assertEqual(lifecycle.stop_lab_containers(), 0)
            self.assertEqual(box.status, "paused")
            lab.refresh_from_db()
            self.assertTrue(lab.is_paused)
            pause.resume(lab)
        self.assertEqual(box.status, "running")

    def test_a_lost_environment_is_reported(self):
        lab = self._lab(container_id="a" * 64)
        with _docker(_Container()):
            pause.pause(lab, by="user")
        with _docker(), self.assertRaises(pause.EnvironmentLost):
            pause.resume(lab)
        lab.refresh_from_db()
        self.assertEqual(lab.status, "TERMINATED")

    def test_pause_endpoint(self):
        api = APIClient()
        api.force_authenticate(self.user)
        lab = self._lab(provider="simulation")
        self.assertEqual(api.post(f"/api/labs/{lab.id}/pause/").status_code, 200)
        data = api.get(f"/api/labs/{lab.id}/status/").json()
        self.assertEqual((data["untimed"], data["paused"]), (True, True))
        self.assertEqual(api.post(f"/api/labs/{lab.id}/resume/").status_code, 200)
