"""Update system: app updates (notify + link) and scenario/content packs (in-place).

Trust model: the manifest MUST carry an Ed25519 signature made with the
publisher's private key (tools/release/sign_manifest.py, `make site-manifest`);
the public halves ship in update_keys.py. The signature covers the version, the
download addresses and the SHA-256 of every installer and content pack, so
control of the website and of the GitHub Release together is still not enough to
ship code to an installed app. An unsigned or wrongly signed list is ignored.

Also enforced: HTTPS on every request and redirect, downloads only from this
project's releases, size and SHA-256 checks, no rolling back an installed pack,
an installer name that must match the advertised version, a second checksum
before the installer is opened, and the OS "downloaded from the internet" mark
on installers.

Not covered: someone who controls the manifest host can keep serving an older,
validly signed list (hiding a newer release). Loss of the private key needs a
new app build with a new public key.
"""
from __future__ import annotations

import base64
import errno
import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.conf import settings

from . import config_store, content_packs, resume
from .jobs import Cancelled, Job
from .update_keys import TRUSTED_PUBLIC_KEYS_B64

logger = logging.getLogger(__name__)

MAX_MANIFEST_BYTES = 1024 * 1024
MAX_PACK_BYTES = 500 * 1024 * 1024
MAX_UNPACKED_BYTES = 2 * 1024 * 1024 * 1024
MAX_PACK_FILES = 200_000
CHECK_MIN_INTERVAL = 600  # seconds between network checks unless forced
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_VER_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,31}$")


MAX_INSTALLER_BYTES = 800 * 1024 * 1024


class UpdateError(Exception):
    pass


# --------------------------------------------------------------------------- #
# Versions / platform
# --------------------------------------------------------------------------- #
def parse_version(v: str) -> tuple:
    """'1.2.10' -> (1,2,10); '2026.12.1' -> (2026,12,1). Non-numeric tails sort lower."""
    main, _, tail = str(v).partition("-")
    parts = [(1, int(p)) if p.isdigit() else (0, p) for p in re.split(r"[.+]", main)]
    # a pre-release ("0.2.0-rc1") sorts below the release itself ("0.2.0")
    parts.append((0, tail) if tail else (1, ""))
    return tuple(parts)


def is_newer(latest: str, current: str) -> bool:
    try:
        return parse_version(latest) > parse_version(current)
    except Exception:
        return False


def platform_key() -> str:
    import platform

    machine = platform.machine().lower()
    if sys.platform == "darwin":
        return "mac-arm64" if machine in ("arm64", "aarch64") else "mac-x64"
    if sys.platform == "win32":
        return "win-x64"
    return "linux-x64"


# --------------------------------------------------------------------------- #
# Signature
# --------------------------------------------------------------------------- #
def canonical_bytes(manifest: dict) -> bytes:
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def verify_manifest(manifest: dict, trusted_keys: list[str] | None = None) -> bool:
    sig_b64 = manifest.get("signature")
    if not isinstance(sig_b64, str):
        return False
    try:
        sig = base64.b64decode(sig_b64, validate=True)
    except Exception:
        return False
    data = canonical_bytes(manifest)
    for key_b64 in (trusted_keys if trusted_keys is not None else _trusted_keys()):
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(key_b64)).verify(sig, data)
            return True
        except (InvalidSignature, ValueError):
            continue
    return False


def manifest_trusted(manifest: dict) -> bool:
    """Only a manifest signed by the publisher is used. There is no opt-out."""
    return verify_manifest(manifest)


def _trusted_keys() -> list[str]:
    # A throwaway key for the end-to-end scripts. Never honoured by a packaged app.
    extra = os.environ.get("FIXITLAB_TEST_PUBLIC_KEY", "")
    if extra and not getattr(sys, "frozen", False) and os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS") == "1":
        return [*TRUSTED_PUBLIC_KEYS_B64, extra]
    return TRUSTED_PUBLIC_KEYS_B64


# --------------------------------------------------------------------------- #
# Fetch + check
# --------------------------------------------------------------------------- #
def manifest_url() -> str:
    return getattr(settings, "UPDATE_MANIFEST_URL", "")


