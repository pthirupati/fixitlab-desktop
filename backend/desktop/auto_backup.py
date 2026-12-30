"""A weekly backup file of the learner's progress, written without being asked.

Only files this module names itself are ever removed.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings

from . import backup, config_store
from .backup_history import BackupError

logger = logging.getLogger(__name__)

NAME_RE = re.compile(r"fixitlab-auto-\d{8}-\d{6}\.json")
EVERY_SECONDS = 7 * 24 * 60 * 60
_lock = threading.Lock()


def default_folder() -> Path:
    return Path(settings.DATA_DIR) / "backups" / "auto"


def folder() -> Path:
    chosen = config_store.load()["backup_folder"]
    return Path(chosen) if chosen else default_folder()


def list_files() -> list[dict]:
    """Newest first. The time comes from the name, which copying a folder does not change."""
    try:
        found = sorted((p for p in folder().iterdir() if NAME_RE.fullmatch(p.name) and p.is_file()),
                       key=lambda p: p.name, reverse=True)
        return [{"name": p.name, "size": p.stat().st_size, "created": _made(p).isoformat()} for p in found]
    except (OSError, ValueError):
        return []


def _made(path: Path) -> datetime:
    return datetime.strptime(path.name, "fixitlab-auto-%Y%m%d-%H%M%S.json").replace(tzinfo=timezone.utc)


def _has_progress(data: dict) -> bool:
    """An empty backup (a new or reset install) must not push older, fuller ones out."""
    keys = ("scenarios", "tutorials", "lesson_steps", "lab_sessions", "notes", "bookmarks", "interviews",
            "projects", "certificates", "workspaces")
    return any(data.get(k) for k in keys)


def write(user) -> Path | None:
    """Write a backup now and drop the oldest beyond the number kept. None if there is nothing to save."""
    with _lock:
        target = folder()
        if target == default_folder():
            target.mkdir(parents=True, exist_ok=True)
        elif not target.is_dir():  # an unplugged drive: do not create a folder on the mount point
            raise BackupError(f"The backup folder is not there: {target}")
        data = backup.export_backup(user, str(getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0")))
        if not _has_progress(data):
            return None
        dest = target / f"fixitlab-auto-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.json"
        fd, tmp = tempfile.mkstemp(dir=target, prefix=".fixitlab-", suffix=".part")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(data, out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        for old in list_files()[config_store.load()["backup_keep"]:]:
            (target / old["name"]).unlink(missing_ok=True)
        return dest


def run_if_due(now: float | None = None) -> Path | None:
    """For the scheduler: never raises."""
    try:
        if not config_store.load()["auto_backup"]:
            return None
        files = list_files()
        if files and (now or time.time()) - datetime.fromisoformat(files[0]["created"]).timestamp() < EVERY_SECONDS:
            return None
        from .local_user import ensure_local_user

        return write(ensure_local_user())
    except Exception:
        logger.warning("Could not write the automatic backup", exc_info=True)
        return None
    finally:
        if threading.current_thread() is not threading.main_thread():
            from django.db import close_old_connections

            close_old_connections()


def set_folder(value) -> None:
    """"" for the default, else an existing folder that can be written to."""
    if not isinstance(value, str):
        raise BackupError("Give the folder as a full path.")
    value = value.strip()
    if value:
        path = Path(value)
        if not path.is_absolute() or not path.is_dir():
            raise BackupError("Give the full path of a folder that exists.")
        try:
            with tempfile.TemporaryFile(dir=path):
                pass
        except OSError as exc:
            raise BackupError("FixItLab cannot write to that folder.") from exc
    config_store.save({"backup_folder": value})


def read(name) -> dict:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise BackupError("That backup is not there.")
    path = folder() / name
    try:
        if path.stat().st_size > backup.MAX_BYTES:
            raise BackupError("The backup file is too large.")
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        if isinstance(exc, BackupError):
            raise
        raise BackupError("That backup is missing or damaged.") from exc
