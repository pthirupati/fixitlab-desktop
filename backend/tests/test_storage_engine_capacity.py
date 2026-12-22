"""Tests for storage-pool capacity enforcement and per-key grader feedback in
the NetApp ONTAP and Dell EMC Unisphere console simulators.

Covers the two behaviours the 2026-08 audit flagged as missing: volume
create/resize/expand must respect the aggregate/array free space they display
(and charge it on success), and the fail-closed graders must name the specific
unmet objective instead of a generic "still has unresolved issues" string.
"""

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import dellemc_engine as de
from apps.vmware_sim import netapp_engine as ne
from apps.vmware_sim import soc_engine as se


class NetAppCapacityTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = "netapp-capacity-session"
        ne.drop_session(self.sid)
        self.addCleanup(ne.drop_session, self.sid)
        ne._ensure(self.sid, "")
        ne.apply_action(self.sid, "login", {"user": "admin"})

    def _aggr(self, name="aggr1"):
        state = ne.get_state(self.sid)["state"]
        return next(a for a in state["aggregates"] if a["name"] == name)

    def test_create_volume_rejected_when_larger_than_aggregate_free_space(self):
        # aggr1 ships 5000GB size / 1800GB used -> 3200GB free.
        res = ne.apply_action(self.sid, "create_volume", {
            "name": "vol_huge", "aggregate": "aggr1", "size_gb": 4000,
        })
        self.assertFalse(res["ok"])
        self.assertIn("3200GB free", res["error"])
        state = ne.get_state(self.sid)["state"]
        self.assertIsNone(ne._find_volume(state, "vol_huge"))
        self.assertEqual(self._aggr()["used_gb"], 1800)

    def test_create_volume_charges_the_aggregate(self):
        res = ne.apply_action(self.sid, "create_volume", {
            "name": "vol_app", "aggregate": "aggr1", "size_gb": 400,
        })
        self.assertTrue(res["ok"])
        self.assertEqual(self._aggr()["used_gb"], 2200)

    def test_create_volume_on_unknown_aggregate_is_rejected(self):
        res = ne.apply_action(self.sid, "create_volume", {
            "name": "vol_nowhere", "aggregate": "aggr99", "size_gb": 10,
        })
        self.assertFalse(res["ok"])
        self.assertIn("aggr99", res["error"])

    def test_free_space_does_not_drift_across_repeated_creates(self):
        # Two 1600GB volumes exactly consume aggr1's 3200GB of free space; a
        # third must fail, which only holds if used_gb is updated each time.
        for i in range(2):
            res = ne.apply_action(self.sid, "create_volume", {
                "name": f"vol_fill{i}", "aggregate": "aggr1", "size_gb": 1600,
            })
            self.assertTrue(res["ok"], res)
        self.assertEqual(self._aggr()["used_gb"], 5000)
        res = ne.apply_action(self.sid, "create_volume", {
            "name": "vol_overflow", "aggregate": "aggr1", "size_gb": 1,
        })
        self.assertFalse(res["ok"])
        self.assertIn("0GB free", res["error"])

    def test_resize_beyond_aggregate_free_space_is_rejected(self):
        res = ne.apply_action(self.sid, "resize_volume", {
            "name": "vol_web_data", "size_gb": 5000,
        })
        self.assertFalse(res["ok"])
        self.assertIn("free", res["error"])
        state = ne.get_state(self.sid)["state"]
        self.assertEqual(ne._find_volume(state, "vol_web_data")["size_gb"], 100)

    def test_resize_charges_only_the_delta(self):
        res = ne.apply_action(self.sid, "resize_volume", {
            "name": "vol_web_data", "size_gb": 300,
        })
        self.assertTrue(res["ok"], res)
        # 100GB -> 300GB is a 200GB delta, not a 300GB charge.
        self.assertEqual(self._aggr()["used_gb"], 2000)

    def test_shipped_resize_scenario_remains_solvable(self):
        """The 'grow vol_web_data' preset must still pass under enforcement."""
        ne.drop_session(self.sid)
        ne._ensure(self.sid, "netapp-resize-volume")
        ne.apply_action(self.sid, "login", {"user": "admin"})
        # No explicit size -> engine doubles 100GB to 200GB.
        res = ne.apply_action(self.sid, "resize_volume", {"name": "vol_web_data"})
        self.assertTrue(res["ok"], res)
        ok, message = ne.validate_netapp_lab(self.sid, "netapp-resize-volume")
        self.assertTrue(ok, message)


