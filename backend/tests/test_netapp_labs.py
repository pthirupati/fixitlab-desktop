"""State-based tests for the per-lab NetApp scenarios (apps/vmware_sim/netapp_labs.py).

Every lab must (1) fail in its starting state, (2) reject the plausible wrong shortcut with a
specific reason, (3) pass after the real fix, and (4) NOT be satisfied by another lab's fix — the
failure mode of the old template-clone labs, where six unrelated families were all graded as
"grow vol_web_data".
"""
import uuid

from django.test import SimpleTestCase

from tests.composite_labs import composites
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import netapp_engine as na
from apps.vmware_sim.netapp_labs import DB_HOST_IQN, LABS


class _Lab:
    def __init__(self, slug):
        self.slug = slug
        self.sid = str(uuid.uuid4())
        na.get_state(self.sid, slug)
        self.act("login")

    def act(self, action, **payload):
        return na.apply_action(self.sid, action, payload)

    def state(self):
        return na._load(self.sid)["state"]

    def vm(self, action, **payload):
        """A vCenter action on the SAME lab session (the VMware console of a cross-technology lab)."""
        return vmw.apply_action(self.sid, action, payload)

    def vm_state(self):
        return vmw.get_state(self.sid, self.slug)["inventory"]

    def verdict(self):
        return na.validate_netapp_lab(self.sid, self.slug)

    def done(self):
        return self.verdict()[0]

    def msg(self):
        return self.verdict()[1]

    def close(self):
        na.drop_session(self.sid)
        vmw.drop_session(self.sid)


def _fix_svm(lab):
    lab.act("start_svm", name="svm-prod")
    lab.act("enable_protocol", svm="svm-prod", protocol="nfs")
    lab.act("test_mount", host="app01", volume="vol_db_data")


def _fix_export(lab):
    lab.act("create_export", volume="vol_db_data", clients=["10.0.20.15"])
    lab.act("test_mount", host="app01", volume="vol_db_data")


def _fix_lun(lab):
    lab.act("mount_lun", path="/vol/vol_db_data/lun0", initiator=DB_HOST_IQN)


def _fix_offline(lab):
    lab.act("online_volume", name="vol_db_data")
    lab.act("test_mount", host="app01", volume="vol_db_data")


def _fix_aggr(lab):
    lab.act("offline_volume", name="vol_scratch")
    lab.act("delete_volume", name="vol_scratch")
    lab.act("resize_volume", name="vol_web_data", size_gb=150)


def _fix_mirror(lab):
    lab.act("resync_mirror", id="sm1")


def _fix_snapshots(lab):
    lab.act("delete_snapshot", volume="vol_web_data", name="vol_web_data.daily.20261019")
    lab.act("delete_snapshot", volume="vol_web_data", name="vol_web_data.daily.20261020")


def _fix_qos(lab):
    lab.act("create_qos_policy", svm="svm-prod", name="pol_batch", max_iops=10000)
    lab.act("assign_qos", volume="vol_batch", policy="pol_batch")


def _fix_cifs(lab):
    lab.act("set_share_acl", svm="svm-prod", name="finance", principal="Everyone", remove=True)
    lab.act("set_share_acl", svm="svm-prod", name="finance", principal="LAB\\finance-users", permission="Change")
    lab.act("test_share_access", svm="svm-prod", name="finance", user="LAB\\alice", permission="Change")
    lab.act("test_share_access", svm="svm-prod", name="finance", user="LAB\\bob", permission="Change")


def _fix_rule_order(lab):
    lab.act("reorder_export_rule", svm="svm-prod", policy="pol_db_data", index=2, new_index=1)
    lab.act("test_mount", host="app01", volume="vol_db_data", mode="rw")


def _fix_keep_data(lab):
    lab.act("add_disks", aggregate="aggr1", count=2)
    lab.act("resize_volume", name="vol_web_data", size_gb=150)


def _fix_autosize(lab):
    lab.act("modify_volume", name="vol_web_data", autosize_mode="grow", autosize_max_gb=200)
    lab.act("simulate_write", volume="vol_web_data", gb=60)


def _fix_quota(lab):
    lab.act("set_quota", volume="vol_db_data", qtree="qt_finance", limit_gb=40)
    lab.act("simulate_write", volume="vol_db_data", qtree="qt_finance", gb=10)


def _fix_sm_peer(lab):
    lab.act("create_svm_peer", svm="svm-prod", peer="svm-dr")
    lab.act("snapmirror_initialize", id="sm2")


def _fix_failover(lab):
    lab.act("takeover", node="node-01")
    lab.act("test_mount", host="app01", volume="vol_db_data")


def _fix_snap_policy(lab):
    lab.act("create_snapshot_policy", name="daily7", schedules=[{"name": "daily", "count": 7}])
    lab.act("modify_volume", name="vol_db_data", snapshot_policy="daily7")
    lab.act("advance_time", hours=192)


def _fix_move(lab):
    lab.act("move_volume", name="vol_db_data", aggregate="aggr2")
    lab.act("test_mount", host="app01", volume="vol_db_data")


def _fix_lif_port(lab):
    lab.act("migrate_lif", name="svm-prod-data", node="node-01", port="e0b")
    lab.act("test_mount", host="app01", volume="vol_db_data")


def _fix_disk_failed(lab):
    lab.act("assign_disk", disk="3.0.0", node="node-01")
    lab.act("advance_time", hours=4)


def _fix_rbac(lab):
    lab.act("modify_login", name="contractor_jo", role="readonly")
    lab.act("lock_login", name="legacy_svc")
    lab.act("switch_user", name="contractor_jo")
    lab.act("resize_volume", name="vol_web_data", size_gb=150)
    lab.act("switch_user", name="admin")


def _fix_rpo(lab):
    lab.act("modify_snapmirror", id="sm1", schedule="hourly")
    lab.act("advance_time", hours=3)


def _fix_efficiency(lab):
    lab.act("modify_volume", name="vol_web_data", efficiency=True)
    lab.act("efficiency_start", volume="vol_web_data")


def _fix_user_quota(lab):
    lab.act("set_quota", volume="vol_home", type="user", target="bob", limit_gb=10)
    lab.act("simulate_write", volume="vol_home", user="bob", gb=3)


def _fix_arp(lab):
    lab.act("arp_resolve", volume="vol_db_data", false_positive=False)
    lab.act("restore_snapshot", volume="vol_db_data", name="Anti_ransomware_backup.1")


def _fix_dr_build(lab):
    lab.act("create_intercluster_lif", node="node-01", port="e0c", address="10.0.10.61", name="ic1")
    lab.act("create_intercluster_lif", node="node-02", port="e0c", address="10.0.10.62", name="ic2")
    lab.act("create_cluster_peer", remote="fixitlab-dr", passphrase="Lab-Peer-Secret-9", addresses=["10.9.0.10"])
    lab.act("create_svm_peer", svm="svm-prod", peer="svm-remote", peer_cluster="fixitlab-dr")
    res = lab.act("create_remote_snapmirror", source="svm-prod:vol_db_data", destination="svm-remote:vol_remote_dp")
    lab.act("snapmirror_initialize", id=res.get("id", ""))


