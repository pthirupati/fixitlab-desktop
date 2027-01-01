"""Consequence probes for the graded Linux terminal: an action that reports success must be visible everywhere."""
import re
import uuid

from django.test import TestCase

from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine


class GradedConsequences(TestCase):
    def setUp(self):
        self.engine = UnifiedSimulationEngine(scenario_slug="academy-linux-003-operate-systemd-services", simulation_type="rhel")
        self.engine.shell.state.session_id = str(uuid.uuid4())
        self.assertTrue(self.engine.shell.state.__dict__["lx"]["active"])

    def run_line(self, line):
        out = str(self.engine._handle_shell(line))  # noqa: SLF001
        return out, self.engine.shell.state.last_exit_code

    def out(self, line):
        return self.run_line(line)[0]

    def test_package_service_has_a_process_and_a_socket(self):
        self.out("dnf install -y nginx")
        self.out("systemctl enable --now nginx")
        pid = self.out("pgrep -o nginx").strip()
        self.assertRegex(pid, r"^\d+$")
        self.assertIn(f"pid={pid},", self.out("ss -tlnp"))
        self.assertIn("nginx", self.out("ps aux"))
        self.out(f"kill -9 {pid}")
        self.assertNotIn(":80 ", self.out("ss -tlnp"))
        self.assertNotIn("nginx: master", self.out("ps aux"))

    def test_sshd_stop_and_start(self):
        self.assertIn("pid=412", self.out("ss -tlnp"))
        self.out("systemctl stop sshd")
        self.assertNotIn("sshd", self.out("ps aux"))
        self.assertNotIn(":22 ", self.out("ss -tlnp"))
        self.out("systemctl start sshd")
        self.assertEqual(self.out("systemctl is-active sshd").strip(), "active")
        self.assertIn("sshd", self.out("ps aux"))
        self.assertIn(":22 ", self.out("ss -tlnp"))

    def test_sshd_cannot_start_without_its_config(self):
        self.out("systemctl stop sshd")
        self.out("rm /etc/ssh/sshd_config")
        out, rc = self.run_line("systemctl start sshd")
        self.assertNotEqual(rc, 0, out)
        self.assertNotEqual(self.out("systemctl is-active sshd").strip(), "active")

    def test_is_active_answers_for_every_unit(self):
        self.assertEqual(len(self.out("systemctl is-active sshd crond chronyd").split()), 3)

    def test_dd_fills_the_disk_and_writes_then_fail(self):
        out, rc = self.run_line("dd if=/dev/zero of=/var/big bs=1M count=100000")
        self.assertEqual(rc, 1)
        self.assertIn("No space left on device", out)
        self.assertIn("100%", self.out("df -h /"))
        self.assertIn("No space left on device", self.out("echo more > /var/more"))
        self.out("rm -f /var/big")
        self.assertNotIn("100%", self.out("df -h /"))

    def test_downed_link_has_no_routes(self):
        self.assertIn("default via", self.out("ip route"))
        self.out("ip link set eth0 down")
        self.assertNotIn("eth0", self.out("ip route"))
        self.out("ip link set eth0 up")
        self.assertIn("default via", self.out("ip route"))

    def test_journal_and_messages_agree_on_the_time(self):
        self.out("logger realism-probe")
        journal = next(l for l in self.out("journalctl -n 20").splitlines() if "realism-probe" in l)
        messages = next(l for l in self.out("grep realism-probe /var/log/messages").splitlines() if "realism-probe" in l)
        # Same moment, each in its own format: journalctl's short output pads the day with a zero ("Jan 01"),
        # a traditional syslog file with a space ("Jan  1").
        self.assertRegex(journal, r"^[A-Z][a-z]{2} \d\d ")
        self.assertEqual(messages[:9], f"{journal[:4]}{int(journal[4:6]):2d}{journal[6:9]}")

    def test_reboot_drops_runtime_only_changes(self):
        for line in ("setenforce 0", "sysctl -w net.ipv4.ip_forward=1", "ip addr add 10.0.0.99/24 dev eth0"):
            self.out(line)
        self.out("reboot")
        self.assertEqual(self.out("getenforce").strip(), "Enforcing")
        self.assertTrue(self.out("sysctl net.ipv4.ip_forward").strip().endswith("0"))
        self.assertNotIn("10.0.0.99", self.out("ip addr show eth0"))
        self.assertIn("up 0 min", self.out("uptime"))
        self.assertIn("crond", self.out("ps aux"))
        self.assertTrue(re.search(r"sshd", self.out("ss -tlnp")))
