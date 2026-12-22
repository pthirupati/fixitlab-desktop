"""Shared helpers for the real SQL labs of the database / mysql / postgresql / sqlite technologies.

Every lab is a plain dict (see LAB_KEYS). Labs are graded by the `sql` runtime in
`backend/apps/labs/code_exec.py`: the read-only fixture file(s) and the learner's `solution.sql` are applied, in that
order, to a fresh in-memory SQLite database and each test (Python code) then asserts on real rows, schema, constraints and
EXPLAIN QUERY PLAN output. Tests never look at the text of the learner's SQL.
"""
from __future__ import annotations

LAB_KEYS = (
    "slug", "tech", "title", "difficulty", "minutes", "xp", "summary", "symptom", "engine", "instructions", "files",
    "visible", "hidden", "hints", "solution", "shortcuts", "tags", "learn", "limits",
)

# Helpers available to every test (the harness already provides db, rows, scalar, tables, columns, indexes, explain).
PRE = (
    "def raises(sql, params=()):\n"
    "    try:\n"
    "        db.execute(sql, params)\n"
    "    except sqlite3.IntegrityError:\n"
    "        return True\n"
    "    return False\n"
    "def plan(sql, params=()):\n"
    "    return ' | '.join(str(r[-1]) for r in db.execute('EXPLAIN QUERY PLAN ' + sql, params))\n"
)


def seq(n: int) -> str:
    """Prefix for INSERT ... SELECT that generates the integers 1..n deterministically."""
    return f"WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n < {n})"


def test(code: str, fixture: str | None = None) -> str:
    """Wrap test code with the shared helpers. With `fixture`, `orig()` returns a pristine copy of the fixture database
    (what the data looked like BEFORE the learner's script), so a test can prove nothing was lost or altered."""
    head = PRE
    if fixture is not None:
        head += (
            f"_FIXTURE = {fixture!r}\n"
            "def orig():\n"
            "    c = sqlite3.connect(':memory:')\n"
            "    c.executescript(_FIXTURE)\n"
            "    return c\n"
        )
    return head + code.strip("\n") + "\n"


def compose(lab: dict, entry_text: str) -> str:
    """The exact source the grader sees: read-only files first, then the entry file."""
    parts = [f["content"] for f in lab["files"] if f.get("readonly")]
    parts.append(entry_text)
    return "\n\n".join(parts)


def fixture_text(lab: dict) -> str:
    return "\n\n".join(f["content"] for f in lab["files"] if f.get("readonly"))


def calc(fixture: str, sql: str):
    """Evaluate `sql` on a pristine copy of the fixture so a test can embed the true value instead of a typed-in guess."""
    import sqlite3
    con = sqlite3.connect(":memory:")
    try:
        con.executescript(fixture)
        r = con.execute(sql).fetchall()
    finally:
        con.close()
    return r[0][0] if len(r) == 1 and len(r[0]) == 1 else [tuple(x) for x in r]
