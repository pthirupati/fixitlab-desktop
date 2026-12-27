"""File cache for the single-process desktop server, safe under its threads.

Django's FileBasedCache lets a read land in the middle of a write (on Windows the
reader can then delete the entry as expired) and its add() is not atomic.
"""
import pickle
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
    def prune_expired(self) -> int:
        """Delete expired entries. Django only does so when one is read again, so they pile up, and every write
        lists the whole folder."""
        removed = 0
        for name in self._list_cache_files():
            with _lock:
                try:
                    with open(name, "rb") as fh:
                        removed += self._is_expired(fh)  # closes and deletes an expired one
                except (OSError, EOFError, pickle.UnpicklingError):
                    continue
        return removed


for _name in ("get", "set", "add", "touch", "delete", "incr", "has_key", "clear"):
    setattr(LockedFileCache, _name, _locked(_name))
