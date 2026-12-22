"""Deterministic provider for tests: no network.  ``reply`` is a string, or a callable (system, user) -> str."""

from __future__ import annotations

import time

from .base import LLMError, LLMProvider


class FakeProvider(LLMProvider):
    name = "fake"

    def __init__(self, reply="", *, latency: float = 0.0, raises: Exception | None = None):
        self.reply = reply
        self.latency = latency
        self.raises = raises
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str, timeout: float) -> str:
        self.calls.append((system, user))
        if self.latency:
            time.sleep(self.latency)
        if self.raises is not None:
            raise LLMError("fake provider failure")
        return self.reply(system, user) if callable(self.reply) else self.reply
