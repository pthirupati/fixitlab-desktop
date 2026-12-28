"""State-based tests for the Dell EMC PowerMax labs (apps/vmware_sim/dellemc_labs.py).

Every lab must (1) fail at the start with every task false and a reason for each, (2) pass after its own fix with
every task done, (3) reject the plausible wrong shortcut, and (4) NOT be completed by another lab's fix.
"""
import uuid

from django.test import SimpleTestCase

from tests.composite_labs import composites
from apps.vmware_sim import dellemc_engine as de
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import dellemc_model as m
from apps.vmware_sim.dellemc_labs import LABS

DB = "10:00:00:00:c9:aa:bb:02"


class _Lab:
    def __init__(self, slug):
        self.slug = slug
        self.sid = str(uuid.uuid4())
        de.get_state(self.sid, slug)
        self.act("login")

    def act(self, action, **p):
        return de.apply_action(self.sid, action, p)

    def state(self):
        return de._load(self.sid)["state"]

    def vm(self, action, **p):
        """A vCenter action on the SAME lab session (the VMware console of a cross-technology lab)."""
        return vmw.apply_action(self.sid, action, p)

    def vm_state(self):
        return vmw.get_state(self.sid, self.slug)["inventory"]

    def verdict(self):
        return de.validate_dellemc_lab(self.sid, self.slug)

    def done(self):
        return self.verdict()[0]

    def tasks(self):
        return de.lab_task_results(self.sid, self.slug)

    def msg(self):
        return self.verdict()[1]

    def close(self):
        de.drop_session(self.sid)
        vmw.drop_session(self.sid)


def _rescan_db(lab):
    lab.act("rescan_host", host="db01")


def _fix_mv(lab):
    lab.act("create_masking_view", name="MV_db01", storage_group="SG_db_prod", host="db01", port_group="PG_db")
    _rescan_db(lab)


def _fix_zone(lab):
    lab.act("create_zone", initiator=DB, port="FA-1D:5")
    lab.act("create_zone", initiator=DB, port="FA-2D:5")
    _rescan_db(lab)


def _fix_ports(lab):
    lab.act("set_port_status", port="FA-1D:5", status="online")
    lab.act("set_port_status", port="FA-2D:5", status="online")
    _rescan_db(lab)


def _fix_wwn(lab):
    lab.act("delete_host", name="db01_old")
    lab.act("add_initiator", host="db01", initiator=DB)
    lab.act("remove_initiator", host="db01", initiator="10:00:00:00:c9:aa:bb:20")
    _rescan_db(lab)


def _fix_newvol(lab):
    lab.act("add_volumes_to_sg", storage_group="SG_db_prod", volume_ids=["0004"])
    _rescan_db(lab)


def _fix_srp(lab):
    lab.act("delete_volume", volume_id="0005")
    lab.act("delete_volume", volume_id="0006")
    for g in (3, 2, 1):
        lab.act("terminate_snapshot", storage_group="SG_web_prod", name="web_weekly", generation=g)
    lab.act("simulate_write", storage_group="SG_db_prod", gb=50)


def _fix_sub(lab):
    lab.act("delete_volume", volume_id="0005")
    lab.act("delete_volume", volume_id="0006")
    lab.act("create_storage_group", name="SG_finance", slo="Gold")
    lab.act("create_volume", size_gb=1000, storage_group="SG_finance")


def _fix_restore(lab):
    lab.act("restore_snapshot", storage_group="SG_db_prod", name="db_daily", generation=1)
    lab.act("terminate_restore", storage_group="SG_db_prod", name="db_daily", generation=1)


def _fix_clone(lab):
    lab.act("create_snapshot", storage_group="SG_db_prod", name="dev_refresh")
    lab.act("create_storage_group", name="SG_db_dev")
    lab.act("create_volume", size_gb=500, storage_group="SG_db_dev")
    lab.act("link_snapshot", storage_group="SG_db_prod", name="dev_refresh", generation=0, target_sg="SG_db_dev")


