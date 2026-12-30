"""Choosing which newer release to install: what is offered, what is refused, and how automatic updates behave."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import serialization
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from desktop import config_store, jobs, self_update, updater
from .helpers import TEST_KEY, TEST_PUB_B64, Server, sign

REPO = Path(__file__).resolve().parents[3]
PLATFORMS = {"mac-arm64", "mac-x64", "win-x64", "linux-x64"}


def _tool(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "tools" / "release" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Base(TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="fxl-choice-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        overrides = override_settings(ROOT_URLCONF="config.urls_desktop", DATA_DIR=self.dir,
                                      FIXITLAB_APP_VERSION="1.0.0")
        overrides.enable()
        self.addCleanup(overrides.disable)
        for patch in (mock.patch.object(updater, "TRUSTED_PUBLIC_KEYS_B64", [TEST_PUB_B64]),
                      mock.patch.dict(os.environ, {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": "1"})):
            patch.start()
            self.addCleanup(patch.stop)
        jobs.reset()
        self.addCleanup(jobs.reset)
        self.files = {v: f"installer {v}".encode() * 100 for v in ("1.0.0", "1.1.0", "1.2.0", "1.3.0")}
        self.server = Server({f"/FixItLab-{v}-test.dmg": (200, data) for v, data in self.files.items()})
        self.addCleanup(self.server.close)
        prefix = mock.patch.object(updater, "ALLOWED_DOWNLOAD_PREFIXES", (self.server.url,))
        prefix.start()
        self.addCleanup(prefix.stop)

    def entry(self, version, **over):
        key = updater.platform_key()
        return {"version": version, "notes": f"notes {version}",
                "downloads": {key: f"{self.server.url}/FixItLab-{version}-test.dmg"},
                "sha256": {key: hashlib.sha256(self.files.get(version, b"")).hexdigest()}, **over}

    def manifest(self, latest="1.3.0", older=("1.0.0", "1.1.0", "1.2.0"), **over):
        return sign({"schema": 1, "app": self.entry(latest), "versions": [self.entry(v) for v in older],
                     "packs": [], **over})

    def offered(self, manifest, current="1.0.0"):
        return [r["version"] for r in updater.evaluate(manifest, current, {})["app"]["releases"]]

    def download(self, version="", manifest=None):
        job = jobs.Job(id="d", kind="app-download")
        with mock.patch.object(updater, "fetch_manifest", return_value=manifest or self.manifest()):
            updater.download_app(job, version)
        return job


class OfferTests(Base):
    def test_every_newer_release_latest_first_and_no_downgrade(self):
        m = self.manifest()
        self.assertEqual(self.offered(m), ["1.3.0", "1.2.0", "1.1.0"])
        self.assertEqual(self.offered(m, "1.2.0"), ["1.3.0"])
        self.assertEqual(self.offered(m, "1.3.0"), [])
        app = updater.evaluate(m, "1.0.0", {})["app"]
        self.assertEqual([r["latest"] for r in app["releases"]], [True, False, False])
        self.assertEqual(app["releases"][1]["notes"], "notes 1.2.0")
        self.assertEqual(app["latest"], "1.3.0")

    def test_a_list_without_versions_still_offers_the_latest(self):
        self.assertEqual(self.offered(sign({"schema": 1, "app": self.entry("1.3.0")})), ["1.3.0"])
        self.assertEqual(self.offered(self.manifest(versions="junk")), ["1.3.0"])

    def test_entries_that_cannot_be_installed_are_left_out(self):
        key = updater.platform_key()
        bad = [self.entry("1.1.0", downloads={key: "https://evil.example/FixItLab-1.1.0.dmg"}),
               self.entry("1.2.0", sha256={}),
               self.entry("1.2.1", downloads={key: f"{self.server.url}/FixItLab-0.9.0-test.dmg"}),
               self.entry("1.4.0"),  # above the latest: withdrawn
               "junk", {"version": "../x"}]
        self.assertEqual(self.offered(self.manifest(versions=bad)), ["1.3.0"])

    def test_nothing_below_a_required_version_is_offered(self):
        self.assertEqual(self.offered(self.manifest(min_app_version="1.2.0")), ["1.3.0", "1.2.0"])

    def test_the_signature_covers_the_versions_list(self):
        m = self.manifest()
        m["versions"][0]["sha256"][updater.platform_key()] = "1" * 64
        self.assertFalse(updater.verify_manifest(m))

    def test_an_offline_answer_is_recomputed_for_the_version_now_running(self):
        m = self.manifest()
        updater._write_state({"checked_at": 1, "manifest": m, "result": updater.evaluate(m, "1.0.0", {})})
        with override_settings(FIXITLAB_APP_VERSION="1.2.0"), \
                mock.patch.object(updater, "fetch_manifest", side_effect=updater.UpdateError("offline: test")):
            app = updater.check(force=True)["app"]
        self.assertEqual((app["current"], [r["version"] for r in app["releases"]]), ("1.2.0", ["1.3.0"]))


class DownloadTests(Base):
    def test_a_chosen_version_is_downloaded_verified_and_remembered(self):
        self.assertEqual(self.download("1.1.0").state, "done")
        self.assertEqual(updater.downloaded_version(), "1.1.0")
        self.assertEqual(updater.pinned_download(), "1.1.0")
        updater._write_state({"manifest": self.manifest()})
        path, version = self_update.verified_download()
        self.assertEqual((path.name, version), ("FixItLab-1.1.0-test.dmg", "1.1.0"))

    def test_naming_the_latest_is_not_a_choice_against_it(self):
        self.download("1.3.0")
        self.assertEqual((updater.downloaded_version(), updater.pinned_download()), ("1.3.0", ""))

    def test_downgrades_and_unlisted_versions_are_refused(self):
        with override_settings(FIXITLAB_APP_VERSION="1.2.0"):
            for version in ("1.1.0", "1.2.0"):
                with self.assertRaisesRegex(updater.UpdateError, "newer version"):
                    self.download(version)
        with self.assertRaisesRegex(updater.UpdateError, "not offered"):
            self.download("1.2.9")
        self.assertEqual(updater.downloaded_version(), "")

    def test_a_chosen_version_must_match_its_signed_checksum(self):
        wrong = self.entry("1.1.0", sha256={updater.platform_key(): "0" * 64})
        with self.assertRaisesRegex(updater.UpdateError, "checksum"):
            self.download("1.1.0", self.manifest(versions=[wrong]))

    def test_a_cached_list_older_than_the_download_is_fetched_again(self):
        self.download("1.3.0")
        updater._write_state({"manifest": self.manifest(latest="1.2.0", older=())})
        with mock.patch.object(updater, "fetch_manifest", return_value=self.manifest()):
            self.assertEqual(self_update.verified_download()[1], "1.3.0")

    def test_a_download_older_than_the_running_version_is_never_opened(self):
        self.download("1.1.0")
        with override_settings(FIXITLAB_APP_VERSION="1.2.0"), mock.patch.dict(os.environ, {"FIXITLAB_NO_OPEN": "1"}):
            with self.assertRaisesRegex(updater.UpdateError, "out of date"):
                updater.open_installer()

    def test_the_api_refuses_a_downgrade_and_a_second_version_at_once(self):
        client = APIClient(HTTP_HOST="127.0.0.1")
        url = "/api/desktop/updates/download-app/"
        with override_settings(FIXITLAB_APP_VERSION="1.2.0"):
            self.assertEqual(client.post(url, {"version": "1.1.0"}, format="json").status_code, 400)
        running = jobs.Job(id="r", kind="app-download", tag="")
        with mock.patch.object(jobs, "start", return_value=running):
            self.assertEqual(client.post(url, {"version": "1.1.0"}, format="json").status_code, 409)


class AutomaticUpdateTests(Base):
    def setUp(self):
        super().setUp()
        config_store.save({"auto_update": True})
        self.addCleanup(config_store.save, {"auto_update": False})

    def fetched(self):
        res = updater.evaluate(self.manifest(), "1.0.0", {})
        with mock.patch.object(jobs, "start") as start:
            self_update.auto_fetch(res)
        return start.called

    def at_start(self):
        latest = {"app": updater.evaluate(self.manifest(), "1.0.0", {})["app"]}
        with mock.patch.object(updater, "check", return_value=latest), \
                mock.patch.object(self_update, "install_target", return_value=("linux", self.dir)), \
                mock.patch.object(self_update, "apply_update") as apply, mock.patch.object(jobs, "start") as start:
            self_update.auto_update_on_start()
        return apply.called, start.called

    def test_a_chosen_version_is_neither_replaced_nor_installed_by_itself(self):
        self.download("1.1.0")
        self.assertFalse(self.fetched())
        self.assertEqual(self.at_start(), (False, False))

    def test_an_outdated_automatic_download_gives_way_to_the_latest(self):
        self.download(manifest=self.manifest(latest="1.2.0", older=()))
        self.assertTrue(self.fetched())
        self.assertEqual(self.at_start(), (False, True))

    def test_the_downloaded_latest_is_installed(self):
        self.download()
        self.assertFalse(self.fetched())
        self.assertEqual(self.at_start(), (True, False))

    def test_a_chosen_version_that_failed_to_start_does_not_block_the_latest(self):
        self.download("1.1.0")
        (self.dir / "update_failed").write_text("1.1.0")
        self.assertTrue(self.fetched())
        self.assertEqual(self.at_start(), (False, True))


class ReleaseListTests(TestCase):
    """The published list must keep up with the releases."""

    def source(self):
        return json.loads((REPO / "site" / "manifest.src.json").read_text())

    def test_every_release_since_1_1_0_is_listed(self):
        source = self.source()
        latest = updater.parse_version(source["app"]["version"])
        released = [v for v in re.findall(r"^## \[(\d+\.\d+\.\d+)\]", (REPO / "CHANGELOG.md").read_text(), re.M)
                    if updater.parse_version("1.1.0") <= updater.parse_version(v) <= latest]
        listed = {r["version"] for r in [source["app"], *source["versions"]]}
        self.assertEqual(set(released) - listed, set(), "add it with tools/release/add_release.py")

    def test_earlier_releases_carry_every_installer_and_its_checksum(self):
        _tool("sign_manifest").check_releases(self.source())
        for release in self.source()["versions"]:
            self.assertEqual(set(release["downloads"]), PLATFORMS, release["version"])
            self.assertEqual(set(release["sha256"]), PLATFORMS, release["version"])
            for platform, digest in release["sha256"].items():
                self.assertRegex(digest, r"^[0-9a-f]{64}$")
                self.assertTrue(updater._allowed_url(release["downloads"][platform]))

    def test_adding_a_release_keeps_the_one_it_replaces(self):
        tool = _tool("add_release")
        source = self.source()
        old = source["app"]
        signed = {"app": {**old, "sha256": {p: "a" * 64 for p in PLATFORMS}}}
        result = tool.add_release(source, signed, "99.0.0", "Next")
        self.assertEqual(result["app"]["version"], "99.0.0")
        self.assertEqual(result["versions"][0]["version"], old["version"])
        self.assertEqual(result["versions"][0]["sha256"]["win-x64"], "a" * 64)
        self.assertEqual(len(result["versions"]), len(source["versions"]) + 1)
        _tool("sign_manifest").check_releases(result)
        with self.assertRaises(SystemExit):
            tool.add_release(source, signed, "1.0.0", "Back")

    def test_the_signing_tool_signs_the_list_and_refuses_bad_entries(self):
        tool = _tool("sign_manifest")
        work = Path(tempfile.mkdtemp(prefix="fxl-sign-"))
        self.addCleanup(shutil.rmtree, work, True)
        key = work / "key.pem"  # a throwaway key made for this test
        key.write_bytes(TEST_KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
        source = self.source()
        sums = work / "SHA256SUMS.txt"
        sums.write_text("".join(f"{'b' * 64}  {u.rsplit('/', 1)[-1]}\n" for u in source["app"]["downloads"].values()))
        src, out = work / "src.json", work / "out.json"

        def run(manifest):
            src.write_text(json.dumps(manifest))
            with mock.patch.dict(os.environ, {"FIXITLAB_KEY_FILE": str(key)}), \
                    mock.patch.object(tool, "_asset_sha256", return_value="b" * 64):
                return tool.main([str(src), str(out), "--sums", str(sums), "--allow-untrusted-key"])

        self.assertEqual(run(source), 0)
        signed = json.loads(out.read_text())
        self.assertTrue(updater.verify_manifest(signed, [TEST_PUB_B64]))
        self.assertEqual(signed["versions"], source["versions"])
        self.assertEqual(signed["app"]["sha256"]["mac-x64"], "b" * 64)
        self.assertGreater(signed["expires"], signed["sequence"])
        with mock.patch.object(tool, "_asset_sha256", return_value="c" * 64), self.assertRaisesRegex(SystemExit, "was built"):
            tool.add_checksums({"app": {k: v for k, v in source["app"].items() if k != "sha256"}}, sums)  # an asset replaced on the release
        first = source["versions"][0]
        for bad in ({**first, "downloads": {"win-x64": "https://evil.example/FixItLab-1.3.0.exe"}},
                    {**first, "version": "99.0.0"}, {**first, "version": source["app"]["version"]}):
            with self.assertRaises(SystemExit):
                run({**source, "versions": [bad]})
