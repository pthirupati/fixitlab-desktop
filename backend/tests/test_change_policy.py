"""The company-wide change policy: what is major, who approves it, and both doors (terminal and console)."""

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.accounts.models import User
from apps.itsm import approvals, chg, change, lab_steps, policy
from apps.labs import shown_solution
from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology

_LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


class ClassifyTests(SimpleTestCase):
    def test_terminal_commands(self):
        cases = {
            "reboot": ["reboot"], "sudo systemctl reboot": ["reboot"], "shutdown -r now": ["reboot"],
            "shutdown -h now": ["poweroff"], "dnf update --security -y": ["patch"], "apt update": [], "dnf check-update": [],
            "systemctl restart nginx": ["restart"], "systemctl restart postgresql": ["database"],
            "firewall-cmd --list-all": [], "firewall-cmd --permanent --add-port=80/tcp && firewall-cmd --reload": ["firewall"],
            "kubectl -n prod delete namespace old": ["delete"], "kubectl delete pod web-1": [],
            "kubectl drain node2 --ignore-daemonsets": ["reboot"], "terraform destroy -auto-approve": ["delete"],
            "configure terminal": ["network"], "usermod -aG wheel amy": ["access"], 'mysql -e "drop table t"': ["database"],
            'echo "reboot later"': [], "grep reboot /var/log/messages": [], "bash -c 'poweroff'": ["poweroff"],
            "ssh root@web01 'reboot'": ["reboot"], "cat > fix.sh <<'EOF'\nreboot\nEOF": [], "man reboot": [],
            "aws ec2 terminate-instances --instance-ids i-1": ["delete"],
        }
        for line, expected in cases.items():
            self.assertEqual(policy.classify_command(line), expected, line)

    def test_new_track_and_platform_commands(self):
        for line, expected in (
            ("redis-cli -a secret flushall", ["delete"]),
            ("redis-cli config set maxmemory 1gb", ["database"]),
            ("redis-cli config get maxmemory", []),
            ("redis-cli --user admin --pass x acl setuser app on", ["access"]),
            ("redis-cli replicaof no one", ["database"]),
            ("systemctl restart redis", ["database"]),
            ("docker service rm web", ["delete"]),
            ("docker service scale web=3", ["capacity"]),
            ("oc adm drain node1", ["reboot"]),
            ("oc adm policy add-scc-to-user anyuid -z app", ["access"]),
            ("az redis firewall-rules create --name r", ["firewall"]),
            ("aiplat gateway key revoke team-a", ["access"]),
            ("git push --force origin main", []),
        ):
            self.assertEqual(policy.classify_command(line), expected, line)
        self.assertEqual(policy.classify_action("soc", "panos_cli", {"line": "commit"}), ["firewall"])
        self.assertEqual(policy.classify_action("soc", "panos_cli", {"line": "show rules"}), [])

    def test_console_actions(self):
        self.assertEqual(policy.classify_action("vmware", "delete_snapshot"), [])
        self.assertEqual(policy.classify_action("vmware", "delete_vm"), ["delete"])
        self.assertEqual(policy.classify_action("aws", "add_sg_rule"), ["firewall"])
        self.assertEqual(policy.classify_action("datacenter", "bmc_power", {"mode": "cycle"}), ["reboot"])
        self.assertEqual(policy.classify_action("datacenter", "bmc_power", {"mode": "on"}), [])
        self.assertEqual(policy.classify_action("k8s", "kubectl", {"line": "kubectl drain node1"}), ["reboot"])
        self.assertEqual(policy.classify_action("docker", "remove_container"), [])
        self.assertEqual(policy.classify_action("nmap", "reset"), [])

    def test_high_risk_needs_the_change_manager_and_security_signs_firewall_changes(self):
        assessment = approvals.assess(["delete"], ["netapp-01"])
        self.assertEqual(assessment["risk"], "high")
        self.assertTrue(assessment["affected"])
        roles = [a["role"] for a in approvals.required(["delete"], assessment)]
        self.assertIn("Change manager", roles)
        self.assertIn("CAB", roles)
        roles = [a["role"] for a in approvals.required(["firewall"], approvals.assess(["firewall"], []))]
        self.assertIn("Security", roles)


