"""Second round of docs/INTEGRATION.md: one machine per action, accounts, discovery, cloud backup, snapshots after a
restart, hosted applications, and what a platform reboot leaves behind."""

from django.test import override_settings

from apps.itsm import company
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation import company_env, sim_store
from apps.labs.provisioner.simulation.server_identity import upsert_server

from .test_interconnect import EnvironmentCase
from .test_platform_guest import GuestCase
from .test_sim_store import LOCMEM


# These tests follow a change from one technology to another; change control has its own tests (test_change_policy).
_UNGOVERNED = override_settings(ITSM_CHANGE_CONTROL=False)


def setUpModule():
    _UNGOVERNED.enable()


def tearDownModule():
    _UNGOVERNED.disable()


@override_settings(CACHES=LOCMEM)
class OneMachineTests(GuestCase):
    def lab_server(self, instance: dict):
        upsert_server(self.sid, {"id": f"aws-{instance['id']}", "hostname": instance["name"],
                                 "primary_ip": instance.get("privateIp", ""), "tags": {"role": "primary"}}, source="test")
        return self.login(instance["name"])

    def test_changing_another_server_never_shows_in_the_lab_terminal(self):
        first, other = [i for i in self.open("aws")["state"]["instances"] if i["state"] == "running"][:2]
        shell = self.lab_server(first)
        boot, disks = shell.state.boot_time, shell.run("lsblk")
        volume = self.open("aws")["state"]["volumes"][0]["id"]
        self.act("aws", "attach_volume", {"volume_id": "vol-new1", "instance_id": other["id"], "size_gb": 33})
        self.act("aws", "stop_instance", {"instance_id": other["id"]})
        self.assertEqual(shell.run("lsblk"), disks)
        self.assert_same_boot(shell, boot)
        self.act("aws", "attach_volume", {"volume_id": "vol-new2", "instance_id": first["id"], "size_gb": 34})
        shell.run('echo "- - -" > /sys/class/scsi_host/host0/scan')
        self.assertIn("34G", shell.run("lsblk"), volume)
        self.act("aws", "detach_volume", {"volume_id": "vol-new2"})
        shell.run('echo "- - -" > /sys/class/scsi_host/host0/scan')
        self.assertNotIn("34G", shell.run("lsblk"))

    def test_a_volume_attached_to_a_second_server_is_on_that_server(self):
        first, other = [i for i in self.open("aws")["state"]["instances"] if i["state"] == "running"][:2]
        self.lab_server(first)
        peer = self.login(other["name"])
        self.act("aws", "attach_volume", {"volume_id": "vol-new3", "instance_id": other["id"], "size_gb": 35})
        self.assertIn("35G", peer.run("lsblk"))


@override_settings(CACHES=LOCMEM)
class AccountTests(EnvironmentCase):
    def make_user(self, **kw):
        self.open("windows")
        self.act("windows", "create_ad_user", {"name": "ravi", **kw})

    def test_a_disabled_directory_account_is_refused_by_every_console(self):
        self.make_user()
        for console in ("commvault", "openstack", "azure", "awx"):
            self.open(console)
        self.act("commvault", "login", {"user": "ravi"})
        self.act("windows", "disable_ad_user", {"name": "ravi"})
        self.assertFalse(company_env.directory_user(self.sid, "ravi")["enabled"])
        self.assertIn("disabled", self.refused("commvault", "run_backup", {"client": "web01"}))
        for console in ("commvault", "openstack", "azure", "awx", ""):
            with self.subTest(console=console or "vmware"):
                self.assertIn("disabled", self.refused(console, "login", {"user": "ravi"}))

    def test_a_read_only_group_member_can_look_but_not_change(self):
        self.make_user(groups=["Domain Users", "Auditors"])
        self.open("commvault")
        self.act("commvault", "login", {"user": "ravi"})
        self.assertIn("read-only", self.refused("commvault", "run_backup", {"client": "web01"}))

    def refused(self, console: str, action: str, payload: dict) -> str:
        response = self.client.post(self.url(console) + "action/", {"action": action, "payload": payload}, format="json")
        self.assertEqual(response.status_code, 403, response.content)
        return response.json()["error"]


@override_settings(CACHES=LOCMEM)
class DiscoveryAndHostingTests(EnvironmentCase):
    def targets(self) -> list:
        data = self.open("monitoring")
        return [t for t in data.get("state", data)["prometheus"]["targets"] if t.get("discovered")]

    def test_a_new_cloud_instance_becomes_a_scrape_target(self):
        self.open("aws")
        self.open("monitoring")
        self.act("aws", "launch_instance", {"name": "batch-01", "instance_type": "t3.micro", "type": "t3.micro"})
        self.assertEqual([t["labels"]["host"] for t in self.targets()], ["batch-01"])

    def test_an_application_is_unavailable_while_its_machine_is_down(self):
        self.open("")
        self.open("peoplesoft")
        self.act("", "power_off", {"vm_name": "db-prod-01"})
        response = self.client.post(self.url("peoplesoft") + "action/", {"action": "login", "payload": {}}, format="json")
        self.assertEqual(response.status_code, 503, response.content)
        self.act("", "power_on", {"vm_name": "db-prod-01"})
        response = self.client.post(self.url("peoplesoft") + "action/", {"action": "login", "payload": {}}, format="json")
        self.assertNotEqual(response.status_code, 503, response.content)


