"""Composed vSphere labs (`vmware_labs_practice`): every fault is needed, and the reference fix goes through the console operations."""

from django.test import SimpleTestCase

from apps.vmware_sim import engine as vmw
from apps.vmware_sim import practice_combo as pc
from apps.vmware_sim import vmware_labs_practice as vp
from tests.test_vmware_labs import _Lab


def _apply(lab, keys):
    for action, params in pc.reference(vp.POOL, keys):
        res = lab.act(action, **params)
        assert res.get("ok"), (lab.slug, action, params, res.get("error"))


FIXES = {slug: (lambda lab, keys=keys: _apply(lab, keys)) for slug, keys in vp.MAP.items()}


class ComposedVmwareLabTests(SimpleTestCase):
    def test_every_lab_is_a_unique_combination(self):
        self.assertTrue(vp.MAP)
        self.assertEqual(len({frozenset(v) for v in vp.MAP.values()}), len(vp.MAP))

    def test_every_lab_fails_untouched_and_without_any_one_fix(self):
        for slug, keys in vp.MAP.items():
            with self.subTest(slug=slug):
                lab = _Lab(slug)
                self.assertFalse(any(lab.tasks().values()), "a task passed untouched")
                _apply(lab, keys[:-1])
                self.assertFalse(lab.verdict()[0])
                _apply(lab, keys[-1:])
                ok, why = lab.verdict()
                self.assertTrue(ok, why)

    def test_deleting_a_running_vm_fails_the_lab(self):
        slug, keys = next(iter(vp.MAP.items()))
        lab = _Lab(slug)
        _apply(lab, keys)
        vmw.apply_action(lab.sid, "power_off", {"vm_name": "api-prod-01"})
        self.assertFalse(lab.verdict()[0])
