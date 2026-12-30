"""Platform by action: the action is made in the console through its HTTP route and observed in the terminal of that
machine (docs/INTEGRATION.md has the table)."""

import time
from unittest import mock

from django.test import override_settings

from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.vmware_sim import aws_engine, azure_engine

from .test_interconnect import EnvironmentCase
from .test_sim_store import LOCMEM


class GuestCase(EnvironmentCase):
    def login(self, host: str) -> RHELShell:
        shell = RHELShell(hostname=host)
        shell.state.session_id = self.sid
        shell.run("true")
        return shell

    def assert_new_boot(self, shell: RHELShell):
        self.assertIn(shell.run("uptime -p"), ("up 0 minutes", "up 1 minute"))
        self.assertLess(time.time() - shell.state.boot_time, 90)
        self.assertLess(float(shell.run("cat /proc/uptime").split()[0]), 90)
        self.assertIn("still running", shell.run("last reboot"))
        self.assertGreaterEqual(shell.run("last reboot").count("system boot"), 2)

    def assert_same_boot(self, shell: RHELShell, boot: float):
        shell.run("true")
        self.assertEqual(shell.state.boot_time, boot)

    def assert_off(self, shell: RHELShell):
        self.assertIn("powered off", shell.run("uptime"))


@override_settings(CACHES=LOCMEM)
class VCenterGuestTests(GuestCase):
    def vm(self, action: str, name: str = "api-prod-01", **payload):
        self.act("", action, {"vm_name": name, **payload})

    def test_reset_and_guest_restart_are_new_boots(self):
        self.open("")
        for action in ("reboot", "reboot_guest"):
            with self.subTest(action=action):
                shell = self.login("api-prod-01")
                shell.run("systemctl start crond && systemctl disable crond")
                boot_id = shell.state.boot_time
                self.vm(action)
                self.assert_new_boot(shell)
                self.assertNotEqual(shell.state.boot_time, boot_id)
                self.assertIn("inactive", shell.run("systemctl is-active crond"))

    def test_power_off_and_on_before_the_next_command_is_still_a_new_boot(self):
        self.open("")
        shell = self.login("api-prod-01")
        self.vm("power_off")
        self.vm("power_on")
        self.assert_new_boot(shell)

    def test_new_cpu_and_memory_show_after_power_on_and_a_deleted_vm_stays_off(self):
        self.open("")
        shell = self.login("api-prod-01")
        self.vm("power_off")
        self.vm("edit_vm", cpu=6, memory_mb=12288)
        self.vm("power_on")
        self.assert_new_boot(shell)
        self.assertEqual(shell.run("nproc"), "6")
        self.assertEqual(shell.run("free -g").split("Mem:")[1].split()[0], "12")
        self.vm("power_off")
        self.vm("delete_vm")
        self.assert_off(shell)

    def test_a_hot_added_disk_appears_after_a_scsi_rescan(self):
        self.open("")
        shell = self.login("api-prod-01")
        before = len(shell.run("lsblk").splitlines())
        self.vm("add_disk", size_gb=37)
        shell.run('echo "- - -" > /sys/class/scsi_host/host0/scan')
        self.assertIn("37G", shell.run("lsblk"))
        self.assertGreater(len(shell.run("lsblk").splitlines()), before)

    def test_power_off_closes_the_terminal_of_that_machine_only(self):
        self.open("")
        api, web = self.login("api-prod-01"), self.login("web-prod-01")
        boot = web.state.boot_time
        self.vm("power_off")
        self.assert_off(api)
        self.assert_same_boot(web, boot)
        self.vm("power_on")
        self.assert_new_boot(api)
        self.assert_same_boot(web, boot)

    def test_a_snapshot_revert_brings_the_guest_files_back(self):
        self.open("")
        shell = self.login("api-prod-01")
        shell.run("echo before > /root/note")
        self.vm("take_snapshot", name_of_snapshot="s1")
        shell.run("echo after > /root/note")
        snapshot = next(v for v in self.open("")["inventory"]["vms"] if v["name"] == "api-prod-01")["snapshots"][-1]
        self.vm("revert_snapshot", snapshot_id=snapshot["id"])
        self.assertIn("before", shell.run("cat /root/note"))

    def test_a_session_on_a_rebooted_server_is_dropped(self):
        self.open("")
        shell = self.login("api-prod-01")
        shell.run("echo '10.20.30.43 db-prod-01' >> /etc/hosts")
        shell._host_ips = {"10.20.30.43": "db-prod-01"}
        shell.run("ssh root@db-prod-01")
        self.assertEqual(shell.state.hostname, "db-prod-01")
        self.vm("reboot", "db-prod-01")
        self.assertIn("closed by remote host", shell.run("uptime"))
        self.assertEqual(shell.state.hostname, "api-prod-01")
        shell.run("ssh root@db-prod-01")
        self.assertIn(shell.run("uptime -p"), ("up 0 minutes", "up 1 minute"))
        shell.run("exit")
        self.assertIn("hour", shell.run("uptime -p"))


