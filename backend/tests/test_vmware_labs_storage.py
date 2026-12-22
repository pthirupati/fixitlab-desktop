"""Storage / network / vMotion vSphere labs: faults live in the inventory, facts are derived, fixes are real operations."""
from django.test import SimpleTestCase

from apps.vmware_sim import engine as vmw
from apps.vmware_sim import vmware_labs as vl
from apps.vmware_sim import vmware_labs_storage as vs
from tests.test_vmware_labs import _Lab

ESXI1, ESXI2 = vs.ESXI1, vs.ESXI2


def _ds(lab, name):
    return next(d for d in lab.state()["datastores"] if d["name"] == name)


def _svmotion(lab, vm, ds):
    """Run a whole Storage vMotion through the console operations; returns the job id, or None when it cannot start."""
    res = lab.act("start_storage_vmotion", vm_name=vm, target_datastore=ds)
    if not res["ok"]:
        return None
    for _ in range(4):
        if not lab.act("advance_storage_vmotion", job_id=res["job_id"], step=25)["ok"]:
            break
    return res["job_id"]


def _resume(lab, rounds=3):
    last = None
    for _ in range(rounds):
        last = lab.act("advance_storage_vmotion", vm_name="api-prod-01", step=25)
    return last


# ── fixes ───────────────────────────────────────────────────────────────────

def _fix_thin(lab):
    _svmotion(lab, vs.ANALYTICS, vs.DS_NFS)
    _svmotion(lab, vs.SANDBOX, vs.DS_NFS)
    lab.act("answer_question", vm_name=vs.REPORT, choice="Retry")


def _fix_stuck(lab):
    lab.act("expand_datastore", datastore=vs.DS_NFS, gb=500)
    _resume(lab)


def _fix_vmotion(lab):
    cd = lab.vm("api-prod-01")["cdroms"][0]["id"]
    lab.act("unmount_iso", vm_name="api-prod-01", cdrom_id=cd)["ok"]
    nic = lab.vm("api-prod-01")["nics"][0]["id"]
    lab.act("edit_nic", vm_name="api-prod-01", nic_id=nic, network_id="net-02")["ok"]
    lab.act("migrate_vm", vm_name="api-prod-01", target_host=ESXI2)


def _fix_vsan(lab):
    res = lab.act("vsan_create_disk_group", host_name=ESXI2, cache_disk="naa.5000c500b1",
                  capacity_disks=["naa.5000c500b2", "naa.5000c500b3"])


def _fix_dvs(lab):
    lab.act("update_dvs", dvs_name=vs.DVS, mtu=9000)["ok"]
    lab.act("set_vmkernel_mtu", host_name=ESXI2, vmk="vmk1", mtu=9000)


def _fix_pg(lab):
    res = lab.act("create_portgroup", name=vs.PG, vlan=200, switch=vs.DVS)
    nic = lab.vm(vs.NEWVM)["nics"][0]["id"]
    lab.act("edit_nic", vm_name=vs.NEWVM, nic_id=nic, network_id=res["network_id"])


def _fix_snap(lab):
    lab.act("expand_datastore", datastore=vs.DS_NFS, gb=500)
    for sid in ("snap-p1", "snap-p2"):
        lab.act("delete_snapshot", vm_name="db-prod-01", snapshot_id=sid)["ok"]
    lab.act("consolidate_snapshots", vm_name="db-prod-01")


def _fix_add_disk(lab):
    res = lab.act("add_disk", vm_name="web-prod-01", size_gb=120, provisioning="thick", datastore_id="ds-02", thin=False)
    for act in ("guest_rescan_scsi", "guest_format_disk", "guest_mount_disk"):
        lab.act(act, vm_name="web-prod-01")


