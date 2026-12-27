"""Run something later without a thread for every waiting call.

``threading.Timer`` costs one thread per call for as long as it waits. In the desktop app a few things wait minutes
(a ticket reset after a lab closes, a team-mate's reply), so moving through labs piled those threads up.
"""
from __future__ import annotations

import heapq
import itertools
import logging
import threading
import time

logger = logging.getLogger(__name__)

_wake = threading.Condition()
_queue: list = []  # (due, order, function, args)
_order = itertools.count()
_thread: threading.Thread | None = None


def call_later(seconds: float, function, *args) -> None:
    global _thread
    with _wake:
        heapq.heappush(_queue, (time.monotonic() + seconds, next(_order), function, args))
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_loop, name="fxl-delayed", daemon=True)
            _thread.start()
        _wake.notify()


def _loop() -> None:
    while True:
        with _wake:
            while not _queue or _queue[0][0] > time.monotonic():
                _wake.wait(_queue[0][0] - time.monotonic() if _queue else None)
            _, _, function, args = heapq.heappop(_queue)
        try:
            function(*args)
        except Exception:  # noqa: BLE001 - one failed call must not stop the others
            logger.exception("Delayed call failed")
