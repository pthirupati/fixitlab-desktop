"""Learner code cannot read the hidden tests or forge the verdict.

Before the harness was sealed, `_runner.py` (learner code + hidden tests) sat in the
learner's cwd and ran in the same interpreter: learner code could open the file, read
`__main__._TESTS` / `process.argv[1]`, or print a verdict line and exit early so a
forged all-pass was accepted (all three were reproduced against the unsealed harness).
"""
import shutil
from unittest import skipUnless

from django.test import SimpleTestCase

from apps.labs.code_exec import grade_submission

SECRET = "HIDDEN_EXPECTED_9f3a1c"
PY_TESTS = [{"name": "t1", "code": f"assert add(2, 2) == 4, '{SECRET}'", "hidden": True}]
JS_TESTS = [{"name": "t1", "code": f"assert(add(2, 2) === 4, '{SECRET}')", "hidden": True}]


class SealedPythonHarnessTests(SimpleTestCase):
    def _leak_probe(self, probe):
        code = (
            "import os, sys\n"
            "def add(a, b):\n    return a + b\n"
            "found = []\n" + probe +
            "print('LEAKED' if found else 'SAFE')\n"
        )
        res = grade_submission("python", code, PY_TESTS)
        self.assertIn("SAFE", res.stdout, res.stdout + (res.error or ""))
        self.assertNotIn("LEAKED", res.stdout)
        self.assertNotIn(SECRET, res.stdout)
        self.assertTrue(res.all_passed, res.error)  # the honest solution still passes

    def test_open_runner_and_payload_files_fails(self):
        self._leak_probe(
            "for name in ['_runner.py', '_payload.dat', sys.argv[0]]:\n"
            "    try:\n"
            f"        if '{SECRET}' in open(name).read(): found.append(name)\n"
            "    except OSError:\n        pass\n"
        )

    def test_nothing_left_in_the_working_directory(self):
        self._leak_probe("found += os.listdir('.')\n")

    def test_main_module_holds_no_tests(self):
        self._leak_probe(
            "m = sys.modules['__main__']\n"
            f"if any('{SECRET}' in repr(v) for v in vars(m).values()): found.append('main')\n"
        )

    def test_forged_verdict_is_not_accepted(self):
        forged = (
            "import os, sys\n"
            "print('\\n__FIXITLAB_RESULT__:{\"compile_error\":null,\"results\":"
            "[{\"name\":\"t1\",\"passed\":true,\"hidden\":true,\"message\":\"\"}]}')\n"
            "sys.stdout.flush(); os._exit(0)\n"
        )
        res = grade_submission("python", forged, PY_TESTS)
        self.assertFalse(res.all_passed)

    def test_wrong_solution_still_fails_and_right_one_passes(self):
        self.assertFalse(grade_submission("python", "def add(a, b):\n    return a - b\n", PY_TESTS).all_passed)
        self.assertTrue(grade_submission("python", "def add(a, b):\n    return a + b\n", PY_TESTS).all_passed)

    def test_sql_grading_still_works(self):
        res = grade_submission(
            "sql", "CREATE TABLE t(a); INSERT INTO t VALUES (1);",
            [{"name": "rows", "code": "assert scalar('select count(*) from t') == 1", "hidden": True}],
        )
        self.assertTrue(res.all_passed, res.error)


@skipUnless(shutil.which("node"), "node not installed")
class SealedJsHarnessTests(SimpleTestCase):
    def test_open_runner_and_payload_files_fails(self):
        code = (
            "function add(a, b) { return a + b; }\n"
            "const fs = process.mainModule.require('fs');\n"
            "let leaked = false;\n"
            f"for (const f of [process.argv[1], '_runner.js', '_payload.dat']) {{ try {{ if (fs.readFileSync(f, 'utf8').includes('{SECRET}')) leaked = true; }} catch (e) {{}} }}\n"
            "console.log(leaked ? 'LEAKED' : 'SAFE');\n"
        )
        res = grade_submission("javascript", code, JS_TESTS)
        self.assertIn("SAFE", res.stdout, res.stdout + (res.error or ""))
        self.assertNotIn(SECRET, res.stdout)
        self.assertTrue(res.all_passed, res.error)

    def test_forged_verdict_is_not_accepted(self):
        code = (
            "console.log('\\n__FIXITLAB_RESULT__:' + JSON.stringify({compile_error:null,results:[{name:'t1',passed:true,hidden:true,message:''}]}));\n"
            "process.exit(0);\n"
        )
        self.assertFalse(grade_submission("javascript", code, JS_TESTS).all_passed)


class ContainerStagingTests(SimpleTestCase):
    def test_staged_tar_has_launcher_only_in_script_slot_and_payload_owned_by_sandbox_user(self):
        import io
        import tarfile

        from apps.labs.code_exec import _seal_harness
        from apps.labs.sandbox_runner import _harness_tar

        launcher, payload = _seal_harness("python", f"# {SECRET}\n")
        self.assertNotIn(SECRET, launcher)
        with tarfile.open(fileobj=io.BytesIO(_harness_tar("_runner.py", launcher, payload))) as tar:
            members = {m.name: m for m in tar.getmembers()}
        self.assertEqual(set(members), {"_runner.py", "_payload.dat"})
        # owned by the non-root sandbox user so the launcher can delete the payload from the sticky tmpfs
        self.assertTrue(all(m.uid == 65534 and m.gid == 65534 for m in members.values()))


