"""Commands the labs document are understood by their terminal (tools/audit_commands_b.py).

One lab for each kind of gap the audit found. The whole catalogue runs in the "Documented commands (b)" workflow.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
SLUGS = (
    "psft-pia-slow-jvm-heap",  # psadmin was a command of the PSADMIN console only
    "cyr-detection-rule",  # `siem ... | stats` was split into two shell commands
    "academy-azure-028-observability-load-balancer-3",  # no `az network lb rule`
    "gcp-bucket-public-exposure",  # `gcloud storage buckets <verb>` without a bucket was an unknown group
    "xt-awx-tf-limit-and-bucket",  # no terraform in the terminal of an AWX + Terraform lab
    "gcp-vm-sa-storage-access",  # no gsutil in the terminal
)


class DocumentedCommandTests(SimpleTestCase):
    def test_documented_commands_are_understood(self):
        with tempfile.TemporaryDirectory() as work:
            env = {k: os.environ[k] for k in ("PATH", "LANG", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
            env["HOME"] = work
            args = [sys.executable, str(ROOT / "tools" / "audit_commands_b.py"), "--work", work, "--jobs", "2"]
            for slug in SLUGS:
                args += ["--slug", slug]
            run = subprocess.run(args, capture_output=True, text=True, env=env, timeout=900)
            self.assertIn(run.returncode, (0, 1), run.stdout[-6000:] + run.stderr[-3000:])
            results = [json.loads(x) for x in (Path(work) / "results.jsonl").read_text().splitlines()]
        self.assertEqual(sorted(r["slug"] for r in results), sorted(SLUGS))
        self.assertEqual({r["slug"]: r["error"] for r in results if r["error"]}, {})
        self.assertTrue(all(r["commands"] for r in results), [r["slug"] for r in results if not r["commands"]])
        failed = {r["slug"]: [(c["command"], c["output"]) for c in r["commands"] if not c["ok"]] for r in results}
        self.assertEqual({k: v for k, v in failed.items() if v}, {})
