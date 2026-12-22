"""Unit-addressable FRUs, per-PSU cords, DIMM seating, PCIe reseat and process-stable identities."""

import os
import subprocess
import sys
import uuid
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import dc_support_model as sm

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-unit-tests"}}
SRV = "srv-r01-u12"


@override_settings(CACHES=LOCMEM)
class DcUnitTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.sid = str(uuid.uuid4())
        self.state = dc.get_state(self.sid)["state"]
        # start every server healthy so the planted legacy faults do not interfere
        for s in self.state["servers"]:
            for k in s["components"]:
                s["components"][k] = "healthy"
        self.state["broken"] = {}
        entry = dc._load(self.sid)
        entry["state"] = self.state
        dc._save(self.sid, entry)

    def tearDown(self):
        cache.clear()

    def srv(self):
        return next(s for s in dc.get_state(self.sid)["state"]["servers"] if s["id"] == SRV)

    def act(self, action, **payload):
        payload.setdefault("asset_id", SRV)
        return dc.apply_action(self.sid, action, payload)

    # ── (1) per-unit faults and replacements ───────────────────────────────

    def test_fan_fault_and_replace_one_unit_at_a_time(self):
        self.assertTrue(self.act("inject_failure", preset="fan", unit_id="FAN3")["ok"])
        self.act("inject_failure", preset="fan", unit_id="FAN5")
        fans = {f["id"]: f for f in self.srv()["hardware"]["fans"]}
        self.assertEqual([k for k, f in fans.items() if f["status"] == "failed"], ["FAN3", "FAN5"])
        self.assertEqual(fans["FAN1"]["status"], "healthy")  # the old code always faulted FAN1
        res = self.act("replace_fan", unit_id="FAN3")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["unit_id"], "FAN3")
        s = self.srv()
        self.assertEqual({f["id"] for f in s["hardware"]["fans"] if f["status"] == "failed"}, {"FAN5"})
        self.assertEqual(s["components"]["fan"], "failed")  # still one dead fan
        self.assertEqual(dc.get_state(self.sid)["state"]["broken"]["component"], "fan")
        self.act("replace_fan", unit_id="FAN5")
        s = self.srv()
        self.assertEqual(s["components"]["fan"], "healthy")
        self.assertEqual(next(f for f in s["hardware"]["fans"] if f["id"] == "FAN5")["rpm"], 7450)
        self.assertFalse(dc.get_state(self.sid)["state"]["broken"])

    def test_class_level_replace_still_swaps_everything(self):
        self.act("inject_failure", preset="fan", unit_id="FAN2")
        self.act("inject_failure", preset="fan", unit_id="FAN4")
        self.assertTrue(self.act("replace_fan")["ok"])
        s = self.srv()
        self.assertTrue(all(f["status"] == "healthy" for f in s["hardware"]["fans"]))
        self.assertEqual(s["components"]["fan"], "healthy")

    def test_default_inject_faults_first_unit_for_disk_and_gpu_too(self):
        self.act("inject_failure", preset="ssd")
        self.act("inject_failure", preset="gpu")
        s = self.srv()
        self.assertEqual([d["id"] for d in s["hardware"]["storage"] if d["status"] == "failed"], ["BAY0"])
        self.assertEqual([g["id"] for g in s["hardware"]["gpus"] if g["status"] == "failed"], ["GPU0"])

    def test_drive_bay_addressing_by_id_or_number(self):
        self.act("inject_failure", preset="ssd", bay=2)
        self.assertEqual([d["id"] for d in self.srv()["hardware"]["storage"] if d["status"] == "failed"], ["BAY2"])
        wrong = self.act("replace_disk", bay=0)
        self.assertTrue(wrong["ok"])
        self.assertEqual(wrong["component_status"], "failed")  # replaced the wrong bay: fault remains
        self.assertEqual(self.srv()["components"]["disk"], "failed")
        self.assertTrue(self.act("replace_disk", unit_id="bay2")["ok"])
        self.assertEqual(self.srv()["components"]["disk"], "healthy")

    def test_nic_units_and_legacy_class_fault_attributed_to_first_unit(self):
        s = self.srv()
        self.assertEqual([n["id"] for n in s["hardware"]["nics"]], ["NIC1", "NIC2"])
        # a lab that sets only the class flag: unit replace of the wrong NIC must not clear it
        entry = dc._load(self.sid)
        next(x for x in entry["state"]["servers"] if x["id"] == SRV)["components"]["nic"] = "failed"
        dc._save(self.sid, entry)
        self.assertEqual(self.act("replace_nic", unit_id="NIC2")["component_status"], "failed")
        self.assertEqual(self.act("replace_nic", unit_id="NIC1")["component_status"], "healthy")

    def test_unknown_unit_is_rejected_and_lists_valid_ids(self):
        res = self.act("replace_gpu", unit_id="GPU9")
        self.assertFalse(res["ok"])
        self.assertIn("GPU0", res["error"])
        self.assertFalse(self.act("inject_failure", preset="fan", unit_id="FAN99")["ok"])
        self.assertEqual(self.srv()["components"]["fan"], "healthy")
        self.assertFalse(self.act("replace_cpu", unit_id="CPU1")["ok"])

    def test_gpu_node_has_four_gpus(self):
        node = next(s for s in dc.get_state(self.sid)["state"]["servers"] if s.get("role") == "gpu_node")
        self.assertEqual(len(node["hardware"]["gpus"]), 4)

    def test_dimm_inject_and_class_replace_clear_the_slot(self):
        self.act("inject_failure", preset="dimm", unit_id="B1")
        slots = {d["id"]: d for d in self.srv()["motherboard"]["dimm_slots"]}
        self.assertEqual(slots["B1"]["status"], "failed")
        self.assertEqual(slots["A1"]["status"], "healthy")
        self.act("replace_dimm")
        self.assertEqual({d["id"]: d for d in self.srv()["motherboard"]["dimm_slots"]}["B1"]["status"], "healthy")

    # ── (2) per-PSU power cord ─────────────────────────────────────────────

    def test_psu_cord_pull_keeps_dual_corded_server_up_until_both_out(self):
        self.act("set_server_power_feeds", power_feeds=["A", "B"])
        res = self.act("psu_cord", psu_id="PSU1", op="unplug")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["live_feeds"], ["B"])
        s = self.srv()
        self.assertEqual(s["power_state"], "on")
        self.assertFalse(next(p for p in s["hardware"]["psus"] if p["id"] == "PSU1")["cord_connected"])
        pdus = {p["id"]: p for p in dc.get_state(self.sid)["state"]["power_chain"]["rack_pdus"]}
        self.assertGreater(pdus["PDU-R01-B"]["load_kw"], 0)
        res = self.act("unplug_psu_cord", psu_id="PSU2")
        self.assertEqual(res["live_feeds"], [])
        self.assertEqual(self.srv()["power_state"], "off")
        self.assertTrue(self.act("plug_psu_cord", psu_id="PSU1")["ok"])
        self.assertEqual(dc._server_feeds(self.srv()), ["A"])

    def test_psu_cord_on_single_corded_server_kills_it_and_bad_input_is_rejected(self):
        self.assertEqual(self.act("psu_cord", psu_id="PSU1", connected=False)["power_state"], "off")
        self.assertFalse(self.act("psu_cord", psu_id="PSU9", op="plug")["ok"])
        self.assertFalse(self.act("psu_cord", psu_id="PSU1")["ok"])

    def test_service_mode_disconnect_power_unplugs_every_cord(self):
        self.act("service_mode_action", op="disconnect_power")
        self.assertTrue(all(not p["cord_connected"] for p in self.srv()["hardware"]["psus"]))
        self.act("service_mode_action", op="reconnect_power")
        self.assertTrue(all(p["cord_connected"] for p in self.srv()["hardware"]["psus"]))

    def test_replace_one_psu_by_id(self):
        self.act("inject_failure", preset="psu", unit_id="PSU2")
        self.assertEqual([p["id"] for p in self.srv()["hardware"]["psus"] if p["status"] == "failed"], ["PSU2"])
        self.act("replace_power", unit_id="PSU1")
        self.assertEqual(self.srv()["components"]["power"], "failed")
        self.act("replace_power", unit_id="PSU2")
        self.assertEqual(self.srv()["components"]["power"], "healthy")

    # ── (3) DIMM seating policy ────────────────────────────────────────────

    def test_replace_dimm_slot_leaves_the_fresh_module_seated(self):
        self.act("service_mode_action", op="open_cover")
        self.act("motherboard_ops", op="reseat_dimm", slot_id="A2")  # unseat
        slot = next(d for d in self.srv()["motherboard"]["dimm_slots"] if d["id"] == "A2")
        self.assertFalse(slot["clips_locked"])
        self.assertEqual(slot["status"], "unseated")
        self.assertTrue(self.act("replace_dimm_slot", slot_id="A2")["ok"])
        slot = next(d for d in self.srv()["motherboard"]["dimm_slots"] if d["id"] == "A2")
        self.assertTrue(slot["clips_locked"])
        self.assertTrue(slot["populated"])
        self.assertEqual(slot["status"], "healthy")
        self.assertEqual(slot["replacements"], 1)

    # ── (4) PCIe pull / install ────────────────────────────────────────────

    def test_install_pcie_reseats_the_same_device_with_its_bandwidth(self):
        self.act("service_mode_action", op="open_cover")
        before = next(p for p in self.srv()["motherboard"]["pcie_slots"] if p["id"] == "PCIE3")
        self.act("motherboard_ops", op="remove_pcie", slot_id="PCIE3")
        self.assertIsNone(next(p for p in self.srv()["motherboard"]["pcie_slots"] if p["id"] == "PCIE3")["device"])
        self.act("motherboard_ops", op="install_pcie", slot_id="PCIE3")  # no device named: the pulled card goes back
        after = next(p for p in self.srv()["motherboard"]["pcie_slots"] if p["id"] == "PCIE3")
        self.assertEqual(after["device"], before["device"])
        self.assertEqual(after["bw_gbs"], before["bw_gbs"])
        self.assertNotIn("pulled", after)

    def test_install_pcie_new_device_bandwidth_follows_the_link(self):
        self.act("service_mode_action", op="open_cover")
        self.act("motherboard_ops", op="remove_pcie", slot_id="PCIE3")
        self.act("motherboard_ops", op="install_pcie", slot_id="PCIE3", device="ConnectX-7 100GbE")
        slot = next(p for p in self.srv()["motherboard"]["pcie_slots"] if p["id"] == "PCIE3")
        self.assertEqual(slot["device"], "ConnectX-7 100GbE")
        self.assertEqual(slot["bw_gbs"], 12.5)  # 100 Gb/s line rate, within the gen4 x8 link (15.8 GB/s)
        self.assertNotEqual(slot["bw_gbs"], 4.0)
        self.act("motherboard_ops", op="remove_pcie", slot_id="PCIE5")  # empty slot: nothing to remember
        self.act("motherboard_ops", op="install_pcie", slot_id="PCIE5", device="Some Card")
        self.assertEqual(next(p for p in self.srv()["motherboard"]["pcie_slots"] if p["id"] == "PCIE5")["bw_gbs"], 2.0)  # gen4 x4 link, a quarter of 7.9 GB/s

    def test_reseating_a_failed_card_does_not_heal_it(self):
        self.act("service_mode_action", op="open_cover")
        entry = dc._load(self.sid)
        next(p for p in next(x for x in entry["state"]["servers"] if x["id"] == SRV)["motherboard"]["pcie_slots"] if p["id"] == "PCIE1")["status"] = "failed"
        dc._save(self.sid, entry)
        self.act("motherboard_ops", op="remove_pcie", slot_id="PCIE1")
        self.act("motherboard_ops", op="install_pcie", slot_id="PCIE1")
        self.assertEqual(next(p for p in self.srv()["motherboard"]["pcie_slots"] if p["id"] == "PCIE1")["status"], "failed")
        self.act("motherboard_ops", op="remove_pcie", slot_id="PCIE1")
        self.act("motherboard_ops", op="install_pcie", slot_id="PCIE1", device="NVIDIA A40", new=True)  # a replacement card, same model
        self.assertEqual(next(p for p in self.srv()["motherboard"]["pcie_slots"] if p["id"] == "PCIE1")["status"], "healthy")


