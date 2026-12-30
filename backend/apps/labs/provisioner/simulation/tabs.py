"""A second terminal on the same simulated host: one machine, separate login sessions.

The shell object keeps the directory, user and variables of "the" session on the lab state.  An extra tab keeps its own
copy and swaps it in only while it handles input, so `cd` or `su` in one tab does not move the other, while files,
services and processes are shared, as on a real host.
"""
from __future__ import annotations

import threading
import weakref

_LOCKS: "weakref.WeakKeyDictionary[object, threading.RLock]" = weakref.WeakKeyDictionary()
_GUARD = threading.Lock()

_FIELDS = ("cwd", "current_user", "env", "last_exit_code", "editor")


def shell_lock(shell) -> threading.RLock:
    """Tabs on one shell take turns: they share its state object."""
    with _GUARD:
        lock = _LOCKS.get(shell)
        if lock is None:
            lock = _LOCKS[shell] = threading.RLock()
        return lock


def _repl_store(state) -> dict:
    return state.__dict__.setdefault("lx", {}).setdefault("db", {})


def capture(shell) -> dict:
    state = shell.state
    session = {name: getattr(state, name, None) for name in _FIELDS}
    session.update(state=state, su_stack=state.__dict__.get("su_stack", []), repl=_repl_store(state).get("repl"))
    return session


def apply(shell, session: dict) -> None:
    state = shell.state = session["state"]
    for name in _FIELDS:
        setattr(state, name, session[name])
    state.__dict__["su_stack"] = session["su_stack"]
    _repl_store(state)["repl"] = session["repl"]


class TabSession:
    """The login session of one extra tab."""

    def __init__(self, shell):
        with shell_lock(shell):
            current = capture(shell)
        state = current["state"]
        stack = current["su_stack"]
        user = stack[0][0] if stack else current["current_user"]
        account = state.users.get(user)
        home = account.home if account else "/root"
        current.update(current_user=user, cwd=home, env={**current["env"], "USER": user, "HOME": home},
                       last_exit_code=0, editor=None, su_stack=[], repl=None)
        self.shell, self.mine = shell, current
        self.other: dict | None = None
        self.depth = 0

    def __enter__(self):
        if not self.depth:
            self.other = capture(self.shell)
            apply(self.shell, self.mine)
        self.depth += 1
        return self

    def __exit__(self, *exc):
        self.depth -= 1
        if not self.depth:
            self.mine = capture(self.shell)
            apply(self.shell, self.other)
        return False
