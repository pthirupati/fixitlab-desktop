"""Security: uploads must not be stored under an executable/HTML extension, and the
Open Badge private signing key must never live in the publicly served MEDIA_ROOT."""
import io
import json
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

from common import media_utils


def _png_bytes():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1200, 280), "white").save(buf, "PNG")
    return buf.getvalue()


class UploadNameTests(SimpleTestCase):
    def test_image_validation_forces_extension_from_real_format(self):
        up = SimpleUploadedFile("evil.html", _png_bytes(), content_type="image/png")
        media_utils.validate_image_upload(up, "promo_banner")
        self.assertTrue(up.name.endswith(".png"), up.name)
        self.assertNotIn("html", up.name)

    def test_safe_upload_name_rejects_unlisted_ext(self):
        up = SimpleUploadedFile("resume.html", b"<script>alert(1)</script>", content_type="text/plain")
        media_utils.force_safe_extension(up, {".pdf", ".docx", ".txt"}, ".txt")
        self.assertTrue(up.name.endswith(".txt"), up.name)

    def test_safe_upload_name_keeps_allowed_ext_and_strips_path(self):
        up = SimpleUploadedFile("../../a/b/My CV.PDF", b"%PDF-1.4", content_type="application/pdf")
        media_utils.force_safe_extension(up, {".pdf", ".docx", ".txt"}, ".txt")
        self.assertTrue(up.name.endswith(".pdf"), up.name)
        self.assertNotIn("/", up.name)
        self.assertNotIn("..", up.name)


class OpenBadgeKeyLocationTests(SimpleTestCase):
    def test_generated_key_is_not_under_media_root(self):
        from apps.certifications import openbadge
        with tempfile.TemporaryDirectory() as media, tempfile.TemporaryDirectory() as priv:
            with override_settings(MEDIA_ROOT=media, OPENBADGE_SIGNING_KEY_B64="",
                                   OPENBADGE_KEY_PATH=str(Path(priv) / "k.json")):
                openbadge._signing_key()
                self.assertEqual(list(Path(media).rglob("*")), [])
                self.assertTrue((Path(priv) / "k.json").exists())

    def test_legacy_media_key_is_migrated_out_of_media_root(self):
        from apps.certifications import openbadge
        import base64
        seed = base64.b64encode(b"\x01" * 32).decode()
        with tempfile.TemporaryDirectory() as media, tempfile.TemporaryDirectory() as priv:
            legacy = Path(media) / "openbadge_signing_key.json"
            legacy.write_text(json.dumps({"private_key_b64": seed}))
            with override_settings(MEDIA_ROOT=media, OPENBADGE_SIGNING_KEY_B64="",
                                   OPENBADGE_KEY_PATH=str(Path(priv) / "k.json")):
                key = openbadge._signing_key()
                self.assertEqual(key.private_bytes_raw(), b"\x01" * 32)  # same key, no re-issue
                self.assertFalse(legacy.exists())
                self.assertTrue((Path(priv) / "k.json").exists())


class SecretScannerCoverageTests(SimpleTestCase):
    """The scanner must catch key formats beyond RSA PEM / dop_ / ghp_."""

    def _combined(self):
        import re
        from django.conf import settings
        text = (Path(settings.BASE_DIR).parent / "scripts" / "check-no-secrets-in-git.sh").read_text()
        block = text[text.index("PATTERNS=("):text.index("\n)\n", text.index("PATTERNS=("))]
        pats = re.findall(r"^  '(.+)'$", block, re.M)
        return "|".join(pats)

    def _hits(self, line):
        import subprocess
        return subprocess.run(["grep", "-qE", "-e", self._combined()], input=line, text=True).returncode == 0

    def test_formats_are_detected(self):
        dash = "-" * 5
        samples = [
            f"{dash}BEGIN OPENSSH PRIVATE KEY{dash}",
            f"{dash}BEGIN EC PRIVATE KEY{dash}",
            f"{dash}BEGIN ENCRYPTED PRIVATE KEY{dash}",
            "whsec_" + "A1b2C3d4" * 4,
            "xoxb-" + "1234567890-" * 3,
            "AIza" + "Sy" + "A" * 33,
        ]
        for sample in samples:
            self.assertTrue(self._hits(sample), sample[:12])

    def test_plain_text_not_flagged(self):
        self.assertFalse(self._hits("whsec_ is a prefix; set STRIPE_WEBHOOK_SECRET"))
