"""Regression tests for the local trust boundary, updates, grading limits and secrets on disk."""
import hashlib
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from apps.labs import code_exec
from desktop import config_store, jobs, ollama_server, updater

from .helpers import Server, TEST_PUB_B64, sign

INSECURE = {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": "1"}


@override_settings(ROOT_URLCONF="config.urls_desktop", DATA_DIR=Path(tempfile.gettempdir()), DESKTOP_MODE=True,
                   DEBUG=False, ALLOWED_HOSTS=["127.0.0.1", "localhost"])
class TrustBoundaryTests(SimpleTestCase):
    def test_rebound_dns_name_is_rejected(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_LAUNCH_TOKEN": ""}):
            r = self.client.get("/api/desktop/status/", HTTP_HOST="attacker.example")
        self.assertEqual(r.status_code, 400)

    def test_policy_gives_injected_script_nowhere_to_send_data(self):
        csp = self.client.get("/api/desktop/status/", HTTP_HOST="127.0.0.1")["Content-Security-Policy"]
        directives = {d.split()[0]: d.split()[1:] for d in csp.split(";") if d.strip()}
        for name in ("connect-src", "img-src"):
            self.assertNotIn("https:", directives[name])
        self.assertEqual(directives["object-src"], ["'none'"])
        self.assertEqual(directives["base-uri"], ["'self'"])
        self.assertEqual(directives["form-action"], ["'self'"])
        self.assertIn("data:", directives["font-src"])  # the build inlines small fonts


@unittest.skipIf(os.name == "nt", "POSIX permissions")
@unittest.skipUnless(getattr(settings, "DESKTOP_MODE", False), "needs config.settings_desktop")
class SecretsOnDiskTests(SimpleTestCase):
    def test_data_folder_and_secret_are_private(self):
        self.assertEqual(stat.S_IMODE(Path(settings.DATA_DIR).stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((Path(settings.DATA_DIR) / "secret.key").stat().st_mode) & 0o077, 0)


class UpdatePathTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        o = override_settings(DATA_DIR=self.dir, SCENARIO_PACKS_DIR=self.dir / "packs", FIXITLAB_APP_VERSION="1.0.0")
        o.enable()
        self.addCleanup(o.disable)

    def test_redirect_to_plain_http_is_refused(self):
        import urllib.request

        req = urllib.request.Request("https://example.invalid/m.json")
        with mock.patch.dict(os.environ, {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": ""}):
            with self.assertRaises(updater.UpdateError):
                updater._HttpsRedirects().redirect_request(req, None, 302, "Found", {}, "http://example.invalid/m.json")

    def test_redirects_are_checked_on_real_requests(self):
        def bounce(h):
            h.send_response(302)
            h.send_header("Location", "ftp://example.invalid/manifest.json")
            h.end_headers()

        srv = Server({"/manifest.json": (200, bounce)})
        self.addCleanup(srv.close)
        with mock.patch.dict(os.environ, INSECURE), mock.patch.object(
                updater, "_require_https", side_effect=[None, updater.UpdateError("Updates must be fetched over HTTPS")]):
            with self.assertRaisesRegex(updater.UpdateError, "HTTPS"):
                updater.fetch_manifest(srv.url + "/manifest.json")

    def test_installer_changed_after_download_is_not_opened(self):
        path = updater.downloads_dir() / "FixItLab-9.9.9-test.dmg"
        path.write_bytes(b"verified")
        (updater.downloads_dir() / "last.json").write_text(json.dumps(
            {"file": path.name, "version": "9.9.9", "sha256": hashlib.sha256(b"swapped").hexdigest()}))
        path.write_bytes(b"swapped")  # the note beside the file agrees with it; the signed list does not
        signed = {"app": {"version": "9.9.9", "sha256": {updater.platform_key(): hashlib.sha256(b"verified").hexdigest()}}}
        with mock.patch.dict(os.environ, {"FIXITLAB_NO_OPEN": "1"}), \
                mock.patch.object(updater, "_read_state", return_value={"manifest": signed}):
            with self.assertRaisesRegex(updater.UpdateError, "signed checksum"):
                updater.open_installer()
        self.assertFalse(path.exists())

    def test_old_installer_cannot_be_offered_as_a_new_version(self):
        base = "https://github.com/pthirupati/fixitlab-desktop/releases/download/v0.1.0"
        manifest = {"schema": 1, "app": {"version": "9.0.0",
                                         "downloads": {updater.platform_key(): base + "/FixItLab-0.1.0-mac.dmg"}}}
        with mock.patch.object(updater, "fetch_manifest", return_value=manifest):
            with self.assertRaisesRegex(updater.UpdateError, "does not match"):
                updater.download_app(jobs.Job(id="d", kind="app-download"))

    def test_content_pack_cannot_be_rolled_back(self):
        config_store.save({"packs": {"core": "2.0"}})
        manifest = {"schema": 1, "packs": [{"id": "core", "version": "1.0", "size": 1, "sha256": "0" * 64,
                                            "url": updater.ALLOWED_DOWNLOAD_PREFIXES[0] + "v1/p.zip"}]}
        with mock.patch.object(updater, "TRUSTED_PUBLIC_KEYS_B64", [TEST_PUB_B64]), \
                self.assertRaisesRegex(updater.UpdateError, "newer version"):
            updater.install_pack(jobs.Job(id="p", kind="pack-install"), "core", manifest=sign(manifest))


class PowershellQuoteTests(SimpleTestCase):
    def test_apostrophes_in_the_user_name_stay_inside_the_string(self):
        self.assertEqual(ollama_server._ps_quote(r"C:\Users\O'Brien\x.exe"), r"C:\Users\O''Brien\x.exe")


# These check output handling with the test's own code, also on systems without an OS sandbox.
@override_settings(LEARNER_CODE_SANDBOX=False)
class RunawayOutputTests(SimpleTestCase):
    def _run(self, code, timeout=20, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            return code_exec._run_program([sys.executable, "-I", "-B", "-c", code], tmp, timeout, **kw)

    def test_output_is_bounded_and_the_end_is_kept(self):
        rc, out, err, timed_out = self._run(
            "import sys\nfor _ in range(200): sys.stdout.write('x' * 100_000)\nprint('THE-END')")
        self.assertEqual((rc, timed_out), (0, False))
        self.assertLessEqual(len(out), code_exec._KEEP_HEAD_CHARS + code_exec._KEEP_TAIL_CHARS + 65536)
        self.assertTrue(out.endswith("THE-END\n"))

    def test_stdin_timeout_and_binary_output(self):
        rc, out, _, _ = self._run("import sys; print(len(sys.stdin.read()))", stdin_data="y" * 500_000)
        self.assertEqual((rc, out.strip()), (0, "500000"))
        _, out, _, timed_out = self._run("import time; print('a', flush=True); time.sleep(30)", timeout=2)
        self.assertEqual((out, timed_out), ("a\n", True))
        rc, out, _, _ = self._run("import sys; sys.stdout.buffer.write(b'\\xff ok')")
        self.assertEqual((rc, out.endswith(" ok")), (0, True))
