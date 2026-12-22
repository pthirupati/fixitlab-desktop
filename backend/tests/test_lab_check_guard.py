"""Answer-style lab checks (Wireshark, Nmap) cap attempts per session and cool down.

Without a cap, record a guess -> Check -> read the per-task result -> repeat finds a
multiple-choice or numeric finding by brute force. `check_guard` allows FREE_FAILS
failed checks, then locks the session's checks for a doubling cool-down. A pass clears
it, and other technologies are not affected.
"""
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from apps.labs import check_guard
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.question_bank.models import Scenario
from tests import AuthMixin


class LabCheckGuardTests(TestCase, AuthMixin):
    @classmethod
    def setUpTestData(cls):
        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="wireshark,nmap,docker", verbosity=0)

    def setUp(self):
        cache.clear()
        self.user = self.create_user()
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.prov = SimulationProvisioner()
        self.cleanup = []

    def tearDown(self):
        for rid in self.cleanup:
            self.prov.terminate(rid)

    def _session(self, tech):
        sc = Scenario.objects.filter(technology__slug=tech, is_active=True).order_by("slug").first()
        self.assertIsNotNone(sc, tech)
        lab = LabSession.objects.create(user=self.user, scenario=sc, status="RUNNING", provider="simulation")
        m = MagicMock()
        m.id, m.scenario = lab.id, sc
        rid, _ = self.prov.provision(m)
        LabSession.objects.filter(pk=lab.pk).update(container_id=rid)
        self.cleanup.append(rid)
        return lab

    def _check(self, lab):
        return self.client.post(f"/api/labs/{lab.id}/validate/")

    def test_unlimited_failed_checks_are_refused_after_the_free_tries(self):
        lab = self._session("wireshark")
        for i in range(check_guard.FREE_FAILS):
            res = self._check(lab)
            self.assertEqual(res.status_code, 200, (i, res.content[:200]))
            self.assertFalse(res.data["passed"])
        # the next failure is still evaluated (it is the one that starts the lock) ...
        self.assertEqual(self._check(lab).status_code, 200)
        # ... and everything after it is refused with a Retry-After
        res = self._check(lab)
        self.assertEqual(res.status_code, 429, res.content[:200])
        self.assertEqual(res.data["error_code"], "check_cooldown")
        self.assertGreaterEqual(int(res["Retry-After"]), check_guard.BASE_LOCK - 1)

    def test_lock_is_checked_before_the_answer_so_a_correct_guess_is_refused(self):
        lab = self._session("wireshark")
        cache.set(check_guard._keys(lab.id)[1], time.time() + 30, 30)
        with patch.object(SimulationProvisioner, "run_validation", return_value=(True, "ok")) as rv:
            res = self._check(lab)
        self.assertEqual(res.status_code, 429)
        rv.assert_not_called()

    def test_lock_expires_and_backs_off_progressively(self):
        lab = self._session("wireshark")
        for _ in range(check_guard.FREE_FAILS + 1):
            check_guard.record_failure(lab.id)
        self.assertGreater(check_guard.retry_after(lab.id), 0)
        first = check_guard.record_failure(lab.id)
        self.assertEqual(first, check_guard.BASE_LOCK * 2)  # second consecutive lock doubles
        cache.delete(check_guard._keys(lab.id)[1])
        self.assertEqual(check_guard.retry_after(lab.id), 0)  # a lapsed lock lets the learner retry

    def test_lock_is_per_session(self):
        a, b = self._session("wireshark"), self._session("wireshark")
        for _ in range(check_guard.FREE_FAILS + 1):
            check_guard.record_failure(a.id)
        self.assertEqual(self._check(a).status_code, 429)
        self.assertEqual(self._check(b).status_code, 200)

    def test_guided_step_verify_shares_the_same_lock(self):
        lab = self._session("wireshark")
        for _ in range(check_guard.FREE_FAILS + 1):
            check_guard.record_failure(lab.id)
        res = self.client.post(f"/api/labs/{lab.id}/guided-step/", {"step_index": 0}, format="json")
        from django.urls import resolve
        self.assertEqual(resolve(f"/api/labs/{lab.id}/guided-step/").func.view_class.__name__, "ValidateGuidedStepView")
        self.assertEqual(res.status_code, 429)

    def test_other_technologies_are_not_capped(self):
        lab = self._session("docker")
        for i in range(check_guard.FREE_FAILS + 5):
            self.assertEqual(self._check(lab).status_code, 200, i)
