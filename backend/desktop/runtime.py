"""Resolve which lab runtime is actually in effect (docker vs simulation)."""
from __future__ import annotations

import time

from django.conf import settings

from . import config_store

_CACHE_TTL = 30.0
_cache: dict = {"at": 0.0, "docker_up": False}


def _docker_running() -> bool:
    now = time.monotonic()
    if now - _cache["at"] < _CACHE_TTL:
        return _cache["docker_up"]
    from .system_probe import _docker

    _cache.update(at=now, docker_up=bool(_docker()["running"]))
    return _cache["docker_up"]


def reset_cache() -> None:
    _cache.update(at=0.0, docker_up=False)


def resolve_lab_runtime() -> str:
    """Return "docker" or "simulation".

    Order: FIXITLAB_LAB_RUNTIME env (settings.LAB_RUNTIME) wins over the wizard's
    saved choice. "auto" means Docker if it is reachable, otherwise simulation.
    An explicit "docker" with no engine running still falls back to simulation,
    so a lab never dead-ends on a missing daemon.
    """
    choice = getattr(settings, "LAB_RUNTIME", "auto")
    if choice == "auto":
        choice = config_store.load()["lab_runtime"]
    if choice == "simulation":
        return "simulation"
    return "docker" if _docker_running() else "simulation"
