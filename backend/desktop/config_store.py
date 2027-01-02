"""Tiny JSON settings store for the setup wizard (lives in the per-user data dir)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from django.conf import settings

# Re-entrant and held across read + write: the setup screen and the background jobs
# (content refresh, pack install) all save here, and must not undo each other.
_lock = threading.RLock()

DEFAULTS = {
    "setup_complete": False,
    "lab_runtime": "auto",      # auto | docker | simulation
    "ollama_model": "",         # "" = none chosen yet
    "interview_llm": "auto",    # auto | ollama | builtin
    "downloaded_models": {},    # Ollama models THIS app downloaded: {name: digest}. Only these may be removed
    "installed_tools": {},      # tools an earlier version installed: {"ollama": "inode|folder"}. Only these may be removed
    "ai_setup": "",             # "pending" = local AI was asked for and is not set up yet: carried on at start
    "offer_model_removal": True,  # ask after an interview whether to free the downloaded models
    "version_report": "",       # "" = not asked yet | yes | no. Only "yes" sends anything (version_report.py)
    "update_channel": "stable",
    "auto_update": False,       # download and install app updates without being asked
    "catalog_version": "",      # version of the content the local DB was seeded from
    "packs": {},                # installed content packs: {pack_id: version}
    "app_version": "",          # version that last opened the database
    "change_mode": "enforced",  # enforced | relaxed: whether labs refuse major actions without an approved change
    "auto_backup": True,        # write a weekly backup file of progress
    "backup_folder": "",        # "" = backups/auto in the data folder
    "backup_keep": 5,           # automatic backups kept
}
_ALLOWED = {
    "lab_runtime": {"auto", "docker", "simulation"},
    "change_mode": {"enforced", "relaxed"},
    "interview_llm": {"auto", "ollama", "builtin"},
    "update_channel": {"stable", "beta"},
    "ai_setup": {"", "pending"},
    "version_report": {"", "yes", "no"},
}


def _path() -> Path:
    return Path(settings.DATA_DIR) / "config.json"


def load() -> dict:
    with _lock:
        try:
            data = json.loads(_path().read_text())
        except (OSError, ValueError):
            data = {}
    if not isinstance(data, dict):  # damaged or hand-edited: start from the defaults
        data = {}
    # A value of the wrong type would break every screen that reads it: ignore it.
    return {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS and isinstance(v, type(DEFAULTS[k]))}}


def save(updates: dict) -> dict:
    """Validate and persist known keys; unknown keys are ignored."""
    with _lock:
        current = load()
        for key, value in updates.items():
            if key not in DEFAULTS:
                continue
            if key in _ALLOWED and not (isinstance(value, str) and value in _ALLOWED[key]):
                raise ValueError(f"Invalid value for {key}: {value!r}")
            if key in ("setup_complete", "offer_model_removal", "auto_update", "auto_backup") and not isinstance(value, bool):
                raise ValueError(f"{key} must be a boolean")
            if key in ("packs", "downloaded_models", "installed_tools") and not (isinstance(value, dict) and all(
                    isinstance(k, str) and isinstance(v, str) for k, v in value.items())):
                raise ValueError(f"{key} must map names to strings")
            if key in ("catalog_version", "app_version") and not isinstance(value, str):
                raise ValueError(f"{key} must be a string")
            if key == "ollama_model" and (not isinstance(value, str) or len(value) > 100):
                raise ValueError("ollama_model must be a short string")
            if key == "backup_keep" and not (type(value) is int and 1 <= value <= 52):
                raise ValueError("backup_keep must be a number from 1 to 52")
            if key == "backup_folder" and not (isinstance(value, str) and (not value or os.path.isabs(value))):
                raise ValueError("backup_folder must be a full path")
            current[key] = value
        path = _path()
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(current, f, indent=2)
            os.replace(tmp, path)  # atomic: a crash never leaves a half-written file
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    return current
