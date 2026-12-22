"""Tiny JSON settings store for the setup wizard (lives in the per-user data dir)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from django.conf import settings

_lock = threading.Lock()

DEFAULTS = {
    "setup_complete": False,
    "lab_runtime": "auto",      # auto | docker | simulation
    "ollama_model": "",         # "" = none chosen yet
    "interview_llm": "auto",    # auto | ollama | builtin
    "telemetry": False,         # anonymous "app opened" ping, opt-in only
    "update_channel": "stable",
    "catalog_version": "",      # version of the content the local DB was seeded from
    "packs": {},                # installed content packs: {pack_id: version}
}
_ALLOWED = {
    "lab_runtime": {"auto", "docker", "simulation"},
    "interview_llm": {"auto", "ollama", "builtin"},
    "update_channel": {"stable", "beta"},
}


def _path() -> Path:
    return Path(settings.DATA_DIR) / "config.json"


def load() -> dict:
    with _lock:
        try:
            data = json.loads(_path().read_text())
        except (OSError, ValueError):
            data = {}
    return {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}


def save(updates: dict) -> dict:
    """Validate and persist known keys; unknown keys are ignored."""
    current = load()
    for key, value in updates.items():
        if key not in DEFAULTS:
            continue
        if key in _ALLOWED and value not in _ALLOWED[key]:
            raise ValueError(f"Invalid value for {key}: {value!r}")
        if key in ("setup_complete", "telemetry") and not isinstance(value, bool):
            raise ValueError(f"{key} must be a boolean")
        if key == "packs" and not (isinstance(value, dict) and all(
                isinstance(k, str) and isinstance(v, str) for k, v in value.items())):
            raise ValueError("packs must map pack ids to version strings")
        if key == "catalog_version" and not isinstance(value, str):
            raise ValueError("catalog_version must be a string")
        if key == "ollama_model" and (not isinstance(value, str) or len(value) > 100):
            raise ValueError("ollama_model must be a short string")
        current[key] = value
    with _lock:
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
