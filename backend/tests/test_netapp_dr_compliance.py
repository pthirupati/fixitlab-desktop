"""Remote cluster / peering / cross-cluster SnapMirror (netapp_dr.py) and SnapLock, AutoSupport, snapshot
autodelete, commitment and shrink (netapp_compliance.py)."""
from django.test import SimpleTestCase

from apps.vmware_sim import netapp_engine as na
from apps.vmware_sim.netapp_dr import REMOTE_IC_ADDRESS, REMOTE_PASSPHRASE
from tests.test_netapp_labs import _Lab


class Base(SimpleTestCase):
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

    def edit(self, lab, fn):
        entry = na._load(lab.sid)
        fn(entry["state"])
        na._save(lab.sid, entry)

    def dash(self, lab):
        return na.get_state(lab.sid)["state"]["dashboard"]

    def peered(self, lab):
        lab.act("create_intercluster_lif", node="node-01", port="e0c", address="10.0.10.61", name="ic1")
        lab.act("create_intercluster_lif", node="node-02", port="e0c", address="10.0.10.62", name="ic2")
        res = lab.act("create_cluster_peer", remote="fixitlab-dr", passphrase=REMOTE_PASSPHRASE, addresses=[REMOTE_IC_ADDRESS])
        self.assertTrue(res["ok"], res)
        res = lab.act("create_svm_peer", svm="svm-prod", peer="svm-remote", peer_cluster="fixitlab-dr")
        self.assertTrue(res["ok"], res)

    def relationship(self, lab):
        self.peered(lab)
        res = lab.act("create_remote_snapmirror", source="svm-prod:vol_db_data", destination="svm-remote:vol_remote_dp")
        self.assertTrue(res["ok"], res)
        return res["id"]


class ClusterPeeringTests(Base):
    def test_intercluster_lif_validation(self):
        lab = self.lab()
        self.assertIn("does not exist", lab.act("create_intercluster_lif", node="node-01", port="e9z", address="10.0.10.61")["error"])
        self.assertIn("Invalid IP", lab.act("create_intercluster_lif", node="node-01", port="e0c", address="not-an-ip")["error"])
        self.assertTrue(lab.act("create_intercluster_lif", node="node-01", port="e0c", address="10.0.10.61", name="ic1")["ok"])
        self.assertIn("already has an intercluster LIF", lab.act("create_intercluster_lif", node="node-01", port="e0b", address="10.0.10.65", name="icx")["error"])

    def test_peering_fails_in_a_realistic_order_of_causes(self):
        lab = self.lab()
        args = dict(remote="fixitlab-dr", passphrase=REMOTE_PASSPHRASE, addresses=[REMOTE_IC_ADDRESS])
        self.assertIn("no intercluster LIF", lab.act("create_cluster_peer", **args)["error"])
        lab.act("create_intercluster_lif", node="node-01", port="e0c", address="10.0.10.61", name="ic1")
        self.assertIn("Node node-02 has no intercluster LIF", lab.act("create_cluster_peer", **args)["error"])
        lab.act("create_intercluster_lif", node="node-02", port="e0c", address="10.0.10.62", name="ic2")
        self.assertIn("do not reach", lab.act("create_cluster_peer", **{**args, "addresses": ["10.9.0.99"]})["error"])
        self.assertIn("Authentication failed", lab.act("create_cluster_peer", **{**args, "passphrase": "wrong"})["error"])
        self.assertIn("not reachable", lab.act("create_cluster_peer", **{**args, "remote": "other-cluster"})["error"])
        self.assertTrue(lab.act("create_cluster_peer", **args)["ok"])
        self.assertIn("already exists", lab.act("create_cluster_peer", **args)["error"])

    def test_a_down_node_does_not_need_an_intercluster_lif(self):
        lab = self.lab()
        lab.act("create_intercluster_lif", node="node-01", port="e0c", address="10.0.10.61", name="ic1")
        lab.act("halt_node", node="node-02")
        self.assertTrue(lab.act("create_cluster_peer", remote="fixitlab-dr", passphrase=REMOTE_PASSPHRASE, addresses=REMOTE_IC_ADDRESS)["ok"])

    def test_cross_cluster_svm_peer_needs_an_available_cluster_peer_and_a_remote_svm(self):
        lab = self.lab()
        self.assertIn("peer the clusters first", lab.act("create_svm_peer", svm="svm-prod", peer="svm-remote", peer_cluster="fixitlab-dr")["error"])
        self.peered(lab)
        self.assertEqual(lab.state()["svm_peers"][-1]["peer_cluster"], "fixitlab-dr")
        lab2 = self.lab()
        lab2.act("create_intercluster_lif", node="node-01", port="e0c", address="10.0.10.61", name="ic1")
        lab2.act("create_intercluster_lif", node="node-02", port="e0c", address="10.0.10.62", name="ic2")
        lab2.act("create_cluster_peer", remote="fixitlab-dr", passphrase=REMOTE_PASSPHRASE, addresses=[REMOTE_IC_ADDRESS])
        self.assertIn("must exist on the remote", lab2.act("create_svm_peer", svm="svm-prod", peer="ghost", peer_cluster="fixitlab-dr")["error"])

    def test_remote_relationship_needs_everything_in_place(self):
        lab = self.lab()
        args = dict(source="svm-prod:vol_db_data", destination="svm-remote:vol_remote_dp")
        self.assertIn("no cluster peer", lab.act("create_remote_snapmirror", **args)["error"])
        lab.act("create_intercluster_lif", node="node-01", port="e0c", address="10.0.10.61", name="ic1")
        lab.act("create_intercluster_lif", node="node-02", port="e0c", address="10.0.10.62", name="ic2")
        lab.act("create_cluster_peer", remote="fixitlab-dr", passphrase=REMOTE_PASSPHRASE, addresses=[REMOTE_IC_ADDRESS])
        self.assertIn("not peered across clusters", lab.act("create_remote_snapmirror", **args)["error"])
        lab.act("create_svm_peer", svm="svm-prod", peer="svm-remote", peer_cluster="fixitlab-dr")
        self.assertIn("does not exist on fixitlab-dr", lab.act("create_remote_snapmirror", source=args["source"], destination="svm-remote:ghost")["error"])
        self.assertTrue(lab.act("create_remote_snapmirror", **args)["ok"])
        self.assertIn("already exists", lab.act("create_remote_snapmirror", **args)["error"])

    def test_delete_guards_protect_dependents(self):
        lab = self.lab()
        self.relationship(lab)
        self.assertIn("depend on this cluster peer", lab.act("delete_cluster_peer", remote="fixitlab-dr")["error"])
        self.assertIn("in use", lab.act("delete_intercluster_lif", name="ic1")["error"])


