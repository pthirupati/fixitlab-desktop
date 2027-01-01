"""The product and topic labs are part of the company: configuration items, an alert and an incident, and change control."""

from collections import Counter

from django.test import TestCase, override_settings

from apps.itsm import chg, company, inventory, lab_steps, product_labs
from apps.itsm import constants as C
from apps.itsm.models import ItsmTicket
from apps.labs.provisioner.simulation import editor_mode, linux_labs, linux_world
from apps.labs.provisioner.simulation.rhel_os import RHELOSState
from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.labs.tracks import devkit
from apps.labs.tracks import product_company as pc

from .test_sim_store import LOCMEM, SimStoreTestCase


def shell_for(slug: str, session_id: str = "") -> RHELShell:
    state = RHELOSState(hostname="build-host-01", scenario_slug=slug)
    assert linux_labs.apply_lab(slug, state)
    state.session_id = session_id
    shell = RHELShell(state=state, scenario_slug=slug, hostname=state.hostname)
    linux_world.install(shell)  # as the lab provisioner does, so the product's commands answer
    return shell


def solution_classes(slug: str) -> set[str]:
    """The classes the terminal door (or the Windows console's) asks a change for while the lab's solution is typed."""
    from apps.itsm import policy

    decl = pc.declarations()[slug]
    if decl["tech"] == "windows":
        return {a for line in decl["fix"] for a in [*policy.classify_command(line), *product_labs.cmdlet_classes(line)]
                if a in policy.NORMAL}
    if not decl["verbs"] and slug not in devkit.SLUGS:
        return set()
    shell = shell_for(slug)
    found = set()
    for line in decl["fix"]:
        found |= set(policy.classify_command(line, shell.state.cwd, shell.state.read_file))
        found |= set(product_labs.terminal_classes(shell.state, line))
        if slug in devkit.SLUGS:
            shell.run(line)  # a later line may depend on the directory an earlier one changed to
    return {a for a in found if a in policy.NORMAL}


class ProductInventoryTests(TestCase):
    def test_every_product_lab_has_one_configuration_item_for_its_fault(self):
        items = inventory.records()
        subjects = Counter(slug for i in items for slug in i.get("lab_subject_of", []))
        self.assertEqual(set(subjects), set(pc.declarations()))
        self.assertEqual([s for s, n in subjects.items() if n != 1], [])
        core = {ci["id"] for ci in company.CATALOGUE}
        self.assertEqual([i["id"] for i in items if i.get("lab_subject_of") and i["id"] in core], [])

    def test_named_company_hosts_are_reused_not_repeated(self):
        items = inventory.records()
        named = Counter(i["name"].split(".")[0].split(" (")[0] for i in items if i["network"] == "company")
        self.assertEqual([n for n, c in named.items() if c > 1], [])
        subject = inventory.lab_subject("vm-fault-tolerance-enable")
        self.assertIn("db-prod-01", subject["depends_on"])
        self.assertEqual(inventory.conflicts(), [])

    def test_a_topic_lab_names_the_company_hosts_it_is_about(self):
        for slug, host in (("java-virtual-thread-pinning", "api-prod-01"), ("docker-overlay2-writable-layer", "app-prod-01"),
                           ("pg-upgrade-check-plan", "db-prod-01")):
            self.assertIn(host, inventory.lab_subject(slug)["depends_on"], slug)

    def test_no_sandbox_topic_lab_declares_a_change(self):
        from apps.itsm import change

        wrong = [s for s, tech in devkit.SLUGS.items() if devkit.INFO[s]["change"] and tech in change.SANDBOX_TECHNOLOGIES]
        self.assertEqual(wrong, [])

    def test_the_change_table_matches_what_each_solution_types(self):
        from apps.itsm import policy

        wrong = {}
        for slug in sorted(pc.declarations()):
            need = solution_classes(slug)
            listed = set(lab_steps.actions_for(slug)) & set(policy.NORMAL)
            if need != listed:
                wrong[slug] = sorted(need)
        self.assertEqual(wrong, {})


