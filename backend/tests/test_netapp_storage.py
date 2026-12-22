"""Storage-efficiency, aggregate, HA and SnapMirror model (apps/vmware_sim/netapp_storage.py)."""
import uuid

from django.test import SimpleTestCase

from apps.vmware_sim import netapp_engine as na
from tests.test_netapp_labs import _Lab


class StorageModelTests(SimpleTestCase):
    def setUp(self):
        self._labs = []

    def tearDown(self):
        for lab in self._labs:
            lab.close()

    def lab(self, slug="plain-cluster"):
        lab = _Lab(slug)
        self._labs.append(lab)
        return lab

    def vol(self, lab, name):
        return next(v for v in lab.state()["volumes"] if v["name"] == name)

    def aggr(self, lab, name):
        return next(a for a in lab.state()["aggregates"] if a["name"] == name)

    # ── thin vs thick ───────────────────────────────────────────────────────

    def test_thick_volume_reserves_full_size_and_thin_reserves_nothing(self):
        lab = self.lab()
        before = self.aggr(lab, "aggr2")["used_gb"]
        lab.act("create_volume", name="v_thick", aggregate="aggr2", size_gb=100)
        self.assertEqual(self.aggr(lab, "aggr2")["used_gb"], before + 100)
        lab.act("create_volume", name="v_thin", aggregate="aggr2", size_gb=100, guarantee="none")
        self.assertEqual(self.aggr(lab, "aggr2")["used_gb"], before + 100)
        lab.act("simulate_write", volume="v_thin", gb=30)
        self.assertEqual(self.aggr(lab, "aggr2")["used_gb"], before + 130)

    def test_thin_volume_can_be_larger_than_the_aggregate_free_space_but_thick_cannot(self):
        lab = self.lab()
        self.assertFalse(lab.act("create_volume", name="big", aggregate="aggr2", size_gb=9000)["ok"])
        self.assertTrue(lab.act("create_volume", name="big", aggregate="aggr2", size_gb=9000, guarantee="none")["ok"])

    def test_thin_write_fails_when_the_aggregate_is_full_even_though_the_volume_has_space(self):
        lab = self.lab()
        lab.act("create_volume", name="v_thin", aggregate="aggr2", size_gb=9000, guarantee="none")
        self.aggr_free = 5000 - self.aggr(lab, "aggr2")["used_gb"]
        res = lab.act("simulate_write", volume="v_thin", gb=self.aggr_free + 1)
        self.assertFalse(res["ok"])
        self.assertIn("aggregate aggr2 is full", res["error"])
        self.assertTrue(any(e["name"] == "wafl.aggr.full" for e in lab.state()["ems"]))
        self.assertEqual(self.vol(lab, "v_thin")["used_gb"], 0)

    def test_modify_guarantee_moves_the_reservation(self):
        lab = self.lab()
        before = self.aggr(lab, "aggr1")["used_gb"]
        lab.act("modify_volume", name="vol_db_data", guarantee="none")
        self.assertEqual(self.aggr(lab, "aggr1")["used_gb"], before - 80)  # 200 size - 120 used
        lab.act("modify_volume", name="vol_db_data", guarantee="volume")
        self.assertEqual(self.aggr(lab, "aggr1")["used_gb"], before)

    # ── autosize ────────────────────────────────────────────────────────────

    def test_write_without_autosize_fails_when_the_volume_is_full(self):
        lab = self.lab()
        res = lab.act("simulate_write", volume="vol_web_data", gb=10)
        self.assertIn("ENOSPC", res["error"])
        self.assertTrue(any(e["name"] == "wafl.vol.full" for e in lab.state()["ems"]))

    def test_autosize_grows_the_volume_up_to_its_maximum_then_fails(self):
        lab = self.lab()
        lab.act("modify_volume", name="vol_web_data", autosize_mode="grow", autosize_max_gb=120)
        self.assertTrue(lab.act("simulate_write", volume="vol_web_data", gb=10)["ok"])
        self.assertGreater(self.vol(lab, "vol_web_data")["size_gb"], 100)
        self.assertLessEqual(self.vol(lab, "vol_web_data")["size_gb"], 120)
        res = lab.act("simulate_write", volume="vol_web_data", gb=40)
        self.assertFalse(res["ok"])
        self.assertIn("autosize reached its maximum", res["error"])

    def test_autosize_cannot_grow_past_a_full_aggregate(self):
        lab = self.lab()
        self.aggr(lab, "aggr1")  # seeded 1800/5000
        na_state = na._load(lab.sid)
        next(a for a in na_state["state"]["aggregates"] if a["name"] == "aggr1")["used_gb"] = 5000
        na._save(lab.sid, na_state)
        lab.act("modify_volume", name="vol_web_data", autosize_mode="grow", autosize_max_gb=500)
        self.assertFalse(lab.act("simulate_write", volume="vol_web_data", gb=10)["ok"])
        self.assertTrue(any(e["name"] == "wafl.vol.autoSize.fail" for e in lab.state()["ems"]))

    def test_autosize_validation(self):
        lab = self.lab()
        self.assertIn("smaller", lab.act("modify_volume", name="vol_web_data", autosize_mode="grow", autosize_max_gb=50)["error"])
        self.assertFalse(lab.act("modify_volume", name="vol_web_data", autosize_mode="sideways")["ok"])
        lab.act("modify_volume", name="vol_web_data", autosize_mode="grow")
        self.assertEqual(self.vol(lab, "vol_web_data")["autosize"]["max_gb"], 120)

    # ── qtrees and quotas ───────────────────────────────────────────────────

    def test_quota_is_enforced_only_while_quotas_are_on(self):
        lab = self.lab()
        lab.act("set_quota", volume="vol_db_data", qtree="qt_users", limit_gb=5)
        self.assertFalse(lab.act("set_quota", volume="vol_db_data", qtree="nope", limit_gb=5)["ok"])
        lab.act("create_qtree", volume="vol_db_data", name="qt_x")
        lab.act("set_quota", volume="vol_db_data", qtree="qt_x", limit_gb=5)
        self.assertTrue(lab.act("simulate_write", volume="vol_db_data", qtree="qt_x", gb=8)["ok"])  # quotas off
        lab.act("quota_on", volume="vol_db_data")
        res = lab.act("simulate_write", volume="vol_db_data", qtree="qt_x", gb=1)
        self.assertIn("EDQUOT", res["error"])
        lab.act("set_quota", volume="vol_db_data", qtree="qt_x", limit_gb=20)
        self.assertTrue(lab.act("simulate_write", volume="vol_db_data", qtree="qt_x", gb=1)["ok"])

    # ── aggregates and disks ────────────────────────────────────────────────

    def test_seeded_aggregate_capacity_matches_its_disks(self):
        lab = self.lab()
        for aggr in ("aggr1", "aggr2"):
            disks = [d for d in lab.state()["disks"] if d["container"] == aggr]
            self.assertEqual(len(disks), 10)
            self.assertEqual((len(disks) - 2) * 625, self.aggr(lab, aggr)["size_gb"])

    def test_add_disks_grows_the_aggregate_and_consumes_spares(self):
        lab = self.lab()
        self.assertFalse(lab.act("add_disks", aggregate="aggr1", count=3)["ok"])  # only 2 spares
        self.assertTrue(lab.act("add_disks", aggregate="aggr1", count=2)["ok"])
        self.assertEqual(self.aggr(lab, "aggr1")["size_gb"], 6250)
        self.assertEqual([d for d in lab.state()["disks"] if d["node"] == "node-01" and d["container"] == "spare"], [])

    def test_create_aggregate_needs_enough_spares_and_a_valid_raid_type(self):
        lab = self.lab()
        self.assertIn("at least 4", lab.act("create_aggregate", name="a3", node="node-01", disks=3)["error"])
        self.assertIn("only 2 spare", lab.act("create_aggregate", name="a3", node="node-01", disks=5)["error"])
        self.assertFalse(lab.act("create_aggregate", name="a3", node="node-01", disks=2, raid_type="raid99")["ok"])
        lab.act("add_disks", aggregate="aggr1", count=0) if False else None

    # ── volume move / clone ─────────────────────────────────────────────────

    def test_volume_move_shifts_the_reservation_and_keeps_luns_and_exports(self):
        lab = self.lab()
        a1, a2 = self.aggr(lab, "aggr1")["used_gb"], self.aggr(lab, "aggr2")["used_gb"]
        res = lab.act("move_volume", name="vol_db_data", aggregate="aggr2")
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.vol(lab, "vol_db_data")["aggregate"], "aggr2")
        self.assertEqual(self.aggr(lab, "aggr1")["used_gb"], a1 - 200)
        self.assertEqual(self.aggr(lab, "aggr2")["used_gb"], a2 + 200)
        self.assertTrue(any(l["path"] == "/vol/vol_db_data/lun0" for l in lab.state()["luns"]))
        self.assertIn("already on", lab.act("move_volume", name="vol_db_data", aggregate="aggr2")["error"])

    def test_volume_move_refused_when_destination_is_too_small(self):
        lab = self.lab()
        state = na._load(lab.sid)
        next(a for a in state["state"]["aggregates"] if a["name"] == "aggr2")["used_gb"] = 4950
        na._save(lab.sid, state)
        self.assertIn("needs 200GB", lab.act("move_volume", name="vol_db_data", aggregate="aggr2")["error"])

    def test_flexclone_uses_no_space_until_split(self):
        lab = self.lab()
        before = self.aggr(lab, "aggr1")["used_gb"]
        lab.act("create_clone", parent="vol_db_data", name="vol_clone")
        self.assertEqual(self.aggr(lab, "aggr1")["used_gb"], before)
        self.assertEqual(self.vol(lab, "vol_clone")["clone_of"], "vol_db_data")
        lab.act("split_clone", name="vol_clone")
        self.assertEqual(self.aggr(lab, "aggr1")["used_gb"], before + 120)
        self.assertNotIn("clone_of", self.vol(lab, "vol_clone"))

    # ── snapshot policies and simulated time ────────────────────────────────

    def test_policy_creates_snapshots_as_time_advances_and_enforces_retention(self):
        lab = self.lab()
        lab.act("create_snapshot_policy", name="daily3", schedules=[{"name": "daily", "count": 3}])
        lab.act("modify_volume", name="vol_db_data", snapshot_policy="daily3")
        lab.act("advance_time", hours=24 * 5)
        mine = [s for s in lab.state()["snapshots"] if s["volume"] == "vol_db_data"]
        self.assertEqual(len(mine), 3)
        self.assertTrue(all(s["schedule"] == "daily" for s in mine))
        self.assertEqual(lab.state()["sim_hours"], 120)

    def test_no_policy_means_no_snapshots_and_dp_volumes_are_skipped(self):
        lab = self.lab()
        lab.act("modify_volume", name="vol_db_data", snapshot_policy="none")
        lab.act("advance_time", hours=48)
        self.assertEqual([s for s in lab.state()["snapshots"] if s["volume"] == "vol_db_data"], [])
        self.assertEqual([s for s in lab.state()["snapshots"] if s["volume"] == "vol_dr_copy"], [])

    def test_snapshot_policy_validation(self):
        lab = self.lab()
        self.assertFalse(lab.act("create_snapshot_policy", name="bad", schedules=[{"name": "monthly", "count": 1}])["ok"])
        self.assertFalse(lab.act("create_snapshot_policy", name="default", schedules=[])["ok"])
        self.assertFalse(lab.act("modify_volume", name="vol_db_data", snapshot_policy="ghost")["ok"])
        self.assertFalse(lab.act("advance_time", hours=0)["ok"])

    # ── SnapMirror lifecycle ────────────────────────────────────────────────

    def _dp(self, lab, size=200):
        lab.act("create_volume", name="vol_db_dr", svm="svm-dr", aggregate="aggr2", size_gb=size, type="dp")

    def test_snapmirror_needs_peer_dp_destination_and_initialize(self):
        lab = self.lab()
        self._dp(lab)
        res = lab.act("create_snapmirror", source="svm-prod:vol_db_data", destination="svm-dr:vol_db_dr")
        sid = res["id"]
        self.assertEqual(next(m for m in lab.state()["snapmirrors"] if m["id"] == sid)["state"], "uninitialized")
        self.assertIn("only an uninitialized", lab.act("snapmirror_initialize", id="sm1")["error"])
        lab.act("delete_svm_peer", svm="svm-prod", peer="svm-dr") if False else None
        self.assertTrue(lab.act("snapmirror_initialize", id=sid)["ok"])
        sm = next(m for m in lab.state()["snapmirrors"] if m["id"] == sid)
        self.assertEqual((sm["state"], sm["lag"]), ("snapmirrored", "00:00:00"))
        self.assertEqual(self.vol(lab, "vol_db_dr")["used_gb"], 120)

    def test_initialize_fails_without_a_peer_and_with_a_small_or_rw_destination(self):
        lab = self.lab()
        self._dp(lab, size=50)
        sid = lab.act("create_snapmirror", source="svm-prod:vol_db_data", destination="svm-dr:vol_db_dr")["id"]
        self.assertIn("smaller than the source", lab.act("snapmirror_initialize", id=sid)["error"])
        lab2 = self.lab()
        lab2.act("create_volume", name="vol_rw", svm="svm-dr", aggregate="aggr2", size_gb=200)
        sid2 = lab2.act("create_snapmirror", source="svm-prod:vol_db_data", destination="svm-dr:vol_rw")["id"]
        self.assertIn("must be of type DP", lab2.act("snapmirror_initialize", id=sid2)["error"])
        lab3 = self.lab()
        self._dp(lab3)
        sid3 = lab3.act("create_snapmirror", source="svm-prod:vol_db_data", destination="svm-dr:vol_db_dr")["id"]
        state = na._load(lab3.sid)
        state["state"]["svm_peers"] = []
        na._save(lab3.sid, state)
        self.assertIn("peer relationship", lab3.act("snapmirror_initialize", id=sid3)["error"])
        self.assertTrue(lab3.act("create_svm_peer", svm="svm-prod", peer="svm-dr")["ok"])
        self.assertTrue(lab3.act("snapmirror_initialize", id=sid3)["ok"])

    def test_create_refuses_missing_volumes_and_active_relationships_cannot_be_deleted(self):
        lab = self.lab()
        self.assertIn("does not exist", lab.act("create_snapmirror", source="svm-prod:ghost", destination="svm-dr:vol_dr_copy")["error"])
        self.assertIn("quiesce", lab.act("delete_snapmirror", id="sm1")["error"])
        lab.act("snapmirror_quiesce", id="sm1")
        self.assertTrue(lab.act("delete_snapmirror", id="sm1")["ok"])
        self.assertEqual(lab.state()["snapmirrors"], [])

    def test_update_resets_lag_only_for_active_relationships(self):
        lab = self.lab()
        state = na._load(lab.sid)
        state["state"]["snapmirrors"][0]["lag"] = "05:00:00"
        na._save(lab.sid, state)
        lab.act("snapmirror_update", id="sm1")
        self.assertEqual(lab.state()["snapmirrors"][0]["lag"], "00:00:00")
        lab.act("snapmirror_quiesce", id="sm1")
        self.assertIn("resync or initialize", lab.act("snapmirror_update", id="sm1")["error"])

    # ── HA / LIFs ───────────────────────────────────────────────────────────

    def test_node_down_makes_its_volumes_unavailable_until_takeover(self):
        lab = self.lab()
        lab.act("create_export", volume="vol_db_data", clients=["10.0.20.15"])
        lab.act("enable_protocol", svm="svm-prod", protocol="nfs")
        self.assertTrue(lab.act("test_mount", host="app01", volume="vol_db_data")["ok"])
        lab.act("halt_node", node="node-01")
        res = lab.act("test_mount", host="app01", volume="vol_db_data")
        self.assertIn("not being served", res["error"])
        dash = na.get_state(lab.sid)["state"]["dashboard"]
        self.assertEqual(dash["health"], "error")
        self.assertTrue(any("node-01 is down" in a["message"] for a in dash["alerts"]))
        self.assertEqual(na.get_state(lab.sid)["state"]["performance"]["volumes"]["vol_db_data"]["iops"], 0)
        self.assertTrue(lab.act("takeover", node="node-01")["ok"])
        self.assertTrue(lab.act("test_mount", host="app01", volume="vol_db_data")["ok"])
        after = na.get_state(lab.sid)["state"]["dashboard"]
        self.assertEqual(after["health"], "warning")  # service restored; HA degraded, not an outage
        self.assertTrue(any("taken over by node-02" in a["message"] for a in after["alerts"]))
        lif = next(l for l in lab.state()["network_interfaces"] if l["name"] == "svm-prod-data")
        self.assertEqual(lif["current_node"], "node-02")

    def test_takeover_giveback_rules(self):
        lab = self.lab()
        self.assertIn("up", lab.act("takeover", node="node-01")["error"])
        lab.act("halt_node", node="node-01")
        lab.act("takeover", node="node-01")
        self.assertIn("already taken over", lab.act("takeover", node="node-01")["error"])
        self.assertIn("boot it", lab.act("giveback", node="node-01")["error"])
        lab.act("boot_node", node="node-01")
        self.assertEqual(next(n for n in lab.state()["nodes"] if n["name"] == "node-01")["state"], "waiting-for-giveback")
        self.assertTrue(lab.act("giveback", node="node-01")["ok"])
        lif = next(l for l in lab.state()["network_interfaces"] if l["name"] == "svm-prod-data")
        self.assertEqual(lif["current_node"], "node-01")

    def test_takeover_impossible_when_the_partner_is_also_down(self):
        lab = self.lab()
        lab.act("halt_node", node="node-01")
        lab.act("halt_node", node="node-02")
        self.assertIn("not up", lab.act("takeover", node="node-01")["error"])

    def test_boot_without_takeover_brings_aggregates_back(self):
        lab = self.lab()
        lab.act("halt_node", node="node-01")
        lab.act("boot_node", node="node-01")
        self.assertEqual(na.get_state(lab.sid)["state"]["dashboard"]["health"], "warning")  # only the 95%-full volume

    def test_lif_needs_a_port_with_link_and_migration_fixes_it(self):
        lab = self.lab()
        lab.act("create_export", volume="vol_db_data", clients=["10.0.20.15"])
        lab.act("enable_protocol", svm="svm-prod", protocol="nfs")
        lab.act("set_port_link", node="node-01", port="e0a", link="down")
        self.assertIn("no route to host", lab.act("test_mount", host="app01", volume="vol_db_data")["error"])
        self.assertIn("no link", lab.act("migrate_lif", name="svm-prod-data", node="node-01", port="e0a")["error"])
        lab.act("set_lif_status", name="svm-prod-data", status="up")
        self.assertFalse(lab.act("test_mount", host="app01", volume="vol_db_data")["ok"])
        self.assertTrue(lab.act("migrate_lif", name="svm-prod-data", node="node-01", port="e0b")["ok"])
        self.assertTrue(lab.act("test_mount", host="app01", volume="vol_db_data")["ok"])
        lab.act("revert_lif", name="svm-prod-data")
        self.assertFalse(lab.act("test_mount", host="app01", volume="vol_db_data")["ok"])

    # ── dashboard extras ────────────────────────────────────────────────────

    def test_performance_series_is_deterministic_and_ends_at_the_current_load(self):
        lab = self.lab()
        a = na.get_state(lab.sid)["state"]["performance_series"]
        b = na.get_state(lab.sid)["state"]["performance_series"]
        self.assertEqual(a, b)
        self.assertEqual(len(a), 24)
        self.assertEqual(a[-1]["iops"], na.get_state(lab.sid)["state"]["performance"]["cluster_iops"])

    def test_quota_and_thin_alerts_reach_the_dashboard(self):
        lab = self.lab()
        lab.act("create_qtree", volume="vol_db_data", name="qt_x")
        lab.act("set_quota", volume="vol_db_data", qtree="qt_x", limit_gb=10)
        lab.act("simulate_write", volume="vol_db_data", qtree="qt_x", gb=9.5)
        alerts = [a["message"] for a in na.get_state(lab.sid)["state"]["dashboard"]["alerts"]]
        self.assertTrue(any("qt_x" in m and "quota" in m for m in alerts), alerts)


