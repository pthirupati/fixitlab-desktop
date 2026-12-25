"""Indian English interviewer voice: indic-tiny-tts (Matcha + Vocos) on ONNX Runtime.

The model reads characters, so no phonemizer is needed; numbers, symbols and technical names are
written out here first. Licences: see packaging/THIRD_PARTY_SPEECH.txt.
"""
from __future__ import annotations

import re
import unicodedata

from .sentences import sentences

VOICES = {"f": 0, "m": 1}
STEPS = 4
TEMPERATURE = 0.667
PAUSE_SECONDS = 0.15
_SPEED = 0.96  # slightly unhurried, as an interviewer speaks

_SAID = {
    "kubectl": "cube control", "kubelet": "cube let", "nginx": "engine x", "etcd": "et see dee", "yaml": "yammel",
    "json": "jason", "sql": "sequel", "postgresql": "post gres sequel", "mysql": "my sequel", "linux": "Linux",
    "ci/cd": "C I C D", "i/o": "I O", "tcp/ip": "T C P I P", "sre": "S R E", "devops": "dev ops", "systemd": "system D",
    "journalctl": "journal control", "systemctl": "system control", "oauth": "oh auth", "iac": "I A C",
}
_SAID_RE = re.compile(r"(?<![\w/])(" + "|".join(sorted(map(re.escape, _SAID), key=len, reverse=True)) + r")(?![\w/])", re.I)
_AS_WORD = {"RAM", "ROM", "SAN", "NAT", "LAN", "WAN", "SOC", "SIEM", "NUMA", "DIMM", "SAML", "REST", "CRUD", "JAVA", "AZURE",
            "OOM", "LINUX", "BIOS"}

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def number_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")
    for size, name in ((10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            high, low = divmod(n, size)
            joiner = " and " if low and size == 100 else " "
            return f"{number_words(high)} {name}" + (joiner + number_words(low) if low else "")
    return str(n)


def _number(match: re.Match) -> str:
    whole, _, frac = match.group().replace(",", "").partition(".")
    said = number_words(int(whole)) if len(whole) < 12 and not (len(whole) > 1 and whole[0] == "0") \
        else " ".join(_ONES[int(d)] for d in whole)
    if frac:
        said += " point " + " ".join(_ONES[int(d)] for d in frac)
    return f" {said} "


def normalize(text: str) -> str:
    """Raw text -> words and punctuation the voice was trained on."""
    text = unicodedata.normalize("NFC", text or "")
    text = _SAID_RE.sub(lambda m: _SAID[m.group().lower()], text)
    text = re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", text)   # CrashLoopBackOff is said word by word
    for old, new in (("%", " percent "), ("&", " and "), ("+", " plus "), ("=", " equals "), ("@", " at "), ("_", " "),
                     ("*", " "), ("`", " "), ("#", " "), ("|", " or "), ("…", ".")):
        text = text.replace(old, new)
    text = re.sub(r"(?<=\w)/(?=\w)", " slash ", text).replace("/", " slash ")
    text = re.sub(r"(?<=[A-Za-z])\.(?=[A-Za-z0-9])", " dot ", text)
    text = re.sub(r"\b([A-Z]{2,5})(s?)\b",
                  lambda m: m.group() if m.group(1) in _AS_WORD else " ".join(m.group(1)) + m.group(2), text)
    text = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", text)
    text = re.sub(r"\d[\d,]*\d(?:\.\d+)?|\d(?:\.\d+)?", _number, text)
    return re.sub(r"\s+([,.;:?!])", r"\1", re.sub(r"\s+", " ", text)).strip()


def chunks(text: str, limit: int = 250) -> list[str]:
    out = []
    for sentence in sentences(text):
        while len(sentence) > limit:
            cut = sentence.rfind(",", 0, limit) + 1 or sentence.rfind(" ", 0, limit)
            if cut <= 0:
                cut = limit
            out.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if any(c.isalpha() for c in sentence):
            out.append(sentence)
    return out


def token_ids(chunk: str, symbols: list[str]) -> list[int]:
    """Character ids with the blank (0) between and around every one, as the model was trained."""
    table = {s[2:]: i for i, s in enumerate(symbols) if s.startswith("c:")}
    ids = [table.get(c, table[" "]) for c in chunk]
    out = [0] * (2 * len(ids) + 1)
    out[1::2] = ids
    return out


def _istft(real, imag, n_fft: int = 1024, hop: int = 256):
    import numpy as np

    window = 0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(n_fft) / n_fft)
    frames = np.fft.irfft(real + 1j * imag, n=n_fft, axis=0).T * window
    total = n_fft + hop * (len(frames) - 1)
    out, envelope = np.zeros(total), np.zeros(total)
    for i, frame in enumerate(frames):
        out[i * hop:i * hop + n_fft] += frame
        envelope[i * hop:i * hop + n_fft] += window * window
    pad = n_fft // 2
    return (out[pad:total - pad] / np.maximum(envelope[pad:total - pad], 1e-11)).astype(np.float32)


def synthesize(text: str, gender: str, session, base, config: dict):
    """(samples, rate). ``session(path)`` gives a cached ONNX session; ``config`` is the model's config.json."""
    import numpy as np

    rate = int(config["sample_rate"])
    mean, std = (np.float32(x) for x in config["mel_stats"])
    speaker = VOICES.get(gender, 0)
    name = "en_lim_M" if speaker else "en_lim_F"
    length_scale = float(config["synthesis"]["length_scale"].get(name, 1.0)) / _SPEED
    encoder, flow, vocoder = (session(base / "onnx" / f"{g}.onnx") for g in ("text_encoder", "flow_decoder", "vocoder"))
    rng = np.random.default_rng(1234)  # same words, same delivery
    pause = np.zeros(int(PAUSE_SECONDS * rate), dtype=np.float32)
    pieces = []
    for chunk in chunks(normalize(text)):
        ids = token_ids(chunk, config["vocab"]["symbols"])
        zero = np.array([0], dtype=np.int64)
        mu_x, logw, cond = encoder.run(None, {
            "tokens": np.array([ids], dtype=np.int64), "token_lengths": np.array([len(ids)], dtype=np.int64),
            "language": zero, "speaker": np.array([speaker], dtype=np.int64), "style": zero})
        # each token lasts for its predicted number of frames
        frames = (np.ceil(np.exp(logw[0, 0])) * np.float32(length_scale)).astype(np.float64)
        length = int(max(frames.sum(), 1))
        padded = length + length % 2
        token = np.searchsorted(np.cumsum(frames), np.arange(padded), side="right")
        valid = (token < len(frames)) & (np.arange(padded) < length)
        mu = np.where(valid[None, :], mu_x[0][:, np.minimum(token, len(frames) - 1)], 0.0).astype(np.float32)[None]
        mask = valid.astype(np.float32)[None, None, :]
        x = rng.standard_normal(mu.shape).astype(np.float32) * np.float32(TEMPERATURE)
        for step in range(STEPS):
            t = np.array([step / STEPS], dtype=np.float32)
            x = x + flow.run(None, {"x": x, "mask": mask, "mu": mu, "t": t, "cond": cond})[0] / np.float32(STEPS)
        real, imag = vocoder.run(None, {"mel": (x[:, :, :length] * std + mean).astype(np.float32)})
        if pieces:
            pieces.append(pause)
        pieces.append(np.clip(_istft(real[0], imag[0]), -1.0, 1.0))
    return (np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)), rate