class StableIdentityTests(SimpleTestCase):
    def test_service_tag_and_bmc_ip_do_not_depend_on_the_process_hash_seed(self):
        code = (
            "from apps.vmware_sim.datacenter_digital_twin import build_bmc, det_int;"
            "print(det_int('srv-r01-u12', 10_000_000), build_bmc('web-prod-01','Dell','on')['network']['ipv4'])"
        )
        outs = set()
        for seed in ("1", "2", "random"):
            env = {**os.environ, "PYTHONHASHSEED": seed}
            r = subprocess.run([sys.executable, "-c", code], cwd=str(Path(settings.BASE_DIR)), env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-500:])
            outs.add(r.stdout.strip())
        self.assertEqual(len(outs), 1, outs)

    @override_settings(CACHES=LOCMEM)
    def test_engine_tag_is_prefix_plus_seven_digits_and_matches_inventory(self):
        cache.clear()
        sid = str(uuid.uuid4())
        for s in dc.get_state(sid)["state"]["servers"]:
            self.assertRegex(s["service_tag"], r"^[A-Z0-9]*?\d{7}$", s["service_tag"])
            self.assertEqual(s["inventory"]["serial"], s["service_tag"])
        cache.clear()

    def test_support_tags_are_deterministic_and_distinct_from_each_other(self):
        self.assertEqual(sm.stable_tag("srv-r01-u12"), sm.stable_tag("srv-r01-u12"))
        self.assertRegex(sm.stable_tag("srv-r01-u12"), r"^[0-9A-Z]{7}$")
        self.assertNotEqual(sm.stable_tag("srv-r01-u12"), sm.stable_tag("srv-r01-u13"))
