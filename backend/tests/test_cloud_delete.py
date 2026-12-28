from django.test import SimpleTestCase

from apps.vmware_sim import cloud_delete


class CloudDeleteTests(SimpleTestCase):
    def state(self):
        return {"resource_groups": [{"name": "rg-a"}, {"name": "rg-b"}],
                "vnets": [{"name": "vnet-a", "resource_group": "rg-a", "subnets": [{"name": "web"}, {"name": "spare"}]}],
                "vms": [{"name": "vm1", "resource_group": "rg-a", "vnet": "vnet-a", "subnet": "web"}]}

    def test_resources_in_use_are_refused(self):
        state = self.state()
        self.assertFalse(cloud_delete.azure(state, {"kind": "vnet", "name": "vnet-a"})["ok"])
        self.assertFalse(cloud_delete.azure(state, {"kind": "subnet", "name": "web", "parent": "vnet-a"})["ok"])
        self.assertTrue(cloud_delete.azure(state, {"kind": "subnet", "name": "spare", "parent": "vnet-a"})["ok"])
        self.assertFalse(cloud_delete.gcp({"disks": [{"name": "d", "attached_to": "vm1"}]}, {"kind": "disk", "name": "d"})["ok"])

    def test_deleting_a_resource_group_takes_its_contents(self):
        state = self.state()
        self.assertTrue(cloud_delete.azure(state, {"kind": "resource_group", "name": "rg-a"})["ok"])
        self.assertEqual((state["vms"], state["vnets"], [g["name"] for g in state["resource_groups"]]), ([], [], ["rg-b"]))

    def test_graded_labs_refuse(self):
        for delete in (cloud_delete.azure, cloud_delete.gcp):
            self.assertEqual(delete({"graded": True}, {"kind": "snapshot", "name": "s"}),
                             {"ok": False, "error": cloud_delete.GRADED_REFUSAL})
