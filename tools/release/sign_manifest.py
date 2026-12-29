#!/usr/bin/env python3
"""Sign an update manifest with your private key.

    make site-manifest        # site/manifest.src.json -> site/manifest.json

Installer checksums are added from the release's SHA256SUMS.txt, so publish the
release first. For a new app version run add_release.py before this: it sets "app"
and keeps the release it replaces in "versions", which the update screen offers.

`manifest.src.json` (you edit this):
{
  "schema": 1,
  "min_app_version": "0.1.0",
  "app": {"version": "0.2.0", "notes": "What is new",
          "downloads": {"mac-arm64": "https://.../FixItLab-0.2.0-mac-arm64.dmg",
                        "mac-x64":   "https://.../FixItLab-0.2.0-mac-x64.dmg",
                        "win-x64":   "https://.../FixItLab-0.2.0-win-x64.exe"}},
  "versions": [ <earlier releases, each like "app">, maintained by add_release.py ],
  "packs": [ <output of make_pack.py> ]
}
The key is read from $FIXITLAB_KEY_FILE or ~/.fixitlab-release-keys/manifest-signing.pem.
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives import serialization

REPO = Path(__file__).resolve().parents[2]
# The app ignores installers anywhere else (backend/desktop/updater.py).
RELEASES_PREFIX = "https://github.com/pthirupati/fixitlab-desktop/releases/download/"


def _numbers(version) -> tuple:
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(version)):
        raise SystemExit(f"Not a release version (X.Y.Z): {version!r}; not signing")
    return tuple(int(p) for p in str(version).split("."))


def releases(manifest: dict) -> list:
    """"app" (the latest) followed by the earlier releases."""
    return [r for r in [manifest.get("app"), *(manifest.get("versions") or [])] if r]


def check_releases(manifest: dict) -> None:
    """Refuse to sign a list the app would not offer, or one with a release that cannot be right."""
    seen = set()
    for release in releases(manifest):
        version = release.get("version", "")
        _numbers(version)
        if version in seen:
            raise SystemExit(f"Version {version} is listed twice; not signing")
        seen.add(version)
        if release is not manifest.get("app"):
            if _numbers(version) >= _numbers((manifest.get("app") or {}).get("version")):
                raise SystemExit(f'"versions" holds earlier releases only, not {version}; not signing')
            if not release.get("downloads"):
                raise SystemExit(f"Version {version} has no downloads; not signing")
        for url in (release.get("downloads") or {}).values():
            url = str(url)
            if not url.startswith("https://"):
                raise SystemExit(f"Refusing to sign a non-https URL: {url}")
            if not url.startswith(RELEASES_PREFIX) or ".." in url or "%" in url or "\\" in url:
                raise SystemExit(f"Refusing to sign a download outside this project's releases: {url}")
            if version not in url.rsplit("/", 1)[-1]:
                raise SystemExit(f"The installer name does not match version {version}: {url}")


def canonical_bytes(manifest: dict) -> bytes:
    # MUST match backend/desktop/updater.py:canonical_bytes (a test enforces this).
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sign(manifest: dict, key) -> dict:
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return {**body, "signature": base64.b64encode(key.sign(canonical_bytes(body))).decode()}


def load_key(path: Path):
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def _published_sums(url: str, sums_file: Path | None) -> dict:
    """{file name: sha256} from a local SHA256SUMS.txt, or the one next to `url`."""
    if sums_file:
        text = sums_file.read_text()
    else:
        with urllib.request.urlopen(url.rpartition("/")[0] + "/SHA256SUMS.txt", timeout=30) as resp:  # noqa: S310 https checked
            text = resp.read(256 * 1024).decode()
    out = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            out[parts[-1].lstrip("*")] = parts[0].lower()
    return out


def add_checksums(manifest: dict, sums_file: Path | None = None) -> None:
    """The signature has to cover each installer's bytes: apps refuse a download
    whose checksum is not in the signed list."""
    cache: dict = {}
    for release in releases(manifest):
        downloads = release.get("downloads") or {}
        have = release.get("sha256") or {}
        for platform, url in downloads.items():
            if re.fullmatch(r"[0-9a-fA-F]{64}", str(have.get(platform, ""))):
                continue
            base, _, name = url.rpartition("/")
            if base not in cache:
                cache[base] = _published_sums(url, sums_file)
            if name not in cache[base]:
                raise SystemExit(f"No checksum published for {name}; not signing")
            have[platform] = cache[base][name]
        if downloads:
            release["sha256"] = have


def shipped_public_keys() -> list:
    source = (REPO / "backend" / "desktop" / "update_keys.py").read_text()
    scope: dict = {}
    exec(compile(source, "update_keys.py", "exec"), scope)  # noqa: S102 our own file
    return scope["TRUSTED_PUBLIC_KEYS_B64"]


def public_b64(key) -> str:
    return base64.b64encode(key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path)
    ap.add_argument("dst", type=Path)
    ap.add_argument("--sums", type=Path, help="local SHA256SUMS.txt (default: read it from the release)")
    ap.add_argument("--allow-untrusted-key", action="store_true", help="for testing with a throwaway key")
    a = ap.parse_args(argv)
    key_path = Path(os.environ.get("FIXITLAB_KEY_FILE", Path.home() / ".fixitlab-release-keys" / "manifest-signing.pem"))
    if not key_path.is_file():
        print(f"Signing key not found: {key_path}. Run tools/release/keygen.py first.", file=sys.stderr)
        return 1
    manifest = json.loads(a.src.read_text())
    if manifest.get("schema") != 1:
        print('Manifest needs "schema": 1', file=sys.stderr)
        return 1
    check_releases(manifest)
    for url in (p.get("url", "") for p in manifest.get("packs", [])):
        if not str(url).startswith("https://"):
            print(f"Refusing to sign a non-https URL: {url}", file=sys.stderr)
            return 1
    key = load_key(key_path)
    if not a.allow_untrusted_key and public_b64(key) not in shipped_public_keys():
        print("This key is not one the app trusts (backend/desktop/update_keys.py); not signing.", file=sys.stderr)
        return 1
    add_checksums(manifest, a.sums)
    a.dst.parent.mkdir(parents=True, exist_ok=True)
    a.dst.write_text(json.dumps(sign(manifest, key), indent=2) + "\n")
    print(f"Signed manifest written to {a.dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
