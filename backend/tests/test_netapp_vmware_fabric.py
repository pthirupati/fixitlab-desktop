"""The NetApp ⇄ VMware fabric: datastores are derived live from the NetApp session of the same lab."""
import uuid

from django.test import SimpleTestCase

from apps.vmware_sim import engine as vmw
from apps.vmware_sim import fabric
from apps.vmware_sim import netapp_engine as na

SLUG = "na-vmware-nfs-datastore-denied"  # any linked lab; its own fault is irrelevant to most tests here
GOOD_RULE = dict(svm="svm-prod", policy="pol_vmware", clientmatch=["192.168.10.11", "192.168.10.12"],
                 ro="sys", rw="sys", superuser="sys")


class _Pair:
    """One lab session with both consoles; `healthy=True` starts from a working cluster (no planted fault)."""

    def __init__(self, slug="ontap-volume-offline"):
        self.sid = str(uuid.uuid4())
        self.slug = slug
        na.get_state(self.sid, slug)
        self.act("login")
        vmw.get_state(self.sid, slug)

    def act(self, action, **p):
        return na.apply_action(self.sid, action, p)

    def vm(self, action, **p):
        return vmw.apply_action(self.sid, action, p)

    def inv(self):
        return vmw.get_state(self.sid, self.slug)["inventory"]

    def ds(self, name):
        return next(d for d in self.inv()["datastores"] if d["name"] == name)

    def netapp(self):
        return na.get_state(self.sid, self.slug)["state"]

    def raw_na(self):
        return na._load(self.sid)["state"]

    def close(self):
        na.drop_session(self.sid)
        vmw.drop_session(self.sid)