class CrossClusterReplicationTests(Base):
    def test_initialize_copies_the_baseline_to_the_remote_volume(self):
        lab = self.lab()
        sid = self.relationship(lab)
        self.assertTrue(lab.act("snapmirror_initialize", id=sid)["ok"])
        sm = next(m for m in lab.state()["snapmirrors"] if m["id"] == sid)
        self.assertEqual(sm["state"], "snapmirrored")
        self.assertEqual(lab.state()["remote"]["volumes"][0]["used_gb"], 120)

    def test_an_unreachable_remote_blocks_transfers_and_lag_grows(self):
        lab = self.lab()
        sid = self.relationship(lab)
        lab.act("snapmirror_initialize", id=sid)
        lab.act("remote_set_reachable", reachable=False)
        self.assertIn("unreachable", lab.act("snapmirror_update", id=sid)["error"])
        lab.act("advance_time", hours=26)
        sm = next(m for m in na.get_state(lab.sid)["state"]["snapmirrors"] if m["id"] == sid)
        self.assertEqual(sm["lag"], "26:00:00")
        alerts = [a["message"] for a in self.dash(lab)["alerts"]]
        self.assertTrue(any("unavailable" in m for m in alerts) and any("lag" in m for m in alerts), alerts)
        lab.act("remote_set_reachable", reachable=True)
        lab.act("advance_time", hours=2)
        self.assertEqual(next(m for m in na.get_state(lab.sid)["state"]["snapmirrors"] if m["id"] == sid)["lag"], "00:00:00")

    def test_a_small_remote_volume_is_refused(self):
        lab = self.lab()
        sid = self.relationship(lab)
        self.edit(lab, lambda st: st["remote"]["volumes"][0].update(size_gb=50))
        self.assertIn("smaller than the source", lab.act("snapmirror_initialize", id=sid)["error"])

    def test_dr_failover_needs_a_break_and_failed_attempts_are_recorded(self):
        lab = self.lab()
        sid = self.relationship(lab)
        lab.act("snapmirror_initialize", id=sid)
        res = lab.act("mount_remote", host="app-dr", volume="vol_remote_dp")
        self.assertIn("SnapMirror destination", res["error"])
        self.assertEqual(lab.state()["mount_tests"][0]["ok"], False)
        lab.act("break_mirror", id=sid)
        self.assertEqual(lab.state()["remote"]["volumes"][0]["type"], "rw")
        self.assertTrue(lab.act("mount_remote", host="app-dr", volume="vol_remote_dp")["ok"])
        self.assertEqual(lab.state()["mount_tests"][0]["cluster"], "remote")
        lab.act("resync_mirror", id=sid)
        self.assertEqual(lab.state()["remote"]["volumes"][0]["type"], "dp")

    def test_remote_mount_blockers(self):
        lab = self.lab()
        sid = self.relationship(lab)
        lab.act("snapmirror_initialize", id=sid)
        lab.act("break_mirror", id=sid)
        self.assertIn("Unknown client", lab.act("mount_remote", host="ghost", volume="vol_remote_dp")["error"])
        self.assertIn("does not exist", lab.act("mount_remote", host="app-dr", volume="nope")["error"])
        lab.act("remote_set_reachable", reachable=False)
        self.assertIn("unreachable", lab.act("mount_remote", host="app-dr", volume="vol_remote_dp")["error"])
        lab.act("remote_set_reachable", reachable=True)
        self.edit(lab, lambda st: st["remote"]["exports"][0].update(clients=["10.77.0.0/24"]))
        self.assertIn("access denied", lab.act("mount_remote", host="app-dr", volume="vol_remote_dp")["error"])


