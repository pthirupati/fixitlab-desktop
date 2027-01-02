"""The after-pass review describes the recorded commands against the lab's own reference (apps.progress.review)."""
from django.test import SimpleTestCase, override_settings

from apps.labs.models import CommandHistory, LabSession
from apps.progress import command_kinds, review
from apps.progress.attempts import record_action
from apps.question_bank.models import Scenario, Technology
from tests.journey_case import JourneyCase


class CommandKindTests(SimpleTestCase):
    def test_looking_and_changing_are_told_apart(self):
        for line in ("df -h", "systemctl status nginx", "cat /etc/fstab | grep nfs", "cd /tmp"):
            self.assertEqual(command_kinds.kind(line), "look", line)
        for line in ("sudo systemctl restart nginx", "echo x > /etc/motd", "rm /var/log/a.log", "sed -i s/a/b/ /etc/x",
                     "setenforce 0", "kubectl delete pod web"):
            self.assertEqual(command_kinds.kind(line), "change", line)
        self.assertEqual(command_kinds.kind("chg raise --wait actions=config"), "change_control")
        self.assertEqual(command_kinds.kind("./mystery"), "other")

    def test_the_reference_matches_the_same_effect_not_the_same_words(self):
        reference = ["systemctl restart nginx", "sed -i s/a/b/ /etc/nginx/nginx.conf"]
        mine = [{"text": t, "kind": command_kinds.kind(t)} for t in
                ("vi /etc/nginx/nginx.conf", "systemctl start nginx.service", "systemctl restart sshd",
                 "setenforce 0", "setenforce 1")]
        found = review.compare(mine, reference)
        self.assertEqual(found["extra_changes"], ["systemctl restart sshd", "setenforce 0", "setenforce 1"])
        self.assertEqual(found["unused_reference"], [])
        self.assertEqual([(r["command"], r["put_back"]) for r in found["risky"]], [("setenforce 0", True)])

    def test_nothing_recorded_means_nothing_claimed(self):
        found = review.compare([], ["systemctl restart nginx"])
        self.assertEqual(found, {"extra_changes": [], "risky": [], "unused_reference": [], "repeats": []})


@override_settings(ROOT_URLCONF="config.urls_desktop", DESKTOP_MODE=True, FIXITLAB_UNTIMED_PRACTICE=True)
class ReviewRouteTests(JourneyCase):
    def session(self, passed):
        tech = Technology.objects.create(slug="linux", name="Linux")
        lab = Scenario.objects.create(slug="review-me", title="Review me", technology=tech, description="d",
                                      solution_explanation="Restart it.")
        return LabSession.objects.create(user=self.user, scenario=lab, status="COMPLETED" if passed else "RUNNING",
                                         validation_passed=passed)

    def test_the_review_is_closed_until_the_pass(self):
        session = self.session(False)
        self.get(f"/api/labs/{session.pk}/review/", status=403)

    def test_it_lists_terminal_and_console_work(self):
        session = self.session(True)
        CommandHistory.objects.create(session=session, command="df -h")
        record_action(session.pk, "", "power_on", {"vm_name": "web01", "password": "not-kept"})
        data = self.get(f"/api/labs/{session.pk}/review/")
        self.assertEqual([e["text"] for e in data["yours"]], ["df -h", "power on web01"])
        self.assertEqual((data["looks"], data["changes"], data["checks_recorded"]), (1, 1, False))
        self.assertNotIn("not-kept", str(LabSession.objects.get(pk=session.pk).metadata))
