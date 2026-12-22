"""Provider interface, config, resilience helpers (deadline, concurrency cap, circuit breakers) for the optional v2 wording LLM.

FREE-ONLY POLICY: the only adapter is a generic OpenAI-*compatible* ``/chat/completions`` client (stdlib HTTP, no vendor SDK) that
you point at a self-hosted open-weights server (Ollama, llama.cpp ``llama-server``, vLLM) on localhost or your own network.  No paid
provider is a default, a preset or documented as recommended.  Free hosted tiers are possible by setting INTERVIEW_LLM_BASE_URL
yourself, but they send candidate text to a third party: see docs/ops/INTERVIEW_FREE_LLM.md before doing that.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 8.0
MAX_TIMEOUT = 20.0
PROVIDERS = ("ollama", "openai_compat")
OLLAMA_BASE = "http://127.0.0.1:11434/v1"
OLLAMA_DEFAULT_MODEL = "qwen2.5:1.5b-instruct"  # Apache-2.0; the 3B Qwen is research-only (non-commercial)


class LLMError(Exception):
    """Any provider failure.  Messages are generic on purpose: never carry keys, headers, URLs with tokens or bodies."""


def _flag(v: Any) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class LLMConfig:
    provider: str = ""
    model: str = ""
    timeout: float = DEFAULT_TIMEOUT
    send_transcript: bool = False
    base_url: str = ""
    max_concurrency: int = 2
    breaker_failures: int = 3
    summary: bool = False
    # the key (only needed for a hosted endpoint) is deliberately excluded from repr/str
    _api_key: str = ""

    @property
    def enabled(self) -> bool:
        return bool(self.provider)

    @property
    def api_key(self) -> str:
        return self._api_key

    @property
    def local(self) -> bool:
        """True when the endpoint is on this machine / a private network: no candidate text leaves the owner's infrastructure."""
        return is_private_url(self.base_url or (OLLAMA_BASE if self.provider == "ollama" else ""))

    def __repr__(self) -> str:
        return (f"LLMConfig(provider={self.provider!r}, model={self.model!r}, timeout={self.timeout}, "
                f"send_transcript={self.send_transcript}, key={'set' if self._api_key else 'unset'})")

    @classmethod
    def from_env(cls, env: Any = None) -> LLMConfig:
        env = os.environ if env is None else env
        provider = (env.get("INTERVIEW_LLM_PROVIDER") or "").strip().lower()
        if provider in ("", "off", "none", "0", "false"):
            return cls()
        try:
            timeout = float(env.get("INTERVIEW_LLM_TIMEOUT") or DEFAULT_TIMEOUT)
        except ValueError:
            timeout = DEFAULT_TIMEOUT
        timeout = max(0.2, min(MAX_TIMEOUT, timeout))

        def num(name: str, default: int, lo: int, hi: int) -> int:
            try:
                return max(lo, min(hi, int(env.get(name) or default)))
            except ValueError:
                return default

        base = (env.get("INTERVIEW_LLM_BASE_URL") or "").strip()
        model = (env.get("INTERVIEW_LLM_MODEL") or "").strip()
        if provider == "ollama":
            base = base or OLLAMA_BASE
            model = model or OLLAMA_DEFAULT_MODEL
        cfg = cls(provider=provider, model=model, timeout=timeout, base_url=base,
                  max_concurrency=num("INTERVIEW_LLM_MAX_CONCURRENCY", 2, 1, 16),
                  breaker_failures=num("INTERVIEW_LLM_BREAKER_FAILURES", 3, 1, 20),
                  summary=_flag(env.get("INTERVIEW_LLM_SUMMARY")),
                  _api_key=env.get("INTERVIEW_LLM_API_KEY") or "")
        # candidate answers are sent to a LOCAL model by default (they never leave the box); a remote endpoint needs an explicit opt in
        raw = env.get("INTERVIEW_LLM_SEND_TRANSCRIPT")
        send = _flag(raw) if raw not in (None, "") else cfg.local
        return LLMConfig(**{**cfg.__dict__, "send_transcript": send})


def is_private_url(url: str) -> bool:
    """Loopback, RFC1918/link-local literal, ``localhost`` or a dot-less docker/compose service name."""
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".internal") or "." not in host and ":" not in host:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


