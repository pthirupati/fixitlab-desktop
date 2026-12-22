"""State-based tests for the per-lab Commvault scenarios (apps/vmware_sim/commvault_labs.py).

Every lab must (1) fail in its starting state, (2) reject the plausible wrong shortcut with a
specific reason, (3) pass after the real fix, and (4) NOT be satisfied by another lab's fix —
the failure mode of the old template-clone labs, where a db01 backup passed nine unrelated labs.
"""
import uuid

from django.test import SimpleTestCase

from apps.vmware_sim import commvault_engine as cv
from apps.vmware_sim.commvault_labs import LABS


class _Lab:
    def __init__(self, slug):
        self.slug = slug
        self.sid = str(uuid.uuid4())
        cv.get_state(self.sid, slug)
        self.act("login")

    def act(self, action, **payload):
        return cv.apply_action(self.sid, action, payload)

    def settle(self, rounds=2):
        """Age unfinished jobs past the wall-clock threshold and advance the engine."""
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

    def verdict(self, slug=None):
        self.settle()
        return cv.validate_commvault_lab(self.sid, slug or self.slug)

    def done(self):
        return self.verdict()[0]

    def msg(self):
        return self.verdict()[1]

    def close(self):
        cv.drop_session(self.sid)


def _fix_client_offline(lab):
    lab.act("restart_client_services", client="db01")
    lab.act("run_backup", client="db01", type="Full")


def _fix_policy_disabled(lab):
    lab.act("enable_policy", name="Silver-Retention-7d")
    lab.act("run_backup", client="db01", type="Full")


def _fix_library_full(lab):
    lab.act("run_backup", client="db01", type="Full")
    lab.settle()
    lab.act("expand_library", name="DiskLib-01", add_gb=500)


def _fix_restore_corrupt(lab):
    good = [p for p in lab.state()["recovery_points"] if p["client"] == "web01" and not p.get("corrupt")]
    lab.act("run_restore", client="web01", recovery_point=good[0]["id"])


def _fix_retention_expired(lab):
    lab.act("set_retention", name="Gold-Retention-30d", retention_days=30)
    lab.act("run_restore", client="web01")


def _fix_secondary_copy(lab):
    lab.act("run_aux_copy", name="Gold-to-Cloud")
    lab.act("run_restore", client="web01", copy="CloudLib-S3")


def _fix_subclient_gap(lab):
    lab.act("create_subclient", client="app01", name="appdata", policy="Gold-Retention-30d",
            content=["/opt/app/data"])
    lab.act("run_backup", client="app01", type="Full")
    lab.settle()
    lab.act("run_restore", client="app01")


FIXES = {
    "cv-backup-client-offline": _fix_client_offline,
    "cv-backup-policy-disabled": _fix_policy_disabled,
    "cv-backup-library-full": _fix_library_full,
    "cv-restore-corrupt-latest": _fix_restore_corrupt,
    "cv-restore-retention-expired": _fix_retention_expired,
    "cv-restore-secondary-copy": _fix_secondary_copy,
    "cv-subclient-content-gap": _fix_subclient_gap,
}


class EveryLabIsCovered(SimpleTestCase):
    def test_every_registered_lab_has_a_fix_in_this_file(self):
        self.assertEqual(set(LABS), set(FIXES))


