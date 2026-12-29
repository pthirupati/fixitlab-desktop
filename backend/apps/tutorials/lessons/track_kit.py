"""Compact way to write a track lesson, and the state checks those lessons share."""
from __future__ import annotations

import json
import re

from .base import Lesson, quiz, run, task
from .util import no_setup


def _split(rows: list, width: int) -> tuple:
    out = tuple(tuple(part.strip() for part in row.split(" | ")) for row in rows)
    assert all(len(row) == width for row in out), rows
    return out


def lesson(slug, tech, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world, steps,
           check_understanding, minutes=20, setup=no_setup, **machine) -> Lesson:
    """`words` rows are "term | meaning", `parts` "component | does | breaks", `failures` "symptom | check | fix";
    `check_understanding` is (question, options, index of the answer, explanation)."""
    return Lesson(slug=slug, tech=tech, level=level, title=title, summary=summary, simple=simple, analogy=analogy, why=why,
                  words=_split(words, 2), diagram=diagram, parts=_split(parts, 3), failures=_split(failures, 3),
                  real_world=real_world, minutes=minutes, setup=setup,
                  steps=(*steps, quiz("quiz", "Check your understanding", *check_understanding)), **machine)


def see(sid, title, say, commands, how="", ok_codes=(0,)):
    """A run step whose expectations are the commands themselves (the learner types them as shown)."""
    patterns = [r"\s+".join(re.escape(word) for word in command.split()) for command in commands]
    return run(sid, title, say, commands, patterns, how=how, ok_codes=ok_codes)


def files(content: dict):
    """A setup that writes these files onto the lesson's Linux machine."""
    def setup(env) -> None:
        from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile

        for path, text in content.items():
            mkdir(env.state, path.rsplit("/", 1)[0] or "/")
            mkfile(env.state, path, text)
    return setup


def content_of(env, path: str) -> str | None:
    """A file on either kind of lesson machine (Linux shell or modelled GPU node)."""
    if env.node is not None:
        entry = env.state["fs"].get(path)
        return None if entry is None else entry.get("c") or ""
    from .util import text_of

    return text_of(env, path)


def has_text(path: str, *patterns: str, why: str = ""):
    """The file exists and matches every regular expression."""
    def check(env):
        text = content_of(env, path)
        if text is None:
            return False, f"{path} does not exist yet."
        for pattern in patterns:
            if not re.search(pattern, text, re.M):
                return False, why or f"{path} is missing something the task asks for."
        return True, ""
    return check


def both(*checks):
    def check(env):
        for one in checks:
            done, detail = one(env)
            if not done:
                return False, detail
        return True, ""
    return check


def ran(env, pattern: str) -> bool:
    """The learner ran a command matching `pattern`, successfully, on this machine."""
    rx = re.compile(r"(?:^|&&|\|\||;|\|)\s*(?:sudo\s+)?(?:" + pattern + ")")
    return any(entry["code"] == 0 and rx.search(entry["cmd"]) for entry in env.history)


def after(check, *needs: tuple):
    """`check` counts only once the analysis behind it was done on this machine: an answer typed in from elsewhere
    proves nothing.  Each need is (command regex, the words that name it to the learner)."""
    def done(env):
        for pattern, name in needs:
            if not ran(env, pattern):
                return False, f"Look before you answer: run {name} on this machine first."
        return check(env)
    return done


def engine_state(env, console: str) -> dict:
    """The engine's state behind a lesson console."""
    con = env.consoles[console]
    if callable(getattr(con, "data", None)):
        return con.data()
    load = getattr(con.engine, "_load", None) or getattr(con.engine, "_load_session")
    return load(con.sid)["state"]


def holds(console: str, key: str, *values: str, why: str = ""):
    """The engine's `key` collection mentions every value."""
    def check(env):
        blob = json.dumps(engine_state(env, console).get(key), default=str)
        for value in values:
            if f'"{value}"' not in blob:
                return False, why or f"{value} is not in {key.replace('_', ' ')} yet."
        return True, ""
    return check


def where(console: str, test, why: str):
    """`test(engine state)` is true."""
    def check(env):
        return (True, "") if test(engine_state(env, console)) else (False, why)
    return check


def named(rows, name: str) -> dict:
    return next((row for row in rows or [] if row.get("name") == name), {})


__all__ = ["lesson", "see", "files", "has_text", "both", "holds", "where", "named", "content_of", "engine_state", "task", "run"]


def answers(console: str, command: str, *patterns: str, why: str = "That is not what the service reports yet."):
    """A read-only `command` on the lesson's console answers with every pattern: the check asks the service itself."""
    def check(env):
        output, code = env.consoles[console].run(command)
        return (True, "") if code == 0 and all(re.search(p, output, re.M) for p in patterns) else (False, why)
    return check
