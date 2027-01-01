"""Resolve which lab runtime is actually in effect (docker vs simulation)."""
from __future__ import annotations

import time

from django.conf import settings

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

    Labs run in the simulator: none ships a container image, so the app does not offer Docker. A developer
    can still ask for it with FIXITLAB_LAB_RUNTIME=docker; with no engine running it falls back to the
    simulator. A choice saved by an earlier version ("auto" or "docker") is ignored.
    """
    if getattr(settings, "LAB_RUNTIME", "auto") != "docker":
        return "simulation"
    return "docker" if _docker_running() else "simulation"
