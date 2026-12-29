"""End-to-end journeys through the HTTP routes: the data-centre floor seen from monitoring, security labs, a Forward
Deployed Engineering project from discovery to release gate, and whole interactive lessons."""
import sys

from django.core.management import call_command

from apps.question_bank.models import Project
from apps.tutorials.lessons import get_lesson
from apps.tutorials.lessons.base import QUIZ, RUN, TASK
from apps.vmware_sim.secrange_labs import SPECS

from .journey_case import ROOT, JourneyCase, restart

sys.path.insert(0, str(ROOT / "scripts"))
import fde_common  # noqa: E402


class DatacenterToMonitoringJourney(JourneyCase):
    TECHNOLOGIES = "datacenter"

    def target_health(self, sid: str, host: str) -> set:
        targets = self.get(self.console("monitoring", sid))["prometheus"]["targets"]
        found = {t["health"] for t in targets if (t.get("labels") or {}).get("host") == host}
        self.assertTrue(found, f"no scrape target for {host}: {targets}")
        return found

    def test_a_server_powered_off_on_the_floor_is_seen_down_and_comes_back(self):
        sid = self.start_lab("dc-failed-nic-reseat")
        self.get(self.console("datacenter", sid))  # monitoring scrapes the floor once it has been opened
        self.assertEqual(self.target_health(sid, "db-prod-01"), {"up"})
        self.act("datacenter", sid, "bmc_power", {"asset_id": "srv-r02-u10", "mode": "off"})
        self.assertEqual(self.target_health(sid, "db-prod-01"), {"down"})
        restart()
        self.assertEqual(self.target_health(sid, "db-prod-01"), {"down"})
        self.act("datacenter", sid, "bmc_power", {"asset_id": "srv-r02-u10", "mode": "on"})
        self.assertEqual(self.target_health(sid, "db-prod-01"), {"up"})

    def test_the_cabling_repair_passes_across_a_restart(self):
        sid = self.start_lab("dc-failed-nic-reseat")
        self.check(sid, passed=False)
        self.act("datacenter", sid, "plug_cable", {"asset_id": "srv-r01-u12", "cable_id": "NIC1-rear"})
        restart()
        self.check(sid, passed=False)
        self.act("datacenter", sid, "plug_cable", {"asset_id": "srv-r01-u12", "cable_id": "FC0"})
        self.act("datacenter", sid, "net_ping", {"host": "web-prod-01"})
        self.check(sid, passed=True)
        self.assert_solved("dc-failed-nic-reseat")


class SecurityJourneys(JourneyCase):
    TECHNOLOGIES = "cybersecurity"

    def solve(self, slug: str) -> None:
        fix = SPECS[slug]["fix"]
        sid = self.start_lab(slug)
        self.check(sid, passed=False)

        def save():
            if fix["files"]:
                self.act("secops", sid, "save_files", {"files": fix["files"]})

        if fix["files_first"]:
            save()
        for command in fix["commands"]:
            result = self.act("secops", sid, "run", {"command": command})
            self.assertEqual(result["rc"], 0, (command, result))
        if not fix["files_first"]:
            save()
        restart()
        self.check(sid, passed=True)
        self.assert_solved(slug)

    def test_alert_triage(self):
        self.solve("cyr-alert-triage")

    def test_container_compromise(self):
        self.solve("cyr-container-compromise")

    def test_windows_hardening(self):
        self.solve("cyr-windows-hardening")


class ForwardDeployedProjectJourney(JourneyCase):
    TECHNOLOGIES = "fde"
    PROJECT = "fde-northwind-support-assistant"

    def test_each_ticket_unlocks_on_its_lab_and_the_project_completes(self):
        call_command("seed_projects", verbosity=0)
        project = Project.objects.get(slug=self.PROJECT)
        labs = {lab["slug"]: lab for lab in fde_common.load()}
        tasks = list(project.tasks.select_related("validation_scenario").order_by("order"))
        self.assertEqual(len(tasks), 4)
        self.post(f"/api/projects/{project.pk}/start/")
        for task in tasks:
            url = f"/api/projects/{project.pk}/tasks/{task.pk}/update/"
            slug = task.validation_scenario.slug
            self.assertEqual(self.post(url, {"status": "done"}, status=409)["error"], "validation_required")
            sid = self.start_lab(slug)
            lab = labs[slug]
            starter = self.post(f"/api/labs/{sid}/code-validate/", {"files": lab["files"]})
            self.assertFalse(starter["passed"], slug)
            restart()
            solved = self.post(f"/api/labs/{sid}/code-validate/", {"files": fde_common.reference_files(lab)})
            self.assertTrue(solved["passed"], solved)
            self.post(url, {"status": "done"})
        detail = self.get(f"/api/projects/{self.PROJECT}/")
        self.assertEqual(project.user_progress.get(user=self.user).status, "completed", detail)


class LessonJourneys(JourneyCase):
    SLUGS = ("linux-permissions", "kubernetes-failed-rollout", "nvidia-gpu-node-architecture",
             "amd-rocm-node-architecture", "project-collector-end-to-end")

    def test_each_lesson_can_be_finished_with_a_restart_in_the_middle(self):
        for slug in self.SLUGS:
            with self.subTest(lesson=slug):
                lesson = get_lesson(slug)
                base = f"/api/tutorials/lessons/{slug}/"
                self.get(base)
                graded = [s for s in lesson.steps if s.kind in (RUN, TASK, QUIZ)]
                result = {}
                for position, step in enumerate(graded):
                    if position == len(graded) // 2:
                        restart()
                    if step.kind == QUIZ:
                        result = self.post(base + "quiz/", {"step_id": step.id, "choice": step.answer})
                    else:
                        for command in step.commands:
                            self.post(base + "run/", {"command": command})
                        result = self.post(base + "check/", {"step_id": step.id})
                    self.assertTrue(result["passed"], (step.id, result))
                self.assertTrue(result["completed"], result)
                restart()
                self.assertEqual(set(self.get(base)["passed_steps"]), {s.id for s in graded})
