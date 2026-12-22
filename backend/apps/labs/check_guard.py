"""Attempt cap and cool-down for answer-style lab checks.

Wireshark and Nmap labs are graded on values the learner records (a frame number, an
IP, a choice) and the Check endpoints answer pass/fail per task. With no cap a script
can record a guess, call Check, read which finding is wrong and repeat: a multiple
choice falls in a handful of calls and a number in a few hundred.

State is kept per lab session in the Django cache (same pattern as
`apps.accounts.login_lockout`, which is not a DRF throttle and therefore also works
under `config.test_settings`):

* the first FREE_FAILS failed checks in a window are never penalised, so ordinary
  "try, look at the capture, try again" use is unaffected;
* each further failure inside the window starts a lock of BASE_LOCK seconds that
  doubles on every consecutive lock up to MAX_LOCK;
* a lock is checked BEFORE the answer is evaluated, so a correct guess during a lock
  is refused too;
* a pass clears the state; the session ending discards it with the session id.

If the cache is unavailable the guard fails open and logs, like the other
cache-backed guards.
"""
from __future__ import annotations

import logging
import time

from django.core.cache import cache

logger = logging.getLogger(__name__)

# Technologies whose checks compare learner-recorded answers.
ANSWER_CHECK_TECHNOLOGIES = frozenset({"wireshark", "nmap"})

FREE_FAILS = 10
FAILURE_WINDOW = 30 * 60
BASE_LOCK = 60
MAX_LOCK = 10 * 60
LEVEL_TTL = 24 * 60 * 60


def applies_to(scenario) -> bool:
    tech = getattr(scenario, "technology", None)
    return (getattr(tech, "slug", "") or "") in ANSWER_CHECK_TECHNOLOGIES


def _keys(session_id):
    sid = str(session_id)
    return f"labcheck:fails:{sid}", f"labcheck:until:{sid}", f"labcheck:level:{sid}"


def retry_after(session_id) -> int:
    """Seconds the session's checks are still locked for, 0 when they are not."""
    try:
        until = cache.get(_keys(session_id)[1])
        if not until:
            return 0
        return max(0, min(MAX_LOCK, int(until - time.time()) + 1))
    except Exception:
        logger.warning("lab check guard read failed (failing open)", exc_info=True)
        return 0


def record_failure(session_id) -> int:
    """Count a failed check. Returns the lock length it started (0 if none)."""
    try:
        fails_k, until_k, level_k = _keys(session_id)
        cache.add(fails_k, 0, FAILURE_WINDOW)
        try:
            count = cache.incr(fails_k)
        except ValueError:
            cache.set(fails_k, 1, FAILURE_WINDOW)
            count = 1
        if count <= FREE_FAILS:
            return 0
        level = int(cache.get(level_k) or 0)
        duration = min(MAX_LOCK, BASE_LOCK * (2 ** level))
        cache.set(until_k, time.time() + duration, duration)
        cache.set(level_k, level + 1, LEVEL_TTL)
        return duration
    except Exception:
        logger.warning("lab check guard write failed (failing open)", exc_info=True)
        return 0


def reset(session_id) -> None:
    try:
        cache.delete_many(list(_keys(session_id)))
    except Exception:
        logger.warning("lab check guard reset failed", exc_info=True)


def locked_response(seconds: int):
    from rest_framework.response import Response

    resp = Response(
        {
            "passed": False,
            "error_code": "check_cooldown",
            "retry_after": seconds,
            "message": (
                f"Too many checks without a pass. Re-read the capture or scan output and "
                f"try again in {seconds} seconds."
            ),
        },
        status=429,
    )
    resp["Retry-After"] = str(seconds)
    return resp
