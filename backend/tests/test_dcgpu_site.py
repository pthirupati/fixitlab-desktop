"""Platform and rack-scale dcgpu-* labs (dcgpu_site): fail then pass, partial fixes, model rules, CMDB, Linux view, shared store.

Unit tests of a model: nothing here observes real hardware."""
import json

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from apps.labs.provisioner.simulation import sim_store
from apps.labs.provisioner.simulation.server_identity import list_servers
from apps.vmware_sim import dcgpu_engine as E
from apps.vmware_sim import dcgpu_site as D
from apps.vmware_sim.dcgpu_labs import LABS


def a(action, asset="", **p):
    return (f"site_{action}", {**({"asset": asset} if asset else {}), **p})


def sh(asset, command):
    return a("shell", asset, command=command)


def validate_and_return(*assets):
    return [step for x in assets for step in (a("validate", x), a("undrain", x))]


REMAP_QUERY = "nvidia-smi --query-remapped-rows=gpu_bus_id,remapped_rows.failure --format=csv"

FIXES = {
    "dcgpu-xe9680-psu-redundancy": [
        sh("xe9680-01", "racadm getsensorinfo"), a("replace", "xe9680-01", part="psu", slot="3"), a("tag_rma", "xe9680-01")],
    "dcgpu-dgx-h200-baseboard-rma": [
        sh("dgx-h200-01", REMAP_QUERY), a("drain", "dgx-h200-01", reason="xid64 gpu5"), a("power", "dgx-h200-01", op="off"),
        a("loto", "dgx-h200-01", op="apply"), a("replace", "dgx-h200-01", part="gpu_baseboard"), a("loto", "dgx-h200-01", op="remove"),
        a("power", "dgx-h200-01", op="on"), a("tag_rma", "dgx-h200-01"),
        a("flash", "dgx-h200-01", component="gpu", version=D.FLEET_FW["gpu"]), a("power", "dgx-h200-01", op="cycle"),
        *validate_and_return("dgx-h200-01"), a("requeue", job="j-601")],
    "dcgpu-hgx-b300-ib-cable": [
        sh("b300-02", "ibstat"), a("replace", "b300-02", part="cable", slot="ib3"), a("tag_rma", "b300-02"), a("requeue", job="j-701")],
    "dcgpu-mi300x-gpu-lost": [
        sh("mi300-01", "amd-smi list"), a("drain", "mi300-01", reason="accelerator lost"), a("power", "mi300-01", op="cycle"),
        *validate_and_return("mi300-01"), a("requeue", job="j-801")],
    "dcgpu-mi355x-coolant-flow": [
        a("metrics", "mi355-01"), a("drain", "mi355-01", reason="low coolant flow"), a("power", "mi355-01", op="off"),
        a("coolant", "mi355-01", op="disconnect"), a("coolant", "mi355-01", op="connect"), a("leak_check", "mi355-01"),
        a("power", "mi355-01", op="on"), *validate_and_return("mi355-01"), a("requeue", job="j-901")],
    "dcgpu-gb300-switch-tray": [
        sh("ct01", "nvidia-smi nvlink --status"),
        *[a("drain", f"ct0{i}", reason="switch tray") for i in range(1, 5)],
        a("replace", "sw05", part="switch_tray"), a("tag_rma", "sw05"),
        *validate_and_return("ct01", "ct02", "ct03", "ct04"), a("requeue", job="j-1001")],
    "dcgpu-gb300-tray-leak": [
        a("bmc_log", "ct07"), a("drain", "ct07", reason="coolant leak"), a("power", "ct07", op="off"), a("loto", "ct07", op="apply"),
        a("coolant", "ct07", op="disconnect"), a("slide", "ct07", op="pull"), a("replace", "ct07", part="tray"), a("tag_rma", "ct07"),
        a("slide", "ct07", op="insert"), a("coolant", "ct07", op="connect"), a("leak_check", "ct07"), a("loto", "ct07", op="remove"),
        a("power", "ct07", op="on"), a("flash", "ct07", component="gpu", version=D.FLEET_FW["gpu"]), a("power", "ct07", op="cycle"),
        a("imex", "ct07", op="stop"), a("imex", "ct07", op="write_config"), a("imex", "ct07", op="start"),
        *validate_and_return("ct07"), a("requeue", job="j-1101")],
    "dcgpu-gb300-cdu-pump": [
        a("bmc_log", "cdu-nvl1"), a("replace", "cdu-nvl1", part="pump", slot="2"), a("tag_rma", "cdu-nvl1"), a("metrics", "ct01")],
    "dcgpu-gb300-imex-domain": [
        sh("ct03", "nvidia-imex-ctl -N"), a("imex", "ct03", op="stop"), a("imex", "ct03", op="write_config"),
        a("imex", "ct03", op="start"), a("requeue", job="j-1301")],
    "dcgpu-capacity-placement": [
        a("rack", "new-01", rack="a1", u="10"), a("rack", "new-02", rack="a2", u="2"), a("power", "new-01", op="on"),
        a("power", "new-02", op="on"),
        a("submit", job="j-1404", assets=",".join(f"ct{i:02d}" for i in range(1, 9))),
        a("submit", job="j-1402", assets="new-01"),
        a("submit", job="j-1403", assets="ct09,ct10,ct11,ct12")],
    "dcgpu-cluster-64gpu-spare": [
        a("scale"), a("drain", "hgx-06", reason="xid64 gpu2"),
        a("submit", job="j-1501", assets="hgx-01,hgx-02,hgx-03,hgx-04,hgx-05,hgx-07,hgx-08,hgx-09"),
        a("power", "hgx-06", op="off"), a("loto", "hgx-06", op="apply"), a("replace", "hgx-06", part="gpu_baseboard"),
        a("loto", "hgx-06", op="remove"), a("power", "hgx-06", op="on"), a("tag_rma", "hgx-06"),
        *validate_and_return("hgx-06")],
}


