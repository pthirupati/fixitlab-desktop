"""Per-task assertions: the objective checklist and guided steps must reflect real simulator state."""
from unittest.mock import MagicMock

from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from tests.composite_labs import composites
from apps.labs.acceptance_checklist import build_acceptance_checklist
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import netapp_engine as na
from apps.vmware_sim.netapp_labs import LABS
from apps.question_bank.scenario_copy import public_objectives
from apps.vmware_sim.netapp_tasks import OUTCOMES, TASKS, task_results, task_titles
from tests import AuthMixin, ScenarioMixin
from tests.test_netapp_labs import FIXES, _Lab


def _hero_fix(lab):
    lab.act("resize_volume", name="vol_web_data", size_gb=200)
    lab.act("simulate_write", volume="vol_web_data", gb=20)


ALL_FIXES = {**FIXES, "ontap-volume-offline": _hero_fix}


class TaskRegistryTests(SimpleTestCase):
    def setUp(self):
        self._labs = []

    def tearDown(self):
        for lab in self._labs:
            lab.close()

    def lab(self, slug):
        lab = _Lab(slug)
        self._labs.append(lab)
        return lab

    def results(self, lab):
        return na.lab_task_results(lab.sid, lab.slug)

    def test_every_lab_has_tasks_and_every_task_list_has_a_lab(self):
        self.assertEqual(set(TASKS), set(LABS) | {"ontap-volume-offline"})
        for slug, tasks in TASKS.items():
            self.assertGreaterEqual(len(tasks), 1, slug)
            ids = [t[0] for t in tasks]
            self.assertEqual(len(ids), len(set(ids)), f"{slug}: duplicate task ids")
            self.assertEqual(set(OUTCOMES[slug]), set(ids), f"{slug}: outcomes and tasks disagree")
            for _, do, _pred in tasks:
                self.assertGreater(len(do), 20, f"{slug}: task instruction too vague: {do!r}")
            # Outcome statements are the public objectives; the platform filters fix-instruction-shaped ones out.
            titles = task_titles(slug)
            self.assertEqual(public_objectives(titles), titles, f"{slug}: an outcome reads like a fix instruction")

    def test_no_lab_starts_with_every_task_done_and_failed_tasks_say_what_is_missing(self):
        for slug in TASKS:
            with self.subTest(slug=slug):
                res = self.results(self.lab(slug))
                self.assertFalse(all(t["done"] for t in res), f"{slug} is already complete at the start")
                for t in res:
                    if not t["done"]:
                        self.assertTrue(t["detail"], f"{slug}/{t['id']} fails without saying why")

    def test_the_labs_own_fix_completes_every_task_and_the_authoritative_grader_agrees(self):
        for slug, fix in ALL_FIXES.items():
            with self.subTest(slug=slug):
                lab = self.lab(slug)
                fix(lab)
                res = self.results(lab)
                self.assertTrue(all(t["done"] for t in res), f"{slug}: {[(t['id'], t['detail']) for t in res if not t['done']]}")
                self.assertTrue(lab.done(), f"{slug}: grader says {lab.msg()}")

    def test_no_lab_is_completed_by_another_labs_fix(self):
        # The legacy hero lab ("grow vol_web_data") is satisfied by ANY fix that also grows that volume, which is
        # legitimate, so it is exercised by its own-fix test only.
        for slug in (s for s in TASKS if s != "ontap-volume-offline"):
            for other, fix in ALL_FIXES.items():
                if other == slug:
                    continue
                with self.subTest(slug=slug, other_fix=other):
                    lab = self.lab(slug)
                    fix(lab)
                    self.assertFalse(all(t["done"] for t in self.results(lab)), f"{slug} completed by {other}")

    def test_tasks_flip_one_at_a_time_as_the_learner_works(self):
        lab = self.lab("na-svm-stopped-nfs")
        done = lambda: {t["id"]: t["done"] for t in self.results(lab)}
        self.assertEqual(done(), {"diagnose": False, "start": False, "nfs": False, "proof": False})
        lab.act("test_mount", host="app01", volume="vol_db_data")
        self.assertEqual(done(), {"diagnose": True, "start": False, "nfs": False, "proof": False})
        lab.act("start_svm", name="svm-prod")
        self.assertEqual(done(), {"diagnose": True, "start": True, "nfs": False, "proof": False})
        lab.act("enable_protocol", svm="svm-prod", protocol="nfs")
        lab.act("create_export", volume="vol_db_data", clients=["10.0.20.15"])
        lab.act("test_mount", host="app01", volume="vol_db_data")
        self.assertTrue(all(done().values()))

    def test_a_mount_that_failed_does_not_complete_the_proof_task(self):
        lab = self.lab("na-svm-stopped-nfs")
        lab.act("test_mount", host="app01", volume="vol_db_data")  # fails: SVM stopped
        proof = next(t for t in self.results(lab) if t["id"] == "proof")
        self.assertFalse(proof["done"])
        self.assertIn("failed", proof["detail"])

    def test_constraints_are_enforced_by_the_task_not_just_the_grader(self):
        lab = self.lab("na-nfs-export-client-denied")
        lab.act("create_export", volume="vol_db_data", clients=["0.0.0.0/0"])
        grant = next(t for t in self.results(lab) if t["id"] == "grant")
        self.assertFalse(grant["done"])  # opening the volume to the world is not "granting scoped access"
        lab = self.lab("na-autosize-enable")
        lab.act("resize_volume", name="vol_web_data", size_gb=150)
        lab.act("modify_volume", name="vol_web_data", autosize_mode="grow", autosize_max_gb=200)
        lab.act("simulate_write", volume="vol_web_data", gb=60)
        auto = next(t for t in self.results(lab) if t["id"] == "auto")
        self.assertFalse(auto["done"])  # a manual resize does not count as autosize doing the work

    def test_missing_state_fails_a_task_instead_of_crashing_the_check(self):
        res = task_results({}, "na-svm-stopped-nfs")
        self.assertEqual(len(res), 4)
        self.assertFalse(any(t["done"] for t in res))
        self.assertIsNone(task_results({}, "not-a-netapp-lab"))


