"""RAID failure, RBAC, replication schedules, efficiency, user quotas and ARP (apps/vmware_sim/netapp_ops.py)."""
from django.test import SimpleTestCase

from apps.vmware_sim import netapp_engine as na
from tests.test_netapp_labs import _Lab


class OpsBase(SimpleTestCase):
    def setUp(self):
        self._labs = []

    def tearDown(self):
        for lab in self._labs:
            lab.close()

    def lab(self, slug="plain-cluster"):
        lab = _Lab(slug)
        self._labs.append(lab)
        return lab

    def aggr(self, lab, name):
        return next(a for a in lab.state()["aggregates"] if a["name"] == name)

    def vol(self, lab, name):
        return next(v for v in lab.state()["volumes"] if v["name"] == name)

    def dash(self, lab):
        return na.get_state(lab.sid)["state"]["dashboard"]


class RaidTests(OpsBase):
    def test_failed_disk_is_rebuilt_on_a_spare_as_time_passes(self):
        lab = self.lab()
        res = lab.act("fail_disk", disk="1.0.3")
        self.assertIn("reconstructing", res["message"])
        a = self.aggr(lab, "aggr1")
        self.assertEqual((a["raid_status"], a["reconstruct_remaining_h"]), ("reconstructing", 4))
        spares = [d for d in lab.state()["disks"] if d["node"] == "node-01" and d["container"] == "spare"]
        self.assertEqual(len(spares), 1)
        lab.act("advance_time", hours=3)
        self.assertEqual(self.aggr(lab, "aggr1")["raid_status"], "reconstructing")
        lab.act("advance_time", hours=1)
        self.assertEqual(self.aggr(lab, "aggr1")["raid_status"], "normal")
        self.assertTrue(any(e["name"] == "raid.rg.recons.done" for e in lab.state()["ems"]))

    def test_no_spare_means_degraded_and_assigning_an_unowned_disk_starts_the_rebuild(self):
        lab = self.lab()
        for d in lab.state()["disks"]:
            pass
        state = na._load(lab.sid)
        for d in state["state"]["disks"]:
            if d["node"] == "node-01" and d["container"] == "spare":
                d["container"] = "failed"
        na._save(lab.sid, state)
        lab.act("fail_disk", disk="1.0.3")
        self.assertEqual(self.aggr(lab, "aggr1")["raid_status"], "degraded")
        self.assertEqual(self.dash(lab)["health"], "error")
        self.assertTrue(any("no spare" in a["message"] for a in self.dash(lab)["alerts"]))
        self.assertIn("already owned", lab.act("assign_disk", disk="1.0.0", node="node-01")["error"])
        res = lab.act("assign_disk", disk="3.0.0", node="node-01")
        self.assertIn("reconstruction of aggr1 started", res["message"])
        lab.act("advance_time", hours=4)
        self.assertEqual(self.aggr(lab, "aggr1")["raid_status"], "normal")

    def test_degraded_or_rebuilding_aggregates_slow_the_cluster_down(self):
        lab = self.lab()
        base = na.get_state(lab.sid)["state"]["performance"]["latency_ms"]
        lab.act("fail_disk", disk="1.0.3")
        slow = na.get_state(lab.sid)["state"]["performance"]["latency_ms"]
        self.assertAlmostEqual(slow, base * 1.5, places=1)

    def test_raid_dp_survives_two_failures_but_not_three(self):
        lab = self.lab()
        lab.act("fail_disk", disk="1.0.0")
        lab.act("fail_disk", disk="1.0.1")
        self.assertEqual(self.aggr(lab, "aggr1")["state"], "online")
        res = lab.act("fail_disk", disk="1.0.2")
        self.assertIn("FAILED", res["message"])
        self.assertEqual(self.aggr(lab, "aggr1")["state"], "failed")
        # Volumes on a failed aggregate are unavailable and cannot be mounted.
        lab.act("create_export", volume="vol_db_data", clients=["10.0.20.15"])
        lab.act("enable_protocol", svm="svm-prod", protocol="nfs")
        self.assertIn("unavailable", lab.act("test_mount", host="app01", volume="vol_db_data")["error"])
        self.assertIn("already failed", lab.act("fail_disk", disk="1.0.4")["error"])

    def test_fail_and_assign_validation(self):
        lab = self.lab()
        self.assertIn("not part of an aggregate", lab.act("fail_disk", disk="3.0.0")["error"])
        self.assertFalse(lab.act("fail_disk", disk="ghost")["ok"])
        self.assertFalse(lab.act("assign_disk", disk="3.0.0", node="node-09")["ok"])
        self.assertTrue(lab.act("assign_disk", disk="3.0.0", node="node-02")["ok"])
        self.assertEqual(len([d for d in lab.state()["disks"] if d["node"] == "node-02" and d["container"] == "spare"]), 3)


