#!/usr/bin/env python3
"""Generate the Ed25519 key pair used to sign update manifests.

The PRIVATE key never goes in the repository. It is written to
~/.fixitlab-release-keys/ (mode 600): back it up somewhere safe; if it is lost
you can no longer publish updates that installed apps will accept.
The PUBLIC key is printed and must be pasted into backend/desktop/update_keys.py.
"""
import base64
import os
import stat
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY_DIR = Path(os.environ.get("FIXITLAB_KEY_DIR", Path.home() / ".fixitlab-release-keys"))


def main() -> int:
    KEY_DIR.mkdir(mode=0o700, exist_ok=True)
    priv_path = KEY_DIR / "manifest-signing.pem"
    if priv_path.exists():
        print(f"Refusing to overwrite existing key: {priv_path}", file=sys.stderr)
        return 1
    key = Ed25519PrivateKey.generate()
    priv_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    priv_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    print(f"Private key: {priv_path}  (BACK THIS UP, never commit it)")
    print("Public key (base64) for backend/desktop/update_keys.py:")
    print(base64.b64encode(pub).decode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
