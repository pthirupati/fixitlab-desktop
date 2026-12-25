"""Terminal hardening: bounded memory, compound commands in scripts, quoting, chmod and the Python gate."""
import sys
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation import py_labs
from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from common import learner_sandbox


class _Shell(SimpleTestCase):
    def setUp(self):
        self.sh = RHELShell()

    def out(self, line):
        return self.sh.run(line)


class LimitTests(_Shell):
    def test_doubling_a_string_stops(self):
        for line in ("x=aaaaaaaaaa; for i in $(seq 1 40); do x=$x$x; done", "x=a; while true; do x=$x$x; done"):
            self.assertIn("argument list too long", self.out(line))
        self.assertLessEqual(len(self.sh.state.env["x"]), 131_072)

    def test_files_output_and_generators_are_bounded(self):
        self.out("y=aaaaaaaaaaaaaaaa; for i in $(seq 1 12); do y=$y$y; done")
        self.out("echo $y > /tmp/big")  # doubling the file reaches the cap quickly, even on a loaded machine
        self.assertIn("File too large", self.out("for i in 1 2 3 4 5 6; do cat /tmp/big >> /tmp/big; done"))
        self.assertLess(len(self.out("for i in $(seq 1 99); do cat /tmp/big; done")), 3_000_000)
        for line in ("echo {1..1000000000}", "echo {1..1000}{1..1000}", "seq 1 1000000000", "printf '%100000000s' a"):
            self.assertIn("too large", self.out(line), line)

    def test_huge_powers_are_not_computed(self):
        self.assertEqual(self.out("echo $((9**9**9)) $((1<<999999999))"), "0 0")
        self.assertEqual(self.out("echo $((2**10))"), "1024")

    def test_deep_nesting_and_odd_values_answer_with_a_message(self):
        for line in ("if " * 200, "if true; then " * 200 + "echo; " + "fi; " * 200, "(( " + "1+" * 3000 + "1 ))",
                     "echo " + "$(echo " * 600 + "a" + ")" * 600, "head -n abc /etc/hosts", "journalctl -u",
                     "nl -w abc /etc/hosts", "nl -v x /etc/hosts", "fold -w abc /etc/hosts", "expand -t x /etc/hosts"):
            self.assertIsInstance(self.out(line), str, line[:40])


class CompoundTests(_Shell):
    def test_loops_after_and_or_and_inside_substitution(self):
        self.assertEqual(self.out("true && for i in 1; do echo $i; done"), "1")
        self.assertEqual(self.out("false || { echo z; }"), "z")
        self.assertEqual(self.out('x=$(for i in 1 2; do echo $i; done); echo "$x"'), "1 2")
        self.assertEqual(self.out("for i in 1; do echo $i; done && echo after"), "1\nafter")
        self.assertEqual(self.out("false && { echo no; } || echo yes"), "yes")
        self.assertEqual(self.out("for i in 1; do [[ 1 == 1 && 2 == 2 ]] && echo y; done"), "y")

    def test_multi_line_script(self):
        self.out("cat > /tmp/s.sh <<'EOF'\n#!/bin/bash\nfor f in a b\ndo\n  echo $f\ndone\n"
                 "cat <<END\nx && y\nEND\nexit 3\necho never\nEOF")
        self.assertEqual(self.out("bash /tmp/s.sh"), "a\nb\nx && y")
        self.assertEqual(self.sh.state.last_exit_code, 3)


    def test_functions_and_script_arguments(self):
        self.out("cat > /tmp/f.sh <<'EOF'\ngreet() {\n  echo hello $1\n  return 2\n}\nfor n in \"$@\"; do greet $n; done\n"
                 "echo $? $# $1\nEOF")
        self.assertEqual(self.out("bash /tmp/f.sh a b"), "hello a\nhello b\n2 2 a")
        self.assertEqual(self.out("up() { echo up $1; }; up web"), "up web")


    def test_nmcli_connection_modify_applies_on_up(self):
        name = next(n for n in self.sh.state.network_ifs if n != "lo")
        self.assertEqual(self.out(f"nmcli connection modify {name} ipv4.method manual ipv4.addresses 10.9.0.5/24"), "")
        self.out(f"nmcli connection up {name}")
        self.assertIn("10.9.0.5/24", self.out(f"nmcli connection show {name}"))
        self.assertEqual(self.sh.state.network_ifs[name]["addrs"], ["10.9.0.5/24"])
        self.assertIn("unknown connection", self.out("nmcli con mod nope ipv4.method auto"))

    def test_set_default_accepts_the_target_suffix(self):
        sh = self.sh
        from apps.labs.provisioner.simulation import lw_sys
        result = lw_sys.cmd_systemctl(sh, ["set-default", "multi-user.target"])
        self.assertEqual(getattr(result, "code", None), 0, result)