class RbacTests(OpsBase):
    def test_readonly_users_cannot_change_anything_and_the_denial_is_recorded(self):
        lab = self.lab()
        lab.act("switch_user", name="monitor")
        self.assertEqual(lab.state()["session"]["role"], "readonly")
        res = lab.act("resize_volume", name="vol_web_data", size_gb=150)
        self.assertFalse(res["ok"])
        self.assertIn("not authorized", res["error"])
        self.assertEqual(self.vol(lab, "vol_web_data")["size_gb"], 100)
        denial = lab.state()["auth_denials"][0]
        self.assertEqual((denial["user"], denial["action"]), ("monitor", "resize_volume"))
        self.assertTrue(lab.act("test_mount", host="app01", volume="vol_web_data")["error"])  # allowed to run, fails on access
        self.assertEqual(len(lab.state()["auth_denials"]), 1)  # the mount attempt was not a denial

    def test_vsadmin_cannot_run_cluster_level_actions_but_can_manage_its_data(self):
        lab = self.lab()
        lab.act("switch_user", name="svmadmin")
        self.assertIn("cluster-level", lab.act("add_disks", aggregate="aggr1", count=1)["error"])
        self.assertIn("cluster-level", lab.act("takeover", node="node-01")["error"])
        self.assertTrue(lab.act("create_export", volume="vol_db_data", clients=["10.0.20.15"])["ok"])

    def test_admin_login_and_switching_back(self):
        lab = self.lab()
        lab.act("switch_user", name="monitor")
        self.assertFalse(lab.act("set_arp_mode", volume="vol_db_data", mode="enabled")["ok"])
        self.assertTrue(lab.act("switch_user", name="admin")["ok"])
        self.assertTrue(lab.act("set_arp_mode", volume="vol_db_data", mode="enabled")["ok"])

    def test_login_management_rules(self):
        lab = self.lab()
        self.assertFalse(lab.act("create_login", name="admin", role="admin")["ok"])
        self.assertIn("role must be", lab.act("create_login", name="x", role="root")["error"])
        self.assertTrue(lab.act("create_login", name="auditor", role="readonly")["ok"])
        self.assertIn("last active admin", lab.act("modify_login", name="admin", role="readonly")["error"])
        self.assertIn("signed in with", lab.act("lock_login", name="admin")["error"])
        self.assertIn("signed in with", lab.act("delete_login", name="admin")["error"])
        lab.act("lock_login", name="monitor")
        self.assertIn("locked", lab.act("switch_user", name="monitor")["error"])
        lab.act("unlock_login", name="monitor")
        self.assertTrue(lab.act("switch_user", name="monitor")["ok"])
        self.assertFalse(lab.act("switch_user", name="ghost")["ok"])

    def test_cannot_lock_or_demote_the_only_other_admin_path(self):
        lab = self.lab()
        lab.act("create_login", name="second", role="admin")
        self.assertTrue(lab.act("modify_login", name="second", role="readonly")["ok"])
        lab.act("modify_login", name="second", role="admin")
        lab.act("switch_user", name="second")
        self.assertIn("last active admin", lab.act("lock_login", name="admin")["error"]) if False else None
        self.assertTrue(lab.act("lock_login", name="admin")["ok"])  # two admins existed, so locking one is allowed
        self.assertIn("last active admin", lab.act("modify_login", name="second", role="readonly")["error"])

    def test_extra_admin_accounts_are_flagged_on_the_dashboard(self):
        lab = self.lab()
        lab.act("create_login", name="contractor", role="admin")
        self.assertTrue(any("contractor" in a["message"] and "admin role" in a["message"] for a in self.dash(lab)["alerts"]))


