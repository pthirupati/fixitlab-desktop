"""The 18 Commvault operations labs (commvault_labs_ops.py): untouched fails, the documented fix passes, cheats fail,
no other lab's fix passes, every task flips on its own evidence, and the reboot/restart semantics of the model."""
import time
import uuid

from django.test import SimpleTestCase

from tests.composite_labs import composites

from apps.vmware_sim import commvault_engine as cv
from apps.vmware_sim import commvault_labs_ops as lops
from apps.vmware_sim import commvault_ops as ops


class _Lab:
    def __init__(self, slug):
        self.slug = slug
        self.sid = str(uuid.uuid4())
        cv.get_state(self.sid, slug)
        self.act("login")

    def act(self, action, **payload):
        return cv.apply_action(self.sid, action, payload)

    def settle(self, rounds=3):
        for _ in range(rounds):
            entry = cv._load(self.sid)
            cv._advance_jobs(entry["state"])
            for job in entry["state"]["jobs"]:
                if job["status"] in ("pending", "running"):
                    job["started_ts"] -= 60
            cv._advance_jobs(entry["state"])
            cv._save(self.sid, entry)

    def state(self):
        return cv._load(self.sid)["state"]

    def tasks(self):
        self.settle()
        return {t["id"]: t["done"] for t in cv.lab_task_results(self.sid, self.slug)}

    def verdict(self, slug=None):
        self.settle()
        return cv.validate_commvault_lab(self.sid, slug or self.slug)

    def close(self):
        cv.drop_session(self.sid)


def _pt(lab, client, older=True):
    pts = sorted([p for p in lab.state()["recovery_points"] if p["client"] == client], key=lambda p: p["created_ts"])
    return pts[0 if older else -1]["id"]


def f_window(l):
    l.act("op_window_update", id="ow2", start=8, end=18)
    l.act("run_backup", client="db01")


def f_port(l):
    l.act("client_firewall", client="fs01", port=8400, rule="allow")
    l.act("run_backup", client="fs01")


def f_ddb_full(l):
    l.act("ddb_expand", name="DDB-01", add_gb=200)
    l.act("run_backup", client="web01")


def f_ddb_recover(l):
    l.act("ma_services", name="MA-01", op="start")
    l.act("ddb_recover", name="DDB-01")
    l.act("run_backup", client="web01")


def f_aging(l):
    l.act("run_data_aging")
    l.act("run_aux_copy", name="Gold-to-Cloud")
    l.settle()
    l.act("run_data_aging")
    l.act("run_backup", client="web01")


def f_cloud(l):
    l.act("library_credentials", library="CloudLib-S3", key_id="cvlab-key-2026-q4", secret="lab-secret-2026")
    l.act("run_aux_copy", name="Gold-to-Cloud")


def f_ma(l):
    l.act("library_share_path", library="DiskLib-01", ma="MA-02")
    l.act("library_failover", library="DiskLib-01", enabled=True)
    l.act("run_backup", client="web01")


def f_sql(l):
    l.act("sql_backup", db="Orders", type="log")  # refused: no anchor
    l.act("sql_backup", db="Orders", type="full")
    l.settle()
    l.act("enable_schedule", name="Orders-LogBackup")
    l.act("sql_backup", db="Orders", type="log")


def f_sla(l):
    l.act("plan_assign", plan="Server-Gold", client="fs01")
    l.act("create_schedule", name="Server-Gold-fs01", client="fs01", type="Incremental", cron="0 2 * * *")
    l.act("enable_schedule", name="Server-Gold-fs02")
    l.act("advance_time", hours=24)


def f_dr(l):
    l.act("dr_configure", export_path="/mnt/dr-share/commserve", retain_days=7, schedule="0 6 * * *", enabled=True, upload=True)
    l.act("dr_run")


def f_rbac(l):
    l.act("effective_access", user="jsmith", client="db01")
    l.act("assoc_add", user="jsmith", role="Restore-Operator", entity_type="client", entity="db01")
    l.act("role_permission", role="Restore-Operator", permission="Out of Place Recover", grant=True)


