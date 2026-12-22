#!/usr/bin/env python3
"""Sign an update manifest with your private key.

    python tools/release/sign_manifest.py manifest.src.json site/manifest.json

`manifest.src.json` (you edit this):
{
  "schema": 1,
  "min_app_version": "0.1.0",
  "app": {"version": "0.2.0", "notes": "What is new",
          "downloads": {"mac-arm64": "https://.../FixItLab-0.2.0-mac-arm64.dmg",
                        "mac-x64":   "https://.../FixItLab-0.2.0-mac-x64.dmg",
                        "win-x64":   "https://.../FixItLab-0.2.0-win-x64.exe"}},
  "packs": [ <output of make_pack.py> ]
}
The key is read from $FIXITLAB_KEY_FILE or ~/.fixitlab-release-keys/manifest-signing.pem.
"""
import base64
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization


def canonical_bytes(manifest: dict) -> bytes:
    # MUST match backend/desktop/updater.py:canonical_bytes (a test enforces this).
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sign(manifest: dict, key) -> dict:
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return {**body, "signature": base64.b64encode(key.sign(canonical_bytes(body))).decode()}


def load_key(path: Path):
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    key_path = Path(os.environ.get("FIXITLAB_KEY_FILE", Path.home() / ".fixitlab-release-keys" / "manifest-signing.pem"))
    if not key_path.is_file():
        print(f"Signing key not found: {key_path}. Run tools/release/keygen.py first.", file=sys.stderr)
        return 1
    manifest = json.loads(src.read_text())
    if manifest.get("schema") != 1:
        print('Manifest needs "schema": 1', file=sys.stderr)
        return 1
    for url in [*(manifest.get("app", {}).get("downloads", {}).values()), *(p.get("url", "") for p in manifest.get("packs", []))]:
        if not str(url).startswith("https://"):
            print(f"Refusing to sign a non-https URL: {url}", file=sys.stderr)
            return 1
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(sign(manifest, load_key(key_path)), indent=2) + "\n")
    print(f"Signed manifest written to {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
