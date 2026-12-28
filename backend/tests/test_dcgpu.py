"""Graded GPU-hall labs (dcgpu-*): model rules, per-lab fail-then-pass, partial fixes, collateral damage, twin contract.

Unit tests of a model: nothing here observes real hardware."""
import json

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from apps.vmware_sim import dcgpu_engine as E
from apps.vmware_sim import dcgpu_model as M
from apps.vmware_sim.dcgpu_labs import LABS
from tests.test_dcgpu_site import FIXES as SITE_FIXES

FV, FH = M.FLEET["gpu_vbios"], M.FLEET["hmc"]


def a(action, **p):
    return (action, p)


FIXES = {
    "dcgpu-xid79-gpu-off-bus": [a("xid_log", node="dgx-02"), a("requeue_job", job="j-4101"),
                                a("drain_node", node="dgx-02", reason="xid79 gpu3"), a("power_cycle_node", node="dgx-02"),
                                a("dcgm_diag", node="dgx-02", level=2), a("undrain_node", node="dgx-02")],
    "dcgpu-ecc-dbe-row-remap": [a("drain_node", node="dgx-03", reason="xid48 gpu5"), a("requeue_job", job="j-4102"),
                                a("gpu_reset", node="dgx-03", gpu=5), a("dcgm_diag", node="dgx-03", level=2),
                                a("undrain_node", node="dgx-03")],
    "dcgpu-baseboard-rma-replace": [a("drain_node", node="dgx-04", reason="xid64 baseboard rma"), a("requeue_job", job="j-4104"),
                                    a("requeue_job", job="j-4103"), a("power_off_node", node="dgx-04"), a("loto", node="dgx-04"),
                                    a("pull_sled", node="dgx-04"), a("replace_baseboard", node="dgx-04"), a("tag_rma", node="dgx-04"),
                                    a("insert_sled", node="dgx-04"), a("release_loto", node="dgx-04"), a("power_on_node", node="dgx-04"),
                                    a("flash_firmware", node="dgx-04", component="gpu_vbios", version=FV),
                                    a("flash_firmware", node="dgx-04", component="hmc", version=FH),
                                    a("power_cycle_node", node="dgx-04"), a("dcgm_diag", node="dgx-04", level=3),
                                    a("undrain_node", node="dgx-04")],
    "dcgpu-firmware-skew-after-swap": [a("fw_inventory", node="dgx-02"),
                                       a("flash_firmware", node="dgx-02", component="gpu_vbios", version=FV),
                                       a("flash_firmware", node="dgx-02", component="hmc", version=FH),
                                       a("power_cycle_node", node="dgx-02"), a("dcgm_diag", node="dgx-02", level=2),
                                       a("undrain_node", node="dgx-02")],
    "dcgpu-fabric-manager-nvswitch": [a("nvlink_status", node="dgx-02"), a("fabric_manager", node="dgx-02", op="install_matching"),
                                      a("fabric_manager", node="dgx-02", op="start"), a("dcgm_diag", node="dgx-02", level=2),
                                      a("undrain_node", node="dgx-02"), a("requeue_job", job="j-4101")],
    "dcgpu-fan-thermal-throttle": [a("dcgm_health", node="dgx-01"), a("replace_fan", node="dgx-01", fan=2), a("dcgm_health", node="dgx-01")],
    "dcgpu-rack-power-cooling-budget": [a("rack_power", rack="gr02"), a("set_power_limit", node="dgx-03", gpu="all", watts=560),
                                        a("set_power_limit", node="dgx-04", gpu="all", watts=560),
                                        a("persist_power_limit", node="dgx-03"), a("persist_power_limit", node="dgx-04")],
    "dcgpu-xid-triage-mixed-faults": [a("xid_log", node="dgx-02"), a("xid_log", node="dgx-04"), a("requeue_job", job="j-4103"),
                                      a("requeue_job", job="j-4101"), a("drain_node", node="dgx-02", reason="xid79 gpu0"),
                                      a("power_cycle_node", node="dgx-02"), a("dcgm_diag", node="dgx-02", level=2),
                                      a("undrain_node", node="dgx-02")],
}


def session(slug):
    sid = f"t-{slug}"
    E.drop_session(sid)
    E._ensure(sid, slug)
    return sid


def play(sid, steps, strict=True):
    for act, p in steps:
        r = E.apply_action(sid, act, p)
        if strict:
            assert r["ok"], f"{act} {p}: {r.get('error')}"


