"""Small builders for the track lessons: files on the lesson machine and checks that read them."""
from __future__ import annotations

import json
import re

import yaml

from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile

from .base import Lesson, quiz, run, task
from .util import text_of


def files(root: str, **contents):
    """Setup that writes `name__ext='text'` files under `root` (double underscore stands for a dot)."""
    def setup(env):
        mkdir(env.state, root)
        for name, content in contents.items():
            mkfile(env.state, f"{root}/{name.replace('__', '.').replace('_D_', '-')}", content)
    return setup


def has(path: str, *patterns: str, why: str, lacks: tuple = ()):
    """The file holds every pattern and none of `lacks` (multiline regular expressions)."""
    def check(env):
        text = text_of(env, path) or ""
        ok = all(re.search(p, text, re.M) for p in patterns) and not any(re.search(p, text, re.M) for p in lacks)
        return bool(text) and ok, why
    return check


def data(env, path: str):
    """The YAML or JSON document in a file, or an empty mapping when it does not parse."""
    try:
        text = text_of(env, path) or ""
        value = json.loads(text) if path.endswith(".json") else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def doc(path: str, test, why: str):
    """`test(parsed document)` is true; anything missing or of the wrong shape is simply not done yet."""
    def check(env):
        try:
            return bool(test(data(env, path))), why
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            return False, why
    return check


def cat(path: str, how: str, title: str = "Read the file", say: str = "Look before you change anything.", sid: str = "read"):
    name = path.rsplit("/", 1)[-1]
    return run(sid, title, say, [f"cat {path}"], [r"cat\s+\S*" + re.escape(name)], how=how)


def write(path: str, *lines: str) -> list[str]:
    """Commands that write a file line by line; the lines must not contain a single quote."""
    return [f"echo '{line}' {'>' if i == 0 else '>>'} {path}" for i, line in enumerate(lines)]


def lesson(slug: str, tech: str, level: str, title: str, summary: str, *, simple: str, analogy: str, why: str, words: dict,
           diagram: str, parts: list, failures: list, real: str, steps: list, ask: tuple, setup=None, consoles: tuple = (),
           cwd: str = "/root", minutes: int = 20) -> Lesson:
    """`ask` is (question, correct answer, [wrong answers]); the correct one is placed by the slug so it moves about."""
    question, right, wrong, explanation = ask
    options = list(wrong)
    answer = sum(map(ord, slug)) % (len(options) + 1)
    options.insert(answer, right)
    from .util import no_setup

    return Lesson(slug=slug, tech=tech, title=title, level=level, minutes=minutes, summary=summary, simple=simple,
                  analogy=analogy, why=why, words=tuple(words.items()), diagram=diagram, parts=tuple(parts),
                  failures=tuple(failures), real_world=real, setup=setup or no_setup, consoles=consoles, cwd=cwd,
                  steps=(*steps, quiz("quiz", "Check your understanding", question, options, answer, explanation)))


__all__ = ["cat", "data", "doc", "files", "has", "lesson", "run", "task", "write"]
