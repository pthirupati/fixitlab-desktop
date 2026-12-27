"""Neural interviewer voices on ONNX Runtime.

English: an Indian English Matcha voice (indian_english.py).
Hindi: Supertonic 3 (reads characters, so no phonemizer is needed); also reads English for people
who downloaded it before the Indian English voice existed.
Telugu: a Piper VITS voice, fed by our own grapheme-to-phoneme rules (telugu.py) so that
no GPL phonemizer (espeak-ng) has to be shipped.
"""
from __future__ import annotations

import io
import json
import logging
import re
import threading
import time
import unicodedata
import wave
from collections import OrderedDict

from . import indian_english, store, telugu
from .sentences import sentences
from .terms import speakable

logger = logging.getLogger(__name__)

MAX_CHARS = 1000
_STEPS = 8          # diffusion steps: more is slower with little audible gain
_SPEED = 1.0
_lock = threading.Lock()     # one synthesis at a time: two would fight for the same cores
_cache: OrderedDict[tuple, bytes] = OrderedDict()
_sessions: dict = {}
_CACHE_BYTES = 24 * 1024 * 1024
_last_used = 0.0


def ready(language: str) -> bool:
    if language[:2] == "en" and store.installed("voice-en-in"):
        return True
    return store.installed("voice-te" if language[:2] == "te" else "voice-en-hi")


def release_idle(max_idle: float) -> bool:
    """Unload the voices and the kept clips after ``max_idle`` seconds without speaking."""
    if not (_sessions or _cache) or time.monotonic() - _last_used < max_idle or not _lock.acquire(blocking=False):
        return False
    try:
        _sessions.clear()
        _cache.clear()
    finally:
        _lock.release()
    return True


def _session(path):
    key = str(path)
    if key not in _sessions:
        import onnxruntime as ort

        from ..local_whisper import model_threads

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = model_threads()
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")  # no busy-waiting between runs
        opts.log_severity_level = 3
        _sessions[key] = ort.InferenceSession(key, sess_options=opts, providers=["CPUExecutionProvider"])
    return _sessions[key]


def _json(path):
    key = "json:" + str(path)
    if key not in _sessions:
        with open(path, encoding="utf-8") as f:
            _sessions[key] = json.load(f)
    return _sessions[key]


def _wav(samples, rate: int) -> bytes:
    import numpy as np

    # Level every clip to the same loudness so one sentence is not quieter than the next.
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if peak > 0.01:
        samples = samples * min(3.0, 0.89 / peak)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def _supertonic(text: str, language: str, gender: str):
    import numpy as np

    base = store.pack_dir("voice-en-hi")
    onnx = base / "onnx"
    cfg = _json(onnx / "tts.json")
    indexer = _json(onnx / "unicode_indexer.json")
    style = _json(base / "voice_styles" / ("M1.json" if gender == "m" else "F1.json"))

    def tensor(name):
        return np.array(style[name]["data"], dtype=np.float32).reshape(style[name]["dims"])

    body = unicodedata.normalize("NFKD", text).strip()
    if not re.search(r"[.!?;:,'\"।]$", body):
        body += "."
    ids = [indexer[ord(c)] for c in f"<{language}>{body}</{language}>" if ord(c) < len(indexer) and indexer[ord(c)] >= 0]
    text_ids = np.array([ids], dtype=np.int64)
    mask = np.ones((1, 1, len(ids)), dtype=np.float32)

    duration = _session(onnx / "duration_predictor.onnx").run(
        None, {"text_ids": text_ids, "style_dp": tensor("style_dp"), "text_mask": mask})[0] / _SPEED
    emb = _session(onnx / "text_encoder.onnx").run(
        None, {"text_ids": text_ids, "style_ttl": tensor("style_ttl"), "text_mask": mask})[0]

    rate = cfg["ae"]["sample_rate"]
    chunk = cfg["ae"]["base_chunk_size"] * cfg["ttl"]["chunk_compress_factor"]
    samples = int(float(duration[0]) * rate)
    frames = max(1, (samples + chunk - 1) // chunk)
    rng = np.random.default_rng(1234)          # same words, same delivery
    latent = rng.standard_normal(
        (1, cfg["ttl"]["latent_dim"] * cfg["ttl"]["chunk_compress_factor"], frames)).astype(np.float32)
    latent_mask = np.ones((1, 1, frames), dtype=np.float32)
    estimator = _session(onnx / "vector_estimator.onnx")
    total = np.array([_STEPS], dtype=np.float32)
    style_ttl = tensor("style_ttl")
    for step in range(_STEPS):
        latent = estimator.run(None, {
            "noisy_latent": latent, "text_emb": emb, "style_ttl": style_ttl, "text_mask": mask,
            "latent_mask": latent_mask, "current_step": np.array([step], dtype=np.float32), "total_step": total,
        })[0]
    audio = _session(onnx / "vocoder.onnx").run(None, {"latent": latent})[0]
    return audio.reshape(-1)[:samples], rate


def _piper_telugu(text: str, gender: str):
    import numpy as np

    name = "venkatesh" if gender == "m" else "padmavathi"
    base = store.pack_dir("voice-te")
    cfg = _json(base / f"te_IN-{name}-medium.onnx.json")
    table = cfg["phoneme_id_map"]
    rate = cfg["audio"]["sample_rate"]
    session = _session(base / f"te_IN-{name}-medium.onnx")
    scales = np.array([0.6, 1.08, 0.7], dtype=np.float32)   # noise, length (slightly unhurried), noise_w
    out = []
    for sentence in sentences(text):
        phonemes = telugu.phonemize(sentence)
        if not phonemes:
            continue
        ids = list(table["^"]) + list(table["_"])
        for p in phonemes:
            if p in table:
                ids += table[p]
                ids += table["_"]
        ids += table["$"]
        feed = {"input": np.array([ids], dtype=np.int64), "input_lengths": np.array([len(ids)], dtype=np.int64),
                "scales": scales}
        out.append(session.run(None, feed)[0].reshape(-1))
        out.append(np.zeros(int(rate * 0.25), dtype=np.float32))
    return (np.concatenate(out) if out else np.zeros(0, dtype=np.float32)), rate


def _indian_english(text: str, gender: str):
    base = store.pack_dir("voice-en-in")
    return indian_english.synthesize(text, gender, _session, base, _json(base / "config.json"))


def synthesize(text: str, language: str = "en", gender: str = "f") -> bytes | None:
    """WAV bytes for ``text``, or None when this language's voice is not downloaded or fails."""
    global _last_used
    language = language[:2] if language[:2] in ("en", "hi", "te") else "en"
    text = re.sub(r"\s+", " ", (text or "")).strip()[:MAX_CHARS]
    if not text or not ready(language):
        return None
    key = (language, gender, text)
    with _lock:
        _last_used = time.monotonic()
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
        try:
            spoken = speakable(text, language)
            if language == "te":
                samples, rate = _piper_telugu(spoken, gender)
            elif language == "en" and store.installed("voice-en-in"):
                samples, rate = _indian_english(spoken, gender)
            else:
                samples, rate = _supertonic(spoken, language, gender)
            if not samples.size:
                return None
            data = _wav(samples, rate)
        except Exception:  # noqa: BLE001 - the room shows the question and offers a retry
            logger.warning("speech synthesis failed", exc_info=True)
            return None
        _cache[key] = data
        while len(_cache) > 64 or (len(_cache) > 1 and sum(map(len, _cache.values())) > _CACHE_BYTES):
            _cache.popitem(last=False)
        _last_used = time.monotonic()
    return data