def session(slug):
    sid = f"s-{slug}"
    E.drop_session(sid)
    E._ensure(sid, slug)
    return sid


def play(sid, steps, strict=True):
    for act, p in steps:
        r = E.apply_action(sid, act, p)
        if strict:
            assert r["ok"], f"{act} {p}: {r.get('error')}"


def state(sid):
    return E._load(sid)["state"]


class SiteLabs(TestCase):
    def setUp(self):
        cache.clear()

    def test_every_site_lab_has_a_fix(self):
        LABS._load()
        self.assertEqual(set(FIXES) - set(LABS.labs), set())

    def test_untouched_fails_and_no_task_is_done(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                sid = session(slug)
                ok, why = E.validate_dcgpu_lab(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why and why != "NO_VALIDATION_SCRIPT")
                self.assertEqual([t["id"] for t in E.lab_task_results(sid, slug) if t["done"]], [])

    def test_documented_fix_passes_with_every_task_done(self):
        for slug, steps in FIXES.items():
            with self.subTest(slug=slug):
                sid = session(slug)
                play(sid, steps)
                ok, why = E.validate_dcgpu_lab(sid, slug)
                self.assertTrue(ok, why)
                self.assertTrue(all(t["done"] for t in E.lab_task_results(sid, slug)))

    def test_leaving_out_the_last_step_is_not_a_pass(self):
        for slug, steps in FIXES.items():
            with self.subTest(slug=slug):
                sid = session(slug)
                play(sid, steps[:-1])
                self.assertFalse(E.validate_dcgpu_lab(sid, slug)[0])

    def test_console_state_is_json(self):
        for slug in FIXES:
            sid = session(slug)
            json.dumps(E.get_state(sid, slug))


class SiteRules(TestCase):
    def setUp(self):
        cache.clear()

    def test_scale_report_compares_the_jobs(self):
        sid = session("dcgpu-cluster-64gpu-spare")
        out = E.apply_action(sid, "site_scale", {})["output"]
        self.assertIn("64 GPUs on 8 unit(s) in 4 rack(s)", out)
        self.assertIn("one NVLink domain", out)
        self.assertIn("hgx-09", out)

    def test_only_an_elastic_job_is_restarted_on_other_units(self):
        sid = session("dcgpu-hgx-b300-ib-cable")
        r = E.apply_action(sid, "site_submit", {"job": "j-701", "assets": "b300-01,b300-02"})
        self.assertFalse(r["ok"])

    def test_drain_is_required_before_power_off(self):
        sid = session("dcgpu-mi300x-gpu-lost")
        r = E.apply_action(sid, "site_power", {"asset": "mi300-01", "op": "cycle"})
        self.assertFalse(r["ok"])
        self.assertIn("drain", r["error"])

    def test_healthy_psu_is_not_pulled_and_no_job_is_touched(self):
        sid = session("dcgpu-xe9680-psu-redundancy")
        r = E.apply_action(sid, "site_replace", {"asset": "xe9680-01", "part": "psu", "slot": "1"})
        self.assertFalse(r["ok"])
        self.assertEqual(state(sid)["jobs"]["j-501"]["state"], "RUNNING")

    def test_shell_is_read_only_and_vendor_correct(self):
        sid = session("dcgpu-mi300x-gpu-lost")
        r = E.apply_action(sid, "site_shell", {"asset": "mi300-02", "command": "nvidia-smi"})
        self.assertIn("command not found", r["output"])
        for command in ("amd-smi reset -G -g 0", "lspci; reboot", "dmesg | sh"):
            self.assertFalse(E.apply_action(sid, "site_shell", {"asset": "mi300-02", "command": command})["ok"], command)

    def test_linux_view_follows_the_hardware(self):
        sid = session("dcgpu-gb300-switch-tray")

        def links():
            return E.apply_action(sid, "site_shell", {"asset": "ct01", "command": "nvidia-smi nvlink --status -i 0"})["output"]

        self.assertEqual(links().count("<inactive>"), 2)
        play(sid, FIXES["dcgpu-gb300-switch-tray"])
        self.assertEqual(links().count("<inactive>"), 0)

    def test_failed_remap_shows_in_nvidia_smi(self):
        sid = session("dcgpu-dgx-h200-baseboard-rma")
        out = E.apply_action(sid, "site_shell", {"asset": "dgx-h200-01", "command": REMAP_QUERY})["output"]
        self.assertEqual(out.count("Yes"), 1)

    def test_cmdb_records_the_swap(self):
        sid = session("dcgpu-gb300-tray-leak")
        old = state(sid)["assets"]["ct07"]["serial"]
        play(sid, FIXES["dcgpu-gb300-tray-leak"])
        S = state(sid)
        new = S["assets"]["ct07"]["serial"]
        self.assertNotEqual(old, new)
        self.assertEqual(S["cmdb"][old]["status"], "rma")
        self.assertEqual(S["cmdb"][new]["status"], "in_service")
        self.assertTrue(any(c["serial"] == old and c["to"] == "rma" for c in S["changes"]))

    def test_alerts_clear_after_the_repair(self):
        sid = session("dcgpu-gb300-cdu-pump")
        self.assertTrue(any(x["kind"] == "thermal" for x in E.get_state(sid)["hall"]["alerts"]))
        play(sid, FIXES["dcgpu-gb300-cdu-pump"])
        self.assertEqual(E.get_state(sid)["hall"]["alerts"], [])

    def test_shared_store_and_server_registry(self):
        sid = session("dcgpu-mi300x-gpu-lost")
        rows = {r["name"]: r["status"] for r in sim_store.resources(sid) if r["engine"] == "dcgpu"}
        self.assertEqual(rows, {"mi300-01": "degraded", "mi300-02": "up"})
        play(sid, [a("drain", "mi300-01", reason="accelerator lost")])
        server = {s["hostname"]: s for s in list_servers(sid)}["mi300-01"]
        self.assertEqual(server["tags"]["sched"], "drain")

    def test_over_budget_placement_does_not_pass(self):
        slug = "dcgpu-capacity-placement"
        sid = session(slug)
        steps = [("site_rack", {**p, "rack": "a1", "u": "20"}) if p.get("asset") == "new-02" and act == "site_rack" else (act, p)
                 for act, p in FIXES[slug]]
        play(sid, steps)
        self.assertFalse(E.validate_dcgpu_lab(sid, slug)[0])
        self.assertTrue(any(x["kind"] == "rack_power" for x in E.get_state(sid)["hall"]["alerts"]))

    def test_nvlink_domain_is_enforced(self):
        sid = session("dcgpu-capacity-placement")
        play(sid, FIXES["dcgpu-capacity-placement"][:4])
        r = E.apply_action(sid, "site_submit", {"job": "j-1404", "assets": "hgx-01,new-01,new-02,ct01,ct02"})
        self.assertFalse(r["ok"])


class SiteModel(SimpleTestCase):
    def test_model_is_deterministic(self):
        def build():
            S = D.new_site("x")
            D.add_nvl72(S, "nvl1")
            D.finish_setup(S)
            return json.dumps(D.snapshot(S), sort_keys=True)

        self.assertEqual(build(), build())

    def test_healthy_rack_is_72_gpus_within_budget(self):
        S = D.new_site("x")
        D.add_nvl72(S, "nvl1")
        D.add_job(S, "j", "all", [f"ct{i:02d}" for i in range(1, 19)], nvlink=True)
        D.finish_setup(S)
        snap = D.snapshot(S)
        self.assertEqual(sum(x["gpus"] for x in snap["assets"]), 72)
        self.assertEqual(snap["alerts"], [])
        self.assertLess(snap["racks"][0]["load_kw"], snap["racks"][0]["power_kw"])