@override_settings(CACHES=LOCMEM)
class CloudGuestTests(GuestCase):
    def login_to(self, console: str) -> None:
        self.act(console, "login", {"user": "admin"})

    def test_aws_reboot_stop_start_and_resize(self):
        instance = next(i for i in self.open("aws")["state"]["instances"] if i["state"] == "running")
        ident = {"instance_id": instance["id"]}
        shell = self.login(instance["name"])
        self.act("aws", "reboot_instance", ident)
        self.assert_new_boot(shell)
        self.act("aws", "stop_instance", ident)
        self.assert_off(shell)
        with mock.patch.object(aws_engine, "_now", return_value=time.time() + 600):
            self.open("aws")
        self.act("aws", "modify_instance_type", {**ident, "type": "m5.xlarge"})  # 4 vCPU, 16 GiB
        self.act("aws", "start_instance", ident)
        self.assert_new_boot(shell)
        self.assertEqual(shell.run("nproc"), "4")
        self.assertIn(shell.run("free -g").split("Mem:")[1].split()[0], ("15", "16"))
        boot = shell.state.boot_time
        self.act("aws", "start_instance", ident)  # already starting: not another boot
        self.assert_same_boot(shell, boot)

    def test_azure_restart_stop_start_resize_and_disks(self):
        name = self.open("azure")["state"]["vms"][0]["name"]
        self.login_to("azure")
        shell = self.login(name)
        self.act("azure", "vm_action", {"vm_name": name, "op": "restart"})
        self.assert_new_boot(shell)
        self.act("azure", "vm_action", {"vm_name": name, "op": "stop"})
        self.act("azure", "vm_action", {"vm_name": name, "op": "start"})
        self.assert_new_boot(shell)
        with mock.patch.object(azure_engine, "_now", return_value=time.time() + 600):
            self.open("azure")  # the start completes
        self.act("azure", "resize_vm", {"vm_name": name, "size": "Standard_B2ms"})
        self.assertEqual(shell.run("free -g").split("Mem:")[1].split()[0], "8")
        before = shell.run("lsblk")
        self.act("azure", "attach_disk", {"vm_name": name, "disk_name": "disk-data-unattached"})
        attached = shell.run("lsblk")
        self.assertGreater(len(attached.splitlines()), len(before.splitlines()), attached)
        self.act("azure", "detach_disk", {"disk_name": "disk-data-unattached"})
        self.assertEqual(shell.run("lsblk"), before)
        self.act("azure", "delete_vm", {"vm_name": name})
        self.assert_off(shell)

    def test_aws_terminate_powers_the_guest_off(self):
        instance = next(i for i in self.open("aws")["state"]["instances"] if i["state"] == "running")
        shell = self.login(instance["name"])
        self.act("aws", "terminate_instance", {"instance_id": instance["id"]})
        self.assert_off(shell)

    def test_gcp_reset_stop_start_and_disks(self):
        name = self.open("gcp")["state"]["instances"][0]["name"]
        self.login_to("gcp")
        shell = self.login(name)
        self.act("gcp", "reset_instance", {"instance_name": name})
        self.assert_new_boot(shell)
        self.act("gcp", "stop_instance", {"instance_name": name})
        self.act("gcp", "start_instance", {"instance_name": name})
        self.assert_new_boot(shell)
        before = shell.run("lsblk")
        self.act("gcp", "attach_disk", {"instance_name": name, "disk_name": "disk-data-unattached"})
        self.assertGreater(len(shell.run("lsblk").splitlines()), len(before.splitlines()))
        self.act("gcp", "detach_disk", {"disk_name": "disk-data-unattached"})
        self.assertEqual(shell.run("lsblk"), before)
        self.act("gcp", "set_deletion_protection", {"instance_name": name, "enabled": False})
        self.act("gcp", "delete_instance", {"instance_name": name})
        self.assert_off(shell)

    def test_openstack_reboot_and_stop_start(self):
        name = self.open("openstack")["state"]["instances"][0]["name"]
        self.login_to("openstack")
        shell = self.login(name)
        self.act("openstack", "reboot_instance", {"name": name})
        self.assert_new_boot(shell)
        self.act("openstack", "stop_instance", {"name": name})
        self.assert_off(shell)
        self.act("openstack", "start_instance", {"name": name})
        self.assert_new_boot(shell)
        self.act("openstack", "resize_instance", {"name": name, "flavor": "m1.large"})
        self.assertEqual(shell.run("nproc"), "4")
        self.act("openstack", "delete_instance", {"name": name})
        self.assert_off(shell)


@override_settings(CACHES=LOCMEM)
class HardwareGuestTests(GuestCase):
    def test_bmc_reset_and_power_cycle_are_new_boots(self):
        self.open("datacenter")
        shell = self.login("app-prod-01")
        for action, payload in (("bmc_power", {"asset_id": "srv-r05-u10", "mode": "reset"}),
                                ("power_cycle", {"asset_id": "srv-r05-u10"})):
            with self.subTest(action=action):
                self.act("datacenter", action, payload)
                self.assert_new_boot(shell)
        self.floor_power("srv-r05-u10", "off")
        self.assert_off(shell)
        self.floor_power("srv-r05-u10", "on")
        self.assert_new_boot(shell)

    def test_maas_power_off_and_on(self):
        self.open("baremetal")
        self.act("baremetal", "login", {"user": "admin"})
        machine = next(m for m in self.open("baremetal")["state"]["maas"]["machines"] if m["power"] == "on")
        shell = self.login(machine["hostname"])
        self.act("baremetal", "maas_power", {"machine_ids": [machine["id"]], "power": "off"})
        self.assert_off(shell)
        self.act("baremetal", "maas_power", {"machine_ids": [machine["id"]], "power": "on"})
        self.assert_new_boot(shell)
