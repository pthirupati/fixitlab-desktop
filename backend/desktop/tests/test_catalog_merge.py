"""An app update merges the shipped catalog at once: new content appears, learner data stays."""
import gzip
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from django.db import connection
from django.test import TransactionTestCase

from apps.hints.models import Hint
from apps.question_bank.models import Bookmark, Scenario, Technology
from desktop import catalog_merge, seed
from desktop.jobs import Job
from desktop.local_user import ensure_local_user


@unittest.skipUnless(connection.vendor == "sqlite", "the desktop database is SQLite")
class CatalogMergeTests(TransactionTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _lab(self, tech, slug, title, **extra):
        return Scenario.objects.create(slug=slug, title=title, technology=tech, description="d", **extra)

    def _snapshot(self) -> Path:
        """The database as it is now, packed the way the installer ships the catalog."""
        import sqlite3

        plain = Path(self.tmp.name) / "new.sqlite3"
        out = sqlite3.connect(plain)
        connection.ensure_connection()
        connection.connection.backup(out)
        out.close()
        packed = Path(self.tmp.name) / "catalog.sqlite3.gz"
        packed.write_bytes(gzip.compress(plain.read_bytes()))
        return packed

    def _releases(self):
        """Build the new release, then turn the live database into the previous one with progress on it."""
        linux = Technology.objects.create(slug="linux", name="Linux")
        fixed = self._lab(linux, "fixed", "New title", attempts_count=0)
        Hint.objects.create(scenario=fixed, order=1, content="better hint", penalty=10)
        cloud = Technology.objects.create(slug="cloud", name="Cloud")
        added = self._lab(cloud, "added", "Added lab")
        shipped = self._snapshot()

        added.delete()
        cloud.delete()
        fixed.title, fixed.attempts_count = "Old title", 7
        fixed.save()
        Hint.objects.filter(scenario=fixed).update(content="old hint")
        Hint.objects.create(scenario=fixed, order=2, content="dropped in the new release", penalty=10)
        mine = self._lab(linux, "from-a-pack", "Installed from a content pack")
        Bookmark.objects.create(user=ensure_local_user(), scenario=fixed)
        return shipped, fixed, mine

    def test_new_content_arrives_and_learner_data_and_ids_survive(self):
        shipped, fixed, mine = self._releases()
        catalog_merge.merge(shipped)
        lab = Scenario.objects.get(slug="fixed")
        self.assertEqual((lab.id, lab.title, lab.attempts_count), (fixed.id, "New title", 7))
        self.assertEqual(list(Hint.objects.filter(scenario=lab).values_list("order", "content")), [(1, "better hint")])
        self.assertEqual(Scenario.objects.get(slug="added").technology.slug, "cloud")
        self.assertTrue(Scenario.objects.filter(pk=mine.pk).exists())
        self.assertEqual(Bookmark.objects.get().scenario_id, fixed.id)
        catalog_merge.merge(shipped)  # running it again changes nothing
        self.assertEqual(Scenario.objects.count(), 3)
        self.assertEqual(Technology.objects.count(), 2)

    def test_a_failed_merge_changes_nothing(self):
        shipped, *_ = self._releases()

        def interrupted(done, total):
            if done == 3:
                raise OSError("disk full")

        with self.assertRaises(OSError):
            catalog_merge.merge(shipped, progress=interrupted)
        self.assertEqual(Scenario.objects.get(slug="fixed").title, "Old title")
        self.assertFalse(Scenario.objects.filter(slug="added").exists())

    def test_the_refresh_uses_the_merge_and_falls_back_to_the_seeders(self):
        for failure, seeded in ((None, 0), (OSError("disk full"), len(seed.SEED_STEPS))):
            with mock.patch.object(seed, "bundled_catalog", return_value=Path("catalog.sqlite3.gz")), \
                    mock.patch.object(seed, "bundled_catalog_version", return_value="v2"), \
                    mock.patch.object(seed.catalog_merge, "merge", side_effect=failure) as merge, \
                    mock.patch.object(seed, "_run_seeder") as seeder, \
                    mock.patch.object(seed.config_store, "load", return_value={"packs": {}}), \
                    mock.patch.object(seed.config_store, "save") as save:
                seed.refresh_catalog(Job(id="j", kind="catalog-refresh"), scenarios_dir="unused")
            self.assertEqual((merge.call_count, seeder.call_count), (1, seeded))
            save.assert_called_once_with({"catalog_version": "v2"})
