"""lx-* and sh-* labs must reach their own grader through the production dispatcher.

`SimulationProvisioner.run_validation` has many slug-substring branches (vmware, awx, devops, terraform ...) and the
generic check.sh interpreter behind them.  This provisions every graded Linux lab as a real LabSession, plays the
learner through `execute_command` (the same path the terminal uses), and grades it through `run_validation`,
`task_results` and `validate_task`: untouched must fail, the documented fix must pass, so a substring collision or a
stub check.sh can never reroute a lab to a fail-open grader.
"""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.question_bank.models import Technology
from apps.labs.provisioner.simulation import linux_labs as L
from apps.labs.provisioner.simulation import linux_script_labs as S
from apps.labs.provisioner.simulation.shell import get_sim_session_by_resource
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from tests import AuthMixin, ScenarioMixin

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class LinuxLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        lab = L.LABS[slug]
        tech, _ = Technology.objects.get_or_create(slug=lab.tech, defaults={"name": lab.tech})
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="rhel", lab_mode="simulation", validation_script=STUB_CHECK)
        ls = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = ls.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=ls.pk).update(container_id=resource_id)
        return prov, resource_id, ls

    def _engine_state(self, resource_id):
        return get_sim_session_by_resource(resource_id)["state"]["engine"].shell.state

    def test_every_lab_fails_untouched_and_passes_after_its_fix_through_the_dispatcher(self):
        for slug, lab in sorted(L.LABS.items()):
            with self.subTest(slug=slug):
                prov, rid, ls = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(rid, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    self.assertNotIn("NO_VALIDATION_SCRIPT", msg)
                    self.assertNotIn("Validation not configured", msg)
                    results = prov.task_results(rid, slug)
                    self.assertEqual([r["id"] for r in results][:-1], [t.id for t in lab.tasks], slug)
                    self.assertEqual(results[-1]["id"], "constraint")
                    first = prov.validate_task(rid, slug, lab.tasks[0].id)
                    self.assertIsNotNone(first)
                    self.assertFalse(first[0], slug)
                    state = self._engine_state(rid)
                    if lab.script is not None:
                        path = f"{S.LAB_DIR}/{lab.script.script}"
                        prov.execute_command(rid, f"cat > {path} <<'LABEOF'\n{lab.script.solution}LABEOF")
                        self.assertEqual(state.read_file(path), lab.script.solution)
                    else:
                        for cmd in (lab.fix_fn(state) if lab.fix_fn else lab.fix):
                            code, out = prov.execute_command(rid, cmd)
                            self.assertEqual(code, 0, f"{slug}: `{cmd}` -> {out}")
                    S._CACHE.clear()
                    passed, msg = prov.run_validation(rid, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(r["done"] for r in prov.task_results(rid, slug)))
                    for t in lab.tasks:
                        verdict = prov.validate_task(rid, slug, t.id)
                        self.assertTrue(verdict[0], f"{slug} {t.id}: {verdict}")
                finally:
                    prov.terminate(rid)

    def test_lab_slugs_are_not_rerouted_to_other_graders(self):
        # slugs sharing substrings with other families (git, fw/firewalld, vmware, aws ...) are avoided; prove dispatch order
        for slug in ("lx-fw-zone-persist", "lx-log-top-offender", "sh-getopts-cli"):
            with self.subTest(slug=slug):
                prov, rid, ls = self._provision(slug)
                try:
                    ctx = prov._task_context(rid, slug)
                    self.assertEqual(ctx[2], "linux")
                finally:
                    prov.terminate(rid)