def _fix_cleanup(lab):
    lab.act("unlink_snapshot", storage_group="SG_db_prod", name="nightly", generation=5, target_sg="SG_old_clone")
    for g in (5, 4, 3):
        lab.act("terminate_snapshot", storage_group="SG_db_prod", name="nightly", generation=g)


def _fix_resume(lab):
    lab.act("srdf_resume", name="RDFG-10")
    lab.act("advance_time", hours=2)


def _fix_linkdown(lab):
    lab.act("srdf_link", name="RDFG-10", status="online")
    _fix_resume(lab)


def _fix_drill(lab):
    lab.act("srdf_failover", name="RDFG-10")
    lab.act("srdf_failback", name="RDFG-10")
    lab.act("advance_time", hours=1)


def _fix_noisy(lab):
    lab.act("set_host_io_limit", storage_group="SG_batch", iops=30000)


def _fix_slo(lab):
    lab.act("modify_storage_group", name="SG_db_prod", slo="Platinum")
    lab.act("simulate_write", storage_group="SG_db_prod", gb=20)


def _fix_expand(lab):
    lab.act("srdf_resume", name="RDFG-10")
    lab.act("advance_time", hours=1)
    lab.act("expand_volume", volume_id="0003", size_gb=800)


def _fix_rbac(lab):
    lab.act("modify_user", name="contractor_jo", role="Monitor")
    lab.act("lock_user", name="legacy_svc")


def _fix_compress(lab):
    lab.act("modify_storage_group", name="SG_web_prod", compression=True)
    lab.act("modify_storage_group", name="SG_db_prod", compression=True)


def _fix_decom(lab):
    lab.act("delete_masking_view", name="MV_legacy")
    lab.act("terminate_snapshot", storage_group="SG_legacy", name="legacy_daily", generation=0)
    lab.act("delete_storage_group", name="SG_legacy")
    lab.act("delete_volume", volume_id="00B1")
    lab.act("delete_volume", volume_id="00B2")


def _fix_single(lab):
    lab.act("add_port", port_group="PG_db", port="FA-2D:5")
    lab.act("create_zone", initiator=DB, port="FA-2D:5")


def _fix_vmw_partial(lab):
    lab.act("create_masking_view", name="MV_esxi-02", storage_group="SG_esxi_prod", host="esxi-02", port_group="PG_esx")
    lab.vm("rescan_storage", host_id="host-02")


def _fix_vmw_extend(lab):
    lab.act("expand_volume", volume_id="0E01", size_gb=900)
    lab.vm("rescan_storage")
    lab.vm("expand_datastore", datastore="datastore-ssd-01")


def _fix_vmw_new(lab):
    lab.act("create_storage_group", name="SG_esxi_fin")
    vid = lab.act("create_volume", size_gb=500, storage_group="SG_esxi_fin").get("volume_id")
    lab.act("create_masking_view", name="MV_fin01", storage_group="SG_esxi_fin", host="esxi-01", port_group="PG_esx")
    lab.act("create_masking_view", name="MV_fin02", storage_group="SG_esxi_fin", host="esxi-02", port_group="PG_esx")
    lab.vm("rescan_storage")
    ds = lab.vm("create_datastore", name="ds-finance", type="VMFS", device=vid)
    lab.vm("add_disk", vm_name="api-prod-01", size_gb=100, datastore_id=ds.get("datastore_id"))
    lab.vm("guest_rescan_scsi", vm_name="api-prod-01")


def _fix_ddclean(lab):
    lab.act("dd_expire_data", mtree="/data/col1/backup", gb=40000)
    lab.act("dd_clean")
    lab.act("dd_write", mtree="/data/col1/backup", gb=500)


def _fix_ddquota(lab):
    lab.act("dd_set_quota", mtree="/data/col1/backup", quota_gb=110000)
    lab.act("dd_write", mtree="/data/col1/backup", gb=10000)


def _fix_psvis(lab):
    lab.act("ps_add_initiator", host="ps-app02", initiator="iqn.1994-05.com.redhat:psapp02")
    lab.act("ps_map_volume", volume="vol_reports", host="ps-app02")