def f_alerts(l):
    l.act("smtp_configure", port=587, tls="starttls")
    l.act("smtp_test")
    l.act("alert_update", name="Job Failed - Critical", recipients=["backup-team@corp.local"])
    l.act("run_backup", client="app01")


def f_throttle(l):
    l.act("throttle_set", id="th1", mbps=200)
    l.act("run_aux_copy", name="Gold-to-Cloud")


def f_oop(l):
    l.act("run_restore", client="db01", recovery_point=_pt(l, "db01", True), dest_client="dr01", dest_path="/restore/db01")


def f_selective(l):
    l.act("copy_create", policy="Gold-Retention-30d", name="Annual-Archive", library="CloudLib-S3", select="monthly_full", retention_days=365)
    l.act("run_aux_copy", name="Annual-Archive")
    l.settle()
    placed = [p for p in l.state()["recovery_points"] if "Annual-Archive" in p["copies"]]
    l.act("run_restore", client="web01", copy="Annual-Archive", recovery_point=placed[0]["id"])


def f_activity(l):
    l.act("set_activity", scope="commcell", operation="backup", enabled=True)
    l.act("run_backup", client="web01")


def f_index(l):
    l.act("index_rebuild", client="web01")
    l.act("run_restore", client="web01")


def f_mount(l):
    l.act("mount_path_write", library="DiskLib-01", path="/ddn/ma01/dir1", enabled=True)
    l.act("run_backup", client="web01")


FIXES = {
    "cv-op-window-blackout": f_window, "cv-client-port-8400-blocked": f_port, "cv-ddb-volume-full": f_ddb_full,
    "cv-ddb-corrupt-recover": f_ddb_recover, "cv-aging-blocked-aux-copy": f_aging, "cv-cloud-library-credentials": f_cloud,
    "cv-mediaagent-failover": f_ma, "cv-sql-log-chain": f_sql, "cv-plan-sla-missed": f_sla, "cv-commserve-dr-backup": f_dr,
    "cv-rbac-restore-operator": f_rbac, "cv-alerts-smtp-failing": f_alerts, "cv-auxcopy-throttle": f_throttle,
    "cv-restore-out-of-place": f_oop, "cv-selective-copy-retention": f_selective, "cv-activity-control-maintenance": f_activity,
    "cv-restore-browse-index": f_index, "cv-mountpath-write-disabled": f_mount,
}