@override_settings(CACHES=LOCMEM)
class CloudBackupTests(EnvironmentCase):
    def test_a_deleted_bucket_comes_back_from_commvault(self):
        LabSession.objects.filter(id=self.sid).update(status="RUNNING")
        self.open("gcp")
        self.act("gcp", "login", {"user": "admin"})
        self.act("gcp", "create_bucket", {"name": "ops-archive-77"})
        self.open("commvault")
        self.act("commvault", "login", {"user": "admin"})
        item = {"engine": "gcp", "kind": "bucket", "name": "ops-archive-77"}
        point = self.act("commvault", "cloud_backup", item)["recovery_point"]
        held = {(p["name"], p["how"]) for p in company.snapshot(self.user)["protection"] if p["protected"]}
        self.assertIn(("ops-archive-77", "Commvault"), held,
                      [p for p in company.snapshot(self.user)["protection"] if "ops" in p["name"]]
                      + [r for r in sim_store.resources(self.sid) if r["kind"] == "recovery_copy"])
        self.act("gcp", "delete_bucket", {"name": "ops-archive-77"})
        self.act("commvault", "cloud_restore", {"recovery_point": point})
        self.assertIn("ops-archive-77", [b["name"] for b in self.open("gcp")["state"]["buckets"]])


@override_settings(CACHES=LOCMEM)
class RebootLeavesNothingBehindTests(GuestCase):
    def test_runtime_settings_are_gone_after_a_platform_reboot(self):
        self.open("")
        shell = self.login("api-prod-01")
        shell.run("sysctl -w vm.swappiness=7")
        shell.run("mkdir -p /mnt/scratch")
        shell.run("mount -t tmpfs tmpfs /mnt/scratch")
        shell.run("systemctl start firewalld")
        shell.run("firewall-cmd --add-port=8443/tcp")
        kernel = shell.run("uname -r")
        pid = shell.run("pgrep sshd")
        self.act("", "reboot", {"vm_name": "api-prod-01"})
        self.assert_new_boot(shell)
        self.assertNotIn("= 7", shell.run("sysctl vm.swappiness"))
        self.assertNotIn("/mnt/scratch", shell.run("mount"))
        self.assertNotIn("8443", shell.run("firewall-cmd --list-ports"))
        self.assertEqual(shell.run("uname -r"), kernel)
        self.assertNotEqual(shell.run("pgrep sshd"), pid)
        self.assertIn("Linux version", shell.run("dmesg"))

    def test_a_snapshot_taken_before_an_app_restart_can_still_be_reverted_to(self):
        from apps.labs.provisioner.simulation import guest_platform

        self.open("")
        shell = self.login("api-prod-01")
        shell.run("echo before > /root/note")
        self.act("", "take_snapshot", {"vm_name": "api-prod-01", "name_of_snapshot": "s1"})
        shell.run("echo after > /root/note")
        kept = guest_platform.to_dict(shell.state)
        fresh = self.login("api-prod-01")
        guest_platform.from_dict(fresh.state, __import__("json").loads(__import__("json").dumps(kept)))
        snapshot = next(v for v in self.open("")["inventory"]["vms"] if v["name"] == "api-prod-01")["snapshots"][-1]
        self.act("", "revert_snapshot", {"vm_name": "api-prod-01", "snapshot_id": snapshot["id"]})
        self.assertIn("before", fresh.run("cat /root/note"))


@override_settings(CACHES=LOCMEM)
class RemainingPlatformCellTests(GuestCase):
    SCAN = 'echo "- - -" > /sys/class/scsi_host/host0/scan'

    def test_gcp_machine_type_change_shows_after_the_start(self):
        name = self.open("gcp")["state"]["instances"][0]["name"]
        self.act("gcp", "login", {"user": "admin"})
        shell = self.login(name)
        self.act("gcp", "stop_instance", {"instance_name": name})
        self.act("gcp", "set_machine_type", {"instance_name": name, "machine_type": "e2-standard-4"})
        self.act("gcp", "start_instance", {"instance_name": name})
        self.assert_new_boot(shell)
        self.assertEqual(shell.run("nproc"), "4")

    def test_openstack_volume_attach_and_detach(self):
        state = self.open("openstack")["state"]
        name = state["instances"][0]["name"]
        volume = next(v for v in state["volumes"] if v["status"] == "available")["name"]
        self.act("openstack", "login", {"user": "admin"})
        shell = self.login(name)
        before = shell.run("lsblk")
        self.act("openstack", "attach_volume", {"volume_id": volume, "instance_id": name})
        shell.run(self.SCAN)  # the lab's own server takes it through the disk bridge
        self.assertGreater(len(shell.run("lsblk").splitlines()), len(before.splitlines()))
        self.act("openstack", "detach_volume", {"volume_id": volume})
        shell.run(self.SCAN)
        self.assertEqual(shell.run("lsblk"), before)

    def test_vsphere_disk_removal(self):
        self.open("")
        shell = self.login("api-prod-01")
        self.act("", "add_disk", {"vm_name": "api-prod-01", "size_gb": 37})
        shell.run(self.SCAN)
        self.assertIn("37G", shell.run("lsblk"))
        vm = next(v for v in self.open("")["inventory"]["vms"] if v["name"] == "api-prod-01")
        disk = next(d for d in vm["disks"] if d["capacity_gb"] == 37)
        self.act("", "remove_disk", {"vm_name": "api-prod-01", "disk_id": disk["id"]})
        self.assertNotIn("37G", shell.run("lsblk"))

    def test_a_reboot_drops_the_session_on_a_cloud_server_too(self):
        first, other = [i for i in self.open("aws")["state"]["instances"] if i["state"] == "running"][:2]
        shell = self.login(first["name"])
        shell._host_ips = {other["privateIp"]: other["name"]}
        shell.run(f"echo '{other['privateIp']} {other['name']}' >> /etc/hosts")
        shell.run(f"ssh root@{other['name']}")
        self.assertEqual(shell.state.hostname, other["name"])
        self.act("aws", "reboot_instance", {"instance_id": other["id"]})
        self.assertIn("closed by remote host", shell.run("uptime"))
