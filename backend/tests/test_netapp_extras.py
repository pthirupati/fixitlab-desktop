"""FlexGroup, S3 and SVM-DR are tied to the cluster's real SVMs, aggregates and peers (no free-floating fake rows)."""
import uuid

from django.test import SimpleTestCase

from apps.vmware_sim import netapp_engine as na


class ExtrasTests(SimpleTestCase):
    def setUp(self):
        self.sid = str(uuid.uuid4())
        na.get_state(self.sid, "ontap-volume-offline")
        self.act("login")

    def tearDown(self):
        na.drop_session(self.sid)

    def act(self, a, **p):
        return na.apply_action(self.sid, a, p)

    def st(self):
        return na.get_state(self.sid, "ontap-volume-offline")["state"]

    def aggr(self, name):
        return next(a for a in self.st()["aggregates"] if a["name"] == name)

    def test_no_seeded_fake_rows(self):
        st = self.st()
        self.assertEqual((st["flexgroups"], st["s3_buckets"], st["svm_dr"]), ([], [], []))
        for gone in ("flexcaches", "mav_approvals", "arp_events", "snaplock_volumes"):
            self.assertNotIn(gone, st)

    # ── FlexGroup ────────────────────────────────────────────────────────────
    def test_flexgroup_draws_an_even_share_from_each_aggregate_and_returns_it(self):
        a1, a2 = self.aggr("aggr1")["used_gb"], self.aggr("aggr2")["used_gb"]
        res = self.act("create_flexgroup", name="fg_media", svm="svm-prod", aggregates=["aggr1", "aggr2"], size_gb=1000)
        self.assertTrue(res["ok"], res)
        self.assertEqual((self.aggr("aggr1")["used_gb"], self.aggr("aggr2")["used_gb"]), (a1 + 500, a2 + 500))
        self.assertEqual(self.st()["flexgroups"][0]["constituents"], 8)
        self.assertIn("offline", self.act("delete_flexgroup", name="fg_media")["error"])
        self.act("offline_flexgroup", name="fg_media")
        self.assertTrue(self.act("delete_flexgroup", name="fg_media")["ok"])
        self.assertEqual((self.aggr("aggr1")["used_gb"], self.aggr("aggr2")["used_gb"]), (a1, a2))

    def test_flexgroup_validation(self):
        base = dict(name="fg1", svm="svm-prod", aggregates=["aggr1"], size_gb=100)
        self.assertIn("letter", self.act("create_flexgroup", **{**base, "name": "1bad"})["error"])
        self.assertIn("already exists", self.act("create_flexgroup", **{**base, "name": "vol_web_data"})["error"])
        self.assertIn("does not exist", self.act("create_flexgroup", **{**base, "svm": "nope"})["error"])
        self.assertIn("at least one aggregate", self.act("create_flexgroup", **{**base, "aggregates": []})["error"])
        self.assertIn("does not exist", self.act("create_flexgroup", **{**base, "aggregates": ["aggrX"]})["error"])
        self.assertIn("only", self.act("create_flexgroup", **{**base, "size_gb": 99999})["error"])
        self.assertTrue(self.act("create_flexgroup", **base)["ok"])
        self.assertIn("already exists", self.act("create_flexgroup", **base)["error"])

    def test_flexgroup_resize_rules(self):
        self.act("create_flexgroup", name="fg1", svm="svm-prod", aggregates=["aggr1", "aggr2"], size_gb=200)
        used = self.aggr("aggr1")["used_gb"]
        self.assertTrue(self.act("resize_flexgroup", name="fg1", size_gb=400)["ok"])
        self.assertEqual(self.aggr("aggr1")["used_gb"], used + 100)
        self.assertIn("only", self.act("resize_flexgroup", name="fg1", size_gb=99999)["error"])
        self.assertIn("different", self.act("resize_flexgroup", name="fg1", size_gb=400)["error"])

    # ── S3 ───────────────────────────────────────────────────────────────────
    def test_s3_needs_the_protocol_a_valid_name_and_room(self):
        base = dict(name="backups", svm="svm-prod", aggregate="aggr1", capacity_gb=100)
        self.assertIn("S3 server is not enabled", self.act("create_s3_bucket", **base)["error"])
        self.assertTrue(self.act("enable_protocol", svm="svm-prod", protocol="s3")["ok"])
        self.assertIn("lowercase", self.act("create_s3_bucket", **{**base, "name": "Bad_Name"})["error"])
        self.assertIn("does not fit", self.act("create_s3_bucket", **{**base, "capacity_gb": 999999})["error"])
        self.assertTrue(self.act("create_s3_bucket", **base)["ok"])
        self.assertIn("already exists", self.act("create_s3_bucket", **base)["error"])

    def test_s3_upload_capacity_versioning_and_delete(self):
        self.act("enable_protocol", svm="svm-prod", protocol="s3")
        self.act("create_s3_bucket", name="bucket1", svm="svm-prod", aggregate="aggr1", capacity_gb=10)
        self.assertTrue(self.act("s3_put_objects", name="bucket1", objects=50, gb=4)["ok"])
        self.assertIn("is full", self.act("s3_put_objects", name="bucket1", objects=1, gb=7)["error"])
        self.assertIn("Enter", self.act("s3_put_objects", name="bucket1")["error"])
        self.assertTrue(self.act("set_s3_versioning", name="bucket1", enabled=True)["ok"])
        self.assertTrue(self.st()["s3_buckets"][0]["versioning"])
        self.assertIn("50 objects", self.act("delete_s3_bucket", name="bucket1")["error"])

    # ── SVM-DR ───────────────────────────────────────────────────────────────
    def test_svm_dr_lifecycle_and_its_refusals(self):
        self.assertIn("different", self.act("create_svm_dr", source_svm="svm-prod", dest_svm="svm-prod")["error"])
        res = self.act("create_svm_dr", source_svm="svm-prod", dest_svm="svm-dr")
        self.assertTrue(res["ok"], res)
        rid = res["id"]
        self.assertIn("already the destination", self.act("create_svm_dr", source_svm="svm-prod", dest_svm="svm-dr")["error"])
        self.assertIn("never initialized", self.act("svm_dr_failover", id=rid)["error"])
        self.assertIn("snapmirrored", self.act("svm_dr_update", id=rid)["error"])
        self.assertTrue(self.act("svm_dr_initialize", id=rid)["ok"])
        self.assertIn("not uninitialized", self.act("svm_dr_initialize", id=rid)["error"])
        self.assertIn("Break", self.act("delete_svm_dr", id=rid)["error"])
        self.assertIn("failed-over", self.act("svm_dr_resync", id=rid)["error"])
        self.assertTrue(self.act("svm_dr_failover", id=rid)["ok"])
        self.assertTrue(next(s for s in self.st()["svms"] if s["name"] == "svm-dr")["dr_active"])
        self.assertTrue(self.act("svm_dr_resync", id=rid)["ok"])
        self.assertNotIn("dr_active", next(s for s in self.st()["svms"] if s["name"] == "svm-dr"))

    def test_svm_dr_needs_a_snapmirror_peer(self):
        entry = na._load(self.sid)
        entry["state"]["svm_peers"] = []
        na._save(self.sid, entry)
        self.assertIn("not peered", self.act("create_svm_dr", source_svm="svm-prod", dest_svm="svm-dr")["error"])
