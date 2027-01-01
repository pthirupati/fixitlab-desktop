"""A fixed clock and fixed random numbers while the catalog's lesson output is captured.

The track tutorials print what their commands really answer, so without this every catalog build carried new times, IDs
and sizes. Only the catalog build asks for it (``FIXITLAB_REPEATABLE=1``, with ``PYTHONHASHSEED=0`` for set order);
anywhere else ``repeatable`` does nothing. Process wide and not thread safe: it is for a single-purpose command.
"""
from __future__ import annotations

import datetime as dt
import itertools
import os
import random
import secrets
import sys
import time
import uuid
from contextlib import contextmanager
from unittest import mock

START = 1798794000.0  # 2027-01-01 09:00 UTC
TICK = 0.001  # each look at the clock moves it on, so simulated jobs still progress
_datetime, _date = dt.datetime, dt.date
_ticks = itertools.count()


def _now() -> float:
    return START + next(_ticks) * TICK


class _Meta(type):
    """The stand-ins answer isinstance and issubclass like the classes they stand in for."""

    def __instancecheck__(cls, obj):
        return isinstance(obj, cls.__mro__[1])

    def __subclasscheck__(cls, sub):
        return issubclass(sub, cls.__mro__[1])


class Clock(_datetime, metaclass=_Meta):  # module level, so the instances can be cached (pickled)
    @classmethod
    def now(cls, tz=None):
        return _datetime.fromtimestamp(_now(), tz)

    @classmethod
    def utcnow(cls):
        return _datetime.fromtimestamp(_now(), dt.timezone.utc).replace(tzinfo=None)

    @classmethod
    def today(cls):
        return cls.now()


class Day(_date, metaclass=_Meta):
    @classmethod
    def today(cls):
        return _date.fromtimestamp(_now())


@contextmanager
def repeatable():
    if os.environ.get("FIXITLAB_REPEATABLE") != "1":
        yield
        return
    global _ticks
    _ticks = itertools.count()
    rng = random.Random(0)
    real_datetime, real_date, gmtime, localtime, strftime = _datetime, _date, time.gmtime, time.localtime, time.strftime
    real_time = time.time
    now = _now

    def token_bytes(n=None):
        return rng.randbytes(32 if n is None else n)

    patches = [
        mock.patch.object(time, "time", now),
        mock.patch.object(time, "time_ns", lambda: int(now() * 1e9)),
        mock.patch.object(time, "gmtime", lambda secs=None: gmtime(now() if secs is None else secs)),
        mock.patch.object(time, "localtime", lambda secs=None: localtime(now() if secs is None else secs)),
        mock.patch.object(time, "strftime", lambda fmt, t=None: strftime(fmt, localtime(now()) if t is None else t)),
        mock.patch.object(os, "urandom", token_bytes),
        mock.patch.object(uuid, "uuid4", lambda: uuid.UUID(bytes=rng.randbytes(16), version=4)),
        mock.patch.object(secrets, "token_bytes", token_bytes),
        mock.patch.object(secrets, "token_hex", lambda n=None: token_bytes(n).hex()),
        mock.patch.object(secrets, "choice", rng.choice),
        mock.patch.object(secrets, "randbelow", rng.randrange),
        mock.patch.object(dt, "datetime", Clock),
        mock.patch.object(dt, "date", Day),
    ]
    # Modules that imported the classes or the clock by name hold their own reference.
    for name, module in list(sys.modules.items()):
        if module is None or not (name.startswith("apps.") or name == "django.utils.timezone"):
            continue
        for attr, value in list(vars(module).items()):
            if value is real_datetime:
                patches.append(mock.patch.object(module, attr, Clock))
            elif value is real_date:
                patches.append(mock.patch.object(module, attr, Day))
            elif value is real_time:
                patches.append(mock.patch.object(module, attr, now))
    state = random.getstate()
    random.seed(0)
    for patch in patches:
        patch.start()
    try:
        yield
    finally:
        for patch in reversed(patches):
            patch.stop()
        random.setstate(state)
