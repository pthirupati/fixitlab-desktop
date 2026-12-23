"""File cache for the single-process desktop server, safe under its threads.

Django's FileBasedCache lets a read land in the middle of a write (on Windows the
reader can then delete the entry as expired) and its add() is not atomic.
"""
import threading

from django.core.cache.backends.filebased import FileBasedCache

_lock = threading.RLock()


def _locked(name):
    method = getattr(FileBasedCache, name)

    def call(self, *args, **kwargs):
        with _lock:
            return method(self, *args, **kwargs)

    return call


class LockedFileCache(FileBasedCache):
    pass


for _name in ("get", "set", "add", "touch", "delete", "incr", "has_key", "clear"):
    setattr(LockedFileCache, _name, _locked(_name))