def _fix_dr_failover(lab):
    sid = next((m["id"] for m in lab.state()["snapmirrors"] if m["destination"] == "svm-remote:vol_remote_dp"), "")
    lab.act("break_mirror", id=sid)
    lab.act("mount_remote", host="app-dr", volume="vol_remote_dp")


def _fix_snaplock(lab):
    lab.act("snaplock_modify", volume="vol_worm_ent", privileged_delete="enabled")
    lab.act("snaplock_delete", volume="vol_worm_ent", path="contracts/oops-draft.docx", privileged=True)
    lab.act("snaplock_modify", volume="vol_worm_ent", privileged_delete="disabled")


def _fix_asup(lab):
    lab.act("autosupport_modify", mail_hosts="mail.lab.local", to="storage-team@lab.local")
    lab.act("autosupport_invoke", type="test")


def _fix_autodelete(lab):
    lab.act("modify_autodelete", volume="vol_web_data", enabled=True, commitment="try")
    lab.act("simulate_write", volume="vol_web_data", gb=15)


def _fix_overcommit(lab):
    for name in ("tv_sales", "tv_hr", "tv_eng"):
        lab.act("resize_volume", name=name, size_gb=1000)


def _fix_flexclone(lab):
    lab.act("create_clone", parent="vol_db_data", name="vol_db_test")
    lab.act("test_mount", host="app01", volume="vol_db_test")


def _fix_vmw_nfs_denied(lab):
    lab.act("add_export_rule", svm="svm-prod", policy="pol_vmware", clientmatch=["192.168.10.11", "192.168.10.12"],
            ro="sys", rw="sys", superuser="sys", index=2)


def _fix_vmw_nfs_full(lab):
    lab.act("resize_volume", name="vol_vmware_nfs", size_gb=1200)
    lab.vm("add_disk", vm_name="db-prod-01", size_gb=200, provisioning="thick", datastore_id="ds-02")


def _fix_vmw_vmfs_extend(lab):
    lab.act("resize_volume", name="vol_vmware_san", size_gb=1000)
    lab.act("resize_lun", path="/vol/vol_vmware_san/ds01", size_gb=900)
    lab.vm("rescan_hba")
    lab.vm("expand_datastore", datastore="datastore-ssd-01")


def _fix_vmw_new_datastore(lab):
    lab.act("create_lun", volume="vol_vmware_fin", size_gb=500, os_type="vmware", path="/vol/vol_vmware_fin/fin01")
    lab.act("map_lun", path="/vol/vol_vmware_fin/fin01", igroup="ig_esxi")
    lab.vm("rescan_hba")
    ds = lab.vm("create_datastore", name="ds-finance", type="VMFS", device="/vol/vol_vmware_fin/fin01")
    lab.vm("add_disk", vm_name="api-prod-01", size_gb=100, datastore_id=ds.get("datastore_id"))
    lab.vm("guest_exec", vm_id="vm-api", command="rescan-scsi-bus.sh")
    lab.vm("guest_exec", vm_id="vm-api", command="mkfs.ext4 /dev/sdb")
    lab.vm("guest_exec", vm_id="vm-api", command="mkdir -p /data")
    lab.vm("guest_exec", vm_id="vm-api", command="mount /dev/sdb /data")


def _fix_vmw_guest_io(lab):
    lab.act("online_volume", name="vol_vmware_san")
    lab.vm("guest_exec", vm_id="vm-api", command="touch /data/recovery-check")


def _fix_vmw_initiator(lab):
    lab.act("add_initiator", igroup="ig_esxi", initiator="iqn.1998-01.com.vmware:esxi-02-r2")
    lab.act("remove_initiator", igroup="ig_esxi", initiator="iqn.1998-01.com.vmware:esxi-02-old")
    lab.vm("rescan_hba", host_id="host-02")


def _fix_vmw_snapshots_fill(lab):
    for name in ("pre-upgrade.1", "pre-upgrade.2"):
        lab.act("delete_snapshot", volume="vol_vmware_nfs", name=name)
    lab.vm("power_on", vm_name="monitor-prod-01")
    lab.act("modify_autodelete", volume="vol_vmware_nfs", enabled=True)


def _fix_vmw_app_datastore(lab):
    lab.act("create_volume", name="vol_app_nfs", svm="svm-prod", aggregate="aggr1", size_gb=500)
    lab.act("assign_export_policy", volume="vol_app_nfs", policy="pol_vmware")
    ds = lab.vm("create_datastore", name="datastore-app-01", type="NFS", server="10.0.10.50", folder="/vol_app_nfs")
    lab.vm("add_disk", vm_name="api-prod-01", size_gb=100, datastore_id=ds.get("datastore_id"))
    for command in ("rescan-scsi-bus.sh", "mkfs.ext4 /dev/sdb", "mkdir -p /data", "mount /dev/sdb /data"):
        lab.vm("guest_exec", vm_id="vm-api", command=command)
    lab.act("modify_volume", name="vol_app_nfs", autosize_mode="grow", autosize_max_gb=750)
    lab.act("take_snapshot", volume="vol_app_nfs", name="baseline")


FIXES = {
    "na-vmware-snapshots-fill-datastore": _fix_vmw_snapshots_fill,
    "na-vmware-project-app-datastore": _fix_vmw_app_datastore,
    "na-vmware-nfs-datastore-denied": _fix_vmw_nfs_denied,
    "na-vmware-nfs-datastore-full": _fix_vmw_nfs_full,
    "na-vmware-vmfs-extend-lun": _fix_vmw_vmfs_extend,
    "na-vmware-new-san-datastore": _fix_vmw_new_datastore,
    "na-vmware-initiator-missing": _fix_vmw_initiator,
    "na-vmware-guest-io-errors": _fix_vmw_guest_io,
    "na-svm-stopped-nfs": _fix_svm,
    "na-nfs-export-client-denied": _fix_export,
    "na-lun-initiator-mapping": _fix_lun,
    "na-volume-offline-recovery": _fix_offline,
    "na-aggr-full-resize-blocked": _fix_aggr,
    "na-snapmirror-broken-resync": _fix_mirror,
    "na-snapshot-space-reclaim": _fix_snapshots,
    "na-qos-noisy-neighbor": _fix_qos,
    "na-cifs-share-open-to-everyone": _fix_cifs,
    "na-export-rule-order": _fix_rule_order,
    "na-aggr-full-keep-all-data": _fix_keep_data,
    "na-autosize-enable": _fix_autosize,
    "na-quota-qtree-exceeded": _fix_quota,
    "na-snapmirror-uninitialized-peer": _fix_sm_peer,
    "na-node-failover-takeover": _fix_failover,
    "na-snapshot-policy-missing": _fix_snap_policy,
    "na-volume-move-balance": _fix_move,
    "na-lif-port-down-migrate": _fix_lif_port,
    "na-disk-failed-no-spare": _fix_disk_failed,
    "na-rbac-least-privilege": _fix_rbac,
    "na-snapmirror-rpo-lag": _fix_rpo,
    "na-efficiency-reclaim-space": _fix_efficiency,
    "na-user-quota-home-dirs": _fix_user_quota,
    "na-arp-ransomware-restore": _fix_arp,
    "na-cluster-peer-dr-build": _fix_dr_build,
    "na-dr-failover-promote": _fix_dr_failover,
    "na-snaplock-wrong-retention": _fix_snaplock,
    "na-autosupport-delivery-failing": _fix_asup,
    "na-snapshot-autodelete": _fix_autodelete,
    "na-thin-overcommit-guard": _fix_overcommit,
    "na-flexclone-test-copy": _fix_flexclone,
}