class FabricTests(SimpleTestCase):
    def setUp(self):
        self._pairs = []

    def tearDown(self):
        for p in self._pairs:
            p.close()

    def pair(self, slug="ontap-volume-offline"):
        p = _Pair(slug)
        self._pairs.append(p)
        return p

    # ── linking is limited to the NetApp labs ───────────────────────────────

    def test_only_netapp_labs_link_the_consoles(self):
        for slug in ("na-svm-stopped-nfs", "ontap-volume-offline", "na-vmware-vmfs-extend-lun"):
            self.assertTrue(fabric.linked(slug), slug)
        for slug in ("", "vmware-datastore-full", "cv-vm-backup-missing-client", "linux-lvm-extend-vmware-disk-rescan"):
            self.assertFalse(fabric.linked(slug), slug)

    def test_a_standalone_vmware_lab_keeps_its_own_datastores(self):
        sid = str(uuid.uuid4())
        try:
            inv = vmw.get_state(sid, "vmware-datastore-full")["inventory"]
            ds = {d["name"]: d for d in inv["datastores"]}
            self.assertEqual(ds["datastore-nfs-01"]["capacity_gb"], 4096)
            self.assertNotIn("backing", ds["datastore-nfs-01"])
            self.assertTrue(vmw.apply_action(sid, "create_datastore", {"name": "plain", "type": "NFS", "capacity_gb": 100})["ok"])
        finally:
            vmw.drop_session(sid)

    def test_a_linked_datastore_reports_the_arrays_numbers_and_the_esxi_identities(self):
        p = self.pair()
        nfs = p.ds("datastore-nfs-01")
        self.assertEqual(nfs["backing"]["volume"], "vol_vmware_nfs")
        self.assertEqual((nfs["capacity_gb"], nfs["free_gb"]), (fabric.NFS_SIZE_GB, fabric.NFS_SIZE_GB - fabric.NFS_USED_GB))
        self.assertTrue(nfs["accessible"])
        self.assertEqual(sorted(nfs["mounted_hosts"]), ["host-01", "host-02"])
        hosts = {h["id"]: h for h in p.inv()["hosts"]}
        self.assertEqual(hosts["host-02"]["vmk_ip"], "192.168.10.12")
        self.assertTrue(hosts["host-01"]["iqn"].startswith("iqn.1998-01.com.vmware:"))
        self.assertEqual({d["name"] for d in p.inv()["datastores"] if d.get("backing")}, {"datastore-nfs-01", "datastore-ssd-01"})

    def test_the_netapp_console_shows_who_consumes_its_objects(self):
        p = self.pair()
        st = p.netapp()
        vol = next(v for v in st["volumes"] if v["name"] == "vol_vmware_nfs")
        self.assertEqual(vol["consumers"], ["VMware datastore datastore-nfs-01 (2 VMs)"])
        lun = next(l for l in st["luns"] if l["path"] == fabric.SAN_LUN)
        self.assertIn("datastore-ssd-01", lun["consumers"][0])
        self.assertEqual([h["name"] for h in st["vmware"]["hosts"]], ["esxi-01.fixitlab.local", "esxi-02.fixitlab.local"])
        self.assertNotIn("inventory", st["vmware"])  # the raw vCenter inventory never goes to the storage console
        ds = next(d for d in st["vmware"]["datastores"] if d["name"] == "datastore-nfs-01")
        self.assertEqual({v["name"] for v in ds["vms"]}, {"db-prod-01", "monitor-prod-01"})

    # ── NFS datastore health is derived from the array ──────────────────────

    def test_removing_the_export_rule_makes_the_datastore_inaccessible_in_vcenter(self):
        p = self.pair()
        self.assertTrue(p.act("delete_export_rule", svm="svm-prod", policy="pol_vmware", index=1)["ok"])
        nfs = p.ds("datastore-nfs-01")
        self.assertFalse(nfs["accessible"])
        self.assertEqual(nfs["mounted_hosts"], [])
        self.assertIn("no rule in export policy pol_vmware matches 192.168.10.11", nfs["inaccessible_reason"])
        vm = next(v for v in p.inv()["vms"] if v["name"] == "db-prod-01")
        self.assertEqual(vm["storage_state"], "inaccessible")
        self.assertTrue(any(a["entity"] == "datastore-nfs-01" and a["status"] == "active" for a in p.inv()["alarms"]))
        # …and the disk operation is refused with the reason
        res = p.vm("add_disk", vm_name="db-prod-01", size_gb=10, datastore_id="ds-02")
        self.assertFalse(res["ok"])
        self.assertIn("inaccessible", res["error"])
        # restoring the rule restores the datastore with no action in vCenter
        p.act("add_export_rule", **GOOD_RULE, index=1)
        self.assertTrue(p.ds("datastore-nfs-01")["accessible"])
        self.assertFalse(any(a["entity"] == "datastore-nfs-01" for a in p.inv()["alarms"] if a.get("id", "").startswith("fabric-")))

    def test_a_rule_without_superuser_mounts_read_only(self):
        p = self.pair()
        p.act("modify_export_rule", svm="svm-prod", policy="pol_vmware", index=1, superuser="none")
        nfs = p.ds("datastore-nfs-01")
        self.assertTrue(nfs["accessible"])
        self.assertTrue(nfs["read_only"])
        self.assertIn("superuser", nfs["inaccessible_reason"])
        res = p.vm("add_disk", vm_name="db-prod-01", size_gb=10, datastore_id="ds-02")
        self.assertIn("read-only", res["error"])

    def test_stopping_the_svm_or_offlining_the_volume_takes_the_datastore_down(self):
        p = self.pair()
        p.act("offline_volume", name="vol_vmware_nfs")
        self.assertFalse(p.ds("datastore-nfs-01")["accessible"])
        self.assertIn("offline", p.ds("datastore-nfs-01")["inaccessible_reason"])
        p.act("online_volume", name="vol_vmware_nfs")
        self.assertTrue(p.ds("datastore-nfs-01")["accessible"])
        entry = na._load(p.sid)  # the simulator has no stop-SVM action; plant the fault directly
        next(x for x in entry["state"]["svms"] if x["name"] == "svm-prod")["state"] = "stopped"
        na._save(p.sid, entry)
        self.assertFalse(p.ds("datastore-nfs-01")["accessible"])
        self.assertFalse(p.ds("datastore-ssd-01")["accessible"])  # the iSCSI datastore sits on the same SVM

    def test_nfs_datastore_capacity_follows_the_volume_and_cannot_be_extended_in_vcenter(self):
        p = self.pair()
        before = p.ds("datastore-nfs-01")
        res = p.vm("expand_datastore", datastore="datastore-nfs-01", gb=100)
        self.assertFalse(res["ok"])
        self.assertIn("Grow the volume on the NetApp", res["error"])
        self.assertTrue(p.act("resize_volume", name="vol_vmware_nfs", size_gb=1200)["ok"])
        after = p.ds("datastore-nfs-01")
        self.assertEqual(after["capacity_gb"], 1200)
        self.assertEqual(after["free_gb"], before["free_gb"] + 400)

    def test_vcenter_provisioning_is_charged_to_the_netapp_volume(self):
        p = self.pair()
        used0 = next(v for v in p.netapp()["volumes"] if v["name"] == "vol_vmware_nfs")["used_gb"]
        self.assertTrue(p.vm("add_disk", vm_name="db-prod-01", size_gb=100, provisioning="thick", datastore_id="ds-02")["ok"])
        used1 = next(v for v in p.netapp()["volumes"] if v["name"] == "vol_vmware_nfs")["used_gb"]
        self.assertEqual(used1, used0 + 100)
        res = p.vm("add_disk", vm_name="db-prod-01", size_gb=500, provisioning="thick", datastore_id="ds-02")
        self.assertFalse(res["ok"])
        self.assertIn("only", res["error"])

    # ── VMFS / iSCSI ────────────────────────────────────────────────────────

    def test_unmapping_the_initiator_drops_only_that_host(self):
        p = self.pair()
        p.act("remove_initiator", igroup="ig_esxi", initiator=fabric.ESXI_HOSTS[1]["iqn"])
        ssd = p.ds("datastore-ssd-01")
        self.assertTrue(ssd["accessible"])  # esxi-01 still has it
        self.assertEqual(ssd["mounted_hosts"], ["host-01"])
        self.assertEqual(ssd["host_status"]["host-02"]["state"], "inaccessible")
        self.assertIn("not mapped to an initiator group containing", ssd["host_status"]["host-02"]["reason"])

    def test_vmfs_extension_needs_volume_then_lun_then_rescan_then_the_extend_action(self):
        p = self.pair()
        lun = fabric.SAN_LUN
        res = p.vm("expand_datastore", datastore="datastore-ssd-01")
        self.assertIn("Grow the LUN on the array", res["error"])
        res = p.act("resize_lun", path=lun, size_gb=900)
        self.assertFalse(res["ok"])
        self.assertIn("grow the volume first", res["error"])
        self.assertTrue(p.act("resize_volume", name="vol_vmware_san", size_gb=1000)["ok"])
        self.assertTrue(p.act("resize_lun", path=lun, size_gb=900)["ok"])
        # vCenter does not see array-side growth until the host rescans
        self.assertEqual(p.ds("datastore-ssd-01")["expandable_gb"], 0)
        self.assertIn("Grow the LUN", p.vm("expand_datastore", datastore="datastore-ssd-01")["error"])
        self.assertTrue(p.vm("rescan_hba")["ok"])
        self.assertEqual(p.ds("datastore-ssd-01")["expandable_gb"], 300)
        before = p.ds("datastore-ssd-01")
        res = p.vm("expand_datastore", datastore="datastore-ssd-01")
        self.assertTrue(res["ok"], res)
        after = p.ds("datastore-ssd-01")
        self.assertEqual((after["capacity_gb"], after["free_gb"]), (900, before["free_gb"] + 300))
        self.assertEqual(after["expandable_gb"], 0)

    def test_the_console_rescan_button_discovers_new_devices_like_rescan_hba(self):
        p = self.pair()
        p.act("create_volume", name="vol_fin", svm="svm-prod", aggregate="aggr1", size_gb=600)
        p.act("create_lun", volume="vol_fin", size_gb=500, os_type="vmware", path="/vol/vol_fin/l1")
        p.act("map_lun", path="/vol/vol_fin/l1", igroup="ig_esxi")
        self.assertTrue(p.vm("rescan_storage", host_id="host-01")["ok"])
        vis = {(d["host_id"], d["path"]): d["visible"] for d in p.inv()["fabric"]["devices"]}
        self.assertTrue(vis[("host-01", "/vol/vol_fin/l1")])
        self.assertFalse(vis[("host-02", "/vol/vol_fin/l1")])  # only the host that rescanned has discovered it

    def test_a_lun_cannot_be_shrunk_and_cannot_outgrow_its_volume(self):
        p = self.pair()
        self.assertIn("destroy data", p.act("resize_lun", path=fabric.SAN_LUN, size_gb=300)["error"])
        self.assertFalse(p.act("resize_lun", path=fabric.SAN_LUN, size_gb=701)["ok"])
        self.assertFalse(p.act("resize_lun", path="/vol/nope/x", size_gb=10)["ok"])

    # ── creating datastores ─────────────────────────────────────────────────

    def test_new_nfs_datastore_is_validated_against_the_array(self):
        p = self.pair()
        p.act("create_volume", name="vol_new", svm="svm-prod", aggregate="aggr1", size_gb=100)
        base = dict(name="ds-new", type="NFS", folder="/vol_new", server="10.0.10.50")
        self.assertIn("unable to connect", p.vm("create_datastore", **{**base, "server": "10.9.9.9"})["error"])
        self.assertIn("denied by the NFS server", p.vm("create_datastore", **{**base, "folder": "/missing"})["error"])
        # the new volume uses the default export policy (10.0.0.0/24), which excludes the ESXi hosts
        denied = p.vm("create_datastore", **base)
        self.assertFalse(denied["ok"])
        self.assertIn("failed on esxi-01.fixitlab.local", denied["error"])
        self.assertIn("no rule in export policy default matches 192.168.10.11", denied["error"])
        p.act("add_export_rule", svm="svm-prod", policy="default", clientmatch=["192.168.10.0/24"], rw="sys", ro="sys", superuser="sys")
        ok = p.vm("create_datastore", **base)
        self.assertTrue(ok["ok"], ok)
        new = p.ds("ds-new")
        self.assertEqual(new["backing"]["volume"], "vol_new")
        self.assertEqual(new["capacity_gb"], 100)
        self.assertTrue(new["accessible"])
        self.assertIn("already exists", p.vm("create_datastore", **base)["error"])

    def test_linked_nfs_or_vmfs_datastore_must_name_real_storage(self):
        p = self.pair()
        self.assertIn("Select the storage first", p.vm("create_datastore", name="x", type="NFS", capacity_gb=10)["error"])
        self.assertIn("Select the storage first", p.vm("create_datastore", name="x", type="VMFS", capacity_gb=10)["error"])

    def test_new_vmfs_datastore_needs_a_mapped_and_rescanned_device(self):
        p = self.pair()
        p.act("create_volume", name="vol_fin", svm="svm-prod", aggregate="aggr1", size_gb=600)
        p.act("create_lun", volume="vol_fin", size_gb=500, os_type="vmware", path="/vol/vol_fin/l1")
        path = "/vol/vol_fin/l1"
        self.assertIn("No VMFS-capable device", p.vm("create_datastore", name="fin", type="VMFS", device=path)["error"])
        p.act("map_lun", path=path, igroup="ig_esxi")
        self.assertFalse(p.vm("create_datastore", name="fin", type="VMFS", device=path)["ok"])  # mapped but not rescanned
        devices = {(d["host_id"], d["path"]): d for d in p.inv()["fabric"]["devices"]}
        self.assertFalse(devices[("host-01", path)]["visible"])
        p.vm("rescan_hba")
        devices = {(d["host_id"], d["path"]): d for d in p.inv()["fabric"]["devices"]}
        self.assertTrue(devices[("host-01", path)]["visible"])
        res = p.vm("create_datastore", name="fin", type="VMFS", device=path)
        self.assertTrue(res["ok"], res)
        self.assertEqual(p.ds("fin")["capacity_gb"], 500)
        self.assertIn("already hosts", p.vm("create_datastore", name="fin2", type="VMFS", device=path)["error"])

    def test_a_lun_mapped_to_other_initiators_is_not_a_device_for_esxi(self):
        p = self.pair()
        lun = next(l for l in p.raw_na()["luns"] if l["path"] == "/vol/vol_db_data/lun0")
        self.assertNotIn(lun["path"], {d["path"] for d in p.inv()["fabric"]["devices"]})


