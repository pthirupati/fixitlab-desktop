"""Boot/HA labs: na-lif-revert-after-reboot, na-giveback-after-patch, dellemc-idrac-post-fan-cycle, dellemc-dd-filesys-disabled."""
from django.test import SimpleTestCase

from tests.test_dellemc_labs import _Lab as DellLab
from tests.test_netapp_labs import _Lab as NaLab

NA = {
    "na-lif-revert-after-reboot": lambda l: (l.act("revert_lif", name="svm-prod-data"), l.act("set_lif_autorevert", name="svm-prod-data", enabled=True),
                                             l.act("reboot_node", node="node-01")),
    "na-giveback-after-patch": lambda l: l.act("giveback", node="node-02"),
}
DE = {
    "dellemc-idrac-post-fan-cycle": lambda l: (l.act("idrac_replace_fan", fan="Fan2"), l.act("idrac_power", op="cycle")),
    "dellemc-dd-filesys-disabled": lambda l: (l.act("dd_filesys_enable"), l.act("dd_write", mtree="/data/col1/backup", gb=200)),
}


def _mount(l):
    l.act("test_mount", host="app01", volume="vol_db_data", mode="rw")


class StorageBootLabTests(SimpleTestCase):
    def test_netapp_labs(self):
        for slug, fix in NA.items():
            with self.subTest(slug=slug):
                l = NaLab(slug)
                self.assertFalse(l.done(), l.verdict())
                fix(l)
                _mount(l)
                self.assertTrue(l.done(), l.verdict())
                l.close()

    def test_dell_labs(self):
        for slug, fix in DE.items():
            with self.subTest(slug=slug):
                l = DellLab(slug)
                self.assertFalse(l.verdict()[0])
                fix(l)
                self.assertTrue(l.verdict()[0], l.verdict())

    def test_lif_lab_partial_fixes_fail(self):
        l = NaLab("na-lif-revert-after-reboot")
        l.act("revert_lif", name="svm-prod-data")
        self.assertFalse(l.done())  # no auto-revert, no proof
        l.act("reboot_node", node="node-01")
        self.assertFalse(l.done())  # reboot without auto-revert: LIF stays home? it is home already, auto-revert still off
        l.act("set_lif_autorevert", name="svm-prod-data", enabled=True)
        self.assertFalse(l.done())  # needs a reboot AFTER the fix
        l.act("reboot_node", node="node-01")
        self.assertTrue(l.done())

    def test_lif_stays_on_partner_without_auto_revert(self):
        l = NaLab("na-lif-revert-after-reboot")
        l.act("reboot_node", node="node-01")
        lif = next(x for x in l.state()["network_interfaces"] if x["name"] == "svm-prod-data")
        self.assertEqual(lif["current_node"], "node-02")
        self.assertFalse(l.done())

    def test_giveback_lab_rebooting_node01_fails_collateral(self):
        l = NaLab("na-giveback-after-patch")
        l.act("reboot_node", node="node-01")
        l.act("giveback", node="node-02")
        _mount(l)
        self.assertFalse(l.done())

    def test_post_lab_cycle_before_repair_leaves_warnings(self):
        l = DellLab("dellemc-idrac-post-fan-cycle")
        l.act("idrac_power", op="cycle")
        l.act("idrac_replace_fan", fan="Fan2")
        self.assertFalse(l.verdict()[0])
        l.act("idrac_clear_sel")
        self.assertFalse(l.verdict()[0])

    def test_dd_disabled_refuses_writes(self):
        l = DellLab("dellemc-dd-filesys-disabled")
        res = l.act("dd_write", mtree="/data/col1/backup", gb=200)
        self.assertFalse(res["ok"])
        self.assertIn("disabled", res["error"])

    def test_other_labs_fixes_do_not_pass(self):
        l = NaLab("na-giveback-after-patch")
        NA["na-lif-revert-after-reboot"](l)
        self.assertFalse(l.done())
        l = DellLab("dellemc-dd-filesys-disabled")
        DE["dellemc-idrac-post-fan-cycle"](l)
        self.assertFalse(l.verdict()[0])


from unittest.mock import MagicMock  # noqa: E402

from django.test import TestCase  # noqa: E402

from apps.labs.models import LabSession  # noqa: E402
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner  # noqa: E402
from apps.vmware_sim import dellemc_engine as de  # noqa: E402
from apps.vmware_sim import netapp_engine as na  # noqa: E402
from tests import AuthMixin, ScenarioMixin  # noqa: E402

STUB = "#!/usr/bin/env bash\nexit 0\n"


class StorageBootDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _run(self, slug, sim, make_lab, fix, drop):
        user = self.user
        tech = self.create_tech(name=f"{sim} {slug[-10:]}")
        sc = self.create_scenario(tech=tech, slug=slug, simulation_type=sim, lab_mode="simulation", validation_script=STUB)
        ls = LabSession.objects.create(user=user, scenario=sc, status="RUNNING")
        session = MagicMock()
        session.id, session.scenario = ls.id, sc
        prov = SimulationProvisioner()
        rid, _ = prov.provision(session)
        LabSession.objects.filter(pk=ls.pk).update(container_id=rid)
        try:
            self.assertFalse(prov.run_validation(rid, STUB, slug)[0])
            results = prov.task_results(rid, slug)
            self.assertTrue(results and not results[-1]["done"])
            lab = make_lab.__new__(make_lab)
            lab.slug, lab.sid = slug, str(ls.id)
            fix(lab)
            passed, msg = prov.run_validation(rid, STUB, slug)
            self.assertTrue(passed, f"{slug}: {msg}")
            self.assertTrue(all(t["done"] for t in prov.task_results(rid, slug)))
        finally:
            prov.terminate(rid)
            drop(str(ls.id))

    def test_netapp(self):
        for slug, fix in NA.items():
            with self.subTest(slug=slug):
                def go(lab, fix=fix):
                    na.get_state(lab.sid, slug)
                    lab.act("login")
                    fix(lab)
                    _mount(lab)
                self._run(slug, "netapp", NaLab, go, na.drop_session)

    def test_dellemc(self):
        for slug, fix in DE.items():
            with self.subTest(slug=slug):
                def go(lab, fix=fix):
                    de.get_state(lab.sid, slug)
                    lab.act("login")
                    fix(lab)
                self._run(slug, "dellemc", DellLab, go, de.drop_session)
