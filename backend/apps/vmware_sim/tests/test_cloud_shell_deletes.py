"""Portal Cloud Shell in non-graded sessions, and the delete commands added to `az` and `gcloud`."""

from django.core.cache import cache
from django.test import TestCase

from apps.vmware_sim import azure_engine as ae
from apps.vmware_sim import gcp_engine as ge


class AzureCloudShellTests(TestCase):
    def setUp(self):
        cache.clear()
        self.sid = "test-cloud-shell-az"
        ae.drop_session(self.sid)
        ae.get_state(self.sid, "")
        ae.apply_action(self.sid, "login", {"user": "admin@fixitlab.onmicrosoft.com"})

    def tearDown(self):
        cache.clear()

    def sh(self, command):
        return ae.apply_action(self.sid, "cloud_shell", {"command": command})

    def names(self, key):
        return [r["name"] for r in ae.get_state(self.sid, "")["state"].get(key) or []]

    def test_cloud_shell_runs_the_cli_but_az_cli_stays_graded_only(self):
        res = self.sh("az vm list")
        self.assertTrue(res["ok"], res)
        self.assertIn("Name", res["stdout"])
        self.assertFalse(ae.apply_action(self.sid, "az_cli", {"command": "az vm list"})["ok"])

    def test_create_and_delete_round_trips(self):
        for create, delete, key, name in [
            ("az disk create -n disk-tmp", "az disk delete -n disk-tmp --yes", "disks", "disk-tmp"),
            ("az network vnet create -n vnet-tmp", "az network vnet delete -n vnet-tmp", "vnets", "vnet-tmp"),
            ("az network nsg create -n nsg-tmp", "az network nsg delete -n nsg-tmp", "nsgs", "nsg-tmp"),
            ("az network public-ip create -n pip-tmp", "az network public-ip delete -n pip-tmp", "public_ips", "pip-tmp"),
            ("az storage account create -n sttmp01", "az storage account delete -n sttmp01 --yes", "storage_accounts", "sttmp01"),
            ("az group create -n rg-tmp", "az group delete -n rg-tmp --yes", "resource_groups", "rg-tmp"),
        ]:
            with self.subTest(name=name):
                self.assertTrue(self.sh(create)["ok"])
                self.assertIn(name, self.names(key))
                res = self.sh(delete)
                self.assertTrue(res["ok"], res)
                self.assertNotIn(name, self.names(key))

    def test_attached_disk_is_not_deleted(self):
        self.assertTrue(self.sh("az disk create -n disk-busy")["ok"])
        vm = self.names("vms")[0]
        self.assertTrue(self.sh(f"az vm disk attach --vm-name {vm} --disk disk-busy")["ok"])
        res = self.sh("az disk delete -n disk-busy --yes")
        self.assertFalse(res["ok"])
        self.assertIn("disk-busy", self.names("disks"))


class GcloudDeleteTests(TestCase):
    def setUp(self):
        cache.clear()
        self.sid = "test-cloud-shell-gcp"
        ge.drop_session(self.sid)
        ge.get_state(self.sid, "")
        ge.apply_action(self.sid, "login", {"user": "admin@fixitlab.io"})

    def tearDown(self):
        cache.clear()

    def names(self, key):
        return [r["name"] for r in ge.get_state(self.sid, "")["state"].get(key) or []]

    def test_disk_and_snapshot_delete(self):
        self.assertTrue(ge.run_command(self.sid, "gcloud compute disks create disk-tmp")["ok"])
        self.assertTrue(ge.run_command(self.sid, "gcloud compute disks snapshot disk-tmp --snapshot-names=snap-tmp")["ok"])
        self.assertTrue(ge.run_command(self.sid, "gcloud compute snapshots delete snap-tmp --quiet")["ok"])
        self.assertNotIn("snap-tmp", self.names("snapshots"))
        self.assertTrue(ge.run_command(self.sid, "gcloud compute disks delete disk-tmp --quiet")["ok"])
        self.assertNotIn("disk-tmp", self.names("disks"))

    def test_network_in_use_is_refused(self):
        in_use = ge.get_state(self.sid, "")["state"]["instances"][0]["network"]
        self.assertFalse(ge.run_command(self.sid, f"gcloud compute networks delete {in_use}")["ok"])
        self.assertIn(in_use, self.names("networks"))