FIXES = {
    "datastore-thin-overcommit-full": _fix_thin,
    "storage-vmotion-stuck": _fix_stuck,
    "vmotion-failed": _fix_vmotion,
    "vsan-disk-group-unclaimed": _fix_vsan,
    "distributed-switch-mtu": _fix_dvs,
    "vmware-create-portgroup": _fix_pg,
    "vm-snapshot-delete-failed": _fix_snap,
    "vmware-add-disk": _fix_add_disk,
}


class FamilyLabTests(SimpleTestCase):
    def test_registered(self):
        self.assertLessEqual(set(FIXES), set(vl.LABS))

    def test_each_lab_fails_untouched_passes_after_its_fix_with_every_task_done(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                lab = _Lab(slug)
                ok, msg = lab.verdict()
                self.assertFalse(ok, msg)
                self.assertFalse(all(lab.tasks().values()))
                self.assertNotIn("production VM", msg)
                fix(lab)
                ok, msg = lab.verdict()
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(lab.tasks().values()), lab.tasks())


class ThinOvercommitTests(SimpleTestCase):
    def test_start_state_is_derived_from_the_disks(self):
        lab = _Lab("datastore-thin-overcommit-full")
        ds = _ds(lab, vs.DS_SSD)
        self.assertEqual(vs.ds_provisioned(lab.state(), ds), 2920.0)
        self.assertGreater(vs.overcommit_pct(lab.state(), ds), 250)
        used = sum(vs.vm_used_on(v, ds["id"]) for v in lab.state()["vms"])
        self.assertAlmostEqual(ds["free_gb"], 1024 - used - 20, places=1)
        view = vmw.get_state(lab.sid, lab.slug)["inventory"]
        self.assertEqual(next(d for d in view["datastores"] if d["name"] == vs.DS_SSD)["overcommit_pct"], 285.2)

    def test_retry_before_there_is_room_is_refused_and_cancel_loses_the_vm(self):
        lab = _Lab("datastore-thin-overcommit-full")
        res = lab.act("answer_question", vm_name=vs.REPORT, choice="Retry")
        self.assertFalse(res["ok"])
        self.assertIn("still has no space", res["error"])
        self.assertIn("Choose one", lab.act("answer_question", vm_name=vs.REPORT, choice="maybe")["error"])
        lab.act("answer_question", vm_name=vs.REPORT, choice="Cancel")
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("powered off", msg)

    def test_one_move_is_not_enough_and_accounting_follows_the_disks(self):
        lab = _Lab("datastore-thin-overcommit-full")
        src, dst = _ds(lab, vs.DS_SSD)["free_gb"], _ds(lab, vs.DS_NFS)["free_gb"]
        _svmotion(lab, vs.ANALYTICS, vs.DS_NFS)
        self.assertAlmostEqual(_ds(lab, vs.DS_SSD)["free_gb"], src + 200, places=1)
        self.assertAlmostEqual(_ds(lab, vs.DS_NFS)["free_gb"], dst - 200, places=1)
        self.assertEqual(lab.vm(vs.ANALYTICS)["datastore_id"], "ds-02")
        self.assertTrue(all(d["datastore_id"] == "ds-02" for d in lab.vm(vs.ANALYTICS)["disks"]))
        t = lab.tasks()
        self.assertTrue(t["space"])      # 214 GB / 1024 = 20.9%
        self.assertFalse(t["overcommit"])  # 1920 GB provisioned = 187%
        self.assertFalse(t["resume"])
        self.assertFalse(lab.verdict()[0])

    def test_adding_capacity_is_a_valid_second_route(self):
        lab = _Lab("datastore-thin-overcommit-full")
        lab.act("expand_datastore", datastore=vs.DS_SSD, gb=1500)
        lab.act("answer_question", vm_name=vs.REPORT, choice="Retry")
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_storage_vmotion_needs_room_and_a_datastore_the_host_can_see(self):
        lab = _Lab("datastore-thin-overcommit-full")
        # datastore-local-esxi01 is mounted on esxi-01 only: the VM runs there, so it is a legal destination (480 GB, 320 free)
        small = lab.act("start_storage_vmotion", vm_name=vs.REPORT, target_datastore=vs.DS_LOCAL)
        self.assertFalse(small["ok"])
        self.assertIn("Insufficient disk space", small["error"])
        self.assertIn("already lives", lab.act("start_storage_vmotion", vm_name=vs.REPORT, target_datastore=vs.DS_SSD)["error"])
        # a VM on esxi-02 cannot use the esxi-01-only datastore
        lab.act("migrate_vm", vm_name=vs.SANDBOX, target_host=ESXI2)
        refused = lab.act("start_storage_vmotion", vm_name=vs.SANDBOX, target_datastore=vs.DS_LOCAL)
        self.assertFalse(refused["ok"])
        self.assertIn("not mounted", refused["error"])


