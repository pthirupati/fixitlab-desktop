"""CA certificates for HTTPS from the frozen engine.

A PyInstaller bundle carries OpenSSL's default certificate paths from the build
machine, which do not exist on a user's computer, so every HTTPS request fails
verification. Point OpenSSL at the bundled certifi store in that case only.
"""
import os
import ssl


def ensure_ca_bundle() -> None:
    paths = ssl.get_default_verify_paths()
    if os.environ.get("SSL_CERT_FILE") or paths.cafile:
        return  # the user or the system already provides certificates
    import certifi

    os.environ["SSL_CERT_FILE"] = certifi.where()
