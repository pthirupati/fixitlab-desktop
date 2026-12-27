"""The sandbox child tries the wasmtime import again, and says in one line why it gave up."""
import contextlib
import importlib
import io
import runpy
import sys
import os
import time
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from apps.labs import code_exec
from common import wasm_runner


class WasmImportTests(SimpleTestCase):
    def test_a_passing_failure_is_retried_from_a_clean_slate(self):
        module = object()
        calls = []

        def flaky(name):
            calls.append([n for n in sys.modules if n == "wasmtime" or n.startswith("wasmtime.")])
            if len(calls) < 3:
                sys.modules["wasmtime._half"] = mock.Mock()
                raise OSError("could not load")
            return module

        with mock.patch.dict(sys.modules), mock.patch.object(importlib, "import_module", side_effect=flaky), \
                mock.patch.object(time, "sleep") as sleep:
            self.assertIs(wasm_runner._import_wasmtime(), module)
        self.assertEqual((len(calls), sleep.call_count), (3, 2))
        self.assertEqual(calls[1:], [[], []])

    def test_giving_up_prints_the_cause_on_one_line(self):
        err = io.StringIO()
        with mock.patch.dict(sys.modules), mock.patch.object(time, "sleep"), contextlib.redirect_stderr(err), \
                mock.patch.object(importlib, "import_module", side_effect=OSError("library is\nnot there")) as tried:
            with self.assertRaises(SystemExit) as stopped:
                runpy.run_path(str(Path(wasm_runner.__file__)), run_name="__main__")
        self.assertEqual((stopped.exception.code, tried.call_count), (70, wasm_runner.IMPORT_ATTEMPTS))
        self.assertEqual(err.getvalue(), "FixItLab could not start the sandbox: OSError: library is not there\n")

    def test_a_long_error_keeps_its_last_line(self):
        text = "Traceback (most recent call last):\n" + "  File x\n" * 500 + "OSError: the cause"
        shown = code_exec.GradeResult(ran=False, all_passed=False, error=text).public_dict()["error"]
        self.assertEqual(len(shown), 2000)
        self.assertTrue(shown.startswith("Traceback"))
        self.assertTrue(shown.endswith("OSError: the cause"))

    def test_the_child_is_told_the_processor_on_windows(self):
        with mock.patch.dict(os.environ, {"PROCESSOR_ARCHITECTURE": "AMD64"}), mock.patch.object(code_exec.os, "name", "nt"):
            env = code_exec._scrubbed_env()
        self.assertEqual(env["PROCESSOR_ARCHITECTURE"], "AMD64")