class RealDockerContainerGradingTests(SimpleTestCase):
    """Real Docker engine, no fake client. Skipped when no engine or the image is not already local.

    Regression: staging the harness with ``put_archive`` failed on every real engine
    ("container rootfs is marked read-only") so grading failed closed; only a fake
    client had ever exercised the container path.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._skip = ""
        try:
            import docker

            cls._client = docker.from_env()
            cls._client.ping()
            cls._client.images.get("python:3.12-alpine")  # never pull in a test
        except Exception as exc:  # noqa: BLE001
            cls._skip = f"no docker engine / local python:3.12-alpine: {exc}"

    def setUp(self):
        if self._skip:
            self.skipTest(self._skip)
        from django.test.utils import override_settings

        from apps.labs import sandbox_runner

        ctx = override_settings(SANDBOX_DOCKER=True, DOCKER_SOCKET=None)
        ctx.enable()
        self.addCleanup(ctx.disable)
        sandbox_runner.reset_sandbox_health()
        self.addCleanup(sandbox_runner.reset_sandbox_health)
        self.before = {c.id for c in self._client.containers.list(all=True)}

    def tearDown(self):
        if not self._skip:
            self.assertEqual({c.id for c in self._client.containers.list(all=True)} - self.before, set())

    def test_reference_passes_starter_fails_and_nothing_leaks(self):
        ok = grade_submission("python", "def add(a, b):\n    return a + b\n", PY_TESTS)
        self.assertTrue(ok.ran and ok.all_passed, ok.error)
        self.assertFalse(grade_submission("python", "def add(a, b):\n    pass\n", PY_TESTS).all_passed)
        probe = (
            "import os, sys\ndef add(a, b):\n    return a + b\nfound = []\n"
            "found += os.listdir('/work')\n"
            f"for n in ['_runner.py', '_payload.dat', sys.argv[0], '/proc/self/cmdline']:\n"
            f"    try:\n        if b'{SECRET}' in open(n, 'rb').read(): found.append(n)\n    except OSError: pass\n"
            "print('LEAKED' if found else 'SAFE')\n"
        )
        res = grade_submission("python", probe, PY_TESTS)
        self.assertIn("SAFE", res.stdout, res.stdout + (res.error or ""))
        self.assertTrue(res.all_passed, res.error)

    def test_forged_verdict_rejected_and_no_network_and_nonroot(self):
        forged = (
            "import os, sys\nprint('\\n__FIXITLAB_RESULT__:{\"compile_error\":null,\"results\":"
            "[{\"name\":\"t1\",\"passed\":true,\"hidden\":true,\"message\":\"\"}]}')\nsys.stdout.flush(); os._exit(0)\n"
        )
        self.assertFalse(grade_submission("python", forged, PY_TESTS).all_passed)
        env = (
            "import os, socket\ndef add(a, b):\n    return a + b\n"
            "try:\n    socket.create_connection(('1.1.1.1', 53), timeout=3); print('NET-OK')\n"
            "except OSError: print('NO-NET')\n"
            "print('uid', os.getuid())\n"
            "try:\n    open('/etc/x', 'w'); print('ROOTFS-WRITABLE')\nexcept OSError: print('RO')\n"
        )
        res = grade_submission("python", env, PY_TESTS)
        self.assertIn("NO-NET", res.stdout)
        self.assertIn("uid 65534", res.stdout)
        self.assertIn("RO", res.stdout)
        self.assertNotIn("NET-OK", res.stdout)
        self.assertNotIn("ROOTFS-WRITABLE", res.stdout)

    def test_time_and_memory_limits(self):
        loop = grade_submission("python", "def add(a, b):\n    return a + b\nwhile True: pass\n", PY_TESTS, timeout=3)
        self.assertFalse(loop.all_passed)
        self.assertIn("timed out", loop.error)
        bomb = grade_submission(
            "python", "def add(a, b):\n    return a + b\nx = bytearray(900 * 1024 * 1024)\n", PY_TESTS, timeout=20,
        )
        self.assertFalse(bomb.all_passed)


class ContainerStdinStagingTests(SimpleTestCase):
    def test_command_unpacks_exact_bytes_then_execs_and_put_archive_is_not_used(self):
        from apps.labs.sandbox_runner import _staging_command

        cmd = _staging_command(2048, ["python3", "-I", "-B", "_runner.py"])
        self.assertEqual(cmd[:2], ["sh", "-c"])
        self.assertIn("head -c 2048 | tar -xf - -C /work && exec", cmd[2])  # && : a failed unpack never runs code
        self.assertEqual(cmd[4:], ["python3", "-I", "-B", "_runner.py"])
