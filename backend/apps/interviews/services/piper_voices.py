"""Interviewer persona -> Piper voice mapping, tuned speaking rate, stock-phrase cache.

Piper ships NO Indian-English voice (checked against rhasspy/piper-voices voices.json,
2026-10: the en_* sets are en_GB and en_US only).  The defaults below therefore pick,
per persona, a voice whose dataset licence allows commercial use (CC BY 4.0 / public
domain) and that is as close in region and gender as the catalogue allows:

* ``indian-*``  -> British (aru) speakers: the nearest accent family, NOT an Indian accent.
  An Indian-accented option exists (en_US-l2arctic, Hindi-L1 speakers) but its licence is
  CC BY-NC 4.0 (non-commercial) - the owner must decide; override with
  ``FIXITLAB_PIPER_VOICE_MAP``.
* gender was judged from median F0 (pitch) of a synthesised sample, not by ear.

``length_scale`` is per voice because Piper voices differ a lot in default pace
(190-260 words/min measured); the values aim at roughly 175-195 wpm.

Override at deploy time with a JSON object in ``FIXITLAB_PIPER_VOICE_MAP``, e.g.
``{"indian-female": {"voice": "en_US-l2arctic-medium", "speaker_id": 2, "length_scale": 1.1}}``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any

logger = logging.getLogger(__name__)

# voice: Piper voice id (must be downloaded on the server); speaker_id: multi-speaker voices.
DEFAULT_VOICE_MAP: dict[str, dict[str, Any]] = {
    "indian-female": {"voice": "en_GB-aru-medium", "speaker_id": 5, "length_scale": 1.15},
    "indian-male": {"voice": "en_GB-aru-medium", "speaker_id": 4, "length_scale": 1.1},
    "uk-female": {"voice": "en_GB-cori-medium", "length_scale": 1.1},
    "uk-male": {"voice": "en_GB-aru-medium", "speaker_id": 1, "length_scale": 1.15},
    "us-female": {"voice": "en_US-libritts_r-medium", "speaker_id": 331, "length_scale": 1.3},
    "us-male": {"voice": "en_US-libritts_r-medium", "speaker_id": 666, "length_scale": 1.3},
}

_REGION_TOKENS = {
    "indian": {"indian", "india", "in", "en-in", "enin"},
    "uk": {"uk", "gb", "british", "en-gb", "engb"},
    "us": {"us", "american", "en-us", "enus"},
}
_FEMALE = {"female", "f", "woman", "feminine"}
_MALE = {"male", "m", "man", "masculine"}

_PARAM_KEYS = ("length_scale", "noise_scale", "noise_w_scale")
MAX_MAP_ENTRIES = 32


def _load_overrides() -> dict[str, dict[str, Any]]:
    raw = (os.environ.get("FIXITLAB_PIPER_VOICE_MAP") or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("FIXITLAB_PIPER_VOICE_MAP is not valid JSON; ignored")
        return {}
    if not isinstance(data, dict):
        return {}
    clean: dict[str, dict[str, Any]] = {}
    for code, entry in list(data.items())[:MAX_MAP_ENTRIES]:
        if not isinstance(code, str) or not isinstance(entry, dict):
            continue
        voice = entry.get("voice")
        if not isinstance(voice, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{3,80}", voice):
            continue
        item: dict[str, Any] = {"voice": voice}
        sid = entry.get("speaker_id")
        if isinstance(sid, int) and not isinstance(sid, bool) and 0 <= sid < 100000:
            item["speaker_id"] = sid
        for key in _PARAM_KEYS:
            val = entry.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and 0.3 <= float(val) <= 2.0:
                item[key] = float(val)
        clean[code.strip().lower()] = item
    return clean


def persona_key(voice_code: str | None) -> str | None:
    """Reduce an app voice code ("indian-female", "US_F_ZIRA", "en-GB male") to a map key."""
    code = (voice_code or "").strip().lower()
    if not code:
        return None
    flat = set(re.split(r"[\s_]+", code)) | set(re.split(r"[\s_-]+", code))
    region = next((r for r, names in _REGION_TOKENS.items() if flat & names), None)
    if region is None:
        return None
    gender = "female" if flat & _FEMALE else "male" if flat & _MALE else None
    if gender is None:
        return None
    return f"{region}-{gender}"


def resolve_persona_voice(voice_code: str | None) -> dict[str, Any] | None:
    """Map entry for this persona, or None when no persona matches (server default voice)."""
    overrides = _load_overrides()
    code = (voice_code or "").strip().lower()
    if code in overrides:
        return dict(overrides[code])
    key = persona_key(voice_code)
    if key is None:
        return None
    if key in overrides:
        return dict(overrides[key])
    entry = DEFAULT_VOICE_MAP.get(key)
    return dict(entry) if entry else None


# --- which voices does the Piper server actually have? ------------------------------
# Piper silently falls back to its default voice for an unknown voice id, which would
# make "Indian Female" speak with the wrong voice without any error.
_VOICES_CACHE: dict[str, Any] = {"at": 0.0, "url": "", "names": None}
VOICES_TTL_S = 60.0


def server_voice_names(url: str, *, timeout: float = 2.0) -> set[str] | None:
    """Voice ids the server reports (cached); None when the server cannot say."""
    now = time.monotonic()
    if _VOICES_CACHE["url"] == url and now - _VOICES_CACHE["at"] < VOICES_TTL_S:
        return _VOICES_CACHE["names"]
    names: set[str] | None
    try:
        import urllib.request

        with urllib.request.urlopen(f"{url}/voices", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        names = set(data) if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        names = None
    _VOICES_CACHE.update(at=now, url=url, names=names)
    return names


def reset_voice_cache() -> None:
    _VOICES_CACHE.update(at=0.0, url="", names=None)
    with _AUDIO_LOCK:
        _AUDIO_CACHE.clear()
        _AUDIO_BYTES[0] = 0


def piper_payload(text: str, voice_code: str | None, url: str, default_voice: str = "") -> dict[str, Any]:
    """Request body for the Piper HTTP server."""
    payload: dict[str, Any] = {"text": text}
    entry = resolve_persona_voice(voice_code)
    if entry:
        have = server_voice_names(url)
        if have is None or entry["voice"] in have:
            payload["voice"] = entry["voice"]
            if "speaker_id" in entry:
                payload["speaker_id"] = entry["speaker_id"]
        else:
            logger.info("piper voice %s not on server; using its default voice", entry["voice"])
            entry = {k: v for k, v in entry.items() if k in _PARAM_KEYS}
        for key in _PARAM_KEYS:
            if key in entry:
                payload[key] = entry[key]
    if default_voice and "voice" not in payload:
        payload["voice"] = default_voice
    return payload


# --- stock-phrase audio cache --------------------------------------------------------
# Short, frequently repeated lines ("Thanks, that makes sense.", "Could you say that
# again?") are synthesised once per voice, then served from memory.  Bounded by entries
# and bytes; in-process (each worker keeps its own).
MAX_CACHED_CHARS = 160
MAX_CACHE_ENTRIES = 256
MAX_CACHE_BYTES = 24 * 1024 * 1024
_AUDIO_CACHE: "OrderedDict[str, bytes]" = OrderedDict()
_AUDIO_BYTES = [0]
_AUDIO_LOCK = threading.Lock()


def _cache_key(payload: dict[str, Any], url: str) -> str:
    return json.dumps([url, payload], sort_keys=True)


def cache_get(payload: dict[str, Any], url: str) -> bytes | None:
    if len(payload.get("text", "")) > MAX_CACHED_CHARS:
        return None
    key = _cache_key(payload, url)
    with _AUDIO_LOCK:
        audio = _AUDIO_CACHE.get(key)
        if audio is not None:
            _AUDIO_CACHE.move_to_end(key)
        return audio


def cache_put(payload: dict[str, Any], url: str, audio: bytes) -> None:
    if len(payload.get("text", "")) > MAX_CACHED_CHARS or not audio:
        return
    key = _cache_key(payload, url)
    with _AUDIO_LOCK:
        old = _AUDIO_CACHE.pop(key, None)
        if old is not None:
            _AUDIO_BYTES[0] -= len(old)
        _AUDIO_CACHE[key] = audio
        _AUDIO_BYTES[0] += len(audio)
        while _AUDIO_CACHE and (len(_AUDIO_CACHE) > MAX_CACHE_ENTRIES or _AUDIO_BYTES[0] > MAX_CACHE_BYTES):
            _, dropped = _AUDIO_CACHE.popitem(last=False)
            _AUDIO_BYTES[0] -= len(dropped)
