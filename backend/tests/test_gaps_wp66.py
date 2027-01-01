"""Change control over configuration and scripts, company changes, suggestions, and the consoles that joined."""

from django.test import SimpleTestCase, override_settings

from apps.itsm import change, company, operations, policy, service_mgmt
from apps.itsm.models import ItsmTicket
from apps.labs.provisioner.simulation import sim_store
from apps.vmware_sim import company_gate, company_segment, docker_engine, fabric
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import netapp_engine

from .test_sim_store import LOCMEM, SimStoreTestCase


class ConfigClassTests(SimpleTestCase):
    def test_writing_configuration_needs_a_change_and_reading_it_does_not(self):
        for line in ("echo 'x = 1' >> /etc/sysctl.conf", "sed -i 's/a/b/' /etc/nginx/nginx.conf",
                     "sysctl -w vm.swappiness=10", "cp /tmp/new.conf /etc/nginx/nginx.conf"):
            self.assertIn("config", policy.classify_command(line), line)
        for line in ("cat /etc/nginx/nginx.conf", "echo x > /tmp/scratch", "grep root /etc/passwd", "sysctl -a"):
            self.assertNotIn("config", policy.classify_command(line), line)
        self.assertIn("config", policy.classify_command("tee app.conf", cwd="/etc/app"))

    def test_a_script_that_changes_the_system_is_held_and_one_that_only_reads_is_not(self):
        scripts = {"/root/fix.sh": "#!/bin/bash\nuseradd deploy\n", "/root/look.sh": "#!/bin/bash\ncat /etc/hosts\n"}
        self.assertTrue(policy.classify_command("bash fix.sh", read=scripts.get))
        self.assertTrue(policy.classify_command("./fix.sh", read=scripts.get))
        self.assertEqual(policy.classify_command("bash look.sh", read=scripts.get), [])

    def test_consoles_that_write_files_are_held_too(self):
        self.assertEqual(policy.classify_action("linux", "write_file", {"path": "/etc/hosts"}), ["config"])
        self.assertEqual(policy.classify_action("linux", "write_file", {"path": "/tmp/a"}), [])


@override_settings(CACHES=LOCMEM, ITSM_CHANGE_CONTROL=True)
class CompanyChangeTests(SimStoreTestCase):
    def implement(self, ci):
        raised = change.submit_company(self.user, {"cis": [ci], "actions": ["reboot"]})
        change.advance(raised, "start", user=self.user)

    def test_a_drill_needs_a_change_that_names_the_item(self):
        with self.assertRaisesMessage(ValueError, "company change"):
            operations.drill(self.user, "esxi-02", "down")
        self.implement("esxi-02")
        operations.drill(self.user, "esxi-02", "down")
        operations.drill(self.user, "esxi-02", "up")  # putting it back is never held
        self.assertEqual(len(change.company_changes(self.user)), 1)

    def test_a_change_names_something_in_the_cmdb(self):
        with self.assertRaisesMessage(ValueError, "CMDB"):
            change.submit_company(self.user, {"cis": ["nothing"]})

    def test_two_changes_to_one_item_at_one_time_collide(self):
        change.submit_company(self.user, {"cis": ["esxi-02"], "actions": ["reboot"]})
        second = change.submit_company(self.user, {"cis": ["esxi-02"], "actions": ["reboot"]})
        self.assertIn("Collides with", " ".join(n.body for n in second.notes.all()))

    def test_repeated_incidents_suggest_a_problem(self):
        self.implement("esxi-02")
        for _ in range(2):
            operations.drill(self.user, "esxi-02", "down")
            operations.drill(self.user, "esxi-02", "up")
        suggested = service_mgmt.overview(self.user)["problem_suggestions"]
        self.assertIn("esxi-02", {s["ci"] for s in suggested})

    def test_a_scored_lab_opens_an_incident_when_it_starts(self):
        session = self._session()
        self.assertTrue(ItsmTicket.objects.filter(session=session, ticket_type="incident").exists())


@override_settings(CACHES=LOCMEM, ITSM_CHANGE_CONTROL=False)
class JoinedConsoleTests(SimStoreTestCase):
    def setUp(self):
        super().setUp()
        # A scored lab sees nothing of the company around it; an active scenario cannot be a practice one.
        self.scenario.is_active, self.scenario.is_practice = False, True
        self.scenario.save(update_fields=["is_active", "is_practice"])

    def test_a_datastore_finds_its_array_by_identity_outside_the_netapp_series(self):
        sid = str(self._session().id)
        self.assertFalse(fabric.linked("sim-store-lab", sid))
        vmw.get_state(sid)
        netapp_engine.get_state(sid)
        self.assertTrue(fabric.linked("sim-store-lab", sid))
        self.assertIn(fabric.ARRAY_ID, {ds.get("array") for ds in vmw.get_state(sid)["inventory"]["datastores"]})

    def test_the_standalone_consoles_run_on_company_machines(self):
        for app in ("aiml", "datascience", "netlab", "vyos", "gpu"):
            self.assertIn(app, company_gate.HOSTED)
        sid = str(self._session().id)
        self.assertIn("web-prod-01", {m["name"] for m in company_segment.machines(sid)})
        self.assertTrue(company_segment.wire(sid, 1, 0.0, lambda *a, **k: {}))

    def test_a_reboot_stops_containers_that_have_no_restart_policy(self):
        sid = str(self._session().id)
        docker_engine.get_state(sid)
        entry = docker_engine._load_session(sid)  # noqa: SLF001
        first, second = entry["state"]["containers"][:2]
        first.update(state="running", restartPolicy="always")
        second.update(state="running", restartPolicy="no")
        docker_engine._save_session(sid, entry)  # noqa: SLF001
        docker_engine.host_rebooted(sid)
        after = sim_store.load(sid, "docker")["state"]["containers"]
        self.assertEqual([after[0]["state"], after[1]["state"]], ["running", "exited"])
