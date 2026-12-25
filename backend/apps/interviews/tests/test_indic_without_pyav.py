"""Hindi/Telugu recognition must work in the packaged app, which does not ship PyAV.

It failed with "No module named 'av'" unless an English answer had been transcribed first.
"""
import subprocess
import sys

from django.conf import settings
from django.test import SimpleTestCase

# A fresh interpreter: once faster_whisper is imported the problem cannot show.
CODE = """
import builtins, sys
real = builtins.__import__
def no_av(name, *a, **k):
    if name == "av" and "av" not in sys.modules:
        raise ImportError("No module named 'av'")
    return real(name, *a, **k)
builtins.__import__ = no_av
import numpy as np
from apps.interviews.services.speech import asr_indic
assert asr_indic._pieces(np.zeros(16000, dtype=np.float32)) == []
print("ok")
"""


class IndicWithoutPyAvTests(SimpleTestCase):
    def test_speech_spans_load_without_pyav(self):
        run = subprocess.run([sys.executable, "-c", CODE], cwd=settings.BASE_DIR,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.stdout.strip(), "ok", run.stderr[-2000:])