class ChecklistIntegrationTests(SimpleTestCase):
    def test_real_results_tick_each_objective_on_its_own_and_carry_the_missing_detail(self):
        objectives = ["Start svm-prod", "Allow NFS", "Prove it"]
        results = [{"id": "a", "done": True, "detail": ""}, {"id": "b", "done": False, "detail": "NFS is not allowed"},
                   {"id": "c", "done": False, "detail": "no mount test"}]
        out = build_acceptance_checklist(objectives, passed=False, output="start nfs prove", results=results)
        self.assertEqual([c["done"] for c in out], [True, False, False])  # the keyword heuristic is NOT used
        self.assertEqual(out[1]["detail"], "NFS is not allowed")
        self.assertNotIn("detail", out[0])

    def test_misaligned_results_fall_back_to_the_old_behaviour(self):
        out = build_acceptance_checklist(["a", "b"], passed=True, results=[{"id": "x", "done": False}])
        self.assertEqual([c["done"] for c in out], [True, True])
        self.assertEqual([c["done"] for c in build_acceptance_checklist(["a"], passed=False)], [False])


class LiveCheckTests(TestCase, AuthMixin, ScenarioMixin):
    """The check and guided-step endpoints use the real per-task results."""

    STUB = "#!/usr/bin/env bash\nexit 0\n"

    def setUp(self):
        self.user = self.create_user()
        tech = self.create_tech(name="NetApp tasks")
        steps = [{"step": 1, "title": "Start the SVM", "instruction": "...", "command": "# task:start", "task": "start", "next_on": "task_check"},
                 {"step": 2, "title": "Allow NFS", "instruction": "...", "command": "# task:nfs", "task": "nfs", "next_on": "task_check"}]
        self.scenario = self.create_scenario(
            tech=tech, slug="na-svm-stopped-nfs", simulation_type="netapp", lab_mode="simulation", validation_script=self.STUB,
            objectives=task_titles("na-svm-stopped-nfs"), guided_mode={"enabled": True, "steps": steps})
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
        na.drop_session(str(self.lab.id))

    def act(self, action, **payload):
        na.get_state(str(self.lab.id), "na-svm-stopped-nfs")
        na.apply_action(str(self.lab.id), "login", {})
        return na.apply_action(str(self.lab.id), action, payload)

    def test_check_returns_a_real_per_objective_checklist(self):
        res = self.client.post(f"/api/labs/{self.lab.id}/validate/")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertFalse(body["passed"])
        self.assertEqual([c["done"] for c in body["checklist"]], [False, False, False, False])
        self.assertTrue(all(c.get("detail") for c in body["checklist"]))
        self.act("start_svm", name="svm-prod")
        body = self.client.post(f"/api/labs/{self.lab.id}/validate/").json()
        self.assertEqual([c["done"] for c in body["checklist"]], [False, True, False, False])
        self.assertIn("NFS", body["checklist"][2]["detail"])

    def test_guided_steps_verify_their_own_task_and_say_what_is_missing(self):
        url = f"/api/labs/{self.lab.id}/guided-step/"
        first = self.client.post(url, {"step_index": 0}, format="json").json()
        self.assertFalse(first["passed"])
        self.assertIn("not running", first["output"])
        self.act("start_svm", name="svm-prod")
        self.assertTrue(self.client.post(url, {"step_index": 0}, format="json").json()["passed"])
        second = self.client.post(url, {"step_index": 1}, format="json").json()
        self.assertFalse(second["passed"])
        self.act("enable_protocol", svm="svm-prod", protocol="nfs")
        self.assertTrue(self.client.post(url, {"step_index": 1}, format="json").json()["passed"])


