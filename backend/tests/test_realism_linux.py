"""Realism probes: do something in the terminal, then check every consequence a real host would show (docs/REALISM.md)."""

import re
import time

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.sim_persistence import restore_engine, snapshot_engine
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine


class Probe(SimpleTestCase):
    def setUp(self):
        self.engine = UnifiedSimulationEngine(scenario_slug="", simulation_type="rhel")
        self.sh = self.engine.shell

    def run_(self, line):
        return str(self.sh.run(line))

    @property
    def rc(self):
        return self.sh.state.last_exit_code

    def install_nginx(self):
        self.run_("dnf install -y nginx")
        self.run_("systemctl start nginx")


class ServiceConsequences(Probe):
    def test_started_service_has_process_socket_status_and_journal(self):
        self.install_nginx()
        self.assertIn("nginx", self.run_("ps aux"))
        pid = self.run_("pgrep -o nginx").split()[0]
        self.assertIn(f"Main PID: {pid}", self.run_("systemctl status nginx"))
        self.assertIn(f"pid={pid}", self.run_("ss -tlnp"))
        self.assertIn("Started", self.run_("journalctl -u nginx"))

    def test_stopped_service_is_gone_everywhere(self):
        self.run_("systemctl stop sshd")
        self.assertNotIn("sshd", self.run_("ps aux"))
        self.assertNotIn(":22 ", self.run_("ss -tlnp"))
        self.assertIn("Stopped", self.run_("journalctl -u sshd"))

    def test_status_and_journal_carry_the_real_time(self):
        self.run_("systemctl restart sshd")
        today = time.strftime("%Y-%m-%d", time.gmtime())
        self.assertIn(today, self.run_("systemctl status sshd"))
        self.assertIn(time.strftime("%b %d", time.gmtime()), self.run_("journalctl -u sshd -n 1"))
        self.assertNotIn("Jun 14", self.run_("journalctl"))

    def test_restart_replaces_the_process(self):
        before = self.run_("pgrep sshd")
        self.run_("systemctl restart sshd")
        self.assertNotEqual(before, self.run_("pgrep sshd"))

    def test_killed_main_process_fails_the_unit(self):
        self.install_nginx()
        self.run_("kill -9 " + self.run_("pgrep -o nginx").split()[0])
        self.assertIn("failed", self.run_("systemctl status nginx"))
        self.assertNotIn(":80 ", self.run_("ss -tlnp"))
        self.assertIn("refused", self.run_("curl -s http://localhost"))

    def test_masked_unit_cannot_start(self):
        self.run_("systemctl stop crond")
        self.run_("systemctl mask crond")
        self.assertIn("masked", self.run_("systemctl start crond"))
        self.assertNotIn("crond", self.run_("ps aux"))

    def test_deleted_config_stops_a_restart(self):
        self.run_("rm -f /etc/ssh/sshd_config")
        self.assertIn("failed", self.run_("systemctl restart sshd"))
        self.assertIn("failed", self.run_("systemctl is-active sshd"))


class RebootConsequences(Probe):
    def test_reboot_applies_boot_semantics(self):
        self.install_nginx()
        self.run_("systemctl stop sshd")
        self.run_("ip addr add 10.0.0.99/24 dev eth0")
        self.run_("sysctl -w net.ipv4.ip_forward=1")
        self.run_("setenforce 0")
        old = self.run_("pgrep nginx")
        self.run_("reboot")
        self.assertIn("up 0 min", self.run_("uptime"))
        self.assertEqual(self.run_("systemctl is-active sshd"), "active")      # enabled: starts again
        self.assertEqual(self.run_("systemctl is-active nginx"), "inactive")   # started but never enabled
        self.assertNotIn(old.split()[0], self.run_("pgrep nginx").split())
        self.assertNotIn("10.0.0.99", self.run_("ip addr show eth0"))
        self.assertIn("= 0", self.run_("sysctl net.ipv4.ip_forward"))
        self.assertEqual(self.run_("getenforce"), "Enforcing")


class Accounts(Probe):
    def test_useradd_creates_home_and_userdel_removes_it(self):
        self.run_("useradd bob")
        self.assertIn("bob", self.run_("ls /home"))
        self.assertIn("uid=1000(bob)", self.run_("su - bob -c id"))
        self.assertIn("bob", self.run_("journalctl -n 5"))
        self.run_("userdel -r bob")
        self.assertNotIn("bob", self.run_("ls /home"))

    def test_crontab_is_kept(self):
        self.run_("echo '* * * * * date' | crontab -")
        self.assertIn("* * * * * date", self.run_("crontab -l"))
        self.run_("crontab -r")
        self.assertIn("no crontab", self.run_("crontab -l"))

    def test_logger_reaches_journal_and_messages(self):
        self.run_("logger probe-entry")
        self.assertIn("probe-entry", self.run_("journalctl -n 3"))
        self.assertIn("probe-entry", self.run_("tail -3 /var/log/messages"))


