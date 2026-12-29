"""GPU bare-metal labs (baremetal_labs_gpu.py) and image management: untouched fails, the documented fix passes and no prefix
of it does, cheats fail, and image delete/sync/upload refuse what cannot work."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import baremetal_engine as bm

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "bm-gpu-labs"}}
WAIT = ("__wait__", {})
UPLOAD = ("maas_upload_boot_resource", {"name": "custom/h100-jammy", "architecture": "amd64/generic"})
DELETE = ("maas_delete_boot_resource", {"name": "custom/h100-focal"})
DEPLOY2 = ("maas_deploy", {"machine_ids": [2], "boot_resource": "custom/h100-jammy"})
RELEASE2 = ("maas_release", {"machine_ids": [2]})
BROKEN = ("maas_mark_broken", {"machine_id": 3, "comment": "GPU3 not on the bus"})
RESEAT = ("bm_work_order", {"machine_id": 3, "kind": "reseat_gpu", "component": "GPU3"})
FIXED = ("maas_mark_fixed", {"machine_id": 3})
COMMISSION = ("maas_commission", {"machine_ids": [3]})
TEST = ("maas_test", {"machine_id": 3, "tests": ["gpu-sanity"]})
DEPLOY3 = ("maas_deploy", {"machine_ids": [3], "boot_resource": "ubuntu/jammy"})
FIX = {
    "bm-gpu-custom-image": [UPLOAD, DELETE, RELEASE2, WAIT, DEPLOY2, WAIT],
    "bm-gpu-missing-on-bus": [BROKEN, RESEAT, FIXED, COMMISSION, WAIT, TEST, WAIT, DEPLOY3, WAIT],
}


@override_settings(CACHES=LOCMEM)
class BaremetalGpuLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        bm.get_state(sid, slug)
        bm.apply_action(sid, "login", {})
        return sid

    def act(self, sid, action, payload=None):
        if action == "__wait__":
            entry = bm._load(sid)
            bm._tick(entry["state"], now=bm._now() + 10_000, session_id=sid)
            bm._save(sid, entry)
            return {"ok": True}
        return bm.apply_action(sid, action, payload or {})

    def test_documented_fix_passes_and_no_prefix_does(self):
        for slug, steps in FIX.items():
            with self.subTest(slug):
                sid = self.start(slug)
                for i, (a, p) in enumerate(steps):
                    self.assertFalse(bm.validate_baremetal_lab(sid, slug)[0], f"{slug} passed before step {i}")
                    res = self.act(sid, a, p)
                    self.assertTrue(res.get("ok"), f"{a} {p}: {res}")
                ok, why = bm.validate_baremetal_lab(sid, slug)
                self.assertTrue(ok, why)
                self.assertTrue(all(t["done"] for t in bm.lab_task_results(sid, slug)))

    def test_wrong_architecture_image_still_fails_to_deploy(self):
        sid = self.start("bm-gpu-custom-image")
        for a, p in (RELEASE2, WAIT, DEPLOY2, WAIT):
            self.act(sid, a, p)
        self.assertFalse(bm.validate_baremetal_lab(sid, "bm-gpu-custom-image")[0])

    def test_missing_gpu_fails_the_sanity_test(self):
        sid = self.start("bm-gpu-missing-on-bus")
        self.act(sid, *TEST)
        self.act(sid, *WAIT)
        machine = next(m for m in bm._load(sid)["state"]["maas"]["machines"] if m["hostname"] == "gpu-node-03")
        self.assertEqual(machine["status"], "Failed testing")
        self.assertIn("GPU3", machine["test_results"][0]["detail"])
        self.assertEqual(sum(1 for d in machine["pci_devices"] if d["type"] == "gpu"), 7)

    def test_reseating_the_wrong_slot_fails_the_lab(self):
        sid = self.start("bm-gpu-missing-on-bus")
        steps = [BROKEN, ("bm_work_order", {"machine_id": 3, "kind": "reseat_gpu", "component": "GPU0"}), RESEAT,
                 FIXED, COMMISSION, WAIT, TEST, WAIT, DEPLOY3, WAIT]
        for a, p in steps:
            self.act(sid, a, p)
        self.assertFalse(bm.validate_baremetal_lab(sid, "bm-gpu-missing-on-bus")[0])

    def test_image_actions_refuse_what_cannot_work(self):
        sid = self.start("bm-gpu-custom-image")
        for action, payload in (
            ("maas_delete_boot_resource", {"name": "ubuntu/jammy"}),  # the commissioning image
            ("maas_delete_boot_resource", {"name": "custom/nope"}),
            ("maas_sync_images", {"releases": ["ubuntu/oracular"]}),
            ("maas_upload_boot_resource", {"name": "custom/x", "architecture": "sparc/generic"}),
        ):
            with self.subTest(payload=payload):
                res = self.act(sid, action, payload)
                self.assertFalse(res["ok"], res)
                self.assertTrue(res["error"])
        names = [r["name"] for r in bm._load(sid)["state"]["maas"]["boot_resources"]]
        self.assertIn("ubuntu/jammy", names)
        self.assertNotIn("ubuntu/oracular", names)
        self.assertNotIn("custom/x", names)

    def test_image_being_deployed_cannot_be_deleted(self):
        sid = self.start("bm-gpu-custom-image")
        for a, p in (UPLOAD, RELEASE2, WAIT, DEPLOY2):
            self.act(sid, a, p)
        self.assertFalse(self.act(sid, "maas_delete_boot_resource", {"name": "custom/h100-jammy"})["ok"])