class SnapLockTests(Base):
    def make(self, lab, typ="enterprise", name="vol_worm"):
        res = lab.act("snaplock_create", name=name, type=typ, aggregate="aggr2", size_gb=50, min_days=1, max_days=3650, default_days=30)
        self.assertTrue(res["ok"], res)

    def test_creation_validation(self):
        lab = self.lab()
        self.assertFalse(lab.act("snaplock_create", name="x", type="immutable")["ok"])
        self.assertFalse(lab.act("snaplock_create", name="x", type="compliance", min_days=10, max_days=5, default_days=7)["ok"])
        self.assertFalse(lab.act("snaplock_create", name="vol_web_data", type="compliance")["ok"])

    def test_committed_files_cannot_be_deleted_until_retention_expires(self):
        lab = self.lab()
        self.make(lab)
        lab.act("snaplock_commit", volume="vol_worm", path="a.pdf", retention_days=2)
        self.assertIn("regular delete is refused", lab.act("snaplock_delete", volume="vol_worm", path="a.pdf")["error"])
        lab.act("advance_time", hours=47)
        self.assertFalse(lab.act("snaplock_delete", volume="vol_worm", path="a.pdf")["ok"])
        lab.act("advance_time", hours=1)
        self.assertTrue(lab.act("snaplock_delete", volume="vol_worm", path="a.pdf")["ok"])

    def test_compliance_mode_has_no_override(self):
        lab = self.lab()
        self.make(lab, "compliance", "vol_cmp")
        lab.act("snaplock_commit", volume="vol_cmp", path="a.pdf", retention_days=365)
        self.assertIn("does not exist on a SnapLock Compliance", lab.act("snaplock_modify", volume="vol_cmp", privileged_delete="enabled")["error"])
        self.assertIn("cannot be deleted or overridden", lab.act("snaplock_delete", volume="vol_cmp", path="a.pdf", privileged=True)["error"])

    def test_enterprise_privileged_delete_needs_the_capability_enabled_first(self):
        lab = self.lab()
        self.make(lab)
        lab.act("snaplock_commit", volume="vol_worm", path="oops.docx", retention_days=2555)
        self.assertIn("privileged delete is disabled", lab.act("snaplock_delete", volume="vol_worm", path="oops.docx", privileged=True)["error"])
        lab.act("snaplock_modify", volume="vol_worm", privileged_delete="enabled")
        self.assertTrue(any("Privileged delete is enabled" in a["message"] for a in self.dash(lab)["alerts"]))
        self.assertTrue(lab.act("snaplock_delete", volume="vol_worm", path="oops.docx", privileged=True)["ok"])

    def test_retention_must_fit_the_volume_range_and_files_are_unique(self):
        lab = self.lab()
        self.make(lab)
        self.assertIn("outside the volume's", lab.act("snaplock_commit", volume="vol_worm", path="a", retention_days=9000)["error"])
        lab.act("snaplock_commit", volume="vol_worm", path="a", retention_days=5)
        self.assertIn("already committed", lab.act("snaplock_commit", volume="vol_worm", path="a", retention_days=5)["error"])
        self.assertIn("not a SnapLock volume", lab.act("snaplock_commit", volume="vol_db_data", path="a")["error"])

    def test_a_volume_with_unexpired_worm_data_cannot_be_deleted(self):
        lab = self.lab()
        self.make(lab, "compliance", "vol_cmp")
        lab.act("snaplock_commit", volume="vol_cmp", path="a", retention_days=3)
        lab.act("offline_volume", name="vol_cmp")
        self.assertIn("unexpired retention", lab.act("delete_volume", name="vol_cmp")["error"])
        lab.act("advance_time", hours=72)
        self.assertTrue(lab.act("delete_volume", name="vol_cmp")["ok"])

    def test_enterprise_volume_delete_is_allowed_only_with_privileged_delete(self):
        lab = self.lab()
        self.make(lab)
        lab.act("snaplock_commit", volume="vol_worm", path="a", retention_days=3)
        lab.act("offline_volume", name="vol_worm")
        self.assertIn("enable privileged delete", lab.act("delete_volume", name="vol_worm")["error"])
        lab.act("snaplock_modify", volume="vol_worm", privileged_delete="enabled")
        self.assertTrue(lab.act("delete_volume", name="vol_worm")["ok"])


