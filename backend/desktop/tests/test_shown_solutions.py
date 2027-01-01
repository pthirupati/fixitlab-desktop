"""LB-05/07/18: the solution a learner is shown can be typed as it stands and solves the lab; titles are not repeated.

Every registry lab is also solved with its shown commands by ``tools/verify_labs.py --all`` (the "All labs" workflow).
"""
from __future__ import annotations

import collections
import re
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import yaml
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from apps.itsm import lab_steps
from apps.labs import common_mistakes, expected_output, shown_solution
from apps.labs.provisioner.simulation import linux_labs
from apps.question_bank.models import Scenario

SCENARIOS = Path(__file__).resolve().parents[3] / "scenarios"


class ShownCommandsTests(SimpleTestCase):
    def test_every_registry_lab_shows_exactly_its_reference_commands(self):
        self.assertTrue(linux_labs.LABS)
        for slug, lab in linux_labs.LABS.items():
            with self.subTest(slug=slug):
                fake = SimpleNamespace(slug=slug, solution_explanation=lab.solution)
                lines, _note = shown_solution.fix_lines(fake)
                self.assertTrue(lines)
                text = shown_solution.render(fake, lab.solution)
                step = [lab_steps.command(slug)] if lab_steps.command(slug) else []  # the change comes first
                self.assertEqual("\n".join(shown_solution.commands(text)), "\n".join([*step, *lines]))
                self.assertNotRegex(text.split(shown_solution.HEADER)[0], r"Commands:")
                self.assertEqual(shown_solution.render(fake, text), text)

    def test_every_written_solution_with_inline_commands_is_a_registry_lab_or_is_set_out(self):
        for path in SCENARIOS.glob("*/*/scenario.yaml"):
            if path.parts[-3] not in ("linux", "rhel-linux"):
                continue
            if "Commands: " in path.read_text(encoding="utf-8"):
                self.assertIn(path.parts[-2], linux_labs.LABS)

    def test_two_ticket_labs_get_one_block_per_ticket(self):
        fake = SimpleNamespace(slug="not-a-registry-lab")
        text = shown_solution.render(fake, "Ticket A: look. Commands, in order: a ; echo 'x ; y'\n\nTicket B: Commands, in order: c")
        self.assertEqual(shown_solution.commands(text), ["a", "echo 'x ; y'", "c"])

    def test_heredocs_and_open_quotes_stay_together(self):
        block = "cat > /tmp/s <<'EOF'\necho \"a\n\nb\"\nEOF\nprintf 'x\ny' > /tmp/t\necho \"it's fine\" # don't split"
        self.assertEqual(len(shown_solution.split_commands(block)), 3)


class TitleTests(SimpleTestCase):
    def test_titles_are_not_repeated_within_a_technology(self):
        seen = collections.defaultdict(list)
        for path in SCENARIOS.glob("*/*/scenario.yaml"):
            found = re.search(r"^title:.*(?:\n[ \t]+.*)*", path.read_text(encoding="utf-8"), re.M)
            self.assertTrue(found, str(path))
            title = str(yaml.safe_load(found[0])["title"]).strip().lower()
            seen[path.parts[-3], title].append(path.parts[-2])
        self.assertEqual({k: v for k, v in seen.items() if len(v) > 1}, {})


@override_settings(SCENARIOS_DIR=str(SCENARIOS))
class ShownSolutionSolvesTheLabTests(TestCase):
    SLUGS = ("lx-unit-bad-execstart", "ssh-allowusers-block", "rhel-chrony-conf-no-servers", "lx-log-top-offender")

    def test_typing_the_shown_commands_passes_the_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            for slug in self.SLUGS:
                source = next(SCENARIOS.glob(f"*/{slug}"))
                shutil.copytree(source, Path(tmp) / source.parent.name / slug)
            call_command("seed_scenarios", dir=tmp, verbosity=0)
        for slug in self.SLUGS:
            with self.subTest(slug=slug):
                scenario = Scenario.objects.select_related("technology").get(slug=slug)
                expected_output._section.cache_clear()
                shown = common_mistakes.with_common_mistakes(scenario)
                self.assertIn(common_mistakes.HEADING, shown)
                # The host here is the bare shell; `chg` belongs to the terminal in front of it (test_change_policy).
                lines = [c for c in shown_solution.commands(shown) if not c.startswith("chg ")]
                self.assertTrue(lines)
                host = expected_output._Host(scenario)
                try:
                    self.assertFalse(host.check()[0])
                    if any("<IP>" in c for c in lines):
                        out = host.run(lines.pop(0))
                        count, ip = re.search(r"^\s*(\d+)\s+(\d+\.\d+\.\d+\.\d+)\s*$", out, re.M).groups()
                        lines = [c.replace("<IP>", ip).replace("<COUNT>", count) for c in lines]
                    for line in lines:
                        host.run(line)
                    passed, verdict = host.check()
                    self.assertTrue(passed, verdict)
                finally:
                    host.close()
