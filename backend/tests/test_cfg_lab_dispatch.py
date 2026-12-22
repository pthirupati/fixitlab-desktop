"""OpenTelemetry and service-mesh labs must reach their graders through the production dispatcher.

`SimulationProvisioner.run_validation` has many slug-substring branches ("mesh", "tls", "retry", "pod" ... appear in other technologies).
Each graded lab is provisioned as a real LabSession (simulation_type generic, stub check.sh) and graded through that dispatcher: it must fail
with no work, pass after its documented fix and answer the per-task checks from the same engine.
"""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import mesh_engine as me
from apps.vmware_sim import otel_engine as oe
from apps.vmware_sim.mesh_labs import FIXES as MESH_FIXES
from apps.vmware_sim.otel_labs import FIXES as OTEL_FIXES
from tests import AuthMixin, ScenarioMixin
from tests.test_mesh_labs import SLUGS as MESH_SLUGS, solve as mesh_solve

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"
OTEL_SLUGS = sorted(OTEL_FIXES)


class CfgLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug, tech_name):
        tech = self.create_tech(name=f"{tech_name} {slug[-12:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="generic", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_otel_labs_dispatch_fail_then_pass(self):
        for slug in OTEL_SLUGS:
            with self.subTest(slug=slug):
                prov, rid, lab = self._provision(slug, "OpenTelemetry")
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(rid, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed: {msg}")
                    self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
                    tasks = prov.task_results(rid, slug)
                    self.assertIsNotNone(tasks)
                    self.assertGreaterEqual(len(tasks), 3)
                    st = oe.get_state(sid, slug)
                    files = {f["name"]: f["content"] for f in st["files"] if f["editable"]}
                    for n, txt in OTEL_FIXES[slug](files).items():
                        oe.apply_action(sid, "edit_file", {"file": n, "content": txt})
                        oe.apply_action(sid, "apply_file", {"file": n})
                    passed, msg = prov.run_validation(rid, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug}: {msg}")
                    ok, _ = prov.validate_task(rid, slug, prov.task_results(rid, slug)[0]["id"])
                    self.assertTrue(ok)
                finally:
                    prov.terminate(rid)
                    oe.drop_session(sid)

    def test_mesh_labs_dispatch_fail_then_pass(self):
        for slug in MESH_SLUGS:
            with self.subTest(slug=slug):
                prov, rid, lab = self._provision(slug, "Service Mesh")
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(rid, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed: {msg}")
                    self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
                    tasks = prov.task_results(rid, slug)
                    self.assertIsNotNone(tasks)
                    self.assertGreaterEqual(len(tasks), 3)
                    st = me.get_state(sid, slug)
                    mesh_solve(sid, slug, {f["name"]: f["content"] for f in st["files"] if f["editable"]})
                    passed, msg = prov.run_validation(rid, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug}: {msg}")
                    ok, _ = prov.validate_task(rid, slug, prov.task_results(rid, slug)[0]["id"])
                    self.assertTrue(ok)
                finally:
                    prov.terminate(rid)
                    me.drop_session(sid)
