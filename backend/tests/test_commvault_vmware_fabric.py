"""Commvault ⇄ VMware linkage: faults live in the VMware session, fixes cross both consoles.

Every lab must fail with no work, fail when only one side is touched, and pass only after the VMware fault is
repaired in VMware AND the backup/restore completes in Commvault.
"""
from django.test import SimpleTestCase

from apps.vmware_sim import commvault_engine as cv
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import fabric_cv as fc
from tests.test_commvault_labs import _Lab

API, DB = "api-prod-01.fixitlab.local", "db-prod-01.fixitlab.local"
WEB, MON = "web-prod-01.fixitlab.local", "monitor-prod-01.fixitlab.local"


def _v(lab, act, **p):
    return vmw.apply_action(lab.sid, act, p)


def _vstate(lab):
    return vmw._load_session(lab.sid)["state"]


def _fix_datastore_full(lab):
    _v(lab, "expand_datastore", datastore="datastore-ssd-01", gb=500)
    lab.act("run_backup", client=API)


def _fix_stale_snapshots(lab):
    snaps = next(v for v in _vstate(lab)["vms"] if v["id"] == "vm-db")["snapshots"]
    _v(lab, "delete_snapshot", vm_id="vm-db", snapshot_id=snaps[-1]["id"])
    lab.act("run_backup", client=DB)


def _fix_deleted_vm(lab):
    _v(lab, "expand_datastore", datastore="datastore-nfs-01", gb=500)
    lab.act("restore_vm", client=DB)
    lab.settle()
    vm = next(v for v in _vstate(lab)["vms"] if v["name"] == "db-prod-01")
    _v(lab, "power_on", vm_id=vm["id"])


def _fix_clean_point(lab):
    _v(lab, "power_off", vm_id="vm-db")
    clean = min((p for p in lab.state()["recovery_points"] if p["client"] == DB and p.get("vm_spec")),
                key=lambda p: p["created_ts"])
    lab.act("restore_vm", client=DB, recovery_point=clean["id"], overwrite=True)
    lab.settle()
    vm = next(v for v in _vstate(lab)["vms"] if v["name"] == "db-prod-01")
    _v(lab, "power_on", vm_id=vm["id"])


def _fix_protect_drill(lab):
    _v(lab, "expand_datastore", datastore="datastore-ssd-01", gb=500)
    for client in (WEB, API, DB, MON):
        lab.act("vsa_add_vm", client=client)  # refused for the one already in the group
        lab.act("run_backup", client=client)
    lab.settle()
    lab.act("restore_vm", client=DB, name="db-prod-01-drill")
    lab.settle()
    vm = next(v for v in _vstate(lab)["vms"] if v["name"] == "db-prod-01-drill")
    _v(lab, "power_on", vm_id=vm["id"])


VMWARE_FIXES = {
    "cv-vmware-restore-clean-point": _fix_clean_point,
    "cv-vmware-project-protect-drill": _fix_protect_drill,
    "cv-vmware-backup-datastore-full": _fix_datastore_full,
    "cv-vmware-backup-stale-snapshots": _fix_stale_snapshots,
    "cv-vmware-restore-deleted-vm": _fix_deleted_vm,
}


