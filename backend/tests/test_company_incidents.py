"""Incidents raised from simulator state, and the optional schedule of a change."""

from django.test import override_settings

from apps.itsm import company, company_incidents
from apps.itsm.change import _schedule_problems
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import soc_engine

from .test_sim_store import LOCMEM, SimStoreTestCase


@override_settings(CACHES=LOCMEM)
class CompanyIncidentTests(SimStoreTestCase):
    def test_an_incident_needs_a_real_fault_and_closes_only_when_it_is_gone(self):
        with self.assertRaisesMessage(ValueError, "is up"):
            company_incidents.raise_incident(self.user, "api-prod-01")
        sid = str(self._session().id)
        vmw.get_state(sid)
        vmw.apply_action(sid, "power_off", {"vm_name": "api-prod-01"})

        ticket = company_incidents.raise_incident(self.user, "api-prod-01")
        self.assertEqual(ticket.priority, "2")
        self.assertIn("api-prod-01 is down", ticket.description)
        with self.assertRaisesMessage(ValueError, "already open"):
            company_incidents.raise_incident(self.user, "api-prod-01")
        with self.assertRaisesMessage(ValueError, "still down"):
            company_incidents.resolve_incident(ticket, user=self.user, notes="Powered the machine on again.")

        vmw.apply_action(sid, "power_on", {"vm_name": "api-prod-01"})
        company_incidents.resolve_incident(ticket, user=self.user, notes="Powered the machine on again.")
        self.assertEqual(ticket.state, "resolved")

    def test_a_schedule_is_optional_but_must_be_in_order(self):
        self.assertEqual(_schedule_problems({}), [])
        self.assertEqual(_schedule_problems({"planned_start": "2027-01-02T10:00", "planned_end": "2027-01-02T11:00"}), [])
        self.assertTrue(_schedule_problems({"planned_start": "2027-01-02T10:00"}))
        self.assertTrue(_schedule_problems({"planned_start": "2027-01-02T11:00", "planned_end": "2027-01-02T10:00"}))


@override_settings(CACHES=LOCMEM)
class FindingTests(SimStoreTestCase):
    def test_an_open_security_alert_is_a_finding_on_its_host(self):
        sid = str(self._session().id)
        soc_engine.get_state(sid)
        findings = company.snapshot(self.user)["findings"]
        self.assertIn("web01", {f["host"] for f in findings})
