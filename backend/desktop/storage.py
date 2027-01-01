"""Settings > Disk space: what takes room in the data folder, and clearing old history.

Sizes are measured only when the page asks. Clearing never touches progress, scores, reports, notes or certificates.
Removing downloads (models, voices, installers, content packs) is downloads.py's job.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Sum, TextField
from django.db.models.functions import Cast, Length

logger = logging.getLogger(__name__)

# Top-level names in the data folder, by what a person would call them. Anything else counts as "Other files".
_BUCKETS = (
    ("database", "Database: progress, history, notes and the app's content", ("fixitlab.sqlite3",)),
    ("copies", "Copies of the database made before updates", ("pre-update.sqlite3",)),
    ("backups", "Automatic backups", ("backups",)),
    ("media", "Your uploads and recordings", ("media",)),
    ("questions", "Your question banks", ("question_packs",)),
    ("voices", "Downloaded voices and speech recognition", ("speech",)),
    ("ai", "Local AI server and models kept by this app", ("ollama",)),
    ("components", "Optional components you downloaded", ("components",)),
    ("packs", "Content packs", ("scenario_packs",)),
    ("downloads", "Downloaded installers", ("downloads",)),
    ("workspaces", "Workspaces", ("workspaces",)),
    ("logs", "Log files", ("logs",)),
    ("cache", "Temporary files and open console state", ("cache",)),
)


def _tree_size(path: str) -> int:
    """Bytes of a file or folder. Links are not followed: what they point at is not ours."""
    total, stack = 0, [path]
    while stack:
        here = stack.pop()
        try:
            if os.path.islink(here):
                continue
            if os.path.isfile(here):
                total += os.path.getsize(here)
                continue
            with os.scandir(here) as entries:
                stack.extend(entry.path for entry in entries)
        except OSError:
            continue  # removed while we looked, or not readable
    return total


def breakdown() -> dict:
    data = Path(settings.DATA_DIR)
    sizes: dict[str, int] = {}
    try:
        names = os.listdir(data)
    except OSError:
        names = []
    for name in names:
        # "fixitlab.sqlite3-wal" belongs to the database.
        key = next((k for k, _, wanted in _BUCKETS
                    if name in wanted or any(name.startswith(f"{w}-") for w in wanted)), "other")
        sizes[key] = sizes.get(key, 0) + _tree_size(str(data / name))
    labels = {key: label for key, label, _ in _BUCKETS} | {"other": "Other files"}
    parts = [{"id": key, "label": labels[key], "bytes": sizes[key]} for key in labels if sizes.get(key)]
    parts.sort(key=lambda p: -p["bytes"])
    return {"total": sum(sizes.values()), "parts": parts, "history": history()}


def _finished_sessions():
    from apps.labs.models import LabSession

    return LabSession.objects.exclude(status__in=("RUNNING", "PROVISIONING"))


def _commands():
    from apps.labs.models import CommandHistory

    return CommandHistory.objects.filter(session__in=_finished_sessions())


def _recordings():
    from apps.labs.models import SessionRecording

    return SessionRecording.objects.filter(session__in=_finished_sessions())


def _snapshots():
    return _finished_sessions().exclude(simulation_snapshot={})


def _transcripts():
    from apps.interviews.models import InterviewMessage

    return InterviewMessage.objects.exclude(round__status="in_progress")


def _old_logs() -> list[Path]:
    data = getattr(settings, "DATA_DIR", None)  # only the desktop app has one
    if not data:
        return []
    folder = Path(data) / "logs"
    return [p for p in folder.glob("*") if p.is_file() and not p.is_symlink()] if folder.is_dir() else []


def history() -> list[dict]:
    text = lambda qs, *fields: sum((qs.aggregate(n=Sum(Length(Cast(f, TextField()))))["n"] or 0) for f in fields)  # noqa: E731
    return [
        {"id": "commands", "label": "Terminal commands and their output from finished labs",
         "count": _commands().count(), "bytes": text(_commands(), "command", "output"),
         "keeps": "Progress, scores and solved labs stay."},
        {"id": "replays", "label": "Session replays of finished labs",
         "count": _recordings().count(), "bytes": text(_recordings(), "events"),
         "keeps": "Progress and scores stay; those labs can no longer be replayed."},
        {"id": "lab-state", "label": "Saved machines of finished labs",
         "count": _snapshots().count(), "bytes": text(_snapshots(), "simulation_snapshot"),
         "keeps": "Progress stays. Files left on a finished lab's machine are gone."},
        {"id": "transcripts", "label": "Interview transcripts of finished rounds",
         "count": _transcripts().count(), "bytes": text(_transcripts(), "content"),
         "keeps": "Scores and reports stay."},
        {"id": "logs", "label": "Log files", "count": len(_old_logs()),
         "bytes": sum(_tree_size(str(p)) for p in _old_logs()), "keeps": "Only needed when reporting a problem."},
    ]


def _truncate_logs() -> None:
    for path in _old_logs():
        try:
            if path.suffix == ".log":
                os.truncate(path, 0)  # the running app holds it open
            else:
                path.unlink()
        except OSError:
            logger.warning("could not clear %s", path.name, exc_info=True)


_CLEAR = {
    "commands": lambda: _commands().delete(),
    "replays": lambda: _recordings().delete(),
    "lab-state": lambda: _snapshots().update(simulation_snapshot={}),
    "transcripts": lambda: _transcripts().delete(),
    "logs": _truncate_logs,
}


def clear(ids: list[str]) -> dict:
    wanted = [i for i in ids if i in _CLEAR]
    if not wanted:
        raise ValueError("Nothing to clear was chosen")
    with transaction.atomic():
        for item in wanted:
            _CLEAR[item]()
    # Give the space back to the disk: SQLite keeps freed pages until the file is rebuilt.
    if connection.vendor == "sqlite" and not connection.in_atomic_block:
        try:
            with connection.cursor() as cursor:
                cursor.execute("VACUUM")
                cursor.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:  # noqa: BLE001 - busy database: the rows are gone, the space is reused later
            logger.warning("could not compact the database", exc_info=True)
    return {"cleared": wanted, **breakdown()}
