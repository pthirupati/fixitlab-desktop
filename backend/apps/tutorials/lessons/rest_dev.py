"""Further lessons so that every level of the dev tracks has at least three."""
from __future__ import annotations

from . import rest_dev_js, rest_dev_node, rest_dev_python, rest_dev_react

_MODULES = (rest_dev_python, rest_dev_js, rest_dev_node, rest_dev_react)

# tracks this module completes: the depth test asks for three lessons at every level of each
DEEPENED: tuple = ("Python", "JavaScript", "Node.js", "React")
# (lesson, task, commands that write the expected answer without looking at anything)
ANSWER_ONLY: tuple = tuple(entry for module in _MODULES for entry in module.ANSWER_ONLY)
LESSONS: tuple = tuple(lesson for module in _MODULES for lesson in module.LESSONS)