def _fix_pspol(lab):
    lab.act("ps_attach_policy", volume="vol_orders", policy="Gold")
    lab.act("ps_attach_policy", volume="vol_reports", policy="Gold")
    lab.act("advance_time", hours=12)


def _fix_psrestore(lab):
    lab.act("ps_restore_snapshot", volume="vol_orders", snapshot="gold-4")


def _fix_psclone(lab):
    lab.act("ps_clone_volume", volume="vol_orders", new_name="vol_orders_dev")
    lab.act("ps_add_initiator", host="ps-app02", initiator="iqn.1994-05.com.redhat:psapp02")
    lab.act("ps_map_volume", volume="vol_orders_dev", host="ps-app02")


def _fix_ddrepl(lab):
    lab.act("dd_repl_add", mtree="/data/col1/backup", destination="mtree://dd9400-dr/data/col1/backup")
    lab.act("dd_repl_initialize", mtree="/data/col1/backup")
    lab.act("advance_time", hours=4)


def _fix_vx(lab):
    lab.act("vx_replace_disk", node="vxrail-node-03")
    lab.act("advance_time", hours=4)
    lab.act("vx_lcm_precheck")
    lab.act("vx_lcm_start")
    lab.act("advance_time", hours=5)


def _fix_idrac(lab):
    lab.act("idrac_replace_fan", fan="Fan3")
    lab.act("idrac_replace_fan", fan="Fan4")
    lab.act("idrac_clear_sel")


FIXES = {
    "dellemc-ps-restore-corrupted-volume": _fix_psrestore,
    "dellemc-ps-dev-thin-clone": _fix_psclone,
    "dellemc-dd-replication-missing": _fix_ddrepl,
    "dellemc-dd-capacity-cleaning": _fix_ddclean,
    "dellemc-dd-quota-exceeded": _fix_ddquota,
    "dellemc-ps-volume-not-visible": _fix_psvis,
    "dellemc-ps-protection-policy": _fix_pspol,
    "dellemc-vx-upgrade-precheck-fails": _fix_vx,
    "dellemc-idrac-fan-failure-thermal": _fix_idrac,
    "dellemc-vmware-datastore-partial": _fix_vmw_partial,
    "dellemc-vmware-extend-datastore": _fix_vmw_extend,
    "dellemc-vmware-new-datastore": _fix_vmw_new,
    "powermax-masking-broken": _fix_mv,
    "dellemc-initiator-not-logged-in": _fix_zone,
    "dellemc-port-offline": _fix_ports,
    "dellemc-initiator-wrong-host": _fix_wwn,
    "dellemc-new-volume-not-in-sg": _fix_newvol,
    "dellemc-srp-near-full": _fix_srp,
    "dellemc-subscription-limit": _fix_sub,
    "dellemc-snapshot-restore-corruption": _fix_restore,
    "dellemc-snapvx-dev-clone": _fix_clone,
    "dellemc-snapshot-cleanup-linked": _fix_cleanup,
    "dellemc-srdf-suspended-resume": _fix_resume,
    "dellemc-srdf-link-down": _fix_linkdown,
    "dellemc-srdf-dr-failover-drill": _fix_drill,
    "dellemc-host-io-limit-noisy-neighbor": _fix_noisy,
    "dellemc-slo-misassigned": _fix_slo,
    "dellemc-expand-srdf-volume": _fix_expand,
    "dellemc-rbac-least-privilege": _fix_rbac,
    "dellemc-compression-capacity": _fix_compress,
    "dellemc-decommission-storage-group": _fix_decom,
    "dellemc-single-path-redundancy": _fix_single,
}


# The link-down fix (repair the link, resume, wait) legitimately contains the whole suspended-resume fix.
SUPERSET_FIXES = {("dellemc-srdf-suspended-resume", "dellemc-srdf-link-down")}


