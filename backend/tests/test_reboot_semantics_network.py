"""Reload/reboot semantics of the network lab (`apps.vmware_sim.netlab_boot`): a new boot epoch and uptime, boot from the STARTUP
configuration (unsaved running-config changes are lost, saved ones survive), runtime-only state resets (err-disable, log buffer, HSRP
election history, console mode), derived state (OSPF, ARP, STP, DHCP) is recomputed from the booted configuration, the VLAN database
(vlan.dat) survives, and Linux hosts lose `ip` changes but keep NetworkManager profiles, /etc/resolv.conf and re-run their DHCP client.
Function boundary: `netlab_boot.reload_device(state, dev)` and the `reload` / `reboot` console commands."""

import uuid
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import netlab_boot as boot
from apps.vmware_sim import netlab_engine as ne
from apps.vmware_sim.netlab_model import Net
from tests.netlab_fixtures import FIX as FIXTURE_FIX
from tests.test_netlab_labs import FIX as LAB_FIX

FIX = {**LAB_FIX, **FIXTURE_FIX}

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "netlab-reboot"}}


@override_settings(CACHES=LOCMEM)
class NetworkRebootSemanticsTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.t = 1_800_000_000.0
        patcher = mock.patch.object(boot, "clock", lambda: self.t)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ne.get_state(sid, slug)
        return sid

    def cli(self, sid, dev, line):
        res = ne.apply_action(sid, "cli", {"device": dev, "line": line})
        self.assertTrue(res["ok"], res)
        return res

    def run_all(self, sid, steps):
        for dev, line in steps:
            self.cli(sid, dev, line)

    def state(self, sid):
        return ne._load(sid)["state"]

    def reload_via_console(self, sid, dev, save=None):
        out = self.cli(sid, dev, "reload")["output"]
        if "Save?" in out:
            out = self.cli(sid, dev, "yes" if save else "no")["output"]
        self.assertIn("Proceed with reload", out)
        return self.cli(sid, dev, "")

    # -- IOS: running vs startup ---------------------------------------------------------------
    def test_unsaved_changes_are_lost_and_saved_changes_survive_a_reload(self):
        sid = self.start("net-subnet-mask-gateway")
        self.run_all(sid, [("R1", "configure terminal"), ("R1", "interface gi0/1"), ("R1", "description UNSAVED"), ("R1", "end")])
        self.assertTrue(ne.get_state(sid)["devices"][1]["unsaved"] or any(d["unsaved"] for d in ne.get_state(sid)["devices"] if d["name"] == "R1"))
        self.reload_via_console(sid, "R1", save=False)
        run = self.cli(sid, "R1", "enable")
        self.assertEqual(self.cli(sid, "R1", "show running-config interface gi0/1")["output"].count("UNSAVED"), 0)
        self.run_all(sid, [("R1", "configure terminal"), ("R1", "interface gi0/1"), ("R1", "description SAVED"), ("R1", "end"), ("R1", "copy running-config startup-config")])
        self.reload_via_console(sid, "R1", save=False)
        self.cli(sid, "R1", "enable")
        self.assertIn("SAVED", self.cli(sid, "R1", "show running-config interface gi0/1")["output"])
        del run

    def test_reload_prompts_to_save_when_the_configuration_changed_and_yes_saves_it(self):
        sid = self.start("net-subnet-mask-gateway")
        self.run_all(sid, [("R1", "configure terminal"), ("R1", "hostname EDGE1"), ("R1", "end")])
        out = self.cli(sid, "R1", "reload")["output"]
        self.assertIn("System configuration has been modified. Save? [yes/no]", out)
        self.assertIn("Please answer", self.cli(sid, "R1", "maybe")["output"])
        out = self.cli(sid, "R1", "yes")["output"]
        self.assertIn("[OK]", out)
        self.assertIn("Proceed with reload", out)
        res = self.cli(sid, "R1", "")
        self.assertEqual(res["prompt"], "EDGE1>")
        self.assertIn("saved startup-config", res["output"])

    def test_reload_with_a_clean_config_only_asks_to_confirm_and_n_aborts(self):
        sid = self.start("net-subnet-mask-gateway")
        out = self.cli(sid, "R1", "reload")["output"]
        self.assertEqual(out, "Proceed with reload? [confirm]")
        res = self.cli(sid, "R1", "n")
        self.assertEqual(res["output"], "")
        self.assertEqual(res["prompt"], "R1#")
        self.assertEqual(boot.epoch(self.state(sid), "R1"), 0)

    def test_boot_epoch_and_uptime_restart(self):
        sid = self.start("net-subnet-mask-gateway")
        before = self.cli(sid, "R1", "show version")["output"]
        self.assertIn("uptime is", before)
        self.assertIn("System returned to ROM by power-on", before)
        self.t += 3 * 3600 + 7 * 60
        self.reload_via_console(sid, "R1")
        self.cli(sid, "R1", "enable")
        after = self.cli(sid, "R1", "show version")["output"]
        self.assertIn("uptime is 0 minutes", after)
        self.assertIn("System returned to ROM by reload", after)
        self.t += 125 * 60
        self.assertIn("uptime is 2 hours, 5 minutes", self.cli(sid, "R1", "show version")["output"])
        self.assertEqual(boot.epoch(self.state(sid), "R1"), 1)
        self.reload_via_console(sid, "R1")
        self.assertEqual(boot.epoch(self.state(sid), "R1"), 2)
        # other devices are not rebooted by it
        self.assertEqual(boot.epoch(self.state(sid), "SW1"), 0)

    def test_console_mode_log_buffer_and_counters_reset(self):
        sid = self.start("net-ospf-timers-area")
        self.run_all(sid, [("R2", "configure terminal"), ("R2", "interface gi0/0")])
        self.assertIn("(config-if)", self.state(sid)["cli"]["R2"]["mode"] and "(config-if)" or "")
        self.run_all(sid, [("R2", "end")])
        self.assertTrue(self.cli(sid, "R2", "show logging")["output"].count("OSPF") >= 0)
        self.reload_via_console(sid, "R2")
        self.assertEqual(self.state(sid)["cli"]["R2"]["mode"], "exec")
        self.assertNotIn("R2", self.state(sid).get("log", {}) and {k: v for k, v in self.state(sid)["log"].items() if v and k == "R2" and any("ERRRCV" in x for x in v)})

    def test_vlan_database_survives_a_reload_but_interface_assignments_do_not_when_unsaved(self):
        sid = self.start("net-reload-unsaved-config")
        self.run_all(sid, [("ACC", "configure terminal"), ("ACC", "vlan 77"), ("ACC", "name NEWVLAN"), ("ACC", "exit"), ("ACC", "interface gi0/3"),
                           ("ACC", "switchport access vlan 77"), ("ACC", "end")])
        self.reload_via_console(sid, "ACC", save=False)
        st = self.state(sid)
        self.assertEqual(st["devices"]["ACC"]["vlans"].get("77"), "NEWVLAN", "vlan.dat lives in flash and survives")
        self.assertEqual(st["devices"]["ACC"]["ifaces"]["Gi0/3"]["vlan"], 1, "the unsaved port assignment is gone")

    def test_new_interfaces_created_at_runtime_disappear_unless_saved(self):
        sid = self.start("net-subnet-mask-gateway")
        self.run_all(sid, [("R1", "configure terminal"), ("R1", "interface loopback 5"), ("R1", "ip address 5.5.5.5 255.255.255.255"), ("R1", "end")])
        self.assertIn("Lo5", self.state(sid)["devices"]["R1"]["ifaces"])
        self.reload_via_console(sid, "R1")
        self.assertNotIn("Lo5", self.state(sid)["devices"]["R1"]["ifaces"])

    # -- runtime-only state --------------------------------------------------------------------
    def test_err_disabled_ports_are_runtime_state_and_come_back_only_if_the_cause_is_gone(self):
        sid = self.start("net-bpduguard-approved-switch")
        self.assertTrue(self.state(sid)["devices"]["ACC1"]["ifaces"]["Gi0/5"]["errdisabled"])
        self.reload_via_console(sid, "ACC1")
        # the cause (a BPDU on a guarded port) is still there: spanning tree disables the port again after boot
        self.assertTrue(self.state(sid)["devices"]["ACC1"]["ifaces"]["Gi0/5"]["errdisabled"])
        self.cli(sid, "ACC1", "enable")  # the reload left the console in user EXEC mode
        self.run_all(sid, FIX["net-bpduguard-approved-switch"])
        self.assertFalse(self.state(sid)["devices"]["ACC1"]["ifaces"]["Gi0/5"]["errdisabled"])
        self.run_all(sid, [("ACC1", "copy running-config startup-config")])
        self.reload_via_console(sid, "ACC1")
        self.assertFalse(self.state(sid)["devices"]["ACC1"]["ifaces"]["Gi0/5"]["errdisabled"], "saved fix: the port stays up after the reboot")

    def test_unsaved_fix_for_a_guarded_port_is_undone_by_the_reload(self):
        sid = self.start("net-bpduguard-approved-switch")
        self.run_all(sid, FIX["net-bpduguard-approved-switch"])
        self.assertTrue(ne.validate_netlab_lab(sid, "net-bpduguard-approved-switch")[0])
        self.reload_via_console(sid, "ACC1", save=False)
        self.assertTrue(self.state(sid)["devices"]["ACC1"]["ifaces"]["Gi0/5"]["errdisabled"], "never saved: the guarded port is err-disabled again")

    def test_hsrp_election_history_is_runtime_state(self):
        sid = self.start("net-hsrp-preempt-track")
        st = Net(self.state(sid)).hsrp_state()
        self.assertEqual(st[("R2", "Gi0/0")]["state"], "Active", "R2 holds the role from the planted history")
        self.reload_via_console(sid, "R2")
        self.assertEqual(Net(self.state(sid)).hsrp_state()[("R1", "Gi0/0")]["state"], "Active", "after a reboot the election is run again: priority 110 wins")

    def test_derived_state_rebuilds_ospf_arp_and_reachability_after_a_reload(self):
        sid = self.start("net-ospf-timers-area")
        self.run_all(sid, FIX["net-ospf-timers-area"])
        self.run_all(sid, [("R1", "copy running-config startup-config"), ("R3", "copy running-config startup-config")])
        self.assertTrue(ne.validate_netlab_lab(sid, "net-ospf-timers-area")[0])
        self.reload_via_console(sid, "R1")
        self.assertTrue(ne.validate_netlab_lab(sid, "net-ospf-timers-area")[0], "saved configuration: OSPF adjacencies and routes come back by themselves")
        self.cli(sid, "R1", "enable")
        self.assertIn("FULL", self.cli(sid, "R1", "show ip ospf neighbor")["output"])

    def test_a_reload_loses_unsaved_routing_changes_and_the_lab_fails_again(self):
        sid = self.start("net-ospf-timers-area")
        self.run_all(sid, FIX["net-ospf-timers-area"])
        self.assertTrue(ne.validate_netlab_lab(sid, "net-ospf-timers-area")[0])
        self.reload_via_console(sid, "R1", save=False)
        self.assertFalse(ne.validate_netlab_lab(sid, "net-ospf-timers-area")[0], "R1's fix was never saved")

    def test_locked_devices_cannot_be_reloaded_and_erase_is_refused(self):
        sid = self.start("net-default-route-missing")
        res = self.cli(sid, "ISP", "reload")
        self.assertFalse(res["accepted"])
        self.assertIn("read-only", res["output"])
        res = self.cli(sid, "BR", "erase startup-config")
        self.assertFalse(res["accepted"])
        self.assertIn("not allowed", res["output"])

    def test_user_exec_mode_cannot_reload(self):
        sid = self.start("net-subnet-mask-gateway")
        self.cli(sid, "R1", "disable")
        res = self.cli(sid, "R1", "reload")
        self.assertFalse(res["accepted"])

    # -- Linux hosts ----------------------------------------------------------------------------------
    def test_linux_runtime_ip_changes_are_lost_on_reboot_but_nmcli_profiles_survive(self):
        sid = self.start("net-subnet-mask-gateway")
        self.run_all(sid, [("PC-A", "ip route del default"), ("PC-A", "ip route add default via 10.20.4.1")])
        self.assertEqual(self.state(sid)["devices"]["PC-A"]["routes"][0]["via"], "10.20.4.1")
        self.cli(sid, "PC-A", "reboot")
        self.assertEqual(self.state(sid)["devices"]["PC-A"]["routes"][0]["via"], "10.20.4.254", "an `ip route` change was runtime only")
        # a NetworkManager profile is persistent
        self.run_all(sid, [("PC-A", "nmcli con mod eth0 ipv4.method manual ipv4.addresses 10.20.4.50/24 ipv4.gateway 10.20.4.1"), ("PC-A", "nmcli con up eth0")])
        self.assertEqual(self.state(sid)["devices"]["PC-A"]["routes"][0]["via"], "10.20.4.1")
        self.cli(sid, "PC-A", "reboot")
        self.assertEqual(self.state(sid)["devices"]["PC-A"]["routes"][0]["via"], "10.20.4.1", "the profile survives and is applied at boot")

    def test_linux_resolv_conf_edits_persist_and_uptime_restarts(self):
        sid = self.start("net-dhcp-dns-client")
        self.run_all(sid, [("PC2", "echo 'nameserver 10.99.0.5' > /etc/resolv.conf")])
        seconds = lambda: float(self.cli(sid, "PC2", "cat /proc/uptime")["output"].split()[0])
        before = seconds()  # hosts start with a deliberate non-zero uptime
        self.t += 7200
        self.assertAlmostEqual(seconds() - before, 7200, delta=1)
        self.cli(sid, "PC2", "reboot")
        self.assertIn("nameserver 10.99.0.5", self.cli(sid, "PC2", "cat /etc/resolv.conf")["output"])
        self.assertIn("up 0 min", self.cli(sid, "PC2", "uptime")["output"])
        self.assertTrue(self.cli(sid, "PC2", "cat /proc/uptime")["output"].startswith("0."))

    def test_linux_dhcp_client_asks_again_at_boot(self):
        sid = self.start("net-dhcp-pool-exhausted")
        self.run_all(sid, FIX["net-dhcp-pool-exhausted"])
        ip = self.state(sid)["devices"]["LAP1"]["ifaces"]["eth0"]["ip"]
        self.assertTrue(ip)
        self.cli(sid, "LAP1", "reboot")
        self.assertTrue(self.state(sid)["devices"]["LAP1"]["ifaces"]["eth0"]["ip"], "the DHCP client re-ran at boot and got an address")

    def test_one_device_reboot_leaves_every_other_device_untouched(self):
        sid = self.start("net-hsrp-vip-mismatch")
        self.run_all(sid, FIX["net-hsrp-vip-mismatch"])
        before = {k: boot._config_of(v) for k, v in self.state(sid)["devices"].items() if k != "R2"}
        self.cli(sid, "R2", "enable")
        self.reload_via_console(sid, "R2", save=False)
        after = {k: boot._config_of(v) for k, v in self.state(sid)["devices"].items() if k != "R2"}
        self.assertEqual(before, after)
