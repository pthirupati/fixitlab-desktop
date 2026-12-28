"""Racking, decommissioning and part swaps on the datacenter floor, and what the CMDB records about them."""
from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import datacenter_engine as dc


class FieldOpsTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.sid = "dc-field-1"
        dc.get_state(self.sid)

    def act(self, action, **payload):
        return dc.apply_action(self.sid, action, payload)

    def cmdb(self):
        return dc.get_state(self.sid)["state"]["cmdb"]

    def asset(self, hostname):
        return next((a for a in self.cmdb()["assets"] if a["hostname"] == hostname), None)

    def install(self):
        rack = next(r for r in self.cmdb()["racks"] if r["free_units"])
        result = self.act("install_server", rack_id=rack["id"], u_slot=rack["free_units"][0], hostname="new-node-01")
        self.assertTrue(result["ok"], result)
        return rack["id"], rack["free_units"][0]

    def test_a_new_server_is_racked_off_and_unpatched_and_recorded(self):
        rack, unit = self.install()
        asset = self.asset("new-node-01")
        self.assertEqual((asset["rack"], asset["u_slot"], asset["power"]), (rack, unit, "off"))
        self.assertTrue(all(c["status"] == "unseated" for c in asset["cables"]))
        self.assertEqual(self.cmdb()["changes"][0]["action"], "install_server")
        self.assertFalse(self.act("install_server", rack_id=rack, u_slot=unit, hostname="other-01")["ok"])

    def test_parts_need_the_server_off_when_they_are_not_hot_swappable(self):
        self.install()
        host = self.asset("new-node-01")["asset_id"]
        self.assertTrue(self.act("remove_part", asset_id=host, part="dimm", unit_id="A1")["ok"])
        self.assertNotIn("A1", self.asset("new-node-01")["parts"]["dimm"])
        self.assertTrue(self.act("install_part", asset_id=host, part="dimm", unit_id="A1")["ok"])
        self.assertIn("A1", self.asset("new-node-01")["parts"]["dimm"])
        running = next(a for a in self.cmdb()["assets"] if a["power"] == "on")
        refused = self.act("remove_part", asset_id=running["asset_id"], part="dimm", unit_id="A1")
        self.assertIn("Power the server off", refused["error"])

    def test_a_server_leaves_the_rack_only_off_and_unpatched(self):
        self.install()
        host = self.asset("new-node-01")["asset_id"]
        self.assertTrue(self.act("plug_cable", asset_id=host, cable_id="NIC0-front")["ok"])
        self.assertIn("Unplug", self.act("remove_server", asset_id=host)["error"])
        self.assertTrue(self.act("unplug_cable", asset_id=host, cable_id="NIC0-front")["ok"])
        self.assertTrue(self.act("remove_server", asset_id=host)["ok"])
        self.assertIsNone(self.asset("new-node-01"))
        self.assertEqual(self.cmdb()["retired"][0]["hostname"], "new-node-01")

    def test_graded_servers_cannot_be_taken_apart(self):
        entry = dc._load(self.sid)
        entry["state"]["graded"] = True
        dc._save(self.sid, entry)
        seeded = self.cmdb()["assets"][0]
        self.assertTrue(seeded["protected"])
        self.assertIn("graded", self.act("remove_server", asset_id=seeded["asset_id"])["error"])