class StuckStorageVmotionTests(SimpleTestCase):
    def test_resume_without_room_names_the_cause_and_changes_nothing(self):
        lab = _Lab("storage-vmotion-stuck")
        before = _ds(lab, vs.DS_NFS)["free_gb"]
        self.assertEqual(before, 6.0)
        res = lab.act("advance_storage_vmotion", vm_name="api-prod-01", step=25)
        self.assertFalse(res["ok"])
        self.assertIn("stalled at 47%", res["error"])
        self.assertEqual(_ds(lab, vs.DS_NFS)["free_gb"], before)
        view = vmw.get_state(lab.sid, lab.slug)["inventory"]
        banner = next(v for v in view["vms"] if v["name"] == "api-prod-01")["storage_vmotion"]
        self.assertEqual((banner["status"], banner["progress"]), ("stalled", 47))
        self.assertIn("Waiting for space", banner["detail"])

    def test_cancel_rolls_back_and_a_second_destination_finishes_the_job(self):
        lab = _Lab("storage-vmotion-stuck")
        before = _ds(lab, vs.DS_NFS)["free_gb"]
        self.assertTrue(lab.act("cancel_storage_vmotion", vm_name="api-prod-01")["ok"])
        self.assertAlmostEqual(_ds(lab, vs.DS_NFS)["free_gb"], before + 17.9, places=1)
        self.assertEqual(lab.vm("api-prod-01")["datastore_id"], "ds-01")
        self.assertEqual(lab.tasks(), {"task": True, "moved": False, "room": True})
        self.assertFalse(lab.verdict()[0])
        self.assertIn("No storage vMotion", lab.act("cancel_storage_vmotion", vm_name="api-prod-01")["error"])
        _svmotion(lab, "api-prod-01", vs.DS_LOCAL)
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_finishing_on_the_full_datastore_leaves_it_critical(self):
        lab = _Lab("storage-vmotion-stuck")
        lab.act("expand_datastore", datastore=vs.DS_NFS, gb=20)  # enough to finish (20.1 GB left), not enough to be healthy
        _resume(lab)
        t = lab.tasks()
        self.assertTrue(t["task"] and t["moved"])
        self.assertFalse(t["room"])
        self.assertIn("critical", lab.verdict()[1])

    def test_powering_off_breaks_the_live_move_rule(self):
        lab = _Lab("storage-vmotion-stuck")
        lab.act("cancel_storage_vmotion", vm_name="api-prod-01")
        lab.act("power_off", vm_name="api-prod-01")
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("live move", msg)


