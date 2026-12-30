"""Opt-in version report: which app version and operating system, nothing that says who.

Off until the user says yes. The request body is {"version": "1.2.3", "os": "macos"}:
no machine id, user id, name or anything derived from them. The one report after an
update also carries "from": the version this install reported before, so upgrades can
be counted. Only a version that was itself reported (so, with consent) is ever sent.

With no identifier the website cannot tell two reports apart, so the app does it:
it reports each version at most once per calendar month (UTC) and tries at most
once a day. The monthly total for a version is therefore the number of opted-in
installs that ran it in that month. An install that updates during a month is
counted under both versions; one that is reinstalled or loses its data folder can
be counted twice.

Failures (offline, website down, storage not set up) are silent.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import tempfile
import threading
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings

from . import config_store, updater

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 5
_VERSION = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}")
_lock = threading.Lock()


def os_name() -> str:
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")


def _state_path() -> Path:
    return Path(settings.DATA_DIR) / "version_report.json"


def _load_state() -> dict:
    try:
        data = json.loads(_state_path().read_text())
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def _save_state(state: dict) -> None:
    path = _state_path()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".version-report-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """The report goes to the one configured address or nowhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _post(url: str, body: dict) -> None:
    if not url.lower().startswith("https://") and not os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS"):
        raise ValueError("The version report must be sent over HTTPS")
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "FixItLab-Desktop"})
    with urllib.request.build_opener(_NoRedirects).open(req, timeout=TIMEOUT_SECONDS):
        pass  # any 2xx; other answers raise


def maybe_send(now: datetime | None = None) -> bool:
    """Send this month's report for this version if the user agreed and it is still due. Never raises."""
    try:
        with _lock:
            url = getattr(settings, "VERSION_REPORT_URL", "")
            version = str(getattr(settings, "FIXITLAB_APP_VERSION", ""))
            if config_store.load()["version_report"] != "yes" or not url or not _VERSION.fullmatch(version):
                return False
            now = now or datetime.now(timezone.utc)
            month, today = now.strftime("%Y-%m"), now.strftime("%Y-%m-%d")
            state = _load_state()
            sent = state.get("sent") if state.get("month") == month else None
            sent = sent if isinstance(sent, list) else []
            if version in sent or state.get("tried") == [today, version]:
                return False
            # Recorded before sending: an app that cannot write its data folder sends nothing.
            last = state.get("last")
            last = last if isinstance(last, str) and _VERSION.fullmatch(last) else ""
            state = {"month": month, "sent": sent, "tried": [today, version], "last": last}
            _save_state(state)
            upgraded = {"from": last} if last and updater.is_newer(version, last) else {}
            _post(url, {"version": version, "os": os_name(), **upgraded})
            _save_state({**state, "sent": [*sent, version], "last": version})
            return True
    except Exception as exc:  # offline or refused: not the user's problem
        logger.debug("version report not sent: %s", exc)
        return False


def send_in_background() -> None:
    threading.Thread(target=maybe_send, daemon=True, name="fxl-version-report").start()
