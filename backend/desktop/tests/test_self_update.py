"""In-place update: only verified files are applied, and a version that does not start is rolled back."""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from desktop import self_update, updater
from .helpers import TEST_PUB_B64, sign


class Base(SimpleTestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="fxl-selfupd-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        overrides = override_settings(DATA_DIR=self.dir, FIXITLAB_APP_VERSION="1.0.0")
        overrides.enable()
        self.addCleanup(overrides.disable)
        keys = mock.patch.object(updater, "TRUSTED_PUBLIC_KEYS_B64", [TEST_PUB_B64])
        keys.start()
        self.addCleanup(keys.stop)


class VerificationTests(Base):
    def _downloaded(self, data=b"new app", listed=b"new app", version="2.0.0", signer=sign):
        name = f"FixItLab-{version}-x.dmg"
        (updater.downloads_dir() / name).write_bytes(data)
        (updater.downloads_dir() / "last.json").write_text(json.dumps({"file": name, "version": version}))
        manifest = signer({"schema": 1, "app": {"version": version,
                                               "sha256": {updater.platform_key(): hashlib.sha256(listed).hexdigest()}}})
        updater._write_state({"manifest": manifest})
        return updater.downloads_dir() / name

    def test_a_matching_download_is_accepted(self):
        path = self._downloaded()
        self.assertEqual(self_update.verified_download(), (path.resolve(), "2.0.0"))

    def test_a_swapped_file_is_deleted(self):
        path = self._downloaded(data=b"evil")
        with self.assertRaisesRegex(updater.UpdateError, "signed checksum"):
            self_update.verified_download()
        self.assertFalse(path.exists())

    def test_an_unsigned_list_is_not_used(self):
        self._downloaded(signer=lambda m: m)
        with mock.patch.object(updater, "fetch_manifest", side_effect=updater.UpdateError("integrity")):
            with self.assertRaisesRegex(updater.UpdateError, "integrity"):
                self_update.verified_download()

    def test_an_older_version_is_not_installed(self):
        self._downloaded(version="0.9.0")
        with self.assertRaisesRegex(updater.UpdateError, "out of date"):
            self_update.verified_download()

    def test_the_download_mark_is_removed_only_after_the_checksum_passed(self):
        app = self.dir / "FixItLab.exe"
        app.write_text("x")
        (self.dir / "Uninstall FixItLab.exe").write_text("x")
        env = {"FIXITLAB_APP_PID": "1", "FIXITLAB_APP_EXEC": str(app)}
        marks = []

        def start(installer, *_args):
            marks.append(os.path.exists(f"{installer}:Zone.Identifier"))

        for data, started in ((b"swapped", []), (b"new app", [False])):
            installer = self._downloaded(data=data)
            # On NTFS this is a stream of the installer; elsewhere an ordinary file of that name.
            mark = Path(f"{installer}:Zone.Identifier")
            mark.write_text("[ZoneTransfer]\nZoneId=3\n")
            with mock.patch.dict(os.environ, env), mock.patch.object(sys, "platform", "win32"), \
                    mock.patch.object(self_update, "_copy_database"), \
                    mock.patch.object(self_update, "_start_windows_installer", start), \
                    mock.patch.object(self_update.threading, "Timer"), \
                    mock.patch.object(updater, "platform_key", return_value="win-x64"):
                manifest = sign({"schema": 1, "app": {"version": "2.0.0",
                                                      "sha256": {"win-x64": hashlib.sha256(b"new app").hexdigest()}}})
                updater._write_state({"manifest": manifest})
                try:
                    self_update.apply_update()
                except updater.UpdateError:
                    self.assertEqual(data, b"swapped")
                finally:
                    if self_update._applying.locked():
                        self_update._applying.release()
            self.assertEqual(marks, started)

    def test_a_copy_that_cannot_replace_itself_says_so(self):
        dmg = {"FIXITLAB_APP_PID": "1", "FIXITLAB_APP_EXEC": "/Volumes/F/FixItLab.app/Contents/MacOS/FixItLab"}
        for env in ({}, dmg):
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", "darwin"):
                self.assertIsNone(self_update.apply_update())

    def test_windows_always_uses_the_installer(self):
        exe = self.dir / "FixItLab.exe"
        exe.write_text("x")
        env = {"FIXITLAB_APP_PID": "1", "FIXITLAB_APP_EXEC": str(exe)}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "platform", "win32"):
            self.assertIsNone(self_update.apply_update())

    @unittest.skipIf(sys.platform == "win32" or os.geteuid() == 0, "needs POSIX permissions")
    def test_a_folder_that_cannot_be_written_is_not_updated_in_place(self):
        folder = self.dir / "locked"
        folder.mkdir()
        image = folder / "App.AppImage"
        image.write_text("x")
        env = {"FIXITLAB_APP_PID": "1", "FIXITLAB_APP_EXEC": str(image), "APPIMAGE": str(image)}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(self_update.install_target(), ("linux", image))
            folder.chmod(0o555)
            self.addCleanup(folder.chmod, 0o755)
            self.assertIsNone(self_update.install_target())
        self.assertEqual(list(folder.iterdir()), [image])