class AutoSupportTests(Base):
    def test_delivery_fails_for_each_missing_piece_in_order(self):
        lab = self.lab()
        self.assertIn("disabled", lab.act("autosupport_invoke")["error"])
        lab.act("autosupport_modify", enabled=True, transport="smtp")
        self.assertIn("no mail host", lab.act("autosupport_invoke")["error"])
        lab.act("autosupport_modify", mail_hosts=["mial.lab.local"])
        self.assertIn("cannot resolve mail host 'mial.lab.local'", lab.act("autosupport_invoke")["error"])
        lab.act("autosupport_modify", mail_hosts="mail.lab.local")
        self.assertIn("no recipients", lab.act("autosupport_invoke")["error"])
        lab.act("autosupport_modify", to="storage-team@lab.local")
        self.assertTrue(lab.act("autosupport_invoke")["ok"])
        history = lab.state()["asup_messages"]
        self.assertEqual([m["status"] for m in history], ["delivered", "failed", "failed", "failed", "failed"])

    def test_https_needs_no_mail_host(self):
        lab = self.lab()
        lab.act("autosupport_modify", enabled=True, transport="https")
        self.assertTrue(lab.act("autosupport_invoke", type="test")["ok"])
        self.assertFalse(lab.act("autosupport_modify", transport="carrier-pigeon")["ok"])

    def test_a_misconfigured_enabled_service_raises_an_alert(self):
        lab = self.lab()
        lab.act("autosupport_modify", enabled=True, transport="smtp", mail_hosts=["mial.lab.local"], to="a@b.c")
        self.assertTrue(any("AutoSupport cannot deliver" in a["message"] for a in self.dash(lab)["alerts"]))


