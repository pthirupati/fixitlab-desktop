"""Replace the installed app with a downloaded, verified one and restart it.

The apps are not signed with a paid certificate, so the operating systems'
updaters cannot be used. Trust comes from the publisher's signed update list:
nothing is applied unless the downloaded file still matches the checksum in that
list. A small helper, started outside the app, then waits for the app to close,
swaps the program files, starts the new version and puts the old one back if the
new one does not come up. The learner's data folder is never part of the swap;
its database is copied first so a rollback also undoes schema changes.

macOS swaps the .app bundle and Linux the AppImage file. When the app cannot
replace itself (run from the disk image, a folder without write access, a
developer checkout) the installer is opened instead.

On Windows a copy set up by our installer runs the new installer silently, which
replaces the app and starts it again. There is no helper and so no roll back, and
this has not been proven on a real machine.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from django.conf import settings

from . import config_store, jobs, updater

logger = logging.getLogger(__name__)

# The desktop shell watches the engine's output for this line and quits.
QUIT_LINE = "FIXITLAB_QUIT_FOR_UPDATE"
HEALTH_WAIT_SECONDS = 300


# --------------------------------------------------------------------------- #
# Where the running app is
# --------------------------------------------------------------------------- #
def install_target() -> tuple[str, Path] | None:
    """(kind, path to replace) for an installed app that can update itself, else None."""
    executable = os.environ.get("FIXITLAB_APP_EXEC", "")
    if not os.environ.get("FIXITLAB_APP_PID", "").isdigit() or not executable:
        return None  # not started by the packaged desktop shell
    if sys.platform == "darwin":
        bundle = next((p for p in Path(executable).parents if p.suffix == ".app"), None)
        text = str(bundle)
        if bundle is None or "/AppTranslocation/" in text or text.startswith("/Volumes/"):
            return None
        kind, target, folder = "mac", bundle, bundle.parent
    elif sys.platform == "win32":
        program = Path(executable)
        if not (program.parent / f"Uninstall {program.stem}.exe").is_file():
            return None  # not put there by our installer: open it for the user instead
        kind, target, folder = "nsis", program, program.parent
    else:
        image = os.environ.get("APPIMAGE", "")
        if not image:
            return None
        kind, target, folder = "linux", Path(image), Path(image).parent
    if not target.exists() or not _writable(folder):
        return None
    return kind, target


def _writable(folder: Path) -> bool:
    """Whether files can really be created there (permission bits alone do not say)."""
    try:
        with tempfile.TemporaryFile(dir=folder, prefix=".fixitlab-write-test-"):
            return True
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# Verify
# --------------------------------------------------------------------------- #
def verified_download() -> tuple[Path, str]:
    """The downloaded installer and its version, re-checked against the signed list."""
    try:
        info = json.loads((updater.downloads_dir() / "last.json").read_text())
    except (OSError, ValueError) as exc:
        raise updater.UpdateError("No downloaded update found") from exc
    path = (updater.downloads_dir() / str(info.get("file", ""))).resolve()
    if updater.downloads_dir().resolve() not in path.parents or not path.is_file():
        raise updater.UpdateError("The downloaded installer is missing")
    version = str(info.get("version", ""))
    current = getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")
    manifest = updater._read_state().get("manifest")
    entry = updater.release_entry(manifest, version, current) if manifest else None
    if entry is None and updater.is_newer(version, current):  # the cached list may be older than the download
        entry = updater.release_entry(updater.fetch_manifest(), version, current)
    if entry is None:
        raise updater.UpdateError("The downloaded installer is out of date or no longer offered. "
                                  "Download the update again.")
    expected = updater._expected_sha256(entry, updater.platform_key())
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 512), b""):
            digest.update(chunk)
    if not expected or digest.hexdigest() != expected:
        path.unlink(missing_ok=True)
        raise updater.UpdateError("The installer does not match the signed checksum and was deleted. Download it again.")
    return path, version


# --------------------------------------------------------------------------- #
# Stage: unpack next to the installed copy, so the swap is a rename
# --------------------------------------------------------------------------- #
def _run(*argv: str) -> None:
    try:
        subprocess.run(list(argv), check=True, capture_output=True, timeout=600)  # noqa: S603 fixed programs
    except (OSError, subprocess.SubprocessError) as exc:
        raise updater.UpdateError(f"Could not prepare the update ({Path(argv[0]).name} failed)") from exc


def _plist(bundle: Path) -> dict:
    with open(bundle / "Contents" / "Info.plist", "rb") as f:
        return plistlib.load(f)


def _stage_mac(dmg: Path, target: Path, version: str) -> Path:
    staged = target.parent / f".{target.stem}-update-{version}.app"
    mount = updater.downloads_dir() / "mount"
    shutil.rmtree(staged, ignore_errors=True)
    mount.mkdir(exist_ok=True)
    _run("/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", str(mount), str(dmg))
    try:
        source = mount / "FixItLab.app"
        if not source.is_dir():
            raise updater.UpdateError("The update does not contain the app")
        _run("/usr/bin/ditto", str(source), str(staged))
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", "-force", str(mount)], capture_output=True, timeout=120)  # noqa: S603
    try:
        _run("/usr/bin/codesign", "--verify", "--deep", "--strict", str(staged))
        new, old = _plist(staged), _plist(target)
        if new.get("CFBundleIdentifier") != old.get("CFBundleIdentifier") \
                or new.get("CFBundleShortVersionString") != version:
            raise updater.UpdateError("The update is not the version it claims to be")
        # Verified against the signed list above, so it may start without a second
        # "downloaded from the internet" prompt (as Sparkle and other updaters do).
        subprocess.run(["/usr/bin/xattr", "-dr", "com.apple.quarantine", str(staged)],  # noqa: S603
                       capture_output=True, timeout=120)
    except Exception:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    return staged


def _stage_linux(image: Path, target: Path, version: str) -> Path:
    staged = target.parent / f".{target.name}.update-{version}"
    shutil.copyfile(image, staged)
    staged.chmod(0o755)
    return staged


# --------------------------------------------------------------------------- #
# Helper scripts (arguments are passed as parameters, never pasted into the text)
# --------------------------------------------------------------------------- #
_POSIX_HELPER = r"""#!/bin/sh
# FixItLab self-update helper.
kind=$1 pid=$2 target=$3 staged=$4 marker=$5 version=$6 db=$7 dbcopy=$8 failed=$9
shift 9
wait_health=$1 datadir=$2
shift 2
old="$target.previous"
trial="$$"  # marks the processes of the version on trial (Linux keeps it in /proc)

