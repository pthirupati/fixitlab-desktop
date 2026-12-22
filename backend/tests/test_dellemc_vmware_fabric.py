"""The Dell EMC ⇄ VMware fabric: datastores are derived live from the PowerMax session of the same lab."""
import uuid

from django.test import SimpleTestCase

from apps.vmware_sim import dellemc_engine as de
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import fabric_dell as fd
from apps.vmware_sim import fabric as nfab
from apps.vmware_sim import netapp_engine as na

SLUG = "dellemc-vmware-extend-datastore"


class _Pair:
    def __init__(self, slug=SLUG):
        self.sid, self.slug = str(uuid.uuid4()), slug
        de.get_state(self.sid, slug)
        self.act("login")
        vmw.get_state(self.sid, slug)

    def act(self, a, **p):
        return de.apply_action(self.sid, a, p)

    def vm(self, a, **p):
        return vmw.apply_action(self.sid, a, p)

    def inv(self):
        return vmw.get_state(self.sid, self.slug)["inventory"]

    def ds(self, name="datastore-ssd-01"):
        return next(d for d in self.inv()["datastores"] if d["name"] == name)

    def dell(self):
        return de.get_state(self.sid, self.slug)["state"]

    def close(self):
        de.drop_session(self.sid)
        vmw.drop_session(self.sid)


