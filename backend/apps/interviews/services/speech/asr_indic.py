"""Hindi and Telugu speech recognition: AI4Bharat IndicConformer (CTC, int8 ONNX).

The features are NeMo's log-mel spectrogram, computed here with NumPy.
"""
from __future__ import annotations

import logging
import math
import threading
import time

from . import store
from .onnx_compat import unsigned_conv_weights

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_models: dict = {}
_last_used = 0.0
_filters = None
_RATE = 16000


def ready(language: str) -> bool:
    return language[:2] in ("hi", "te") and store.installed(f"listen-{language[:2]}")


def release_idle(max_idle: float) -> bool:
    """Unload the recognisers after ``max_idle`` seconds without use."""
    if not _models or time.monotonic() - _last_used < max_idle or not _lock.acquire(blocking=False):
        return False
    try:
        _models.clear()
    finally:
        _lock.release()
    return True


def _mel_filters():
    """80 Slaney-scale, area-normalised triangles over a 512-point FFT (NeMo's defaults)."""
    global _filters
    if _filters is None:
        import numpy as np

        def to_mel(f):
            return f * 3 / 200 if f < 1000 else 15 + 27 * math.log(f / 1000) / math.log(6.4)

        mels = np.linspace(0, to_mel(_RATE / 2), 82)
        freqs = np.where(mels < 15, mels * 200 / 3, 1000 * np.exp((mels - 15) * math.log(6.4) / 27))
        bins = np.linspace(0, _RATE / 2, 257)
        lower = (bins[None, :] - freqs[:-2, None]) / (freqs[1:-1] - freqs[:-2])[:, None]
        upper = (freqs[2:, None] - bins[None, :]) / (freqs[2:] - freqs[1:-1])[:, None]
        weights = np.maximum(0, np.minimum(lower, upper))
        _filters = (weights * (2.0 / (freqs[2:] - freqs[:-2]))[:, None]).astype(np.float32)
    return _filters


def features(audio):
    """(1, 80, frames) normalised log-mel for 16 kHz float32 mono."""
    import numpy as np

    x = audio.astype(np.float32).copy()
    x[1:] -= 0.97 * audio[:-1]
    x = np.pad(x, 256)
    window = np.pad(np.hanning(400), 56).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(x, 512)[::160] * window
    power = (np.abs(np.fft.rfft(frames, 512)) ** 2).astype(np.float32)
    mel = np.log(power @ _mel_filters().T + 2 ** -24).T
    valid = max(2, min(mel.shape[1], audio.size // 160))
    mel = mel[:, :valid]
    mean = mel.mean(axis=1, keepdims=True)
    std = mel.std(axis=1, ddof=1, keepdims=True)
    return ((mel - mean) / (std + 1e-5))[None].astype(np.float32)


def _load(language: str):
    if language not in _models:
        import onnxruntime as ort

        from ..local_whisper import model_threads

        folder = store.pack_dir(f"listen-{language}")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = model_threads()
        # Worker threads sleep between runs instead of spinning on idle cores.
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opts.log_severity_level = 3
        model = unsigned_conv_weights((folder / "model.int8.onnx").read_bytes())
        session = ort.InferenceSession(model, sess_options=opts,
                                       providers=["CPUExecutionProvider"])
        vocab = {}
        for line in (folder / "vocab.txt").read_text(encoding="utf-8").splitlines():
            token, _sep, index = line.rpartition(" ")
            vocab[int(index)] = token
        blank = next(i for i, t in vocab.items() if t == "<blk>")
        _models[language] = (session, vocab, blank)
    return _models[language]


def _pieces(audio):
    """Speech stretches of at most ~30 s (attention memory grows with length); silence dropped."""
    from ..local_whisper import allow_missing_av

    allow_missing_av()
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    spans = get_speech_timestamps(audio, VadOptions(max_speech_duration_s=28, speech_pad_ms=300,
                                                    min_silence_duration_ms=500))
    groups: list[list[int]] = []
    for s in spans:
        if groups and s["end"] - groups[-1][0] <= 30 * _RATE:
            groups[-1][1] = s["end"]
        else:
            groups.append([s["start"], s["end"]])
    return [audio[a:b] for a, b in groups]


def transcribe(audio, language: str) -> dict:
    """``{"text", "confidence"}`` for 16 kHz float32 mono audio."""
    import numpy as np

    global _last_used
    language = language[:2]
    texts, probs = [], []
    with _lock:
        session, vocab, blank = _load(language)
        wants_length = any(i.name == "length" for i in session.get_inputs())
        for piece in _pieces(audio):
            feats = features(piece)
            feed = {"audio_signal": feats}
            if wants_length:
                feed["length"] = np.array([feats.shape[2]], dtype=np.int64)
            logprobs = session.run(None, feed)[0][0]
            best = logprobs.argmax(axis=1)
            previous = blank
            tokens = []
            for t, token in enumerate(best):
                if token != blank and token != previous:
                    tokens.append(vocab.get(int(token), ""))
                    probs.append(float(logprobs[t, token]))
                previous = token
            text = "".join(tokens).replace("▁", " ").replace("<unk>", "").strip()
            if text:
                texts.append(text)
        _last_used = time.monotonic()
    confidence = math.exp(sum(probs) / len(probs)) if probs else 0.0
    return {"text": " ".join(texts), "confidence": round(max(0.0, min(1.0, confidence)), 3)}