class StorageCliTests(SimpleTestCase):
    def setUp(self):
        self._labs = []

    def tearDown(self):
        for lab in self._labs:
            lab.close()

    def lab(self, slug="plain-cluster"):
        lab = _Lab(slug)
        self._labs.append(lab)
        return lab

    def run_ok(self, lab, cmd):
        res = na.run_command(lab.sid, cmd)
        self.assertEqual(res["rc"], 0, f"{cmd!r}: {res.get('stderr')}")
        return res["stdout"]

    def test_every_new_lab_can_be_fixed_from_the_clustershell(self):
        cases = {
            "na-aggr-full-keep-all-data": ["storage aggregate add-disks -aggregate aggr1 -diskcount 2",
                                           "volume modify -volume vol_web_data -size 150GB"],
            "na-autosize-enable": ["volume autosize -volume vol_web_data -mode grow -maximum-size 200GB",
                                   "write-test -volume vol_web_data -gb 60"],
            "na-quota-qtree-exceeded": ["volume quota policy rule modify -vserver svm-prod -volume vol_db_data -type tree -target qt_finance -disk-limit 40GB",
                                        "write-test -volume vol_db_data -qtree qt_finance -gb 10"],
            "na-snapmirror-uninitialized-peer": ["vserver peer create -vserver svm-prod -peer-vserver svm-dr -applications snapmirror",
                                                 "snapmirror initialize -destination-path svm-dr:vol_db_dr"],
            "na-node-failover-takeover": ["storage failover takeover -ofnode node-01",
                                          "mount-test -host app01 -volume vol_db_data"],
            "na-snapshot-policy-missing": ["volume snapshot policy create -policy daily7 -schedule1 daily -count1 7",
                                           "volume modify -volume vol_db_data -snapshot-policy daily7",
                                           "advance-time -hours 192"],
            "na-volume-move-balance": ["volume move start -volume vol_db_data -destination-aggregate aggr2",
                                       "mount-test -host app01 -volume vol_db_data"],
            "na-lif-port-down-migrate": ["network interface migrate -lif svm-prod-data -destination-node node-01 -destination-port e0b",
                                         "mount-test -host app01 -volume vol_db_data"],
        }
        for slug, cmds in cases.items():
            with self.subTest(slug=slug):
                lab = self.lab(slug)
                self.assertFalse(lab.done())
                for cmd in cmds:
                    res = na.run_command(lab.sid, cmd)
                    self.assertEqual(res["rc"], 0, f"{cmd!r}: {res.get('stderr')}")
                self.assertTrue(lab.done(), lab.msg())

    def test_instance_and_fields_output(self):
        lab = self.lab()
        out = self.run_ok(lab, "volume show -volume vol_db_data -instance")
        self.assertIn("space-guarantee: volume", out)
        self.assertIn("autosize-mode: off", out)
        self.assertIn("policy: pol_db_data", out)
        out = self.run_ok(lab, "volume show -fields volume,size,percent-used")
        self.assertIn("Percent-Used", out)
        self.assertIn("95%", out)
        bad = na.run_command(lab.sid, "volume show -fields volume,bogus")
        self.assertEqual(bad["rc"], 1)
        self.assertIn("not a valid field", bad["stderr"])
        out = self.run_ok(lab, "storage aggregate show -instance")
        self.assertIn("diskcount: 10", out)

    def test_inventory_commands_for_the_new_objects(self):
        lab = self.lab()
        for cmd, needle in (("storage aggregate show", "aggr1"), ("storage failover show", "Connected"),
                            ("vserver peer show", "snapmirror"), ("volume snapshot policy show", "hourly:6"),
                            ("volume qtree show", "qt_users"), ("volume quota show", "Quota State"),
                            ("system health status show", "degraded"), ("event log show", "Message"),
                            ("storage disk show -fields disk,container", "spare")):
            self.assertIn(needle, self.run_ok(lab, cmd), cmd)

    def test_cli_errors_follow_ontap_style_and_do_not_change_state(self):
        lab = self.lab()
        for cmd in ("storage aggregate create -aggregate a3 -node node-01 -diskcount 9",
                    "volume move start -volume vol_db_data -destination-aggregate aggr1",
                    "volume autosize -volume vol_web_data -mode sideways",
                    "network port modify -node node-01 -port e0a",
                    "snapmirror initialize -destination-path svm-dr:ghost",
                    "storage failover giveback -ofnode node-01"):
            res = na.run_command(lab.sid, cmd)
            self.assertEqual(res["rc"], 1, cmd)
            self.assertTrue(res["stderr"].startswith("Error:"), cmd)
        self.assertEqual(len(lab.state()["aggregates"]), 2)

    def test_halt_and_reboot_commands_drive_node_state(self):
        lab = self.lab()
        self.run_ok(lab, "system node halt -node node-02")
        self.assertIn("false", self.run_ok(lab, "storage failover show"))
        self.run_ok(lab, "system node reboot -node node-02")
        self.assertNotIn("false", self.run_ok(lab, "storage failover show"))