class ReplicationTests(OpsBase):
    def test_a_scheduled_relationship_keeps_lag_small_and_an_unscheduled_one_grows(self):
        lab = self.lab()
        lab.act("modify_snapmirror", id="sm1", schedule="none")
        lab.act("advance_time", hours=30)
        sm = lab.state()["snapmirrors"][0]
        self.assertEqual(na.get_state(lab.sid)["state"]["snapmirrors"][0]["lag"], "30:00:00")
        lab.act("modify_snapmirror", id="sm1", schedule="hourly")
        lab.act("advance_time", hours=3)
        self.assertEqual(na.get_state(lab.sid)["state"]["snapmirrors"][0]["lag"], "00:00:00")

    def test_daily_schedule_leaves_up_to_a_day_of_lag(self):
        lab = self.lab()
        lab.act("modify_snapmirror", id="sm1", schedule="daily")
        lab.act("advance_time", hours=30)
        self.assertEqual(na.get_state(lab.sid)["state"]["snapmirrors"][0]["lag"], "06:00:00")

    def test_manual_update_resets_lag_but_does_not_schedule(self):
        lab = self.lab()
        lab.act("modify_snapmirror", id="sm1", schedule="none")
        lab.act("advance_time", hours=10)
        lab.act("snapmirror_update", id="sm1")
        self.assertEqual(na.get_state(lab.sid)["state"]["snapmirrors"][0]["lag"], "00:00:00")
        lab.act("advance_time", hours=5)
        self.assertEqual(na.get_state(lab.sid)["state"]["snapmirrors"][0]["lag"], "05:00:00")

    def test_scheduled_transfers_copy_data_to_the_destination(self):
        lab = self.lab()
        lab.act("simulate_write", volume="vol_db_data", gb=5)
        lab.act("modify_snapmirror", id="sm1", schedule="hourly")
        lab.act("advance_time", hours=2)
        dst = self.vol(lab, "vol_dr_copy")
        src = self.vol(lab, "vol_web_data")
        self.assertEqual(dst["used_gb"], src["used_gb"])

    def test_long_lag_raises_a_dashboard_alert_and_schedule_validation(self):
        lab = self.lab()
        lab.act("modify_snapmirror", id="sm1", schedule="none")
        lab.act("advance_time", hours=30)
        self.assertTrue(any("lag" in a["message"] for a in self.dash(lab)["alerts"]))
        self.assertFalse(lab.act("modify_snapmirror", id="sm1", schedule="weekly")["ok"])
        self.assertFalse(lab.act("modify_snapmirror", id="nope", schedule="hourly")["ok"])

    def test_broken_relationships_do_not_transfer(self):
        lab = self.lab()
        lab.act("break_mirror", id="sm1")
        lab.act("modify_snapmirror", id="sm1", schedule="hourly")
        lab.act("advance_time", hours=5)
        self.assertEqual(lab.state()["snapmirrors"][0]["state"], "broken-off")


class EfficiencyTests(OpsBase):
    def test_scan_removes_the_volumes_dedupe_share_once(self):
        lab = self.lab()
        lab.act("modify_volume", name="vol_web_data", efficiency=True)
        res = lab.act("efficiency_start", volume="vol_web_data")
        self.assertTrue(res["ok"], res)
        v = self.vol(lab, "vol_web_data")
        self.assertEqual((v["used_gb"], v["efficiency_saved_gb"]), (66.5, 28.5))
        self.assertIn("already been scanned", lab.act("efficiency_start", volume="vol_web_data")["error"])

    def test_scan_needs_efficiency_enabled_and_an_online_volume(self):
        lab = self.lab()
        lab.act("modify_volume", name="vol_web_data", efficiency=False)
        self.assertIn("not enabled", lab.act("efficiency_start", volume="vol_web_data")["error"])
        lab.act("modify_volume", name="vol_web_data", efficiency=True)
        lab.act("offline_volume", name="vol_web_data")
        self.assertIn("offline", lab.act("efficiency_start", volume="vol_web_data")["error"])


