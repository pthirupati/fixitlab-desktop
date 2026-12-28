"""What a graded Terraform lab creates shows up in the cloud consoles and on the terminal, without touching the grade."""
import copy
import uuid
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation import server_identity as si
from apps.vmware_sim import aws_engine as ae
from apps.vmware_sim import azure_engine as aze
from apps.vmware_sim import gcp_engine as gce
from apps.vmware_sim import terraform_engine as te
from apps.vmware_sim import terraform_graded
from apps.vmware_sim import terraform_mirror as mirror
from apps.vmware_sim import terraform_provider as prov
from tests.test_terraform_labs import FIX, LOCMEM_CACHE, VAL


@override_settings(CACHES=LOCMEM_CACHE)
class GradedApplyReachesTheConsolesTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.sid = str(uuid.uuid4())
        te.get_state(self.sid, VAL)

    def _fix(self):
        out = ""
        for step in FIX[VAL]:
            if step[0] == "cli":
                out = te.apply_action(self.sid, "terraform_cli", {"command": step[1]}).get("output") or ""
            else:
                te.apply_action(self.sid, "save_files", {"files": {step[1]: step[2]}})
        return out

    def _aws(self):
        return (ae._load(self.sid) or {}).get("state") or {}

    def test_apply_fills_the_aws_account_links_and_ssh_without_changing_tfw(self):
        output = self._fix()
        self.assertIn("Created in the simulated cloud", output)
        account = self._aws()
        self.assertTrue(account["terraform_managed"])
        instances = account["instances"]
        self.assertTrue(instances)
        self.assertEqual({i["managedBy"] for i in instances}, {"terraform"})
        state = te._load(self.sid)["state"]
        before = copy.deepcopy(state["tfw"])
        links = mirror.console_links(state)
        self.assertTrue(any(link.get("path", "").startswith("/aws-sim/console/") or link.get("path", "").startswith("/aws-sim/ec2/")
                            for link in links))
        mirror.sync(self.sid, state, VAL)
        self.assertEqual(state["tfw"], before)
        self.assertTrue(si.list_servers(self.sid))

    def test_hand_made_rows_survive_and_destroy_removes_only_terraform_rows(self):
        self._fix()
        entry = ae._load(self.sid)
        entry["state"]["instances"].append({"id": "i-hand", "name": "by-hand", "state": "running"})
        ae._save(self.sid, entry)
        te.apply_action(self.sid, "terraform_cli", {"command": "terraform destroy -auto-approve"})
        self.assertEqual([i["id"] for i in self._aws()["instances"]], ["i-hand"])

    def test_clearing_the_lab_drops_the_account(self):
        self._fix()
        te.clear_session(self.sid)
        self.assertIsNone(ae._load(self.sid))


@override_settings(CACHES=LOCMEM_CACHE)
class OtherProvidersTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.sid = str(uuid.uuid4())
        self.tfw: dict = {}
        self.cloud = prov.Cloud(self.tfw)

    def _sync(self):
        with patch.object(terraform_graded, "current_state_obj", return_value={"resources": {}}):
            mirror.sync(self.sid, {"graded": True, "tfw": self.tfw}, VAL)

    def test_azure_vm_appears_in_the_portal(self):
        place = {"location": "eastus", "resource_group_name": "rg-app"}
        self.cloud.create("azurerm_resource_group", {"name": "rg-app", "location": "eastus"}, "rg")
        pip, _ = self.cloud.create("azurerm_public_ip", {**place, "name": "pip-app", "allocation_method": "Static"}, "pip")
        nic, _ = self.cloud.create("azurerm_network_interface", {**place, "name": "nic-app", "ip_configuration": [
            {"name": "c", "private_ip_address_allocation": "Dynamic", "public_ip_address_id": pip}]}, "nic")
        _, vm = self.cloud.create("azurerm_linux_virtual_machine", {
            **place, "name": "vm-app", "size": "Standard_B2s", "admin_username": "azureuser", "network_interface_ids": [nic]}, "vm")
        self.assertTrue(vm["public_ip_address"])
        with self.assertRaises(ValueError):
            self.cloud.create("azurerm_resource_group", {"name": "rg-app", "location": "eastus"}, "again")
        self._sync()
        state = aze._load(self.sid)["state"]
        self.assertEqual([v["name"] for v in state["vms"]], ["vm-app"])
        self.assertEqual([p["attached_to"] for p in state["public_ips"]], ["vm-app"])
        self.assertIn("rg-app", [g["name"] for g in state["resource_groups"]])

    def test_google_instance_appears_in_the_console(self):
        _, inst = self.cloud.create("google_compute_instance", {
            "name": "web-1", "machine_type": "e2-medium",
            "boot_disk": [{"initialize_params": [{"image": "debian-cloud/debian-12"}]}],
            "network_interface": [{"network": "default", "access_config": [{}]}]}, "web")
        self.assertTrue(inst["network_interface"][0]["access_config"][0]["nat_ip"])
        self._sync()
        self.assertEqual([i["name"] for i in gce._load(self.sid)["state"]["instances"]], ["web-1"])
