"""Interface preferences kept by the engine.

The window's own storage belongs to one web address, and the port changes when the
usual one is busy, so theme, drafts and panel sizes are mirrored here.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from django.conf import settings

MAX_BYTES = 2 * 1024 * 1024
_lock = threading.Lock()


def _path() -> Path:
    return Path(settings.DATA_DIR) / "ui-state.json"


def load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        if isinstance(data["rev"], int) and isinstance(data["values"], dict):
            return {"rev": data["rev"], "values": data["values"]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"rev": 0, "values": {}}


def save(values) -> int:
    if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
        raise ValueError("values must map names to text")
    if len(json.dumps(values).encode("utf-8", "replace")) > MAX_BYTES:
        raise ValueError("Too much interface data to save")
    with _lock:
        rev = load()["rev"] + 1
        fd, tmp = tempfile.mkstemp(dir=_path().parent, prefix=".ui-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"rev": rev, "values": values}, f)
            os.replace(tmp, _path())
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    return rev