@override_settings(ITSM_CHANGE_CONTROL=True)
@override_settings(CACHES=_LOCMEM)
class GateFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="chg", email="chg@t.com", password="pass12345")
        tech = Technology.objects.create(name="Linux Change", slug="linux", icon="server")
        self.scenario = Scenario.objects.create(title="Patch", slug="chg-patch", technology=tech, description="x",
                                                is_active=True, is_free=True)
        self.session = LabSession.objects.create(user=self.user, scenario=self.scenario, status="RUNNING")

    def door(self, line):
        return chg.terminal_door(self.session, line)

    def test_classes_are_disjoint(self):
        self.assertFalse(set(policy.NORMAL) & set(policy.STANDARD))

    def test_on_by_default_refused_then_approved_then_allowed(self):
        self.assertIn("without an approved change", self.door("reboot"))
        self.assertIsNone(self.door("ls -l"))
        said = self.door("chg raise --wait actions=reboot")
        self.assertIn("implementing", said)
        self.assertIn("(modelled)", said)
        self.assertIsNone(self.door("reboot"))
        self.assertIn("without an approved change", self.door("dnf update -y"))

    def test_approval_takes_a_moment_and_cannot_be_skipped(self):
        said = self.door("chg raise actions=reboot")
        self.assertIn("waiting for approval", said)
        self.assertIn("Still waiting for approval", self.door("chg start"))
        self.assertIn("without an approved change", self.door("reboot"))

    def test_a_standard_change_runs_at_once_and_names_its_policy(self):
        self.assertIsNone(self.door("systemctl restart nginx"))
        incident = change.incident_for(self.session.id)
        self.assertTrue(incident.notes.filter(body__contains="STD-001").exists())

    def test_weak_change_is_sent_back_and_emergency_needs_a_major_incident(self):
        said = self.door("chg raise --wait actions=reboot backout='no'")
        self.assertIn("not approved", said)
        said = self.door("chg raise --wait --emergency actions=reboot")
        self.assertIn("live major incident", said)
        self.scenario.jira_priority = "Critical"
        self.scenario.save(update_fields=["jira_priority"])
        self.assertIn("duty manager", self.door("chg raise --wait --emergency actions=reboot"))

    def test_close_needs_a_review_and_shuts_the_gate(self):
        self.door("chg raise --wait actions=reboot")
        number = change.session_changes(self.session.id)[-1].number
        self.assertIn("15 characters", self.door(f"chg close {number} ok"))
        self.assertIn("closed", self.door(f"chg close {number} 'server is back and nginx answers'"))
        self.assertIn("without an approved change", self.door("reboot"))

    def test_console_button_raises_and_the_route_is_held(self):
        url = f"/api/itsm/sessions/{self.session.id}/change/"
        from rest_framework.test import APIClient

        api = APIClient()
        api.force_authenticate(self.user)
        res = api.post(url, {"actions": ["delete"], "wait": True}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["changes"][-1]["change"]["stage"], change.STAGE_IMPLEMENT)
        self.assertIsNone(change.require(self.session.id, ["delete"], "anything"))

    def test_relaxed_lets_the_action_run_and_says_so_without_approving_anything(self):
        import tempfile

        from desktop import config_store

        with tempfile.TemporaryDirectory() as data, override_settings(DATA_DIR=data):
            self.assertFalse(change.relaxed())
            self.assertIn("without an approved change", self.door("reboot"))
            config_store.save({"change_mode": "relaxed"})
            self.assertIsNone(self.door("reboot"))
            incident = change.incident_for(self.session.id)
            self.assertTrue(incident.notes.filter(body__contains="relaxed in Settings: reboot").exists())
            self.assertEqual(change.session_changes(self.session.id), [])  # no approval was made up
            config_store.save({"change_mode": "enforced"})
            self.assertIn("without an approved change", self.door("reboot"))
            with self.assertRaises(ValueError):
                config_store.save({"change_mode": "off"})

    def test_a_draft_is_prefilled_and_submits_nothing(self):
        from rest_framework.test import APIClient

        api = APIClient()
        api.force_authenticate(self.user)
        url = f"/api/itsm/sessions/{self.session.id}/change/"
        res = api.post(url, {"draft": True, "actions": ["reboot"]}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["draft"]["actions"], ["reboot"])
        self.assertTrue(res.json()["draft"]["backout_plan"])
        self.assertEqual(change.session_changes(self.session.id), [])
        self.assertIsNotNone(change.require(self.session.id, ["reboot"]))

    def test_a_change_that_names_a_system_does_not_cover_another(self):
        self.door("chg raise --wait actions=reboot ci=web-prod-01")
        self.assertIsNone(change.require(self.session.id, ["reboot"], "web-prod-01"))
        self.assertIsNotNone(change.require(self.session.id, ["reboot"], "db-prod-01"))

    def test_practice_labs_are_sandboxes(self):
        practice = Scenario.objects.create(title="Play", slug="chg-play", technology=self.scenario.technology,
                                           description="x", is_active=False, is_practice=True)
        session = LabSession.objects.create(user=self.user, scenario=practice, status="RUNNING")
        self.assertIsNone(chg.terminal_door(session, "reboot"))

    def test_solution_and_seed_text_carry_the_change_step(self):
        from unittest import mock

        with mock.patch.object(lab_steps, "_table", return_value={"chg-patch": ["patch", "reboot"]}):
            text = shown_solution.render(self.scenario, "Fix it.\n```\ndnf update -y\n```")
            self.assertEqual(shown_solution.commands(text)[0], "chg raise --wait actions=patch,reboot")
            data = {"slug": "chg-patch", "objectives": [], "hints": [{"order": 1, "content": "look"}]}
            lab_steps.add_to(data)
            self.assertTrue(data["objectives"][0].startswith("Change control"))
            self.assertIn("chg raise", data["hints"][0]["content"])

