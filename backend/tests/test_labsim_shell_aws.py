"""Compound shell syntax, input redirection, text filters, the Python project labs and the AWS CLI."""

from django.test import SimpleTestCase, override_settings

from common import learner_sandbox

from apps.labs.provisioner.simulation import py_labs
from apps.labs.provisioner.simulation.rhel_shell import RHELShell


class ShellLanguageTests(SimpleTestCase):
    def setUp(self):
        self.sh = RHELShell()

    def out(self, line):
        return self.sh.run(line)

    def test_loops_conditionals_and_case(self):
        self.assertEqual(self.out("for f in a b c; do echo $f; done"), "a\nb\nc")
        self.assertEqual(self.out("for ((i=0;i<3;i++)); do echo $i; done"), "0\n1\n2")
        self.assertEqual(self.out("i=0; while [ $i -lt 2 ]; do echo $i; ((i++)); done"), "0\n1")
        self.assertEqual(self.out("if [ -f /etc/hosts ]; then echo yes; else echo no; fi"), "yes")
        self.assertEqual(self.out("if [ -f /nope ]; then echo yes; else echo no; fi"), "no")
        self.assertEqual(self.out("x=db; case $x in web) echo 1;; db|cache) echo 2;; *) echo 3;; esac"), "2")

    def test_redirection_into_loops_and_commands(self):
        self.out("printf 'one\\ntwo\\n' > /tmp/list")
        self.assertEqual(self.out("while read n; do echo host=$n; done < /tmp/list"), "host=one\nhost=two")
        self.assertEqual(self.out("wc -l < /tmp/list").strip(), "2")
        self.assertIn("No such file", self.out("cat < /tmp/absent"))
        self.assertEqual(self.sh.state.last_exit_code, 1)

    def test_assignment_from_command_substitution(self):
        self.assertEqual(self.out("x=$(echo one two); echo \"$x\""), "one two")
        self.assertEqual(self.out("y='$x'; echo \"$y\""), "$x")
        self.assertEqual(self.out("z=\"v: $x\"; echo \"$z\""), "v: one two")
        self.assertEqual(self.out("LANG=C echo $x"), "one two")
        self.out("n=$(nosuchtool)")
        self.assertEqual(self.sh.state.last_exit_code, 127)

    def test_curl_failures_set_the_exit_status(self):
        self.out("curl http://localhost:9")
        self.assertEqual(self.sh.state.last_exit_code, 7)

    def test_python_is_never_run_without_the_os_sandbox(self):
        with override_settings(LEARNER_CODE_SANDBOX=False):
            self.assertIn("not available", self.out("python3 -c 'print(6*7)'"))

    @override_settings(LEARNER_CODE_SANDBOX=True)
    def test_python_really_runs_and_reports_errors(self):
        if not learner_sandbox.available():
            self.assertIn("not available", self.out("python3 -c 'print(6*7)'"))
            return
        self.assertEqual(self.out("python3 -c 'print(6*7)'"), "42")
        self.out("printf 'import statistics\\nprint(statistics.mean([1,2,3]))\\n' > /tmp/m.py")
        self.assertEqual(self.out("python3 /tmp/m.py"), "2")
        self.assertIn("ZeroDivisionError", self.out("python3 -c '1/0'"))
        self.assertEqual(self.sh.state.last_exit_code, 1)
        self.assertIn("SyntaxError", self.out("python3 -c 'print('"))
        self.assertIn("No such file", self.out("python3 /tmp/absent.py"))

    def test_missing_unit_is_a_failure(self):
        self.out("systemctl restart nosuchunit")
        self.assertEqual(self.sh.state.last_exit_code, 5)
        self.assertEqual(self.out("systemctl restart systemd-journald"), "")
        self.assertEqual(self.sh.state.last_exit_code, 0)

    def test_errors_are_errors(self):
        self.assertIn("syntax error", self.out("for f in a; do echo $f"))
        self.assertEqual(self.sh.state.last_exit_code, 2)
        self.assertIn("command not found", self.out("for f in a; do nosuchtool; done"))

    def test_endless_loop_is_interrupted(self):
        self.assertIn("^C", self.out("while true; do :; done"))
        self.assertEqual(self.sh.state.last_exit_code, 130)

    def test_quoted_keywords_are_text(self):
        self.assertEqual(self.out("echo 'for x in y; do'"), "for x in y; do")

    def test_filters(self):
        self.out("printf 'b\\na\\n' > /tmp/f")
        self.assertEqual(self.out("nl /tmp/f").split(), ["1", "b", "2", "a"])
        self.assertEqual(self.out("cat /tmp/f | tac"), "a\nb")


class AwsCliTests(SimpleTestCase):
    def setUp(self):
        self.sh = RHELShell()

    def out(self, line):
        return self.sh.run(line)

    def test_changes_are_visible_to_later_commands(self):
        self.assertIn("make_bucket: unit-bucket-1", self.out("aws s3 mb s3://unit-bucket-1"))
        self.assertIn("unit-bucket-1", self.out("aws s3 ls"))
        self.assertIn("BucketAlreadyExists", self.out("aws s3 mb s3://unit-bucket-1"))

    def test_errors_use_the_cli_format_and_exit_code(self):
        text = self.out("aws ec2 describe-instances --instance-ids i-missing")
        self.assertIn("An error occurred (InvalidInstanceID.NotFound) when calling the DescribeInstances operation", text)
        self.assertEqual(self.sh.state.last_exit_code, 254)
        self.assertIn("Invalid choice", self.out("aws ec2 make-me-a-sandwich"))
        self.assertIn("Invalid choice", self.out("aws nosuchservice list"))
        self.assertEqual(self.sh.state.last_exit_code, 252)

    def test_query_and_output_formats(self):
        ids = self.out("aws ec2 describe-instances --query 'Reservations[].Instances[].InstanceId' --output text")
        self.assertTrue(ids.startswith("i-"), ids)
        table = self.out("aws ec2 describe-vpcs --query 'Vpcs[].[VpcId,CidrBlock]' --output table")
        self.assertIn("DescribeVpcs", table)
        self.assertIn("| ", table)

    def test_terminals_outside_a_lab_do_not_share_an_account(self):
        self.out("aws s3 mb s3://unit-private-1")
        self.assertNotIn("unit-private-1", RHELShell().run("aws s3 ls"))


class PythonLabTests(SimpleTestCase):
    def test_every_python_project_lab_starts_failing(self):
        for slug in sorted(py_labs.LABS):
            with self.subTest(slug=slug):
                sh = RHELShell(scenario_slug=slug)
                py_labs.install(sh, slug)
                self.assertFalse(py_labs.grade(sh.state, slug)[0])
                sh.run("echo FIXED-OK >> /opt/app/main.py")
                self.assertFalse(py_labs.grade(sh.state, slug)[0], "a marker line must not pass")
