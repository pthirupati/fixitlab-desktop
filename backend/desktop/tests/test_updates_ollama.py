import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from desktop import config_store, jobs, ollama, seed, updater
from .helpers import TEST_PUB_B64, Server, sign

_TMP = tempfile.mkdtemp(prefix="fxl-test2-")
INSECURE = {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": "1"}


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


@override_settings(ROOT_URLCONF="config.urls_desktop", DATA_DIR=Path(_TMP), FIXITLAB_APP_VERSION="1.0.0",
                   SCENARIO_PACKS_DIR=Path(_TMP) / "packs", LAB_RUNTIME="simulation")
class Base(TestCase):
    def setUp(self):
        jobs.reset()
        for f in ("config.json", "update_state.json"):
            (Path(_TMP) / f).unlink(missing_ok=True)
        shutil.rmtree(Path(_TMP) / "packs", ignore_errors=True)
        self.keys = mock.patch.object(updater, "TRUSTED_PUBLIC_KEYS_B64", [TEST_PUB_B64])
        self.keys.start()
        self.addCleanup(self.keys.stop)
        self.env = mock.patch.dict(os.environ, INSECURE)
        self.env.start()
        self.addCleanup(self.env.stop)


# --------------------------------------------------------------------------- #
class VersionTests(TestCase):
    def test_ordering(self):
        self.assertTrue(updater.is_newer("1.10.0", "1.9.9"))
        self.assertTrue(updater.is_newer("2026.12.2", "2026.12.1"))
        self.assertFalse(updater.is_newer("1.0.0", "1.0.0"))
        self.assertFalse(updater.is_newer("0.9", "1.0.0"))
        self.assertFalse(updater.is_newer("garbage", "1.0.0") and False)  # must not raise


class SignatureTests(Base):
    def test_valid_tampered_and_wrong_key(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        m = sign({"schema": 1, "app": {"version": "2.0.0"}})
        self.assertTrue(updater.verify_manifest(m))
        tampered = {**m, "app": {"version": "9.9.9"}}
        self.assertFalse(updater.verify_manifest(tampered))
        other = sign({"schema": 1, "app": {"version": "2.0.0"}}, key=Ed25519PrivateKey.generate())
        self.assertFalse(updater.verify_manifest(other))
        self.assertFalse(updater.verify_manifest({"schema": 1}))
        self.assertFalse(updater.verify_manifest({"schema": 1, "signature": "!!notbase64"}))

    def test_real_shipped_key_is_valid_base64_ed25519(self):
        import base64

        from desktop.update_keys import TRUSTED_PUBLIC_KEYS_B64

        self.assertTrue(TRUSTED_PUBLIC_KEYS_B64)
        for k in TRUSTED_PUBLIC_KEYS_B64:
            self.assertEqual(len(base64.b64decode(k)), 32)


class CheckTests(Base):
    def _manifest(self, **over):
        m = {"schema": 1, "min_app_version": "0.1.0",
             "app": {"version": "1.1.0", "notes": "Faster labs",
                     "downloads": {updater.platform_key(): "https://github.com/pthirupati/fixitlab-desktop/releases/download/v9/FixItLab.dmg"}},
             "packs": [{"id": "core", "title": "Core", "version": "2026.12.2", "url": "https://x/p.zip",
                        "sha256": "0" * 64, "size": 10}]}
        m.update(over)
        return sign(m)

    def test_detects_app_and_pack_updates(self):
        srv = Server({"/manifest.json": (200, self._manifest())})
        self.addCleanup(srv.close)
        r = updater.check(force=True, url=srv.url + "/manifest.json")
        self.assertTrue(r["online"])
        self.assertTrue(r["app"]["update_available"])
        self.assertEqual(r["app"]["download_url"], "https://github.com/pthirupati/fixitlab-desktop/releases/download/v9/FixItLab.dmg")
        self.assertTrue(r["packs"][0]["update_available"])
        self.assertTrue(updater.any_update_available(r))

    def test_up_to_date(self):
        m = self._manifest(app={"version": "1.0.0", "downloads": {}}, packs=[])
        srv = Server({"/manifest.json": (200, m)})
        self.addCleanup(srv.close)
        r = updater.check(force=True, url=srv.url + "/manifest.json")
        self.assertFalse(updater.any_update_available(r))

    def test_offline_is_state_not_exception(self):
        r = updater.check(force=True, url="http://127.0.0.1:9/manifest.json")  # nothing listens on :9
        self.assertTrue(r["offline"])
        self.assertFalse(r["app"]["update_available"])

    def test_bad_signature_is_ignored_and_reported(self):
        bad = {**self._manifest(), "app": {"version": "99.0.0"}}
        srv = Server({"/manifest.json": (200, bad)})
        self.addCleanup(srv.close)
        r = updater.check(force=True, url=srv.url + "/manifest.json")
        self.assertIn("integrity", r["error"])
        self.assertFalse(r["app"]["update_available"])

    def test_unsigned_or_wrongly_signed_manifest_is_refused(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        plain = {"schema": 1, "app": {"version": "99.0.0"}, "packs": []}
        for bad in (plain, {**plain, "signature": "AAAA"}, {**plain, "signature": None},
                    sign(plain, key=Ed25519PrivateKey.generate())):
            self.assertFalse(updater.manifest_trusted(bad))
            srv = Server({"/manifest.json": (200, bad)})
            self.addCleanup(srv.close)
            with self.assertRaisesRegex(updater.UpdateError, "integrity" if bad.get("signature") else "not signed"):
                updater.fetch_manifest(srv.url + "/manifest.json")
            with self.assertRaisesRegex(updater.UpdateError, "integrity"):
                updater.install_pack(jobs.Job(id="p", kind="pack-install"), "core", manifest=bad)

    def test_every_signed_field_is_tamper_evident(self):
        good = self._signed_full()
        self.assertTrue(updater.manifest_trusted(good))
        for mutate in (lambda m: m["app"].update(version="9.9.9"),
                       lambda m: m["app"]["downloads"].update({"mac-arm64": "https://evil/x.dmg"}),
                       lambda m: m["app"]["sha256"].update({"mac-arm64": "1" * 64}),
                       lambda m: m["packs"][0].update(sha256="1" * 64),
                       lambda m: m.update(min_app_version="99"),
                       lambda m: m.update(extra=1)):
            copy = json.loads(json.dumps(good))
            mutate(copy)
            self.assertFalse(updater.manifest_trusted(copy))

    def _signed_full(self):
        return sign({"schema": 1, "min_app_version": "0.1.0",
                     "app": {"version": "2.0.0", "downloads": {"mac-arm64": "https://x/a.dmg"},
                             "sha256": {"mac-arm64": "0" * 64}},
                     "packs": [{"id": "core", "version": "1", "sha256": "0" * 64}]})

    def test_unsigned_list_cached_by_an_older_version_is_forgotten(self):
        stale = {"schema": 1, "app": {"version": "99.0.0"}, "packs": []}
        updater._write_state({"checked_at": 9e12, "manifest": stale,
                              "result": {"online": True, "error": "", **updater.evaluate(stale, "1.0.0", {})}})
        with mock.patch.object(updater, "fetch_manifest", side_effect=updater.UpdateError("offline: test")):
            r = updater.check(force=False)
        self.assertFalse(r["app"]["update_available"])

    def test_test_key_is_ignored_outside_test_mode(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_TEST_PUBLIC_KEY": "A" * 43 + "=",
                                          "FIXITLAB_ALLOW_INSECURE_TEST_URLS": ""}):
            self.assertEqual(updater._trusted_keys(), [TEST_PUB_B64])

    def test_downloads_outside_project_releases_are_dropped(self):
        m = {"app": {"version": "9.0.0", "downloads": {updater.platform_key(): "https://evil.example/x.dmg"}}, "packs": []}
        self.assertEqual(updater.evaluate(m, "0.1.0", {})["app"]["download_url"], "")
        self.assertEqual(updater.evaluate({"app": "junk", "packs": [{"id": "a", "version": "1", "size": "12MB"}]}, "0.1.0", {})["packs"][0]["size"], 0)

    def test_prerelease_is_not_newer_than_release(self):
        self.assertFalse(updater.is_newer("0.2.0-rc1", "0.2.0"))
        self.assertTrue(updater.is_newer("0.2.0", "0.2.0-rc1"))

    def test_https_required_without_test_flag(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": ""}):
            with self.assertRaises(updater.UpdateError):
                updater.fetch_manifest("http://example.com/manifest.json")

    def test_download_url_must_be_https_and_malformed_packs_dropped(self):
        m = sign({"schema": 1, "app": {"version": "2.0.0", "downloads": {updater.platform_key(): "http://evil/x.dmg"}},
                  "packs": [{"id": "../evil", "version": "1"}, {"id": "ok", "version": "1.0"}]})
        res = updater.evaluate(m, "1.0.0", {})
        self.assertEqual(res["app"]["download_url"], "")
        self.assertEqual([p["id"] for p in res["packs"]], ["ok"])

    def test_pack_needing_newer_app_is_flagged_incompatible(self):
        m = sign({"schema": 1, "app": {"version": "1.0.0"},
                  "packs": [{"id": "new", "version": "1", "min_app_version": "5.0.0"}]})
        self.assertFalse(updater.evaluate(m, "1.0.0", {})["packs"][0]["compatible"])


class ConnectivityAndAppDownloadTests(Base):
    def setUp(self):
        super().setUp()
        for f in updater.downloads_dir().glob("*"):
            f.unlink()

    def test_connectivity_reports_update_service_not_just_network(self):
        srv = Server({"/manifest.json": (200, {"schema": 1})})
        self.addCleanup(srv.close)
        with mock.patch.dict(os.environ, INSECURE):
            up = updater.connectivity(srv.url + "/manifest.json")
            down = updater.connectivity("http://127.0.0.1:9/manifest.json", timeout=1)
        self.assertTrue(up["update_service"])
        self.assertFalse(down["update_service"])
        self.assertTrue(down["error"])

    def _serve_installer(self, data, sha=None, listed=True):
        name = "FixItLab-9.9.9-test.dmg"
        sums = f"{sha or hashlib.sha256(data).hexdigest()}  {name}\n".encode()
        srv = Server({"/" + name: (200, data), "/SHA256SUMS.txt": (200, sums)})
        self.addCleanup(srv.close)
        url = srv.url + "/" + name
        app = {"version": "9.9.9", "downloads": {updater.platform_key(): url}}
        if listed:
            app["sha256"] = {updater.platform_key(): sha or hashlib.sha256(data).hexdigest()}
        manifest = {"schema": 1, "app": app, "packs": []}
        return manifest, url

    def _download(self, manifest, url):
        job = jobs.Job(id="d", kind="app-download")
        with mock.patch.dict(os.environ, INSECURE), mock.patch.object(updater, "ALLOWED_DOWNLOAD_PREFIXES", (url.rsplit("/", 1)[0],)), \
                mock.patch.object(updater, "fetch_manifest", return_value=manifest):
            updater.download_app(job)
        return job

    def test_app_installer_is_downloaded_and_verified(self):
        manifest, url = self._serve_installer(b"installer-bytes" * 1000)
        job = self._download(manifest, url)
        self.assertEqual(job.state, "done")
        self.assertTrue((updater.downloads_dir() / "FixItLab-9.9.9-test.dmg").is_file())
        with mock.patch.dict(os.environ, {"FIXITLAB_NO_OPEN": "1"}), \
                mock.patch.object(updater, "fetch_manifest", return_value=manifest):
            self.assertTrue(updater.open_installer().endswith("FixItLab-9.9.9-test.dmg"))

    def test_checksum_must_be_in_the_signed_list_not_just_beside_the_installer(self):
        manifest, url = self._serve_installer(b"x" * 100, listed=False)
        with self.assertRaisesRegex(updater.UpdateError, "no published checksum"):
            self._download(manifest, url)

    @unittest.skipUnless(sys.platform == "darwin", "macOS quarantine attribute")
    def test_downloaded_installer_is_quarantined(self):
        manifest, url = self._serve_installer(b"q" * 100)
        self._download(manifest, url)
        out = subprocess.run(["/usr/bin/xattr", "-p", "com.apple.quarantine",
                              str(updater.downloads_dir() / "FixItLab-9.9.9-test.dmg")], capture_output=True, text=True)
        self.assertIn("FixItLab", out.stdout)

    def test_checksum_mismatch_deletes_the_download(self):
        manifest, url = self._serve_installer(b"evil" * 100, sha="0" * 64)
        with self.assertRaisesRegex(updater.UpdateError, "checksum"):
            self._download(manifest, url)
        self.assertEqual(list(updater.downloads_dir().glob("FixItLab-*")), [])

    def test_open_installer_without_download_is_an_error(self):
        with self.assertRaises(updater.UpdateError):
            updater.open_installer()


class PackInstallTests(Base):
    def _serve(self, zip_bytes, sha=None, size=None, version="2026.12.2"):
        manifest = sign({"schema": 1, "app": {"version": "1.0.0"}, "packs": [{
            "id": "core", "title": "Core", "version": version, "url": "PLACEHOLDER",
            "sha256": sha or hashlib.sha256(zip_bytes).hexdigest(), "size": size or len(zip_bytes)}]})
        srv = Server({"/pack.zip": (200, zip_bytes)})
        self.addCleanup(srv.close)
        manifest["packs"][0]["url"] = srv.url + "/pack.zip"
        return sign(manifest)  # re-sign with the real URL

    def _run(self, manifest, pack="core"):
        job = jobs.Job(id="t", kind="pack-install")
        with mock.patch("django.core.management.call_command") as cc:
            updater.install_pack(job, pack, manifest=manifest)
        return job, cc

    def test_happy_path_installs_seeds_and_records_version(self):
        z = make_zip({"linux/technology.yaml": b"name: Linux\n", "linux/s1/scenario.yaml": b"x: 1\n"})
        job, cc = self._run(self._serve(z))
        self.assertEqual(job.state, "done")
        self.assertEqual(config_store.load()["packs"], {"core": "2026.12.2"})
        self.assertTrue((Path(_TMP) / "packs" / "core" / "2026.12.2" / "linux" / "technology.yaml").exists())
        cc.assert_called_once()
        self.assertEqual(cc.call_args.args[0], "seed_scenarios")

    def test_checksum_mismatch_installs_nothing(self):
        z = make_zip({"a/b.yaml": b"1"})
        with self.assertRaisesRegex(updater.UpdateError, "verification"):
            self._run(self._serve(z, sha="f" * 64))
        self.assertEqual(config_store.load()["packs"], {})
        self.assertFalse((Path(_TMP) / "packs" / "core").exists())

    def test_download_larger_than_signed_size_is_aborted(self):
        z = make_zip({"a/b.yaml": b"1" * 5000})
        with self.assertRaisesRegex(updater.UpdateError, "larger"):
            self._run(self._serve(z, size=100))

    def test_zip_slip_is_rejected(self):
        z = make_zip({"../../evil.sh": b"rm -rf /"})
        with self.assertRaisesRegex(updater.UpdateError, "unsafe"):
            self._run(self._serve(z))
        self.assertFalse((Path(_TMP).parent / "evil.sh").exists())

    def test_symlink_entry_is_rejected(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            info = zipfile.ZipInfo("link")
            info.external_attr = (0o120777) << 16
            zf.writestr(info, "/etc/passwd")
        with self.assertRaisesRegex(updater.UpdateError, "symlink"):
            self._run(self._serve(buf.getvalue()))

    def test_unsigned_or_tampered_manifest_is_refused(self):
        m = self._serve(make_zip({"a/b": b"1"}))
        m["packs"][0]["url"] = "https://evil.example/pack.zip"  # swapped after signing
        with self.assertRaisesRegex(updater.UpdateError, "integrity"):
            self._run(m)

    def test_unknown_pack_and_bad_id(self):
        m = self._serve(make_zip({"a/b": b"1"}))
        with self.assertRaises(updater.UpdateError):
            self._run(m, pack="nope")
        with self.assertRaises(updater.UpdateError):
            self._run(m, pack="../x")

    def test_upgrade_removes_previous_version_dir(self):
        self._run(self._serve(make_zip({"a/b.yaml": b"1"}), version="1.0"))
        self._run(self._serve(make_zip({"a/b.yaml": b"2"}), version="1.1"))
        self.assertEqual(config_store.load()["packs"], {"core": "1.1"})
        self.assertFalse((Path(_TMP) / "packs" / "core" / "1.0").exists())
        self.assertTrue((Path(_TMP) / "packs" / "core" / "1.1").exists())


# --------------------------------------------------------------------------- #
def fake_ollama(models=None, pull_events=None, version_ok=True):
    models = models if models is not None else []
    events = pull_events or [
        {"status": "pulling manifest"},
        {"status": "pulling abc", "total": 100 * 1024 * 1024, "completed": 25 * 1024 * 1024},
        {"status": "pulling abc", "total": 100 * 1024 * 1024, "completed": 100 * 1024 * 1024},
        {"status": "success"},
    ]

    def pull(h):
        h.send_response(200)
        h.end_headers()
        for ev in events:
            h.wfile.write((json.dumps(ev) + "\n").encode())
            if ev.get("status") == "success":
                models.append({"name": "qwen2.5:1.5b"})
    routes = {"/api/tags": (200, lambda h: _json(h, {"models": models})), "/api/pull": (200, pull)}
    if version_ok:
        routes["/api/version"] = (200, {"version": "0.0.0"})
    return Server(routes)


def _json(h, obj):
    b = json.dumps(obj).encode()
    h.send_response(200); h.send_header("Content-Length", str(len(b))); h.end_headers(); h.wfile.write(b)


class OllamaTests(Base):
    def test_status_when_down(self):
        with override_settings(OLLAMA_URL="http://127.0.0.1:9"), mock.patch.object(ollama, "find_binary", return_value=None):
            s = ollama.status()
        self.assertFalse(s["running"])
        self.assertFalse(s["installed"])
        self.assertEqual(s["models"], [])

    def test_pull_streams_progress_and_enables_interview_llm(self):
        srv = fake_ollama()
        self.addCleanup(srv.close)
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ollama._ENV_KEYS])
        with override_settings(OLLAMA_URL=srv.url):
            job = jobs.Job(id="p", kind="ollama-pull")
            ollama.pull_model(job, "qwen2.5:1.5b")
            self.assertEqual(job.state, "done")
            self.assertEqual(config_store.load()["ollama_model"], "qwen2.5:1.5b")
            self.assertEqual(os.environ["INTERVIEW_LLM_PROVIDER"], "ollama")
            self.assertEqual(os.environ["INTERVIEW_LLM_MODEL"], "qwen2.5:1.5b")
            self.assertTrue(os.environ["INTERVIEW_LLM_BASE_URL"].startswith(srv.url))
            from apps.interviews.services.v2.llm import LLMConfig

            cfg = LLMConfig.from_env()
            self.assertTrue(cfg.enabled and cfg.local and cfg.send_transcript)  # local model => transcript stays on-box

    def test_pull_error_event_fails_job(self):
        srv = fake_ollama(pull_events=[{"error": "model not found"}])
        self.addCleanup(srv.close)
        with override_settings(OLLAMA_URL=srv.url):
            with self.assertRaisesRegex(RuntimeError, "not found"):
                ollama.pull_model(jobs.Job(id="p", kind="ollama-pull"), "nope:1b")

    def test_pull_rejects_injection_like_names(self):
        for bad in ("", "a b", "a;rm", "../x", "a|b", "x" * 101):
            with self.assertRaises(ValueError):
                ollama.pull_model(jobs.Job(id="p", kind="k"), bad)

    def test_apply_off_removes_env_and_builtin_choice_disables(self):
        os.environ["INTERVIEW_LLM_PROVIDER"] = "ollama"
        config_store.save({"ollama_model": "m", "interview_llm": "builtin"})
        self.assertFalse(ollama.apply_interview_llm()["enabled"])
        self.assertNotIn("INTERVIEW_LLM_PROVIDER", os.environ)

    def test_unreachable_model_never_breaks_interview_wording(self):
        """With Ollama configured but DOWN, the guarded layer must return None (rule text kept), not raise."""
        config_store.save({"ollama_model": "qwen2.5:1.5b", "interview_llm": "ollama"})
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ollama._ENV_KEYS])
        with override_settings(OLLAMA_URL="http://127.0.0.1:9"):
            ollama.apply_interview_llm()
            from apps.interviews.services.v2 import llm as llm_pkg

            cfg = llm_pkg.LLMConfig.from_env()
            prov = llm_pkg.get_provider(cfg)
            self.assertIsNone(llm_pkg.complete_guarded(prov, cfg, "sys", "user", "sess-1"))

    @mock.patch("sys.platform", "darwin")
    def test_install_is_noop_if_present_and_rejects_disallowed_hosts(self):
        job = jobs.Job(id="i", kind="ollama-install")
        with mock.patch.object(ollama, "find_binary", return_value="/usr/bin/ollama"):
            ollama.install_ollama(job)
        self.assertEqual(job.state, "done")
        with mock.patch.dict(os.environ, {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": ""}):
            with self.assertRaises(ValueError):
                ollama._check_url("http://ollama.com/x")
            with self.assertRaises(ValueError):
                ollama._check_url("https://evil.example.com/Ollama.zip")
            ollama._check_url("https://github.com/ollama/ollama/releases/download/v1/Ollama-darwin.zip")
            ollama._check_url("https://release-assets.githubusercontent.com/x")
            with self.assertRaises(ValueError):
                ollama._check_url("https://notgithub.com/x")  # suffix match must respect the dot boundary

    @mock.patch("sys.platform", "darwin")
    def test_macos_install_into_user_applications_not_system(self):
        z = make_zip({"Ollama.app/Contents/Resources/ollama": b"#!/bin/sh\n", "Ollama.app/Contents/Info.plist": b"x"})
        srv = Server({"/Ollama-darwin.zip": (200, z)})
        self.addCleanup(srv.close)
        home = Path(tempfile.mkdtemp(prefix="fxl-home-"))
        self.addCleanup(shutil.rmtree, home, True)
        job = jobs.Job(id="i", kind="ollama-install")
        calls = {"n": 0}

        def fake_find():  # absent before install, present after
            calls["n"] += 1
            p = home / "Applications" / "Ollama.app" / "Contents" / "Resources" / "ollama"
            return str(p) if p.is_file() else None
        ran = []

        def fake_run(argv, **kwargs):  # stands in for ditto and codesign
            ran.append(argv)
            if argv[0].endswith("ditto"):
                with zipfile.ZipFile(argv[-2]) as zf:
                    zf.extractall(argv[-1])
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(Path, "home", return_value=home), mock.patch.object(ollama, "find_binary", side_effect=fake_find), \
                mock.patch.object(ollama, "running", return_value=False), \
                mock.patch("subprocess.run", side_effect=fake_run):
            ollama.install_ollama(job, url=srv.url + "/Ollama-darwin.zip")
        # signed with a certificate Apple issued, not merely signed
        self.assertTrue(any(ollama._MAC_REQUIREMENT in argv for argv in ran))
        self.assertIn(ollama.MAC_TEAM_ID, ollama._MAC_REQUIREMENT)
        self.assertEqual(job.state, "done")
        self.assertTrue((home / "Applications" / "Ollama.app" / "Contents" / "Resources" / "ollama").is_file())

    @mock.patch("sys.platform", "darwin")
    def test_macos_install_rejects_zip_slip(self):
        z = make_zip({"../../escape": b"x"})
        srv = Server({"/o.zip": (200, z)})
        self.addCleanup(srv.close)
        home = Path(tempfile.mkdtemp(prefix="fxl-home-"))  # the installer creates ~/Applications first
        self.addCleanup(shutil.rmtree, home, True)
        with mock.patch.object(Path, "home", return_value=home), \
                mock.patch.object(ollama, "find_binary", return_value=None), mock.patch.object(ollama, "running", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "Unsafe"):
                ollama.install_ollama(jobs.Job(id="i", kind="k"), url=srv.url + "/o.zip")


# --------------------------------------------------------------------------- #
class JobsTests(TestCase):
    def setUp(self):
        jobs.reset()

    def test_one_running_job_per_kind_and_error_capture(self):
        import threading

        gate = threading.Event()
        first = jobs.start("k", lambda job: gate.wait(5))
        second = jobs.start("k", lambda job: None)
        self.assertEqual(first.id, second.id)  # a double-click never starts two downloads
        gate.set()
        for _ in range(100):
            if first.state != "running":
                break
            threading.Event().wait(0.02)
        self.assertEqual(first.state, "done")
        bad = jobs.start("k2", lambda job: (_ for _ in ()).throw(RuntimeError("boom")))
        for _ in range(100):
            if bad.state != "running":
                break
            threading.Event().wait(0.02)
        self.assertEqual((bad.state, bad.error), ("error", "boom"))


class SeedTests(Base):
    def test_installs_bundled_catalog_once_and_never_overwrites(self):
        d = Path(tempfile.mkdtemp(prefix="fxl-cat-"))
        self.addCleanup(shutil.rmtree, d, True)
        gz = d / "catalog.sqlite3.gz"
        gz.write_bytes(gzip.compress(b"SQLite format 3\x00fake"))
        (d / "catalog.version").write_text("v7")
        db = d / "user.sqlite3"
        dbs = {"default": {**__import__("django.conf").conf.settings.DATABASES["default"], "NAME": str(db)}}
        with override_settings(DATABASES=dbs), mock.patch.dict(os.environ, {"FIXITLAB_CATALOG_DB": str(gz)}):
            self.assertTrue(seed.install_bundled_catalog())
            self.assertEqual(db.read_bytes()[:15], b"SQLite format 3")
            self.assertEqual(config_store.load()["catalog_version"], "v7")
            db.write_bytes(b"USER DATA")  # the user now has data
            self.assertFalse(seed.install_bundled_catalog())
            self.assertEqual(db.read_bytes(), b"USER DATA")
            self.assertFalse(seed.catalog_needs_refresh())
            (d / "catalog.version").write_text("v8")
            self.assertTrue(seed.catalog_needs_refresh())  # newer shipped content => background refresh


class ApiHardeningTests(Base):
    def test_setup_cannot_write_internal_keys(self):
        c = APIClient()
        r = c.post("/api/desktop/setup/", {"packs": {"core": "999"}, "catalog_version": "x",
                                           "version_report": "no"}, format="json")
        self.assertEqual(r.status_code, 200)
        cfg = config_store.load()
        self.assertEqual(cfg["packs"], {})
        self.assertEqual(cfg["catalog_version"], "")
        self.assertEqual(cfg["version_report"], "no")

    def test_all_new_endpoints_are_loopback_only(self):
        c = APIClient(REMOTE_ADDR="198.51.100.7")
        for method, url in [("get", "/api/desktop/ollama/status/"), ("post", "/api/desktop/ollama/install/"),
                            ("post", "/api/desktop/ollama/start/"), ("post", "/api/desktop/ollama/pull/"),
                            ("get", "/api/desktop/jobs/abc/"), ("get", "/api/desktop/updates/"),
                            ("post", "/api/desktop/updates/"), ("post", "/api/desktop/updates/install-pack/"),
                            ("get", "/api/desktop/catalog/"), ("post", "/api/desktop/catalog/")]:
            self.assertEqual(getattr(c, method)(url).status_code, 403, url)

    def test_pull_validation_and_unknown_job(self):
        c = APIClient()
        self.assertEqual(c.post("/api/desktop/ollama/pull/", {"model": "a;b"}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/desktop/ollama/pull/", {}, format="json").status_code, 400)
        self.assertEqual(c.get("/api/desktop/jobs/doesnotexist/").status_code, 404)
        self.assertEqual(c.post("/api/desktop/updates/install-pack/", {}, format="json").status_code, 400)

    def test_updates_endpoint_reports_offline_gracefully(self):
        with override_settings(UPDATE_MANIFEST_URL="http://127.0.0.1:9/m.json"):
            r = APIClient().post("/api/desktop/updates/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["offline"])
        self.assertFalse(r.json()["any_update"])

    def test_pull_endpoint_end_to_end_with_progress_polling(self):
        import time

        srv = fake_ollama()
        self.addCleanup(srv.close)
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ollama._ENV_KEYS])
        with override_settings(OLLAMA_URL=srv.url):
            c = APIClient()
            r = c.post("/api/desktop/ollama/pull/", {"model": "qwen2.5:1.5b"}, format="json")
            self.assertEqual(r.status_code, 202)
            jid = r.json()["id"]
            for _ in range(100):
                j = c.get(f"/api/desktop/jobs/{jid}/").json()
                if j["state"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual(j["state"], "done", j)
            self.assertEqual(j["percent"], 100.0)


class ReleaseToolingTests(Base):
    """The publisher's tools and the app must agree byte-for-byte, or no update ever verifies."""

    def _tools(self):
        import importlib.util

        root = Path(__file__).resolve().parents[3] / "tools" / "release"
        mods = {}
        for name in ("make_pack", "sign_manifest"):
            spec = importlib.util.spec_from_file_location(name, root / f"{name}.py")
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            mods[name] = m
        return mods

    def test_tool_signature_verifies_in_app_and_canonical_forms_match(self):
        from .helpers import TEST_KEY

        t = self._tools()["sign_manifest"]
        m = {"schema": 1, "app": {"version": "1.2.3", "notes": "héllo ✓"}, "packs": [], "min_app_version": "0.1"}
        self.assertEqual(t.canonical_bytes(m), updater.canonical_bytes(m))
        signed = t.sign(m, TEST_KEY)
        self.assertTrue(updater.verify_manifest(signed))
        self.assertFalse(updater.verify_manifest({**signed, "app": {"version": "9"}}))

    def test_pack_built_by_tool_installs_through_the_app(self):
        mp = self._tools()["make_pack"]
        src = Path(tempfile.mkdtemp(prefix="fxl-src-"))
        self.addCleanup(shutil.rmtree, src, True)
        (src / "linux").mkdir()
        (src / "linux" / "technology.yaml").write_text("name: Linux\n")
        a, b = src.parent / "a.zip", src.parent / "b.zip"
        self.addCleanup(lambda: [p.unlink(missing_ok=True) for p in (a, b)])
        mp.build(src, a); mp.build(src, b)
        self.assertEqual(a.read_bytes(), b.read_bytes())  # deterministic => stable SHA-256
        z = a.read_bytes()
        m = PackInstallTests._serve(self, z)
        job = jobs.Job(id="t", kind="pack-install")
        with mock.patch("django.core.management.call_command"):
            updater.install_pack(job, "core", manifest=m)
        self.assertEqual(job.state, "done")


class HttpErrorTests(Base):
    def test_server_without_manifest_is_not_reported_as_offline(self):
        srv = Server({})  # every path 404s
        self.addCleanup(srv.close)
        r = updater.check(force=True, url=srv.url + "/manifest.json")
        self.assertFalse(r.get("offline"))
        self.assertIn("404", r["error"])
