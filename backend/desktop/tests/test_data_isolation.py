"""Test runs must stay out of the learner's real data folder."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]

# Import the settings the way a test runner does, and report the folder chosen.
_PROBE = "import sys; sys.argv = {argv!r}; from config import settings_desktop as s; print(s.DATA_DIR)"


def _data_dir(argv, home):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FIXITLAB_", "DJANGO_", "XDG_"))}
    env.update(HOME=home, USERPROFILE=home, APPDATA=os.path.join(home, "appdata"))
    out = subprocess.run([sys.executable, "-c", _PROBE.format(argv=argv)], cwd=BACKEND, env=env,
                         capture_output=True, text=True, timeout=120, check=True)
    return Path(out.stdout.strip().splitlines()[-1])


class DataIsolationTests(unittest.TestCase):
    def test_a_test_run_gets_a_throwaway_folder(self):
        with tempfile.TemporaryDirectory() as home:
            chosen = _data_dir(["manage.py", "test"], home)
            self.assertIn("fixitlab-test-data-", chosen.name)
            self.assertEqual(list(Path(home).iterdir()), [], "something was written under the home folder")
            self.assertFalse(chosen.exists(), "the throwaway folder was not removed on exit")

    def test_the_app_itself_still_uses_the_real_folder(self):
        with tempfile.TemporaryDirectory() as home:
            chosen = _data_dir(["run_server"], home)
            self.assertEqual(chosen.name, "FixItLab")
            self.assertIn(Path(home).resolve(), chosen.resolve().parents)
