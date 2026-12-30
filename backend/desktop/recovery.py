"""Copies of the database: listing them, going back to one, and what to offer when the database will not open.

Nothing here deletes the learner's data. A database that is replaced, damaged or not, is moved into
``backups/replaced-<time>.sqlite3`` and stays there.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings

from . import config_store
from .backup_history import BackupError

logger = logging.getLogger(__name__)

COPY_RE = re.compile(r"(before|replaced)-[A-Za-z0-9._-]{1,60}\.sqlite3")
SIDE_FILES = ("-wal", "-shm", "-journal")


def database() -> Path:
    return Path(str(settings.DATABASES["default"]["NAME"]))


def folder() -> Path:
    return Path(settings.DATA_DIR) / "backups"


def _marker() -> Path:
    return Path(settings.DATA_DIR) / "restore-pending.json"


def healthy(path: Path) -> bool:
    """False only for a file SQLite says is not a sound database. A busy one counts as sound."""
    if not path.is_file() or not path.stat().st_size:
        return False
    try:
        with closing(sqlite3.connect(path)) as db:
            return db.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    except sqlite3.OperationalError as exc:
        return "locked" in str(exc) or "busy" in str(exc)
    except sqlite3.DatabaseError:
        return False


def list_copies() -> list[dict]:
    """Newest first."""
    if not folder().is_dir():
        return []
    found = [p for p in folder().iterdir() if COPY_RE.fullmatch(p.name) and p.is_file()]
    return [
        {"name": p.name, "size": p.stat().st_size,
         "created": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat()}
        for p in sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)
    ]


def _copy_path(name) -> Path:
    if not isinstance(name, str) or not COPY_RE.fullmatch(name) or not (folder() / name).is_file():
        raise BackupError("That copy is not there.")
    return folder() / name


def pending() -> str | None:
    try:
        name = json.loads(_marker().read_text()).get("name")
    except (OSError, ValueError, AttributeError):
        return None
    return name if isinstance(name, str) else None


def request_restore(name) -> None:
    """Go back to a copy at the next start: the database cannot be swapped while it is open."""
    if not healthy(_copy_path(name)):
        raise BackupError("That copy is damaged and cannot be restored.")
    part = _marker().with_suffix(".part")
    part.write_text(json.dumps({"name": name}))
    os.replace(part, _marker())


def cancel_restore() -> None:
    _marker().unlink(missing_ok=True)


def _set_aside() -> list[tuple[Path, Path]]:
    """Move the current database and its side files into backups/. Returns what moved, to undo."""
    current = database()
    if not current.exists():
        return []
    folder().mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    dest, n = folder() / f"replaced-{stamp}.sqlite3", 1
    while dest.exists():
        n += 1
        dest = folder() / f"replaced-{stamp}-{n}.sqlite3"
    moved = []
    for suffix in ("", *SIDE_FILES):
        src = current.with_name(current.name + suffix)
        if src.exists():
            target = dest.with_name(dest.name + suffix)
            os.replace(src, target)
            moved.append((src, target))
    return moved


def restore_copy(name) -> None:
    """Replace the database with a copy. Only call while nothing has the database open."""
    source = _copy_path(name)
    if not healthy(source):
        raise BackupError("That copy is damaged and cannot be restored.")
    staged = database().with_name(database().name + ".restoring")
    staged.unlink(missing_ok=True)
    from .self_update import _copy_database

    _copy_database(source, staged)  # complete on disk before anything is moved
    moved = _set_aside()
    try:
        os.replace(staged, database())
    except OSError:
        for original, now in moved:
            os.replace(now, original)
        raise
    # The copy may hold older content: merge the shipped catalog into it again.
    config_store.save({"catalog_version": ""})


def apply_pending() -> str | None:
    """At startup: carry out a restore asked for earlier. A failure leaves the database as it was."""
    name = pending()
    if name is None:
        return None
    try:
        restore_copy(name)
    except (BackupError, OSError, sqlite3.Error):
        logger.exception("Could not restore %s; keeping the current database", name)
        name = None
    cancel_restore()
    return name


def apply_choice(choice: str) -> None:
    """What the person picked on the recovery screen (FIXITLAB_RECOVER)."""
    if choice.startswith("restore:"):
        restore_copy(choice.split(":", 1)[1])
    elif choice == "reset":
        _set_aside()
        config_store.save({"setup_complete": False, "app_version": "", "catalog_version": ""})


def check_database(choice: str = "") -> None:
    """Stop before touching a damaged database, unless the person chose to carry on."""
    path = database()
    if choice != "ignore" and path.is_file() and path.stat().st_size and not healthy(path):
        raise sqlite3.DatabaseError("The database is damaged.")


def describe_failure(exc: BaseException) -> dict:
    """What the app needs to show the recovery screen."""
    path = database()
    damaged = path.is_file() and path.stat().st_size > 0 and not healthy(path)
    copies = [c for c in list_copies() if healthy(folder() / c["name"])]
    return {"reason": "damaged" if damaged else "failed", "message": str(exc)[:300], "copies": copies[:5]}
