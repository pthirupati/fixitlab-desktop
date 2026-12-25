"""Without a usable OS sandbox the desktop app must not run learner programs at all (SQL: see test_sql_guard)."""
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.labs import code_exec, playground_engine
from apps.labs.provisioner.simulation import script_runner
from common import learner_sandbox


@override_settings(LEARNER_CODE_SANDBOX=True, SANDBOX_DOCKER=False)
class NoSandboxTests(SimpleTestCase):
    def setUp(self):
        for target, name in ((learner_sandbox, "available"),):
            patcher = mock.patch.object(target, name, return_value=False)
            patcher.start()
            self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.marker = Path(tmp.name) / "ran"
        self.code = f"open({str(self.marker)!r}, 'w').write('x')"

    def assertRefused(self, message):
        self.assertIn(learner_sandbox.NO_SANDBOX, message)
        self.assertFalse(self.marker.exists(), "learner code ran without a sandbox")

    def test_nothing_is_started(self):
        with self.assertRaises(learner_sandbox.SandboxUnavailable):
            learner_sandbox.wrap(["x"], ".")
        with mock.patch("subprocess.Popen") as popen:
            rc, _, err, _ = code_exec._run_program(["x"], ".", 5)
        popen.assert_not_called()
        self.assertIsNone(rc)
        self.assertRefused(err)

    def test_grading_reports_it_and_never_passes(self):
        result = code_exec.grade_submission("python", self.code, [{"name": "t", "code": "assert True"}])
        self.assertFalse(result.all_passed)
        self.assertTrue(result.needs_review)
        self.assertRefused(result.error)

    def test_playground_code_reports_it(self):
        out = playground_engine.run_code({"language": "python"}, self.code)
        self.assertFalse(out["ok"])
        self.assertRefused(out.get("stderr") or out.get("error"))

    def test_shell_script_labs_do_not_run(self):
        results = script_runner.run_cases(f"touch {self.marker}", [script_runner.ScriptCase(id="a", task="t")])
        self.assertFalse(results[0].ran or results[0].ok)
        ran, *_, why, _tree = script_runner.run_once(f"touch {self.marker}", [], {})
        self.assertFalse(ran)
        self.assertRefused(why)


class ServerTests(SimpleTestCase):
    @override_settings(LEARNER_CODE_SANDBOX=False)
    def test_settings_without_a_sandbox_requirement_are_unchanged(self):
        self.assertEqual(learner_sandbox.wrap(["x"], "."), ["x"])
        self.assertEqual(learner_sandbox.refusal(), "")