class Disk(Probe):
    def used(self):
        return int(self.run_("df /").splitlines()[1].split()[2])

    def test_files_change_df_and_a_full_disk_refuses_writes(self):
        before = self.used()
        self.run_("fallocate -l 1G /var/big.img")
        self.assertAlmostEqual(self.used() - before, 1024 * 1024, delta=64)
        self.run_("dd if=/dev/zero of=/var/fill bs=1M count=100000")
        self.assertIn("No space left", self.run_("echo hello > /var/more"))
        self.assertIn("100%", self.run_("df -h /"))
        self.assertIn("No space left", self.run_("fallocate -l 1G /var/other"))
        self.run_("rm -f /var/big.img /var/fill")
        self.assertAlmostEqual(self.used(), before, delta=64)
        self.run_("echo hello > /var/more")
        self.assertEqual(self.rc, 0)

    def test_human_df(self):
        self.assertRegex(self.run_("df -h /"), r"\d+G")

    def test_unmounted_filesystem_hides_its_files(self):
        for line in ("pvcreate /dev/sdb", "vgcreate vg1 /dev/sdb", "lvcreate -L 1G -n lv1 vg1",
                     "mkfs.xfs /dev/vg1/lv1", "mkdir /data", "mount /dev/vg1/lv1 /data", "echo abc > /data/f"):
            self.run_(line)
        self.run_("umount /data")
        self.assertIn("No such file", self.run_("cat /data/f"))
        self.run_("mount /dev/vg1/lv1 /data")
        self.assertEqual(self.run_("cat /data/f"), "abc")


class Network(Probe):
    def test_link_down_takes_routes_and_reachability(self):
        self.run_("ip link set eth0 down")
        self.assertNotIn("default", self.run_("ip route"))
        self.assertIn("unreachable", self.run_("ping -c 1 10.0.0.1"))
        self.run_("ip link set eth0 up")
        self.assertIn("default", self.run_("ip route"))
        self.assertIn("1 received", self.run_("ping -c 1 10.0.0.1"))

    def test_broken_resolver_stops_names_resolving(self):
        self.run_("echo nameserver 0.0.0.0 > /etc/resolv.conf")
        self.assertNotIn("93.184", self.run_("dig example.com"))

    def test_curl_names_the_host_it_could_not_resolve(self):
        self.assertNotIn("host: http", self.run_("curl http://nowhere.invalid/x"))

    def test_firewalld_state_follows_the_service(self):
        self.assertEqual(self.run_("firewall-cmd --state"), "running")
        self.run_("systemctl stop firewalld")
        self.assertIn("not running", self.run_("firewall-cmd --list-all"))
        self.assertNotEqual(self.rc, 0)

    def test_sysctl_shows_in_proc(self):
        self.run_("sysctl -w net.ipv4.ip_forward=1")
        self.assertEqual(self.run_("cat /proc/sys/net/ipv4/ip_forward"), "1")


class Reload(Probe):
    def test_state_survives_a_session_reload(self):
        self.install_nginx()
        for line in ("useradd bob", "systemctl stop crond", "sysctl -w vm.swappiness=10", "fallocate -l 1G /var/big.img",
                     "firewall-cmd --permanent --add-port=8080/tcp", "setenforce 0", "logger before-reload"):
            self.run_(line)
        views = ("ps aux", "systemctl status nginx", "journalctl -u crond", "ss -tlnp", "df /", "sysctl vm.swappiness",
                 "ls /home", "getenforce", "firewall-cmd --permanent --list-ports", "uptime -s", "journalctl -n 2")
        clean = lambda text: re.sub(r"\d+(s|min \d+s) ago", "", text)
        before = [clean(self.run_(v)) for v in views]
        self.sh = restore_engine(snapshot_engine(self.engine)).shell
        for view, expected in zip(views, before):
            self.assertEqual(clean(self.run_(view)), expected, view)


class MountedDiskSize(Probe):
    def test_df_shows_the_size_of_the_disk_that_was_formatted(self):
        from apps.labs.provisioner.simulation.rhel_os import SimBlockDevice
        self.sh.state.block_devices["/dev/sdq"] = SimBlockDevice("/dev/sdq", "20G", "disk", present=True)
        self.run_("mkfs.xfs /dev/sdq")
        self.run_("mkdir -p /data")
        self.run_("mount /dev/sdq /data")
        self.assertIn("20G", self.run_("lsblk /dev/sdq"))
        row = self.run_("df -h /data").splitlines()[-1]
        self.assertEqual(row.split()[1], "20G", row)