@override_settings(CACHES=LOCMEM, ITSM_CHANGE_CONTROL=True)
class ProductIncidentTests(SimStoreTestCase):
    SLUG = "vm-fault-tolerance-enable"

    def _start(self):
        from apps.labs.models import LabSession
        from apps.question_bank.models import Scenario, Technology

        tech, _ = Technology.objects.get_or_create(slug="vmware", defaults={"name": "VMware"})
        scenario = Scenario.objects.create(slug=self.SLUG, title="Fault Tolerance", technology=tech, is_active=True,
                                           description="db-prod-01 must fail over with no reboot.")
        return LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING", provider="simulation")

    def test_the_fault_is_alerted_held_by_change_control_and_cleared_by_the_fix(self):
        session = self._start()
        subject = inventory.lab_subject(self.SLUG)
        ticket = ItsmTicket.objects.get(session=session, parent__isnull=True)
        self.assertEqual(ticket.action_params["ci"], subject["id"])
        view = company.snapshot(self.user)
        self.assertEqual([(a["ci"], a["incident"]) for a in view["alerts"] if a["kind"] == "cause"],
                         [(subject["id"], ticket.number)])
        # one incident per cause: correlation does not open a second one
        self.assertEqual(ItsmTicket.objects.filter(user=self.user).count(), 1)

        shell = shell_for(self.SLUG, str(session.id))
        fix = pc.declarations()[self.SLUG]["fix"]
        refused = chg.terminal_door(session, fix[0], "", shell)
        self.assertIn("without an approved change", refused)
        actions = ",".join(sorted(solution_classes(self.SLUG)))
        chg.terminal_door(session, f"chg raise --wait actions={actions}", "", shell)
        for line in fix:
            self.assertIsNone(chg.terminal_door(session, line, "", shell), line)
            shell.run(line)
        self.assertEqual([a for a in company.snapshot(self.user)["alerts"] if a["ci"] == subject["id"]], [])
        number = ItsmTicket.objects.get(session=session, ticket_type=C.TYPE_CHANGE).number
        chg.terminal_door(session, f"chg close {number} 'the VM shows Protected'", "", shell)
        ticket.refresh_from_db()
        self.assertEqual(ticket.state, C.STATE_RESOLVED)


@override_settings(CACHES=LOCMEM, ITSM_CHANGE_CONTROL=True)
class TopicIncidentTests(SimStoreTestCase):
    SLUG = "sec-vault-policy-least-privilege"

    def _start(self):
        from apps.labs.models import LabSession
        from apps.question_bank.models import Scenario, Technology

        tech, _ = Technology.objects.get_or_create(slug="security", defaults={"name": "Security"})
        scenario = Scenario.objects.create(slug=self.SLUG, title="Vault policy", technology=tech, is_active=True,
                                           description="The billing token reads every secret.")
        return LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING", provider="simulation")

    def test_the_fault_is_alerted_the_live_file_is_held_and_the_fix_clears_it(self):
        session = self._start()
        subject = inventory.lab_subject(self.SLUG)
        ticket = ItsmTicket.objects.get(session=session, parent__isnull=True)
        self.assertEqual(ticket.action_params["ci"], subject["id"])
        view = company.snapshot(self.user)
        self.assertEqual([(a["ci"], a["incident"]) for a in view["alerts"] if a["kind"] == "cause"],
                         [(subject["id"], ticket.number)])

        shell = shell_for(self.SLUG, str(session.id))
        shell.run("cd /root/work")
        fix = pc.declarations()[self.SLUG]["fix"]
        self.assertIn("without an approved change", chg.terminal_door(session, fix[0], "", shell))
        edit = "sed -i 's/delete//' billing.hcl"
        self.assertIn("without an approved change", chg.terminal_door(session, edit, "", shell))
        self.assertIn("without an approved change",
                      editor_mode.write_as(shell, "root", "/root/work/billing.hcl", "path {}\n", False))
        # reading is free, and so is a note of the learner's own
        self.assertIsNone(chg.terminal_door(session, "cat billing.hcl > /root/notes.txt", "", shell))

        chg.terminal_door(session, "chg raise --wait actions=access", "", shell)
        for line in fix:
            self.assertIsNone(chg.terminal_door(session, line, "", shell), line)
            shell.run(line)
        self.assertEqual([a for a in company.snapshot(self.user)["alerts"] if a["ci"] == subject["id"]], [])
        number = ItsmTicket.objects.get(session=session, ticket_type=C.TYPE_CHANGE).number
        chg.terminal_door(session, f"chg close {number} 'billing is read only'", "", shell)
        ticket.refresh_from_db()
        self.assertEqual(ticket.state, C.STATE_RESOLVED)
