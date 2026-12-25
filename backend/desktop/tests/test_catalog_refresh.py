"""After an app update the content refresh reports steady progress and reads YAML with libyaml."""
import tempfile
from pathlib import Path
from unittest import mock

import yaml
from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.question_bank import technology_catalog
from apps.question_bank.management.commands import seed_scenarios
from desktop import seed
from desktop.jobs import Job


class ProgressTests(TestCase):
    def test_step_shares_cover_every_step_and_add_to_100(self):
        self.assertEqual(set(seed.STEP_PERCENT), set(seed.SEED_STEPS))
        self.assertEqual(sum(seed.STEP_PERCENT.values()), 100)

    def test_progress_moves_during_the_long_scenario_step(self):
        job, seen = Job(id="j", kind="catalog-refresh"), []

        def fake(step, **kwargs):
            if "progress" in kwargs:
                for i in (1, 2):
                    kwargs["progress"](i, 2)
                    seen.append(job.percent)

        # The fallback path; no installed packs, whatever settings module runs the suite.
        with mock.patch.object(seed, "_run_seeder", fake), mock.patch.object(seed.config_store, "save"), \
                mock.patch.object(seed.config_store, "load", return_value={"packs": {}}), \
                mock.patch.object(seed, "bundled_catalog", return_value=None):
            seed.refresh_catalog(job, scenarios_dir="unused")
        self.assertEqual(seen, [32.5, 65.0])

    def test_seeder_reports_each_lab(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            for slug in ("one", "two"):
                lab = Path(tmp) / "linux" / slug
                lab.mkdir(parents=True)
                (lab / "scenario.yaml").write_text(f"slug: progress-{slug}\ntitle: {slug}\ndescription: d\n")
            call_command("seed_scenarios", dir=tmp, verbosity=0, stdout=mock.Mock(),
                         progress=lambda done, total: calls.append((done, total)))
        self.assertEqual(calls, [(1, 2), (2, 2)])

    def test_fast_yaml_loader_is_used_where_every_lab_file_is_read(self):
        self.assertTrue(yaml.__with_libyaml__)
        self.assertIs(seed_scenarios._YAML_LOADER, yaml.CSafeLoader)
        self.assertIs(technology_catalog._YAML_LOADER, yaml.CSafeLoader)
