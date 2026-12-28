"""
On-device speech-to-text for the desktop app: faster-whisper (CTranslate2, int8 on CPU)
with the bundled English model. Nothing leaves the computer and nothing is downloaded
at run time.

Audio arrives as 16-bit PCM WAV: the interview room converts its own recording before
uploading, so no media-codec libraries have to be shipped.
"""

from __future__ import annotations

import io
import logging
import math
import os
import sys
import threading
import time
import types
import wave
from pathlib import Path

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MAX_SECONDS = 300
# Written as a sentence on purpose: a bare word list as the prompt made Whisper drop
# capitals and punctuation from the transcript.
TECH_PROMPT = ("A technical job interview about Linux, systemctl, journalctl, nginx, Docker, "
               "Kubernetes, kubectl, Terraform, Ansible, Jenkins, Git, AWS, PostgreSQL and Redis.")
MODEL_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")

_model = None
_last_used = 0.0
# One model, one transcription at a time: a second copy or a parallel run would only
# double the memory and slow both down on a laptop.
_lock = threading.Lock()


class UnreadableAudio(ValueError):
    pass


def model_threads() -> int:
    """Cores a speech model may use: one stays free for the app, and past four they add heat more than speed."""
    return min(4, max(1, (os.cpu_count() or 2) - 1))


def release_idle(max_idle: float) -> bool:
    """Unload the model when nothing was transcribed for ``max_idle`` seconds; the next answer loads it again."""
    global _model
    if _model is None or time.monotonic() - _last_used < max_idle or not _lock.acquire(blocking=False):
        return False
    try:
        _model = None
    finally:
        _lock.release()
    return True


def model_dir() -> Path:
    override = os.environ.get("FIXITLAB_STT_MODEL_DIR")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "stt-model"  # noqa: SLF001
    return Path(__file__).resolve().parents[4] / "build" / "stt-model"


def available() -> bool:
    """Model files present and the engine installed (checked without loading it)."""
    from importlib.util import find_spec

    folder = model_dir()
    if not all((folder / name).is_file() for name in MODEL_FILES):
        return False
    try:
        return all(find_spec(m) is not None for m in ("faster_whisper", "ctranslate2", "numpy"))
    except (ImportError, ValueError):
        return False


def allow_missing_av() -> None:
    """Make ``faster_whisper`` importable without PyAV.

    It imports PyAV at module level only to decode media files. We hand it samples, and the
    packaged app does not ship PyAV (its wheels carry GPL codecs). Call this before any
    ``faster_whisper`` import: Hindi and Telugu reach it without ever loading Whisper.
    """
    try:
        import av  # noqa: F401
    except ImportError:
        sys.modules["av"] = types.ModuleType("av")


def _load():
    global _model
    if _model is None:
        allow_missing_av()
        from faster_whisper import WhisperModel

        _model = WhisperModel(
            str(model_dir()), device="cpu", compute_type="int8",
            cpu_threads=model_threads(), local_files_only=True,
        )
    return _model


def _decode_wav(data: bytes):
    import numpy as np

    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            if width != 2 or not 1 <= channels <= 2 or not 8000 <= rate <= 192000:
                raise UnreadableAudio("expected 16-bit PCM WAV")
            frames = w.readframes(min(w.getnframes(), rate * MAX_SECONDS))
    except (wave.Error, EOFError) as exc:
        raise UnreadableAudio(str(exc)) from exc
    frames = frames[: len(frames) - len(frames) % (2 * channels)]
    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels == 2:
        audio = audio.reshape(-1, 2).mean(axis=1)
    if rate != SAMPLE_RATE and audio.size:
        target = int(audio.size * SAMPLE_RATE / rate)
        audio = np.interp(
            np.linspace(0, audio.size, target, endpoint=False), np.arange(audio.size), audio,
        ).astype(np.float32)
    return audio


# What Whisper tends to write for noise. Dropped only when the model itself doubts it heard speech.
_NOISE_PHRASES = frozenset({"thank you", "thanks for watching", "thank you for watching", "you", "bye"})


def _plain(text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in text.lower()).split())


def _is_invented(segment, hint: str) -> bool:
    """True for a piece of text Whisper most likely made up from noise."""
    no_speech = getattr(segment, "no_speech_prob", 0.0) or 0.0
    logprob = getattr(segment, "avg_logprob", 0.0) or 0.0
    repetition = getattr(segment, "compression_ratio", 0.0) or 0.0
    if logprob < -0.7 and (no_speech > 0.6 or repetition > 2.4):
        return True
    if no_speech <= 0.5 and logprob >= -0.8:
        return False  # confident: a short real answer survives
    said = _plain(segment.text)
    return said in _NOISE_PHRASES or (len(said.split()) >= 4 and said in _plain(hint))


def transcribe(data: bytes, *, prompt: str = "") -> dict:
    """``{"text", "confidence", "avg_logprob", "no_speech_prob", "duration"}``.

    Silence gives an empty text, not an error.
    """
    global _last_used
    audio = _decode_wav(data)
    result = {"text": "", "confidence": 0.0, "avg_logprob": None, "no_speech_prob": None,
              "duration": round(audio.size / SAMPLE_RATE, 2)}
    if audio.size < SAMPLE_RATE // 5:
        return result
    hint = f"{TECH_PROMPT} {prompt}".strip()
    with _lock:
        segments, _info = _load().transcribe(
            audio, language="en", beam_size=5,
            vad_filter=True,                    # Whisper invents words when given silence
            vad_parameters={"min_speech_duration_ms": 150},  # a click or a knock is not a word
            condition_on_previous_text=False,   # stops it looping on a phrase
            initial_prompt=hint,
        )
        segments = list(segments)
        _last_used = time.monotonic()
    spoken = [s for s in segments if s.text.strip() and not _is_invented(s, hint)]
    if not spoken:
        return result
    weights = [max(0.1, s.end - s.start) for s in spoken]
    total = sum(weights)
    logprob = sum(s.avg_logprob * w for s, w in zip(spoken, weights)) / total
    result.update(
        text=" ".join(s.text.strip() for s in spoken),
        confidence=round(max(0.0, min(1.0, math.exp(logprob))), 3),
        avg_logprob=round(logprob, 3),
        no_speech_prob=round(sum(s.no_speech_prob * w for s, w in zip(spoken, weights)) / total, 3),
    )
    return result