class HarnessCwdTests(SimpleTestCase):
    def test_case_with_a_working_directory_reports_a_result(self):
        import subprocess, tempfile
        from apps.labs.provisioner.simulation import script_runner as sr
        case = sr.ScriptCase(id="c", task="t", files={"sub/in.txt": "x\n"}, cwd="sub")
        with tempfile.TemporaryDirectory() as tmp:  # the script here is this test's own fixture
            out = subprocess.run(["bash", "-c", sr.build_harness("cat in.txt\n", [case])], cwd=tmp,
                                 capture_output=True, text=True, timeout=30).stdout
        self.assertIn("@@CASE 0 0", out)
        self.assertIn("@@OUT eAo=", out)


class QuotingAndModeTests(_Shell):
    def test_quoted_angle_brackets_are_text(self):
        self.assertEqual(self.out('echo "<html>"'), "<html>")
        self.out("echo '<p>hi</p>' >/tmp/i.html")
        self.assertEqual(self.out("cat /tmp/i.html"), "<p>hi</p>")
        self.out("echo hi>/tmp/g; echo '>' >> /tmp/g")
        self.assertEqual(self.out("cat /tmp/g"), "hi\n>")
        self.out("echo x > ~/t")
        self.assertEqual(self.out("cat ~/t"), "x")
        self.assertEqual(self.out("echo err >&2"), "err")
        self.out("ls /nope >/tmp/e 2>&1")
        self.assertIn("No such file", self.out("cat /tmp/e"))

    def test_symbolic_chmod_then_run(self):
        self.out("echo 'echo ran' > /tmp/b.sh")
        self.assertIn("Permission denied", self.out("/tmp/b.sh"))
        self.out("chmod +x /tmp/b.sh")
        self.assertEqual(self.out("/tmp/b.sh"), "ran")
        self.assertEqual(self.sh.state.vfs["/tmp/b.sh"]["mode"], "755")
        self.assertIn("invalid mode", self.out("chmod abc /tmp/b.sh"))


