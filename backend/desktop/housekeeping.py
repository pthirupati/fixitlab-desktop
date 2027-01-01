"""Give back memory and disk the engine no longer needs. The desktop scheduler runs this about once a minute.

The app stays open for days, and several things are otherwise only cleaned up when something new takes their place.
Only modules that are already loaded are touched: a sweep never imports anything heavy.
"""
from __future__ import annotations

import gc
import logging
import os
import sys
import time

logger = logging.getLogger(__name__)

# A speech model holds hundreds of megabytes and takes a few seconds to load again.
MODEL_IDLE_SECONDS = float(os.environ.get("FIXITLAB_MODEL_IDLE_SECONDS", "600"))
CACHE_PRUNE_SECONDS = 60 * 60
# What was typed and shown in lab terminals is kept this long; scores and progress are not touched.
TRANSCRIPT_DAYS = 180
TRANSCRIPT_PRUNE_SECONDS = 24 * 60 * 60
SPEECH_MODULES = (
    "apps.interviews.services.local_whisper",
    "apps.interviews.services.speech.asr_indic",
    "apps.interviews.services.speech.tts",
)
SIM_SHELL = "apps.labs.provisioner.simulation.shell"
PLAYGROUNDS = "apps.labs.playground_engine"

_pruned_at: float | None = None
_transcripts_at: float | None = None


def _release_models() -> bool:
    released = False
    for name in SPEECH_MODULES:
        module = sys.modules.get(name)
        if module is not None:
            released = module.release_idle(MODEL_IDLE_SECONDS) or released
    return released


def _evict_labs() -> bool:
    released = False
    shell = sys.modules.get(SIM_SHELL)
    if shell is not None:
        released = shell.evict_idle_sim_sessions() > 0
    playgrounds = sys.modules.get(PLAYGROUNDS)
    if playgrounds is not None:
        playgrounds.evict_idle()
    return released


def _stop_idle_postgres() -> bool:
    server = sys.modules.get("desktop.pg_server")
    return bool(server and server.stop_if_idle())


def _prune_cache() -> None:
    global _pruned_at
    now = time.monotonic()
    if _pruned_at is not None and now - _pruned_at < CACHE_PRUNE_SECONDS:
        return
    _pruned_at = now
    from django.core.cache import cache

    prune = getattr(cache, "prune_expired", None)
    if prune:
        prune()


def _prune_transcripts() -> None:
    global _transcripts_at
    now = time.monotonic()
    if _transcripts_at is not None and now - _transcripts_at < TRANSCRIPT_PRUNE_SECONDS:
        return
    _transcripts_at = now
    from datetime import timedelta

    from django.utils import timezone

    from apps.labs.models import CommandHistory, SessionRecording

    cutoff = timezone.now() - timedelta(days=TRANSCRIPT_DAYS)
    CommandHistory.objects.filter(timestamp__lt=cutoff).exclude(session__status="RUNNING").delete()
    SessionRecording.objects.filter(created_at__lt=cutoff).exclude(session__status="RUNNING").delete()


def _return_memory() -> None:
    gc.collect()
    try:
        import ctypes

        if sys.platform == "linux":
            ctypes.CDLL(None).malloc_trim(0)  # glibc otherwise keeps freed blocks
        elif sys.platform == "darwin":
            relieve = ctypes.CDLL(None).malloc_zone_pressure_relief  # every zone, as much as it can
            relieve.argtypes, relieve.restype = [ctypes.c_void_p, ctypes.c_size_t], ctypes.c_size_t
            relieve(None, 0)
    except (OSError, AttributeError):
        pass


def run() -> None:
    released = False
    for step in (_release_models, _evict_labs, _stop_idle_postgres, _prune_cache, _prune_transcripts):
        try:
            released = bool(step()) or released
        except Exception:  # tidying up must never take the app down
            logger.exception("Housekeeping step %s failed", step.__name__)
    # macOS keeps the pages of freed blocks until told otherwise, so lab sessions that already ended would still
    # count against the app.
    if released or sys.platform == "darwin":
        _return_memory()
    from django.db import close_old_connections

    close_old_connections()
