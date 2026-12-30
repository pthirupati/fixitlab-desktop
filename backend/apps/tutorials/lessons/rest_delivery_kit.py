"""Compact lesson builder and the state checks shared by the delivery lessons."""
from __future__ import annotations

import re
import sqlite3

from .base import Lesson, run, task
from .track_kit import after
from .track_kit import lesson as _track_lesson

LEVELS = ("beginner", "intermediate", "advanced", "production")


def L(slug, tech, level, title, summary, *, simple, analogy, why, words, diagram, parts, failures, real, steps, ask,
      **machine) -> Lesson:
    """`words` rows are "term | meaning", `parts` "component | does | breaks", `failures` "symptom | check | fix";
    `ask` is (question, right answer, [wrong answers], explanation); the slug decides where the right one sits."""
    question, right, wrong, explanation = ask
    options = list(wrong)
    answer = sum(map(ord, slug)) % (len(options) + 1)
    options.insert(answer, right)
    return _track_lesson(slug, tech, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real,
                         steps, (question, options, answer, explanation), **machine)


def step(sid, title, say, command, seen, how="", ok_codes=(0,)):
    """One command the learner runs; `seen` is the regex that proves it."""
    return run(sid, title, say, [command], [seen], how=how, ok_codes=ok_codes)


# ------------------------------------------------------------------------------------------------ SQL
def sqlite(text: str) -> str:
    return f'sqlite3 lab.db "{text}"'


def mysql(text: str) -> str:
    return f'mysql -e "{text}"'


def psql(text: str) -> str:
    return f'psql -c "{text}"'


SQLITE, MYSQL, PSQL = r"sqlite3\s+.*", r"mysql\s+.*", r"psql\s+.*"


def _db(env):
    """The lesson's one database console, with its catalogue views brought up to date."""
    console = next(iter(env.consoles.values()))
    if console.dialect != "sqlite":
        console.db.refresh_catalog()
    return console


def rows(query: str, expected: list, why: str):
    def check(env):
        return _db(env).rows(query) == expected, why
    return check


def index_on(table: str, *columns: str, why: str = ""):
    def check(env):
        db = _db(env)
        for name, in db.rows(f"SELECT name FROM pragma_index_list('{table}')"):
            got = [r[0] for r in db.rows(f"SELECT name FROM pragma_index_info('{name}') ORDER BY seqno")]
            if got[:len(columns)] == list(columns):
                return True, ""
        return False, why or f"{table} needs an index on ({', '.join(columns)}), in that order."
    return check


def defined(name: str, *patterns: str, why: str):
    """The stored definition of a table, view, index or trigger matches every pattern (case ignored)."""
    def check(env):
        found = _db(env).rows(f"SELECT sql FROM sqlite_master WHERE name = '{name}'")
        text = (found[0][0] or "") if found else ""
        return bool(text) and all(re.search(p, text, re.I | re.S) for p in patterns), why
    return check


def refuses(*statements: str, why: str, accepts: tuple = ()):
    """The database itself rejects every statement with a constraint error and takes every one in `accepts`."""
    def check(env):
        con = _db(env).con

        def taken(statement):
            """True if it goes in, False if a constraint stops it, None if it cannot run at all."""
            try:
                con.execute("SAVEPOINT probe")
                try:
                    con.execute(statement)
                    return True
                finally:
                    con.execute("ROLLBACK TO probe")
                    con.execute("RELEASE probe")
            except sqlite3.IntegrityError:
                return False
            except sqlite3.Error:
                return None

        ok = all(taken(s) is False for s in statements) and all(taken(s) is True for s in accepts)
        return ok, why
    return check


def behaves(statements: tuple, query: str, expected: list, why: str):
    """Try `statements` and undo them again: while they are in place `query` answers `expected`."""
    def check(env):
        con = _db(env).con
        try:
            con.execute("SAVEPOINT probe")
            try:
                for statement in statements:
                    con.execute(statement)
                got = [tuple(r) for r in con.execute(query).fetchall()]
            finally:
                con.execute("ROLLBACK TO probe")
                con.execute("RELEASE probe")
        except sqlite3.Error:
            return False, why
        return got == expected, why
    return check


def every(*checks):
    def check(env):
        for one in checks:
            done, detail = one(env)
            if not done:
                return False, detail
        return True, ""
    return check


__all__ = ["L", "LEVELS", "MYSQL", "PSQL", "SQLITE", "after", "behaves", "defined", "every", "index_on", "mysql", "psql", "refuses",
           "rows", "run", "sqlite", "step", "task"]