launch() {
  if [ "$kind" = mac ]; then
    if [ -n "$datadir" ]; then
      /usr/bin/open -n --env "FIXITLAB_DATA_DIR=$datadir" "$target" --args "$@"
    else
      /usr/bin/open -n "$target" --args "$@"
    fi
  else
    if [ -n "$datadir" ]; then export FIXITLAB_DATA_DIR="$datadir"; fi
    FIXITLAB_UPDATE_TRIAL="$trial" nohup "$target" "$@" >/dev/null 2>&1 &
  fi
}
app_pids() {
  # The install path is compared as plain text: folder names may hold ( ) [ ] + and such.
  # The bundle's programs on macOS, commands starting with the AppImage on Linux.
  if [ "$kind" = mac ]; then match="$target/Contents/"; else match="$target"; fi
  ps -A -ww -o pid=,args= | MATCH="$match" KIND="$kind" awk '{
    pid = $1; sub(/^[ \t]*[0-9]+[ \t]+/, "")
    at = index($0, ENVIRON["MATCH"])
    if (ENVIRON["KIND"] == "mac" ? at > 0 : at == 1) print pid
  }'
  # An AppImage runs its programs from a temporary mount, not from the path above.
  if [ "$kind" = linux ]; then
    grep -lasxz "FIXITLAB_UPDATE_TRIAL=$trial" /proc/[0-9]*/environ 2>/dev/null | cut -d/ -f3
  fi
}
stop_new() {
  # A version that failed to start may be sitting on an error dialog, ignoring a polite
  # request and still holding the single-instance lock: force it after a moment.
  for sig in TERM KILL; do
    for p in $(app_pids); do kill -$sig "$p" 2>/dev/null; done
    n=0
    while [ -n "$(app_pids)" ] && [ $n -lt 5 ]; do n=$((n+1)); sleep 1; done
    [ -z "$(app_pids)" ] && return 0
  done
  return 1
}
say() { echo "$(date '+%H:%M:%S') $*"; }

