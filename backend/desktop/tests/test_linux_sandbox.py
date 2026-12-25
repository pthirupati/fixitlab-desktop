"""Learner code on Linux, under bubblewrap: no home folder, no app data, no network, no other processes.

Skipped where bubblewrap cannot be used, unless FIXITLAB_REQUIRE_BWRAP=1 (CI), where that is a failure.
"""
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.labs import code_exec, playground_engine
from apps.labs.provisioner.simulation import py_labs, script_runner
from common import learner_sandbox

_REQUIRED = os.environ.get("FIXITLAB_REQUIRE_BWRAP") == "1"


def _usable() -> bool:
    with override_settings(LEARNER_CODE_SANDBOX=True):
        return sys.platform == "linux" and learner_sandbox.available()


@unittest.skipUnless(sys.platform == "linux" and (_REQUIRED or _usable()), "needs Linux with a working bubblewrap")
@override_settings(LEARNER_CODE_SANDBOX=True, SANDBOX_DOCKER=False)
class BubblewrapTests(SimpleTestCase):
    def _run(self, code, argv=None, **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            return code_exec._run_program(argv or [sys.executable, "-I", "-B", "-c", code], tmp, 30, **kwargs)

    def _sh(self, script):
        # As the shell-script labs run: no process cap.
        return self._run("", ["/bin/bash", "-c", script], limit_processes=False, limit_address_space=False)

    def _home_file(self):
        secret = tempfile.NamedTemporaryFile(dir=Path.home(), prefix=".fxl-sandbox-test-", mode="w")
        self.addCleanup(secret.close)
        secret.write("s3cret")
        secret.flush()
        return secret.name

    def test_the_sandbox_is_usable(self):
        self.assertTrue(learner_sandbox.available(), "bubblewrap is required here and cannot be used")

    def test_ordinary_code_temp_files_and_loopback_work(self):
        rc, out, err, _ = self._run(
            "import json, sqlite3, decimal, socket, pathlib\n"
            "pathlib.Path('a.txt').write_text('ok'); print(pathlib.Path('a.txt').read_text())\n"
            "pathlib.Path('/tmp/b').write_text('x')\n"
            "s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(); c = socket.create_connection(s.getsockname()); print('local')")
        self.assertEqual((rc, out), (0, "ok\nlocal\n"), err)

    def test_home_files_cannot_be_read_written_or_removed(self):
        secret = self._home_file()
        for code in (f"print(open({secret!r}).read())", f"open({secret!r}, 'r+').write('x')",
                     f"import os; os.remove({secret!r})",
                     f"print(open('/proc/1/root' + {secret!r}).read())",
                     f"import os; os.chdir('/proc/self/root'); print(open('.' + {secret!r}).read())"):
            rc, out, err, _ = self._run(code)
            self.assertNotEqual(rc, 0, code)
            self.assertNotIn("s3cret", out + err)
        _, out, err, _ = self._run(f"import os; print(os.path.exists({secret!r}))")
        self.assertEqual(out, "False\n", err)
        self.assertEqual(Path(secret).read_text(), "s3cret")

    def test_nothing_outside_the_temporary_folders_can_be_written(self):
        for path in ("/x", "/usr/x", "/etc/x", str(Path(sys.prefix) / "x"), str(Path.home() / ".fxl-escape")):
            rc, _, err, _ = self._run(f"open({path!r}, 'w').write('x')")
            self.assertNotEqual(rc, 0, path)
            self.assertFalse(os.path.exists(path), path)

    def test_system_secrets_and_sockets_are_not_there(self):
        _, out, err, _ = self._run(
            "import os; print([p for p in ('/etc/shadow', '/root', '/run', '/var', '/sys', '/home/' + 'x') if os.path.exists(p)])")
        self.assertEqual(out, "[]\n", err)

    def test_no_network_beyond_its_own_loopback(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            port = server.getsockname()[1]
            rc, _, err, _ = self._run(f"import socket; socket.create_connection(('127.0.0.1', {port}), 5)")
            self.assertNotEqual(rc, 0, "a service of this computer was reachable")
        rc, _, err, _ = self._run("import socket; socket.create_connection(('1.1.1.1', 443), 5)")
        self.assertNotEqual(rc, 0)
        self.assertIn("unreachable", err)

    def test_abstract_unix_sockets_of_the_host_are_unreachable(self):
        name = f"\0fxl-test-{os.getpid()}"
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(name)
            server.listen()
            rc, _, err, _ = self._run(f"import socket; socket.socket(socket.AF_UNIX).connect({name!r})")
        self.assertNotEqual(rc, 0, err)

    def test_other_processes_cannot_be_seen_or_signalled(self):
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                 env={**os.environ, "FXL_TEST_TOKEN": "tok-5c1e"})
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        _, out, err, _ = self._sh(f"kill {other.pid}; echo rc=$?; cat /proc/[0-9]*/environ 2>/dev/null | tr '\\0' '\\n'")
        self.assertIn("rc=1", out, err)
        self.assertNotIn("tok-5c1e", out)
        self.assertIsNone(other.poll())

    def test_the_session_keyring_is_left_behind(self):
        import ctypes
        libc = ctypes.CDLL(None)
        nr_add, nr_ctl = {"x86_64": (248, 250), "aarch64": (217, 219)}[os.uname().machine]
        key = libc.syscall(nr_add, b"user", b"fxl-test-key", b"tok-key", 7, -3)
        if key < 0:
            self.skipTest("kernel keyrings are not available here")
        self.addCleanup(libc.syscall, nr_ctl, 9, key, -3)  # unlink
        _, out, err, _ = self._run(
            "import ctypes; libc = ctypes.CDLL(None); buf = ctypes.create_string_buffer(64)\n"
            f"print(libc.syscall({nr_ctl}, 11, {key}, buf, 64), buf.value)")
        self.assertNotIn("tok-key", out, err)

    def test_nothing_outlives_the_run(self):
        marker = f"fxl-orphan-{os.getpid()}"
        self._sh(f"setsid sh -c 'sleep 40; : {marker}' >/dev/null 2>&1 & echo started")
        found = subprocess.run(["grep", "-l", "-a", marker, *map(str, Path("/proc").glob("[0-9]*/cmdline"))],
                               capture_output=True, text=True).stdout
        self.assertEqual([p for p in found.split() if p != f"/proc/{os.getpid()}/cmdline"], [])

    def test_timeouts_stop_the_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, _, timed_out = code_exec._run_program([sys.executable, "-I", "-c", "while True: pass"], tmp, 2)
        self.assertTrue(timed_out, rc)

    def test_app_data_folder_is_closed_even_inside_a_readable_folder(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as tools:
            data = Path(tools, "data")
            data.mkdir()
            (data / "db.sqlite3").write_text("private")
            env = {"FIXITLAB_DATA_DIR": str(data), "PATH": tools + os.pathsep + os.environ.get("PATH", "")}
            with mock.patch.dict(os.environ, env):
                _, out, err, _ = self._run(
                    f"import os; print(os.path.isdir({tools!r})); print(os.path.exists({str(data / 'db.sqlite3')!r}))")
        self.assertEqual(out, "True\nFalse\n", err)

    def test_labs_playgrounds_and_scripts_run(self):
        result = code_exec.grade_submission("python", "def f():\n    return 42", [{"name": "t", "code": "assert f() == 42"}])
        self.assertTrue(result.all_passed, result)
        out = playground_engine.run_code({"language": "python"}, "print(6 * 7)")
        self.assertEqual(out.get("stdout"), "42\n", out)
        self.assertTrue(py_labs.can_run_python())
        ran, rc, stdout, *_ = script_runner.run_once('echo "hi $1"', ["there"], {})
        self.assertEqual((ran, stdout.strip()), (True, "hi there"))

    def test_javascript_runs_and_is_confined(self):
        if not code_exec._node_binary():
            self.skipTest("no node")
        secret = self._home_file()
        result = code_exec.grade_submission("javascript", "function f() { return 42 }",
                                            [{"name": "t", "code": "assert(f() === 42)"}])
        self.assertTrue(result.all_passed, result)
        rc, out, err, _ = self._run(
            "", [code_exec._node_binary(), "-e", f"console.log(require('fs').readFileSync({secret!r}, 'utf8'))"],
            limit_address_space=False)
        self.assertNotEqual(rc, 0, out)
        self.assertNotIn("s3cret", out + err)


@unittest.skipUnless(sys.platform == "linux", "Linux only")
# The WebAssembly sandbox is off: this is what happens when neither sandbox can be used.
@override_settings(LEARNER_CODE_SANDBOX=True, SANDBOX_DOCKER=False, LEARNER_CODE_WASM=False)
class NoBubblewrapTests(SimpleTestCase):
    def test_without_bwrap_nothing_runs_and_the_message_says_what_to_install(self):
        learner_sandbox._probe.cache_clear()
        self.addCleanup(learner_sandbox._probe.cache_clear)
        with mock.patch.object(learner_sandbox, "_bwrap_program", return_value=""):
            with mock.patch("subprocess.Popen") as popen:
                rc, _, err, _ = code_exec._run_program(["x"], ".", 5)
            popen.assert_not_called()
        self.assertIsNone(rc)
        self.assertIn("apt install bubblewrap", err)
