"""Starting and stopping cleanly: database copy before an upgrade, lab containers on quit,
and leaving when the app that started the engine is gone."""
from __future__ import annotations

import logging
import os
import signal
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from django.conf import settings

from . import config_store

logger = logging.getLogger(__name__)
KEPT_COPIES = 2
LIVE = ("PROVISIONING", "RUNNING")


def refuse_newer_database() -> None:
    """Stop before this version writes to data a newer one has changed in ways it does not know.

    Call before anything touches the database. Both signs are required, so that a database put back
    from a copy (after a failed update) still opens: a newer app ran here, and the database records
    schema changes this build does not have."""
    from django.db import connection
    from django.db.migrations.loader import MigrationLoader

    from .updater import is_newer

    version = str(getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0"))
    previous = config_store.load()["app_version"]
    if not previous or not is_newer(previous, version):
        return
    loader = MigrationLoader(connection, ignore_no_migrations=True)
    replaced = {tuple(old) for m in loader.disk_migrations.values() for old in m.replaces}
    unknown = [key for key in loader.applied_migrations
               if key[0] in loader.migrated_apps and key not in loader.disk_migrations and key not in replaced]
    if not unknown:
        return
    connection.close()
    logger.error("The database has changes from FixItLab %s that %s does not know: %s", previous, version, unknown[:5])
    raise SystemExit(f"This is FixItLab {version}, but your data was last used with FixItLab {previous}, which is newer. "
                     f"Nothing was changed. Install FixItLab {previous} or later to carry on.")


def backup_before_upgrade() -> Path | None:
    """Copy the database before a new version migrates it. Covers every way of updating,
    including a Windows installer or an app replaced by hand."""
    version = str(getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0"))
    previous = config_store.load()["app_version"]
    if previous == version:
        return None
    database = Path(str(settings.DATABASES["default"]["NAME"]))
    copy = None
    if database.is_file() and database.stat().st_size:
        from .self_update import _copy_database

        folder = Path(settings.DATA_DIR) / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        copy = folder / f"before-{version}.sqlite3"
        try:
            _copy_database(database, copy)
        except (OSError, sqlite3.Error) as exc:
            # Without the copy, do not upgrade the database: stop and say why.
            logger.error("Could not copy the database before upgrading: %s", exc)
            raise SystemExit("FixItLab could not save a copy of your data before upgrading. "
                             "Free some disk space and start it again.") from exc
        for old in sorted(folder.glob("before-*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)[KEPT_COPIES:]:
            old.unlink(missing_ok=True)
        logger.info("Saved a copy of the database before upgrading from %s to %s", previous or "an older version", version)
    config_store.save({"app_version": version})
    return copy


def _docker_client():
    import docker

    return docker.from_env(timeout=10)


def stop_lab_containers() -> int:
    """Stop the lab containers this installation started. Containers of any other FixItLab
    on the same Docker (their session is not in this database) are left alone."""
    from apps.labs.models import LabSession

    # Go by how each lab was started, not by today's runtime setting: the learner may have
    # switched to simulation while a container lab was still running.
    live = {str(s.id): s for s in LabSession.objects.filter(status__in=LIVE).exclude(provider="simulation")}
    if not live:
        return 0
    try:
        client = _docker_client()
        mine = [c for c in client.containers.list(all=True, filters={"label": "fixitlab.session_id"})
                if c.labels.get("fixitlab.session_id") in live]
    except Exception:  # Docker stopped or unreachable: nothing we can do, and quitting must not hang
        logger.warning("Could not reach Docker to stop lab containers", exc_info=True)
        return 0

    def remove(container) -> str | None:
        try:
            container.stop(timeout=3)
            container.remove(force=True, v=True)
            return container.labels["fixitlab.session_id"]
        except Exception:
            logger.warning("Could not remove lab container %s", container.id[:12], exc_info=True)
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        removed = [sid for sid in pool.map(remove, mine) if sid]
    for sid in set(removed):
        try:
            client.networks.get(f"fxl-net-{sid[:12]}").remove()
        except Exception:
            pass  # no per-session network for this lab
        live[sid].mark_terminated()
    return len(removed)


def shutdown_cleanup() -> int:
    """Everything that must not outlive the app."""
    try:
        stopped = stop_lab_containers()
    except Exception:
        logger.warning("Cleanup on quit failed", exc_info=True)
        stopped = 0
    try:
        from . import ollama

        ollama.stop_server_we_started()
    except Exception:
        logger.warning("Could not stop the local AI model server", exc_info=True)
    return stopped


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0x102  # still running
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def watch_parent(pid: int | None = None, interval: float = 2.0, on_gone=None) -> threading.Thread | None:
    """Exit if the app that started the engine disappears (crash, force quit), so no engine
    is left running with no window."""
    raw = os.environ.get("FIXITLAB_PARENT_PID", "")
    pid = pid or (int(raw) if raw.isdigit() else None)
    if not pid:
        return None  # run from a terminal, not by the app

    def leave():
        logger.warning("The app has gone; stopping the engine")
        shutdown_cleanup()
        if sys.platform != "win32":
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(5)
        os._exit(0)

    def run():
        while _alive(pid):
            time.sleep(interval)
        (on_gone or leave)()

    thread = threading.Thread(target=run, name="fxl-parent-watch", daemon=True)
    thread.start()
    return thread
