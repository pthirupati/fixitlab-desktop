"""LB-16: the expected output in a terminal lab's solution is what its simulator prints, and shows only with the solution."""
from __future__ import annotations

from pathlib import Path

from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.labs import common_mistakes, expected_output
from apps.labs.models import LabSession
from apps.question_bank.models import Scenario

SCENARIOS = Path(__file__).resolve().parents[2] / "scenarios"


def _seed(*slugs):
    import shutil
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        for slug in slugs:
            source = next(SCENARIOS.glob(f"*/{slug}"))
            shutil.copytree(source, Path(tmp) / source.parent.name / slug)
        call_command("seed_scenarios", dir=tmp, verbosity=0)
    return [Scenario.objects.select_related("technology").get(slug=s) for s in slugs]


@override_settings(SCENARIOS_DIR=str(SCENARIOS))
class ExpectedOutputTests(TestCase):
    def setUp(self):
        expected_output._section.cache_clear()

    def test_only_reading_commands_are_run_for_show(self):
        for line in ("systemctl status reportd", "cat /etc/fstab | grep data", "ip -br addr show", "racadm get BIOS.ProcSettings",
                     "curl -I http://localhost 2>/dev/null", "dcgmi health --fetch; cat /etc/dcgm/health.conf"):
            self.assertTrue(expected_output.is_read_only(line), line)
        for line in ("systemctl restart reportd", "echo 1 > /proc/sys/net/ipv4/ip_forward", "rm -rf /data", "ip link set eth0 up",
                     "cat a && reboot", "find / -delete", "tail -f /var/log/messages", "ldconfig", "sysctl -w a=1",
                     "cat $(rm x)", "ls & reboot"):
            self.assertFalse(expected_output.is_read_only(line), line)

    def test_recorded_output_of_a_lab_without_touching_any_session(self):
        lab, composite = _seed("lx-unit-bad-execstart", "academy-ai-infra-003-operate-dcgm")
        text = expected_output.section(lab)
        before, after = text.split("After the fix:")
        self.assertIn("[Check Solution]\nFAIL:", before)
        self.assertIn("status=203/EXEC", before)
        self.assertIn("Active: active (running)", after)
        self.assertIn("[Check Solution]\nPASS:", after)
        text = expected_output.section(composite)
        self.assertIn("RUN_LEVEL = 1", text.split("After the fix:")[0])
        self.assertIn("RUN_LEVEL = 2", text.split("After the fix:")[1])
        self.assertEqual(LabSession.objects.count(), 0)

    def test_it_follows_the_solution_and_nothing_else(self):
        lab, = _seed("lx-unit-bad-execstart")
        text = common_mistakes.with_common_mistakes(lab)
        # the solution may begin with the change step its fix needs
        self.assertIn(lab.solution_explanation.split("Commands:")[0].rstrip(), text)
        self.assertLess(text.index(expected_output.HEADING), text.index(common_mistakes.HEADING))
        self.assertEqual(common_mistakes.with_common_mistakes(lab, text).count(expected_output.HEADING), 1)

    def test_a_fix_that_does_not_pass_shows_nothing(self):
        lab, = _seed("lx-unit-bad-execstart")
        from unittest import mock

        with mock.patch.object(expected_output, "_fix_lines", return_value=["true"]):
            self.assertEqual(expected_output.section(lab), "")
        expected_output._section.cache_clear()
        with mock.patch.object(expected_output, "record", side_effect=RuntimeError("boom")):
            self.assertEqual(expected_output.section(lab), "")