class StartingStateAndRealFix(SimpleTestCase):
    def test_each_lab_fails_at_start_and_passes_after_its_own_fix(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                lab = _Lab(slug)
                try:
                    self.assertFalse(lab.done(), f"{slug} must not pass before any action")
                    fix(lab)
                    ok, msg = lab.verdict()
                    self.assertTrue(ok, f"{slug}: {msg}")
                finally:
                    lab.close()

    def test_no_lab_is_satisfied_by_another_labs_fix(self):
        for slug in FIXES:
            for other, fix in FIXES.items():
                if other == slug:
                    continue
                with self.subTest(lab=slug, wrong_fix=other):
                    lab = _Lab(slug)
                    try:
                        fix(lab)
                        self.assertFalse(lab.done(), f"{other}'s fix must not pass {slug}: {lab.msg()}")
                    finally:
                        lab.close()


class ClientOffline(SimpleTestCase):
    def test_backup_before_services_fails_and_leaves_no_recovery_point(self):
        lab = _Lab("cv-backup-client-offline")
        try:
            self.assertEqual(lab.state()["clients"][1]["status"], "offline")
            lab.act("run_backup", client="db01")
            ok, msg = lab.verdict()
            self.assertFalse(ok)
            self.assertIn("still offline", msg)
            job = lab.state()["jobs"][0]
            self.assertEqual(job["status"], "failed")
            self.assertIn("Failed to connect", job["fail_reason"])
            self.assertFalse([p for p in lab.state()["recovery_points"] if p["client"] == "db01"])
        finally:
            lab.close()

    def test_services_alone_do_not_pass_and_health_is_not_protected(self):
        lab = _Lab("cv-backup-client-offline")
        try:
            lab.act("restart_client_services", client="db01")
            ok, msg = lab.verdict()
            self.assertFalse(ok)
            self.assertIn("no completed backup", msg)
            self.assertEqual(lab.state()["clients"][1]["backup_health"], "overdue")
        finally:
            lab.close()

    def test_restarting_an_online_client_is_rejected(self):
        lab = _Lab("cv-backup-client-offline")
        try:
            self.assertTrue(lab.act("restart_client_services", client="db01")["ok"])
            self.assertFalse(lab.act("restart_client_services", client="db01")["ok"])
        finally:
            lab.close()


class PolicyDisabled(SimpleTestCase):
    def test_backup_is_refused_while_policy_disabled(self):
        lab = _Lab("cv-backup-policy-disabled")
        try:
            result = lab.act("run_backup", client="db01")
            self.assertFalse(result["ok"])
            self.assertIn("disabled", result["error"])
            self.assertEqual([j for j in lab.state()["jobs"] if j["subclient"] == "default (db01)"], [])
        finally:
            lab.close()

    def test_enabling_policy_alone_is_not_enough(self):
        lab = _Lab("cv-backup-policy-disabled")
        try:
            lab.act("enable_policy", name="Silver-Retention-7d")
            ok, msg = lab.verdict()
            self.assertFalse(ok)
            self.assertIn("no completed backup", msg)
        finally:
            lab.close()


class LibraryFull(SimpleTestCase):
    def test_job_waits_with_reason_and_does_not_complete_on_time_alone(self):
        lab = _Lab("cv-backup-library-full")
        try:
            lab.act("run_backup", client="db01")
            lab.settle(rounds=3)
            job = lab.state()["jobs"][0]
            self.assertEqual(job["status"], "waiting")
            self.assertIn("DiskLib-01", job["wait_reason"])
            self.assertIn("still waiting", lab.msg())
        finally:
            lab.close()

    def test_waiting_job_resumes_and_consumes_library_space_after_expansion(self):
        lab = _Lab("cv-backup-library-full")
        try:
            lab.act("run_backup", client="db01")
            lab.settle()
            before = next(l for l in lab.state()["libraries"] if l["name"] == "DiskLib-01")["used_gb"]
            lab.act("expand_library", name="DiskLib-01", add_gb=500)
            self.assertTrue(lab.done(), lab.msg())
            after = next(l for l in lab.state()["libraries"] if l["name"] == "DiskLib-01")["used_gb"]
            self.assertGreater(after, before)
        finally:
            lab.close()

    def test_expand_library_validates_input(self):
        lab = _Lab("cv-backup-library-full")
        try:
            self.assertFalse(lab.act("expand_library", name="nope", add_gb=10)["ok"])
            self.assertFalse(lab.act("expand_library", name="DiskLib-01", add_gb=0)["ok"])
            self.assertFalse(lab.act("expand_library", name="DiskLib-01", add_gb="x")["ok"])
        finally:
            lab.close()


class RestoreLabs(SimpleTestCase):
    def test_restoring_latest_fails_verification_on_the_corrupt_point(self):
        lab = _Lab("cv-restore-corrupt-latest")
        try:
            lab.act("run_restore", client="web01")
            ok, msg = lab.verdict()
            self.assertFalse(ok)
            self.assertIn("did not verify", msg)
        finally:
            lab.close()

    def test_expired_points_are_refused_until_retention_is_fixed(self):
        lab = _Lab("cv-restore-retention-expired")
        try:
            result = lab.act("run_restore", client="web01")
            self.assertFalse(result["ok"])
            self.assertIn("expired", result["error"])
        finally:
            lab.close()

    def test_retention_below_policy_requirement_does_not_pass(self):
        lab = _Lab("cv-restore-retention-expired")
        try:
            lab.act("set_retention", name="Gold-Retention-30d", retention_days=14)
            lab.act("run_restore", client="web01")
            ok, msg = lab.verdict()
            self.assertFalse(ok)
            self.assertIn("requires 30", msg)
        finally:
            lab.close()

    def test_restore_from_cloud_copy_before_aux_copy_is_refused(self):
        lab = _Lab("cv-restore-secondary-copy")
        try:
            result = lab.act("run_restore", client="web01", copy="CloudLib-S3")
            self.assertFalse(result["ok"])
            self.assertIn("CloudLib-S3", result["error"])
        finally:
            lab.close()

    def test_restoring_from_primary_does_not_satisfy_the_dr_runbook(self):
        lab = _Lab("cv-restore-secondary-copy")
        try:
            lab.act("run_aux_copy", name="Gold-to-Cloud")
            lab.act("run_restore", client="web01")
            ok, msg = lab.verdict()
            self.assertFalse(ok)
            self.assertIn("requires CloudLib-S3", msg)
        finally:
            lab.close()


class SubclientContentGap(SimpleTestCase):
    def test_backup_without_a_subclient_is_rejected(self):
        lab = _Lab("cv-subclient-content-gap")
        try:
            result = lab.act("run_backup", client="app01")
            self.assertFalse(result["ok"])
            self.assertIn("no subclient", result["error"])
        finally:
            lab.close()

    def test_subclient_with_wrong_content_never_protects_the_app_data(self):
        lab = _Lab("cv-subclient-content-gap")
        try:
            lab.act("create_subclient", client="app01", name="wrong", policy="Gold-Retention-30d", content=["/data"])
            lab.act("run_backup", client="app01")
            lab.settle()
            lab.act("run_restore", client="app01")
            ok, msg = lab.verdict()
            self.assertFalse(ok)
            self.assertIn("/opt/app/data", msg)
        finally:
            lab.close()


class EngineBehaviourFixes(SimpleTestCase):
    def test_backup_health_changes_only_when_the_job_completes(self):
        sid = str(uuid.uuid4())
        try:
            cv.get_state(sid, "")
            cv.apply_action(sid, "login", {})
            self.assertEqual(cv._find_client(cv._load(sid)["state"], "db01")["backup_health"], "overdue")
            cv.apply_action(sid, "run_backup", {"client": "db01"})
            self.assertEqual(cv._find_client(cv._load(sid)["state"], "db01")["backup_health"], "overdue")
            entry = cv._load(sid)
            entry["state"]["jobs"][0]["started_ts"] -= 60
            cv._advance_jobs(entry["state"])
            cv._save(sid, entry)
            self.assertEqual(cv._find_client(cv._load(sid)["state"], "db01")["backup_health"], "protected")
        finally:
            cv.drop_session(sid)

    def test_legacy_slug_substring_presets_still_resolve_for_unregistered_labs(self):
        sid = str(uuid.uuid4())
        try:
            cv.get_state(sid, "commvault-backup-overdue")
            self.assertEqual(cv._load(sid)["state"]["broken"], {"overdue_client": "db01"})
        finally:
            cv.drop_session(sid)
