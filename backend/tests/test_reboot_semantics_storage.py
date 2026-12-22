"""Boot semantics of the storage models: boot epoch and uptime restart, volatile state resets, configuration persists."""
import uuid

from django.test import SimpleTestCase

from apps.vmware_sim import dellemc_engine as de
from apps.vmware_sim import netapp_engine as na


def _na():
    sid = str(uuid.uuid4())
    na.get_state(sid, "plain-cluster")
    na.apply_action(sid, "login", {})
    return sid


def _de():
    sid = str(uuid.uuid4())
    de.get_state(sid, "")
    de.apply_action(sid, "login", {})
    return sid


def check_restart_contract():
    out = []
    sid = _na()
    na.apply_action(sid, "advance_time", {"hours": 48})
    st = na.get_state(sid)["state"]
    n1 = next(n for n in st["nodes"] if n["name"] == "node-01")
    out.append(("ontap uptime counts simulated time", n1["uptime"].startswith("44d")))
    lif_home = {l["name"]: l["current_node"] for l in st["network_interfaces"]}
    res = na.apply_action(sid, "reboot_node", {"node": "node-01"})
    st = na.get_state(sid)["state"]
    n1 = next(n for n in st["nodes"] if n["name"] == "node-01")
    out.append(("ontap reboot ok", res["ok"]))
    out.append(("ontap boot epoch increments", n1["boot_epoch"] == 2))
    out.append(("ontap uptime restarts", n1["uptime"] == "0h"))
    out.append(("ontap flash cache is cold (volatile)", n1["cache_hit_pct"] < 20))
    out.append(("ontap LIFs reverted home", {l["name"]: l["current_node"] for l in st["network_interfaces"]} == lif_home))
    out.append(("ontap config persists", len(st["volumes"]) > 0 and len(st["aggregates"]) > 0))
    na.apply_action(sid, "advance_time", {"hours": 24})
    n1 = next(n for n in na.get_state(sid)["state"]["nodes"] if n["name"] == "node-01")
    out.append(("ontap cache warms with time", n1["cache_hit_pct"] > 20 and n1["uptime"] == "24h" or n1["uptime"] == "1d 0h"))
    sid = _de()
    de.apply_action(sid, "advance_time", {"hours": 100})
    pf = de.get_state(sid)["state"]["derived"]["platforms"]
    out.append(("idrac uptime", pf["idrac"]["uptime"].startswith("34 days")))
    de.apply_action(sid, "idrac_power", {"op": "cycle"})
    pf = de.get_state(sid)["state"]["derived"]["platforms"]
    out.append(("idrac boot epoch and uptime restart", pf["idrac"]["boot_epoch"] == 2 and pf["idrac"]["uptime"] == "0 hours"))
    out.append(("idrac BMC uptime keeps running", "days" in pf["idrac"]["bmc_uptime"]))
    out.append(("idrac POST recorded", pf["idrac"]["post"] == "complete"))
    de.apply_action(sid, "dd_filesys_restart", {})
    dd = de.get_state(sid)["state"]["derived"]["platforms"]["dd"]
    out.append(("dd epoch, sessions and cache reset", dd["filesys_boot_epoch"] == 2 and dd["boost_sessions"] == 0 and dd["cache_warm_pct"] < 20))
    st = de.get_state(sid)["state"]
    out.append(("dd config persists", len(st["dd"]["mtrees"]) == 2 and st["dd"]["mtrees"][1]["lock"] is not None))
    return out


class StorageRestartSemanticsTests(SimpleTestCase):
    def test_contract(self):
        for name, ok in check_restart_contract():
            with self.subTest(name):
                self.assertTrue(ok, name)

    def test_halted_node_has_no_uptime_and_boot_starts_new_epoch(self):
        sid = _na()
        na.apply_action(sid, "halt_node", {"node": "node-02"})
        n2 = next(n for n in na.get_state(sid)["state"]["nodes"] if n["name"] == "node-02")
        self.assertEqual(n2["uptime"], "-")
        na.apply_action(sid, "takeover", {"node": "node-02"})
        na.apply_action(sid, "boot_node", {"node": "node-02"})
        n2 = next(n for n in na.get_state(sid)["state"]["nodes"] if n["name"] == "node-02")
        self.assertEqual((n2["boot_epoch"], n2["state"]), (2, "waiting-for-giveback"))
        na.apply_action(sid, "giveback", {"node": "node-02"})
        self.assertEqual(next(n for n in na.get_state(sid)["state"]["nodes"] if n["name"] == "node-02")["state"], "up")

    def test_reboot_without_partner_is_an_outage_and_a_down_node_cannot_reboot(self):
        sid = _na()
        na.apply_action(sid, "halt_node", {"node": "node-02"})
        res = na.apply_action(sid, "reboot_node", {"node": "node-01"})
        self.assertTrue(res["ok"])
        self.assertIn("outage", res["message"])
        self.assertFalse(na.apply_action(sid, "reboot_node", {"node": "node-02"})["ok"])

    def test_cli_system_node_reboot(self):
        sid = _na()
        res = na.run_command(sid, "system node reboot -node node-01")
        st = na.get_state(sid)["state"]
        self.assertEqual(next(n for n in st["nodes"] if n["name"] == "node-01")["boot_epoch"], 2, res)

    def test_idrac_off_on_is_a_new_boot_and_failed_fan_shows_in_post(self):
        sid = _de()
        de.apply_action(sid, "idrac_fail_component", {"kind": "fan", "name": "Fan2"})
        de.apply_action(sid, "idrac_power", {"op": "off"})
        self.assertEqual(de.get_state(sid)["state"]["derived"]["platforms"]["idrac"]["uptime"], "-")
        de.apply_action(sid, "idrac_power", {"op": "on"})
        i = de.get_state(sid)["state"]["derived"]["platforms"]["idrac"]
        self.assertEqual((i["boot_epoch"], i["post"]), (2, "complete with warnings"))

    def test_dd_filesystem_disable_enable(self):
        sid = _de()
        de.apply_action(sid, "dd_filesys_disable", {})
        self.assertEqual(de.get_state(sid)["state"]["derived"]["platforms"]["dd"]["filesys_uptime"], "-")
        self.assertTrue(de.apply_action(sid, "dd_filesys_enable", {})["ok"])
        self.assertEqual(de.get_state(sid)["state"]["derived"]["platforms"]["dd"]["filesys_boot_epoch"], 2)