class LLMProvider:
    """Interface: ``complete(system, user, timeout) -> str`` returns raw model text or raises LLMError."""

    name = "base"

    def complete(self, system: str, user: str, timeout: float) -> str:  # pragma: no cover - interface
        raise NotImplementedError


def post_json(url: str, headers: dict[str, str], body: dict[str, Any], timeout: float, provider: str) -> dict[str, Any]:
    """POST JSON with stdlib urllib.  http is allowed only for private endpoints.  Errors are re-raised key-free."""
    if not (url.lower().startswith("https://") or (url.lower().startswith("http://") and is_private_url(url))):
        raise LLMError(f"{provider}: refusing non-https endpoint")
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={**headers, "Content-Type": "application/json"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - scheme checked above
            raw = resp.read(256_000)
    except urllib.error.HTTPError as exc:
        raise LLMError(f"{provider}: http {exc.code}") from None
    except Exception as exc:
        raise LLMError(f"{provider}: request failed ({type(exc).__name__})") from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise LLMError(f"{provider}: non-json response") from None
    if not isinstance(data, dict):
        raise LLMError(f"{provider}: unexpected response shape")
    return data


def call_with_deadline(fn, timeout: float):
    """Run ``fn()`` in a daemon thread and give up after ``timeout`` seconds (hard bound on interview latency)."""
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["v"] = fn()
        except BaseException as exc:  # noqa: BLE001
            box["e"] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise LLMError("timeout")
    if "e" in box:
        e = box["e"]
        if isinstance(e, LLMError):
            raise e
        raise LLMError(f"provider error ({type(e).__name__})") from None
    return box.get("v")


# ── resilience: concurrency cap + circuit breakers ───────────────────────────────────────────────────────────────────────
_sem_lock = threading.Lock()
_sem: dict[int, threading.BoundedSemaphore] = {}


def acquire_slot(limit: int) -> bool:
    """Non-blocking: a busy model means the rule utterance is used instantly (a CPU box must not queue interview turns)."""
    with _sem_lock:
        s = _sem.setdefault(limit, threading.BoundedSemaphore(limit))
    return s.acquire(blocking=False)


def release_slot(limit: int) -> None:
    try:
        _sem[limit].release()
    except (KeyError, ValueError):
        pass


class Breaker:
    """Opens after ``threshold`` consecutive failures.  Per-session breakers stay open for the session (``cooldown`` None);
    the global one re-closes after ``cooldown`` seconds so a recovered server is used again."""

    def __init__(self, threshold: int, cooldown: float | None = None):
        self.threshold, self.cooldown = threshold, cooldown
        self.fails = 0
        self.opened_at: float | None = None

    @property
    def open(self) -> bool:
        if self.opened_at is None:
            return False
        if self.cooldown is not None and time.monotonic() - self.opened_at >= self.cooldown:
            self.fails, self.opened_at = 0, None
            return False
        return True

    def ok(self) -> None:
        self.fails = 0

    def fail(self) -> None:
        self.fails += 1
        if self.fails >= self.threshold and self.opened_at is None:
            self.opened_at = time.monotonic()


_b_lock = threading.Lock()
_session_breakers: OrderedDict[str, Breaker] = OrderedDict()
_global_breaker = Breaker(5, cooldown=60.0)
STATS: dict[str, int] = {"calls": 0, "used": 0, "fallback": 0, "violations": 0, "timeouts": 0, "errors": 0, "busy": 0, "breaker": 0}


def session_breaker(key: object, threshold: int) -> Breaker:
    k = str(key)
    with _b_lock:
        b = _session_breakers.get(k)
        if b is None:
            b = _session_breakers[k] = Breaker(threshold)
            while len(_session_breakers) > 2000:
                _session_breakers.popitem(last=False)
        else:
            _session_breakers.move_to_end(k)
        return b


def global_breaker() -> Breaker:
    return _global_breaker


def reset_state() -> None:
    """Test helper."""
    global _global_breaker
    with _b_lock:
        _session_breakers.clear()
        _global_breaker = Breaker(5, cooldown=60.0)
    for k in STATS:
        STATS[k] = 0
