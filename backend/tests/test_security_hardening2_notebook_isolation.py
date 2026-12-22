"""Security hardening pass 2, item 7: defence in depth for the notebook child.

The AST gate already refuses imports/open/getattr in a learner cell. These tests
assume that gate is BYPASSED (a probe script is run directly in the child
interpreter after the lockdown) and prove the runtime layer still refuses network
access, reads outside the interpreter/temp dir, writes outside the temp dir and
process creation. A control run without the lockdown shows each probe is real.
"""
import socket
import sys
import tempfile
import threading
import unittest

from django.test import SimpleTestCase

from apps.labs.code_exec import _run_program
from apps.vmware_sim import datascience_v2_facades as facades


def _run_child(body: str, lockdown: bool) -> tuple:
    prelude = ""
    if lockdown:
        prelude = facades._NOTEBOOK_LOCKDOWN + "\n_lockdown()\n"
    with tempfile.TemporaryDirectory(prefix="fxl-nbtest-") as tmp:
        return _run_program([sys.executable, "-I", "-B", "-c", prelude + body], tmp, 10)


@unittest.skipUnless(sys.platform != "win32", "posix only")
class NotebookLockdownTests(SimpleTestCase):
    def setUp(self):
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.port = self.listener.getsockname()[1]
        self.accepted = []
        threading.Thread(target=self._accept, daemon=True).start()

    def tearDown(self):
        self.listener.close()

    def _accept(self):
        try:
            while True:
                conn, _ = self.listener.accept()
                self.accepted.append(1)
                conn.close()
        except OSError:
            pass

    def _connect_probe(self):
        return (
            "import socket\n"
            f"s = socket.create_connection(('127.0.0.1', {self.port}), 2)\n"
            "print('CONNECTED')\n"
        )

    def test_control_probes_are_real_without_lockdown(self):
        rc, out, _, _ = _run_child(self._connect_probe(), lockdown=False)
        self.assertIn("CONNECTED", out)
        rc, out, _, _ = _run_child("print(len(open('/etc/hosts').read()) > 0)", lockdown=False)
        self.assertIn("True", out)

    def test_network_is_refused(self):
        rc, out, err, _ = _run_child(self._connect_probe(), lockdown=True)
        self.assertNotIn("CONNECTED", out)
        self.assertNotEqual(rc, 0)
        self.assertIn("blocked", err.lower())

    def test_dns_is_refused(self):
        rc, out, err, _ = _run_child(
            "import socket\nprint(socket.getaddrinfo('example.com', 80))", lockdown=True
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("blocked", err.lower())

    def test_etc_read_is_refused(self):
        rc, out, err, _ = _run_child("print(open('/etc/hosts').read())", lockdown=True)
        self.assertEqual(out.strip(), "")
        self.assertIn("blocked", err.lower())

    def test_write_outside_the_temp_cwd_is_refused(self):
        target = tempfile.gettempdir() + "/fxl_nb_outside_write"
        rc, out, err, _ = _run_child(f"open({target!r}, 'w').write('x')", lockdown=True)
        self.assertIn("blocked", err.lower())
        import os
        self.assertFalse(os.path.exists(target))

    def test_write_inside_the_temp_cwd_still_works(self):
        rc, out, err, _ = _run_child(
            "open('scratch.txt','w').write('x'); print(open('scratch.txt').read())",
            lockdown=True,
        )
        self.assertEqual(rc, 0, err)
        self.assertIn("x", out)

    def test_subprocess_and_exec_are_refused(self):
        for body in (
            "import subprocess; subprocess.run(['/bin/echo','hi'])",
            "import os; os.system('echo hi')",
            "import os; os.fork()",
        ):
            rc, out, err, _ = _run_child(body, lockdown=True)
            self.assertNotEqual(rc, 0, body)
            self.assertNotIn("hi", out, body)

    def test_stdlib_imports_still_work(self):
        rc, out, err, _ = _run_child("import json, math, datetime; print(math.sqrt(16))", lockdown=True)
        self.assertEqual(rc, 0, err)
        self.assertIn("4.0", out)


class NotebookCellStillWorksTests(SimpleTestCase):
    def test_legit_cell_runs_through_the_lockdown(self):
        out = facades._run_pandas_notebook_cell(
            "df.shape", ["a"], [{"a": 1}, {"a": 2}]
        )
        self.assertIn("2", out["text"])
