"""Shift mode: the queue, the page, unverified and non-lasting fixes coming back, and the handover (apps.progress.shift)."""
from django.test import override_settings

from apps.labs.models import CommandHistory, LabSession
from apps.progress import shift
from apps.question_bank.models import Scenario
from tests.journey_case import JourneyCase

ACL = "lx-acl-shared-dir"


@override_settings(ROOT_URLCONF="config.urls_desktop", DESKTOP_MODE=True, FIXITLAB_UNTIMED_PRACTICE=True)
class ShiftTests(JourneyCase):
    TECHNOLOGIES = "linux"

    def act(self, action, status=200, **body):
        return self.post("/api/progress/shift/", {"action": action, **body}, status=status)

    def items(self, data, kind=None):
        return [i for i in data["shift"]["items"] if kind in (None, i["kind"])]

    def open_ticket(self, item) -> str:
        sid = self.post(f"/api/labs/{item['scenario_id']}/start/", status=(200, 201))["id"]
        return str(sid)

    def busy(self, sid):
        session = LabSession.objects.get(pk=sid)
        for command in ("df -h", "id", "uptime"):
            CommandHistory.objects.create(session=session, command=command)

    def test_the_page_arrives_only_once_work_is_under_way(self):
        data = self.act("start")
        self.assertEqual(len(self.items(data)), shift.QUEUED)
        self.assertIsNone(data["page"])
        self.assertIn("already running", self.act("start", status=400)["error"])
        sid = self.open_ticket(self.items(data)[0])
        self.assertIsNone(self.get("/api/progress/shift/")["page"])
        self.busy(sid)
        data = self.get("/api/progress/shift/")
        self.assertEqual(data["page"]["kind"], "page")
        self.assertEqual(len(self.items(data)), shift.QUEUED + 1)
        self.assertIsNone(self.act("acknowledge", key=data["page"]["key"])["page"])

    def test_a_ticket_closed_without_a_check_comes_back_after_the_handover(self):
        data = self.act("start")
        ticket = self.items(data)[0]
        self.assertIn("Open the ticket", self.act("close_unverified", status=400, key=ticket["key"])["error"])
        sid = self.open_ticket(ticket)
        data = self.act("close_unverified", key=ticket["key"])
        closed = next(i for i in self.items(data) if i["key"] == ticket["key"])
        self.assertEqual(closed["status"], "closed_unverified")
        self.assertEqual(LabSession.objects.get(pk=sid).status, "TERMINATED")
        self.assertEqual(self.items(data, "returned"), [])  # not at once
        self.assertIn("handover note", self.act("end", status=400, note=" ")["error"])
        data = self.act("end", note="Web box still needs a look.")
        self.assertFalse(data["active"])
        self.assertTrue(any("closed without a check" in line for line in data["last"]["record"]))
        data = self.act("start")
        self.assertEqual(data["shift"]["handover_in"], "Web box still needs a look.")
        back = self.items(data, "returned")
        self.assertEqual([i["slug"] for i in back], [ticket["slug"]])
        self.assertIn("without running its check", back[0]["reason"])
        self.assertEqual(back[0]["status"], "waiting")  # the earlier lab does not count for the new ticket
        self.assertIsNone(data["page"])

    def test_a_passed_check_closes_the_ticket_and_the_reference_fix_outlives_the_reboot(self):
        lab = Scenario.objects.get(slug=ACL)
        self.assertTrue(shift._reference_survives(lab))
        self.act("start")
        with_ticket = shift._item(lab, "ticket")
        from django.db import transaction
        with transaction.atomic():
            stored = shift._load(self.user)
            stored["shift"]["items"].insert(0, with_ticket)
            shift._save(self.user, stored)
        sid = self.start_lab(ACL)
        shift_item = next(i for i in self.items(self.get("/api/progress/shift/")) if i["slug"] == ACL)
        self.assertEqual(shift_item["status"], "working")
        for line in ("chg raise --wait actions=access", *__import__(
                "apps.labs.provisioner.simulation.linux_labs", fromlist=["LABS"]).LABS[ACL].fix):
            self._type(sid, line)
        self.check(sid, True)
        data = self.get("/api/progress/shift/")
        self.assertEqual(next(i for i in self.items(data) if i["slug"] == ACL)["status"], "verified")
        self.assertEqual(self.items(data, "returned"), [])

    def _type(self, sid, line):
        """A line typed in the lab terminal, through the same guard the terminal uses."""
        from apps.itsm.chg import terminal_door
        from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner

        session = LabSession.objects.get(pk=sid)
        if terminal_door(session, line) is None:
            SimulationProvisioner().execute_command(session.container_id, line)

    def test_a_fix_that_does_not_outlast_the_reboot_comes_back(self):
        from unittest import mock

        self.act("start")
        lab = Scenario.objects.get(slug=ACL)
        from django.db import transaction
        with transaction.atomic():
            stored = shift._load(self.user)
            stored["shift"]["items"].insert(0, shift._item(lab, "ticket"))
            shift._save(self.user, stored)
        session = LabSession.objects.create(user=self.user, scenario=lab, status="RUNNING", provider="simulation")
        CommandHistory.objects.create(session=session, command="setenforce 0")
        provisioner = mock.Mock()
        provisioner.run_validation.return_value = (False, "not after the reboot")
        with mock.patch.object(shift, "_reference_survives", return_value=True):
            shift.after_pass(session, provisioner, "resource")
        provisioner.execute_command.assert_called_once_with("resource", "reboot")
        with transaction.atomic():
            owed = shift._load(self.user)["debts"]
        self.assertEqual([(d["cause"], d["scenario_id"]) for d in owed], [("reboot", lab.pk)])
        self.assertIn("setenforce 0", owed[0]["reason"])

    def test_the_learner_is_not_blamed_when_the_reference_does_not_outlast_it_either(self):
        from unittest import mock

        self.act("start")
        lab = Scenario.objects.get(slug=ACL)
        session = LabSession.objects.create(user=self.user, scenario=lab, status="RUNNING", provider="simulation")
        provisioner = mock.Mock()
        with mock.patch.object(shift, "_reference_survives", return_value=False):
            shift.after_pass(session, provisioner, "resource")
        provisioner.execute_command.assert_not_called()
