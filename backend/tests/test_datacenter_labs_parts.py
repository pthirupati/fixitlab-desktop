"""CPU, GPU and cable replacement on the data center floor: parts have identity, only a fitting one goes in, a half-done
job shows at power on, and the three labs cannot be passed by a shortcut."""

import pathlib
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import datacenter_parts

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-labs-parts"}}
CPU, GPU, CABLE = "dc-cpu-socket-replace", "dc-gpu-card-replace", "dc-cable-run-replace"
WEB, GPU_SRV, DB = "srv-r01-u12", "srv-r03-u08", "srv-r02-u10"
SCEN = pathlib.Path(__file__).resolve().parents[2] / "scenarios" / "datacenter"


def on(srv, action, **payload):
    return (action, {"asset_id": srv, **payload})


FIXES = {
    CPU: [
        on(WEB, "part_inventory"),
        on(WEB, "service_mode_action", op="extend_rails"),
        on(WEB, "service_mode_action", op="open_cover"),
        on(WEB, "motherboard_ops", op="remove_heatsink", socket_id="CPU2"),
        on(WEB, "part_remove", part_id="CPU2"),
        on(WEB, "part_fit", part_id="CPU2", spare_id="SP-CPU-03"),
        on(WEB, "apply_thermal_paste", socket_id="CPU2"),
        on(WEB, "motherboard_ops", op="install_heatsink", socket_id="CPU2"),
        on(WEB, "service_mode_action", op="close_cover"),
        on(WEB, "service_mode_action", op="retract_rails"),
        on(WEB, "bmc_power", mode="on"),
        on(WEB, "bios_run_post"),
    ],
    GPU: [
        on(GPU_SRV, "part_inventory"),
        on(GPU_SRV, "bmc_power", mode="off"),
        on(GPU_SRV, "service_mode_action", op="extend_rails"),
        on(GPU_SRV, "service_mode_action", op="open_cover"),
        on(GPU_SRV, "part_remove", part_id="GPU2"),
        on(GPU_SRV, "part_fit", part_id="GPU2", spare_id="SP-GPU-02"),
        on(GPU_SRV, "service_mode_action", op="close_cover"),
        on(GPU_SRV, "service_mode_action", op="retract_rails"),
        on(GPU_SRV, "bmc_power", mode="on"),
    ],
    CABLE: [
        on(DB, "part_inventory"),
        on(DB, "part_remove", part_id="NIC1-rear"),
        on(DB, "part_fit", part_id="NIC1-rear", spare_id="SP-CBL-05"),
    ],
}


def run_steps(sid, steps):
    return [dc.apply_action(sid, action, payload) for action, payload in steps]