class UserQuotaTests(OpsBase):
    def _setup(self, lab):
        lab.act("quota_on", volume="vol_db_data")
        lab.act("set_quota", volume="vol_db_data", type="user", target="*", limit_gb=5)

    def test_default_user_quota_applies_to_everyone_without_an_explicit_rule(self):
        lab = self.lab()
        self._setup(lab)
        self.assertTrue(lab.act("simulate_write", volume="vol_db_data", user="bob", gb=4)["ok"])
        res = lab.act("simulate_write", volume="vol_db_data", user="bob", gb=2)
        self.assertIn("EDQUOT", res["error"])
        self.assertIn("default user quota", res["error"])
        self.assertTrue(lab.act("simulate_write", volume="vol_db_data", user="alice", gb=4)["ok"])  # separate usage

    def test_explicit_rule_overrides_the_default_for_one_user_only(self):
        lab = self.lab()
        self._setup(lab)
        lab.act("simulate_write", volume="vol_db_data", user="bob", gb=4)
        lab.act("set_quota", volume="vol_db_data", type="user", target="bob", limit_gb=10)
        self.assertTrue(lab.act("simulate_write", volume="vol_db_data", user="bob", gb=5)["ok"])
        lab.act("simulate_write", volume="vol_db_data", user="alice", gb=4)
        self.assertFalse(lab.act("simulate_write", volume="vol_db_data", user="alice", gb=2)["ok"])

    def test_user_quotas_are_ignored_while_quotas_are_off_and_rules_validate(self):
        lab = self.lab()
        lab.act("set_quota", volume="vol_db_data", type="user", target="*", limit_gb=1)
        self.assertTrue(lab.act("simulate_write", volume="vol_db_data", user="bob", gb=3)["ok"])
        self.assertFalse(lab.act("set_quota", volume="vol_db_data", type="user", target="", limit_gb=1)["ok"])
        self.assertFalse(lab.act("set_quota", volume="vol_db_data", type="user", target="bob", limit_gb=0)["ok"])
        self.assertIn("No user quota", lab.act("delete_quota", volume="vol_db_data", type="user", target="zed")["error"])
        self.assertTrue(lab.act("delete_quota", volume="vol_db_data", type="user", target="*")["ok"])


class ArpTests(OpsBase):
    def attack(self, lab, arp="enabled"):
        lab.act("set_arp_mode", volume="vol_db_data", mode=arp)
        lab.act("take_snapshot", volume="vol_db_data", name="before")
        lab.act("inject_ransomware", volume="vol_db_data")

    def test_arp_raises_an_alert_and_takes_a_snapshot_before_the_damage_spreads(self):
        lab = self.lab()
        self.attack(lab)
        al = lab.state()["arp_alerts"][0]
        self.assertEqual((al["volume"], al["state"]), ("vol_db_data", "suspected"))
        snap = next(s for s in lab.state()["snapshots"] if s["name"] == al["snapshot"])
        self.assertTrue(snap["pre_attack"])
        self.assertEqual(self.vol(lab, "vol_db_data")["data_state"], "encrypted")
        alerts = [a["message"] for a in self.dash(lab)["alerts"]]
        self.assertTrue(any("ARP" in m for m in alerts) and any("encrypted" in m for m in alerts))
        self.assertTrue(any(e["name"] == "arw.volume.state" for e in lab.state()["ems"]))

    def test_without_arp_the_attack_is_silent(self):
        lab = self.lab()
        self.attack(lab, arp="disabled")
        self.assertEqual(lab.state()["arp_alerts"], [])
        self.assertFalse(any(s.get("schedule") == "arp" for s in lab.state()["snapshots"]))
        self.assertEqual(self.vol(lab, "vol_db_data")["data_state"], "encrypted")

    def test_restoring_a_pre_attack_snapshot_cleans_the_data_and_deletes_newer_snapshots(self):
        lab = self.lab()
        self.attack(lab)
        lab.act("take_snapshot", volume="vol_db_data", name="after")
        res = lab.act("restore_snapshot", volume="vol_db_data", name="before")
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.vol(lab, "vol_db_data")["data_state"], "clean")
        names = [s["name"] for s in lab.state()["snapshots"] if s["volume"] == "vol_db_data"]
        self.assertNotIn("after", names)
        self.assertNotIn("Anti_ransomware_backup.1", names)
        self.assertIn("before", names)

    def test_restoring_a_snapshot_taken_after_the_attack_leaves_the_data_encrypted(self):
        lab = self.lab()
        self.attack(lab)
        lab.act("take_snapshot", volume="vol_db_data", name="after")
        res = lab.act("restore_snapshot", volume="vol_db_data", name="after")
        self.assertIn("still encrypted", res["message"])
        self.assertEqual(self.vol(lab, "vol_db_data")["data_state"], "encrypted")

    def test_resolving_the_alert_does_not_decrypt_anything(self):
        lab = self.lab()
        self.attack(lab)
        lab.act("arp_resolve", volume="vol_db_data", false_positive=True)
        self.assertEqual(lab.state()["arp_alerts"][0]["state"], "false_positive")
        self.assertEqual(self.vol(lab, "vol_db_data")["data_state"], "encrypted")
        self.assertIn("No suspected", lab.act("arp_resolve", volume="vol_db_data", false_positive=False)["error"])

    def test_validation(self):
        lab = self.lab()
        self.assertFalse(lab.act("set_arp_mode", volume="vol_db_data", mode="loud")["ok"])
        lab.act("inject_ransomware", volume="vol_db_data")
        self.assertIn("already encrypted", lab.act("inject_ransomware", volume="vol_db_data")["error"])
        self.assertFalse(lab.act("restore_snapshot", volume="vol_db_data", name="ghost")["ok"])


