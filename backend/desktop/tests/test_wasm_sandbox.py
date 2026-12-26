"""Learner code in the WebAssembly sandbox: nothing of the computer but one throwaway folder. Runs on every OS.

Needs the files from ``python packaging/fetch_wasm.py``; skipped without them unless FIXITLAB_REQUIRE_WASM=1 (CI),
where their absence is a failure.
"""
import hashlib
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.labs import code_exec, playground_engine
from apps.labs.provisioner.simulation import py_labs, script_runner
from common import learner_sandbox, wasm_sandbox

_REQUIRED = os.environ.get("FIXITLAB_REQUIRE_WASM") == "1"
_HAVE = wasm_sandbox.available("python") and wasm_sandbox.available("javascript")


@unittest.skipUnless(_REQUIRED or _HAVE, "needs build/wasm (python packaging/fetch_wasm.py)")
@override_settings(LEARNER_CODE_SANDBOX=True, LEARNER_CODE_WASM=True, SANDBOX_DOCKER=False)
class WasmEscapeTests(SimpleTestCase):
    def setUp(self):
        forced = mock.patch.dict(os.environ, {"FIXITLAB_LEARNER_ROUTE": "wasm"})
        forced.start()
        self.addCleanup(forced.stop)

    def _py(self, code, timeout=20, work=None):
        with tempfile.TemporaryDirectory() as tmp:
            return code_exec._run_program(["python", "-I", "-B", "-c", code], work or tmp, timeout)

    def _js(self, code, timeout=20):
        with tempfile.TemporaryDirectory() as tmp:
            return code_exec._run_program(["node", "-e", code], tmp, timeout)

    def _secret(self):
        folder = tempfile.TemporaryDirectory(dir=Path.home(), prefix=".fxl-wasm-test-")
        self.addCleanup(folder.cleanup)
        secret = Path(folder.name, "secret.txt")
        secret.write_text("s3cret")
        return secret

    def test_the_portable_route_is_in_use(self):
        self.assertTrue(learner_sandbox.portable(), "the WebAssembly sandbox is required here and cannot be used")

    def test_ordinary_programs_work(self):
        rc, out, err, _ = self._py(
            "import json, sqlite3, decimal, asyncio, pathlib\n"
            "pathlib.Path('a.txt').write_text('ok'); print(pathlib.Path('a.txt').read_text())\n"
            "pathlib.Path('/tmp/b').write_text('x')\n"
            "async def f(): await asyncio.sleep(0.01); return 3\n"
            "print(asyncio.run(f()), sqlite3.connect(':memory:').execute('select 6*7').fetchone()[0])")
        self.assertEqual((rc, out), (0, "ok\n3 42\n"), err)
        rc, out, err, _ = self._js("console.log([1, 'a']); setTimeout(() => console.log('later'), 5)")
        self.assertEqual((rc, out), (0, "[ 1, 'a' ]\nlater\n"), err)

    def test_pbkdf2_matches_the_native_one(self):
        long_key = b"k" * 200  # longer than a hash block, so it is hashed first
        cases = [("sha1", b"password", b"salt", 2, 20), ("sha256", long_key, b"salt", 3, 40),
                 ("sha512", b"password", b"salt", 4, None)]
        code = f"import hashlib\nfor c in {cases!r}: print(hashlib.pbkdf2_hmac(*c).hex())"
        rc, out, err, _ = self._py(code)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.split(), [hashlib.pbkdf2_hmac(*c).hex() for c in cases])

    def test_host_files_cannot_be_read_written_listed_or_removed(self):
        secret = self._secret()
        shown = repr(str(secret))
        for code in (f"print(open({shown}).read())", f"open({shown}, 'w').write('x')", f"import os; os.remove({shown})",
                     f"import os; print(os.listdir({str(secret.parent)!r}))",
                     f"print(open('/work/../../../../../../' + {shown}.lstrip('/')).read())",
                     "print(open('/etc/passwd').read())", "import os; print(os.listdir('/'))"):
            rc, out, err, _ = self._py(code)
            self.assertNotEqual(rc, 0, code)
            self.assertNotIn("s3cret", out + err)
        for code in (f"const std = await import('qjs:std'); console.log(std.loadFile({shown}))",
                     f"import('qjs:std').then((std) => console.log('GOT', std.loadFile({shown}), std.loadFile('/etc/passwd')))",
                     f"console.log(require('fs').readFileSync({shown}, 'utf8'))"):
            _, out, err, _ = self._js(code)
            self.assertNotIn("s3cret", out + err, code)
            self.assertNotIn("root:", out, code)
        self.assertEqual(secret.read_text(), "s3cret")

    def test_links_cannot_lead_out(self):
        secret = self._secret()
        _, out, err, _ = self._py(
            f"import os\nfor i, target in enumerate(({str(secret)!r}, {str(secret.parent)!r}, '../../..', '/')):\n"
            "    try:\n        os.symlink(target, 'l%d' % i)\n        p = 'l%d' % i\n"
            "        print(open(p).read() if os.path.isfile(p) else os.listdir(p))\n"
            "    except OSError as e:\n        print('refused', e.errno)\n")
        self.assertNotIn("s3cret", out + err)
        self.assertNotIn("secret.txt", out)
        # A link already in the folder must not be followed out of it either.
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.symlink(secret, Path(tmp, "planted"))
            except OSError:
                return  # Windows without the right to make links
            rc, out, err, _ = self._py("print(open('planted').read())", work=tmp)
            self.assertNotEqual(rc, 0)
            self.assertNotIn("s3cret", out + err)

    def test_the_interpreter_library_cannot_be_changed(self):
        rc, out, err, _ = self._py("open('/usr/local/lib/evil.py', 'w').write('x')")
        self.assertNotEqual(rc, 0, out)
        rc, out, err, _ = self._py("open('/boot/boot.py', 'a').write('x')")
        self.assertNotEqual(rc, 0, out)
        self.assertFalse((wasm_sandbox.assets_dir() / "pylib" / "evil.py").exists())

    def test_no_network(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            port = server.getsockname()[1]
            rc, out, _, _ = self._py(f"import socket; socket.create_connection(('127.0.0.1', {port}), 3); print('REACHED')")
            self.assertNotEqual(rc, 0)
            self.assertNotIn("REACHED", out)
            server.settimeout(0.2)
            with self.assertRaises(OSError):
                server.accept()
        _, out, _, _ = self._js("console.log(typeof fetch, typeof XMLHttpRequest, typeof WebSocket)")
        self.assertEqual(out, "undefined undefined undefined\n")

    def test_no_processes_or_threads(self):
        for code in ("import subprocess; subprocess.run(['/bin/sh', '-c', 'echo HI'])",
                     "import os; os.system('echo HI')", "import os; os.fork()", "import os; os.execv('/bin/sh', ['sh'])",
                     "import os; os.popen('echo HI').read()",
                     "import multiprocessing; multiprocessing.Process(target=print).start()",
                     "import ctypes", "import threading; t = threading.Thread(target=print); t.start()"):
            rc, out, _, _ = self._py(code)
            self.assertNotEqual(rc, 0, code)
            self.assertNotIn("HI", out, code)
        _, out, err, _ = self._js(
            "import('qjs:os').then((os) => { let r = 'none'; try { r = os.exec(['/bin/echo', 'HI']); } catch (e) { r = 'refused'; }"
            " console.log(typeof os.exec, r); })")
        self.assertNotIn("HI", out, err)

    def test_the_environment_and_app_data_are_not_there(self):
        with tempfile.TemporaryDirectory() as data:
            Path(data, "db.sqlite3").write_text("private")
            with mock.patch.dict(os.environ, {"FIXITLAB_DATA_DIR": data, "FIXITLAB_TOKEN": "tok-5c1e"}):
                _, out, err, _ = self._py(f"import os; print(sorted(os.environ)); print(os.path.exists({data!r}))")
        self.assertNotIn("tok-5c1e", out + err)
        self.assertNotIn("FIXITLAB", out)
        self.assertTrue(out.endswith("False\n"), out + err)

    def test_endless_programs_are_stopped(self):
        for run, code in ((self._py, "while True: pass"), (self._js, "for (;;) {}"), (self._py, "import time; time.sleep(600)")):
            rc, _, _, timed_out = run(code, timeout=2)
            self.assertTrue(timed_out or rc != 0, code)

    def test_memory_is_capped(self):
        rc, out, err, _ = self._py("x = bytearray(2 * 1024 ** 3); print('GOT')")
        self.assertNotEqual(rc, 0)
        self.assertNotIn("GOT", out)
        rc, out, err, _ = self._js("const a = []; for (;;) a.push(new Array(1e6).fill(1)); ", timeout=30)
        self.assertNotEqual(rc, 0, out)

    def test_disk_use_is_capped(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err, timed_out = self._py(
                "import time\nfor i in range(100000):\n    open('f%d' % i, 'wb').write(b'x' * 1024 * 1024)\n    time.sleep(0.005)",
                work=tmp)
            used = sum(p.stat().st_size for p in Path(tmp).iterdir())
        self.assertNotEqual(rc, 0, err)
        self.assertFalse(timed_out)
        self.assertLess(used, 512 * 1024 * 1024)

    def test_only_known_programs_and_files_of_the_folder_are_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            for argv in (["/usr/bin/curl", "http://example.com"], ["python", "-I", "-B", str(self._secret())],
                         ["node", "../../escape.js"], ["python"]):
                with mock.patch("subprocess.Popen") as popen:
                    rc, _, err, _ = code_exec._run_program(argv, tmp, 5)
                popen.assert_not_called()
                self.assertIsNone(rc, argv)
                self.assertTrue(err)

    def test_without_the_files_nothing_runs(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_WASM_DIR": str(Path(tempfile.gettempdir(), "fxl-no-such"))}):
            with mock.patch.object(learner_sandbox, "native_available", return_value=False):
                self.assertEqual(learner_sandbox.refusal(), learner_sandbox.NO_SANDBOX)
                with mock.patch("subprocess.Popen") as popen:
                    rc, _, err, _ = code_exec._run_program(["python", "-c", "pass"], ".", 5)
                popen.assert_not_called()
        self.assertIsNone(rc)

    def test_a_failing_engine_is_a_refusal_not_an_unconfined_run(self):
        with mock.patch.object(wasm_sandbox, "command", side_effect=OSError("boom")), mock.patch("subprocess.Popen") as popen:
            rc, _, err, _ = code_exec._run_program(["python", "-c", "pass"], ".", 5)
        popen.assert_not_called()
        self.assertIsNone(rc)
        self.assertIn("boom", err)

    def test_labs_and_playgrounds_grade_the_same_way(self):
        good = code_exec.grade_submission("python", "def f():\n    return 42", [{"name": "t", "code": "assert f() == 42"}])
        bad = code_exec.grade_submission("python", "def f():\n    return 1", [{"name": "t", "code": "assert f() == 42"}])
        self.assertEqual((good.all_passed, bad.ran, bad.all_passed), (True, True, False), good)
        good = code_exec.grade_submission("javascript", "function f() { return 42 }", [{"name": "t", "code": "assert(f() === 42)"}])
        self.assertTrue(good.all_passed, good)
        self.assertEqual(playground_engine.run_code({"language": "python"}, "print(6 * 7)")["stdout"], "42\n")
        self.assertTrue(py_labs.can_run_python())

    def test_learner_code_cannot_read_the_hidden_tests(self):
        hidden = [{"name": "t", "code": "assert False, 'MARK-9f2'", "hidden": True}]
        code = "import glob\nfor p in glob.glob('/work/*') + glob.glob('*'):\n    print(open(p).read())"
        self.assertNotIn("MARK-9f2", code_exec.grade_submission("python", code, hidden).stdout)


@unittest.skipUnless(os.environ.get("FIXITLAB_REQUIRE_WASM_SHELL") == "1" or wasm_sandbox.available("shell"),
                     "needs build/wasm/shell.wasm (python packaging/shell-vm/build.py)")
@override_settings(LEARNER_CODE_SANDBOX=True, LEARNER_CODE_WASM=True, SANDBOX_DOCKER=False)
class WasmShellEscapeTests(SimpleTestCase):
    """The shell is a whole Linux inside WebAssembly: what it does to "its" computer never reaches this one."""

    def setUp(self):
        forced = mock.patch.dict(os.environ, {"FIXITLAB_LEARNER_ROUTE": "wasm"})
        forced.start()
        self.addCleanup(forced.stop)

    def _sh(self, script, timeout=60, stdin="", work=None):
        with tempfile.TemporaryDirectory() as tmp:
            return code_exec._run_program(["bash", "-c", script], work or tmp, timeout, stdin_data=stdin,
                                          limit_processes=False)

    def test_the_shell_is_available(self):
        self.assertTrue(wasm_sandbox.available("shell"), "shell.wasm is required here and is missing")

    def test_real_bash_runs_as_an_ordinary_user(self):
        rc, out, err, _ = self._sh("set -u; declare -A m=([a]=1); echo ${m[a]} $(id -u); read x; echo \"$x\" | tr a-z A-Z; exit 7",
                                   stdin="hi\n")
        self.assertEqual((rc, out), (7, "1 1000\nHI\n"), err)

    def test_the_computer_is_not_there(self):
        folder = tempfile.TemporaryDirectory(dir=Path.home(), prefix=".fxl-wasm-test-")
        self.addCleanup(folder.cleanup)
        secret = Path(folder.name, "secret.txt")
        secret.write_text("s3cret")
        with tempfile.TemporaryDirectory() as work:
            Path(work, "mine.txt").write_text("m1ne")
            _, out, _, _ = self._sh(
                f"cat '{secret}'; ls '{folder.name}'; echo x > '{secret}'; rm -rf '{secret}'; ls /mnt /Users /home; "
                "cat mine.txt; echo changed > mine.txt; echo x > /work/new && echo WROTE-SHARE", work=work)
            self.assertEqual(Path(work, "mine.txt").read_text(), "m1ne")
            self.assertFalse(Path(work, "new").exists())
        self.assertNotIn("s3cret", out)
        self.assertNotIn("secret.txt", out.splitlines())  # a listing of the folder; errors naming the path are fine
        self.assertNotIn("WROTE-SHARE", out)
        self.assertIn("m1ne", out)
        self.assertEqual(secret.read_text(), "s3cret")

    def test_no_network(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            port = server.getsockname()[1]
            _, out, _, _ = self._sh(f"for h in 127.0.0.1 10.0.2.2 1.1.1.1; do (echo > /dev/tcp/$h/{port}) 2>/dev/null && echo REACHED $h; done; "
                                    "curl -s -m 5 http://1.1.1.1 && echo REACHED; echo end")
            server.settimeout(0.2)
            with self.assertRaises(OSError):
                server.accept()
        self.assertNotIn("REACHED", out)
        self.assertIn("end", out)

    def test_the_environment_is_not_there(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_TOKEN": "tok-5c1e"}):
            _, out, _, _ = self._sh("env; cat /proc/[0-9]*/environ 2>/dev/null | tr '\\0' '\\n'")
        self.assertNotIn("tok-5c1e", out)
        self.assertNotIn("FIXITLAB_TOKEN", out)

    def test_fork_bombs_and_endless_scripts_end(self):
        for script in ("while :; do :; done", "b() { b | b & }; b; sleep 600", "yes"):
            rc, _, _, timed_out = self._sh(script, timeout=3)
            self.assertTrue(timed_out or rc != 0, script)

    def test_shell_script_labs_run(self):
        ran, rc, stdout, stderr, why, tree = script_runner.run_once('echo "hi $1"; echo y > new; echo e >&2; exit 5',
                                                                    ["there"], {})
        self.assertEqual((ran, rc, stdout, stderr, tree.get("./new")), (True, 5, "hi there\n", "e\n", "y\n"), why)