class PythonGateTests(SimpleTestCase):
    """Without a usable sandbox the lab terminal refuses, and the labs that need it say why."""

    def _without_sandbox(self):
        return mock.patch.object(learner_sandbox, "available", return_value=False)

    @override_settings(LEARNER_CODE_SANDBOX=True)
    def test_nothing_runs_and_the_lab_says_so(self):
        with self._without_sandbox(), mock.patch("apps.labs.code_exec._execute") as execute:
            sh = RHELShell(scenario_slug="sim-python-flask-500")
            py_labs.install(sh, "sim-python-flask-500")
            for line in ("python3 app.py", "python3 -c 'print(1)'"):
                self.assertIn(learner_sandbox.NO_SANDBOX, sh.run(line))
            sh.run("pip install flask")
            self.assertIn(learner_sandbox.NO_SANDBOX, sh.run("flask --app app run"))
            self.assertIn(learner_sandbox.NO_SANDBOX, sh.run("cat /opt/app/README.md"))
            self.assertEqual(py_labs.grade(sh.state, "sim-python-flask-500"), (False, py_labs.NO_SANDBOX))
            self.assertIn("not available", RHELShell().run("python3 -c 'print(1)'"))
            execute.assert_not_called()

    @override_settings(LEARNER_CODE_SANDBOX=True)
    def test_other_systems_refuse(self):
        learner_sandbox._probe.cache_clear()
        self.addCleanup(learner_sandbox._probe.cache_clear)
        with mock.patch.object(sys, "platform", "win32"):
            self.assertFalse(py_labs.can_run_python())

    def test_env_lab_needs_the_right_key_and_a_real_read(self):
        source = py_labs.LABS["sim-python-env-missing"]["files"]["main.py"]
        self.assertTrue(py_labs._reads_env(source, "APP_API_KEY"))
        self.assertTrue(py_labs._reads_env("import os\nos.getenv('APP_API_KEY')", "APP_API_KEY"))
        self.assertFalse(py_labs._reads_env("# APP_API_KEY\nprint('APP_API_KEY')", "APP_API_KEY"))
        with mock.patch.object(py_labs, "can_run_python", return_value=True):
            sh = RHELShell(scenario_slug="sim-python-env-missing")
            py_labs.install(sh, "sim-python-env-missing")
            sh.run("export APP_API_KEY=x")
            self.assertIn("not to the key", py_labs.grade(sh.state, "sim-python-env-missing")[1])


class LabToolGapTests(SimpleTestCase):
    """Files and tools the supply-chain, mesh, telemetry and storage labs refer to."""

    def _lab(self, slug):
        from apps.labs.provisioner.simulation import tech_cli

        sh = RHELShell(scenario_slug=slug)
        sh.state.scenario_slug = slug
        tech_cli.install(sh)
        return sh

    def test_supply_chain_files_and_formats(self):
        sh = self._lab("devsecops-sbom-missing")
        self.assertIn("claims were validated", sh.run("cosign verify --key cosign.pub billing:2.1"))
        self.assertIn('"CycloneDX"', sh.run("trivy image --format cyclonedx billing:2.1"))

    def test_conftest_evaluates_or_refuses(self):
        sh = self._lab("devsecops-policy")
        sh.run("mkdir -p policy")
        sh.run("cat > policy/k.rego <<'EOF'\npackage main\n\ndeny[msg] {\n  c := input.spec.containers[_]\n"
               "  endswith(c.image, \":latest\")\n  msg := sprintf(\"%s uses latest\", [c.name])\n}\nEOF")
        sh.run("printf 'spec:\\n  containers:\\n  - name: web\\n    image: nginx:latest\\n' > pod.yaml")
        self.assertIn("FAIL - pod.yaml - main - web uses latest", sh.run("conftest test pod.yaml"))
        self.assertEqual(sh.state.last_exit_code, 1)
        sh.run("sed -i 's/nginx:latest/nginx:1.25/' pod.yaml")
        self.assertIn("1 tests, 1 passed", sh.run("conftest test pod.yaml"))
        sh.run("cat > policy/k.rego <<'EOF'\npackage main\ndeny[msg] {\n  count(input.x) > 0\n  msg := \"x\"\n}\nEOF")
        self.assertIn("nothing was tested", sh.run("conftest test pod.yaml"))
        self.assertEqual(sh.state.last_exit_code, 1)

    def test_collector_config_and_multipath_files(self):
        sh = self._lab("academy-opentelemetry-001-learn")
        self.assertIn("receivers:", sh.run("cat /etc/otelcol/config.yaml"))
        self.assertEqual(sh.run("otelcol validate --config /etc/otelcol/config.yaml"), "")
        sh = self._lab("rhel-multipathd-down")
        self.assertIn("defaults", sh.run("cat /etc/multipath.conf"))
        sh = self._lab("dellemc-single-path-redundancy")
        self.assertEqual(sh.run("multipath -ll").count("active ready running"), 1)
        sh = self._lab("linux-multipath-setup")
        self.assertIn("No such file", sh.run("cat /etc/multipath.conf"))