n=0
while kill -0 "$pid" 2>/dev/null; do
  n=$((n+1))
  if [ $n -gt 120 ]; then say "the app did not close; update abandoned"; rm -rf "$staged"; exit 1; fi
  sleep 1
done
sleep 2
rm -rf "$old"
if ! mv "$target" "$old"; then say "cannot move the old app"; rm -rf "$staged"; launch "$@"; exit 1; fi
if ! mv "$staged" "$target"; then say "cannot move the new app"; mv "$old" "$target"; launch "$@"; exit 1; fi
rm -f "$marker" "$failed"
say "starting $version"
launch "$@"
n=0
while [ $n -lt "$wait_health" ]; do
  if [ "$(cat "$marker" 2>/dev/null)" = "$version" ]; then say "updated to $version"; rm -rf "$old"; exit 0; fi
  if [ $n -ge 30 ] && [ -z "$(app_pids)" ]; then break; fi
  n=$((n+1))
  sleep 1
done
say "$version did not start; restoring the previous version"
# The old program and database go back only when the new one is certainly stopped and
# out of the way. Otherwise leave both as they are: never write under a running app.
if [ ! -e "$old" ]; then say "no previous copy to restore"; exit 1; fi
if ! stop_new; then say "the new version is still running; nothing was restored"; exit 1; fi
broken="$target.failed"
rm -rf "$broken"
if ! mv "$target" "$broken"; then say "cannot move the new version aside; nothing was restored"; exit 1; fi
if ! mv "$old" "$target"; then say "cannot restore the previous version"; mv "$broken" "$target"; exit 1; fi
rm -rf "$broken"
if [ -f "$dbcopy" ]; then
  if cp "$dbcopy" "$db.restore"; then rm -f "$db-wal" "$db-shm"; mv "$db.restore" "$db"
  else say "could not restore the database; the copy is kept at $dbcopy"; rm -f "$db.restore"; fi
fi
echo "$version" > "$failed"
trial=""
launch "$@"
exit 1
"""


def _paths() -> dict:
    data = Path(settings.DATA_DIR)
    return {"marker": data / "update_ok", "failed": data / "update_failed",
            "db": Path(str(settings.DATABASES["default"]["NAME"])), "dbcopy": data / "pre-update.sqlite3",
            "log": data / "logs" / "update.log"}


def _copy_database(source: Path, dest: Path) -> None:
    dest.unlink(missing_ok=True)
    if not source.is_file():
        return
    # Copy beside it first: a copy cut short (full disk, power loss) must not pass for a backup.
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    try:
        src, out = sqlite3.connect(source), sqlite3.connect(part)
        try:
            src.backup(out)
        finally:
            out.close()
            src.close()
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


def _clean_env() -> dict:
    """The relaunched app must start like a fresh one, not inherit this engine's settings."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("FIXITLAB_", "DJANGO_", "ELECTRON_", "_PYI", "_MEI", "JWT_"))}
    env.pop("TZ", None)  # Django set it to UTC for the engine; the app should use the computer's zone
    original = env.pop("LD_LIBRARY_PATH_ORIG", None)  # set by the frozen engine's bootloader
    if original is not None:
        env["LD_LIBRARY_PATH"] = original
    elif getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
    return env


def _app_args() -> list[str]:
    try:
        args = json.loads(os.environ.get("FIXITLAB_APP_ARGS", "[]"))
    except ValueError:
        return []
    return [str(a) for a in args] if isinstance(args, list) else []


def _start_helper(kind: str, target: Path, staged: Path, version: str) -> None:
    paths = _paths()
    pid = os.environ["FIXITLAB_APP_PID"]
    paths["log"].parent.mkdir(parents=True, exist_ok=True)
    script = updater.downloads_dir() / "apply-update.sh"
    script.write_text(_POSIX_HELPER)
    argv = ["/bin/sh", str(script), kind, pid, str(target), str(staged), str(paths["marker"]), version,
            str(paths["db"]), str(paths["dbcopy"]), str(paths["failed"]), str(HEALTH_WAIT_SECONDS),
            os.environ.get("FIXITLAB_APP_DATA_OVERRIDE", ""), *_app_args()]
    with open(paths["log"], "ab") as log:
        subprocess.Popen(argv, env=_clean_env(), start_new_session=True,  # noqa: S603
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd="/")