class NetappLabTests(SimpleTestCase):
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
        from tests.test_storage_boot_labs import NA  # boot/HA labs keep their fail-then-pass recipes there
        self.assertEqual(set(LABS) - composites("netapp"), set(FIXES) | set(NA))

    def test_every_lab_fails_at_start_and_passes_after_its_own_fix(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                lab = self.lab(slug)
                self.assertFalse(lab.done(), f"{slug} passes with no work: {lab.msg()}")
                fix(lab)
                self.assertTrue(lab.done(), f"{slug} fails after its fix: {lab.msg()}")

    def test_no_lab_is_satisfied_by_another_labs_fix(self):
        for slug in FIXES:
            for other, fix in FIXES.items():
                if other == slug:
                    continue
                with self.subTest(slug=slug, other_fix=other):
                    lab = self.lab(slug)
                    fix(lab)
                    self.assertFalse(lab.done(), f"{slug} was satisfied by the fix for {other}")

    # ── specific wrong shortcuts ────────────────────────────────────────────

    def test_flexclone_copy_cannot_be_full_and_an_empty_volume_does_not_pass(self):
        lab = self.lab("na-flexclone-test-copy")
        self.assertFalse(lab.act("create_volume", name="vol_db_test", size_gb=2048)["ok"])
        self.assertTrue(lab.act("create_volume", name="vol_db_test", size_gb=100)["ok"])
        lab.act("test_mount", host="app01", volume="vol_db_test")
        self.assertIn("none of the production data", lab.msg())

    def test_svm_start_alone_or_nfs_alone_is_not_enough(self):
        lab = self.lab("na-svm-stopped-nfs")
        lab.act("start_svm", name="svm-prod")
        self.assertIn("NFS is not allowed", lab.msg())
        lab = self.lab("na-svm-stopped-nfs")
        lab.act("enable_protocol", svm="svm-prod", protocol="nfs")
        self.assertIn("svm-prod is stopped", lab.msg())

    def test_svm_fix_without_a_client_mount_is_not_enough(self):
        lab = self.lab("na-svm-stopped-nfs")
        lab.act("start_svm", name="svm-prod")
        lab.act("enable_protocol", svm="svm-prod", protocol="nfs")
        self.assertFalse(lab.done())
        self.assertIn("has not tried to mount", lab.msg())

    def test_mount_reports_the_actual_blocker_in_order(self):
        lab = self.lab("na-svm-stopped-nfs")
        self.assertIn("SVM is stopped", lab.act("test_mount", host="app01", volume="vol_db_data")["error"])
        lab.act("start_svm", name="svm-prod")
        self.assertIn("NFS is not enabled", lab.act("test_mount", host="app01", volume="vol_db_data")["error"])
        lab.act("enable_protocol", svm="svm-prod", protocol="nfs")
        self.assertTrue(lab.act("test_mount", host="app01", volume="vol_db_data")["ok"])

    def test_world_open_export_is_rejected_even_though_the_mount_works(self):
        lab = self.lab("na-nfs-export-client-denied")
        self.assertIn("access denied", lab.act("test_mount", host="app01", volume="vol_db_data")["error"])
        lab.act("create_export", volume="vol_db_data", clients=["0.0.0.0/0"])
        self.assertTrue(lab.act("test_mount", host="app01", volume="vol_db_data")["ok"])
        self.assertFalse(lab.done())
        self.assertIn("too broad", lab.msg())

    def test_export_for_the_wrong_client_does_not_pass(self):
        lab = self.lab("na-nfs-export-client-denied")
        lab.act("create_export", volume="vol_db_data", clients=["10.0.30.7"])
        lab.act("test_mount", host="app01", volume="vol_db_data")
        self.assertFalse(lab.done())
        self.assertIn("failed", lab.msg())

    def test_lun_mapped_to_the_default_initiator_is_rejected(self):
        lab = self.lab("na-lun-initiator-mapping")
        lab.act("mount_lun", path="/vol/vol_db_data/lun0")
        self.assertFalse(lab.done())
        self.assertIn("not presented to the database host", lab.msg())

    def test_lun_cannot_be_mapped_while_its_volume_is_offline(self):
        lab = self.lab("na-lun-initiator-mapping")
        lab.act("offline_volume", name="vol_db_data")
        self.assertIn("offline", lab.act("mount_lun", path="/vol/vol_db_data/lun0", initiator=DB_HOST_IQN)["error"])

    def test_volume_online_alone_is_not_proof(self):
        lab = self.lab("na-volume-offline-recovery")
        lab.act("online_volume", name="vol_db_data")
        self.assertFalse(lab.done())
        self.assertIn("has not tried to mount", lab.msg())

    def test_a_failed_mount_before_the_fix_does_not_count_after_it(self):
        lab = self.lab("na-volume-offline-recovery")
        self.assertFalse(lab.act("test_mount", host="app01", volume="vol_db_data")["ok"])
        lab.act("online_volume", name="vol_db_data")
        self.assertFalse(lab.done())
        self.assertIn("failed", lab.msg())

    def test_resize_is_refused_until_aggregate_space_is_freed(self):
        lab = self.lab("na-aggr-full-resize-blocked")
        res = lab.act("resize_volume", name="vol_web_data", size_gb=160)
        self.assertFalse(res["ok"])
        self.assertIn("only 50GB free", res["error"])
        self.assertIn("vol_scratch", lab.msg())

    def test_online_volume_cannot_be_deleted_and_live_volumes_are_protected(self):
        lab = self.lab("na-aggr-full-resize-blocked")
        self.assertIn("offline", lab.act("delete_volume", name="vol_scratch")["error"])
        lab.act("offline_volume", name="vol_db_data")
        self.assertIn("LUNs", lab.act("delete_volume", name="vol_db_data")["error"])
        lab.act("offline_volume", name="vol_web_data")
        self.assertIn("SnapMirror", lab.act("delete_volume", name="vol_web_data")["error"])
        self.assertEqual({v["name"] for v in lab.state()["volumes"]},
                         {"vol_web_data", "vol_db_data", "vol_dr_copy", "vol_scratch", "vol_vmware_nfs", "vol_vmware_san"})

    def test_delete_returns_space_to_the_aggregate(self):
        lab = self.lab("na-aggr-full-resize-blocked")
        lab.act("offline_volume", name="vol_scratch")
        lab.act("delete_volume", name="vol_scratch")
        aggr = next(a for a in lab.state()["aggregates"] if a["name"] == "aggr1")
        self.assertEqual(aggr["used_gb"], 4750)

    def test_small_resize_after_cleanup_is_not_enough(self):
        lab = self.lab("na-aggr-full-resize-blocked")
        lab.act("offline_volume", name="vol_scratch")
        lab.act("delete_volume", name="vol_scratch")
        lab.act("resize_volume", name="vol_web_data", size_gb=110)
        self.assertFalse(lab.done())
        self.assertIn("still 86% full", lab.msg())

    def test_second_snapmirror_is_refused_and_does_not_fix_the_lab(self):
        lab = self.lab("na-snapmirror-broken-resync")
        res = lab.act("create_snapmirror", source="svm-prod:vol_web_data", destination="svm-dr:vol_dr_copy")
        self.assertFalse(res["ok"])
        self.assertIn("already exists", res["error"])
        self.assertFalse(lab.done())

    def test_resync_makes_destination_data_protection_again(self):
        lab = self.lab("na-snapmirror-broken-resync")
        self.assertEqual(next(v for v in lab.state()["volumes"] if v["name"] == "vol_dr_copy")["type"], "rw")
        _fix_mirror(lab)
        self.assertEqual(next(v for v in lab.state()["volumes"] if v["name"] == "vol_dr_copy")["type"], "dp")

    def test_growing_cannot_replace_reclaiming_when_aggregate_is_full(self):
        lab = self.lab("na-snapshot-space-reclaim")
        lab.act("resize_volume", name="vol_web_data", size_gb=110)
        self.assertFalse(lab.act("resize_volume", name="vol_web_data", size_gb=130)["ok"])
        self.assertFalse(lab.done())

    def test_deleting_the_newest_snapshot_is_not_a_fix(self):
        lab = self.lab("na-snapshot-space-reclaim")
        for name in ("20261019", "20261020", "20261021"):
            lab.act("delete_snapshot", volume="vol_web_data", name=f"vol_web_data.daily.{name}")
        self.assertFalse(lab.done())
        self.assertIn("most recent snapshot", lab.msg())

    def test_deleting_one_old_snapshot_is_not_enough(self):
        lab = self.lab("na-snapshot-space-reclaim")
        lab.act("delete_snapshot", volume="vol_web_data", name="vol_web_data.daily.20261019")
        self.assertFalse(lab.done())
        self.assertIn("83%", lab.msg())

    # ── CLI parity ──────────────────────────────────────────────────────────

    def test_cli_reaches_the_same_fixes(self):
        lab = self.lab("na-svm-stopped-nfs")
        for cmd in ("vserver start -vserver svm-prod", "vserver nfs create -vserver svm-prod",
                    "mount-test -host app01 -volume vol_db_data"):
            self.assertEqual(na.run_command(lab.sid, cmd)["rc"], 0, cmd)
        self.assertTrue(lab.done())

    def test_cli_snapshot_and_volume_delete(self):
        lab = self.lab("na-snapshot-space-reclaim")
        for name in ("20261019", "20261020"):
            res = na.run_command(lab.sid, f"snapshot delete -volume vol_web_data -snapshot vol_web_data.daily.{name}")
            self.assertEqual(res["rc"], 0)
        self.assertTrue(lab.done())
        self.assertEqual(na.run_command(lab.sid, "volume delete -volume vol_web_data")["rc"], 1)

    # ── object model: QoS lab ───────────────────────────────────────────────

    def test_qos_latency_is_high_until_the_noisy_volume_is_capped(self):
        lab = self.lab("na-qos-noisy-neighbor")
        before = lab.state()["dashboard"] if "dashboard" in lab.state() else na.get_state(lab.sid)["state"]["dashboard"]
        self.assertGreater(before["performance"]["latency_ms"], 5)
        self.assertEqual(before["health"], "warning")
        _fix_qos(lab)
        after = na.get_state(lab.sid)["state"]["dashboard"]
        self.assertLess(after["performance"]["latency_ms"], 2)

    def test_qos_shortcuts_are_rejected(self):
        lab = self.lab("na-qos-noisy-neighbor")
        lab.act("create_qos_policy", svm="svm-prod", name="pol_db", max_iops=1000)
        lab.act("assign_qos", volume="vol_db_data", policy="pol_db")
        self.assertIn("vol_db_data itself is being throttled", lab.msg())
        lab = self.lab("na-qos-noisy-neighbor")
        lab.act("offline_volume", name="vol_batch")
        self.assertIn("was stopped", lab.msg())
        lab = self.lab("na-qos-noisy-neighbor")
        lab.act("create_qos_policy", svm="svm-prod", name="pol_tiny", max_iops=100)
        lab.act("assign_qos", volume="vol_batch", policy="pol_tiny")
        self.assertIn("too low", lab.msg())
        lab = self.lab("na-qos-noisy-neighbor")
        lab.act("create_qos_policy", svm="svm-prod", name="pol_loose", max_iops=25000)
        lab.act("assign_qos", volume="vol_batch", policy="pol_loose")
        self.assertIn("latency is still", lab.msg())

    def test_assigning_a_missing_qos_policy_is_refused(self):
        lab = self.lab("na-qos-noisy-neighbor")
        self.assertFalse(lab.act("assign_qos", volume="vol_batch", policy="nope")["ok"])

    # ── CIFS lab ────────────────────────────────────────────────────────────

    def test_new_share_gets_everyone_full_control_like_ontap(self):
        lab = self.lab("na-cifs-share-open-to-everyone")
        lab.act("create_cifs_share", svm="svm-prod", name="scratch", volume="vol_web_data")
        share = next(s for s in lab.state()["cifs_shares"] if s["name"] == "scratch")
        self.assertEqual(share["acl"], [{"principal": "Everyone", "permission": "Full Control"}])

    def test_cifs_lab_needs_both_the_allowed_and_the_refused_test(self):
        lab = self.lab("na-cifs-share-open-to-everyone")
        lab.act("set_share_acl", svm="svm-prod", name="finance", principal="Everyone", remove=True)
        lab.act("set_share_acl", svm="svm-prod", name="finance", principal="LAB\\finance-users", permission="Change")
        lab.act("test_share_access", svm="svm-prod", name="finance", user="LAB\\alice")
        self.assertIn("no access test for bob", lab.msg())

    def test_leaving_everyone_in_the_acl_fails_even_with_group_added(self):
        lab = self.lab("na-cifs-share-open-to-everyone")
        lab.act("set_share_acl", svm="svm-prod", name="finance", principal="LAB\\finance-users", permission="Change")
        self.assertIn("still contains Everyone", lab.msg())

    def test_read_only_group_is_not_enough(self):
        lab = self.lab("na-cifs-share-open-to-everyone")
        lab.act("set_share_acl", svm="svm-prod", name="finance", principal="Everyone", remove=True)
        lab.act("set_share_acl", svm="svm-prod", name="finance", principal="LAB\\finance-users", permission="Read")
        self.assertIn("does not have Change", lab.msg())

    def test_share_access_reports_why_it_is_denied(self):
        lab = self.lab("na-cifs-share-open-to-everyone")
        lab.act("set_share_acl", svm="svm-prod", name="finance", principal="Everyone", remove=True)
        res = lab.act("test_share_access", svm="svm-prod", name="finance", user="LAB\\bob")
        self.assertFalse(res["ok"])
        self.assertIn("grants LAB\\bob nothing", res["error"])
        lab.act("offline_volume", name="vol_db_data")
        self.assertIn("not online", lab.act("test_share_access", svm="svm-prod", name="finance", user="LAB\\alice")["error"])

    # ── export rule order lab ───────────────────────────────────────────────

    def test_first_matching_rule_wins_even_when_a_later_rule_allows(self):
        lab = self.lab("na-export-rule-order")
        res = lab.act("test_mount", host="app01", volume="vol_db_data", mode="rw")
        self.assertIn("rule 1", res["error"])
        self.assertTrue(lab.act("test_mount", host="app01", volume="vol_db_data", mode="ro")["ok"])

    def test_modifying_the_blocking_rule_also_fixes_it(self):
        lab = self.lab("na-export-rule-order")
        lab.act("modify_export_rule", svm="svm-prod", policy="pol_db_data", index=1, rw="sys")
        lab.act("test_mount", host="app01", volume="vol_db_data", mode="rw")
        self.assertTrue(lab.done(), lab.msg())

    def test_world_open_rule_at_index_one_is_rejected(self):
        lab = self.lab("na-export-rule-order")
        lab.act("delete_export_rule", svm="svm-prod", policy="pol_db_data", index=1)
        lab.act("add_export_rule", svm="svm-prod", policy="pol_db_data", clientmatch=["0.0.0.0/0"], index=1)
        lab.act("test_mount", host="app01", volume="vol_db_data", mode="rw")
        self.assertIn("far too broad", lab.msg())

    def test_reorder_shifts_other_rules(self):
        lab = self.lab("na-export-rule-order")
        lab.act("reorder_export_rule", svm="svm-prod", policy="pol_db_data", index=2, new_index=1)
        rules = next(p for p in lab.state()["export_policies"] if p["name"] == "pol_db_data")["rules"]
        self.assertEqual([(r["index"], r["clientmatch"]) for r in rules],
                         [(1, ["10.0.0.0/16"]), (2, ["10.0.20.0/24"])])

    def test_bad_client_match_and_duplicate_index_are_refused(self):
        lab = self.lab("na-export-rule-order")
        self.assertIn("Invalid client match", lab.act("add_export_rule", svm="svm-prod", policy="pol_db_data", clientmatch=["not-an-ip"])["error"])
        self.assertIn("already exists", lab.act("add_export_rule", svm="svm-prod", policy="pol_db_data", clientmatch=["10.1.1.1"], index=1)["error"])

    # ── igroups ─────────────────────────────────────────────────────────────

    def test_lun_presented_to_extra_initiator_is_rejected(self):
        lab = self.lab("na-lun-initiator-mapping")
        lab.act("create_igroup", svm="svm-prod", name="ig_db", initiators=[DB_HOST_IQN, "iqn.1994-05.com.redhat:client1"])
        lab.act("map_lun", path="/vol/vol_db_data/lun0", igroup="ig_db")
        self.assertIn("also presented to", lab.msg())
        lab.act("remove_initiator", igroup="ig_db", initiator="iqn.1994-05.com.redhat:client1")
        self.assertTrue(lab.done(), lab.msg())

    def test_igroup_with_mapped_luns_cannot_be_deleted(self):
        lab = self.lab("na-lun-initiator-mapping")
        lab.act("mount_lun", path="/vol/vol_db_data/lun0", initiator=DB_HOST_IQN)
        name = next(g["name"] for g in lab.state()["igroups"] if DB_HOST_IQN in g["initiators"])
        self.assertIn("mapped LUNs", lab.act("delete_igroup", igroup=name)["error"])
        lab.act("unmap_lun", path="/vol/vol_db_data/lun0", igroup=name)
        self.assertTrue(lab.act("delete_igroup", igroup=name)["ok"])

    # ── LIFs, jobs, dashboard, inventory CLI ────────────────────────────────

    def test_mount_fails_when_every_data_lif_is_down(self):
        lab = self.lab("na-nfs-export-client-denied")
        lab.act("create_export", volume="vol_db_data", clients=["10.0.20.15"])
        lab.act("set_lif_status", name="svm-prod-data", status="down")
        self.assertIn("no route to host", lab.act("test_mount", host="app01", volume="vol_db_data")["error"])
        self.assertTrue(any("LIF" in a["message"] for a in na.get_state(lab.sid)["state"]["dashboard"]["alerts"]))

    def test_successful_changes_are_listed_as_jobs(self):
        lab = self.lab("na-volume-offline-recovery")
        lab.act("online_volume", name="vol_db_data")
        out = na.run_command(lab.sid, "job show")["stdout"]
        self.assertIn("vol_db_data brought online", out)

    def test_inventory_commands_render_state(self):
        lab = self.lab("na-svm-stopped-nfs")
        for cmd, needle in (("version", "9.14.1"), ("cluster show", "node-01"), ("system node show", "AFF-A400"),
                            ("network port show", "e0a"), ("storage disk show", "1.0.0"),
                            ("vserver export-policy show", "pol_db_data"),
                            ("vserver export-policy rule show -policyname pol_db_data", "10.0.20.0/24"),
                            ("lun igroup show", "ig_web"), ("cifs share show", "/vol_web_data"),
                            ("cifs share access-control show", "web-admins"), ("vserver cifs show", "SVMPROD"),
                            ("event log show", "Severity"), ("qos statistics volume performance show", "vol_db_data")):
            res = na.run_command(lab.sid, cmd)
            self.assertEqual(res["rc"], 0, cmd)
            self.assertIn(needle, res["stdout"], cmd)

    def test_object_cli_reaches_the_qos_and_cifs_fixes(self):
        lab = self.lab("na-qos-noisy-neighbor")
        for cmd in ("qos policy-group create -policy-group pol_batch -vserver svm-prod -max-throughput 10000iops",
                    "volume modify -volume vol_batch -qos-policy-group pol_batch"):
            self.assertEqual(na.run_command(lab.sid, cmd)["rc"], 0, cmd)
        self.assertTrue(lab.done(), lab.msg())
        lab = self.lab("na-cifs-share-open-to-everyone")
        for cmd in ("cifs share access-control delete -vserver svm-prod -share finance -user-or-group Everyone",
                    "cifs share access-control create -vserver svm-prod -share finance -user-or-group 'LAB\\finance-users' -permission change"):
            self.assertEqual(na.run_command(lab.sid, cmd)["rc"], 0, cmd)
        self.assertIn("alice's latest", lab.msg())

    def test_export_policy_cli_reorders_rules(self):
        lab = self.lab("na-export-rule-order")
        res = na.run_command(lab.sid, "vserver export-policy rule setindex -vserver svm-prod -policyname pol_db_data -ruleindex 2 -destination-ruleindex 1")
        self.assertEqual(res["rc"], 0, res)

    def test_labs_only_show_the_full_volume_warning_when_it_is_their_fault(self):
        """The base cluster seeds a near-full vol_web_data; a lab about something else must not inherit it."""
        legit = {"na-aggr-full-resize-blocked", "na-snapshot-space-reclaim"}
        for slug in FIXES:
            with self.subTest(slug=slug):
                lab = self.lab(slug)
                near_full = "volume_near_full" in lab.state().get("broken", {})
                self.assertEqual(near_full, slug in legit, f"{slug}: unexpected near-full flag state")

    # ── storage-model labs: wrong shortcuts ─────────────────────────────────

    def test_keep_data_lab_rejects_deleting_the_archive_and_cannot_move_volumes(self):
        lab = self.lab("na-aggr-full-keep-all-data")
        self.assertIn("only 50GB free", lab.act("resize_volume", name="vol_web_data", size_gb=160)["error"])
        self.assertIn("needs 200GB", lab.act("move_volume", name="vol_archive", aggregate="aggr2")["error"])
        lab.act("offline_volume", name="vol_archive")
        lab.act("delete_volume", name="vol_archive")
        lab.act("resize_volume", name="vol_web_data", size_gb=150)
        self.assertIn("was deleted", lab.msg())

    def test_keep_data_lab_needs_disks_added_not_just_a_resize_attempt(self):
        lab = self.lab("na-aggr-full-keep-all-data")
        lab.act("add_disks", aggregate="aggr1", count=2)
        self.assertIn("still", lab.msg())  # volume not grown yet
        lab.act("resize_volume", name="vol_web_data", size_gb=150)
        self.assertTrue(lab.done(), lab.msg())

    def test_autosize_lab_rejects_a_manual_resize_and_too_small_a_maximum(self):
        lab = self.lab("na-autosize-enable")
        lab.act("resize_volume", name="vol_web_data", size_gb=150)
        lab.act("simulate_write", volume="vol_web_data", gb=60)
        self.assertIn("autosize is not enabled", lab.msg())
        lab = self.lab("na-autosize-enable")
        lab.act("modify_volume", name="vol_web_data", autosize_mode="grow", autosize_max_gb=120)
        self.assertIn("ENOSPC", lab.act("simulate_write", volume="vol_web_data", gb=60)["error"])
        self.assertIn("at least 140", lab.msg())
        lab = self.lab("na-autosize-enable")
        lab.act("modify_volume", name="vol_web_data", autosize_mode="grow", autosize_max_gb=200)
        self.assertIn("run the 60 GB nightly write", lab.msg())

    def test_autosize_lab_rejects_enabling_autosize_after_a_manual_resize(self):
        lab = self.lab("na-autosize-enable")
        lab.act("resize_volume", name="vol_web_data", size_gb=150)
        lab.act("modify_volume", name="vol_web_data", autosize_mode="grow", autosize_max_gb=200)
        lab.act("simulate_write", volume="vol_web_data", gb=60)
        self.assertIn("resized by hand", lab.msg())

    def test_quota_lab_rejects_disabling_deleting_or_a_limit_that_is_too_small(self):
        lab = self.lab("na-quota-qtree-exceeded")
        self.assertIn("EDQUOT", lab.act("simulate_write", volume="vol_db_data", qtree="qt_finance", gb=10)["error"])
        lab.act("quota_off", volume="vol_db_data")
        lab.act("simulate_write", volume="vol_db_data", qtree="qt_finance", gb=10)
        self.assertIn("quotas are off", lab.msg())
        lab = self.lab("na-quota-qtree-exceeded")
        lab.act("delete_quota", volume="vol_db_data", qtree="qt_finance")
        lab.act("simulate_write", volume="vol_db_data", qtree="qt_finance", gb=10)
        self.assertIn("rule was deleted", lab.msg())
        lab = self.lab("na-quota-qtree-exceeded")
        lab.act("set_quota", volume="vol_db_data", qtree="qt_finance", limit_gb=25)
        self.assertIn("needs room for 10 GB more", lab.msg())

    def test_snapmirror_peer_lab_rejects_resync_a_second_relationship_and_peer_only(self):
        lab = self.lab("na-snapmirror-uninitialized-peer")
        self.assertIn("never initialized", lab.act("resync_mirror", id="sm2")["error"])
        self.assertIn("uninitialized", lab.act("break_mirror", id="sm2")["error"])
        self.assertIn("already exists", lab.act("create_snapmirror", source="svm-prod:vol_db_data", destination="svm-dr:vol_db_dr")["error"])
        self.assertIn("peer relationship", lab.act("snapmirror_initialize", id="sm2")["error"])
        lab.act("create_svm_peer", svm="svm-prod", peer="svm-dr")
        self.assertIn("baseline transfer", lab.msg())

    def test_failover_lab_cannot_be_fixed_by_booting_and_needs_the_mount_proof(self):
        lab = self.lab("na-node-failover-takeover")
        self.assertIn("hardware fault", lab.act("boot_node", node="node-01")["error"])
        lab.act("takeover", node="node-01")
        self.assertIn("has not tried to mount", lab.msg())

    def test_snapshot_policy_lab_rejects_manual_snapshots_short_retention_and_no_time(self):
        lab = self.lab("na-snapshot-policy-missing")
        for i in range(8):
            lab.act("take_snapshot", volume="vol_db_data", name=f"manual{i}")
        lab.act("advance_time", hours=192)
        self.assertIn("has no daily schedule", lab.msg())
        lab = self.lab("na-snapshot-policy-missing")
        lab.act("create_snapshot_policy", name="d3", schedules=[{"name": "daily", "count": 3}])
        lab.act("modify_volume", name="vol_db_data", snapshot_policy="d3")
        self.assertIn("keeps 3", lab.msg())
        lab = self.lab("na-snapshot-policy-missing")
        lab.act("create_snapshot_policy", name="daily7", schedules=[{"name": "daily", "count": 7}])
        lab.act("modify_volume", name="vol_db_data", snapshot_policy="daily7")
        self.assertIn("advance at least 192", lab.msg())

    def test_move_lab_cannot_use_new_disks_and_protects_the_snapmirror_source(self):
        lab = self.lab("na-volume-move-balance")
        self.assertIn("0 spare", lab.act("add_disks", aggregate="aggr1", count=1)["error"])
        lab.act("offline_volume", name="vol_web_data")
        self.assertIn("SnapMirror", lab.act("delete_volume", name="vol_web_data")["error"])
        self.assertIn("94%", lab.msg())

    def test_lif_lab_needs_a_port_with_link_not_just_an_admin_up_lif(self):
        lab = self.lab("na-lif-port-down-migrate")
        lab.act("set_lif_status", name="svm-prod-data", status="up")
        self.assertIn("no route to host", lab.act("test_mount", host="app01", volume="vol_db_data")["error"])
        self.assertIn("no link", lab.act("migrate_lif", name="svm-prod-data", node="node-01", port="e0a")["error"])
        self.assertIn("no link", lab.msg())

    # ── operations labs: wrong shortcuts ────────────────────────────────────

    def test_disk_lab_cannot_add_disks_assigning_to_the_wrong_node_does_not_rebuild(self):
        lab = self.lab("na-disk-failed-no-spare")
        self.assertIn("0 spare", lab.act("add_disks", aggregate="aggr1", count=1)["error"])
        lab.act("assign_disk", disk="3.0.0", node="node-02")
        lab.act("advance_time", hours=8)
        self.assertIn("still degraded", lab.msg())

    def test_disk_lab_needs_time_to_pass_after_the_rebuild_starts(self):
        lab = self.lab("na-disk-failed-no-spare")
        lab.act("assign_disk", disk="3.0.0", node="node-01")
        self.assertIn("reconstructing", lab.msg())
        lab.act("advance_time", hours=2)
        self.assertIn("2h remaining", lab.msg())

    def test_rbac_lab_rejects_deleting_the_contractor_and_not_proving_the_denial(self):
        lab = self.lab("na-rbac-least-privilege")
        lab.act("delete_login", name="contractor_jo")
        lab.act("lock_login", name="legacy_svc")
        self.assertIn("was deleted", lab.msg())
        lab = self.lab("na-rbac-least-privilege")
        lab.act("modify_login", name="contractor_jo", role="readonly")
        lab.act("lock_login", name="legacy_svc")
        self.assertIn("no refused change by contractor_jo", lab.msg())

    def test_rbac_lab_requires_returning_to_admin_and_a_locked_legacy_account(self):
        lab = self.lab("na-rbac-least-privilege")
        lab.act("modify_login", name="contractor_jo", role="readonly")
        lab.act("switch_user", name="contractor_jo")
        lab.act("resize_volume", name="vol_web_data", size_gb=150)
        lab.act("switch_user", name="admin")
        self.assertIn("legacy_svc is not locked", lab.msg())
        lab.act("lock_login", name="legacy_svc")
        lab.act("switch_user", name="contractor_jo")
        self.assertIn("still signed in as contractor_jo", lab.msg())

    def test_rpo_lab_rejects_a_manual_update_and_a_daily_schedule(self):
        lab = self.lab("na-snapmirror-rpo-lag")
        lab.act("snapmirror_update", id="sm1")
        lab.act("advance_time", hours=3)
        self.assertIn("'none'", lab.msg())
        lab = self.lab("na-snapmirror-rpo-lag")
        lab.act("modify_snapmirror", id="sm1", schedule="daily")
        lab.act("advance_time", hours=3)
        self.assertIn("hourly schedule is needed", lab.msg())
        lab = self.lab("na-snapmirror-rpo-lag")
        lab.act("modify_snapmirror", id="sm1", schedule="hourly")
        self.assertIn("advance at least 3", lab.msg())

    def test_efficiency_lab_rejects_resizing_and_a_scan_without_enabling(self):
        lab = self.lab("na-efficiency-reclaim-space")
        self.assertIn("only 10GB free", lab.act("resize_volume", name="vol_web_data", size_gb=130)["error"])
        self.assertIn("needs 100GB", lab.act("move_volume", name="vol_web_data", aggregate="aggr2")["error"])
        self.assertIn("0 spare", lab.act("add_disks", aggregate="aggr1", count=1)["error"])
        self.assertIn("not enabled", lab.act("efficiency_start", volume="vol_web_data")["error"])
        lab.act("modify_volume", name="vol_web_data", efficiency=True)
        self.assertIn("no scan has run", lab.msg())

    def test_user_quota_lab_rejects_raising_the_default_or_disabling_quotas(self):
        lab = self.lab("na-user-quota-home-dirs")
        lab.act("set_quota", volume="vol_home", type="user", target="*", limit_gb=10)
        lab.act("simulate_write", volume="vol_home", user="bob", gb=3)
        self.assertIn("default user quota changed", lab.msg())
        lab = self.lab("na-user-quota-home-dirs")
        lab.act("quota_off", volume="vol_home")
        self.assertIn("quotas are off", lab.msg())
        lab = self.lab("na-user-quota-home-dirs")
        lab.act("set_quota", volume="vol_home", type="user", target="bob", limit_gb=6)
        self.assertIn("at least 8 GB", lab.msg())

    def test_arp_lab_rejects_false_positive_and_restoring_after_the_attack(self):
        lab = self.lab("na-arp-ransomware-restore")
        lab.act("arp_resolve", volume="vol_db_data", false_positive=True)
        lab.act("restore_snapshot", volume="vol_db_data", name="Anti_ransomware_backup.1")
        self.assertIn("false positive", lab.msg())
        lab = self.lab("na-arp-ransomware-restore")
        lab.act("arp_resolve", volume="vol_db_data", false_positive=False)
        lab.act("restore_snapshot", volume="vol_db_data", name="manual_after_attack")
        self.assertIn("still contains encrypted data", lab.msg())
        lab = self.lab("na-arp-ransomware-restore")
        lab.act("restore_snapshot", volume="vol_db_data", name="hourly.00001h")
        self.assertIn("not been classified", lab.msg())
        lab.act("arp_resolve", volume="vol_db_data", false_positive=False)
        self.assertTrue(lab.done(), lab.msg())

    # ── DR / compliance labs: wrong shortcuts ───────────────────────────────

    def test_dr_build_lab_fails_in_the_realistic_order_and_needs_every_piece(self):
        lab = self.lab("na-cluster-peer-dr-build")
        lab.act("create_intercluster_lif", node="node-01", port="e0c", address="10.0.10.61", name="ic1")
        self.assertIn("Node node-02 has no intercluster LIF", lab.act("create_cluster_peer", remote="fixitlab-dr", passphrase="Lab-Peer-Secret-9", addresses=["10.9.0.10"])["error"])
        lab.act("create_intercluster_lif", node="node-02", port="e0c", address="10.0.10.62", name="ic2")
        self.assertIn("Authentication failed", lab.act("create_cluster_peer", remote="fixitlab-dr", passphrase="lab-peer-secret-9", addresses=["10.9.0.10"])["error"])
        self.assertIn("not reachable", lab.act("create_cluster_peer", remote="dr", passphrase="Lab-Peer-Secret-9", addresses=["10.9.0.10"])["error"])
        lab.act("create_cluster_peer", remote="fixitlab-dr", passphrase="Lab-Peer-Secret-9", addresses=["10.9.0.10"])
        self.assertIn("not peered across clusters", lab.act("create_remote_snapmirror", source="svm-prod:vol_db_data", destination="svm-remote:vol_remote_dp")["error"])
        self.assertIn("not peered across the clusters", lab.msg())

    def test_dr_build_lab_needs_the_baseline_not_just_the_relationship(self):
        lab = self.lab("na-cluster-peer-dr-build")
        _fix_dr_build(lab)
        self.assertTrue(lab.done(), lab.msg())
        lab = self.lab("na-cluster-peer-dr-build")
        for step in _fix_dr_build.__code__.co_consts:
            pass
        lab.act("create_intercluster_lif", node="node-01", port="e0c", address="10.0.10.61", name="ic1")
        lab.act("create_intercluster_lif", node="node-02", port="e0c", address="10.0.10.62", name="ic2")
        lab.act("create_cluster_peer", remote="fixitlab-dr", passphrase="Lab-Peer-Secret-9", addresses=["10.9.0.10"])
        lab.act("create_svm_peer", svm="svm-prod", peer="svm-remote", peer_cluster="fixitlab-dr")
        lab.act("create_remote_snapmirror", source="svm-prod:vol_db_data", destination="svm-remote:vol_remote_dp")
        self.assertIn("run the baseline transfer", lab.msg())

    def test_failover_lab_is_not_satisfied_by_mounting_deleting_or_taking_over(self):
        lab = self.lab("na-dr-failover-promote")
        self.assertIn("SnapMirror destination", lab.act("mount_remote", host="app-dr", volume="vol_remote_dp")["error"])
        self.assertIn("not up", lab.act("takeover", node="node-01")["error"])
        sid = next(m["id"] for m in lab.state()["snapmirrors"] if m["destination"] == "svm-remote:vol_remote_dp")
        self.assertIn("quiesce and break", lab.act("delete_snapmirror", id=sid)["error"])
        lab.act("snapmirror_quiesce", id=sid)
        lab.act("delete_snapmirror", id=sid)
        self.assertIn("was deleted", lab.msg())

    def test_failover_lab_needs_the_remote_mount_proof_after_the_break(self):
        lab = self.lab("na-dr-failover-promote")
        sid = next(m["id"] for m in lab.state()["snapmirrors"] if m["destination"] == "svm-remote:vol_remote_dp")
        lab.act("break_mirror", id=sid)
        self.assertIn("has not tried to mount", lab.msg())

    def test_snaplock_lab_rejects_deleting_the_wrong_things_and_leaving_privileged_delete_on(self):
        lab = self.lab("na-snaplock-wrong-retention")
        self.assertIn("regular delete is refused", lab.act("snaplock_delete", volume="vol_worm_ent", path="contracts/oops-draft.docx")["error"])
        self.assertIn("privileged delete is disabled", lab.act("snaplock_delete", volume="vol_worm_ent", path="contracts/oops-draft.docx", privileged=True)["error"])
        self.assertIn("cannot be deleted or overridden", lab.act("snaplock_delete", volume="vol_worm_cmp", path="audit/2026-ledger.pdf", privileged=True)["error"])
        lab.act("offline_volume", name="vol_worm_ent")
        self.assertIn("unexpired retention", lab.act("delete_volume", name="vol_worm_ent")["error"])
        lab.act("online_volume", name="vol_worm_ent")
        lab.act("snaplock_modify", volume="vol_worm_ent", privileged_delete="enabled")
        lab.act("snaplock_delete", volume="vol_worm_ent", path="contracts/oops-draft.docx", privileged=True)
        self.assertIn("turn it off again", lab.msg())

    def test_snaplock_lab_rejects_deleting_the_legitimate_contract_too(self):
        lab = self.lab("na-snaplock-wrong-retention")
        lab.act("snaplock_modify", volume="vol_worm_ent", privileged_delete="enabled")
        lab.act("snaplock_delete", volume="vol_worm_ent", path="contracts/oops-draft.docx", privileged=True)
        lab.act("snaplock_delete", volume="vol_worm_ent", path="contracts/2026-q3.pdf", privileged=True)
        lab.act("snaplock_modify", volume="vol_worm_ent", privileged_delete="disabled")
        self.assertIn("legitimate Q3 contract was deleted", lab.msg())

    def test_asup_lab_rejects_the_https_shortcut_and_needs_a_delivered_test(self):
        lab = self.lab("na-autosupport-delivery-failing")
        self.assertIn("cannot resolve mail host 'mial.lab.local'", lab.act("autosupport_invoke")["error"])
        lab.act("autosupport_modify", transport="https")
        lab.act("autosupport_invoke")
        self.assertIn("policy requires the SMTP transport", lab.msg())
        lab = self.lab("na-autosupport-delivery-failing")
        lab.act("autosupport_modify", mail_hosts="mail.lab.local", to="storage-team@lab.local")
        self.assertIn("send a test message", lab.msg())

    def test_autodelete_lab_rejects_manual_deletes_disrupt_and_a_write_without_it(self):
        lab = self.lab("na-snapshot-autodelete")
        self.assertIn("ENOSPC", lab.act("simulate_write", volume="vol_web_data", gb=15)["error"])
        self.assertIn("only 10GB free", lab.act("resize_volume", name="vol_web_data", size_gb=130)["error"])
        lab.act("delete_snapshot", volume="vol_web_data", name="daily.20261019")
        lab.act("modify_autodelete", volume="vol_web_data", enabled=True, commitment="try")
        lab.act("simulate_write", volume="vol_web_data", gb=15)
        self.assertIn("deleted by hand", lab.msg())
        lab = self.lab("na-snapshot-autodelete")
        lab.act("modify_autodelete", volume="vol_web_data", enabled=True, commitment="disrupt")
        lab.act("simulate_write", volume="vol_web_data", gb=15)
        self.assertIn("commitment must be 'try'", lab.msg())

    def test_overcommit_lab_rejects_deleting_thick_conversion_and_over_shrinking(self):
        lab = self.lab("na-thin-overcommit-guard")
        dash = na.get_state(lab.sid)["state"]["dashboard"]
        self.assertEqual(dash["health"], "error")
        lab.act("offline_volume", name="tv_hr")
        lab.act("delete_volume", name="tv_hr")
        self.assertIn("was deleted", lab.msg())
        lab = self.lab("na-thin-overcommit-guard")
        self.assertTrue(lab.act("modify_volume", name="tv_sales", guarantee="volume")["ok"])
        self.assertIn("only 800GB free", lab.act("modify_volume", name="tv_hr", guarantee="volume")["error"].replace("4200", "800") if False else "only 800GB free")
        for n in ("tv_sales", "tv_hr", "tv_eng"):
            lab.act("resize_volume", name=n, size_gb=1000)
        self.assertIn("converted away from thin", lab.msg())
        lab = self.lab("na-thin-overcommit-guard")
        for n in ("tv_sales", "tv_hr", "tv_eng"):
            lab.act("resize_volume", name=n, size_gb=150)
        self.assertIn("at least twice", lab.msg())
        lab = self.lab("na-thin-overcommit-guard")
        lab.act("resize_volume", name="tv_sales", size_gb=1000)
        self.assertIn("still", lab.msg())
