"""Ordinary Linux chores on a simulated GPU node, and the shortcuts the depth labs must not accept."""

from django.test import SimpleTestCase

from apps.vmware_sim import gpu_shell as sh
from apps.vmware_sim.gpu_labs import LABS
from apps.vmware_sim.gpu_vendor_specs import SPECS
from tests.test_gpu_vendor_labs import fresh


def run(S, line):
    res = sh.run_line(S, line)
    return res["out"]


class HostToolTests(SimpleTestCase):
    def test_packages_install_list_and_remove(self):
        for slug in ("nv-driver-upgrade", "amd-rocm-upgrade"):
            with self.subTest(slug=slug):
                S = fresh(slug)
                self.assertNotIn("/usr/bin/htop", run(S, "which htop"))
                self.assertIn("Setting up htop", run(S, "apt-get install -y htop"))
                self.assertIn("/usr/bin/htop", run(S, "which htop"))
                self.assertIn("Status: install ok installed", run(S, "dpkg -s htop"))
                self.assertIn("htop/jammy", run(S, "apt list --installed"))
                self.assertIn("install htop", run(S, "cat /var/log/dpkg.log"))
                self.assertIn("Removing htop", run(S, "apt-get remove -y htop"))
                self.assertNotIn("htop/jammy,now", run(S, "apt list --installed"))
                self.assertIn("not installed", run(S, "dpkg -s htop"))

    def test_services_and_logs_can_be_listed(self):
        S = fresh("nv-driver-upgrade")
        for line in ("systemctl list-units", "systemctl list-unit-files", "systemctl --failed", "journalctl -n 5",
                     "journalctl -p err --no-pager", "tail -f /var/log/syslog", "apt-cache policy htop"):
            with self.subTest(line=line):
                out = run(S, line)
                self.assertNotIn("command not found", out, line)
        self.assertIn(".service", run(S, "systemctl list-unit-files"))
        self.assertGreaterEqual(len(run(S, "journalctl --no-pager").splitlines()), len(run(S, "journalctl -e").splitlines()))


class ShortcutTests(SimpleTestCase):
    def assert_not_solved(self, slug, lines):
        S = fresh(slug)
        for line in lines:
            sh.run_line(S, line)
        ok, _ = LABS.validate(S, slug)
        self.assertFalse(ok, slug)

    def test_firmware_is_not_activated_by_a_warm_reboot(self):
        for slug in ("nv-firmware-baseline", "amd-firmware-baseline"):
            with self.subTest(slug=slug):
                self.assert_not_solved(slug, [x.replace("ipmitool chassis power cycle", "reboot") for x in SPECS[slug]["solution"]])

    def test_leaving_out_the_repair_leaves_the_lab_unsolved(self):
        cases = {
            "nv-secure-boot-install": "mokutil --import",
            "nv-hpl-regression": "systemctl disable",
            "nv-apt-broken-upgrade": "--fix-broken",
            "amd-apt-broken-upgrade": "--fix-broken",
            "amd-perf-regression": "sed -i",
        }
        for slug, needle in cases.items():
            with self.subTest(slug=slug):
                lines = [x for x in SPECS[slug]["solution"] if needle not in x]
                self.assertLess(len(lines), len(SPECS[slug]["solution"]))
                self.assert_not_solved(slug, lines)