class AutodeleteTests(Base):
    def full_volume(self, lab):
        def prep(st):
            v = next(x for x in st["volumes"] if x["name"] == "vol_web_data")
            v["used_gb"] = 90
            st["snapshots"] = [
                {"name": "snapmirror.base", "volume": "vol_web_data", "size_gb": 8, "created": "t3", "busy": True},
                {"name": "daily.3", "volume": "vol_web_data", "size_gb": 8, "created": "t2"},
                {"name": "daily.2", "volume": "vol_web_data", "size_gb": 8, "created": "t1"},
                {"name": "daily.1", "volume": "vol_web_data", "size_gb": 8, "created": "t0"},
            ]
        self.edit(lab, prep)

    def test_write_fails_without_autodelete(self):
        lab = self.lab()
        self.full_volume(lab)
        self.assertIn("ENOSPC", lab.act("simulate_write", volume="vol_web_data", gb=15)["error"])

    def test_autodelete_removes_the_oldest_snapshots_until_the_write_fits(self):
        lab = self.lab()
        self.full_volume(lab)
        lab.act("modify_autodelete", volume="vol_web_data", enabled=True)
        res = lab.act("simulate_write", volume="vol_web_data", gb=15)
        self.assertTrue(res["ok"], res)
        self.assertIn("autodelete removed 1 snapshot", res["message"])
        names = [s["name"] for s in lab.state()["snapshots"] if s["volume"] == "vol_web_data"]
        self.assertEqual(names, ["snapmirror.base", "daily.3", "daily.2"])
        self.assertEqual(self.vol(lab, "vol_web_data")["manual_snapshot_deletes"], 0)
        self.assertTrue(any(e["name"] == "wafl.snap.autoDelete" for e in lab.state()["ems"]))

    def test_try_protects_busy_snapshots_but_disrupt_does_not(self):
        lab = self.lab()
        self.full_volume(lab)
        lab.act("modify_autodelete", volume="vol_web_data", enabled=True, commitment="try")
        self.assertFalse(lab.act("simulate_write", volume="vol_web_data", gb=40)["ok"])
        self.assertIn("snapmirror.base", [s["name"] for s in lab.state()["snapshots"]])
        lab.act("modify_autodelete", volume="vol_web_data", commitment="disrupt")
        self.assertTrue(lab.act("simulate_write", volume="vol_web_data", gb=40)["ok"])
        self.assertNotIn("snapmirror.base", [s["name"] for s in lab.state()["snapshots"]])

    def test_manual_snapshot_deletes_are_counted_and_validation(self):
        lab = self.lab()
        self.full_volume(lab)
        lab.act("delete_snapshot", volume="vol_web_data", name="daily.1")
        self.assertEqual(self.vol(lab, "vol_web_data")["manual_snapshot_deletes"], 1)
        self.assertFalse(lab.act("modify_autodelete", volume="vol_web_data", commitment="never")["ok"])
        self.assertFalse(lab.act("modify_autodelete", volume="ghost", enabled=True)["ok"])


class ShrinkAndCommitmentTests(Base):
    def aggr(self, lab, name):
        return next(a for a in lab.state()["aggregates"] if a["name"] == name)

    def test_shrinking_a_thick_volume_returns_space_but_never_below_used(self):
        lab = self.lab()
        before = self.aggr(lab, "aggr1")["used_gb"]
        self.assertIn("holds 120", lab.act("resize_volume", name="vol_db_data", size_gb=100)["error"])
        self.assertTrue(lab.act("resize_volume", name="vol_db_data", size_gb=150)["ok"])
        self.assertEqual(self.aggr(lab, "aggr1")["used_gb"], before - 50)
        self.assertEqual(self.vol(lab, "vol_db_data")["manual_resizes"], 1)
        self.assertIn("equals", lab.act("resize_volume", name="vol_db_data", size_gb=150)["error"])

    def test_shrinking_a_thin_volume_changes_commitment_but_not_the_aggregate(self):
        lab = self.lab()
        lab.act("create_volume", name="tv", aggregate="aggr2", size_gb=4000, guarantee="none")
        before = self.aggr(lab, "aggr2")["used_gb"]
        lab.act("resize_volume", name="tv", size_gb=1000)
        self.assertEqual(self.aggr(lab, "aggr2")["used_gb"], before)

    def test_overcommitment_alerts_scale_with_the_ratio(self):
        lab = self.lab()
        for i in range(3):
            lab.act("create_volume", name=f"tv{i}", aggregate="aggr2", size_gb=2500, guarantee="none")
        alerts = [a for a in self.dash(lab)["alerts"] if "aggr2" in a["message"]]
        self.assertEqual([(a["severity"], "committed" in a["message"]) for a in alerts], [("warning", True)])  # 152%
        lab.act("create_volume", name="tv3", aggregate="aggr2", size_gb=2500, guarantee="none")
        alerts = [a for a in self.dash(lab)["alerts"] if "aggr2" in a["message"]]
        self.assertTrue(any(a["severity"] == "error" and "over-committed" in a["message"] for a in alerts), alerts)  # 202%
        self.assertEqual(self.dash(lab)["health"], "error")


