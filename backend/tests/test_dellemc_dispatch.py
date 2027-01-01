"""dellemc-* / powermax-* labs reach their own graders through the production dispatcher and platform endpoints."""
import math
import random
import re
import uuid
from pathlib import Path
from unittest.mock import MagicMock

from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from tests.composite_labs import composites
from apps.labs.tracks import product_kit
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.question_bank.scenario_copy import public_objectives
from apps.vmware_sim import dellemc_engine as de
from apps.vmware_sim import dellemc_model as m
from apps.vmware_sim.dellemc_copy import OBJECTIVES, SYMPTOMS, TITLES, goal_for
from apps.vmware_sim.dellemc_labs import LABS
from apps.vmware_sim.dellemc_tasks import task_titles
from tests import AuthMixin, ScenarioMixin
from tests.test_dellemc_labs import FIXES, _Lab

STUB = "#!/usr/bin/env bash\nexit 0\n"
APPS = Path(__file__).resolve().parent.parent / "apps" / "vmware_sim"


def _provision(case, slug):
    tech = case.create_tech(name=f"Dell {slug[-12:]}")
    scenario = case.create_scenario(tech=tech, slug=slug, simulation_type="dellemc", lab_mode="simulation", validation_script=STUB,
                                    objectives=task_titles(slug))
    lab = LabSession.objects.create(user=case.user, scenario=scenario, status="RUNNING", provider="simulation")
    session = MagicMock()
    session.id = lab.id
    session.scenario = scenario
    prov = SimulationProvisioner()
    resource_id, _ = prov.provision(session)
    LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
    return prov, resource_id, lab


class DellLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = _provision(self, slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    adapter = _Lab.__new__(_Lab)
                    adapter.slug, adapter.sid = slug, str(lab.id)
                    de.get_state(adapter.sid, slug)
                    adapter.act("login")
                    fix(adapter)
                    passed, msg = prov.run_validation(resource_id, STUB, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                finally:
                    prov.terminate(resource_id)
                    de.drop_session(str(lab.id))


class DellLiveCheckTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()
        self.slug = "dellemc-port-offline"
        tech = self.create_tech(name="Dell tasks")
        steps = [{"step": 1, "title": "Ports", "instruction": "...", "command": "# task:ports", "task": "ports", "next_on": "task_check"},
                 {"step": 2, "title": "Rescan", "instruction": "...", "command": "# task:rescan", "task": "rescan", "next_on": "task_check"}]
        self.scenario = self.create_scenario(tech=tech, slug=self.slug, simulation_type="dellemc", lab_mode="simulation", validation_script=STUB,
                                             objectives=task_titles(self.slug), guided_mode={"enabled": True, "steps": steps})
        self.lab = LabSession.objects.create(user=self.user, scenario=self.scenario, status="RUNNING", provider="simulation")
        session = MagicMock()
        session.id = self.lab.id
        session.scenario = self.scenario
        self.prov = SimulationProvisioner()
        self.resource_id, _ = self.prov.provision(session)
        LabSession.objects.filter(pk=self.lab.pk).update(container_id=self.resource_id)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def tearDown(self):
        self.prov.terminate(self.resource_id)
        de.drop_session(str(self.lab.id))

    def act(self, action, **p):
        de.get_state(str(self.lab.id), self.slug)
        de.apply_action(str(self.lab.id), "login", {})
        return de.apply_action(str(self.lab.id), action, p)

    def test_check_returns_a_real_per_objective_checklist(self):
        body = self.client.post(f"/api/labs/{self.lab.id}/validate/").json()
        self.assertFalse(body["passed"])
        self.assertEqual([c["done"] for c in body["checklist"]], [False, False])
        self.assertTrue(all(c.get("detail") for c in body["checklist"]))
        self.act("set_port_status", port="FA-1D:5", status="online")
        self.act("set_port_status", port="FA-2D:5", status="online")
        body = self.client.post(f"/api/labs/{self.lab.id}/validate/").json()
        self.assertEqual([c["done"] for c in body["checklist"]], [True, False])

    def test_guided_steps_verify_their_own_task_and_say_what_is_missing(self):
        url = f"/api/labs/{self.lab.id}/guided-step/"
        first = self.client.post(url, {"step_index": 0}, format="json").json()
        self.assertFalse(first["passed"])
        self.assertIn("offline", first["output"])
        self.act("set_port_status", port="FA-1D:5", status="online")
        self.act("set_port_status", port="FA-2D:5", status="online")
        self.assertTrue(self.client.post(url, {"step_index": 0}, format="json").json()["passed"])
        self.assertFalse(self.client.post(url, {"step_index": 1}, format="json").json()["passed"])
        self.act("rescan_host", host="db01")
        self.assertTrue(self.client.post(url, {"step_index": 1}, format="json").json()["passed"])


class DellSeedTests(TestCase):
    def test_seed_activates_the_real_labs_and_retires_the_template_clones(self):
        from django.conf import settings
        from django.core.management import call_command

        from apps.question_bank.models import Scenario

        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="dellemc", verbosity=0)
        active = set(Scenario.objects.filter(technology__slug="dellemc", is_active=True).values_list("slug", flat=True))
        self.assertEqual(active, set(LABS) | product_kit.slugs("dellemc"))
        retired = Scenario.objects.filter(technology__slug="dellemc", is_active=False)
        self.assertEqual(retired.count(), 0)
        self.assertEqual(len(composites("dellemc")), 149)
        self.assertEqual(Scenario.objects.filter(technology__slug="dellemc").count(), 183 + len(product_kit.slugs("dellemc")))
        guided = Scenario.objects.get(slug="dellemc-port-offline").guided_mode
        self.assertTrue(guided["authored"])
        self.assertEqual([s["task"] for s in guided["steps"]], ["ports", "rescan"])


class DellScenarioFilesTests(SimpleTestCase):
    LABELS = ["CONTEXT", "ENVIRONMENT", "SYMPTOM", "SYMPTOMS", "OBJECTIVE", "OBJECTIVES", "IMPACT", "TASK"]

    def scenarios(self):
        import yaml
        from django.conf import settings
        root = Path(settings.BASE_DIR).parent / "scenarios" / "dellemc"
        for slug in sorted(set(LABS) - composites("dellemc")):
            yield slug, yaml.safe_load((root / slug / "scenario.yaml").read_text(encoding="utf-8"))

    def test_copy_exists_for_every_lab_and_is_symptom_and_outcome_shaped(self):
        hand_written = set(LABS) - composites("dellemc")
        self.assertEqual(set(TITLES), hand_written)
        self.assertEqual(set(SYMPTOMS), hand_written)
        self.assertEqual(set(OBJECTIVES), hand_written)
        self.assertEqual(len(set(TITLES.values())), len(TITLES))
        for slug, text in OBJECTIVES.items():
            self.assertEqual(public_objectives([text]), [text], f"{slug}: objective reads like a fix instruction")
        for slug in LABS:
            self.assertEqual(public_objectives(task_titles(slug)), task_titles(slug), f"{slug}: a task outcome reads like a fix instruction")
        self.assertEqual(goal_for("dellemc-port-offline")["title"], TITLES["dellemc-port-offline"])
        self.assertIsNone(goal_for("unrelated"))

    def test_each_file_matches_the_registry(self):
        for slug, data in self.scenarios():
            with self.subTest(slug=slug):
                self.assertEqual(data["title"], TITLES[slug])
                self.assertEqual(data["initial_state"], SYMPTOMS[slug])
                self.assertEqual(data["objectives"], task_titles(slug))
                self.assertEqual(data["simulation_type"], "dellemc")
                guided = data["guided_mode"]
                self.assertTrue(guided["enabled"] and guided["authored"])
                self.assertEqual([s["task"] for s in guided["steps"]], [t[0] for t in LABS[slug]["tasks"]])
                self.assertEqual([h["order"] for h in data["hints"]], [1, 2, 3])
                self.assertEqual([h["content"].split(":")[0] for h in data["hints"]], ["Where to look", "Step by step", "Full solution"])
                costs = [h["cost"] for h in data["hints"]]
                self.assertEqual(costs, sorted(costs))
                ms = list(re.finditer(r"\b(" + "|".join(self.LABELS) + r")\s*:\s*", data["description"], re.I))
                got = {x.group(1).lower() for x in ms}
                self.assertEqual(got, {"context", "impact", "environment", "symptom", "objective", "task"})
                self.assertIn("RULES:", data["description"])

    def test_the_free_hero_lab_stays_free(self):
        import yaml
        from django.conf import settings
        data = yaml.safe_load((Path(settings.BASE_DIR).parent / "scenarios" / "dellemc" / "powermax-masking-broken" / "scenario.yaml").read_text(encoding="utf-8"))
        self.assertTrue(data["is_free"])


# ── malformed input / robustness ─────────────────────────────────────────────

def _all_actions() -> list[str]:
    src = "".join((APPS / f).read_text() for f in ("dellemc_actions.py", "dellemc_engine.py", "dellemc_platforms.py"))
    acts: set[str] = set()
    for mm in re.finditer(r'(?:action|\ba) (?:==|in) (\(?[^:\n]*)\:', src):
        acts |= set(re.findall(r'"([a-z_0-9]+)"', mm.group(1)))
    return sorted(acts - {"login", "switch_user", "lock_user"})


def _invariants(st: dict) -> list[str]:
    out = []
    for v in st["volumes"]:
        if not (isinstance(v["size_gb"], (int, float)) and v["size_gb"] > 0 and math.isfinite(v["size_gb"])):
            out.append(f"volume {v['id']} size {v['size_gb']}")
        if v["allocated_gb"] < -0.01 or v["allocated_gb"] > v["size_gb"] + 0.01:
            out.append(f"volume {v['id']} allocated {v['allocated_gb']} of {v['size_gb']}")
    ids = [v["id"] for v in st["volumes"]]
    if len(ids) != len(set(ids)):
        out.append("duplicate volume ids")
    for g in st["storage_groups"]:
        for vid in g["volumes"]:
            if vid not in ids:
                out.append(f"{g['name']} lists missing volume {vid}")
    for mv in st["masking_views"]:
        if not m.sg(st, mv["storage_group"]) or not m.host(st, mv["host"]) or not m.find(st["port_groups"], "name", mv["port_group"]):
            out.append(f"masking view {mv['name']} points at a missing object")
    dd = st.get("dd")
    if dd:
        for t in dd["mtrees"]:
            if t["logical_gb"] < -0.01 or t["physical_gb"] < -0.01:
                out.append(f"mtree {t['name']} negative usage")
        if dd["reclaimable_gb"] < -0.01:
            out.append("negative reclaimable")
    names = [v["name"] for v in st.get("ps", {}).get("volumes", [])]
    if len(names) != len(set(names)):
        out.append("duplicate PowerStore volumes")
    wwns = [w for h in st["hosts"] for w in h["initiators"]]
    if len(wwns) != len(set(wwns)):
        out.append("an initiator belongs to two hosts")
    return out


class DellRobustnessTests(SimpleTestCase):
    def setUp(self):
        self.sid = str(uuid.uuid4())
        de.get_state(self.sid, "powermax-masking-broken")
        de.apply_action(self.sid, "login", {})

    def tearDown(self):
        de.drop_session(self.sid)

    def test_wrong_types_are_refused_not_raised(self):
        for action, payload in [("create_volume", {"size_gb": "abc"}), ("create_volume", {"size_gb": [1]}), ("create_storage_group", {"name": 5}),
                                ("set_host_io_limit", {"storage_group": "SG_db_prod", "iops": None}), ("create_host", {"name": "h", "initiators": 7}),
                                ("advance_time", {"hours": {}}), ("expand_volume", {"volume_id": "0001", "size_gb": float("nan")}),
                                ("create_zone", {"initiator": 12, "port": ["x"]})]:
            res = de.apply_action(self.sid, action, payload)
            self.assertFalse(res["ok"], action)
            self.assertTrue(res["error"], action)

    def test_bad_envelope_and_unknown_action(self):
        self.assertIn("payload", de.apply_action(self.sid, "create_volume", ["x"])["error"])
        self.assertIn("Missing action", de.apply_action(self.sid, None, {})["error"])
        self.assertIn("Unknown action", de.apply_action(self.sid, "nope", {})["error"])

    def test_actions_need_a_signed_in_session(self):
        sid = str(uuid.uuid4())
        try:
            de.get_state(sid, "")
            self.assertIn("Sign in", de.apply_action(sid, "create_volume", {"size_gb": 10})["error"])
        finally:
            de.drop_session(sid)

    def test_an_unregistered_scenario_cannot_be_completed(self):
        sid = str(uuid.uuid4())
        try:
            de.get_state(sid, "some-unregistered-slug")
            ok, msg = de.validate_dellemc_lab(sid, "some-unregistered-slug")
            self.assertFalse(ok)
            self.assertIn("No grader", msg)
        finally:
            de.drop_session(sid)

    def test_random_mutations_never_crash_or_break_invariants(self):
        rng = random.Random(21)
        acts = _all_actions()
        vals = [-5, 0, 1, 3.7, 10, 10 ** 9, 10 ** 30, "7", "abc", None, float("inf"), "", "x" * 70, "💥", ["0001"], ["FA-1D:4"]]
        names = ["0001", "0002", "0003", "0004", "SG_web_prod", "SG_db_prod", "web01", "db01", "PG_web", "PG_db", "FA-1D:4", "FA-2D:5", "RDFG-10", "MV_web01",
                 "10:00:00:00:c9:aa:bb:02", "db_daily", "x",
                 "/data/col1/backup", "mtree://dd9400-dr/data/col1/backup", "vol_orders"]
        keys = ["name", "volume_id", "volume_ids", "storage_group", "host", "port_group", "port", "initiator", "initiators", "size_gb", "count", "iops", "slo", "hours",
                "gb", "generation", "target_sg", "status", "pct", "role", "mode", "ports", "active", "compression", "ttl_hours", "copy", "parent",
                "mtree", "quota_gb", "volume", "node", "fan", "psu", "op", "kind", "path", "policy", "interval_h", "keep", "min_days", "max_days",
                "destination", "new_name", "snapshot", "backup"]
        for i in range(2500):
            payload = {k: rng.choice(vals + names) for k in rng.sample(keys, rng.randint(1, 7))}
            de.apply_action(self.sid, rng.choice(acts), payload)  # must not raise
            if i % 100 == 0:
                self.assertEqual(_invariants(de._load(self.sid)["state"]), [], i)
        self.assertEqual(_invariants(de._load(self.sid)["state"]), [])
