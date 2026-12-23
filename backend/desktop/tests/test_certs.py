import os
import ssl
from unittest import mock

from django.test import SimpleTestCase

from desktop.certs import ensure_ca_bundle


def _paths(cafile):
    return ssl.get_default_verify_paths()._replace(cafile=cafile)


class CaBundleTests(SimpleTestCase):
    def test_uses_certifi_when_openssl_has_no_certificate_file(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch("ssl.get_default_verify_paths", return_value=_paths(None)):
            ensure_ca_bundle()
            self.assertTrue(os.path.isfile(os.environ["SSL_CERT_FILE"]))
            self.assertTrue(ssl.create_default_context().get_ca_certs())

    def test_leaves_system_certificates_alone(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch("ssl.get_default_verify_paths", return_value=_paths("/etc/ssl/cert.pem")):
            ensure_ca_bundle()
            self.assertNotIn("SSL_CERT_FILE", os.environ)

    def test_respects_user_override(self):
        with mock.patch.dict(os.environ, {"SSL_CERT_FILE": "/custom.pem"}, clear=True):
            ensure_ca_bundle()
            self.assertEqual(os.environ["SSL_CERT_FILE"], "/custom.pem")
