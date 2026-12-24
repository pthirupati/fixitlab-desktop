"""Regressions found by running every lab (tools/verify_labs.py)."""
from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.marker_fixes import MARKER_PATHS
from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.labs.provisioner.simulation.shell import SimulationStreamHolder, _join_continuation
from apps.labs.provisioner.simulation.validation import _marker_paths_by_slug


class ContinuationTests(SimpleTestCase):
    def test_unfinished_commands_wait_for_more_input(self):
        for text in ("cat <<EOF\nbody", "echo 'open", "ls |", "true &&", "echo a \\"):
            self.assertIsNone(_join_continuation(text), text)
        self.assertEqual(_join_continuation("cat <<EOF\nbody\nEOF"), "cat <<EOF\nbody\nEOF")
        self.assertIsNotNone(_join_continuation("echo done"))

    def test_heredoc_typed_line_by_line_writes_the_file(self):
        shell = RHELShell()
        holder = SimulationStreamHolder(shell.run, prompt="root@lab:~# ", shell=shell)
        for key in "cat > /tmp/a.sh <<'EOF'\recho one\recho two\rEOF\r":
            holder.send(key.encode())
        self.assertEqual(shell.state.read_file("/tmp/a.sh").split(), ["echo", "one", "echo", "two"])


class ShellCommandTests(SimpleTestCase):
    def setUp(self):
        self.shell = RHELShell()

    def test_sed_applies_regular_expressions(self):
        self.shell.state.write_file("/tmp/c", "bind 10.0.0.1\n")
        self.shell.run("sed -i 's/^bind .*/bind 127.0.0.1/' /tmp/c")
        self.assertEqual(self.shell.state.read_file("/tmp/c").strip(), "bind 127.0.0.1")

    def test_printf_and_blkid_uuid(self):
        self.assertEqual(self.shell.run("printf '%s\\n' hi").strip(), "hi")
        self.assertNotIn(":", self.shell.run("blkid -s UUID -o value /dev/sda1"))

    def test_check_sh_without_a_lab_session_is_not_found(self):
        self.assertIn("command not found", self.shell.run("bash check.sh"))
        self.assertEqual(self.shell.state.last_exit_code, 127)

    def test_a_real_check_sh_file_still_runs(self):
        self.shell.state.write_file(self.shell.state.resolve_path("check.sh"), "echo mine\n")
        self.assertIn("mine", self.shell.run("bash check.sh"))


class MarkerTableTests(SimpleTestCase):
    def test_marker_labs_are_graded_without_the_scripts_folder(self):
        self.assertIs(_marker_paths_by_slug(), MARKER_PATHS)
        self.assertGreater(len(MARKER_PATHS), 400)


class ToolSyntaxTests(SimpleTestCase):
    def test_kubectl_accepts_global_flags_before_the_subcommand(self):
        out = RHELShell().run("kubectl -n kube-system get pods")
        self.assertNotIn("unknown command", out)

    def test_firewall_cmd_lists_ports(self):
        self.assertNotIn("not", RHELShell().run("firewall-cmd --list-ports").lower())


class PoweredOffTests(SimpleTestCase):
    def test_ipmitool_is_out_of_band(self):
        shell = RHELShell()
        shell.state._host_powered_off = True
        self.assertIn("powered off", shell.run("echo hi"))
        self.assertNotIn("powered off", shell.run("ipmitool chassis power on"))