class ScenarioHintCommandTests(SimpleTestCase):
    """The CLI strings the cross-technology labs print in their hints must actually work."""

    def run_cli(self, pair, cmd):
        res = na.run_command(pair.sid, cmd)
        self.assertEqual(res["rc"], 0, f"{cmd!r} -> {res}")
        return res

    def test_the_hint_commands_execute_and_change_the_live_datastores(self):
        p = _Pair("ontap-volume-offline")
        try:
            self.run_cli(p, "volume size -vserver svm-prod -volume vol_vmware_san -new-size 1000GB")
            self.run_cli(p, "lun resize -path /vol/vol_vmware_san/ds01 -size 900GB")
            p.vm("rescan_hba")
            self.assertEqual(p.ds("datastore-ssd-01")["expandable_gb"], 300)
            self.run_cli(p, "volume create -vserver svm-prod -volume vol_fin -aggregate aggr1 -size 1000GB")
            self.run_cli(p, "lun create -path /vol/vol_fin/fin01 -size 500GB -ostype vmware")
            self.run_cli(p, "lun map -path /vol/vol_fin/fin01 -igroup ig_esxi")
            lun = next(l for l in p.raw_na()["luns"] if l["path"] == "/vol/vol_fin/fin01")
            self.assertEqual(lun["igroups"], ["ig_esxi"])  # mapped to the existing group, no stray igroup created
            self.assertEqual([g["name"] for g in p.raw_na()["igroups"]].count("ig_esxi"), 1)
            self.run_cli(p, "lun igroup add -igroup ig_esxi -initiator iqn.1998-01.com.vmware:esxi-03")
            self.run_cli(p, "lun igroup remove -igroup ig_esxi -initiator iqn.1998-01.com.vmware:esxi-03")
            self.run_cli(p, "vserver export-policy rule modify -vserver svm-prod -policyname pol_vmware -ruleindex 1 -superuser none")
            self.assertTrue(p.ds("datastore-nfs-01")["read_only"])
            self.run_cli(p, "vserver export-policy rule create -vserver svm-prod -policyname pol_vmware -clientmatch 192.168.10.11,192.168.10.12 -rorule sys -rwrule sys -superuser sys -ruleindex 2")
        finally:
            p.close()

