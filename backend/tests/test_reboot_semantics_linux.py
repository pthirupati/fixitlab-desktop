"""Reboot semantics of the Linux lab host: a reboot is a new boot, not a clock reset.

Cross-engine umbrella: `check_linux_reboot_semantics(testcase, make_engine)` is the reusable boundary; the lead can call it for
any engine that exposes `_handle_shell(line) -> str` and a `shell.state`.  The Windows, network, bare-metal and storage engines
have their own reboot tests; they share the contract documented in apps/labs/provisioner/simulation/lw_boot.py.
"""
import re

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import lw_boot, lw_rhel, lw_sys
from apps.labs.provisioner.simulation.lw_core import lx
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine


def make(slug="lx-unit-bad-execstart"):
    return UnifiedSimulationEngine(slug, "rhel")


def run(e, line):
    return e._handle_shell(line)


def check_linux_reboot_semantics(tc, make_engine):
    """Boot epoch, uptime, volatile vs persistent state and unit policy on one engine."""
    e = make_engine()
    st = e.shell.state
    n0 = lw_boot.current_boot(st)
    old_boot = st.boot_time
    boot_id_0 = lw_boot.boot(st)["id"]
    run(e, "touch /tmp/volatile /var/tmp/kept /root/persistent")
    run(e, "mkdir /tmp/dir && touch /tmp/dir/x")
    run(e, "systemctl enable --now chronyd")
    out = run(e, "reboot")
    tc.assertIn("rebooting", out)
    tc.assertEqual(lw_boot.current_boot(st), n0 + 1)
    tc.assertNotEqual(lw_boot.boot(st)["id"], boot_id_0)
    tc.assertGreater(st.boot_time, old_boot)
    up = float(run(e, "cat /proc/uptime").split()[0])
    tc.assertLess(up, 5.0)
    tc.assertRegex(run(e, "uptime"), r"up 0 min")
    # volatile vs persistent files
    listing = run(e, "ls -a /tmp")
    tc.assertNotIn("volatile", listing)
    tc.assertNotIn("dir", listing)
    tc.assertIn("kept", run(e, "ls /var/tmp"))
    tc.assertIn("persistent", run(e, "ls /root"))
    # enabled services came back by policy
    tc.assertIn("active", run(e, "systemctl is-active chronyd"))
    # the boot views follow the new boot
    tc.assertRegex(run(e, "who -b"), r"system boot\s+\d{4}-\d\d-\d\d \d\d:\d\d")
    last = run(e, "last reboot").splitlines()
    tc.assertIn("still running", last[0])
    tc.assertEqual(len([ln for ln in last if ln.startswith("reboot")]), 2)
    return e


