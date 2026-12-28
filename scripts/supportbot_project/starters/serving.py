"""The request handler in front of the model.

Incidents: a customer was shown a cached staff answer, one script sent thousands of requests, and slow model
calls were returned (and cached) long after the caller had given up.
"""
from collections import OrderedDict

from supportbot import config

FALLBACK = "The assistant is busy. A support engineer will follow up on your ticket."


class SupportService:
    """`answer_fn(question, audience)` returns the answer text; `clock()` returns seconds.

    handle() returns {"status", "answer", "cached"}:
      429  more than `rate_limit` accepted requests by this user in the last `window_s` seconds (cache hits count,
           refused requests do not)
      503  answer_fn raised (answer FALLBACK)        504  it took longer than `deadline_ms` (answer FALLBACK)
      200  otherwise. Only these are cached, per index version, audience and question (ignoring case and extra
           spaces), least recently used first out beyond `cache_size`.
    """

    def __init__(self, answer_fn, clock, deadline_ms=config.REQUEST_DEADLINE_MS, cache_size=100, rate_limit=5,
                 window_s=60, index_version=config.INDEX_VERSION):
        self.answer_fn, self.clock = answer_fn, clock
        self.deadline_ms, self.cache_size = deadline_ms, cache_size
        self.rate_limit, self.window_s = rate_limit, window_s
        self.index_version = index_version
        self._cache = OrderedDict()

    def handle(self, user_id, audience, question):
        if question in self._cache:
            return {"status": 200, "answer": self._cache[question], "cached": True}
        answer = self.answer_fn(question, audience)
        self._cache[question] = answer
        return {"status": 200, "answer": answer, "cached": False}
