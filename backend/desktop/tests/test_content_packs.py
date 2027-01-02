"""A content pack is applied whole, can be undone, is dropped by a newer app, and never costs progress.

Manifests are signed with the throwaway key in helpers.py.
"""
from __future__ import annotations

import gzip
import hashlib
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings

from apps.labs.scenario_files import pack_lab
from apps.question_bank.models import Scenario, Technology
from desktop import config_store, content_packs, jobs, seed, updater

from .helpers import TEST_PUB_B64, Server, sign
from .test_updates_ollama import INSECURE, make_zip, tool

_TMP = Path(tempfile.mkdtemp(prefix="fxl-content-packs-"))


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def lab(slug: str, title: str) -> bytes:
    return f"slug: {slug}\ntitle: {title}\ndescription: d\nhints:\n- order: 1\n  content: look\n".encode()


@override_settings(DATA_DIR=_TMP / "data", SCENARIO_PACKS_DIR=_TMP / "data" / "packs",
                   SCENARIOS_DIR=str(_TMP / "bundled"), FIXITLAB_APP_VERSION="1.5.0")
class ContentPackTests(TestCase):
    def setUp(self):
        jobs.reset()
        shutil.rmtree(_TMP, ignore_errors=True)
        (_TMP / "data").mkdir(parents=True)
        (_TMP / "bundled" / "linux" / "disk-full").mkdir(parents=True)
        (_TMP / "bundled" / "linux" / "disk-full" / "scenario.yaml").write_bytes(lab("disk-full", "Disk full"))
        for patch in (mock.patch.object(updater, "TRUSTED_PUBLIC_KEYS_B64", [TEST_PUB_B64]),
                      mock.patch.dict("os.environ", INSECURE),
                      mock.patch.object(seed, "bundled_catalog", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)
        from django.core.management import call_command

        call_command("seed_scenarios", dir=str(_TMP / "bundled"), verbosity=0)

    def install(self, files: dict[str, bytes], version="1.5.0.1", for_app="1.5.0"):
        data = make_zip(files)
        entry = {"id": "fixes", "title": "Lab fixes", "version": version, "for_app": for_app,
                 "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        server = Server({"/p.zip": (200, data)})
        self.addCleanup(server.close)
        manifest = sign({"schema": 1, "app": {"version": "1.5.0"}, "packs": [{**entry, "url": server.url + "/p.zip"}]})
        updater.install_pack(jobs.Job(id="t", kind="pack-install"), "fixes", manifest=manifest)
        return manifest

    def attempt(self):
        from apps.labs.models import LabSession

        user = get_user_model().objects.create(username="learner", email="learner@example.invalid")
        return LabSession.objects.create(user=user, scenario=Scenario.objects.get(slug="disk-full"))

    FIX = {"linux/disk-full/scenario.yaml": lab("disk-full", "Disk full on the log volume"),
           "linux/new-lab/scenario.yaml": lab("new-lab", "New lab")}

    def test_install_then_remove_keeps_progress(self):
        session = self.attempt()
        self.install(self.FIX)
        self.assertEqual(Scenario.objects.get(slug="disk-full").title, "Disk full on the log volume")
        self.assertIn("1.5.0.1", str(pack_lab("disk-full")))
        content_packs.remove(jobs.Job(id="r", kind="pack-install"), "fixes")
        self.assertEqual(Scenario.objects.get(slug="disk-full").title, "Disk full")
        self.assertFalse(Scenario.objects.get(slug="new-lab").is_active)
        self.assertEqual(config_store.load()["packs"], {})
        self.assertIsNone(pack_lab("disk-full"))
        session.refresh_from_db()
        self.assertEqual(session.scenario.slug, "disk-full")

    def test_a_damaged_lab_refuses_the_whole_pack(self):
        broken = {**self.FIX, "linux/other/scenario.yaml": b"title: [unclosed\n"}
        with self.assertRaisesRegex(updater.UpdateError, "damaged"):
            self.install(broken)
        self.assertEqual(Scenario.objects.get(slug="disk-full").title, "Disk full")
        self.assertFalse(Scenario.objects.filter(slug="new-lab").exists())
        self.assertEqual(config_store.load()["packs"], {})

    def test_a_failure_while_applying_keeps_the_previous_version(self):
        self.install(self.FIX)
        with mock.patch("django.core.management.call_command", side_effect=RuntimeError("boom")), \
                self.assertRaises(RuntimeError):
            self.install({"linux/disk-full/scenario.yaml": lab("disk-full", "Worse")}, version="1.5.0.2")
        self.assertEqual(config_store.load()["packs"], {"fixes": "1.5.0.1"})
        self.assertEqual(Scenario.objects.get(slug="disk-full").title, "Disk full on the log volume")
        self.assertIn("1.5.0.1", str(pack_lab("disk-full")))

    def test_a_newer_app_drops_the_pack_instead_of_putting_old_labs_back(self):
        manifest = self.install(self.FIX)
        with override_settings(FIXITLAB_APP_VERSION="1.6.0"):
            self.assertFalse(updater.evaluate(manifest, "1.6.0", config_store.load()["packs"])["packs"][0]["compatible"])
            self.assertEqual(content_packs.current_packs(), [])
            self.assertEqual(config_store.load()["packs"], {})
            with self.assertRaisesRegex(updater.UpdateError, "newer content"):
                updater.install_pack(jobs.Job(id="t", kind="pack-install"), "fixes", manifest=manifest)

    def test_builder_keeps_only_the_labs_that_changed(self):
        make_pack = tool("make_pack")
        src = _TMP / "src"
        for name in ("linux/changed", "linux/same", "aws/same"):
            (src / name).mkdir(parents=True)
            (src / name / "scenario.yaml").write_text("title: x\n")
        (src / "linux" / "technology.yaml").write_text("name: Linux\n")
        diff = mock.Mock(stdout="linux/changed/check.sh\nlinux/removed/scenario.yaml\n")
        with mock.patch.object(make_pack.subprocess, "run", return_value=diff):
            only = make_pack.changed_since(src, "v1.5.0")
        out = _TMP / "p.zip"
        make_pack.build(src, out, only)
        import zipfile

        self.assertEqual(sorted(zipfile.ZipFile(out).namelist()),
                         ["linux/changed/scenario.yaml", "linux/technology.yaml"])


@unittest.skipUnless(connection.vendor == "sqlite", "the desktop database is SQLite")
class RemoveWithShippedCatalogueTests(TransactionTestCase):
    """What an installed app does: the built-in content comes back from the shipped database."""

    def test_built_in_labs_come_back_and_pack_only_labs_are_switched_off(self):
        tmp = Path(tempfile.mkdtemp(prefix="fxl-shipped-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        linux = Technology.objects.create(slug="linux", name="Linux")
        built_in = Scenario.objects.create(slug="disk-full", title="Disk full", technology=linux, description="d")
        connection.ensure_connection()
        copy = sqlite3.connect(tmp / "plain.sqlite3")
        connection.connection.backup(copy)
        copy.close()
        shipped = tmp / "catalog.sqlite3.gz"
        shipped.write_bytes(gzip.compress((tmp / "plain.sqlite3").read_bytes()))

        packs = tmp / "packs"
        for slug, title in (("disk-full", "Changed by a pack"), ("new-lab", "New lab")):
            (packs / "fixes" / "1" / "linux" / slug).mkdir(parents=True)
            (packs / "fixes" / "1" / "linux" / slug / "scenario.yaml").write_bytes(lab(slug, title))
        Scenario.objects.filter(pk=built_in.pk).update(title="Changed by a pack", completions_count=3)
        Scenario.objects.create(slug="new-lab", title="New lab", technology=linux, description="d")

        with override_settings(DATA_DIR=tmp, SCENARIO_PACKS_DIR=packs), \
                mock.patch.object(seed, "bundled_catalog", return_value=shipped):
            config_store.save({"packs": {"fixes": "1"}})
            content_packs.remove(jobs.Job(id="r", kind="pack-install"), "fixes")
            self.assertEqual(config_store.load()["packs"], {})
        back = Scenario.objects.get(slug="disk-full")
        self.assertEqual((back.pk, back.title, back.completions_count), (built_in.pk, "Disk full", 3))
        self.assertFalse(Scenario.objects.get(slug="new-lab").is_active)
        self.assertFalse((packs / "fixes").exists())