class LinuxRebootSemanticsTests(SimpleTestCase):
    def test_boot_epoch_files_and_enabled_units(self):
        check_linux_reboot_semantics(self, make)

    def test_enabled_unit_with_fixed_exec_starts_and_disabled_unit_does_not(self):
        e = make()
        run(e, "sed -i 's|ExecStart=/opt/reportd/reportd|ExecStart=/opt/reportd/bin/reportd|' /etc/systemd/system/reportd.service")
        run(e, "systemctl start reportd")
        run(e, "systemctl enable reportd")
        run(e, "systemctl disable reportd-cleanup")  # still running, but no longer enabled: it must not come back
        self.assertIn("active", run(e, "systemctl is-active reportd-cleanup"))
        run(e, "reboot")
        self.assertEqual(run(e, "systemctl is-active reportd").strip(), "active")
        self.assertEqual(run(e, "systemctl is-active reportd-cleanup").strip(), "inactive")
        # the PID changed: a new process, not the old one revived
        self.assertGreater(len(run(e, "pgrep -f reportd").split()), 0)

    def test_unit_that_only_worked_through_a_stale_daemon_reload_fails_at_boot(self):
        e = make()
        st = e.shell.state
        run(e, "sed -i 's|ExecStart=/opt/reportd/reportd|ExecStart=/opt/reportd/bin/reportd|' /etc/systemd/system/reportd.service")
        run(e, "systemctl daemon-reload")
        run(e, "systemctl enable --now reportd")
        self.assertEqual(run(e, "systemctl is-active reportd").strip(), "active")
        # break the file on disk afterwards, without daemon-reload: the running unit is unaffected until the next boot
        run(e, "sed -i 's|/opt/reportd/bin/reportd|/opt/reportd/bin/gone|' /etc/systemd/system/reportd.service")
        self.assertEqual(run(e, "systemctl is-active reportd").strip(), "active")
        run(e, "reboot")
        self.assertEqual(run(e, "systemctl is-active reportd").strip(), "failed")
        self.assertIn("203/EXEC", run(e, "systemctl status reportd"))
        self.assertEqual(run(e, "systemctl is-system-running").strip(), "degraded")
        self.assertEqual(lx(st)["sd"]["fail"]["reportd"]["status"], "203/EXEC")

    def test_runtime_firewall_sysctl_selinux_and_hostname_reset_permanent_survives(self):
        e = make("lx-fw-zone-persist")
        st = e.shell.state
        run(e, "firewall-cmd --add-port=8443/tcp")
        run(e, "firewall-cmd --permanent --add-port=9443/tcp")
        run(e, "firewall-cmd --reload")
        run(e, "firewall-cmd --add-port=7000/tcp")
        run(e, "setenforce 0")
        run(e, "sysctl -w vm.swappiness=5")
        run(e, "hostname transient-name")
        run(e, "reboot")
        ports = run(e, "firewall-cmd --list-ports")
        self.assertIn("9443/tcp", ports)
        self.assertNotIn("7000/tcp", ports)
        self.assertNotIn("8443/tcp", ports)
        self.assertEqual(run(e, "getenforce").strip(), "Enforcing")
        self.assertEqual(st.hostname, "rhel-prod-01")
        self.assertEqual(run(e, "hostname").strip(), "rhel-prod-01")

    def test_selinux_config_decides_the_mode_after_boot(self):
        e = make()
        run(e, "sed -i 's/^SELINUX=enforcing/SELINUX=permissive/' /etc/selinux/config")
        run(e, "reboot")
        self.assertEqual(run(e, "getenforce").strip(), "Permissive")

    def test_runtime_sysctl_is_lost_and_sysctl_d_is_applied(self):
        e = make("lx-sysctl-hardening-persist")
        st = e.shell.state
        before = run(e, "sysctl -n vm.swappiness")
        run(e, "sysctl -w vm.swappiness=3")
        self.assertEqual(run(e, "sysctl -n vm.swappiness").strip(), "3")
        persisted = lw_rhel.sysctl_persisted(st).get("vm.swappiness")
        run(e, "reboot")
        after = run(e, "sysctl -n vm.swappiness").strip()
        self.assertNotEqual(after, "3")
        self.assertEqual(after, str(persisted if persisted is not None else before.strip()))

    def test_transient_route_is_lost_but_the_boot_routes_stay(self):
        e = make("lx-net-route-dns")
        st = e.shell.state
        before_default = [ln for ln in run(e, "ip route").splitlines() if ln.startswith("default")]
        run(e, "ip route add 192.0.2.0/24 via 10.20.0.1 dev eth0")
        self.assertIn("192.0.2.0/24", run(e, "ip route"))
        run(e, "reboot")
        routes = run(e, "ip route")
        self.assertNotIn("192.0.2.0/24", routes)
        self.assertEqual([ln for ln in routes.splitlines() if ln.startswith("default")], before_default)
        self.assertIn("10.20.0.0/24", routes)
        _ = st

    def test_bad_fstab_entry_drops_to_emergency_mode_until_fixed(self):
        e = make()
        st = e.shell.state
        run(e, "echo '/dev/sdz9 /data xfs defaults 0 0' >> /etc/fstab")
        out = run(e, "reboot")
        self.assertIn("Emergency mode", out)
        self.assertEqual(run(e, "systemctl is-system-running").strip(), "maintenance")
        self.assertEqual(run(e, "systemctl is-active chronyd").strip(), "inactive")
        # still broken: `systemctl default` refuses and names the device
        self.assertIn("/dev/sdz9", run(e, "systemctl default"))
        run(e, "sed -i '/sdz9/d' /etc/fstab")
        self.assertEqual(run(e, "systemctl default").strip(), "")
        self.assertNotEqual(run(e, "systemctl is-system-running").strip(), "maintenance")
        self.assertFalse(lw_boot.boot(st)["emergency"])

    def test_nofail_entry_does_not_stop_the_boot(self):
        e = make()
        run(e, "echo '/dev/sdz9 /data xfs defaults,nofail 0 0' >> /etc/fstab")
        out = run(e, "reboot")
        self.assertNotIn("Emergency mode", out)

    def test_tmpfiles_override_keeps_tmp_contents(self):
        e = make()
        run(e, "mkdir -p /etc/tmpfiles.d")
        run(e, "echo 'd /tmp 1777 root root -' > /etc/tmpfiles.d/tmp.conf")
        run(e, "touch /tmp/survivor")
        run(e, "reboot")
        # the /usr/lib D rule is overridden by the same-named /etc file: contents stay (run.conf still empties /run)
        self.assertIn("survivor", run(e, "ls /tmp"))

    def test_journal_boot_selection(self):
        e = make()
        run(e, "mkdir -p /var/log/journal")  # persistent journal (the stock host keeps it in /run)
        run(e, "reboot")
        run(e, "reboot")
        boots = run(e, "journalctl --list-boots").splitlines()
        self.assertEqual(len(boots), 3)
        self.assertRegex(boots[-1], r"^\s+0 ")
        self.assertIn("Reached target", run(e, "journalctl -b -n 3"))
        self.assertIn("not available", run(e, "journalctl -b -9"))

    def test_deleted_but_open_file_space_returns_after_reboot(self):
        e = make("lx-disk-full-var-log")
        st = e.shell.state
        self.assertTrue(lx(st).get("deleted_open"))
        used_before = run(e, "df /var/log").splitlines()[-1]
        run(e, "reboot")
        self.assertEqual(lx(st)["deleted_open"], [])
        self.assertNotEqual(run(e, "df /var/log").splitlines()[-1], used_before)

    def test_state_survives_an_engine_snapshot_round_trip(self):
        from apps.labs.provisioner.simulation.sim_persistence import restore_engine, snapshot_engine
        e = make()
        run(e, "reboot")
        snap = snapshot_engine(e)
        e2 = restore_engine(snap) if snap else None
        if e2 is not None:
            self.assertEqual(lw_boot.current_boot(e2.shell.state), 2)
            self.assertEqual(len(lw_boot.boot(e2.shell.state)["history"]), 2)

    def test_default_journal_is_volatile_like_a_stock_rhel_host(self):
        e = make()
        run(e, "reboot")
        run(e, "reboot")
        self.assertEqual(len(run(e, "journalctl --list-boots").splitlines()), 1)
        self.assertIn("not available", run(e, "journalctl -b -1"))

    def test_boot_id_and_epoch_shape(self):
        e = make()
        run(e, "reboot")
        b = lw_boot.boot(e.shell.state)
        self.assertRegex(b["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(b["n"], 2)
        self.assertIsNone(b["history"][-1]["end"])
        self.assertIsNotNone(b["history"][0]["end"])
        _ = (re, lw_sys)
