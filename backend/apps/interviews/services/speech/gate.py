"""Is this a person talking? The Silero voice-activity model that ships inside faster-whisper.

Loudness cannot tell a voice from a motorbike; this model can, so the interview room asks it while listening.
"""
from __future__ import annotations

from .. import local_whisper

SAMPLE_RATE = 16000
MAX_BYTES = SAMPLE_RATE * 2 * 3  # three seconds of 16-bit mono
_WINDOW = 512                    # samples the model judges at a time (32 ms)
_NEWEST = 12                     # windows that count as "now" (about 0.4 s)


def speech_probability(pcm: bytes) -> float:
    """Highest speech probability over the newest part of 16 kHz 16-bit mono PCM."""
    local_whisper.allow_missing_av()
    import numpy as np
    from faster_whisper.vad import get_vad_model

    audio = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype="<i2").astype(np.float32) / 32768.0
    if audio.size < _WINDOW:
        return 0.0
    audio = audio[audio.size % _WINDOW:]  # keep the newest samples, in whole windows
    probabilities = np.asarray(get_vad_model()(audio)).reshape(-1)
    return float(probabilities[-_NEWEST:].max())
