import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

BACKEND = Path(__file__).resolve().parents[2]


class DesktopGradingTests(SimpleTestCase):
    def test_desktop_settings_do_not_require_a_container_sandbox(self):
        from config import settings_desktop

        self.assertFalse(settings_desktop.SANDBOX_DOCKER)

    def test_entry_point_acts_as_a_python_interpreter(self):
        for args, out in ((["-c", "print(6 * 7)"], "42"),):
            done = subprocess.run([sys.executable, str(BACKEND / "desktop_entry.py"), "-I", "-B", *args],
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual((done.returncode, done.stdout.strip()), (0, out), done.stderr)
