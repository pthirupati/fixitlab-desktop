"""Settings > Erase my data: remove everything the learner has written or recorded on this computer.

The database is open while the app runs, so the request is noted and carried out at the next start,
before anything opens it. Downloaded models, voices and installers hold nothing personal and stay, as
does anything saved outside the data folder (exported backups, a backup folder chosen elsewhere).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

# Relative to the data folder. Patterns, so database side files and the copies made before updates go too.
PERSONAL = ("fixitlab.sqlite3*", "pre-update.sqlite3*", "backups", "media", "cache", "logs",
            "config.json", "ui-state.json")
WORKSPACES = "workspaces"


def _marker(data: Path) -> Path:
    return data / "erase-pending.json"


def request(data: Path, *, workspaces: bool) -> None:
    part = _marker(data).with_suffix(".part")
    part.write_text(json.dumps({"workspaces": bool(workspaces)}))
    os.replace(part, _marker(data))


def pending(data: Path) -> bool:
    return _marker(data).is_file()


def cancel(data: Path) -> None:
    _marker(data).unlink(missing_ok=True)


def apply_pending(data: Path) -> bool:
    """Carry out a requested erase. The request is kept until everything is gone, so a file that
    could not be removed is tried again at the next start."""
    if not pending(data):
        return False
    try:
        wanted = json.loads(_marker(data).read_text())
    except (OSError, ValueError):
        wanted = {}
    patterns = [*PERSONAL, *([WORKSPACES] if isinstance(wanted, dict) and wanted.get("workspaces") else [])]
    left = []
    for pattern in patterns:
        for path in data.glob(pattern):
            try:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            except OSError:
                left.append(path.name)
    for name in ("media", "logs", "cache"):
        (data / name).mkdir(exist_ok=True)
    if left:
        logger.warning("Could not erase %s; trying again at the next start", left)
    else:
        cancel(data)
    return True
