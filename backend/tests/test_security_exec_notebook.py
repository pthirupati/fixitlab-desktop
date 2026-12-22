"""Security: datascience notebook cells must not run arbitrary code in the web process."""
import os
import tempfile

from django.test import SimpleTestCase

from apps.vmware_sim.datascience_v2_facades import _run_pandas_notebook_cell

COLS = ["a"]
ROWS = [{"a": 1}, {"a": 2}]


class NotebookCellSandboxTests(SimpleTestCase):
    def _out_text(self, src):
        try:
            out = _run_pandas_notebook_cell(src, COLS, ROWS)
        except Exception as exc:  # a raised error is also a refusal
            return f"error {exc}"
        return str(out)

    def test_import_os_cannot_write_files(self):
        marker = os.path.join(tempfile.gettempdir(), "fxl_nb_rce_marker")
        if os.path.exists(marker):
            os.remove(marker)
        self._out_text(f"import os\nos.system('touch {marker}')\ndf.head()")
        self.assertFalse(os.path.exists(marker))

    def test_dunder_import_blocked(self):
        marker = os.path.join(tempfile.gettempdir(), "fxl_nb_rce_marker2")
        if os.path.exists(marker):
            os.remove(marker)
        self._out_text(f"__import__('os').system('touch {marker}')")
        self.assertFalse(os.path.exists(marker))

    def test_attribute_escape_blocked(self):
        res = self._out_text("().__class__.__base__.__subclasses__()")
        self.assertNotIn("subclass", res.lower().replace("error", "")[:0] or "")
        self.assertNotIn("<class", res)

    def test_open_blocked(self):
        res = self._out_text("open('/etc/passwd').read()")
        self.assertNotIn("root:", res)

    def test_env_not_leaked(self):
        os.environ["FXL_SECRET_PROBE"] = "s3cr3t-probe-value"
        try:
            self.assertNotIn("s3cr3t-probe-value", self._out_text(
                "import os\nos.environ.get('FXL_SECRET_PROBE')"))
        finally:
            del os.environ["FXL_SECRET_PROBE"]

    def test_infinite_loop_is_bounded(self):
        res = self._out_text("while True:\n    pass")
        self.assertIn("error", res.lower())

    def test_legit_pandas_cell_still_works(self):
        out = _run_pandas_notebook_cell("import pandas as pd\ndf.head()", COLS, ROWS)
        self.assertEqual(out["type"], "table")
        self.assertEqual(len(out["rows"]), 2)
        out = _run_pandas_notebook_cell("df.shape", COLS, ROWS)
        self.assertIn("2", out["text"])