class VmotionFailedTests(SimpleTestCase):
    def _checks(self, lab):
        res = lab.act("vmotion_precheck", vm_name="api-prod-01", target_host=ESXI2)
        return {c["name"]: c for c in res["checks"]}, res["ready"]

    def test_precheck_reports_the_real_causes(self):
        lab = _Lab("vmotion-failed")
        checks, ready = self._checks(lab)
        self.assertFalse(ready)
        self.assertFalse(checks["Network"]["passed"])
        self.assertIn("Isolated-300", checks["Network"]["detail"])
        self.assertFalse(checks["Devices"]["passed"])
        self.assertIn("datastore-local-esxi01", checks["Devices"]["detail"])
        self.assertTrue(checks["Storage"]["passed"])

    def test_migrate_is_refused_with_the_first_failed_check(self):
        lab = _Lab("vmotion-failed")
        res = lab.act("migrate_vm", vm_name="api-prod-01", target_host=ESXI2)
        self.assertFalse(res["ok"])
        self.assertIn("not possible", res["error"])
        self.assertEqual(lab.vm("api-prod-01")["host_id"], "host-01")

    def test_each_cause_must_be_fixed_and_the_tasks_say_which(self):
        lab = _Lab("vmotion-failed")
        cd = lab.vm("api-prod-01")["cdroms"][0]["id"]
        lab.act("remove_cdrom", vm_name="api-prod-01", cdrom_id=cd)
        self.assertEqual(lab.tasks(), {"media": True, "network": False, "moved": False})
        res = lab.act("migrate_vm", vm_name="api-prod-01", target_host=ESXI2)
        self.assertIn("Network", res["error"])

    def test_cold_migration_works_but_breaks_the_no_downtime_rule(self):
        lab = _Lab("vmotion-failed")
        _fix = lab.vm("api-prod-01")
        nic = _fix["nics"][0]["id"]
        lab.act("edit_nic", vm_name="api-prod-01", nic_id=nic, network_id="net-02")
        lab.act("power_off", vm_name="api-prod-01")
        self.assertTrue(lab.act("migrate_vm", vm_name="api-prod-01", target_host=ESXI2)["ok"])
        lab.act("power_on", vm_name="api-prod-01")
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("without downtime", msg)


