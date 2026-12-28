"""The request handler in front of the model: limits, cache and deadlines."""
from collections import OrderedDict

from supportbot import config

FALLBACK = "The assistant is busy. A support engineer will follow up on your ticket."


class SupportService:
    """`answer_fn(question, audience)` returns the answer text; `clock()` returns seconds."""

    def __init__(self, answer_fn, clock, deadline_ms=config.REQUEST_DEADLINE_MS, cache_size=100, rate_limit=5,
                 window_s=60, index_version=config.INDEX_VERSION):
        self.answer_fn, self.clock = answer_fn, clock
        self.deadline_ms, self.cache_size = deadline_ms, cache_size
        self.rate_limit, self.window_s = rate_limit, window_s
        self.index_version = index_version
        self._cache = OrderedDict()
        self._seen = {}

    def handle(self, user_id, audience, question):
        """{'status': 200 | 429 | 503 | 504, 'answer': str, 'cached': bool}"""
        now = self.clock()
        recent = [t for t in self._seen.get(user_id, []) if now - t < self.window_s]
        if len(recent) >= self.rate_limit:
            self._seen[user_id] = recent
            return {"status": 429, "answer": "Too many requests. Try again in a minute.", "cached": False}
        self._seen[user_id] = recent + [now]
        key = (self.index_version, audience, " ".join(question.lower().split()))
        if key in self._cache:
            self._cache.move_to_end(key)
            return {"status": 200, "answer": self._cache[key], "cached": True}
        started = self.clock()
        try:
            answer = self.answer_fn(question, audience)
        except Exception:
            return {"status": 503, "answer": FALLBACK, "cached": False}
        if (self.clock() - started) * 1000 > self.deadline_ms:
            return {"status": 504, "answer": FALLBACK, "cached": False}
        self._cache[key] = answer
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)
        return {"status": 200, "answer": answer, "cached": False}
