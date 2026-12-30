"""Third round of docs/INTEGRATION.md: one server record, directory roles, the company network under the applications,
network adapters and snapshot restores on the platforms, cloud backup that keeps data, and dropped SSH sessions. Each
test changes one technology and observes another."""

import time
from unittest import mock

from django.test import override_settings

from apps.itsm import company
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation import company_env, company_machines
from apps.labs.provisioner.simulation.server_identity import upsert_server
from apps.vmware_sim import cloud_protect, company_net, k8s_hostboot

from .test_interconnect import EnvironmentCase
from .test_platform_guest import GuestCase
from .test_sim_store import LOCMEM

SCAN = 'echo "- - -" > /sys/class/scsi_host/host0/scan'


# These tests follow a change from one technology to another; change control has its own tests (test_change_policy).
_UNGOVERNED = override_settings(ITSM_CHANGE_CONTROL=False)


def setUpModule():
    _UNGOVERNED.enable()


def tearDownModule():
    _UNGOVERNED.disable()


class Case(GuestCase):
    def refused(self, console: str, action: str, payload: dict | None = None, status: int = 403) -> str:
        response = self.client.post(self.url(console) + "action/", {"action": action, "payload": payload or {}},
                                    format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()["error"]

    def sign_in(self, console: str, user: str) -> None:
        response = self.client.post(self.url(console) + "action/", {"action": "login", "payload": {"user": user}},
                                    format="json")
        self.assertEqual(response.status_code, 200, response.content)

    def running_aws(self) -> list[dict]:
        return [i for i in self.open("aws")["state"]["instances"] if i["state"] == "running"]

    def targets(self) -> dict:
        data = self.open("monitoring")
        return {t["labels"].get("app") or t["labels"].get("host") or t["instance"]: t
                for t in data.get("state", data)["prometheus"]["targets"]}


@override_settings(CACHES=LOCMEM)
class OneServerRecordTests(Case):
    def test_a_machine_a_console_holds_is_known_to_the_terminal_and_the_company_view(self):
        instance = self.running_aws()[0]
        shell = self.shell()
        self.assertIn(instance["privateIp"], shell.run(f"ping -c 1 {instance['name']}"))
        shell.run(f"ssh ec2-user@{instance['name']}")
        self.assertEqual(shell.state.hostname, instance["name"])
        record = next(m for m in company.snapshot(self.user)["machines"] if m["name"] == instance["name"])
        self.assertEqual((record["ip"], record["platforms"]), (instance["privateIp"], ["aws"]))

    def test_the_name_a_lab_teaches_is_the_same_machine(self):
        self.open("")
        self.assertEqual(company_machines.find(self.sid, "db01")["name"], "db-prod-01")
        self.assertIsNone(company_env.outage(self.sid, "db01"))
        self.act("", "power_off", {"vm_name": "db-prod-01"})
        self.assertIn("db-prod-01 down", self.shell().run("ssh root@db01"))


@override_settings(CACHES=LOCMEM)
class DirectoryRoleTests(Case):
    def account(self, name: str, *groups: str) -> None:
        self.open("windows")
        self.act("windows", "create_ad_user", {"name": name})
        for group in groups:
            self.client.post(self.url("windows") + "action/",
                             {"action": "create_ad_group", "payload": {"name": group}}, format="json")
            self.act("windows", "add_to_group", {"user": name, "group": group})

    def test_platform_groups_are_listed_in_each_console_access_control(self):
        self.account("ravi", "Cloud Admins", "VMware Operators")
        self.assertIn(("Cloud Admins", ["AdministratorAccess"]),
                      [(r["name"], r["policies"]) for r in self.open("aws")["state"]["iamRoles"]])
        self.assertIn(("Cloud Admins", "Owner"),
                      [(r["principal"], r["role"]) for r in self.open("azure")["state"]["role_assignments"]])
        self.assertIn(("group:cloud-admins@fixitlab.local", "roles/owner"),
                      [(r["member"], r["role"]) for r in self.open("gcp")["state"]["iam_bindings"]])
        self.assertIn(("Cloud Admins", "admin"),
                      [(r["user"], r["role"]) for r in self.open("openstack")["state"]["role_assignments"]])
        self.assertIn(("CORP\\VMware Operators", "Virtual Machine Power User"),
                      [(r["principal"], r["role"]) for r in self.open("")["inventory"]["permissions"]])

    def test_an_operator_operates_but_does_not_delete_and_an_administrator_does(self):
        self.account("ravi", "AWS Operators")
        instance = self.running_aws()[0]
        self.sign_in("aws", "ravi")
        self.act("aws", "stop_instance", {"instance_id": instance["id"]})
        self.assertIn("needs a AWS administrator", self.refused("aws", "terminate_instance", {"instance_id": instance["id"]}))
        self.account_add("ravi", "AWS Admins")
        self.act("aws", "terminate_instance", {"instance_id": instance["id"]})

    def account_add(self, name: str, group: str) -> None:
        self.act("windows", "create_ad_group", {"name": group})
        self.act("windows", "add_to_group", {"user": name, "group": group})

    def test_an_account_without_a_platform_role_only_looks(self):
        self.account("meera")
        instance = self.running_aws()[0]
        self.sign_in("aws", "meera")
        self.assertIn("no AWS role", self.refused("aws", "stop_instance", {"instance_id": instance["id"]}))

    def workspace(self, action: str, **payload):
        return self.client.post("/api/vmware/k8s/workspace/action/", {"action": action, "payload": payload},
                                format="json")

    def test_the_own_cluster_gives_a_directory_account_the_role_of_its_groups(self):
        LabSession.objects.filter(id=self.sid).update(status="RUNNING")
        self.account("meera")
        response = self.workspace("sign_in", session_id=self.sid, user="meera")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("Ready", self.workspace("kubectl", line="kubectl get nodes").data["output"])
        denied = self.workspace("kubectl", line="kubectl create deployment web --image=nginx")
        self.assertEqual(denied.status_code, 400)
        self.assertIn("Forbidden", denied.data["error"])
        self.account_add("meera", "Kubernetes Admins")
        self.assertIn("created", self.workspace("kubectl", line="kubectl create deployment web --image=nginx").data["output"])
        self.act("windows", "disable_ad_user", {"user": "meera"})
        self.assertIn("disabled", self.workspace("kubectl", line="kubectl get nodes").data["error"])
        self.assertEqual(self.workspace("sign_out").status_code, 200)
        self.assertIn("web", self.workspace("kubectl", line="kubectl get deploy").data["output"])


@override_settings(CACHES=LOCMEM)
class CompanyNetworkTests(Case):
    def test_a_firewall_rule_in_vcenter_stops_the_application_and_fails_its_probe(self):
        self.open("")
        self.open("peoplesoft")
        self.act("peoplesoft", "login")
        self.assertEqual(self.targets()["peoplesoft"]["health"], "up")
        self.act("", "create_nsx_firewall_rule", {"name": "block-psft", "action": "DENY", "source": "any",
                                                  "dest": "db-prod-01", "service": "HTTPS"})
        self.assertIn("block-psft", self.refused("peoplesoft", "login", status=503))
        self.assertEqual(self.targets()["peoplesoft"]["health"], "down")

    def test_a_dns_record_pointing_elsewhere_makes_the_application_unreachable(self):
        self.open("windows")
        self.open("cicd")
        self.act("windows", "dns_add_record", {"name": "cicd", "type": "A", "data": "10.9.9.9", "zone": "fixitlab.local"})
        self.assertIn("DNS answers 10.9.9.9", self.refused("cicd", "login", status=503))

    def test_a_disconnected_network_adapter_takes_the_tools_and_targets_on_that_machine_down(self):
        vm = next(v for v in self.open("")["inventory"]["vms"] if v["name"] == "monitor-prod-01")
        self.open("nmap")
        self.act("", "set_nic_connected", {"vm_name": "monitor-prod-01", "nic_id": vm["nics"][0]["id"], "connected": False})
        for console in ("nmap", "otel", "wireshark"):
            with self.subTest(console=console):
                self.assertIn("off the network", self.refused(console, "login", status=503))
        self.assertEqual(self.targets()["nmap"]["health"], "down")
        self.assertIn("Unreachable", self.shell().run("ping -c 1 monitor-prod-01"))
        self.act("", "set_nic_connected", {"vm_name": "monitor-prod-01", "nic_id": vm["nics"][0]["id"], "connected": True})
        self.assertIsNone(company_env.outage(self.sid, "monitor-prod-01"))

    def test_a_floor_server_failure_reaches_the_applications_it_runs(self):
        self.open("datacenter")
        for console in ("mesh", "secops"):
            self.open(console)
        self.floor_power("srv-r05-u10", "off")
        for console in ("mesh", "secops"):
            self.assertIn("down", self.refused(console, "login", status=503))
        self.assertIn("down", company_net.reach(self.sid, "prompt"))


@override_settings(CACHES=LOCMEM)
class NetworkAndRestoreTests(Case):
    def note(self, shell) -> str:
        return shell.run("cat /root/note")

    def test_aws_network_interface_and_root_volume_replacement(self):
        instance = self.running_aws()[0]
        shell = self.login(instance["name"])
        nic = self.act("aws", "attach_network_interface", {"instance_id": instance["id"]})
        self.assertIn(nic["ip"], shell.run("ip addr"))
        self.act("aws", "detach_network_interface", {"interface_id": nic["interface_id"]})
        self.assertNotIn(nic["ip"], shell.run("ip addr"))
        shell.run("echo before > /root/note")
        self.act("aws", "create_snapshot", {"volume_id": instance["rootVolume"]})
        snapshot = self.open("aws")["state"]["snapshots"][-1]["id"]
        shell.run("echo after > /root/note")
        self.act("aws", "replace_root_volume", {"instance_id": instance["id"], "snapshot_id": snapshot})
        self.assertEqual(self.note(shell), "before")
        self.assert_new_boot(shell)

    def test_azure_nic_address_and_os_disk_swap(self):
        vm = self.open("azure")["state"]["vms"][0]
        name = vm["name"]
        self.act("azure", "login", {"user": "admin"})
        shell = self.login(name)
        shell.run("echo before > /root/note")
        self.act("azure", "snapshot_disk", {"disk_name": vm["os_disk"]})
        snapshot = self.open("azure")["state"]["snapshots"][-1]["id"]
        shell.run("echo after > /root/note")
        address = vm["private_ip"].rsplit(".", 1)[0] + ".99"
        self.act("azure", "set_private_ip", {"vm_name": name, "ip": address})
        self.assertIn(address, shell.run("ip addr"))
        self.act("azure", "vm_action", {"vm_name": name, "op": "stop"})
        nic = self.act("azure", "attach_nic", {"vm_name": name})
        self.act("azure", "swap_os_disk", {"vm_name": name, "snapshot_id": snapshot})
        self.act("azure", "vm_action", {"vm_name": name, "op": "start"})
        self.assertEqual(self.note(shell), "before")
        self.assertIn(nic["ip"], shell.run("ip addr"))

    def test_gcp_interface_and_boot_disk_restore(self):
        instance = self.open("gcp")["state"]["instances"][0]
        name = instance["name"]
        self.act("gcp", "login", {"user": "admin"})
        shell = self.login(name)
        shell.run("echo before > /root/note")
        self.act("gcp", "create_snapshot", {"disk_name": instance["boot_disk"]})
        snapshot = self.open("gcp")["state"]["snapshots"][-1]["name"]
        shell.run("echo after > /root/note")
        self.act("gcp", "stop_instance", {"instance_name": name})
        nic = self.act("gcp", "add_network_interface", {"instance_name": name})
        self.act("gcp", "restore_boot_disk", {"instance_name": name, "snapshot_name": snapshot})
        self.act("gcp", "start_instance", {"instance_name": name})
        self.assertEqual(self.note(shell), "before")
        self.assertIn(nic["ip"], shell.run("ip addr"))

    def test_openstack_interface_and_rebuild_from_an_image(self):
        name = self.open("openstack")["state"]["instances"][0]["name"]
        self.act("openstack", "login", {"user": "admin"})
        shell = self.login(name)
        nic = self.act("openstack", "attach_interface", {"name": name})
        self.assertIn(nic["ip"], shell.run("ip addr"))
        shell.run("echo before > /root/note")
        self.act("openstack", "create_server_image", {"name": name, "image_name": "golden"})
        shell.run("echo after > /root/note")
        self.act("openstack", "rebuild_instance", {"name": name, "image": "golden"})
        self.assertEqual(self.note(shell), "before")
        self.assert_new_boot(shell)

    def test_an_unplugged_cable_takes_a_floor_server_off_the_network(self):
        self.open("datacenter")
        shell = self.login("app-prod-01")
        self.act("datacenter", "unplug_cable", {"asset_id": "srv-r05-u10"})
        self.assertIn("off the network", self.shell().run("ssh root@app-prod-01"))
        self.assertIn("state DOWN", shell.run("ip addr show eth0"))
        self.act("datacenter", "plug_cable", {"asset_id": "srv-r05-u10"})
        self.assertIsNone(company_env.outage(self.sid, "app-prod-01"))


@override_settings(CACHES=LOCMEM)
class CloudBackupDataTests(Case):
    def backup(self, engine: str, kind: str, name: str) -> str:
        return self.act("commvault", "cloud_backup", {"engine": engine, "kind": kind, "name": name})["recovery_point"]

    def restore(self, point: str) -> None:
        self.act("commvault", "cloud_restore", {"recovery_point": point})

    def commvault(self) -> None:
        self.open("commvault")
        self.act("commvault", "login", {"user": "admin"})

    def test_an_instance_comes_back_with_its_files_also_after_it_was_terminated(self):
        instance = self.running_aws()[0]
        self.commvault()
        shell = self.login(instance["name"])
        shell.run("echo before > /root/note")
        point = self.backup("aws", "instance", instance["name"])
        shell.run("echo after > /root/note")
        self.restore(point)
        self.assertEqual(shell.run("cat /root/note"), "before")
        self.assert_new_boot(shell)
        self.act("aws", "terminate_instance", {"instance_id": instance["id"]})
        self.assert_off(shell)
        self.restore(point)
        self.assertEqual(shell.run("cat /root/note"), "before")
        self.assertIn(instance["name"], [i["name"] for i in self.running_aws()])

    def test_a_data_disk_restore_puts_back_that_disk_only(self):
        first, other = self.running_aws()[:2]
        upsert_server(self.sid, {"id": f"aws-{first['id']}", "hostname": first["name"],
                                 "primary_ip": first["privateIp"], "tags": {"role": "primary"}}, source="test")
        self.commvault()
        shell = self.login(other["name"])
        self.act("aws", "attach_volume", {"volume_id": "vol-data7", "instance_id": other["id"], "size_gb": 33})
        device = next(line.split()[0] for line in shell.run("lsblk").splitlines() if "33G" in line)
        shell.run(f"mkfs.ext4 /dev/{device}")
        shell.run("mkdir /data")
        shell.run(f"mount /dev/{device} /data")
        shell.run("echo v1 > /data/ledger")
        point = self.backup("aws", "disk", "vol-data7")
        shell.run("echo v2 > /data/ledger")
        shell.run("echo kept > /root/other")
        self.restore(point)
        self.assertEqual(shell.run("cat /data/ledger"), "v1")
        self.assertEqual(shell.run("cat /root/other"), "kept")

    def test_a_database_restore_puts_its_databases_back(self):
        self.open("gcp")
        self.act("gcp", "login", {"user": "admin"})
        self.act("gcp", "create_sql_instance", {"name": "orders-db"})
        self.act("gcp", "create_sql_database", {"instance": "orders-db", "name": "billing"})
        self.commvault()
        point = self.backup("gcp", "database", "orders-db")
        self.act("gcp", "create_sql_database", {"instance": "orders-db", "name": "junk"})
        self.restore(point)
        found = next(d for d in self.open("gcp")["state"]["cloud_sql_instances"] if d["name"] == "orders-db")
        self.assertEqual([d["name"] for d in found["databases"]], ["postgres", "billing"])

    def test_a_deleted_volume_comes_back(self):
        self.open("aws")
        volume = self.act("aws", "create_volume", {"size_gb": 12})["volume_id"]
        self.commvault()
        point = self.backup("aws", "disk", volume)
        self.act("aws", "delete_volume", {"volume_id": volume})
        self.assertNotIn(volume, [v["id"] for v in self.open("aws")["state"]["volumes"]])
        self.restore(point)
        self.assertIn(volume, [v["id"] for v in self.open("aws")["state"]["volumes"]])

    def test_a_policy_backs_up_on_schedule_and_keeps_only_its_retention(self):
        volume = self.open("aws")["state"]["volumes"][0]["id"]
        self.commvault()
        self.act("commvault", "cloud_policy_create", {"name": "daily", "frequency_hours": 24, "retention": 2})
        self.act("commvault", "cloud_policy_assign", {"policy": "daily", "engine": "aws", "kind": "disk", "name": volume})

        def points() -> list[str]:
            return [p["id"] for p in self.act("commvault", "cloud_list")["points"]]

        self.assertEqual(points(), ["crp-1"])
        self.open("commvault")
        self.assertEqual(points(), ["crp-1"])  # not due yet
        for day in (1, 2):
            with mock.patch.object(cloud_protect, "_now", return_value=time.time() + day * 86400 + 60):
                self.open("commvault")
        self.assertEqual(points(), ["crp-2", "crp-3"])
        held = {p["name"] for p in company.snapshot(self.user)["protection"] if p["how"] == "Commvault"}
        self.assertIn(volume, held)


@override_settings(CACHES=LOCMEM)
class DroppedSessionTests(Case):
    def connect(self, name: str, address: str):
        shell = self.login("jump01")
        shell.run(f"echo '{address} {name}' >> /etc/hosts")
        shell._host_ips = {address: name}
        shell.run(f"ssh root@{name}")
        self.assertEqual(shell.state.hostname, name)
        return shell

    def assert_dropped(self, shell):
        self.assertIn("closed by remote host", shell.run("uptime"))
        self.assertEqual(shell.state.hostname, "jump01")

    def test_azure(self):
        vm = self.open("azure")["state"]["vms"][0]
        self.act("azure", "login", {"user": "admin"})
        shell = self.connect(vm["name"], vm["private_ip"])
        self.act("azure", "vm_action", {"vm_name": vm["name"], "op": "restart"})
        self.assert_dropped(shell)

    def test_gcp(self):
        vm = self.open("gcp")["state"]["instances"][0]
        self.act("gcp", "login", {"user": "admin"})
        shell = self.connect(vm["name"], vm["internal_ip"])
        self.act("gcp", "reset_instance", {"instance_name": vm["name"]})
        self.assert_dropped(shell)

    def test_openstack(self):
        vm = self.open("openstack")["state"]["instances"][0]
        self.act("openstack", "login", {"user": "admin"})
        shell = self.connect(vm["name"], vm["private_ip"])
        self.act("openstack", "reboot_instance", {"name": vm["name"]})
        self.assert_dropped(shell)

    def test_data_center_bmc(self):
        self.open("datacenter")
        shell = self.connect("app-prod-01", "10.20.30.45")
        self.act("datacenter", "bmc_power", {"asset_id": "srv-r05-u10", "mode": "reset"})
        self.assert_dropped(shell)

    def test_maas(self):
        self.open("baremetal")
        self.act("baremetal", "login", {"user": "admin"})
        machine = next(m for m in self.open("baremetal")["state"]["maas"]["machines"] if m["power"] == "on" and m["ip"])
        shell = self.connect(machine["hostname"], machine["ip"])
        self.act("baremetal", "maas_power", {"machine_ids": [machine["id"]], "power": "off"})
        self.assert_dropped(shell)


@override_settings(CACHES=LOCMEM)
class TerraformPowerTests(Case):
    def test_destroying_what_terraform_made_leaves_the_lab_server_running(self):
        kinds = ("aws_instance", "azurerm_linux_virtual_machine", "google_compute_instance",
                 "vsphere_virtual_machine", "maas_machine")
        self.open("terraform")
        self.act("terraform", "save_files",
                 {"files": {"main.tf": "".join(f'resource "{kind}" "tfdemo" {{\n}}\n' for kind in kinds)}})
        self.act("terraform", "terraform_init")
        self.act("terraform", "terraform_plan")
        shell = self.shell()
        shell.run("true")
        self.act("terraform", "terraform_apply")
        self.assertNotIn("powered off", shell.run("uptime"))
        self.act("terraform", "terraform_destroy")
        self.assertNotIn("powered off", shell.run("uptime"))
        self.assertNotIn("powered off", self.shell().run("uptime"))


@override_settings(CACHES=LOCMEM)
class ClusterNodeBootTests(EnvironmentCase):
    def restarts(self) -> int:
        return sum(c["restartCount"] for p in self.open("k8s")["cluster"]["pods"] if p["node"] == "node2"
                   for c in p["containers"])

    def test_a_rebooted_host_restarts_the_containers_of_its_node(self):
        self.open("datacenter")
        before = self.restarts()
        self.act("datacenter", "bmc_power", {"asset_id": "srv-r05-u10", "mode": "reset"})
        self.assertGreater(self.restarts(), before)
        self.assertEqual(self.restarts(), self.restarts())  # one boot, counted once

    def test_the_uptime_of_a_node_starts_over_with_its_boot(self):
        self.assertIn("41 days", k8s_hostboot.uptime_line({}))
        self.assertIn("0 min", k8s_hostboot.uptime_line({"_host": {"booted_at": time.time()}}))
