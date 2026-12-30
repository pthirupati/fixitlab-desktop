#!/usr/bin/env python3
"""Sign an update manifest with your private key.

    make site-manifest        # site/manifest.src.json -> site/manifest.json

Installer checksums are the ones the release workflow run recorded when it built them
(fetched with `gh`), and each installer is downloaded from the release and compared
before it is signed, so publish the release first. The list is numbered and dated. For a new app version run add_release.py before this: it sets "app"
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
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives import serialization

REPO = Path(__file__).resolve().parents[2]
# The app ignores installers anywhere else (backend/desktop/updater.py).
RELEASES_PREFIX = "https://github.com/pthirupati/fixitlab-desktop/releases/download/"
GITHUB_REPO = "pthirupati/fixitlab-desktop"
# How long apps accept a signed list. Sign again (a release does) before it runs out.
VALID_DAYS = 365
MAX_INSTALLER_BYTES = 800 * 1024 * 1024  # as the app's own limit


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


def _parse_sums(text: str) -> dict:
    """{file name: sha256} from sha256sum output."""
    out = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            out[parts[-1].lstrip("*")] = parts[0].lower()
    return out


def _build_digests(tag: str) -> dict:
    """What the release workflow run for `tag` recorded as it built each installer. A run's artifacts
    cannot be rewritten by editing the release."""
    def gh(*args: str) -> str:
        return subprocess.run(["gh", *args, "-R", GITHUB_REPO], check=True,  # noqa: S603,S607
                              capture_output=True, text=True, timeout=300).stdout

    run = gh("run", "list", "--workflow", "release.yml", "--branch", tag, "--status", "success",
             "--limit", "1", "--json", "databaseId", "--jq", ".[0].databaseId").strip()
    if not run:
        raise SystemExit(f"No successful release run for {tag}; not signing")
    with tempfile.TemporaryDirectory() as tmp:
        gh("run", "download", run, "--pattern", "digests-*", "--dir", tmp)
        return _parse_sums("\n".join(p.read_text() for p in Path(tmp).rglob("*.txt")))


def _asset_sha256(url: str) -> str:
    """The checksum of the installer as the release serves it now."""
    digest, size = hashlib.sha256(), 0
    with urllib.request.urlopen(url, timeout=120) as resp:  # noqa: S310 https checked
        while chunk := resp.read(1 << 20):
            size += len(chunk)
            if size > MAX_INSTALLER_BYTES:
                raise SystemExit(f"{url} is larger than an installer may be; not signing")
            digest.update(chunk)
    return digest.hexdigest()


def add_checksums(manifest: dict, sums_file: Path | None = None) -> None:
    """The signature has to cover each installer's bytes: apps refuse a download
    whose checksum is not in the signed list. The release host is not trusted for
    them: the build's record says what the bytes must be."""
    cache: dict = {}
    for release in releases(manifest):
        downloads = release.get("downloads") or {}
        have = release.get("sha256") or {}
        for platform, url in downloads.items():
            if re.fullmatch(r"[0-9a-fA-F]{64}", str(have.get(platform, ""))):
                continue
            base, _, name = url.rpartition("/")
            tag = base.rsplit("/", 1)[-1]
            if tag not in cache:
                cache[tag] = _parse_sums(sums_file.read_text()) if sums_file else _build_digests(tag)
            if name not in cache[tag]:
                raise SystemExit(f"The build recorded no checksum for {name}; not signing")
            if _asset_sha256(url) != cache[tag][name]:
                raise SystemExit(f"{name} on the release is not the file that was built; not signing")
            have[platform] = cache[tag][name]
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
    ap.add_argument("--sums", type=Path, help="digests you kept from the build (default: fetched from its workflow run)")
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
    now = int(time.time())
    manifest.update(sequence=now, expires=now + VALID_DAYS * 86400)
    a.dst.parent.mkdir(parents=True, exist_ok=True)
    a.dst.write_text(json.dumps(sign(manifest, key), indent=2) + "\n")
    print(f"Signed manifest written to {a.dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