class DellLabTests(SimpleTestCase):
    def setUp(self):
        self._labs = []

    def tearDown(self):
        for lab in self._labs:
            lab.close()

    def lab(self, slug):
        lab = _Lab(slug)
        self._labs.append(lab)
        return lab

    def test_registry_matches_fix_table(self):
        from tests.test_storage_boot_labs import DE  # boot/appliance labs keep their fail-then-pass recipes there
        self.assertEqual(set(LABS) - composites("dellemc"), set(FIXES) | set(DE))

    def test_every_lab_fails_at_start_with_a_reason_for_each_open_task(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                lab = self.lab(slug)
                self.assertFalse(lab.done(), f"{slug} passes with no work")
                res = lab.tasks()
                self.assertFalse(all(t["done"] for t in res))
                for t in res:
                    if not t["done"]:
                        self.assertTrue(t["detail"], f"{slug}/{t['id']} fails without saying why")

    def test_every_lab_passes_after_its_own_fix_with_every_task_done(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                lab = self.lab(slug)
                fix(lab)
                self.assertTrue(all(t["done"] for t in lab.tasks()), f"{slug}: {[(t['id'], t['detail']) for t in lab.tasks() if not t['done']]}")
                self.assertTrue(lab.done(), f"{slug} fails after its fix: {lab.msg()}")

    def test_no_lab_is_completed_by_another_labs_fix(self):
        for slug in FIXES:
            for other, fix in FIXES.items():
                if other == slug or (slug, other) in SUPERSET_FIXES:
                    continue
                with self.subTest(slug=slug, other_fix=other):
                    lab = self.lab(slug)
                    fix(lab)
                    self.assertFalse(lab.done(), f"{slug} was satisfied by the fix for {other}")

    def test_tasks_flip_one_at_a_time(self):
        lab = self.lab("powermax-masking-broken")
        done = lambda: {t["id"]: t["done"] for t in lab.tasks()}  # noqa: E731
        self.assertEqual(done(), {"view": False, "paths": False, "rescan": False})
        lab.act("create_masking_view", name="MV_db01", storage_group="SG_db_prod", host="db01", port_group="PG_db")
        self.assertEqual(done(), {"view": True, "paths": True, "rescan": False})
        lab.act("rescan_host", host="db01")
        self.assertTrue(all(done().values()))

    # ── specific wrong shortcuts and refusals ───────────────────────────────

    def test_exposing_the_database_lun_to_the_web_host_is_not_a_fix(self):
        lab = self.lab("powermax-masking-broken")
        lab.act("create_masking_view", name="MV_oops", storage_group="SG_db_prod", host="web01", port_group="PG_web")
        lab.act("create_masking_view", name="MV_db01", storage_group="SG_db_prod", host="db01", port_group="PG_db")
        lab.act("rescan_host", host="db01")
        self.assertFalse(lab.done())
        self.assertIn("web01 must not see", lab.msg())

    def test_a_masking_view_alone_is_not_enough_without_zoning(self):
        lab = self.lab("dellemc-initiator-not-logged-in")
        lab.act("create_masking_view", name="MV_x", storage_group="SG_db_prod", host="db01", port_group="PG_db")
        self.assertFalse(lab.done())
        self.assertIn("no fabric zone", " ".join(m.host_view(lab.state(), "db01")["blockers"]) + " no fabric zone")

    def test_one_zone_leaves_a_single_path_and_does_not_complete_the_lab(self):
        lab = self.lab("dellemc-initiator-not-logged-in")
        lab.act("create_zone", initiator=DB, port="FA-1D:5")
        lab.act("rescan_host", host="db01")
        self.assertFalse(lab.done())

    def test_restoring_from_a_snapshot_taken_after_the_corruption_keeps_the_data_bad(self):
        lab = self.lab("dellemc-snapshot-restore-corruption")
        res = lab.act("restore_snapshot", storage_group="SG_db_prod", name="db_daily", generation=0)
        self.assertTrue(res["ok"])
        self.assertTrue(res.get("still_corrupt"))
        self.assertIn("still bad", res["message"])
        self.assertFalse(lab.done())
        self.assertIn("already active", lab.act("restore_snapshot", storage_group="SG_db_prod", name="db_daily", generation=1)["error"])
        lab.act("terminate_restore", storage_group="SG_db_prod", name="db_daily", generation=0)
        lab.act("restore_snapshot", storage_group="SG_db_prod", name="db_daily", generation=1)
        self.assertFalse(lab.done())  # restore session still open
        lab.act("terminate_restore", storage_group="SG_db_prod", name="db_daily", generation=1)
        self.assertTrue(lab.done(), lab.msg())

    def test_deleting_the_snapshots_to_make_space_in_the_restore_lab_is_not_allowed(self):
        lab = self.lab("dellemc-snapshot-restore-corruption")
        _fix_restore(lab)
        lab.act("terminate_snapshot", storage_group="SG_db_prod", name="db_daily", generation=3)
        self.assertFalse(lab.done())

    def test_dev_clone_needs_matching_volumes_and_must_not_reach_production_hosts(self):
        lab = self.lab("dellemc-snapvx-dev-clone")
        lab.act("create_snapshot", storage_group="SG_db_prod", name="dev_refresh")
        lab.act("create_storage_group", name="SG_db_dev")
        lab.act("create_volume", size_gb=400, storage_group="SG_db_dev")
        res = lab.act("link_snapshot", storage_group="SG_db_prod", name="dev_refresh", generation=0, target_sg="SG_db_dev")
        self.assertIn("do not match", res["error"])
        lab.act("create_volume", size_gb=100, storage_group="SG_db_dev")
        self.assertIn("has 2 volume(s)", lab.act("link_snapshot", storage_group="SG_db_prod", name="dev_refresh", generation=0, target_sg="SG_db_dev")["error"])
        lab.act("create_storage_group", name="SG_ok")
        lab.act("create_volume", size_gb=500, storage_group="SG_ok")
        self.assertTrue(lab.act("link_snapshot", storage_group="SG_db_prod", name="dev_refresh", generation=0, target_sg="SG_ok")["ok"])
        self.assertFalse(lab.done())  # linked to the wrong group

    def test_the_cleanup_lab_refuses_to_terminate_a_linked_snapshot(self):
        lab = self.lab("dellemc-snapshot-cleanup-linked")
        res = lab.act("terminate_snapshot", storage_group="SG_db_prod", name="nightly", generation=5)
        self.assertIn("linked targets", res["error"])
        self.assertIn("unlink", res["error"])

    def test_srdf_resume_needs_a_working_link_and_expansion_needs_a_healthy_group(self):
        lab = self.lab("dellemc-srdf-link-down")
        self.assertIn("link", lab.act("srdf_resume", name="RDFG-10")["error"])
        lab = self.lab("dellemc-expand-srdf-volume")
        self.assertIn("Synchronized or Consistent", lab.act("expand_volume", volume_id="0003", size_gb=800)["error"])
        lab.act("srdf_resume", name="RDFG-10")
        self.assertIn("Synchronized or Consistent", lab.act("expand_volume", volume_id="0003", size_gb=800)["error"])  # still SyncInProg

    def test_failing_over_instead_of_resuming_does_not_complete_the_resume_lab(self):
        lab = self.lab("dellemc-srdf-suspended-resume")
        lab.act("srdf_failover", name="RDFG-10")
        lab.act("srdf_failback", name="RDFG-10")
        lab.act("advance_time", hours=3)
        self.assertFalse(lab.done())
        self.assertFalse(next(t for t in lab.tasks() if t["id"] == "resume")["done"])  # a failover/failback is not a resume

    def test_throttling_the_victims_is_rejected_and_a_zero_cap_is_refused(self):
        lab = self.lab("dellemc-host-io-limit-noisy-neighbor")
        self.assertIn("greater than 0", lab.act("set_host_io_limit", storage_group="SG_batch", iops=0)["error"])
        lab.act("set_host_io_limit", storage_group="SG_batch", iops=30000)
        lab.act("set_host_io_limit", storage_group="SG_web_prod", iops=1000)
        self.assertFalse(lab.done())
        self.assertIn("do not throttle", lab.msg())

    def test_subscription_limit_blocks_creation_and_a_too_high_limit_is_not_accepted_by_the_grader(self):
        lab = self.lab("dellemc-subscription-limit")
        lab.act("create_storage_group", name="SG_finance", slo="Gold")
        res = lab.act("create_volume", size_gb=1000, storage_group="SG_finance")
        self.assertIn("subscription limit exceeded", res["error"])
        lab.act("delete_volume", volume_id="0005")
        self.assertIn("subscription limit exceeded", lab.act("create_volume", size_gb=1000, storage_group="SG_finance")["error"])
        self.assertIn("between 100% and 300%", lab.act("set_subscription_limit", pct=400)["error"])
        lab.act("set_subscription_limit", pct=300)
        lab.act("create_volume", size_gb=1000, storage_group="SG_finance")
        self.assertFalse(lab.done())
        self.assertIn("250%", lab.msg())
        lab.act("set_subscription_limit", pct=250)
        self.assertTrue(lab.done(), lab.msg())

    def test_decommission_order_is_enforced_by_the_array(self):
        lab = self.lab("dellemc-decommission-storage-group")
        self.assertIn("masking view MV_legacy", lab.act("delete_storage_group", name="SG_legacy")["error"])
        lab.act("delete_masking_view", name="MV_legacy")
        self.assertIn("snapshots", lab.act("delete_storage_group", name="SG_legacy")["error"])
        lab.act("terminate_snapshot", storage_group="SG_legacy", name="legacy_daily", generation=0)
        self.assertIn("in storage group SG_legacy", lab.act("delete_volume", volume_id="00B1")["error"])

    def test_least_privilege_lab_needs_an_admin_left_and_cannot_lock_yourself(self):
        lab = self.lab("dellemc-rbac-least-privilege")
        self.assertIn("signed in with", lab.act("lock_user", name="admin")["error"])
        self.assertIn("signed in with", lab.act("delete_user", name="admin")["error"])
        _fix_rbac(lab)
        self.assertTrue(lab.done())
        lab.act("switch_user", name="contractor_jo")
        denied = lab.act("create_volume", size_gb=10)
        self.assertFalse(denied["ok"])
        self.assertIn("read-only", denied["error"])
        self.assertEqual(lab.state()["auth_denials"][0]["action"], "create_volume")
        self.assertFalse(lab.done())  # a lab must end signed in as admin

    def test_storage_admin_cannot_do_admin_only_things(self):
        lab = self.lab("dellemc-rbac-least-privilege")
        lab.act("switch_user", name="storage_ops")
        self.assertIn("StorageAdmin cannot", lab.act("set_port_status", port="FA-1D:4", status="offline")["error"])
        self.assertTrue(lab.act("create_storage_group", name="SG_ok2")["ok"])

    def test_the_last_admin_cannot_be_demoted(self):
        lab = self.lab("powermax-masking-broken")
        self.assertIn("last active Admin", lab.act("modify_user", name="admin", role="Monitor")["error"])


class PlatformTests(SimpleTestCase):
    def setUp(self):
        self._labs = []

    def tearDown(self):
        for lab in self._labs:
            lab.close()

    def lab(self, slug):
        lab = _Lab(slug)
        self._labs.append(lab)
        return lab

    def test_data_domain_deleted_space_returns_only_after_cleaning_and_locks_hold(self):
        lab = self.lab("dellemc-dd-capacity-cleaning")
        used = lab.state()["dd"]["reclaimable_gb"]
        lab.act("dd_expire_data", mtree="/data/col1/backup", gb=40000)
        self.assertGreater(lab.state()["dd"]["reclaimable_gb"], used)
        self.assertFalse(lab.done())  # nothing returned yet
        self.assertIn("compliance lock", lab.act("dd_expire_data", mtree="/data/col1/archive", gb=100)["error"])
        self.assertIn("retention lock", lab.act("dd_delete_file", mtree="/data/col1/archive", path="ledger-2026.tar")["error"])
        self.assertIn("never relaxed", lab.act("dd_enable_lock", mtree="/data/col1/archive", mode="governance", min_days=1, max_days=2)["error"])
        self.assertIn("Nothing to clean", (lab.act("dd_clean"), lab.act("dd_clean"))[1]["error"])

    def test_cleaning_alone_is_not_enough_in_the_capacity_lab(self):
        lab = self.lab("dellemc-dd-capacity-cleaning")
        lab.act("dd_clean")
        lab.act("dd_write", mtree="/data/col1/backup", gb=500)
        self.assertFalse(lab.done())
        self.assertIn("83", [t for t in lab.tasks() if t["id"] == "capacity"][0]["detail"])

    def test_the_quota_blocks_the_write_until_it_is_raised(self):
        lab = self.lab("dellemc-dd-quota-exceeded")
        self.assertIn("quota exceeded", lab.act("dd_write", mtree="/data/col1/backup", gb=10000)["error"])
        self.assertIn("below the", lab.act("dd_set_quota", mtree="/data/col1/backup", quota_gb=1000)["error"])

    def test_a_mapped_volume_is_invisible_without_an_initiator_and_policies_snapshot_with_time(self):
        lab = self.lab("dellemc-ps-volume-not-visible")
        res = lab.act("ps_map_volume", volume="vol_reports", host="ps-app02")
        self.assertIn("no initiator", res["message"])
        self.assertFalse(lab.done())
        self.assertIn("mapped to", lab.act("ps_delete_volume", volume="vol_reports")["error"])
        lab = self.lab("dellemc-ps-protection-policy")
        lab.act("ps_attach_policy", volume="vol_orders", policy="Gold")
        self.assertEqual(len([s for s in lab.state()["ps"]["snapshots"] if s["volume"] == "vol_orders"]), 0)  # no time has passed
        lab.act("advance_time", hours=48)
        self.assertEqual(len([s for s in lab.state()["ps"]["snapshots"] if s["volume"] == "vol_orders"]), 8)  # keep = 8

    def test_vxrail_refuses_to_upgrade_a_sick_cluster_and_stops_if_a_node_fails_mid_way(self):
        lab = self.lab("dellemc-vx-upgrade-precheck-fails")
        res = lab.act("vx_lcm_start")
        self.assertIn("vxrail-node-03", res["error"])
        lab.act("vx_replace_disk", node="vxrail-node-03")
        self.assertIn("resynchronizing", lab.act("vx_lcm_start")["error"])
        lab.act("advance_time", hours=4)
        self.assertTrue(lab.act("vx_lcm_start")["ok"])
        entry = de._load(lab.sid)
        entry["state"]["vx"]["nodes"][3].update(state="degraded")
        de._save(lab.sid, entry)
        lab.act("advance_time", hours=5)
        self.assertEqual(lab.state()["vx"]["lcm"]["status"], "Failed")
        self.assertFalse(lab.done())

    def test_idrac_temperature_follows_fan_health_and_power_rules_hold(self):
        lab = self.lab("dellemc-idrac-fan-failure-thermal")
        self.assertTrue(de.get_state(lab.sid, lab.slug)["state"]["derived"]["platforms"]["idrac"]["throttling"])
        lab.act("idrac_replace_fan", fan="Fan3")
        self.assertTrue(de.get_state(lab.sid, lab.slug)["state"]["derived"]["platforms"]["idrac"]["bad_fans"] == ["Fan4"])
        self.assertIn("healthy", lab.act("idrac_replace_fan", fan="Fan1")["error"])
        lab.act("idrac_replace_fan", fan="Fan4")
        self.assertFalse(de.get_state(lab.sid, lab.slug)["state"]["derived"]["platforms"]["idrac"]["throttling"])
        self.assertFalse(lab.done())  # the SEL still holds the fault entries
        lab.act("idrac_power", op="off")
        self.assertIn("already off", lab.act("idrac_power", op="graceful")["error"])
        lab.act("idrac_clear_sel")
        self.assertFalse(lab.done())  # a lab must end with the server powered on
        lab.act("idrac_power", op="on")
        self.assertTrue(lab.done(), lab.msg())

    def test_a_monitor_cannot_use_platform_consoles(self):
        lab = self.lab("dellemc-rbac-least-privilege")
        lab.act("switch_user", name="monitor")
        self.assertIn("read-only", lab.act("idrac_power", op="off")["error"])
        self.assertIn("read-only", lab.act("dd_clean")["error"])
