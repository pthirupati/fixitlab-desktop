"""Per-account progressive login lockout (security hardening pass 2, item 2).

`common.throttles.LoginRateThrottle` keys on IP + email, so credential guessing
spread across many source addresses was uncapped. This module adds a second limiter
keyed on the **email alone**:

* LOCK_THRESHOLD failures inside FAILURE_WINDOW seconds start a lock.
* Each consecutive lock doubles (BASE_LOCK, 2x, 4x ...) up to MAX_LOCK. The cap is
  deliberately short: anyone who knows a victim's email can trigger a lock, so it
  must not be a lever for long denial of service. Password reset and the admin
  unlock endpoint clear it immediately.
* The state is keyed on a hash of the normalised email and is kept for unknown
  emails exactly as for real ones, and the refusal text is generic, so the control
  cannot be used to enumerate accounts.
* It is checked BEFORE the password, so a correct guess during a lock is refused
  too (otherwise the lock would not stop guessing).
* A successful password check resets it.

State lives in the Django cache. If the cache is unavailable the control fails open
(and logs), matching the other cache-backed throttles: login must not die with Redis.
"""
from __future__ import annotations

import hashlib
import logging
import time

from django.core.cache import cache

logger = logging.getLogger(__name__)

LOCK_THRESHOLD = 8
FAILURE_WINDOW = 15 * 60
BASE_LOCK = 30
MAX_LOCK = 15 * 60
LEVEL_TTL = 24 * 60 * 60


def _now() -> float:
    return time.time()


def _h(email: str) -> str:
    norm = (email or "").strip().lower()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]


def _keys(email: str):
    h = _h(email)
    return f"loginlock:fails:{h}", f"loginlock:until:{h}", f"loginlock:level:{h}"


def retry_after(email: str) -> int:
    """Seconds the account is still locked for, 0 when it is not."""
    try:
        _, until_k, _ = _keys(email)
        until = cache.get(until_k)
        if not until:
            return 0
        remaining = int(until - _now()) + 1
        return max(0, min(MAX_LOCK, remaining))
    except Exception:
        logger.warning("login lockout check failed (failing open)", exc_info=True)
        return 0


def record_failure(email: str) -> int:
    """Count a failed attempt. Returns the lock length started by it (0 if none)."""
    try:
        fails_k, until_k, level_k = _keys(email)
        cache.add(fails_k, 0, FAILURE_WINDOW)
        try:
            count = cache.incr(fails_k)
        except ValueError:
            cache.set(fails_k, 1, FAILURE_WINDOW)
            count = 1
        if count < LOCK_THRESHOLD:
            return 0
        level = int(cache.get(level_k) or 0)
        duration = min(MAX_LOCK, BASE_LOCK * (2 ** level))
        cache.set(until_k, _now() + duration, duration)
        cache.set(level_k, level + 1, LEVEL_TTL)
        cache.delete(fails_k)
        logger.warning("login lockout started (level=%s, seconds=%s)", level + 1, duration)
        return duration
    except Exception:
        logger.warning("login lockout record failed (failing open)", exc_info=True)
        return 0


def reset(email: str) -> None:
    """Clear failures, lock and backoff level (success, password reset, admin)."""
    try:
        cache.delete_many(list(_keys(email)))
    except Exception:
        logger.warning("login lockout reset failed", exc_info=True)
