"""Integration test: every graded SOC lab dispatches through `SimulationProvisioner.run_validation` -> the SOC lab grader
(and the per-task checks through `task_results` / `validate_task`), cold (no warm engine cache: the realistic "different
worker" case). The documented fixes live in tests/test_soc_labs.py."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.question_bank.models import Scenario, Technology
from apps.vmware_sim import soc_engine as se
from tests.test_soc_labs import FIX, SLUGS

User = get_user_model()


class SocLabDispatchTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user(username="socdispatch", email="socdispatch@test.com", password="pass12345!")
        self.tech = Technology.objects.create(name="SOC", slug="soc-dispatch-test", is_active=True)

    def _make_session(self, slug: str) -> tuple[LabSession, str]:
        scenario = Scenario.objects.create(title=f"Dispatch test {slug}", slug=slug, technology=self.tech, is_active=True,
                                           simulation_type="soc", validation_script="exit 0")
        resource_id = f"sim-{slug}"
        session = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING", provider="simulation", container_id=resource_id)
        self.addCleanup(se.drop_session, str(session.id))
        return session, resource_id

    def test_every_lab_dispatches_to_the_soc_grader_and_task_checks(self):
        prov = SimulationProvisioner()
        for slug in SLUGS:
            session, rid = self._make_session(slug)
            sid = str(session.id)
            passed, msg = prov.run_validation(rid, "exit 0", slug)
            self.assertFalse(passed, f"{slug}: {msg}")
            self.assertNotIn("SOC lab objectives met", msg)
            tasks = prov.task_results(rid, slug)
            self.assertEqual([t["id"] for t in tasks], [t for t, _ in FIX[slug]], slug)
            self.assertTrue(all(not t["done"] for t in tasks[-1:]), slug)
            se.apply_action(sid, "login", {"user": "analyst"})
            for task_id, steps in FIX[slug]:
                for action, payload in steps:
                    res = se.apply_action(sid, action, payload)
                    self.assertTrue(res.get("ok"), f"{slug} {action}: {res}")
                ok, why = prov.validate_task(rid, slug, task_id)
                self.assertTrue(ok, f"{slug}:{task_id} {why}")
            passed2, msg2 = prov.run_validation(rid, "exit 0", slug)
            self.assertTrue(passed2, f"{slug}: {msg2}")

    def test_legacy_one_click_fixes_do_not_pass_the_rebuilt_labs(self):
        prov = SimulationProvisioner()
        for slug, quick in (("soc-escalate-critical-alert", ("escalate_incident", {"alert_id": "AL-1003"})),
                            ("soc-execute-containment-playbook", ("run_playbook", {"playbook_id": "pb-malware-contain"})),
                            ("soc-threat-hunt-attacker-ip", ("search_logs", {"query": "203.0.113.55"})),
                            ("soc-red-vs-blue-dual-containment", ("quarantine_host", {"asset": "ws-finance-07"})),
                            ("soc-ransomware-quarantine", ("quarantine_host", {"asset": "fs01"})),
                            ("soc-brute-force-block-ip", ("block_ip", {"ip": "198.51.100.23"}))):
            session, rid = self._make_session(slug)
            se.apply_action(str(session.id), "login", {"user": "analyst"})
            se.apply_action(str(session.id), *quick)
            passed, msg = prov.run_validation(rid, "exit 0", slug)
            self.assertFalse(passed, f"{slug}: the old one-click fix still passes ({msg})")
