"""Further lessons so that every level of the storage tracks has at least three."""
from __future__ import annotations

from . import rest_storage_nmap

_PARTS = (rest_storage_nmap,)

# tracks this module completes: the depth test asks for three lessons at every level of each
DEEPENED: tuple = ("Nmap",)
# (lesson, task, commands that write the expected answer without looking at anything)
ANSWER_ONLY: tuple = tuple(entry for part in _PARTS for entry in part.ANSWER_ONLY)
LESSONS: tuple = tuple(one for part in _PARTS for one in part.LESSONS)