class ScenarioFilesTests(SimpleTestCase):
    """The generated scenario files must agree with the task registry and the ticket copy."""

    LABELS = ["CONTEXT", "ENVIRONMENT", "SYMPTOM", "SYMPTOMS", "OBJECTIVE", "OBJECTIVES", "IMPACT", "TASK"]

    def scenarios(self):
        from pathlib import Path

        import yaml
        from django.conf import settings
        root = Path(settings.BASE_DIR).parent / "scenarios" / "netapp"
        for slug in sorted(set(TASKS) - composites("netapp")):
            yield slug, yaml.safe_load((root / slug / "scenario.yaml").read_text(encoding="utf-8"))

    def sections(self, text):
        import re
        ms = list(re.finditer(r"\b(" + "|".join(self.LABELS) + r")\s*:\s*", text, re.I))
        return {m.group(1).lower(): text[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(text)].strip() for i, m in enumerate(ms)}

    def test_copy_exists_for_every_lab_and_titles_are_unique_symptoms_not_causes(self):
        from apps.vmware_sim.netapp_copy import OBJECTIVES, SYMPTOMS, TITLES, goal_for
        hand_written = set(TASKS) - composites("netapp")
        self.assertEqual(set(TITLES), hand_written)
        self.assertEqual(set(SYMPTOMS), hand_written)
        self.assertEqual(set(OBJECTIVES), hand_written)
        self.assertEqual(len(set(TITLES.values())), len(TITLES))
        for slug, text in OBJECTIVES.items():
            self.assertEqual(public_objectives([text]), [text], f"{slug}: objective reads like a fix instruction")
        self.assertEqual(goal_for("na-svm-stopped-nfs"), {"title": TITLES["na-svm-stopped-nfs"], "objective": OBJECTIVES["na-svm-stopped-nfs"]})
        self.assertIsNone(goal_for("unrelated-slug"))

    def test_each_file_matches_the_registry(self):
        from apps.vmware_sim.netapp_copy import SYMPTOMS, TITLES
        for slug, data in self.scenarios():
            with self.subTest(slug=slug):
                self.assertEqual(data["title"], TITLES[slug])
                self.assertEqual(data["initial_state"], SYMPTOMS[slug])
                self.assertEqual(data["objectives"], task_titles(slug))
                guided = data["guided_mode"]
                self.assertTrue(guided["enabled"] and guided["authored"])
                self.assertEqual([s["task"] for s in guided["steps"]], [t[0] for t in TASKS[slug]])
                self.assertTrue(all(s["command"] == f"# task:{s['task']}" and s["next_on"] == "task_check" for s in guided["steps"]))
                self.assertEqual([h["order"] for h in data["hints"]], [1, 2, 3])
                costs = [h["cost"] for h in data["hints"]]
                self.assertEqual(costs, sorted(costs))
                self.assertTrue(data["hints"][0]["content"].startswith("Where to look"))
                self.assertTrue(data["hints"][1]["content"].startswith("Step by step"))
                self.assertTrue(data["hints"][2]["content"].startswith("Full solution"))
                self.assertIn(data["category"], {"Foundations", "Capacity & Efficiency", "Data Protection", "High Availability & DR", "VMware Integration",
                                                 "Security & Compliance", "Performance & Operations"})

    def test_descriptions_parse_into_the_platform_sections_and_state_the_rules(self):
        for slug, data in self.scenarios():
            with self.subTest(slug=slug):
                got = self.sections(data["description"])
                self.assertEqual(set(got), {"context", "impact", "environment", "symptom", "objective", "task"})
                self.assertIn("RULES:", got["task"])
                self.assertIn("LIMITATIONS:", got["task"])
                self.assertEqual(got["symptom"], data["initial_state"])

    def test_the_hero_lab_keeps_a_legacy_grader_but_the_same_format(self):
        slug, data = next(x for x in self.scenarios() if x[0] == "ontap-volume-offline")
        self.assertEqual(len(data["guided_mode"]["steps"]), 2)


class SeedGuidedModeTests(TestCase):
    def test_authored_guided_steps_are_stored_and_template_steps_are_not(self):
        from pathlib import Path

        from django.conf import settings
        from django.core.management import call_command

        from apps.question_bank.models import Scenario
        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="netapp", verbosity=0)
        lab = Scenario.objects.get(slug="na-svm-stopped-nfs")
        self.assertTrue(lab.guided_mode["authored"])
        self.assertEqual([s["task"] for s in lab.guided_mode["steps"]], ["diagnose", "start", "nfs", "proof"])
        self.assertEqual(lab.objectives, task_titles("na-svm-stopped-nfs"))
        # A retired template clone carries the generic boilerplate steps in its YAML; those must NOT be persisted.
        clone = Scenario.objects.get(slug="academy-netapp-001-learn-svm")
        self.assertEqual(clone.guided_mode, {})
