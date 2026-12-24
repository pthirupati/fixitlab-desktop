"""A fast slice of tools/verify_labs.py: a few labs of every technology and kind, through the app's own code paths.

The whole catalog: ``backend/.venv/bin/python tools/verify_labs.py --all --jobs 8``.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
# Open gap (docs/audit, LS-19): a retired practice lab whose recorded command reads a file the terminal does not have.
KNOWN_GAPS = {"devops-ci-pull-request-target-fork-pr-exfil"}


class VerifyLabsSampleTests(SimpleTestCase):
    def test_sample_of_every_technology_and_kind(self):
        with tempfile.TemporaryDirectory() as work:
            env = {k: os.environ[k] for k in ("PATH", "LANG", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
            env["HOME"] = work
            run = subprocess.run([sys.executable, str(ROOT / "tools" / "verify_labs.py"), "--sample", "--work", work],
                                 capture_output=True, text=True, env=env, timeout=900)
            self.assertIn(run.returncode, (0, 1), run.stdout[-6000:] + run.stderr[-3000:])
            results = json.loads((Path(work) / "results.json").read_text())
        self.assertGreater(len(results), 100)
        self.assertEqual({r["slug"]: r["failures"] for r in results if r["failures"] and r["slug"] not in KNOWN_GAPS}, {})
