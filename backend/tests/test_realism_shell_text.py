"""Shell text tools that reported success without doing the work: checksum verification, grep -f, quoted backticks."""
import uuid

from django.test import TestCase

from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine


class BaseShell(TestCase):
    slug, kind = "", "generic"

    def setUp(self):
        self.engine = UnifiedSimulationEngine(scenario_slug=self.slug, simulation_type=self.kind)
        self.engine.shell.state.session_id = str(uuid.uuid4())

    def run_line(self, line):
        out = str(self.engine._handle_shell(line))  # noqa: SLF001
        return out, self.engine.shell.state.last_exit_code

    def test_checksum_verification(self):
        for tool in ("md5sum", "sha1sum", "sha256sum", "sha512sum"):
            self.run_line("echo original > /tmp/data")
            self.run_line(f"{tool} /tmp/data > /tmp/sums")
            self.assertEqual(self.run_line(f"{tool} -c /tmp/sums"), ("/tmp/data: OK", 0), tool)
            self.assertEqual(self.run_line(f"{tool} --status -c /tmp/sums"), ("", 0), tool)
            self.run_line("echo tampered > /tmp/data")
            out, rc = self.run_line(f"{tool} -c /tmp/sums")
            self.assertEqual(rc, 1, out)
            self.assertIn("/tmp/data: FAILED", out)
            self.run_line("rm /tmp/data")
            out, rc = self.run_line(f"{tool} --check /tmp/sums")
            self.assertEqual(rc, 1, out)
            self.assertIn("FAILED open or read", out)

    def test_checksum_list_without_checksums_fails(self):
        self.run_line("echo nothing-here > /tmp/sums")
        out, rc = self.run_line("sha256sum -c /tmp/sums")
        self.assertEqual(rc, 1, out)
        self.assertIn("no properly formatted", out)

    def test_grep_patterns_from_a_file(self):
        self.run_line("printf 'alpha\\nbeta\\ngamma\\n' > /tmp/all")
        self.run_line("printf 'alpha\\ngamma\\n' > /tmp/wanted")
        self.assertEqual(self.run_line("grep -f /tmp/wanted /tmp/all")[0].split(), ["alpha", "gamma"])
        self.assertEqual(self.run_line("grep -Fxvf /tmp/wanted /tmp/all")[0].split(), ["beta"])
        self.assertEqual(self.run_line("grep -f /tmp/absent /tmp/all")[1], 2)

    def test_single_quotes_keep_backticks_literal(self):
        self.assertEqual(self.run_line("echo 'run `hostname` first'")[0], "run `hostname` first")
        self.assertEqual(self.run_line("echo 'run $(hostname) first'")[0], "run $(hostname) first")
        host = self.run_line("hostname")[0].strip()
        self.assertEqual(self.run_line("echo \"it's `hostname`\"")[0], f"it's {host}")


class GradedShell(BaseShell):
    slug, kind = "academy-linux-003-operate-systemd-services", "rhel"
