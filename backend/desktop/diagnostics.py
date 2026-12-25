"""Support diagnostics: versions and recent log errors, with anything private removed."""
from __future__ import annotations

import platform
import re
from pathlib import Path

from django.conf import settings

from .runtime import resolve_lab_runtime

MAX_READ_BYTES = 200_000
MAX_LINES = 15
MAX_LINE_CHARS = 300

# Only the header line of an error record: tracebacks can quote learner input.
_ERROR_LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ (ERROR|CRITICAL) ")

_REDACTIONS = (
    # "password=x", "token: x", "Authorization: Bearer x", "'api_key': 'x'"
    (re.compile(r"(?i)\b([\w-]*(?:password|passwd|secret|token|authorization|api[_-]?key|cookie|sessionid)[\w-]*)"
                r"(['\"]?\s*[:=]\s*).*"), r"\1\2[redacted]"),
    (re.compile(r"(?i)\bbearer\s+\S+"), "Bearer [redacted]"),
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "[email]"),
    (re.compile(r"(https?://[^\s?#'\"]+)[?#][^\s'\"]*"), r"\1?[redacted]"),
    (re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "[redacted]"),
    (re.compile(r"(?<![A-Za-z0-9+_-])(?=[A-Za-z+_-]*\d)[A-Za-z0-9+_-]{32,}={0,2}"), "[redacted]"),
    # Home folders carry the person's account name.
    (re.compile(r"(?i)((?:/Users|/home|[A-Z]:\\+Users)[/\\]+)[^/\\'\"\n:]+"), r"\1[user]"),
)


def redact(line: str) -> str:
    for secret, label in ((str(settings.DATA_DIR), "<data>"), (str(Path.home()), "~")):
        if len(secret) > 1:
            line = line.replace(secret, label)
    for pattern, repl in _REDACTIONS:
        line = pattern.sub(repl, line)
    return line[:MAX_LINE_CHARS]


def _errors_in(path: Path) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - MAX_READ_BYTES))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [redact(x) for x in text.splitlines() if _ERROR_LINE.match(x)][-MAX_LINES:]


def recent_errors() -> list[str]:
    """Engine and app-window errors, oldest first (both logs start each line with the time)."""
    logs = Path(settings.DATA_DIR) / "logs"
    return sorted(_errors_in(logs / "fixitlab.log") + _errors_in(logs / "shell.log"),
                  key=lambda line: line[:23])[-MAX_LINES:]


def startup_line() -> str:
    """The app window's last launch measurement, if it has logged one."""
    try:
        lines = (Path(settings.DATA_DIR) / "logs" / "shell.log").read_text("utf-8", "replace").splitlines()
    except OSError:
        return ""
    return next((redact(x.split(" startup: ", 1)[1]) for x in reversed(lines) if " startup: " in x), "")


def collect(version: str) -> dict:
    return {
        "version": version,
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "lab_runtime": resolve_lab_runtime(),
        "startup": startup_line(),
        "recent_errors": recent_errors(),
    }