class DellEMCCapacityTests(SimpleTestCase):
    """The PowerMax pool charges allocation and enforces the subscription limit (new SRP model)."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = "dellemc-capacity-session"
        de.drop_session(self.sid)
        self.addCleanup(de.drop_session, self.sid)
        de._ensure(self.sid, "")
        de.apply_action(self.sid, "login", {"user": "admin"})

    def _srp(self):
        return de.get_state(self.sid)["state"]["derived"]["srp"]

    def test_create_volume_beyond_the_subscription_limit_is_rejected(self):
        before = len(de.get_state(self.sid)["state"]["volumes"])
        res = de.apply_action(self.sid, "create_volume", {"size_gb": 16000})
        self.assertFalse(res["ok"])
        self.assertIn("subscription limit exceeded", res["error"])
        self.assertEqual(len(de.get_state(self.sid)["state"]["volumes"]), before)

    def test_create_volume_raises_the_subscription_but_not_the_written_space(self):
        sub, used = self._srp()["subscribed_gb"], self._srp()["used_gb"]
        res = de.apply_action(self.sid, "create_volume", {"size_gb": 1024})
        self.assertTrue(res["ok"], res)
        self.assertEqual(self._srp()["subscribed_gb"], sub + 1024)
        self.assertEqual(self._srp()["used_gb"], used)  # thin: nothing written yet

    def test_expand_volume_beyond_the_limit_is_rejected_and_leaves_the_size(self):
        res = de.apply_action(self.sid, "expand_volume", {"volume_id": "0001", "size_gb": 16000})
        self.assertFalse(res["ok"])
        self.assertIn("subscription limit", res["error"])
        state = de.get_state(self.sid)["state"]
        self.assertEqual(next(v for v in state["volumes"] if v["id"] == "0001")["size_gb"], 100)

    def test_expand_charges_only_the_delta_to_the_subscription(self):
        sub = self._srp()["subscribed_gb"]
        res = de.apply_action(self.sid, "expand_volume", {"volume_id": "0001", "size_gb": 100 + 2048})
        self.assertTrue(res["ok"], res)
        self.assertEqual(self._srp()["subscribed_gb"], sub + 2048)

    def test_writes_consume_the_pool_and_fail_when_it_is_full(self):
        used = self._srp()["used_gb"]
        self.assertTrue(de.apply_action(self.sid, "simulate_write", {"storage_group": "SG_web_prod", "gb": 20})["ok"])
        self.assertEqual(self._srp()["used_gb"], used + 20)
        res = de.apply_action(self.sid, "simulate_write", {"storage_group": "SG_web_prod", "gb": 5000})
        self.assertFalse(res["ok"])

    def test_the_shipped_free_lab_remains_solvable(self):
        de.drop_session(self.sid)
        de._ensure(self.sid, "powermax-masking-broken")
        de.apply_action(self.sid, "login", {"user": "admin"})
        self.assertTrue(de.apply_action(self.sid, "create_masking_view", {"name": "MV_db01", "storage_group": "SG_db_prod", "host": "db01", "port_group": "PG_db"})["ok"])
        self.assertTrue(de.apply_action(self.sid, "rescan_host", {"host": "db01"})["ok"])
        ok, message = de.validate_dellemc_lab(self.sid, "powermax-masking-broken")
        self.assertTrue(ok, message)


class GraderMessageTests(SimpleTestCase):
    """The grader must name the unmet objective, not just say 'issues'."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_netapp_names_the_specific_objective(self):
        sid = "netapp-msg-session"
        ne.drop_session(sid)
        self.addCleanup(ne.drop_session, sid)
        ne._ensure(sid, "netapp-lun-iscsi")
        ok, message = ne.validate_netapp_lab(sid, "netapp-lun-iscsi")
        self.assertFalse(ok)
        self.assertIn("/vol/vol_db_data/lun0", message)
        self.assertNotIn("still has unresolved issues", message)

    def test_netapp_boolean_target_does_not_leak_true(self):
        sid = "netapp-bool-session"
        ne.drop_session(sid)
        self.addCleanup(ne.drop_session, sid)
        ne._ensure(sid, "netapp-volume-create")
        ok, message = ne.validate_netapp_lab(sid, "netapp-volume-create")
        self.assertFalse(ok)
        self.assertNotIn("True", message)
        self.assertIn("volume", message)

    def test_dellemc_names_the_specific_objective(self):
        sid = "dellemc-msg-session"
        de.drop_session(sid)
        self.addCleanup(de.drop_session, sid)
        de._ensure(sid, "powermax-masking-broken")
        ok, message = de.validate_dellemc_lab(sid, "powermax-masking-broken")
        self.assertFalse(ok)
        self.assertIn("SG_db_prod", message)
        self.assertNotIn("still has unresolved issues", message)

    def test_dellemc_boolean_target_does_not_leak_true(self):
        sid = "dellemc-bool-session"
        de.drop_session(sid)
        self.addCleanup(de.drop_session, sid)
        de._ensure(sid, "dellemc-initiator-wrong-host")
        ok, message = de.validate_dellemc_lab(sid, "dellemc-initiator-wrong-host")
        self.assertFalse(ok)
        self.assertNotIn("True", message)
        self.assertIn("db01", message)

    def test_soc_lists_every_outstanding_objective(self):
        sid = "soc-msg-session"
        se.drop_session(sid)
        self.addCleanup(se.drop_session, sid)
        # The red-vs-blue preset seeds quarantine AND block-IP at once, so a
        # next(iter(...)) formatter would hide half the remaining work.
        se._ensure(sid, "soc-red-vs-blue")
        state = se._load(sid)["state"]
        self.assertEqual(len(state["broken"]), 2)
        ok, message = se.validate_soc_lab(sid, "soc-red-vs-blue")
        self.assertFalse(ok)
        self.assertIn("ws-finance-07", message)
        self.assertIn("198.51.100.23", message)
        self.assertNotIn("still has unresolved issues", message)

    def test_unknown_broken_key_still_fails_closed(self):
        sid = "netapp-unknown-key-session"
        ne.drop_session(sid)
        self.addCleanup(ne.drop_session, sid)
        entry = ne._ensure(sid, "")
        entry["state"]["broken"] = {"some_future_key": "widget"}
        ne._save(sid, entry)
        ok, message = ne.validate_netapp_lab(sid, "")
        self.assertFalse(ok)
        self.assertIn("some_future_key", message)
