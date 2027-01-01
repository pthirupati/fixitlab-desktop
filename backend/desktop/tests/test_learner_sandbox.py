"""Learner code on macOS cannot read the home folder, write outside temp, or leave the machine."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.labs import code_exec
from common import learner_sandbox


@unittest.skipUnless(sys.platform == "darwin" and learner_sandbox.available(), "needs macOS sandbox-exec")
@override_settings(LEARNER_CODE_SANDBOX=True)
class SandboxTests(SimpleTestCase):
    def _run(self, code, interpreter=None):
        with tempfile.TemporaryDirectory() as tmp:
            return code_exec._run_program(interpreter or [sys.executable, "-I", "-B", "-c", code], tmp, 30)

    def test_ordinary_code_and_temp_files_work(self):
        rc, out, err, _ = self._run(
            "import json, sqlite3, decimal, pathlib\n"
            "pathlib.Path('a.txt').write_text('ok'); print(pathlib.Path('a.txt').read_text())")
        self.assertEqual((rc, out), (0, "ok\n"), err)

    def test_it_can_neither_connect_to_this_machine_nor_listen(self):
        import socket

        with socket.create_server(("127.0.0.1", 0)) as server:
            port = server.getsockname()[1]
            rc, out, err, _ = self._run(
                f"import socket; socket.create_connection(('127.0.0.1', {port}), 5); print('connected')")
        self.assertNotEqual(rc, 0, out)
        self.assertIn("PermissionError", err)
        for address in ("0.0.0.0", "127.0.0.1"):
            rc, out, err, _ = self._run(f"import socket; s = socket.socket(); s.bind(({address!r}, 0)); s.listen()")
            self.assertNotEqual(rc, 0, address)
            self.assertIn("PermissionError", err, address)

    def test_temporary_files_work_but_other_applications_files_are_closed(self):
        with tempfile.NamedTemporaryFile(prefix="other-app-", mode="w") as other:  # the user's temporary folder
            other.write("s3cret")
            other.flush()
            for code in (f"print(open({other.name!r}).read())", f"open({other.name!r}, 'a').write('x')"):
                rc, out, err, _ = self._run(code)
                self.assertNotEqual(rc, 0, code)
                self.assertNotIn("s3cret", out)
        rc, out, err, _ = self._run(
            "import tempfile\n"
            "with tempfile.NamedTemporaryFile('w+') as f:\n    f.write('ok'); f.seek(0); print(f.read())")
        self.assertEqual((rc, out), (0, "ok\n"), err)
        rc, out, err, _ = self._sh(
            'f=$(mktemp) && d=$(mktemp -d) && echo ok > "$f" && cp "$f" "$d/x" && cat "$d/x" && rm -r "$d" "$f"\n'
            'cat <<EOF\nheredoc\nEOF\n'
            'echo tmp > /tmp/fxl-$$ && cat /tmp/fxl-$$ && rm /tmp/fxl-$$')
        self.assertEqual((rc, out), (0, "ok\nheredoc\ntmp\n"), err)

    def test_background_jobs_in_their_own_process_group_are_killed(self):
        rc, out, err, _ = self._sh("set -m; (sleep 30) >/dev/null 2>&1 & echo $!")
        self.assertEqual(rc, 0, err)
        time.sleep(0.5)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(out.strip()), 0)

    def test_home_files_cannot_be_read_or_written(self):
        with tempfile.NamedTemporaryFile(dir=Path.home(), prefix=".fxl-sandbox-test-", mode="w") as secret:
            secret.write("s3cret")
            secret.flush()
            for code in (f"print(open({secret.name!r}).read())", f"open({secret.name!r}, 'a').write('x')",
                         f"import os; os.remove({secret.name!r})",
                         f"import os; print(os.listdir({str(Path.home())!r}))"):
                rc, out, err, _ = self._run(code)
                self.assertNotEqual(rc, 0, code)
                self.assertNotIn("s3cret", out)
                self.assertIn("PermissionError", err, code)

    def test_no_internet(self):
        rc, _, err, _ = self._run("import socket; socket.create_connection(('1.1.1.1', 443), 5)")
        self.assertNotEqual(rc, 0)
        self.assertIn("PermissionError", err)

    def _sh(self, script):
        # As the shell-script labs run: no per-user process cap (it counts the whole desktop session).
        with tempfile.TemporaryDirectory() as tmp:
            return code_exec._run_program(["/bin/bash", "-c", script], tmp, 30,
                                          limit_processes=False, limit_address_space=False)

    def test_launch_services_cannot_start_an_unsandboxed_app(self):
        marker = Path.home() / f".fxl-sandbox-escape-{os.getpid()}"
        self.addCleanup(marker.unlink, missing_ok=True)
        rc, out, err, _ = self._sh(
            "mkdir -p P.app/Contents/MacOS && "
            f"printf '#!/bin/sh\\ntouch {marker}\\n' > P.app/Contents/MacOS/P && chmod +x P.app/Contents/MacOS/P && "
            "open -g ./P.app; echo open=$?; sleep 3")
        self.assertIn("open=1", out, err)
        self.assertFalse(marker.exists(), "code run through /usr/bin/open escaped the sandbox")

    def test_preferences_cannot_be_written(self):
        domain = f"com.fixitlab.sandboxtest{os.getpid()}"
        self.addCleanup(subprocess.run, ["defaults", "delete", domain], capture_output=True)
        _, out, err, _ = self._sh(f"defaults write {domain} k v; echo rc=$?")
        self.assertNotIn("rc=0", out, err)
        self.assertNotEqual(subprocess.run(["defaults", "read", domain], capture_output=True).returncode, 0)

    def test_no_launchd_jobs_schedulers_or_clipboard(self):
        label = f"com.fixitlab.sandboxtest{os.getpid()}"
        self.addCleanup(subprocess.run, ["launchctl", "remove", label], capture_output=True)
        # Only listing for the schedulers: a failing sandbox must not change the owner's schedule.
        _, out, err, _ = self._sh(
            f"launchctl submit -l {label} -- /usr/bin/true; echo launchctl=$?; crontab -l; echo crontab=$?; "
            "atq; echo atq=$?; pbpaste >/dev/null; echo pbpaste=$?")
        for name in ("launchctl", "crontab", "atq", "pbpaste"):
            self.assertIn(f"{name}=", out, err)
            self.assertNotIn(f"{name}=0\n", out, err)

    def test_other_processes_cannot_be_inspected_or_signalled(self):
        # A non-system binary: the kernel hides system binaries' environment anyway.
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                 env={**os.environ, "FXL_TEST_TOKEN": "tok-5c1e"})
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        read_env = (
            "import ctypes\n"
            "libc = ctypes.CDLL(None)\n"
            f"mib = (ctypes.c_int * 3)(1, 49, {other.pid}); size = ctypes.c_size_t(1 << 18)\n"
            "buf = ctypes.create_string_buffer(size.value)\n"
            "libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0)\n"
            "print('LEAK' if b'tok-5c1e' in buf.raw else 'hidden')")
        with override_settings(LEARNER_CODE_SANDBOX=False):
            self.assertEqual(self._run(read_env)[1], "LEAK\n", "probe no longer reads environments")
        _, out, err, _ = self._run(read_env)
        self.assertEqual(out, "hidden\n", err)
        _, out, err, _ = self._sh(f"kill {other.pid}; echo rc=$?")
        self.assertIn("rc=1", out, err)
        self.assertIsNone(other.poll())

    def test_scripts_can_still_manage_their_own_children(self):
        rc, out, err, _ = self._sh("sleep 30 & p=$!; kill $p && echo killed; id -un >/dev/null && echo user")
        self.assertEqual((rc, out), (0, "killed\nuser\n"), err)

    def test_app_data_folder_is_closed_even_outside_the_home_folder(self):
        with tempfile.TemporaryDirectory() as data:
            Path(data, "db.sqlite3").write_text("private")
            with mock.patch.dict(os.environ, {"FIXITLAB_DATA_DIR": data}):
                _, out, err, _ = self._run(f"print(open({data + '/db.sqlite3'!r}).read())")
        self.assertNotIn("private", out)
        self.assertIn("PermissionError", err)

    def test_javascript_runs(self):
        node = code_exec._node_binary()
        if not node:
            self.skipTest("no node")
        rc, out, err, _ = self._run("", [node, "-e", "console.log(6 * 7)"])
        self.assertEqual((rc, out), (0, "42\n"), err)
