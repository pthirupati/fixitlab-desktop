"""Changes in one console reaching the company view and the consoles that depend on it."""

from django.test import override_settings

from apps.itsm import company
from apps.vmware_sim import engine as vmw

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