class LabsFailThenPass(TestCase):
    def setUp(self):
        cache.clear()

    def test_eight_labs_and_every_lab_has_a_fix(self):
        LABS._load()  # the platform and rack-scale labs are covered by test_dcgpu_site
        self.assertEqual(set(LABS.labs) - set(SITE_FIXES), set(FIXES))
        self.assertEqual(len(FIXES), 8)

    def test_untouched_fails_with_reason_and_last_task_not_done(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                sid = session(slug)
                ok, why = E.validate_dcgpu_lab(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why and why != "NO_VALIDATION_SCRIPT")
                res = E.lab_task_results(sid, slug)
                self.assertGreaterEqual(len(res), 3)
                self.assertFalse(res[-1]["done"])

    def test_documented_fix_passes_with_every_task_done(self):
        for slug, steps in FIXES.items():
            with self.subTest(slug=slug):
                sid = session(slug)
                play(sid, steps)
                ok, why = E.validate_dcgpu_lab(sid, slug)
                self.assertTrue(ok, why)
                self.assertTrue(all(t["done"] for t in E.lab_task_results(sid, slug)))

    def test_every_prefix_of_the_fix_is_not_a_pass(self):
        for slug, steps in FIXES.items():
            for cut in range(len(steps)):
                with self.subTest(slug=slug, cut=cut):
                    sid = session(slug)
                    play(sid, steps[:cut])
                    self.assertFalse(E.validate_dcgpu_lab(sid, slug)[0])

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in FIXES:
            for other, steps in FIXES.items():
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    sid = session(slug)
                    play(sid, steps, strict=False)
                    self.assertFalse(E.validate_dcgpu_lab(sid, slug)[0])

    def test_tasks_flip_independently_in_lab_1(self):
        slug = "dcgpu-xid79-gpu-off-bus"
        sid = session(slug)
        play(sid, [a("requeue_job", job="j-4101")])
        done = {t["id"]: t["done"] for t in E.lab_task_results(sid, slug)}
        self.assertEqual(done, {"requeue": True, "cycle": False, "return": False})
        play(sid, [a("drain_node", node="dgx-02", reason="xid79"), a("power_cycle_node", node="dgx-02")])
        done = {t["id"]: t["done"] for t in E.lab_task_results(sid, slug)}
        self.assertEqual(done, {"requeue": True, "cycle": True, "return": False})

    def test_session_survives_cache_roundtrip(self):
        slug = "dcgpu-xid79-gpu-off-bus"
        sid = session(slug)
        play(sid, FIXES[slug][:3])
        self.assertTrue(json.dumps(E._load(sid)))
        self.assertEqual(E.lab_task_results(sid, slug)[0]["done"], True)


class Collateral(TestCase):
    def setUp(self):
        cache.clear()

    def finish(self, slug, extra):
        sid = session(slug)
        play(sid, FIXES[slug])
        play(sid, extra, strict=False)
        return E.validate_dcgpu_lab(sid, slug)

    def test_power_cap_does_not_fix_a_fan_fault(self):
        slug = "dcgpu-fan-thermal-throttle"
        sid = session(slug)
        play(sid, [a("set_power_limit", node="dgx-01", gpu="all", watts=300)])
        res = {t["id"]: t["done"] for t in E.lab_task_results(sid, slug)}
        S = E._load(sid)["state"]
        self.assertTrue(all(M.gpu_temp_c(S, "dgx-01", i) <= M.SLOW_C for i in range(8)), "the cap does cool the node (that is the cheat)")
        self.assertFalse(res["replace"])
        play(sid, [a("replace_fan", node="dgx-01", fan=2), a("dcgm_health", node="dgx-01")])
        ok, why = E.validate_dcgpu_lab(sid, slug)
        self.assertFalse(ok)
        self.assertIn("slow", why)

    def test_rebooting_a_healthy_node_fails_the_constraint(self):
        ok, why = self.finish("dcgpu-xid79-gpu-off-bus", [a("drain_node", node="dgx-03", reason="curious"),
                                                           a("undrain_node", node="dgx-03")])
        self.assertFalse(ok)
        self.assertIn("dgx-03", why)

    def test_extra_requeue_of_a_healthy_job_fails(self):
        slug = "dcgpu-ecc-dbe-row-remap"
        sid = session(slug)
        play(sid, [a("requeue_job", job="j-4101")])
        play(sid, FIXES[slug], strict=False)
        self.assertFalse(E.validate_dcgpu_lab(sid, slug)[0])

    def test_over_capping_below_the_sla_floor_fails(self):
        slug = "dcgpu-rack-power-cooling-budget"
        sid = session(slug)
        play(sid, [a("set_power_limit", node=n, gpu="all", watts=300) for n in ("dgx-03", "dgx-04")]
             + [a("persist_power_limit", node="dgx-03"), a("persist_power_limit", node="dgx-04")])
        self.assertFalse(E.validate_dcgpu_lab(sid, slug)[0])

    def test_capping_the_wrong_rack_does_not_pass(self):
        slug = "dcgpu-rack-power-cooling-budget"
        sid = session(slug)
        play(sid, [a("set_power_limit", node=n, gpu="all", watts=560) for n in ("dgx-01", "dgx-02")])
        self.assertFalse(E.validate_dcgpu_lab(sid, slug)[0])

    def test_triage_drain_of_the_xid31_node_fails(self):
        ok, why = self.finish("dcgpu-xid-triage-mixed-faults", [a("drain_node", node="dgx-04", reason="paranoia")])
        self.assertFalse(ok)

    def test_baseboard_swap_without_rma_tag_fails(self):
        slug = "dcgpu-baseboard-rma-replace"
        sid = session(slug)
        steps = [s for s in FIXES[slug] if s[0] != "tag_rma"]
        play(sid, steps)
        ok, why = E.validate_dcgpu_lab(sid, slug)
        self.assertFalse(ok)
        self.assertIn("RMA", why)


class ModelRules(TestCase):
    def setUp(self):
        cache.clear()

    def S(self, slug="dcgpu-xid79-gpu-off-bus"):
        return E._ensure(session(slug), slug)["state"]

    def test_shortcuts_refused(self):
        sid = session("dcgpu-xid79-gpu-off-bus")
        for act in ("clear_fault", "inject_fault", "heal_gpu", "fix_all"):
            r = E.apply_action(sid, act, {"node": "dgx-02"})
            self.assertFalse(r["ok"])
            self.assertIn("graded", r["error"])
        self.assertFalse(E.validate_dcgpu_lab(sid, "dcgpu-xid79-gpu-off-bus")[0])

    def test_gpu_reset_cannot_reach_a_gpu_off_the_bus(self):
        sid = session("dcgpu-xid79-gpu-off-bus")
        play(sid, [a("drain_node", node="dgx-02", reason="xid")])
        r = E.apply_action(sid, "gpu_reset", {"node": "dgx-02", "gpu": 3})
        self.assertFalse(r["ok"])
        self.assertIn("not on the PCIe bus", r["error"])

    def test_power_cycle_refused_with_running_jobs_and_needs_drain(self):
        sid = session("dcgpu-xid79-gpu-off-bus")
        self.assertFalse(E.apply_action(sid, "power_cycle_node", {"node": "dgx-03"})["ok"])  # j-4102 running
        r = E.apply_action(sid, "power_cycle_node", {"node": "dgx-02"})  # not drained
        self.assertIn("drain", r["error"])

    def test_sled_pull_needs_lockout(self):
        sid = session("dcgpu-baseboard-rma-replace")
        r = E.apply_action(sid, "pull_sled", {"node": "dgx-04"})
        self.assertFalse(r["ok"])
        self.assertIn("lockout", r["error"])
        self.assertFalse(E.apply_action(sid, "loto", {"node": "dgx-04"})["ok"])  # still powered

    def test_spare_baseboard_ships_with_old_firmware_and_flash_needs_a_cycle(self):
        sid = session("dcgpu-baseboard-rma-replace")
        play(sid, FIXES["dcgpu-baseboard-rma-replace"][:11])
        S = E._load(sid)["state"]
        self.assertEqual({g["vbios"] for g in S["nodes"]["dgx-04"]["gpus"]}, {M.OLD["gpu_vbios"]})
        play(sid, [a("flash_firmware", node="dgx-04", component="gpu_vbios", version=FV)])
        S = E._load(sid)["state"]
        self.assertEqual({g["vbios"] for g in S["nodes"]["dgx-04"]["gpus"]}, {M.OLD["gpu_vbios"]})
        self.assertEqual(S["nodes"]["dgx-04"]["fw_pending"], {"gpu_vbios": FV})

    def test_flash_rejects_unstaged_image_and_busy_node(self):
        sid = session("dcgpu-firmware-skew-after-swap")
        r = E.apply_action(sid, "flash_firmware", {"node": "dgx-02", "component": "gpu_vbios", "version": "99.99"})
        self.assertIn("not staged", r["error"])
        r = E.apply_action(sid, "flash_firmware", {"node": "dgx-03", "component": "gpu_vbios", "version": FV})
        self.assertFalse(r["ok"])
        self.assertIn("running jobs", r["error"])

    def test_undrain_gate_blocks_until_diag_passes(self):
        sid = session("dcgpu-ecc-dbe-row-remap")
        play(sid, FIXES["dcgpu-ecc-dbe-row-remap"][:3])
        r = E.apply_action(sid, "undrain_node", {"node": "dgx-03"})
        self.assertFalse(r["ok"])
        self.assertIn("diag", r["error"])

    def test_fabric_manager_mismatch_refuses_to_start(self):
        sid = session("dcgpu-fabric-manager-nvswitch")
        r = E.apply_action(sid, "fabric_manager", {"node": "dgx-02", "op": "start"})
        self.assertIn("does not match", r["error"])

    def test_diag_level2_needs_idle_gpus(self):
        sid = session("dcgpu-xid79-gpu-off-bus")
        r = E.apply_action(sid, "dcgm_diag", {"node": "dgx-03", "level": 2})
        self.assertFalse(r["ok"])
        self.assertIn("running jobs", r["error"])
        self.assertTrue(E.apply_action(sid, "dcgm_diag", {"node": "dgx-03", "level": 1})["ok"])

    def test_job_dies_with_a_gpu_and_multi_node_job_spans_racks_free(self):
        S = M.build_hall()
        self.assertEqual(len(M.job_impact_if_gpu_drops(S, "dgx-02", 3)), 1)
        self.assertEqual(M.job_impact_if_gpu_drops(S, "dgx-02", 3)[0]["gpus"], 16)
        n = S["nodes"]["dgx-04"]
        self.assertEqual([j["job"] for j in M.job_impact_if_gpu_drops(S, "dgx-04", 1)], ["j-4103"])
        n["gpus"][1]["fault"] = "fell_off_bus"
        M.refresh(S)
        self.assertEqual(S["jobs"]["j-4103"]["state"], "FAILED")
        self.assertEqual(S["jobs"]["j-4104"]["state"], "RUNNING")

    def test_power_and_thermal_derivation(self):
        S = M.build_hall()
        m1, m2 = M.rack_metrics(S, "gr01"), M.rack_metrics(S, "gr02")
        self.assertFalse(m1["over_cooling"])
        self.assertTrue(m2["over_cooling"] and m2["over_pdu"])
        self.assertEqual(M.gpu_temp_c(S, "dgx-01", 0), M.gpu_temp_c(S, "dgx-01", 7))
        S["nodes"]["dgx-01"]["fans"]["2"] = "failed"
        self.assertGreater(M.gpu_temp_c(S, "dgx-01", 0), M.SLOW_C)
        self.assertLess(M.gpu_temp_c(S, "dgx-01", 7), M.SLOW_C)
        self.assertLess(M.job_throughput(S, "j-4101"), 1.0)

    def test_nvlink_derivation(self):
        S = M.build_hall()
        self.assertTrue(M.nvlink_all_active(S, "dgx-01"))
        S["nodes"]["dgx-01"]["nvswitch"][0]["status"] = "down"
        self.assertEqual(M.nv_inactive_links(S, "dgx-01", 0), 5)
        S["nodes"]["dgx-01"]["fm"]["running"] = False
        self.assertEqual(M.nv_inactive_links(S, "dgx-01", 0), 18)

    def test_model_is_deterministic(self):
        self.assertEqual(json.dumps(M.hall_snapshot(M.build_hall()), sort_keys=True),
                         json.dumps(M.hall_snapshot(M.build_hall()), sort_keys=True))


class TwinContract(SimpleTestCase):
    def test_healthy_default_snapshot_shape(self):
        s = E.twin_snapshot()
        self.assertTrue(s["modelled"])
        self.assertEqual(s["totals"]["gpus"], 32)
        self.assertEqual(s["totals"]["gpus_ok"], 32)
        self.assertEqual(s["totals"]["faults"], 0)
        self.assertEqual({r["id"] for r in s["racks"]}, {"gr01", "gr02"})
        self.assertEqual(len(s["nodes"]), 4)
        self.assertIn("load_kw", s["racks"][0])
        json.dumps(s)

    def test_snapshot_reports_faults_with_job_impact(self):
        S = M.build_hall()
        S["nodes"]["dgx-02"]["gpus"][3]["fault"] = "fell_off_bus"
        S["nodes"]["dgx-02"]["gpus"][3]["cause"] = "transient"
        M.refresh(S)
        s = M.hall_snapshot(S)
        f = [x for x in s["faults"] if x["kind"] == "fell_off_bus"][0]
        self.assertEqual((f["node"], f["gpu"], f["xid"]), ("dgx-02", 3, 79))
        self.assertEqual(s["totals"]["jobs_failed"], 1)

    def test_snapshot_does_not_mutate(self):
        S = M.build_hall()
        before = json.dumps(S, sort_keys=True)
        M.hall_snapshot(S)
        M.job_impact_if_gpu_drops(S, "dgx-01", 0)
        M.jobs_on_rack(S, "gr01")
        self.assertEqual(before, json.dumps(S, sort_keys=True))