class DellFabricTests(SimpleTestCase):
    def setUp(self):
        self._p = []

    def tearDown(self):
        for p in self._p:
            p.close()

    def pair(self, slug=SLUG):
        p = _Pair(slug)
        self._p.append(p)
        return p

    def test_only_dellemc_vmware_labs_link_the_consoles(self):
        self.assertTrue(fd.linked("dellemc-vmware-new-datastore"))
        for slug in ("", "dellemc-port-offline", "powermax-masking-broken", "na-vmware-vmfs-extend-lun", "vmware-datastore-full"):
            self.assertFalse(fd.linked(slug), slug)

    def test_a_standalone_dell_lab_has_no_esxi_objects_and_a_standalone_vmware_lab_keeps_its_numbers(self):
        p = self.pair("dellemc-port-offline")
        self.assertEqual({h["name"] for h in p.dell()["hosts"]}, {"web01", "db01"})
        self.assertNotIn("vmware", p.dell())
        sid = str(uuid.uuid4())
        try:
            inv = vmw.get_state(sid, "vmware-datastore-full")["inventory"]
            self.assertEqual(next(d for d in inv["datastores"] if d["id"] == "ds-01")["capacity_gb"], 2048)
        finally:
            vmw.drop_session(sid)

    def test_a_linked_datastore_reports_the_arrays_view(self):
        p = self.pair("dellemc-vmware-new-datastore")
        ds = p.ds()
        self.assertEqual(ds["backing"], {"kind": "powermax", "array": "000297900123", "lun": "0E01", "svm": "array 000297900123"})
        self.assertEqual((ds["capacity_gb"], ds["accessible"]), (600, True))
        self.assertEqual(sorted(ds["mounted_hosts"]), ["host-01", "host-02"])
        st = p.dell()
        vol = next(v for v in st["volumes"] if v["id"] == "0E01")
        self.assertEqual(vol["consumers"], ["VMware datastore datastore-ssd-01 (2 VMs)"])
        self.assertNotIn("inventory", st["vmware"])
        self.assertEqual({h["dell_host"] for h in st["vmware"]["hosts"]}, {"esxi-01", "esxi-02"})

    def test_deleting_a_masking_view_takes_one_host_out_and_it_stays_deleted(self):
        p = self.pair("dellemc-vmware-new-datastore")
        self.assertTrue(p.act("delete_masking_view", name="MV_esxi-02")["ok"])
        ds = p.ds()
        self.assertTrue(ds["accessible"])  # esxi-01 still has it
        self.assertEqual(ds["mounted_hosts"], ["host-01"])
        self.assertIn("not in any masking view", ds["host_status"]["host-02"]["reason"])
        p.dell()
        self.assertEqual(p.ds()["mounted_hosts"], ["host-01"])  # refreshing must not re-create the learner's deletion

    def test_losing_every_path_makes_the_datastore_inaccessible_and_blocks_operations(self):
        p = self.pair("dellemc-vmware-new-datastore")
        p.act("set_port_status", port="FA-1D:6", status="offline")
        p.act("set_port_status", port="FA-2D:6", status="offline")
        ds = p.ds()
        self.assertFalse(ds["accessible"])
        self.assertTrue(any(v.get("storage_state") == "inaccessible" for v in p.inv()["vms"] if v["datastore_id"] == "ds-01"))
        res = p.vm("add_disk", vm_name="api-prod-01", size_gb=10, datastore_id="ds-01")
        self.assertIn("inaccessible", res["error"])
        p.act("set_port_status", port="FA-1D:6", status="online")
        self.assertTrue(p.ds()["accessible"])  # a path is enough; no vCenter action needed

    def test_a_write_disabled_volume_mounts_the_datastore_read_only(self):
        p = self.pair("dellemc-vmware-new-datastore")
        entry = de._load(p.sid)
        entry["state"]["srdf"].append({"name": "RDFG-20", "rdfg": 20, "remote_array": "x", "mode": "Asynchronous", "state": "Failed Over", "link": "online",
                                       "pairs": [{"local_volume": "0E01", "remote_volume": "0A03", "invalids_gb": 0}], "storage_group": fd.SG})
        de._save(p.sid, entry)
        ds = p.ds()
        self.assertTrue(ds["read_only"])
        self.assertIn("write disabled", ds["inaccessible_reason"])
        self.assertIn("read-only", p.vm("add_disk", vm_name="api-prod-01", size_gb=10, datastore_id="ds-01")["error"])

    def test_vmfs_extension_needs_volume_then_rescan_then_the_extend_action(self):
        p = self.pair()
        self.assertIn("Expand the volume on the array", p.vm("expand_datastore", datastore="datastore-ssd-01")["error"])
        self.assertTrue(p.act("expand_volume", volume_id="0E01", size_gb=900)["ok"])
        self.assertEqual(p.ds()["expandable_gb"], 0)  # vCenter does not see array-side growth until the hosts rescan
        self.assertIn("Expand the volume", p.vm("expand_datastore", datastore="datastore-ssd-01")["error"])
        self.assertTrue(p.vm("rescan_storage")["ok"])
        self.assertEqual(p.ds()["expandable_gb"], 300)
        before = p.ds()
        res = p.vm("expand_datastore", datastore="datastore-ssd-01")
        self.assertTrue(res["ok"], res)
        after = p.ds()
        self.assertEqual((after["capacity_gb"], after["free_gb"]), (900, before["free_gb"] + 300))

    def test_the_vcenter_rescan_updates_the_arrays_host_scan_record(self):
        p = self.pair("dellemc-vmware-new-datastore")
        p.act("create_storage_group", name="SG_x")
        vid = p.act("create_volume", size_gb=500, storage_group="SG_x")["volume_id"]
        p.act("create_masking_view", name="MV_x1", storage_group="SG_x", host="esxi-01", port_group="PG_esx")
        self.assertNotIn(vid, de._load(p.sid)["state"]["host_scans"]["esxi-01"])
        self.assertIn("No VMFS-capable device", p.vm("create_datastore", name="dsx", type="VMFS", device=vid)["error"])
        p.vm("rescan_storage", host_id="host-01")
        self.assertIn(vid, de._load(p.sid)["state"]["host_scans"]["esxi-01"])
        self.assertNotIn(vid, de._load(p.sid)["state"]["host_scans"]["esxi-02"])  # only the host that rescanned
        # esxi-02 is not masked yet, so the datastore cannot be created on both hosts
        self.assertIn("esxi-02", p.vm("create_datastore", name="dsx", type="VMFS", device=vid)["error"])

    def test_creating_a_datastore_validates_the_device_and_name(self):
        p = self.pair("dellemc-vmware-new-datastore")
        self.assertIn("Select the storage first", p.vm("create_datastore", name="x", type="VMFS", capacity_gb=10)["error"])
        self.assertIn("already hosts", p.vm("create_datastore", name="dup", type="VMFS", device="0E01")["error"])
        self.assertIn("already exists", p.vm("create_datastore", name="datastore-ssd-01", type="VMFS", device="0E01")["error"])
        self.assertIn("No VMFS-capable device", p.vm("create_datastore", name="nope", type="VMFS", device="9999")["error"])


class SeededOnceTests(SimpleTestCase):
    def test_netapp_objects_the_learner_deletes_are_not_recreated(self):
        sid = str(uuid.uuid4())
        try:
            na.get_state(sid, "na-vmware-initiator-missing")
            na.apply_action(sid, "login", {})
            vmw.get_state(sid, "na-vmware-initiator-missing")
            na.apply_action(sid, "remove_initiator", {"igroup": "ig_esxi", "initiator": "iqn.1998-01.com.vmware:esxi-01"})
            na.get_state(sid, "na-vmware-initiator-missing")
            ig = next(g for g in na._load(sid)["state"]["igroups"] if g["name"] == "ig_esxi")
            self.assertNotIn("iqn.1998-01.com.vmware:esxi-01", ig["initiators"])
            self.assertTrue(na._load(sid)["state"].get("fabric_seeded"))
            self.assertFalse(nfab.seed_netapp(na._load(sid)["state"]))  # a second seeding is a no-op
        finally:
            na.drop_session(sid)
            vmw.drop_session(sid)