@override_settings(CACHES=LOCMEM)
class PartsLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def _start(self, slug):
        sid = str(uuid.uuid4())
        dc.get_state(sid, slug)
        self.addCleanup(dc.drop_session, sid)
        return sid

    def _passes(self, sid, slug):
        return dc.validate_datacenter_lab(sid, slug)[0]

    def test_each_lab_fails_untouched_and_passes_with_its_fix(self):
        for slug, steps in FIXES.items():
            with self.subTest(slug=slug):
                sid = self._start(slug)
                self.assertFalse(self._passes(sid, slug))
                for (action, payload), result in zip(steps, run_steps(sid, steps)):
                    self.assertTrue(result.get("ok"), (action, payload, result.get("error")))
                ok, why = dc.validate_datacenter_lab(sid, slug)
                self.assertTrue(ok, why)
                self.assertTrue((SCEN / slug / "scenario.yaml").exists())
                self.assertEqual([s["task"] for s in __import__("yaml").safe_load((SCEN / slug / "scenario.yaml").read_text())["guided_mode"]["steps"]],
                                 [t["id"] for t in dc.lab_task_results(sid, slug)])

    def test_a_part_that_does_not_fit_is_refused_with_the_reason(self):
        sid = self._start(CPU)
        run_steps(sid, FIXES[CPU][:5])
        for spare, words in (("SP-CPU-01", "LGA4677"), ("SP-CPU-02", "SP3"), ("SP-GPU-02", "not a cpu")):
            result = dc.apply_action(sid, *on(WEB, "part_fit", part_id="CPU2", spare_id=spare))
            self.assertFalse(result["ok"], spare)
            self.assertIn(words, result["error"])
        sid = self._start(CABLE)
        run_steps(sid, FIXES[CABLE][:2])
        for spare, words in (("SP-CBL-02", "takes Fiber-LC"), ("SP-CBL-03", "takes Fiber-LC"), ("SP-CBL-04", "does not reach")):
            result = dc.apply_action(sid, *on(DB, "part_fit", part_id="NIC1-rear", spare_id=spare))
            self.assertFalse(result["ok"], spare)
            self.assertIn(words, result["error"])
        sid = self._start(GPU)
        run_steps(sid, FIXES[GPU][:5])
        self.assertIn("does not match", dc.apply_action(sid, *on(GPU_SRV, "part_fit", part_id="GPU2", spare_id="SP-GPU-01"))["error"])

    def test_cpu_and_gpu_work_needs_power_off_and_an_open_chassis(self):
        sid = self._start(GPU)
        self.assertIn("not hot-swappable", dc.apply_action(sid, *on(GPU_SRV, "part_remove", part_id="GPU2"))["error"])
        dc.apply_action(sid, *on(GPU_SRV, "bmc_power", mode="off"))
        self.assertIn("cover", dc.apply_action(sid, *on(GPU_SRV, "part_remove", part_id="GPU2"))["error"])

    def test_a_replaced_cpu_without_compound_trips_at_power_on(self):
        sid = self._start(CPU)
        steps = [s for s in FIXES[CPU] if s[0] != "apply_thermal_paste"]
        results = run_steps(sid, steps)
        self.assertIn("thermal trip", results[-2]["message"])
        self.assertFalse(self._passes(sid, CPU))
        self.assertEqual(dc._load(sid)["state"]["servers"][0]["power_state"], "off")

    def test_shortcuts_do_not_pass(self):
        sid = self._start(CPU)  # reseating the failed processor through the board view is not a replacement
        run_steps(sid, [*FIXES[CPU][:4], on(WEB, "motherboard_ops", op="remove_cpu", socket_id="CPU2"),
                        on(WEB, "motherboard_ops", op="install_cpu", socket_id="CPU2"), on(WEB, "replace_cpu"), *FIXES[CPU][6:]])
        self.assertFalse(self._passes(sid, CPU))
        sid = self._start(GPU)
        run_steps(sid, [on(GPU_SRV, "part_inventory"), on(GPU_SRV, "replace_gpu"), on(GPU_SRV, "bmc_power", mode="on")])
        self.assertFalse(self._passes(sid, GPU))
        sid = self._start(CABLE)  # plugging the damaged cable back in is not a repair
        run_steps(sid, [on(DB, "part_inventory"), on(DB, "plug_cable", cable_id="NIC1-rear")])
        self.assertFalse(self._passes(sid, CABLE))

    def test_changing_a_healthy_part_or_cutting_power_fails_the_lab(self):
        sid = self._start(GPU)
        steps = FIXES[GPU]
        run_steps(sid, [*steps[:6], on(GPU_SRV, "part_remove", part_id="GPU0"), *steps[6:]])
        self.assertFalse(self._passes(sid, GPU))
        sid = self._start(CABLE)
        run_steps(sid, [*FIXES[CABLE], on(DB, "bmc_power", mode="off"), on(DB, "bmc_power", mode="on")])
        self.assertFalse(self._passes(sid, CABLE))

    def test_inventory_has_serials_for_every_cpu_gpu_and_cable(self):
        sid = str(uuid.uuid4())
        dc.get_state(sid, "")
        self.addCleanup(dc.drop_session, sid)
        rows = dc.apply_action(sid, *on(GPU_SRV, "part_inventory"))["parts"]
        self.assertEqual({r["kind"] for r in rows}, {"cpu", "gpu", "cable"})
        self.assertEqual(len({r["serial"] for r in rows}), len(rows))
        for model, (socket, *_rest) in datacenter_parts.CPU_PARTS.items():
            self.assertTrue(socket, model)