class NewLabHintCommandTests(SimpleTestCase):
    """The clustershell commands in the snapshot and project labs' hints work as written."""

    def run_cli(self, pair, cmd):
        res = na.run_command(pair.sid, cmd)
        self.assertEqual(res["rc"], 0, f"{cmd!r} -> {res}")

    def test_snapshot_lab_commands(self):
        p = _Pair("na-vmware-snapshots-fill-datastore")
        try:
            for name in ("pre-upgrade.1", "pre-upgrade.2"):
                self.run_cli(p, f"volume snapshot delete -vserver svm-prod -volume vol_vmware_nfs -snapshot {name}")
            self.assertEqual(p.ds("datastore-nfs-01")["free_gb"], 180)
            self.assertTrue(p.vm("power_on", vm_name="monitor-prod-01")["ok"])
            self.run_cli(p, "volume snapshot autodelete modify -vserver svm-prod -volume vol_vmware_nfs -enabled true")
            self.assertTrue(na.validate_netapp_lab(p.sid, p.slug)[0], na.validate_netapp_lab(p.sid, p.slug)[1])
        finally:
            p.close()

    def test_deleting_the_newest_snapshot_is_refused_by_the_grader(self):
        p = _Pair("na-vmware-snapshots-fill-datastore")
        try:
            for name in ("daily.newest", "pre-upgrade.1", "pre-upgrade.2"):
                p.act("delete_snapshot", volume="vol_vmware_nfs", name=name)
            p.vm("power_on", vm_name="monitor-prod-01")
            p.act("modify_autodelete", volume="vol_vmware_nfs", enabled=True)
            ok, why = na.validate_netapp_lab(p.sid, p.slug)
            self.assertFalse(ok)
            self.assertIn("daily.newest", why)
        finally:
            p.close()

    def test_project_lab_commands(self):
        p = _Pair("na-vmware-project-app-datastore")
        try:
            self.run_cli(p, "volume create -vserver svm-prod -volume vol_app_nfs -aggregate aggr1 -size 500GB")
            self.run_cli(p, "volume modify -vserver svm-prod -volume vol_app_nfs -policy pol_vmware")
            self.run_cli(p, "volume autosize -vserver svm-prod -volume vol_app_nfs -mode grow -maximum-size 750GB")
            self.run_cli(p, "volume snapshot create -vserver svm-prod -volume vol_app_nfs -snapshot baseline")
            vol = next(v for v in p.raw_na()["volumes"] if v["name"] == "vol_app_nfs")
            self.assertEqual((vol["policy"], vol["autosize"]["mode"]), ("pol_vmware", "grow"))
            self.assertTrue(any(x["volume"] == "vol_app_nfs" for x in p.raw_na()["snapshots"]))
        finally:
            p.close()