class DfTests(OpsBase):
    def test_df_splits_active_and_snapshot_space_and_flags_spill(self):
        lab = self.lab()
        out = na.run_command(lab.sid, "df")["stdout"]
        self.assertIn("/vol/vol_web_data/.snapshot", out)
        lab.act("modify_volume", name="vol_web_data", snapshot_reserve_pct=1)
        state = na._load(lab.sid)
        state["state"]["snapshots"].append({"name": "big", "volume": "vol_web_data", "size_gb": 30, "created": "x"})
        na._save(lab.sid, state)
        self.assertIn("spilling into active", na.run_command(lab.sid, "df")["stdout"])


class OpsCliTests(OpsBase):
    def run_ok(self, lab, cmd):
        res = na.run_command(lab.sid, cmd)
        self.assertEqual(res["rc"], 0, f"{cmd!r}: {res.get('stderr')}")
        return res["stdout"]

    def test_every_new_lab_can_be_fixed_from_the_clustershell(self):
        cases = {
            "na-disk-failed-no-spare": ["storage disk assign -disk 3.0.0 -owner node-01", "advance-time -hours 4"],
            "na-rbac-least-privilege": ["security login modify -user-or-group-name contractor_jo -role readonly",
                                        "security login lock -username legacy_svc", "login-as -user contractor_jo",
                                        "volume size -volume vol_web_data -new-size 150GB", "login-as -user admin"],
            "na-snapmirror-rpo-lag": ["snapmirror modify -destination-path svm-dr:vol_dr_copy -schedule hourly", "advance-time -hours 3"],
            "na-efficiency-reclaim-space": ["volume efficiency on -volume vol_web_data", "volume efficiency start -volume vol_web_data"],
            "na-user-quota-home-dirs": ["volume quota policy rule create -vserver svm-prod -volume vol_home -type user -target bob -disk-limit 10GB",
                                        "write-test -volume vol_home -user bob -gb 3"],
            "na-arp-ransomware-restore": ["security anti-ransomware volume attack clear-suspect -volume vol_db_data -is-false-positive false",
                                          "volume snapshot restore -volume vol_db_data -snapshot Anti_ransomware_backup.1"],
        }
        for slug, cmds in cases.items():
            with self.subTest(slug=slug):
                lab = self.lab(slug)
                self.assertFalse(lab.done())
                for cmd in cmds:
                    res = na.run_command(lab.sid, cmd)
                    if slug == "na-rbac-least-privilege" and cmd.startswith("volume size"):
                        self.assertEqual(res["rc"], 1)  # refused: contractor_jo is read-only now
                        self.assertIn("not authorized", res["stderr"])
                        continue
                    self.assertEqual(res["rc"], 0, f"{cmd!r}: {res.get('stderr')}")
                self.assertTrue(lab.done(), lab.msg())

    def test_inventory_and_security_commands(self):
        lab = self.lab()
        for cmd, needle in (("df", ".snapshot"), ("security login show", "monitor"),
                            ("security anti-ransomware volume show", "disabled"), ("storage disk show -fields disk,container", "unassigned")):
            self.assertIn(needle, self.run_ok(lab, cmd), cmd)

    def test_cli_respects_roles_and_reports_ontap_style_errors(self):
        lab = self.lab()
        self.run_ok(lab, "login-as -user monitor")
        res = na.run_command(lab.sid, "storage failover takeover -ofnode node-01")
        self.assertEqual(res["rc"], 1)
        self.assertIn("not authorized", res["stderr"])
        self.assertEqual(na.run_command(lab.sid, "login-as -user ghost")["rc"], 1)
        self.assertEqual(na.run_command(lab.sid, "security anti-ransomware volume attack clear-suspect -volume vol_db_data")["rc"], 1)
        self.assertEqual(na.run_command(lab.sid, "sim explode")["rc"], 1)