def _start_windows_installer(installer: Path) -> None:
    """The NSIS installer replaces the app silently and starts it again (--force-run).
    The shell must quit without killing this engine's process tree (see backend.js)."""
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(installer), "/S", "--updated", "--force-run"],  # noqa: S603 verified file
                     env=_clean_env(), creationflags=flags, close_fds=True)


def _ask_shell_to_quit() -> None:
    print(QUIT_LINE, flush=True)


_applying = threading.Lock()


def apply_update() -> dict | None:
    """Start replacing the app. None when this copy cannot update itself."""
    found = install_target()
    if found is None:
        return None
    kind, target = found
    if not _applying.acquire(blocking=False):
        raise updater.UpdateError("The update is already being installed")
    try:
        installer, version = verified_download()
        paths = _paths()
        if kind == "nsis":
            _copy_database(paths["db"], paths["dbcopy"])
            _start_windows_installer(installer)
        else:
            staged = (_stage_mac if kind == "mac" else _stage_linux)(installer, target, version)
            _copy_database(paths["db"], paths["dbcopy"])
            _start_helper(kind, target, staged, version)
    except (OSError, sqlite3.Error) as exc:
        _applying.release()
        raise updater.UpdateError(f"Could not install the update ({exc.__class__.__name__})") from exc
    except Exception:
        _applying.release()
        raise
    # A moment for this request's answer to reach the window.
    threading.Timer(1.5, _ask_shell_to_quit).start()
    return {"restarting": True, "version": version}


# --------------------------------------------------------------------------- #
# Called by the engine at startup
# --------------------------------------------------------------------------- #
def mark_started() -> None:
    """Tell a waiting update helper that this version came up, and tidy up after it."""
    version = getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")
    paths = _paths()
    paths["marker"].write_text(version)
    for old in updater.downloads_dir().glob("FixItLab-*"):
        if f"-{version}-" in old.name:  # the installer of the version now running
            old.unlink(missing_ok=True)


def auto_update_on_start() -> None:
    """With "update automatically" on: install the latest version if it was downloaded earlier, else download
    it in the background. A version is installed automatically only once, so a failed install cannot loop.
    A version the learner chose over the latest waits for them to install it."""
    try:
        if not config_store.load()["auto_update"]:
            return
        version = updater.downloaded_version()
        if version and version != failed_version() and version == updater.pinned_download():
            return
        app = updater.check(force=False).get("app") or {}
        if version and app.get("latest") in (None, "", version):
            tried = updater.downloads_dir() / "auto.txt"
            if install_target() is None or version == failed_version() or (tried.is_file() and tried.read_text() == version):
                return
            tried.write_text(version)
            apply_update()
            return
        if app.get("update_available") and app.get("download_url"):
            jobs.start("app-download", updater.download_app)
    except (updater.UpdateError, OSError, sqlite3.Error):
        logger.warning("automatic update did not run", exc_info=True)


def auto_fetch(res: dict) -> None:
    """With "update automatically" on, act on a check made while the app is open: download a new app version
    (installed at the next start) and add new content packs. A download the learner cancelled stays cancelled
    until the app is opened again, and a version they chose over the latest is not replaced."""
    if res.get("offline") or not config_store.load()["auto_update"]:
        return

    def cancelled(kind: str) -> bool:
        job = jobs.latest(kind)
        return job is not None and job.state == "cancelled"

    app = res.get("app") or {}
    pinned = updater.pinned_download()
    if (app.get("update_available") and app.get("download_url") and not cancelled("app-download")
            and updater.downloaded_version() != app.get("latest")
            and (not pinned or pinned == failed_version())):
        jobs.start("app-download", updater.download_app)
    for pack in res.get("packs") or []:
        if pack.get("update_available") and pack.get("compatible") and not cancelled("pack-install"):
            jobs.start("pack-install", updater.install_pack, pack["id"])
            break  # one at a time; the next check takes the next pack


def failed_version() -> str:
    """The version whose installation was rolled back, until a later update succeeds."""
    try:
        version = _paths()["failed"].read_text().strip()
    except OSError:
        return ""
    current = getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")
    return version if updater.is_newer(version, current) else ""
