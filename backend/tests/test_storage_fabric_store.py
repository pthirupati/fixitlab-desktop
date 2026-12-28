"""NetApp, Dell EMC and Commvault on the shared store: durable, indexed with their dependencies on vCenter objects,
and a change on the array reaching the datastore, its VMs and the backup software."""
from django.core.cache import cache
from django.test import override_settings

from apps.labs.provisioner.simulation import server_identity as si
from apps.labs.provisioner.simulation import sim_store
from apps.vmware_sim import commvault_engine as cv
from apps.vmware_sim import dellemc_engine as de
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import netapp_engine as na
from tests.test_sim_store import LOCMEM, SimStoreTestCase

NA_SLUG = "ontap-volume-offline"
NFS_DS = "datastore-nfs-01"
NFS_VOL = "vol_vmware_nfs"


def _by_id(sid):
    return {r["id"]: r for r in sim_store.resources(sid)}


@override_settings(CACHES=LOCMEM)
class StorageFabricStoreTests(SimStoreTestCase):
    def _netapp(self):
        sid = str(self._session().id)
        na.get_state(sid, NA_SLUG)
        self.assertTrue(na.apply_action(sid, "login", {})["ok"])
        vmw.get_state(sid, NA_SLUG)
        return sid

    def _inventory(self, sid):
        return vmw.get_state(sid, NA_SLUG)["inventory"]

    def test_array_and_commcell_state_survive_a_cleared_cache(self):
        sid = self._netapp()
        cv.get_state(sid)
        cv.apply_action(sid, "login", {})
        self.assertTrue(na.apply_action(sid, "offline_volume", {"name": NFS_VOL})["ok"])
        cache.clear()
        vol = next(v for v in na.get_state(sid, NA_SLUG)["state"]["volumes"] if v["name"] == NFS_VOL)
        self.assertEqual(vol["state"], "offline")
        self.assertTrue(cv.get_state(sid)["state"]["session"]["logged_in"])

    def test_the_index_links_datastores_to_volumes_and_clients_to_vms(self):
        sid = self._netapp()
        cv.get_state(sid)
        rows = _by_id(sid)
        self.assertEqual({r["engine"] for r in rows.values()}, {"vmware", "netapp", "commvault"})
        self.assertTrue(all(dep in rows for r in rows.values() for dep in r["depends_on"]))
        self.assertEqual(rows[f"vmware:datastore:{NFS_DS}"]["depends_on"], [f"netapp:volume:{NFS_VOL}"])
        client = rows["commvault:backup_client:db-prod-01.fixitlab.local"]
        self.assertEqual(client["depends_on"], ["vmware:vm:db-prod-01"])

    def test_offlining_a_volume_updates_datastore_and_vm_without_opening_vcenter(self):
        sid = self._netapp()
        self.assertTrue(na.apply_action(sid, "offline_volume", {"name": NFS_VOL})["ok"])
        rows = _by_id(sid)  # no console read in between
        self.assertEqual(rows[f"netapp:volume:{NFS_VOL}"]["status"], "down")
        self.assertEqual(rows[f"vmware:datastore:{NFS_DS}"]["status"], "down")
        self.assertEqual(rows["vmware:vm:db-prod-01"]["status"], "degraded")
        changed = {e["payload"]["name"] for e in si.consume_events(sid) if e["type"] == "resource.status"}
        self.assertLessEqual({NFS_VOL, NFS_DS, "db-prod-01"}, changed)

    def test_commvault_refuses_to_back_up_a_vm_whose_volume_is_offline(self):
        sid = self._netapp()
        cv.get_state(sid)
        cv.apply_action(sid, "login", {})
        na.apply_action(sid, "offline_volume", {"name": NFS_VOL})
        res = cv.apply_action(sid, "run_backup", {"client": "db-prod-01.fixitlab.local"})
        self.assertFalse(res["ok"])
        self.assertIn("not accessible", res["error"])

    def test_a_volume_filled_on_the_array_stops_vcenter_and_freeing_it_recovers(self):
        sid = self._netapp()
        free = next(d for d in self._inventory(sid)["datastores"] if d["name"] == NFS_DS)["free_gb"]
        self.assertTrue(na.apply_action(sid, "simulate_write", {"volume": NFS_VOL, "gb": free})["ok"])
        inv = self._inventory(sid)
        ds = next(d for d in inv["datastores"] if d["name"] == NFS_DS)
        self.assertEqual(ds["free_gb"], 0)
        vm = next(v for v in inv["vms"] if v["name"] == "db-prod-01")
        self.assertEqual(vm["storage_state"], "full")
        self.assertIn("no more space", vm["storage_note"])
        self.assertTrue(any(a["name"] == "Datastore usage on disk" for a in inv["alarms"]))
        refused = vmw.apply_action(sid, "add_disk", {"vm_name": "db-prod-01", "size_gb": 10, "datastore_id": "ds-02"})
        self.assertIn("no more space", refused["error"])
        self.assertTrue(na.apply_action(sid, "resize_volume", {"name": NFS_VOL, "size_gb": 1000})["ok"])
        inv = self._inventory(sid)
        self.assertEqual(next(d for d in inv["datastores"] if d["name"] == NFS_DS)["free_gb"], 200)
        self.assertNotIn("storage_state", next(v for v in inv["vms"] if v["name"] == "db-prod-01"))

    def test_the_planted_full_datastore_labs_really_start_full(self):
        for slug, name, free in (("na-vmware-nfs-datastore-full", NFS_DS, 40),
                                 ("na-vmware-vmfs-extend-lun", "datastore-ssd-01", 36),
                                 ("na-vmware-snapshots-fill-datastore", NFS_DS, 0)):
            with self.subTest(slug=slug):
                sid = str(self._session().id)
                na.get_state(sid, slug)
                ds = next(d for d in vmw.get_state(sid, slug)["inventory"]["datastores"] if d["name"] == name)
                self.assertEqual(ds["free_gb"], free)
        sid = str(self._session().id)
        de.get_state(sid, "dellemc-vmware-extend-datastore")
        inv = vmw.get_state(sid, "dellemc-vmware-extend-datastore")["inventory"]
        self.assertEqual(next(d for d in inv["datastores"] if d["id"] == "ds-01")["free_gb"], 36)

    def test_dell_arrays_are_durable_and_indexed_under_their_datastore(self):
        sid = str(self._session().id)
        slug = "dellemc-vmware-extend-datastore"
        de.get_state(sid, slug)
        vmw.get_state(sid, slug)
        cache.clear()
        rows = _by_id(sid)
        store = rows["vmware:datastore:datastore-ssd-01"]
        self.assertTrue(store["depends_on"][0].startswith("dellemc:volume:"))
        self.assertIn(store["depends_on"][0], rows)

    def test_dropping_the_environment_removes_the_storage_engines_too(self):
        sid = self._netapp()
        cv.get_state(sid)
        sim_store.drop_environment(sid)
        self.assertEqual(sim_store.resources(sid), [])
        self.assertIsNone(na._load(sid))
        self.assertIsNone(cv._load(sid))
