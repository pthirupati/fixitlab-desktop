"""The Windows product labs through the production dispatcher: untouched fails, the documented fix passes, damage is caught."""
from apps.vmware_sim import windows_engine as we
from apps.vmware_sim.windows_product import WLABS
from tests import test_windows_lab_dispatch as dispatch


class WindowsProductLabTests(dispatch.WindowsLabDispatchTests):
    test_the_terminal_shell_uses_the_graded_console = None

    def _run(self, sid, commands):
        for c in commands:
            res = we.apply_action(sid, "powershell", {"command": c})
            self.assertTrue(res["ok"], f"{c}: {res.get('stderr')}")

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, lab_def in WLABS.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, dispatch.STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertFalse(tasks[0]["done"])
                    self.assertFalse(tasks[-1]["done"])
                    we.get_state(sid, slug)
                    self._run(sid, lab_def["fix"])
                    passed, msg = prov.run_validation(resource_id, dispatch.STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(t["done"] for t in prov.task_results(resource_id, slug)))
                    self.assertTrue(lab_def["damage"])
                    self._run(sid, lab_def["damage"])
                    passed, msg = prov.run_validation(resource_id, dispatch.STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug}: damage {lab_def['damage']} not caught")
                finally:
                    prov.terminate(resource_id)
                    we.drop_session(sid)

    def test_cmdlets_stay_unknown_in_other_labs(self):
        slug = "ad-user-account-locked"
        prov, resource_id, lab = self._provision(slug)
        try:
            we.get_state(str(lab.id), slug)
            for c in ("Get-ClusterNode", "dcdiag"):
                code, _ = prov.execute_command(resource_id, c)
                self.assertNotEqual(code, 0, c)
        finally:
            prov.terminate(resource_id)
            we.drop_session(str(lab.id))
