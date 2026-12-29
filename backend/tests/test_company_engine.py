"""Changes in one console reaching the company view and the consoles that depend on it."""

from django.test import override_settings

from apps.itsm import company
from apps.labs.provisioner.simulation import datacenter_bridge, sim_store
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import monitoring_engine as monitoring

from .test_sim_store import LOCMEM, SimStoreTestCase


@override_settings(CACHES=LOCMEM)
class CompanyViewTests(SimStoreTestCase):
    def test_a_console_change_is_listed_with_its_patch_state(self):
        sid = str(self._session().id)
        vmw.get_state(sid)
        self.assertEqual(company.snapshot(self.user)["activity"], [])
        self.assertTrue(vmw.apply_action(sid, "power_off", {"vm_name": "api-prod-01"})["ok"])

        view = company.snapshot(self.user)
        change = next(e for e in view["activity"] if e["name"] == "api-prod-01")
        self.assertEqual((change["previous"], change["status"]), ("up", "down"))
        items = {i["id"]: i for i in view["items"]}
        self.assertEqual(items["esxi-01"]["pending_patches"], 0)
        self.assertIn("vmware", items["esxi-01"]["seen_in"])


@override_settings(CACHES=LOCMEM)
class DependencyTests(SimStoreTestCase):
    def test_a_scrape_target_follows_the_machine_in_vcenter(self):
        sid = str(self._session(lab_hosts=[{"name": "api-prod-01", "ip": "10.20.30.42"}]).id)
        vmw.get_state(sid)

        def target():
            view = monitoring.get_state(sid)
            return next(t for t in view["prometheus"]["targets"] if t["labels"].get("host") == "api-prod-01")

        self.assertEqual(target()["health"], "up")
        self.assertTrue(vmw.apply_action(sid, "power_off", {"vm_name": "api-prod-01"})["ok"])
        down = target()
        self.assertEqual(down["health"], "down")
        self.assertIn("vmware reports api-prod-01 down", down["lastError"])
        self.assertTrue(vmw.apply_action(sid, "power_on", {"vm_name": "api-prod-01"})["ok"])
        self.assertEqual(target()["health"], "up")


@override_settings(CACHES=LOCMEM)
class FloorFaultTests(SimStoreTestCase):
    def test_a_failed_gpu_on_the_floor_is_reported_until_it_is_replaced(self):
        sid = str(self._session().id)
        floor = {"servers": [{"id": "s1", "hostname": "gpu-01", "components": {"gpu": "failed", "psu": "failed"}}]}
        sim_store.save(sid, "datacenter", {"state": floor}, user=self.user)
        self.assertEqual(datacenter_bridge.failed_parts(sid, "gpu-01.fixitlab.local"), ["gpu", "psu"])
        self.assertIn("Xid", datacenter_bridge.kernel_lines(sid, "gpu-01")[0])
        floor["servers"][0]["components"] = {"gpu": "ok"}
        sim_store.save(sid, "datacenter", {"state": floor})
        self.assertEqual(datacenter_bridge.kernel_lines(sid, "gpu-01"), [])