class DrComplianceCliTests(Base):
    def ok(self, lab, cmd):
        res = na.run_command(lab.sid, cmd)
        self.assertEqual(res["rc"], 0, f"{cmd!r}: {res.get('stderr')}")
        return res["stdout"]

    def test_every_new_lab_can_be_fixed_from_the_clustershell(self):
        cases = {
            "na-cluster-peer-dr-build": [
                "network interface create -vserver node-01 -lif ic1 -role intercluster -home-node node-01 -home-port e0c -address 10.0.10.61",
                "network interface create -vserver node-02 -lif ic2 -role intercluster -home-node node-02 -home-port e0c -address 10.0.10.62",
                f"cluster peer create -peer-addrs {REMOTE_IC_ADDRESS} -passphrase {REMOTE_PASSPHRASE}",
                "vserver peer create -vserver svm-prod -peer-vserver svm-remote -applications snapmirror -peer-cluster fixitlab-dr",
                "snapmirror create -source-path svm-prod:vol_db_data -destination-path svm-remote:vol_remote_dp",
                "snapmirror initialize -destination-path svm-remote:vol_remote_dp"],
            "na-dr-failover-promote": ["snapmirror break -destination-path svm-remote:vol_remote_dp",
                                       "mount-test -cluster remote -host app-dr -volume vol_remote_dp"],
            "na-snaplock-wrong-retention": ["volume snaplock modify -volume vol_worm_ent -privileged-delete true",
                                            "volume file privileged-delete -volume vol_worm_ent -file contracts/oops-draft.docx",
                                            "volume snaplock modify -volume vol_worm_ent -privileged-delete false"],
            "na-autosupport-delivery-failing": ["system node autosupport modify -mail-hosts mail.lab.local -to storage-team@lab.local",
                                                "system node autosupport invoke -type test"],
            "na-snapshot-autodelete": ["volume snapshot autodelete modify -volume vol_web_data -enabled true -commitment try",
                                       "write-test -volume vol_web_data -gb 15"],
            "na-thin-overcommit-guard": ["volume size -volume tv_sales -new-size 1000GB", "volume size -volume tv_hr -new-size 1000GB",
                                         "volume size -volume tv_eng -new-size 1000GB"],
        }
        for slug, cmds in cases.items():
            with self.subTest(slug=slug):
                lab = self.lab(slug)
                self.assertFalse(lab.done())
                for cmd in cmds:
                    self.ok(lab, cmd)
                self.assertTrue(lab.done(), lab.msg())

    def test_inventory_commands(self):
        lab = self.lab("na-dr-failover-promote")
        for cmd, needle in (("cluster peer show", "fixitlab-dr"), ("network interface show -role intercluster", "10.0.10.61"),
                            ("vserver peer show", "snapmirror"), ("snapmirror show", "svm-remote:vol_remote_dp"),
                            ("storage aggregate show -fields aggregate,provisioned,commit-percent", "Commit-Percent")):
            self.assertIn(needle, self.ok(lab, cmd), cmd)
        lab = self.lab("na-snaplock-wrong-retention")
        self.assertIn("compliance", self.ok(lab, "volume snaplock show"))
        self.assertIn("contracts/oops-draft.docx", self.ok(lab, "worm-show"))
        lab = self.lab("na-autosupport-delivery-failing")
        self.assertIn("mial.lab.local", self.ok(lab, "system node autosupport show"))
        self.assertIn("off", self.ok(lab, "volume snapshot autodelete show"))

    def test_snaplock_volume_can_be_created_and_used_from_the_cli(self):
        lab = self.lab()
        self.ok(lab, "volume create -volume vol_w -aggregate aggr2 -size 40GB -snaplock-type compliance -minimum-retention-period 1days -maximum-retention-period 5years -default-retention-period 30days")
        self.ok(lab, "worm-commit -volume vol_w -path ledger.pdf -days 90")
        res = na.run_command(lab.sid, "worm-delete -volume vol_w -path ledger.pdf")
        self.assertEqual(res["rc"], 1)
        self.assertIn("cannot be deleted or overridden", res["stderr"])
        self.ok(lab, "advance-time -hours 1100")
        self.ok(lab, "advance-time -hours 1100")
        self.ok(lab, "worm-delete -volume vol_w -path ledger.pdf")

    def test_peering_cli_errors_and_remote_outage_helper(self):
        lab = self.lab()
        res = na.run_command(lab.sid, f"cluster peer create -peer-addrs {REMOTE_IC_ADDRESS} -passphrase {REMOTE_PASSPHRASE}")
        self.assertEqual(res["rc"], 1)
        self.assertIn("no intercluster LIF", res["stderr"])
        self.ok(lab, "sim remote-down")
        self.assertFalse(lab.state()["remote"]["reachable"])
        self.ok(lab, "sim remote-up")
        self.assertEqual(na.run_command(lab.sid, "sim explode")["rc"], 1)
