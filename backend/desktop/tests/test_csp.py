import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings


@override_settings(ROOT_URLCONF="config.urls_desktop", DEBUG=False, DESKTOP_MODE=True,
                   DATA_DIR=Path(tempfile.gettempdir()))
class DesktopCspTests(SimpleTestCase):
    def _csp(self):
        return self.client.get("/api/desktop/status/", HTTP_HOST="127.0.0.1")["Content-Security-Policy"]

    def test_desktop_allows_in_page_physics_and_python(self):
        csp = self._csp()
        self.assertIn("'wasm-unsafe-eval'", csp)
        self.assertIn("worker-src 'self' blob:", csp)
        self.assertIn("media-src 'self' blob:", csp)

    @override_settings(DESKTOP_MODE=False)
    def test_server_policy_is_unchanged(self):
        csp = self._csp()
        self.assertNotIn("eval", csp)
        self.assertNotIn("assets.ubuntu.com", csp)
        self.assertNotIn("media-src", csp)

    def test_desktop_allows_camera_and_mic_and_no_cdn(self):
        r = self.client.get("/api/desktop/status/", HTTP_HOST="127.0.0.1")
        self.assertIn("camera=(self)", r["Permissions-Policy"])
        self.assertIn("microphone=(self)", r["Permissions-Policy"])
        for host in ("jsdelivr", "googleapis", "gstatic"):
            self.assertNotIn(host, r["Content-Security-Policy"])

    @override_settings(DESKTOP_MODE=False)
    def test_server_keeps_camera_and_mic_blocked(self):
        r = self.client.get("/api/desktop/status/", HTTP_HOST="127.0.0.1")
        self.assertIn("camera=()", r["Permissions-Policy"])
