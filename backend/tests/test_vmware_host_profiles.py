"""Host profile compliance compares the settings of the attached hosts."""
import re
from pathlib import Path

from django.test import SimpleTestCase

from apps.labs import command_practice
from apps.vmware_sim import vmware_profiles as hp
from apps.vmware_sim.vsphere_v2_facades import apply_v2_action, seed_v2


def world():
    host = {"ntp_server": "pool.ntp.org", "ssh_enabled": False, "dns_servers": ["8.8.8.8", "8.8.4.4"], "power_policy": "Balanced"}
    return {**seed_v2(), "hosts": [{**host, "id": "host-01", "name": "esxi-01.fixitlab.local", "ssh_enabled": True},
                                   {**host, "id": "host-02", "name": "esxi-02.fixitlab.local"}]}


def act(state, action, **payload):
    return apply_v2_action(state, action, payload)


class CommandPracticeTests(SimpleTestCase):
    def test_the_list_matches_the_documented_one(self):
        """docs/command-practice-labs.md is what the interface labels; a lab leaves both when it gets an engine."""
        text = (Path(__file__).resolve().parents[2] / "docs" / "command-practice-labs.md").read_text()
        self.assertEqual(set(re.findall(r"`([a-z0-9-]+)`", text)), set(command_practice.slugs()))

    def test_labs_moved_to_an_engine_are_not_labelled(self):
        for slug in ("vm-host-profile-drift", "na-flexclone-test-copy", "tf-test-assertions"):
            self.assertNotIn(slug, command_practice.slugs())


class HostProfileTests(SimpleTestCase):
    def test_drift_is_reported_with_the_setting(self):
        state = world()
        result = act(state, "check_host_profile_compliance", profile_id="hp-std")
        profile = result["profile"]
        self.assertEqual(profile["compliance"], "Non-compliant")
        self.assertEqual([r["status"] for r in profile["results"]], ["Non-compliant", "Compliant"])
        self.assertEqual(profile["results"][0]["differences"], [{"setting": "SSH service", "expected": "stopped", "actual": "running"}])
        self.assertEqual(state["hosts"][0]["host_profile_compliance"], "Non-compliant")

    def test_a_later_change_shows_on_the_next_check(self):
        state = world()
        state["hosts"][0]["ssh_enabled"] = False
        self.assertEqual(act(state, "check_host_profile_compliance", profile_id="hp-std")["profile"]["compliance"], "Compliant")
        state["hosts"][1]["ntp_servers"] = ["time.example.org"]
        profile = act(state, "check_host_profile_compliance", profile_id="hp-std")["profile"]
        self.assertEqual(profile["results"][1]["differences"][0]["setting"], "NTP servers")

    def test_the_services_list_counts_over_the_summary_flag(self):
        host = world()["hosts"][1]
        host["services"] = {"TSM-SSH": {"running": True}}
        self.assertTrue(hp.host_settings(host)["ssh_running"])

    def test_remediation_needs_maintenance_mode_and_then_converges(self):
        state = world()
        act(state, "attach_host_profile", profile_id="hp-std")
        refused = act(state, "remediate_host_profile", host_id="host-01")
        self.assertFalse(refused["ok"])
        self.assertIn("maintenance mode", refused["error"])
        self.assertTrue(state["hosts"][0]["ssh_enabled"])
        state["hosts"][0]["maintenance"] = True
        self.assertTrue(act(state, "remediate_host_profile", host_id="host-01")["ok"])
        self.assertFalse(state["hosts"][0]["ssh_enabled"])
        self.assertEqual(state["host_profiles"][0]["compliance"], "Compliant")

    def test_extracting_from_a_host_captures_its_settings(self):
        state = world()
        act(state, "extract_host_profile", host_id="host-01", profile_name="from-01")
        profile = act(state, "check_host_profile_compliance", name="from-01")["profile"]
        self.assertTrue(profile["settings"]["ssh_running"])
        self.assertEqual(profile["compliance"], "Compliant")

    def test_a_profile_saved_without_settings_is_never_called_compliant_by_default(self):
        state = world()
        state["host_profiles"] = [{"id": "hp-9", "name": "old", "compliance": "Compliant", "hosts": ["esxi-01.fixitlab.local"]}]
        self.assertEqual(act(state, "check_host_profile_compliance", profile_id="hp-9")["profile"]["compliance"], "Unknown")