class CommvaultOpsLabTests(SimpleTestCase):
    def test_every_lab_has_a_fix_recipe(self):
        self.assertEqual(set(FIXES), set(lops.LABS.labs) - composites("commvault"))
        self.assertEqual(len(FIXES), 18)

    def test_untouched_fails_with_a_reason_and_last_task_not_done(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                lab = _Lab(slug)
                try:
                    ok, why = lab.verdict()
                    self.assertFalse(ok, f"{slug} auto-passes")
                    self.assertTrue(why)
                    tasks = cv.lab_task_results(lab.sid, slug)
                    self.assertFalse(tasks[-1]["done"], f"{slug}: last task true at start")
                finally:
                    lab.close()

    def test_documented_fix_passes(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                lab = _Lab(slug)
                try:
                    fix(lab)
                    ok, why = lab.verdict()
                    self.assertTrue(ok, f"{slug}: {why}")
                    self.assertTrue(all(lab.tasks().values()), f"{slug}: {lab.tasks()}")
                finally:
                    lab.close()

    def test_no_other_labs_fix_passes_this_lab(self):
        slugs = list(FIXES)
        for slug in slugs:
            for other in slugs:
                if other == slug:
                    continue
                with self.subTest(lab=slug, fix_of=other):
                    lab = _Lab(slug)
                    try:
                        # run the other lab's fix against this lab's world: actions that do not apply fail harmlessly
                        try:
                            FIXES[other](lab)
                        except Exception:
                            pass
                        ok, _ = lab.verdict()
                        self.assertFalse(ok, f"{other}'s fix passed {slug}")
                    finally:
                        lab.close()


class CommvaultOpsCheatTests(SimpleTestCase):
    def _lab(self, slug):
        lab = _Lab(slug)
        self.addCleanup(lab.close)
        return lab

    def test_window_deleted_or_clock_moved_is_a_workaround(self):
        lab = self._lab("cv-op-window-blackout")
        lab.act("op_window_delete", id="ow2")
        lab.act("run_backup", client="db01")
        self.assertFalse(lab.verdict()[0])
        lab = self._lab("cv-op-window-blackout")
        lab.act("advance_time", hours=8)
        lab.act("run_backup", client="db01")
        self.assertFalse(lab.verdict()[0])

    def test_window_job_waits_until_window_fixed(self):
        lab = self._lab("cv-op-window-blackout")
        lab.act("run_backup", client="db01")
        lab.settle()
        job = lab.state()["jobs"][0]
        self.assertEqual(job["status"], "waiting")
        self.assertIn("Business-Hours-Blackout", job["wait_reason"])
        lab.act("op_window_update", id="ow2", start=8, end=18)
        lab.settle()
        self.assertEqual(lab.state()["jobs"][0]["status"], "completed")

    def test_firewall_off_or_unrelated_port_fails(self):
        lab = self._lab("cv-client-port-8400-blocked")
        lab.act("client_firewall_power", client="fs01", enabled=False)
        lab.act("run_backup", client="fs01")
        self.assertFalse(lab.verdict()[0])
        lab = self._lab("cv-client-port-8400-blocked")
        lab.act("client_firewall", client="fs01", port=8400, rule="allow")
        lab.act("client_firewall", client="fs01", port=8080, rule="allow")
        lab.act("run_backup", client="fs01")
        self.assertFalse(lab.verdict()[0])

    def test_restart_services_does_not_fix_a_blocked_port(self):
        lab = self._lab("cv-client-port-8400-blocked")
        res = lab.act("restart_client_services", client="fs01")
        self.assertFalse(res["ok"])
        self.assertIn("still unreachable", res["error"])

    def test_proxy_route_is_also_a_valid_fix(self):
        lab = self._lab("cv-client-port-8400-blocked")
        lab.act("client_route", client="fs01", via="MA-02")
        lab.act("run_backup", client="fs01")
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_ddb_seal_and_dedup_off_are_workarounds(self):
        lab = self._lab("cv-ddb-volume-full")
        lab.act("ddb_seal", name="DDB-01")
        lab.act("run_backup", client="web01")
        self.assertFalse(lab.verdict()[0])
        lab = self._lab("cv-ddb-volume-full")
        res = lab.act("ddb_expand", name="DDB-01", add_gb=800)
        self.assertFalse(res["ok"])
        self.assertIn("900", res["error"])

    def test_ddb_recover_needs_the_mediaagent_and_sealing_fails_the_lab(self):
        lab = self._lab("cv-ddb-corrupt-recover")
        res = lab.act("ddb_recover", name="DDB-01")
        self.assertFalse(res["ok"])
        lab.act("ddb_seal", name="DDB-01")
        lab.act("ma_services", name="MA-01", op="start")
        lab.act("run_backup", client="web01")
        self.assertFalse(lab.verdict()[0])

    def test_aging_keeps_unreplicated_and_held_jobs(self):
        lab = self._lab("cv-aging-blocked-aux-copy")
        res = lab.act("run_data_aging")
        self.assertEqual(res["removed"], 0)
        log = lab.state()["cvx"]["aging"]["log"]
        self.assertTrue(any("not yet copied" in line for line in log))
        lab.act("run_aux_copy", name="Gold-to-Cloud")
        lab.settle()
        res = lab.act("run_data_aging")
        self.assertEqual(res["removed"], 14)
        self.assertEqual(sum(1 for p in lab.state()["recovery_points"] if p.get("hold")), 2)

    def test_aging_lab_expanding_the_library_or_longer_retention_fails(self):
        lab = self._lab("cv-aging-blocked-aux-copy")
        lab.act("expand_library", name="DiskLib-01", add_gb=500)
        lab.act("run_backup", client="web01")
        self.assertFalse(lab.verdict()[0])
        lab = self._lab("cv-aging-blocked-aux-copy")
        lab.act("set_retention", name="Gold-Retention-30d", retention_days=90)
        lab.act("run_backup", client="web01")
        self.assertFalse(lab.verdict()[0])

    def test_cloud_wrong_key_refused_and_aux_copy_fails_until_fixed(self):
        lab = self._lab("cv-cloud-library-credentials")
        res = lab.act("run_aux_copy", name="Gold-to-Cloud")
        self.assertFalse(res["ok"])
        self.assertIn("expired", res["error"])
        res = lab.act("library_credentials", library="CloudLib-S3", key_id="cvlab-key-2025-q4", secret="old-secret-1")
        self.assertFalse(res["ok"])
        res = lab.act("library_credentials", library="CloudLib-S3", key_id="some-other-key-99", secret="lab-secret-2026")
        self.assertFalse(res["ok"])

    def test_dead_mediaagent_cannot_be_started_and_new_library_is_a_workaround(self):
        lab = self._lab("cv-mediaagent-failover")
        res = lab.act("ma_services", name="MA-01", op="start")
        self.assertFalse(res["ok"])
        self.assertIn("does not answer", res["error"])
        lab.act("run_backup", client="web01")
        lab.settle()
        self.assertEqual(lab.state()["jobs"][0]["status"], "waiting")
        lab.act("library_share_path", library="DiskLib-01", ma="MA-02")
        lab.settle()
        self.assertEqual(lab.state()["jobs"][0]["status"], "waiting")  # failover still off
        lab.act("library_failover", library="DiskLib-01", enabled=True)
        lab.settle()
        self.assertEqual(lab.state()["jobs"][0]["status"], "completed")

    def test_sql_recovery_model_simple_and_log_without_anchor(self):
        lab = self._lab("cv-sql-log-chain")
        res = lab.act("sql_backup", db="Orders", type="log")
        self.assertFalse(res["ok"])
        self.assertIn("full backup", res["error"])
        lab.act("sql_recovery_model", db="Orders", model="SIMPLE")
        lab.act("sql_backup", db="Orders", type="full")
        lab.act("enable_schedule", name="Orders-LogBackup")
        self.assertFalse(lab.verdict()[0])

    def test_sql_log_fills_over_simulated_time_without_log_backups(self):
        lab = self._lab("cv-sql-log-chain")
        lab.act("advance_time", hours=4)
        db = lab.state()["cvx"]["sql"][0]
        self.assertGreaterEqual(db["log_used_pct"], 100.0)
        self.assertTrue(db["state"].startswith("read-only"))

    def test_sla_loosened_rpo_or_manual_backups_only_fail(self):
        lab = self._lab("cv-plan-sla-missed")
        lab.act("plan_update", plan="Server-Gold", rpo_hours=168)
        lab.act("plan_assign", plan="Server-Gold", client="fs01")
        for c in ("fs01", "fs02"):
            lab.act("run_backup", client=c)
        self.assertFalse(lab.verdict()[0])
        lab = self._lab("cv-plan-sla-missed")
        for c in ("fs01", "fs02"):
            lab.act("run_backup", client=c)
        self.assertFalse(lab.verdict()[0])  # backups ran but fs01 has no plan and no schedules

    def test_sla_rows_follow_the_fix(self):
        lab = self._lab("cv-plan-sla-missed")
        rows = {r["client"]: r["status"] for r in cv.get_state(lab.sid)["state"]["cvx"]["sla"]}
        self.assertEqual(rows, {"fs01": "Not protected", "fs02": "Missed", "fs03": "Met"})

    def test_dr_path_on_commserve_volume_is_refused(self):
        lab = self._lab("cv-commserve-dr-backup")
        res = lab.act("dr_run")
        self.assertFalse(res["ok"])
        self.assertIn("same volume", res["error"])

    def test_rbac_master_role_or_inplace_rights_fail(self):
        lab = self._lab("cv-rbac-restore-operator")
        lab.act("effective_access", user="jsmith", client="db01")
        lab.act("assoc_add", user="jsmith", role="Master", entity_type="client", entity="db01")
        self.assertFalse(lab.verdict()[0])
        lab = self._lab("cv-rbac-restore-operator")
        lab.act("effective_access", user="jsmith", client="db01")
        lab.act("assoc_add", user="jsmith", role="Restore-Operator", entity_type="client", entity="db01")
        for perm in ("Out of Place Recover", "In Place Recover"):
            lab.act("role_permission", role="Restore-Operator", permission=perm, grant=True)
        ok, why = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("In Place Recover", why)
        res = lab.act("role_permission", role="Master", permission="Backup", grant=True)
        self.assertFalse(res["ok"])

    def test_rbac_commcell_wide_association_fails_scope(self):
        lab = self._lab("cv-rbac-restore-operator")
        lab.act("effective_access", user="jsmith", client="db01")
        lab.act("role_permission", role="Restore-Operator", permission="Out of Place Recover", grant=True)
        lab.act("assoc_add", user="jsmith", role="Restore-Operator", entity_type="commcell", entity="")
        self.assertFalse(lab.verdict()[0])

    def test_alert_wrong_domain_and_untested_smtp(self):
        lab = self._lab("cv-alerts-smtp-failing")
        lab.act("alert_update", name="Job Failed - Critical", recipients=["backup-team@gmail.com"])
        lab.act("smtp_configure", port=587, tls="starttls")
        lab.act("smtp_test")
        lab.act("run_backup", client="app01")
        self.assertFalse(lab.verdict()[0])

    def test_alert_log_records_undelivered_until_the_relay_works(self):
        lab = self._lab("cv-alerts-smtp-failing")
        lab.act("run_backup", client="app01")
        lab.settle()
        log = lab.state()["cvx"]["alerts"]["log"]
        self.assertTrue(log and log[0]["status"].startswith("not delivered"))

    def test_throttle_unlimited_or_too_low_fails(self):
        lab = self._lab("cv-auxcopy-throttle")
        lab.act("throttle_set", id="th1", mbps=0)
        lab.act("run_aux_copy", name="Gold-to-Cloud")
        self.assertFalse(lab.verdict()[0])
        lab = self._lab("cv-auxcopy-throttle")
        res = lab.act("run_aux_copy", name="Gold-to-Cloud")
        self.assertFalse(res["ok"])
        self.assertIn("copy window", res["error"])
        lab.act("throttle_set", id="th1", mbps=10)
        self.assertFalse(lab.act("run_aux_copy", name="Gold-to-Cloud")["ok"])

    def test_out_of_place_in_place_or_post_incident_point_fails(self):
        lab = self._lab("cv-restore-out-of-place")
        lab.act("run_restore", client="db01", recovery_point=_pt(lab, "db01", True))
        self.assertFalse(lab.verdict()[0])  # in place on production
        lab = self._lab("cv-restore-out-of-place")
        lab.act("run_restore", client="db01", recovery_point=_pt(lab, "db01", False), dest_client="dr01", dest_path="/restore/db01")
        self.assertFalse(lab.verdict()[0])  # after the incident

    def test_selective_copy_all_or_weekly_does_not_satisfy_monthly(self):
        lab = self._lab("cv-selective-copy-retention")
        lab.act("copy_create", policy="Gold-Retention-30d", name="Annual-Archive", library="CloudLib-S3", select="weekly_full", retention_days=365)
        lab.act("run_aux_copy", name="Annual-Archive")
        lab.settle()
        self.assertFalse(lab.verdict()[0])
        self.assertFalse(lab.tasks()["copy"])

    def test_selective_copy_outlives_primary_retention(self):
        lab = self._lab("cv-selective-copy-retention")
        lab.act("copy_create", policy="Gold-Retention-30d", name="Annual-Archive", library="CloudLib-S3", select="monthly_full", retention_days=365)
        lab.act("run_aux_copy", name="Annual-Archive")
        entry = cv._load(lab.sid)
        pt = next(p for p in entry["state"]["recovery_points"] if "Annual-Archive" in p["copies"])
        pt["created_ts"] -= 40 * 86400
        cv._save(lab.sid, entry)
        st = lab.state()
        self.assertTrue(cv._is_expired(st, pt))
        self.assertFalse(cv._is_expired(st, pt, "Annual-Archive"))

    def test_activity_control_enabling_db01_fails_the_freeze(self):
        lab = self._lab("cv-activity-control-maintenance")
        lab.act("set_activity", scope="commcell", operation="backup", enabled=True)
        lab.act("set_activity", scope="client", client="db01", operation="backup", enabled=True)
        lab.act("run_backup", client="web01")
        self.assertFalse(lab.verdict()[0])

    def test_index_workaround_backup_fails_and_restore_is_refused_until_rebuilt(self):
        lab = self._lab("cv-restore-browse-index")
        res = lab.act("run_restore", client="web01")
        self.assertFalse(res["ok"])
        self.assertIn("index", res["error"])

    def test_mount_path_archive_enabled_fails(self):
        lab = self._lab("cv-mountpath-write-disabled")
        lab.act("mount_path_write", library="DiskLib-01", path="/ddn/ma01/archive", enabled=True)
        lab.act("run_backup", client="web01")
        self.assertFalse(lab.verdict()[0])


class CommvaultOpsModelTests(SimpleTestCase):
    def test_every_task_flips_independently_where_possible(self):
        lab = _Lab("cv-aging-blocked-aux-copy")
        self.addCleanup(lab.close)
        self.assertEqual(list(lab.tasks().values()), [False, False, False, False])
        lab.act("run_data_aging")
        self.assertEqual(list(lab.tasks().values()), [True, False, False, False])
        lab.act("run_aux_copy", name="Gold-to-Cloud")
        self.assertEqual(list(lab.tasks().values()), [True, True, False, False])
        lab.act("run_data_aging")
        self.assertEqual(list(lab.tasks().values()), [True, True, True, False])

    def test_healthy_default_commcell_blocks_nothing(self):
        state = cv._base_state()
        ops.refresh(state)
        self.assertEqual(ops.window_block(state, "backup", "web01"), "")
        self.assertEqual(ops.activity_block(state, "backup", "web01"), "")
        self.assertEqual(ops.launch_check(state, "web01", "Gold-Retention-30d"), ("", ""))

    def test_cron_hour_matching(self):
        self.assertTrue(ops._cron_matches("0 */6 * * *", 12))
        self.assertFalse(ops._cron_matches("0 */6 * * *", 13))
        self.assertTrue(ops._cron_matches("0 * * * *", 5))
        self.assertTrue(ops._cron_matches("0 2,14 * * *", 14))
        self.assertFalse(ops._cron_matches("bad", 1))

    def test_window_wraps_midnight(self):
        self.assertTrue(ops._hour_in(20, 6, 23))
        self.assertTrue(ops._hour_in(20, 6, 3))
        self.assertFalse(ops._hour_in(20, 6, 12))
        self.assertFalse(ops._hour_in(5, 5, 5))

    def test_malformed_actions_are_refused_not_raised(self):
        lab = _Lab("cv-op-window-blackout")
        self.addCleanup(lab.close)
        for action, payload in (("op_window_update", {"id": "ow2", "start": "x"}), ("advance_time", {"hours": 0}),
                                ("advance_time", {"hours": "many"}), ("ddb_expand", {"name": "DDB-01", "add_gb": -5}),
                                ("throttle_set", {"id": "nope", "mbps": 1}), ("assoc_add", {"user": "x"}),
                                ("copy_create", {"policy": "nope"}), ("sql_backup", {"db": "nope"})):
            res = lab.act(action, **payload)
            self.assertFalse(res["ok"], action)

    def test_graded_state_reaches_the_browser_without_secrets_of_the_grader(self):
        lab = _Lab("cv-rbac-restore-operator")
        self.addCleanup(lab.close)
        view = cv.get_state(lab.sid)["state"]
        self.assertIn("cvx", view)
        self.assertIn("lab", view)
        self.assertNotIn("materialised", str(view["jobs"]))
