"""Graded Windows labs must reach their own graders through the production dispatcher.

Slugs such as dns-*, dhcp-*, gpo-*, smb-*, ntfs-*, iis-* and windows-* collide with slug-substring branches of
`SimulationProvisioner.run_validation`. This provisions each lab as a real LabSession, grades it through that dispatcher
(must fail with no work, pass after the lab's own fix), and checks the per-task API reaches the Windows engine.
"""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import windows_engine as we
from tests import AuthMixin, ScenarioMixin
from tests.test_windows_labs import FIXES as FIXES_A
from tests.test_windows_labs_ops import FIXES as FIXES_B

FIXES = {**FIXES_A, **FIXES_B}

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class WindowsLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"Windows {slug[-12:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="windows", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, cmds in FIXES.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")

                    tasks = prov.task_results(resource_id, slug)
                    self.assertTrue(tasks and len(tasks) >= 3, f"{slug}: no per-task results reached the provisioner")
                    self.assertFalse(tasks[-1]["done"])
                    first_ok, _ = prov.validate_task(resource_id, slug, tasks[0]["id"])
                    self.assertFalse(first_ok)

                    we.get_state(sid, slug)
                    for c in cmds:
                        expect_fail = c.startswith("!")
                        res = we.apply_action(sid, "powershell", {"command": c.lstrip("!")})
                        self.assertEqual(res["ok"], not expect_fail, f"{slug}: {c}: {res.get('stderr')}")
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(t["done"] for t in prov.task_results(resource_id, slug)))
                    ok, _ = prov.validate_task(resource_id, slug, tasks[-1]["id"])
                    self.assertTrue(ok)
                finally:
                    prov.terminate(resource_id)
                    we.drop_session(sid)

    def test_the_terminal_shell_uses_the_graded_console(self):
        slug = "ad-user-account-locked"
        prov, resource_id, lab = self._provision(slug)
        try:
            we.get_state(str(lab.id), slug)
            code, out = prov.execute_command(resource_id, "Get-ADUser -Bogus x")
            self.assertNotEqual(code, 0)
            self.assertIn("parameter cannot be found", out)
            code, out = prov.execute_command(resource_id, "Search-ADAccount -LockedOut")
            self.assertIn("jsmith", out)
            code, out = prov.execute_command(resource_id, "Unlock-ADAccount jsmith")
            passed, _ = prov.run_validation(resource_id, STUB_CHECK, slug)
            self.assertFalse(passed, "a lone Unlock-ADAccount through the terminal must not pass this lab")
        finally:
            prov.terminate(resource_id)
            we.drop_session(str(lab.id))
