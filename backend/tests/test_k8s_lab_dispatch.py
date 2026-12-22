"""k8s-* graded labs must reach their own grader through the production dispatcher, and the OS terminal's kubectl must
act on the same cluster the console and the grader read.

`SimulationProvisioner.run_validation` has many slug-substring branches (kubernetes, pod, crashloop, helm ...). This
provisions graded labs as real LabSessions and grades them through that dispatcher: each must fail with no work and pass
after its own fix, so a substring collision cannot silently reroute a lab to the legacy terminal-state check.
"""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import k8s_engine as ke
from tests import AuthMixin, ScenarioMixin
from tests.test_k8s_labs import FIX, SLUGS
from tests.test_k8s_labs_w2 import FIX as FIX2, SLUGS2

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class K8sLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"Kubernetes {slug[-12:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="kubernetes", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_every_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    results = prov.task_results(resource_id, slug)
                    self.assertTrue(results and not results[-1]["done"])
                    for line in FIX[slug]:
                        ke.run_command(str(lab.id), line, slug)
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    for r in prov.task_results(resource_id, slug):
                        self.assertTrue(r["done"], r)
                        ok, _ = prov.validate_task(resource_id, slug, r["id"])
                        self.assertTrue(ok)
                finally:
                    prov.terminate(resource_id)
                    ke.drop_session(str(lab.id))

    def test_operations_labs_grade_through_the_dispatcher_fail_then_pass(self):
        """The 15 operations labs (HPA, quota, StatefulSet, CoreDNS, TLS, disk pressure ...) have slugs full of words the legacy
        substring branches look for (hpa, dns, ingress, secret, node, disk): none may be rerouted away from the k8s grader."""
        for slug in SLUGS2:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    results = prov.task_results(resource_id, slug)
                    self.assertTrue(results and not results[-1]["done"])
                    for line in FIX2[slug]:
                        ke.run_command(str(lab.id), line, slug)
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    for r in prov.task_results(resource_id, slug):
                        self.assertTrue(r["done"], r)
                        ok, _ = prov.validate_task(resource_id, slug, r["id"])
                        self.assertTrue(ok)
                finally:
                    prov.terminate(resource_id)
                    ke.drop_session(str(lab.id))

    def test_terminal_kubectl_acts_on_the_graded_cluster(self):
        slug = "k8s-crashloop-bad-command"
        prov, resource_id, lab = self._provision(slug)
        try:
            code, text = prov.execute_command(resource_id, "kubectl get pods -n shop")
            self.assertIn("CrashLoopBackOff", text)
            self.assertFalse(prov.run_validation(resource_id, STUB_CHECK, slug)[0])
            prov.execute_command(resource_id, "kubectl describe pod -n shop -l app=api")
            # a manifest written in the OS terminal is applied to the same cluster
            prov.execute_command(resource_id, "kubectl patch deployment api -n shop --type=json -p='[{\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/command\",\"value\":[\"/app/server\"]}]'")
            code, text = prov.execute_command(resource_id, "kubectl get pods -n shop")
            self.assertNotIn("CrashLoopBackOff", text)
            self.assertTrue(prov.run_validation(resource_id, STUB_CHECK, slug)[0])
        finally:
            prov.terminate(resource_id)
            ke.drop_session(str(lab.id))

    def test_legacy_kubernetes_labs_keep_their_own_path(self):
        # a clone that is not a registered graded lab must not be captured by the new dispatch
        tech = self.create_tech(name="Kubernetes legacy")
        scenario = self.create_scenario(tech=tech, slug="pod-crashloop", simulation_type="kubernetes", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        try:
            self.assertIsNone(prov.task_results(resource_id, "pod-crashloop"))
        finally:
            prov.terminate(resource_id)


class K8sHintsAndCheckHttpTests(TestCase, AuthMixin):
    """Every published kubernetes lab serves 5 distinct hints and answers an untouched Check with a fail and a reason, through the real HTTP endpoints."""

    @classmethod
    def setUpTestData(cls):
        from pathlib import Path

        from django.conf import settings
        from django.core.management import call_command
        call_command("seed_scenarios", dir=str(Path(settings.BASE_DIR).parent / "scenarios"), technologies="kubernetes", verbosity=0)

    def test_every_kubernetes_lab_serves_hints_and_fails_check_untouched(self):
        from rest_framework.test import APIClient

        from apps.question_bank.models import Scenario
        user = self.create_user()
        client = APIClient()
        client.force_authenticate(user=user)
        scenarios = list(Scenario.objects.filter(technology__slug="kubernetes", is_active=True))
        self.assertGreaterEqual(len(scenarios), 36)
        for sc in scenarios:
            with self.subTest(slug=sc.slug):
                lab = LabSession.objects.create(user=user, scenario=sc, status="RUNNING", provider="simulation")
                session = MagicMock()
                session.id, session.scenario = lab.id, sc
                prov = SimulationProvisioner()
                resource_id, _ = prov.provision(session)
                LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
                try:
                    texts = []
                    for _ in range(5):
                        res = client.post(f"/api/labs/{lab.id}/hints/")
                        self.assertEqual(res.status_code, 200, (sc.slug, res.content[:200]))
                        texts.append(res.data["hint"]["content"])
                    self.assertEqual(len(set(texts)), 5, f"{sc.slug}: hints repeat")
                    self.assertTrue(all(len(t) > 25 for t in texts), sc.slug)
                    res = client.post(f"/api/labs/{lab.id}/validate/")
                    self.assertEqual(res.status_code, 200, (sc.slug, res.content[:300]))
                    self.assertFalse(res.data.get("passed"), f"{sc.slug} auto-passed untouched: {res.data}")
                    self.assertTrue(res.data.get("message") or res.data.get("output"), f"{sc.slug}: no reason given")
                finally:
                    prov.terminate(resource_id)