def _state_path() -> Path:
    return Path(settings.DATA_DIR) / "update_state.json"


def _read_state() -> dict:
    try:
        state = json.loads(_state_path().read_text())
    except (OSError, ValueError):
        return {}
    # An older version of the app may have cached an unsigned list: forget it.
    manifest = state.get("manifest") if isinstance(state, dict) else None
    return state if isinstance(manifest, dict) and manifest_trusted(manifest) else {}


def _write_state(state: dict) -> None:
    """Remember the last check. Only a cache: a full or read-only disk must not fail the check."""
    path = _state_path()
    try:
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(state))
        os.replace(tmp, path)  # another request never reads half a file
    except OSError as exc:
        logger.warning("could not save the update check: %s", exc.__class__.__name__)


def _require_https(url: str) -> None:
    if not url.lower().startswith("https://") and not os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS"):
        raise UpdateError("Updates must be fetched over HTTPS")


class _HttpsRedirects(urllib.request.HTTPRedirectHandler):
    """Checking only the first URL would let a redirect drop the download to plain HTTP."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _require_https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(req, timeout):
    return urllib.request.build_opener(_HttpsRedirects).open(req, timeout=timeout)


def fetch_manifest(url: str | None = None, timeout: float = 8.0) -> dict:
    url = url or manifest_url()
    if not url:
        raise UpdateError("No update server is configured")
    _require_https(url)
    req = urllib.request.Request(url, headers={"User-Agent": "FixItLab-Desktop"})
    try:
        with _open(req, timeout) as resp:
            raw = resp.read(MAX_MANIFEST_BYTES + 1)
    except urllib.error.HTTPError as exc:  # reached a server, but it has no manifest (yet) / is erroring
        raise UpdateError(f"The update server answered {exc.code}. Try again later.") from exc
    except (urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException) as exc:
        raise UpdateError(f"offline: {exc.__class__.__name__}") from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise UpdateError("Manifest too large")
    try:
        manifest = json.loads(raw.decode())
    except ValueError as exc:
        raise UpdateError("Manifest is not valid JSON") from exc
    if not isinstance(manifest, dict) or manifest.get("schema") != 1:
        raise UpdateError("Unsupported manifest")
    if not manifest.get("signature"):
        # Not tampering as such: the publisher has not signed it (or something stripped the signature).
        raise UpdateError("The update list on the website is not signed yet, so it was not used. "
                          "Your app and progress are unaffected.")
    if not manifest_trusted(manifest):
        raise UpdateError("Update list failed its integrity check; ignoring it")
    _check_fresh(manifest)
    return manifest


def _check_fresh(manifest: dict) -> None:
    """A validly signed list can still be an old one, served again to hide a fix or to offer a withdrawn
    release. Each list is numbered and dated when it is signed; a lower number than one already seen, or a
    list past its date, is ignored. Lists signed before this carry neither and count as number 0."""
    record = Path(settings.DATA_DIR) / "update_sequence"
    try:
        seen = int(record.read_text())
    except (OSError, ValueError):
        seen = 0
    sequence = _as_int(manifest.get("sequence"))
    if sequence < seen:
        raise UpdateError("The update list is older than one already seen, so it was not used.")
    expires = manifest.get("expires")
    if expires is not None and time.time() > _as_int(expires):
        raise UpdateError("The update list has expired, so it was not used. Your app and progress are unaffected.")
    if sequence > seen:
        try:
            record.write_text(str(sequence))
        except OSError as exc:
            logger.warning("could not record the update list number: %s", exc.__class__.__name__)


def _as_int(x) -> int:
    try:
        return int(x or 0)
    except (TypeError, ValueError):
        return 0


# Downloads may only point at this project's own GitHub Releases, whatever the manifest says.
ALLOWED_DOWNLOAD_PREFIXES = tuple(getattr(settings, "FIXITLAB_ALLOWED_DOWNLOAD_PREFIXES", ()) or
                                  ("https://github.com/pthirupati/fixitlab-desktop/releases/download/",))


def _allowed_url(u) -> bool:
    if not (isinstance(u, str) and u.startswith(ALLOWED_DOWNLOAD_PREFIXES)):
        return False
    # A prefix match alone is bypassed by "../" segments that climb to another repository.
    low = u.lower()
    return ".." not in low and "%2e" not in low and "\\" not in low


def _release_entries(manifest: dict, current: str) -> list[dict]:
    """The signed releases that may be installed over `current`, newest first. `app` is the latest;
    `versions` lists earlier releases. Never a downgrade, never anything above `app` (a release the
    publisher withdrew), and nothing below a required minimum version."""
    app = manifest.get("app") if isinstance(manifest.get("app"), dict) else {}
    latest = str(app.get("version", ""))
    if not latest or not is_newer(latest, current):
        return []
    minimum = str(manifest.get("min_app_version", "0"))
    older = manifest.get("versions") if isinstance(manifest.get("versions"), list) else []
    found = {latest: app}
    for entry in older:
        version = str(entry.get("version", "")) if isinstance(entry, dict) else ""
        if (_VER_RE.match(version) and version not in found and is_newer(version, current)
                and is_newer(latest, version) and not is_newer(minimum, version)):
            found[version] = entry
    return [found[v] for v in sorted(found, key=parse_version, reverse=True)]


def release_entry(manifest: dict, version: str, current: str) -> dict | None:
    return next((e for e in _release_entries(manifest, current) if str(e.get("version")) == version), None)


def _download_url(entry: dict, key: str) -> str:
    downloads = entry.get("downloads") if isinstance(entry.get("downloads"), dict) else {}
    url = downloads.get(key, "")
    return url if _allowed_url(url) else ""


def _installable(entry: dict, key: str) -> bool:
    """Whether this computer can really download and verify this release."""
    url = _download_url(entry, key)
    name = url.rsplit("/", 1)[-1]
    return bool(_INSTALLER_NAME.match(name) and str(entry.get("version", "")) in name and _expected_sha256(entry, key))


def releases(manifest: dict, current: str) -> list[dict]:
    """What the update screen offers. The latest is always listed; an earlier one only with a usable installer."""
    latest = str((manifest.get("app") or {}).get("version", "")) if isinstance(manifest.get("app"), dict) else ""
    key = platform_key()
    return [{"version": str(e.get("version")), "notes": str(e.get("notes", ""))[:1000],
             "download_url": _download_url(e, key), "latest": str(e.get("version")) == latest}
            for e in _release_entries(manifest, current)
            if str(e.get("version")) == latest or _installable(e, key)]


def evaluate(manifest: dict, current_app_version: str, installed_packs: dict) -> dict:
    app = manifest.get("app") if isinstance(manifest.get("app"), dict) else {}
    key = platform_key()
    latest = str(app.get("version", ""))
    min_ver = str(manifest.get("min_app_version", "0"))
    packs = []
    for p in manifest.get("packs") or []:
        if not (isinstance(p, dict) and _ID_RE.match(str(p.get("id", ""))) and _VER_RE.match(str(p.get("version", "")))):
            continue
        installed = installed_packs.get(p["id"], "")
        packs.append({
            "id": p["id"],
            "title": str(p.get("title", p["id"]))[:80],
            "installed": installed,
            "latest": p["version"],
            "size": _as_int(p.get("size")),
            "notes": str(p.get("notes", ""))[:500],
            "update_available": (not installed) or is_newer(p["version"], installed),
            # Not offered: a pack that needs a newer app than this one, or one this app has overtaken.
            "compatible": not is_newer(str(p.get("min_app_version", "0")), current_app_version)
            and not (p.get("for_app") and is_newer(current_app_version, str(p["for_app"]))),
        })
    return {
        "app": {
            "current": current_app_version,
            "latest": latest,
            "update_available": bool(latest) and is_newer(latest, current_app_version),
            "required": is_newer(min_ver, current_app_version),
            "notes": str(app.get("notes", ""))[:1000],
            "download_url": _download_url(app, key),
            "platform": key,
            "releases": releases(manifest, current_app_version),
        },
        "packs": packs,
    }


def check(force: bool = False, url: str | None = None) -> dict:
    """Return update status. Never raises: offline / bad signature are reported as state."""
    cfg = config_store.load()
    current = getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")
    state = _read_state()
    now = time.time()
    if not force and state.get("checked_at") and now - state["checked_at"] < CHECK_MIN_INTERVAL and state.get("result"):
        res = state["result"]
        # Re-evaluate against what is installed *now* (a pack may have just been installed).
        if state.get("manifest"):
            res = {**res, **evaluate(state["manifest"], current, cfg["packs"])}
        return {**res, "cached": True}
    try:
        manifest = fetch_manifest(url)
        result = {"online": True, "error": "", **evaluate(manifest, current, cfg["packs"])}
        state = {"checked_at": now, "manifest": manifest, "result": result}
        _write_state(state)
        return {**result, "cached": False, "checked_at": now}
    except UpdateError as exc:
        offline = str(exc).startswith("offline")
        prev = state.get("result") or {}
        if prev and state.get("manifest"):  # computed again for the version running now
            prev = {**prev, **evaluate(state["manifest"], current, cfg["packs"])}
        return {
            **prev, "online": not offline, "error": "" if offline else str(exc), "offline": offline,
            "cached": bool(prev), "checked_at": state.get("checked_at"),
            "app": prev.get("app") or {"current": current, "latest": "", "update_available": False,
                                       "required": False, "notes": "", "download_url": "", "platform": platform_key(),
                                       "releases": []},
            "packs": prev.get("packs") or [],
        }


def any_update_available(result: dict) -> bool:
    return bool(result.get("app", {}).get("update_available")) or any(
        p["update_available"] and p["compatible"] for p in result.get("packs", []))


# --------------------------------------------------------------------------- #
# Pack install
# --------------------------------------------------------------------------- #
def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    total = 0
    infos = zf.infolist()
    if len(infos) > MAX_PACK_FILES:
        raise UpdateError("Pack has too many files")
    dest_resolved = dest.resolve()
    for info in infos:
        name = info.filename
        p = Path(name)
        if p.is_absolute() or ".." in p.parts or name.startswith(("/", "\\")):
            raise UpdateError("Pack contains an unsafe path")
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            raise UpdateError("Pack contains a symlink")
        total += info.file_size
        if total > MAX_UNPACKED_BYTES:
            raise UpdateError("Pack is too large when unpacked")
        target = (dest / name).resolve()
        if dest_resolved not in target.parents and target != dest_resolved:
            raise UpdateError("Pack contains an unsafe path")
    zf.extractall(dest)


def find_pack_in_manifest(manifest: dict, pack_id: str) -> dict:
    for p in manifest.get("packs") or []:
        if isinstance(p, dict) and p.get("id") == pack_id:
            return p
    raise UpdateError("Pack not found in the signed manifest")


def install_pack(job: Job, pack_id: str, *, manifest: dict | None = None, seed: bool = True) -> None:
    if not _ID_RE.match(pack_id or ""):
        raise UpdateError("Invalid pack id")
    manifest = manifest or (_read_state().get("manifest")) or fetch_manifest()
    if not manifest_trusted(manifest):  # cached manifests are re-verified, never trusted blindly
        raise UpdateError("Update list failed its integrity check")
    pack = find_pack_in_manifest(manifest, pack_id)
    version, url = str(pack.get("version", "")), str(pack.get("url", ""))
    sha, size = str(pack.get("sha256", "")).lower(), int(pack.get("size", 0) or 0)
    if not _VER_RE.match(version) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise UpdateError("Pack entry is malformed")
    if size <= 0 or size > MAX_PACK_BYTES:
        raise UpdateError("Pack size is out of range")
    if is_newer(str(pack.get("min_app_version", "0")), getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")):
        raise UpdateError("This pack needs a newer version of the app. Update the app first.")
    for_app = str(pack.get("for_app", ""))
    if content_packs.superseded(for_app):
        raise UpdateError("This version of the app already contains newer content than this pack.")
    _require_https(url)
    if not _allowed_url(url) and os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS") != "1":
        raise UpdateError("Pack is not hosted on this project's GitHub Releases")

    installed = config_store.load()["packs"].get(pack_id)
    if installed and is_newer(installed, version):
        # An unsigned list could otherwise roll content back to an older, flawed release.
        raise UpdateError("A newer version of this pack is already installed")

    packs_root = Path(settings.SCENARIO_PACKS_DIR)
    packs_root.mkdir(parents=True, exist_ok=True)
    # Outside the temporary folder, so an interrupted download continues next time.
    part = partial_dir() / f"{pack_id}-{sha[:12]}.zip.part"

    def progress(got, _total):
        job.checkpoint()
        job.update(got * 100 / size * 0.7, f"Downloading… {got // 1024 // 1024} MB")

    job.update(0, f"Downloading {pack.get('title', pack_id)}…")
    try:
        digest, got = resume.fetch(_open, url, part, size, progress)  # the signed size is a hard cap
    except resume.TooLarge as exc:
        part.unlink(missing_ok=True)
        raise UpdateError("Download is larger than the signed size") from exc
    except Cancelled:
        part.unlink(missing_ok=True)
        raise
    except (resume.Interrupted, urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException) as exc:
        raise _interrupted(exc, part) from exc
    if got != size or digest != sha:
        part.unlink(missing_ok=True)
        raise UpdateError("Download failed verification (checksum mismatch); nothing was installed")

    with tempfile.TemporaryDirectory(prefix="fxl-pack-", dir=packs_root) as tmp:
        tmpdir = Path(tmp)
        archive = tmpdir / "pack.zip"
        shutil.move(str(part), str(archive))

        job.update(72, "Verifying and unpacking…")
        staging = tmpdir / "unpacked"
        staging.mkdir()
        with zipfile.ZipFile(archive) as zf:
            _safe_extract(zf, staging)
        try:
            content_packs.validate(staging)
        except content_packs.PackContentError as exc:
            raise UpdateError(f"The pack is damaged ({exc}); nothing was installed") from exc
        content_packs.write_record(staging, for_app)

        final = packs_root / pack_id / version
        final.parent.mkdir(parents=True, exist_ok=True)
        replaced = tmpdir / "replaced"  # this version, if it was installed before: kept until the new one is in
        if final.exists():
            os.replace(final, replaced)
        try:
            os.replace(staging, final)
            if seed:
                job.update(78, "Applying new content…")
                from django.core.management import call_command
                from django.db import transaction

                with transaction.atomic():  # all of the pack's content, or none of it
                    call_command("seed_scenarios", dir=str(final), verbosity=0)
        except BaseException:
            shutil.rmtree(final, ignore_errors=True)
            if replaced.exists():
                os.replace(replaced, final)
            raise

    packs = dict(config_store.load()["packs"])
    previous = packs.get(pack_id)
    packs[pack_id] = version
    config_store.save({"packs": packs})
    if previous and previous != version:
        shutil.rmtree(packs_root / pack_id / previous, ignore_errors=True)
    job.finish(f"{pack.get('title', pack_id)} {version} installed")


# --------------------------------------------------------------------------- #
# Connectivity: "online" means the UPDATE SERVICE answered, not merely that a network exists
# --------------------------------------------------------------------------- #
def connectivity(url: str | None = None, timeout: float = 3.0) -> dict:
    import socket

    url = url or manifest_url()
    out = {"internet": False, "update_service": False, "latency_ms": None, "error": "", "checked_at": time.time()}
    for host in ("1.1.1.1", "8.8.8.8"):  # TCP connect only, nothing is sent
        try:
            socket.create_connection((host, 443), timeout=timeout).close()
            out["internet"] = True
            break
        except OSError:
            continue
    if not url:
        out["error"] = "No update server is configured"
        return out
    try:
        _require_https(url)
        started = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": "FixItLab-Desktop", "Range": "bytes=0-0"})
        with _open(req, timeout) as resp:
            resp.read(1)
        out["update_service"] = True
        out["internet"] = True
        out["latency_ms"] = int((time.time() - started) * 1000)
    except urllib.error.HTTPError as exc:
        out["internet"] = True
        out["error"] = f"The update service answered {exc.code}"
    except (urllib.error.URLError, OSError, TimeoutError, UpdateError, http.client.HTTPException) as exc:
        out["error"] = "Cannot reach the update service" if out["internet"] else "No internet connection"
        logger.debug("connectivity check failed: %s", exc)
    return out


# --------------------------------------------------------------------------- #
# App update: download the installer, verify its SHA-256, then hand it to the OS
# --------------------------------------------------------------------------- #
_INSTALLER_NAME = re.compile(r"^[A-Za-z0-9._-]{3,120}\.(dmg|exe|AppImage|zip)$")


def downloads_dir() -> Path:
    d = Path(settings.DATA_DIR) / "downloads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _expected_sha256(app: dict, key: str) -> str:
    """The installer checksum from the signed manifest. A SHA256SUMS.txt beside the
    installer is not used: whoever can replace the installer can replace that too."""
    listed = (app.get("sha256") or {}) if isinstance(app.get("sha256"), dict) else {}
    value = str(listed.get(key, ""))
    return value.lower() if re.fullmatch(r"[0-9a-fA-F]{64}", value) else ""


def _mark_downloaded(path: Path, source_url: str) -> None:
    """Tell the OS the file came from the internet, as a browser would, so that
    Gatekeeper / SmartScreen still check it. Best effort: the signed checksum has
    already been verified."""
    import subprocess

    try:
        if sys.platform == "darwin":
            value = f"0081;{int(time.time()):x};FixItLab;"
            subprocess.run(["/usr/bin/xattr", "-w", "com.apple.quarantine", value, str(path)],  # noqa: S603
                           check=True, capture_output=True, timeout=10)
        elif sys.platform == "win32":
            with open(f"{path}:Zone.Identifier", "w", encoding="ascii", newline="\r\n") as f:
                f.write(f"[ZoneTransfer]\nZoneId=3\nHostUrl={source_url}\n")
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("could not mark the download: %s", exc.__class__.__name__)


def download_app(job: Job, version: str = "") -> None:
    """Download the latest release, or the earlier (still newer) one the learner chose."""
    current = getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")
    job.update(0, "Checking the update service…")
    manifest = fetch_manifest()
    res = evaluate(manifest, current, config_store.load()["packs"])["app"]
    latest, key = res["latest"], res["platform"]
    chosen = bool(version) and version != latest
    if not chosen:
        version, entry, url = latest, manifest.get("app") or {}, res["download_url"]
        if not res["update_available"] or not url:
            raise UpdateError("There is no newer app version to download")
    else:
        if not is_newer(version, current):
            raise UpdateError("FixItLab only updates to a newer version. Older versions are not installed, "
                              "because they may not be able to read your data.")
        entry = release_entry(manifest, version, current)
        url = _download_url(entry, key) if entry else ""
        if not url:
            raise UpdateError(f"Version {version} is not offered for this computer. Check for updates again.")
    _require_https(url)
    name = url.rsplit("/", 1)[-1]
    if not _INSTALLER_NAME.match(name):
        raise UpdateError("Unexpected installer file name")
    if version not in name:
        # Stops an altered list from offering an old installer under a new version number.
        raise UpdateError("The installer file does not match the advertised version")
    expected = _expected_sha256(entry, key)
    if not expected:
        raise UpdateError("The update has no published checksum, so it was not downloaded")
    dest = downloads_dir() / name
    part = downloads_dir() / f"{name}.{expected[:12]}.part"
    for stale in downloads_dir().glob("FixItLab-*.part"):  # a partial copy of an older version is of no use
        if stale != part and _PART_NAME.match(stale.name):
            stale.unlink(missing_ok=True)

    def progress(got, total):
        job.checkpoint()
        job.update((got * 100 / total * 0.95) if total else 50,
                   f"Downloading… {got // 1048576} MB" + (f" of {total // 1048576} MB" if total else ""))

    try:
        digest, _got = resume.fetch(_open, url, part, MAX_INSTALLER_BYTES, progress, chunk_size=1024 * 512)
        job.update(96, "Verifying the download…")
        if digest != expected:
            raise UpdateError("The download failed its checksum check and was deleted. Please try again.")
        _mark_downloaded(part, url)
        os.replace(part, dest)
    except resume.TooLarge as exc:
        part.unlink(missing_ok=True)
        raise UpdateError("The installer is larger than expected; download refused") from exc
    except (UpdateError, Cancelled):
        part.unlink(missing_ok=True)
        raise
    except (resume.Interrupted, urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException) as exc:
        raise _interrupted(exc, part) from exc
    older = owned_installers()
    _remember_installer(name)
    (downloads_dir() / "last.json").write_text(json.dumps(
        {"file": name, "version": version, "sha256": expected, "chosen": chosen}))
    for old in older - {name}:  # keep only the newest installer this app downloaded
        (downloads_dir() / old).unlink(missing_ok=True)
    job.finish(f"Version {version} downloaded and verified")


_PART_NAME = re.compile(r"^.+\.[0-9a-f]{12}\.part$")


def partial_dir() -> Path:
    return downloads_dir() / "packs"


def partial_downloads() -> dict[str, Path]:
    """Unfinished downloads of this app, by file name."""
    found = [p for p in downloads_dir().glob("*.part") if _PART_NAME.match(p.name)]
    found += partial_dir().glob("*.zip.part")
    return {p.name: p for p in sorted(found) if p.is_file() and not p.is_symlink()}


def owned_installers() -> set[str]:
    """Installer files this app downloaded. Only these are ever listed for removal or removed."""
    names: set[str] = set()
    for record, key in (("owned.json", "installers"), ("last.json", "file")):  # last.json: downloads by 1.4.0
        try:
            value = json.loads((downloads_dir() / record).read_text()).get(key)
        except (OSError, ValueError, AttributeError):
            continue
        values = value if isinstance(value, list) else [value]
        names.update(v for v in values if isinstance(v, str) and _INSTALLER_NAME.match(v))
    return names


def _remember_installer(name: str) -> None:
    present = {n for n in owned_installers() if (downloads_dir() / n).is_file()}
    (downloads_dir() / "owned.json").write_text(json.dumps({"installers": sorted(present | {name})}))


def _interrupted(exc: Exception, part: Path) -> UpdateError:
    if getattr(exc, "errno", None) == errno.ENOSPC:
        part.unlink(missing_ok=True)  # it is what filled the disk
        return UpdateError("There is not enough free disk space for the download. Free some space and retry.")
    kept = " Trying again continues where it stopped." if part.is_file() else ""
    return UpdateError(f"The download was interrupted ({exc.__class__.__name__}). Check your connection and retry.{kept}")


def downloaded_version() -> str:
    """The newer version whose installer is already on disk, so it is not downloaded twice after a restart.
    Cheap: the checksum is verified again when it is installed."""
    try:
        info = json.loads((downloads_dir() / "last.json").read_text())
        name, version = str(info.get("file", "")), str(info.get("version", ""))
    except (OSError, ValueError, AttributeError):
        return ""
    current = getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")
    if not _INSTALLER_NAME.match(name) or not is_newer(version, current) or not (downloads_dir() / name).is_file():
        return ""
    return version


def pinned_download() -> str:
    """The downloaded version when the learner picked it over the latest. Automatic updates leave it alone."""
    version = downloaded_version()
    if not version:
        return ""
    try:
        chosen = json.loads((downloads_dir() / "last.json").read_text()).get("chosen")
    except (OSError, ValueError, AttributeError):
        return ""
    return version if chosen is True else ""


def open_installer() -> str:
    """Open the verified installer with the OS (Windows runs it, macOS mounts the .dmg)."""
    from .self_update import open_external, verified_download

    path, _version = verified_download()  # against the signed list, not only the note beside the file
    if os.environ.get("FIXITLAB_NO_OPEN") == "1":  # tests
        return str(path)
    open_external(path)
    return str(path)