class FabricLabTests(SimpleTestCase):
    def _lab(self, slug):
        lab = _Lab(slug)
        self.addCleanup(lab.close)
        return lab

    def test_datastore_full_needs_vmware_fix_then_backup(self):
        lab = self._lab("cv-vmware-backup-datastore-full")
        self.assertFalse(lab.done())
        res = lab.act("run_backup", client=API)
        self.assertFalse(res["ok"])
        self.assertIn("snapshot delta", res["error"])
        self.assertIn("datastore-ssd-01", res["error"])
        # Commvault-side busywork cannot clear a VMware fault.
        lab.act("vsa_add_vm", client=API)
        self.assertFalse(lab.done())
        self.assertTrue(_v(lab, "expand_datastore", datastore="datastore-ssd-01", gb=500)["ok"])
        ok = lab.act("run_backup", client=API)
        self.assertTrue(ok["ok"], ok)
        lab.settle()
        self.assertTrue(lab.done(), lab.msg())
        point = next(p for p in lab.state()["recovery_points"] if p["client"] == API)
        self.assertEqual(point["vm_spec"]["name"], "api-prod-01")

    def test_stale_snapshots_block_backup_until_deleted_in_vmware(self):
        lab = self._lab("cv-vmware-backup-stale-snapshots")
        self.assertEqual(len(_vstate(lab)["vms"][2]["snapshots"]), 3)
        res = lab.act("run_backup", client=DB)
        self.assertFalse(res["ok"])
        self.assertIn("3 snapshots", res["error"])
        self.assertFalse(lab.done())
        snaps = next(v for v in _vstate(lab)["vms"] if v["id"] == "vm-db")["snapshots"]
        self.assertTrue(_v(lab, "delete_snapshot", vm_id="vm-db", snapshot_id=snaps[-1]["id"])["ok"])
        self.assertTrue(lab.act("run_backup", client=DB)["ok"])
        lab.settle()
        self.assertTrue(lab.done(), lab.msg())

    def test_deleted_vm_restore_needs_capacity_then_power_on(self):
        lab = self._lab("cv-vmware-restore-deleted-vm")
        self.assertNotIn("vm-db", [v["id"] for v in _vstate(lab)["vms"]])
        self.assertFalse(lab.done())
        # The datastore that held the VM is too full for its 500 GB disk, and so are the others.
        res = lab.act("restore_vm", client=DB)
        self.assertFalse(res["ok"])
        self.assertIn("has 300 GB free but the VM needs 500 GB", res["error"])
        self.assertFalse(lab.act("restore_vm", client=DB, datastore_id="ds-01")["ok"])
        self.assertTrue(_v(lab, "expand_datastore", datastore="datastore-nfs-01", gb=500)["ok"])
        ok = lab.act("restore_vm", client=DB)
        self.assertTrue(ok["ok"], ok)
        lab.settle()
        self.assertFalse(lab.done())  # restored but still powered off
        self.assertIn("powered off", lab.msg())
        vm = next(v for v in _vstate(lab)["vms"] if v["name"] == "db-prod-01")
        self.assertEqual(vm["restored_by"]["job"], ok["job_id"])
        self.assertTrue(_v(lab, "power_on", vm_id=vm["id"])["ok"])
        self.assertTrue(lab.done(), lab.msg())

    def test_restore_name_clash_and_overwrite_rules(self):
        lab = self._lab("cv-vmware-restore-deleted-vm")
        _v(lab, "expand_datastore", datastore="datastore-nfs-01", gb=1000)
        self.assertTrue(lab.act("restore_vm", client=DB)["ok"])
        lab.settle()
        clash = lab.act("restore_vm", client=DB)
        self.assertFalse(clash["ok"])
        self.assertIn("already exists", clash["error"])
        vm = next(v for v in _vstate(lab)["vms"] if v["name"] == "db-prod-01")
        self.assertTrue(_v(lab, "power_on", vm_id=vm["id"])["ok"])
        self.assertIn("powered on", lab.act("restore_vm", client=DB, overwrite=True)["error"])
        self.assertIn("Nothing to overwrite", lab.act("restore_vm", client=DB, name="nope", overwrite=True)["error"])

    def test_vmware_change_after_launch_fails_the_restore_job(self):
        lab = self._lab("cv-vmware-restore-deleted-vm")
        _v(lab, "expand_datastore", datastore="datastore-nfs-01", gb=500)
        ok = lab.act("restore_vm", client=DB)
        self.assertTrue(ok["ok"])
        vstate = vmw._load_session(lab.sid)
        next(d for d in vstate["state"]["datastores"] if d["id"] == "ds-02")["accessible"] = False
        vmw._save_session(lab.sid, vstate)
        lab.settle()
        job = next(j for j in lab.state()["jobs"] if j["id"] == ok["job_id"])
        self.assertEqual(job["status"], "failed")
        self.assertFalse(job["verified"])
        self.assertNotIn("db-prod-01", [v["name"] for v in _vstate(lab)["vms"]])

    def test_restoring_the_newest_point_brings_the_infection_back(self):
        lab = self._lab("cv-vmware-restore-clean-point")
        self.assertFalse(lab.done())
        self.assertIn("powered on", lab.act("restore_vm", client=DB, overwrite=True)["error"])
        _v(lab, "power_off", vm_id="vm-db")
        self.assertTrue(lab.act("restore_vm", client=DB, overwrite=True)["ok"])  # default = newest point
        lab.settle()
        vm = next(v for v in _vstate(lab)["vms"] if v["name"] == "db-prod-01")
        _v(lab, "power_on", vm_id=vm["id"])
        self.assertIn("after the attack", lab.msg())

    def test_drill_must_not_overwrite_production_and_the_copy_is_its_own_client(self):
        lab = self._lab("cv-vmware-project-protect-drill")
        _fix_protect_drill(lab)
        self.assertTrue(lab.done(), lab.msg())
        names = {c["name"] for c in lab.state()["clients"]}
        self.assertLessEqual({DB, "db-prod-01-drill.fixitlab.local"}, names)
        _v(lab, "power_off", vm_id="vm-db")
        self.assertIn("production db-prod-01", lab.msg())

    def test_group_membership_is_required_and_validated(self):
        lab = self._lab("cv-vmware-backup-datastore-full")
        lab.state()
        entry = cv._load(lab.sid)
        entry["state"]["vsa"]["content"].remove(API)
        cv._save(lab.sid, entry)
        self.assertIn("not in the content of any VSA subclient", lab.act("run_backup", client=API)["error"])
        self.assertTrue(lab.act("vsa_add_vm", client=API)["ok"])
        self.assertIn("already in", lab.act("vsa_add_vm", client=API)["error"])
        self.assertIn("not a VMware VM", lab.act("vsa_add_vm", client="web01")["error"])

    def test_deleted_vm_cannot_be_backed_up(self):
        lab = self._lab("cv-vmware-restore-deleted-vm")
        res = lab.act("run_backup", client=DB)
        self.assertFalse(res["ok"])
        self.assertIn("no longer exists", res["error"])

    def test_restore_of_a_non_vm_point_is_refused(self):
        lab = self._lab("cv-vmware-backup-datastore-full")
        res = lab.act("restore_vm", client="web01")
        self.assertFalse(res["ok"])

    def test_vm_page_blocker_text_matches_the_refusal(self):
        lab = self._lab("cv-vmware-backup-datastore-full")
        view = next(v for v in lab.state()["vmware_vms"] if v["client"] == API)
        self.assertIn("snapshot delta", view["blocker"])
        ok = next(v for v in lab.state()["vmware_vms"] if v["client"] == DB)
        self.assertEqual(ok["blocker"], "")
        self.assertEqual(lab.act("run_backup", client=API)["error"], view["blocker"])

    def test_helpers(self):
        self.assertTrue(fc.linked("CV-VMWARE-x"))
        self.assertFalse(fc.linked("cv-vm-backup-missing-client"))
        self.assertEqual(fc.headroom_gb({"capacity_gb": 2000}), 100.0)
