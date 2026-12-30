"""A repository on the lesson machine, and checks that read what was actually committed to it."""
from __future__ import annotations

import yaml

from apps.labs.provisioner.simulation.git_state import GitSimState, seed_repo
from apps.labs.provisioner.simulation.linux_labs import mkdir

from .util import text_of


def repo(root: str, history: list, dirs: tuple = ()):
    """Setup: a repository at `root` whose main branch has these (message, {path: content}) commits."""
    def setup(env) -> None:
        if getattr(env.state, "git", None) is None:
            env.state.git = GitSimState()
        mkdir(env.state, root)
        names = {path.rsplit("/", 1)[0] for _, delta in history for path in delta if "/" in path}
        for name in sorted(names | set(dirs)):
            mkdir(env.state, f"{root}/{name}")
        seed_repo(env.state.git, env.state, root, {}, history=list(history))
    return setup


def _repo(env, root: str):
    return env.state.git.repo_for(root)


def committed(env, root: str, path: str) -> str:
    """The file as the newest commit on the current branch has it, or an empty string."""
    return _repo(env, root).tracked_files().get(path, "")


def committed_yaml(env, root: str, path: str) -> dict:
    try:
        value = yaml.safe_load(committed(env, root, path))
    except (yaml.YAMLError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def saved(root: str, path: str, test, why: str):
    """`test(text of the committed file)` is true."""
    def check(env):
        return bool(test(committed(env, root, path))), why
    return check


def saved_yaml(root: str, path: str, test, why: str):
    """`test(parsed committed YAML)` is true; anything of the wrong shape is simply not done yet."""
    def check(env):
        try:
            return bool(test(committed_yaml(env, root, path))), why
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            return False, why
    return check


def working_yaml(root: str, path: str, test, why: str):
    """`test(parsed YAML of the file on disk)` is true."""
    def check(env):
        try:
            return bool(test(yaml.safe_load(text_of(env, f"{root}/{path}") or "") or {})), why
        except (yaml.YAMLError, RecursionError, KeyError, IndexError, TypeError, AttributeError, ValueError):
            return False, why
    return check


def tip_message(env, root: str) -> str:
    commits = _repo(env, root).commits()
    return commits[-1]["message"] if commits else ""


def new_commit(root: str, seeded: int, why: str, *words: str):
    """There is at least one commit after the seeded ones, and the newest message mentions every word."""
    def check(env):
        commits = _repo(env, root).commits()
        message = tip_message(env, root).lower()
        return len(commits) > seeded and all(w.lower() in message for w in words), why
    return check


def tagged(root: str, name: str, test, why: str):
    """The tag exists and `test(files of the tagged commit)` is true."""
    def check(env):
        repo_ = _repo(env, root)
        target = repo_.tags.get(name)
        for commits in repo_.branches.values():
            for commit in commits:
                if commit["hash"] == target:
                    return bool(test(commit["files"])), why
        return False, why
    return check