class VsanTests(SimpleTestCase):
    def test_cache_must_be_flash_and_the_boot_device_cannot_be_claimed(self):
        lab = _Lab("vsan-disk-group-unclaimed")
        res = lab.act("vsan_create_disk_group", host_name=ESXI2, cache_disk="naa.5000c500b2", capacity_disks=["naa.5000c500b3"])
        self.assertIn("requires flash", res["error"])
        boot = lab.act("vsan_create_disk_group", host_name=ESXI2, cache_disk="naa.5000c500b1", capacity_disks=["naa.5000c500b4"])
        self.assertIn("not eligible", boot["error"])
        self.assertIn("boot", boot["error"])
        self.assertIn("Select one flash", lab.act("vsan_create_disk_group", host_name=ESXI2, capacity_disks=["naa.5000c500b2"])["error"])
        self.assertIn("between 1 and 7", lab.act("vsan_create_disk_group", host_name=ESXI2, cache_disk="naa.5000c500b1")["error"])
        self.assertIn("not an unclaimed disk", lab.act("vsan_create_disk_group", host_name=ESXI2, cache_disk="naa.5000c500a1", capacity_disks=["naa.5000c500b2"])["error"])

    def test_one_capacity_disk_is_not_enough_for_ftt1_then_adding_the_other_passes(self):
        lab = _Lab("vsan-disk-group-unclaimed")
        lab.act("vsan_create_disk_group", host_name=ESXI2, cache_disk="naa.5000c500b1", capacity_disks=["naa.5000c500b2"])
        t = lab.tasks()
        self.assertTrue(t["group"])
        self.assertFalse(t["claimed"])
        self.assertFalse(t["capacity"])
        self.assertIn("naa.5000c500b3", lab.verdict()[1])
        self.assertTrue(lab.act("vsan_add_capacity_disk", host_name=ESXI2, disk_id="naa.5000c500b3")["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_health_is_derived_not_stored(self):
        lab = _Lab("vsan-disk-group-unclaimed")
        before = vmw.get_state(lab.sid, lab.slug)["inventory"]["vsan"]
        self.assertEqual((before["health"], before["capacity_raw_tb"]), ("warning", 3.6))
        _fix_vsan(lab)
        after = vmw.get_state(lab.sid, lab.slug)["inventory"]["vsan"]
        self.assertEqual((after["health"], after["cluster_status"], after["capacity_raw_tb"]), ("healthy", "online", 7.2))
        self.assertIn("not an unclaimed", lab.act("vsan_add_capacity_disk", host_name=ESXI2, disk_id="naa.5000c500b3")["error"])


class DvsMtuTests(SimpleTestCase):
    def test_precheck_names_the_mismatch(self):
        lab = _Lab("distributed-switch-mtu")
        res = lab.act("vmotion_precheck", vm_name="monitor-prod-01", target_host=ESXI1)
        net = next(c for c in res["checks"] if c["name"] == "vMotion network")
        self.assertFalse(net["passed"])
        self.assertIn("cluster standard is 9000", net["detail"])
        refused = lab.act("migrate_vm", vm_name="monitor-prod-01", target_host=ESXI1)
        self.assertIn("vMotion network", refused["error"])

    def test_each_hop_must_be_fixed(self):
        lab = _Lab("distributed-switch-mtu")
        lab.act("update_dvs", dvs_name=vs.DVS, mtu=9000)
        self.assertEqual(lab.tasks(), {"switch": True, "vmk": False, "path": False})
        self.assertIn(ESXI2, lab.verdict()[1])
        lab2 = _Lab("distributed-switch-mtu")
        lab2.act("set_vmkernel_mtu", host_name=ESXI2, vmk="vmk1", mtu=9000)
        self.assertEqual(lab2.tasks(), {"switch": False, "vmk": True, "path": False})

    def test_lowering_everything_to_1500_removes_the_mismatch_but_not_the_policy(self):
        lab = _Lab("distributed-switch-mtu")
        lab.act("set_vmkernel_mtu", host_name=ESXI1, vmk="vmk1", mtu=1500)
        self.assertTrue(lab.act("migrate_vm", vm_name="monitor-prod-01", target_host=ESXI1)["ok"] is False)  # still below 9000
        self.assertFalse(lab.verdict()[0])

    def test_input_is_validated(self):
        lab = _Lab("distributed-switch-mtu")
        self.assertIn("between 1280 and 9000", lab.act("update_dvs", dvs_name=vs.DVS, mtu=12000)["error"])
        self.assertIn("whole number", lab.act("update_dvs", dvs_name=vs.DVS, mtu="jumbo")["error"])
        self.assertIn("between 576 and 9000", lab.act("set_vmkernel_mtu", host_name=ESXI2, vmk="vmk1", mtu=100)["error"])
        self.assertIn("not found", lab.act("set_vmkernel_mtu", host_name=ESXI2, vmk="vmk9", mtu=1500)["error"])
        self.assertIn("Host not found", lab.act("set_vmkernel_mtu", host_name="nope", vmk="vmk1", mtu=1500)["error"])


class PortGroupTests(SimpleTestCase):
    def test_validation(self):
        lab = _Lab("vmware-create-portgroup")
        self.assertIn("between 0 and 4094", lab.act("create_portgroup", name=vs.PG, vlan=5000, switch=vs.DVS)["error"])
        self.assertIn("whole number", lab.act("create_portgroup", name=vs.PG, vlan="two hundred", switch=vs.DVS)["error"])
        self.assertIn("name is required", lab.act("create_portgroup", name=" ", vlan=200, switch=vs.DVS)["error"])
        self.assertIn("not found", lab.act("create_portgroup", name=vs.PG, vlan=200, switch="dvSwitch-Nope")["error"])
        self.assertIn("already exists", lab.act("create_portgroup", name="Prod-VLAN-120", vlan=120, switch=vs.DVS)["error"])

    def test_wrong_vlan_and_wrong_switch_are_named(self):
        lab = _Lab("vmware-create-portgroup")
        lab.act("create_portgroup", name=vs.PG, vlan=20, switch=vs.DVS)
        self.assertIn("VLAN 20", lab.verdict()[1])
        lab2 = _Lab("vmware-create-portgroup")
        lab2.act("create_portgroup", name=vs.PG, vlan=200, switch="vSwitch0")
        self.assertIn("vSwitch0", lab2.verdict()[1])

    def test_creating_it_is_not_enough_the_vm_must_be_attached(self):
        lab = _Lab("vmware-create-portgroup")
        lab.act("create_portgroup", name=vs.PG, vlan=200, switch=vs.DVS)
        self.assertEqual(lab.tasks(), {"create": True, "hosts": True, "attach": False})
        self.assertFalse(lab.verdict()[0])

    def test_moving_a_production_vm_instead_breaks_the_constraint(self):
        lab = _Lab("vmware-create-portgroup")
        res = lab.act("create_portgroup", name=vs.PG, vlan=200, switch=vs.DVS)
        nic = lab.vm("web-prod-01")["nics"][0]["id"]
        lab.act("edit_nic", vm_name="web-prod-01", nic_id=nic, network_id=res["network_id"])
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("web-prod-01", msg)


class SnapshotDeleteFailedTests(SimpleTestCase):
    def test_delete_and_consolidate_need_room(self):
        lab = _Lab("vm-snapshot-delete-failed")
        res = lab.act("consolidate_snapshots", vm_name="db-prod-01")
        self.assertFalse(res["ok"])
        self.assertIn("needs 30 GB", res["error"])
        self.assertIn("120 GB of delta", res["error"])
        self.assertEqual(len(lab.vm("db-prod-01")["snapshots"]), 3)
        # a delete needs a quarter of the snapshot's size free; with almost nothing free it is refused too
        entry = vmw._load_session(lab.sid)
        next(d for d in entry["state"]["datastores"] if d["name"] == vs.DS_NFS)["free_gb"] = 3.0
        vmw._save_session(lab.sid, entry)
        res = lab.act("delete_snapshot", vm_name="db-prod-01", snapshot_id="snap-p1")
        self.assertFalse(res["ok"])
        self.assertIn("not enough space", res["error"])
        self.assertEqual(len(lab.vm("db-prod-01")["snapshots"]), 3)

    def test_deleting_the_stale_snapshots_frees_enough_room_to_consolidate(self):
        """A second valid route: the deletes themselves return space, so no capacity has to be added."""
        lab = _Lab("vm-snapshot-delete-failed")
        self.assertTrue(lab.act("delete_snapshot", vm_name="db-prod-01", snapshot_id="snap-p1")["ok"])
        self.assertAlmostEqual(lab.vm("db-prod-01")["orphan_gb"], 131.2, places=1)  # a big delete strands more delta
        self.assertTrue(lab.act("delete_snapshot", vm_name="db-prod-01", snapshot_id="snap-p2")["ok"])
        self.assertTrue(lab.act("consolidate_snapshots", vm_name="db-prod-01")["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_freeing_space_by_moving_another_vm_works_too(self):
        lab = _Lab("vm-snapshot-delete-failed")
        _svmotion(lab, "monitor-prod-01", vs.DS_SSD)
        for sid in ("snap-p1", "snap-p2"):
            self.assertTrue(lab.act("delete_snapshot", vm_name="db-prod-01", snapshot_id=sid)["ok"])
        self.assertTrue(lab.act("consolidate_snapshots", vm_name="db-prod-01")["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_revert_destroys_data_and_fails_the_lab(self):
        lab = _Lab("vm-snapshot-delete-failed")
        lab.act("revert_snapshot", vm_name="db-prod-01", snapshot_id="snap-p1")
        _fix_snap(lab)
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("reverted", msg)

    def test_task_order_space_then_chain_then_consolidation(self):
        lab = _Lab("vm-snapshot-delete-failed")
        self.assertEqual(lab.tasks(), {"space": False, "chain": False, "consolidate": False})
        lab.act("expand_datastore", datastore=vs.DS_NFS, gb=500)
        self.assertEqual(lab.tasks(), {"space": True, "chain": False, "consolidate": False})
        alarms = [a["id"] for a in vmw.get_state(lab.sid, lab.slug)["inventory"]["alarms"]]
        self.assertIn("alm-consol-db-prod-01", alarms)
        _fix_snap(lab)
        alarms = [a["id"] for a in vmw.get_state(lab.sid, lab.slug)["inventory"]["alarms"]]
        self.assertNotIn("alm-consol-db-prod-01", alarms)


class AddDiskTests(SimpleTestCase):
    def test_a_thick_disk_does_not_fit_the_default_datastore(self):
        lab = _Lab("vmware-add-disk")
        res = lab.act("add_disk", vm_name="web-prod-01", size_gb=120, provisioning="thick", thin=False)
        self.assertFalse(res["ok"])
        self.assertIn("thick disk of 120 GB", res["error"])
        self.assertIn("only 40 GB free", res["error"])
        self.assertIn("between 1 GB", lab.act("add_disk", vm_name="web-prod-01", size_gb=-5)["error"])
        self.assertIn("whole number", lab.act("add_disk", vm_name="web-prod-01", size_gb="big")["error"])
        self.assertIn("Datastore not found", lab.act("add_disk", vm_name="api-prod-01", size_gb=10, datastore_id="ds-nope")["error"])
        self.assertIn("not mounted", lab.act("add_disk", vm_name="db-prod-01", size_gb=10, datastore_id="ds-03")["error"])

    def test_thin_on_the_full_datastore_passes_the_size_task_only(self):
        lab = _Lab("vmware-add-disk")
        self.assertTrue(lab.act("add_disk", vm_name="web-prod-01", size_gb=120, thin=True)["ok"])
        t = lab.tasks()
        self.assertTrue(t["disk"])
        self.assertFalse(t["thick"])
        self.assertFalse(t["placement"])
        self.assertFalse(lab.verdict()[0])

    def test_guest_steps_are_ordered_and_graded(self):
        lab = _Lab("vmware-add-disk")
        lab.act("add_disk", vm_name="web-prod-01", size_gb=120, thin=False, datastore_id="ds-02")
        self.assertFalse(lab.tasks()["guest"])
        self.assertIn("rescan", lab.act("guest_format_disk", vm_name="web-prod-01")["error"])
        lab.act("guest_rescan_scsi", vm_name="web-prod-01")
        self.assertIn("no filesystem", lab.verdict()[1])
        self.assertIn("filesystem before", lab.act("guest_mount_disk", vm_name="web-prod-01")["error"])
        lab.act("guest_format_disk", vm_name="web-prod-01")
        self.assertIn("not mounted", lab.verdict()[1])
        lab.act("guest_mount_disk", vm_name="web-prod-01")
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_the_boot_disk_cannot_be_removed(self):
        lab = _Lab("vmware-add-disk")
        _fix_add_disk(lab)
        boot = next(d for d in lab.vm("web-prod-01")["disks"] if d["scsi_unit"] == 0)
        res = lab.act("remove_disk", vm_name="web-prod-01", disk_id=boot["id"])
        self.assertFalse(res["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])


class LegacyBehaviourTests(SimpleTestCase):
    def test_operations_decline_outside_physics_sessions(self):
        lab = _Lab("vmware-guest-powered-off")  # a core physics lab: still has no `storage_vmotion_jobs`
        self.assertIn("No storage vMotion", lab.act("advance_storage_vmotion")["error"])
        legacy = _Lab("vmware-unregistered-legacy-slug")
        res = legacy.act("start_storage_vmotion", vm_name="web-prod-01", target_datastore=vs.DS_NFS)
        self.assertTrue(res["ok"], res)
        self.assertIn("job_id", res)
        self.assertTrue(legacy.act("create_portgroup", name="X-VLAN-4000", vlan=4000, switch=vs.DVS)["ok"])
        self.assertTrue(legacy.act("update_dvs", dvs_name=vs.DVS, mtu=1500)["ok"])