@unittest.skipIf(sys.platform == "win32", "POSIX helper")
class HelperTests(Base):
    """The real helper script, swapping two small programs."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self._kill_leftovers)

    def _kill_leftovers(self):
        """Stop anything this test started that the helper did not (only commands naming our folder)."""
        listing = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,args="], capture_output=True, text=True).stdout
        for line in listing.splitlines():
            pid, _, args = line.strip().partition(" ")
            if f"{self.dir}{os.sep}" in args:
                try:
                    os.kill(int(pid), signal.SIGKILL)
                except OSError:
                    pass

    def _app(self, path, version, starts):
        body = f"#!/bin/sh\necho {version} >> {self.dir}/ran\n"
        if starts:
            body += f"echo {version} > {self.dir}/update_ok\n"
        path.write_text(body)
        path.chmod(0o755)
        return path

    def _update(self, starts, folder="", stays=False, helper=None):
        root = self.dir / folder
        root.mkdir(exist_ok=True)
        target = self._app(root / "App.AppImage", "1.0.0", True)
        staged = self._app(root / ".staged", "2.0.0", starts)
        if stays:  # hangs without reporting that it came up, and ignores a polite request
            # `exec -a` keeps the program's own path as the command, as a real AppImage has.
            staged.write_text(f"#!/bin/bash\ntrap '' TERM\necho 2.0.0 >> {self.dir}/ran\nexec -a \"$0\" /bin/sleep 600\n")
        db, copy = self.dir / "db", self.dir / "dbcopy"
        copy.write_text("before")
        db.write_text("migrated by the new version")
        script = self.dir / "helper.sh"
        script.write_text(helper or self_update._POSIX_HELPER)
        done = subprocess.run(["/bin/sh", str(script), "linux", "999999", str(target), str(staged),
                               str(self.dir / "update_ok"), "2.0.0", str(db), str(copy), str(self.dir / "failed"),
                               "3", "", self_update._SWAP_CODE], capture_output=True, text=True, timeout=60)
        time.sleep(1)
        return done, target, db

    def test_the_new_version_replaces_the_old_one(self):
        done, target, db = self._update(starts=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("echo 2.0.0", target.read_text())
        self.assertEqual(db.read_text(), "migrated by the new version")
        self.assertIn("echo 1.0.0", Path(str(target) + ".previous").read_text())  # until the next start

    def test_a_hung_version_is_stopped_even_in_a_folder_with_brackets(self):
        # pgrep treated the path as a pattern, so "(x86)" never matched and the hung app stayed.
        done, target, db = self._update(starts=False, folder="Apps (x86) [1]+", stays=True)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("echo 1.0.0", target.read_text())
        self.assertEqual(db.read_text(), "before")
        left = subprocess.run(["ps", "-A", "-ww", "-o", "args="], capture_output=True, text=True).stdout
        self.assertNotIn(str(target), left)

    def test_mac_process_matching_takes_the_bundle_path_literally(self):
        target = self.dir / "My Apps (x86) [1]+" / "FixItLab.app"
        inside = f"{target}/Contents/MacOS/FixItLab"
        running = subprocess.Popen(["/bin/bash", "-c", 'exec -a "$0" /bin/sleep 60', inside])
        other = subprocess.Popen(["/bin/bash", "-c", 'exec -a "$0" /bin/sleep 60', f"{target}.previous/Contents/MacOS/x"])
        for process in (running, other):
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
        time.sleep(1)
        functions = self_update._POSIX_HELPER[self_update._POSIX_HELPER.index("app_pids() {"):
                                              self_update._POSIX_HELPER.index("say() {")]
        done = subprocess.run(["/bin/sh", "-c", f'kind=mac target=$1\n{functions}\napp_pids', "sh", str(target)],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.stdout.split(), [str(running.pid)], done.stderr)

    def test_the_bundle_swap_uses_the_new_engine_and_says_when_it_cannot(self):
        text = self_update._POSIX_HELPER
        function = text[text.index("swap() {"):text.index("\n}\n", text.index("swap() {")) + 3]

        def swap(staged):
            return subprocess.run(["/bin/sh", "-c", f'kind=mac swapcode=CODE\n{function}\nswap "$1" "$2"', "sh",
                                   str(staged), "/the/target"], capture_output=True, text=True, timeout=30)

        engine = self.dir / "New.app" / "Contents" / "Resources" / "backend" / "fixitlab-backend"
        self.assertNotEqual(swap(self.dir / "New.app").returncode, 0)  # no engine: rename instead
        engine.parent.mkdir(parents=True)
        engine.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        engine.chmod(0o755)
        done = swap(self.dir / "New.app")
        self.assertEqual(done.stdout.split(), ["-I", "-B", "-c", "CODE", str(self.dir / "New.app"), "/the/target"])

    @unittest.skipUnless(sys.platform == "darwin", "renamex_np is macOS")
    def test_the_swap_exchanges_two_folders_in_one_step(self):
        a, b = self.dir / "a.app", self.dir / "b.app"
        for folder in (a, b):
            folder.mkdir()
            (folder / folder.name).write_text("x")
        subprocess.run([sys.executable, "-I", "-B", "-c", self_update._SWAP_CODE, str(a), str(b)], check=True,
                       timeout=30)
        self.assertTrue((a / "b.app").exists() and (b / "a.app").exists())

    def test_nothing_is_restored_when_the_new_version_cannot_be_moved_aside(self):
        # A `mv` that refuses to move the installed version aside.
        helper = self_update._POSIX_HELPER.replace(
            "say() {", 'mv() { case "$2" in *.failed) return 1;; esac; command mv "$@"; }\nsay() {')
        done, target, db = self._update(starts=False, helper=helper)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("echo 2.0.0", target.read_text())
        self.assertEqual(db.read_text(), "migrated by the new version")
        self.assertTrue(Path(str(target) + ".previous").exists())

    def test_a_version_that_does_not_start_is_rolled_back(self):
        done, target, db = self._update(starts=False)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("echo 1.0.0", target.read_text())
        self.assertEqual(db.read_text(), "before")
        self.assertEqual((self.dir / "failed").read_text().strip(), "2.0.0")
        self.assertEqual((self.dir / "ran").read_text().split(), ["2.0.0", "1.0.0"])
