"""What the simulated `git` needs beyond one linear list of commits: revision names, three-way merging, ignore rules
and the reflog."""
from __future__ import annotations

import fnmatch
import re
from difflib import SequenceMatcher

from .git_state import GitRepo


def remember(repo: GitRepo) -> None:
    """Keep every commit findable by hash even after a reset or branch deletion drops it, and seed the reflog."""
    lists = list(repo.branches.values()) + list((repo.upstream or {}).values()) + list(repo.tracking.values())
    for commits in lists:
        for commit in commits:
            repo.objects[commit["hash"]] = commit
    if not repo.reflog:
        for i, commit in enumerate(repo.commits()):
            kind = "commit (initial)" if i == 0 else "commit"
            repo.reflog.append([commit["hash"], f"{kind}: {commit['message']}"])


def history(repo: GitRepo, tip: str) -> list[dict]:
    """The commits reachable from `tip`, oldest first (first parent's history first, then what a merge brought in)."""
    seen: set[str] = set()
    out: list[dict] = []
    stack = [(tip, False)]
    while stack:
        digest, expanded = stack.pop()
        commit = repo.objects.get(digest)
        if commit is None:
            continue
        if expanded:
            out.append(commit)
            continue
        if digest in seen:
            continue
        seen.add(digest)
        stack.append((digest, True))
        for parent in reversed(commit.get("parents") or []):
            stack.append((parent, False))
    return out


def resolve(repo: GitRepo, ref: str) -> dict | None:
    """HEAD, HEAD~2, HEAD^, HEAD@{3}, a branch, origin/branch, a tag or an abbreviated hash."""
    match = re.fullmatch(r"(.+?)((?:[~^]\d*)*)", ref or "")
    if not match:
        return None
    name, steps = match.group(1), match.group(2)
    commit = _named(repo, name)
    for op, count in re.findall(r"([~^])(\d*)", steps):
        n = int(count) if count else 1
        if op == "~":
            for _ in range(n):
                commit = _parent(repo, commit, 0)
        elif n:
            commit = _parent(repo, commit, n - 1)
    return commit


def _parent(repo: GitRepo, commit: dict | None, index: int) -> dict | None:
    parents = (commit or {}).get("parents") or []
    return repo.objects.get(parents[index]) if index < len(parents) else None


def _named(repo: GitRepo, name: str) -> dict | None:
    log = re.fullmatch(r"(.*?)@\{(\d+)\}", name)
    if log:
        branch, n = log.group(1), int(log.group(2))
        entries = repo.tracking_log.get(branch[7:], []) if branch.startswith("origin/") else repo.reflog
        return repo.objects.get(entries[-1 - n][0]) if n < len(entries) else None
    if name == "HEAD":
        commits = repo.commits()
        return commits[-1] if commits else None
    if name in repo.branches:
        return repo.branches[name][-1] if repo.branches[name] else None
    if name.startswith("origin/") and repo.tracking.get(name[7:]):
        return repo.tracking[name[7:]][-1]
    if name in repo.tags:
        return repo.objects.get(repo.tags[name])
    if len(name) >= 4 and re.fullmatch(r"[0-9a-f]+", name):
        found = [c for digest, c in repo.objects.items() if digest.startswith(name)]
        return found[0] if len(found) == 1 else None
    return None


def snapshot(repo: GitRepo, commit: dict | None) -> dict[str, str]:
    return dict(commit["files"]) if commit else {}


def parent_snapshot(repo: GitRepo, commit: dict) -> dict[str, str]:
    return snapshot(repo, _parent(repo, commit, 0))


# ── three-way merge ──────────────────────────────────────────────────────────

def _hunks(base: list[str], other: list[str]) -> list[tuple[int, int, list[str]]]:
    matcher = SequenceMatcher(a=base, b=other, autojunk=False)
    return [(i1, i2, other[j1:j2]) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]


def merge_text(base: str, ours: str, theirs: str, label: str) -> tuple[str, bool]:
    """Line-based merge.  Changes that overlap or touch and differ are a conflict, marked as git marks them."""
    lines = base.splitlines()
    mine, their = _hunks(lines, ours.splitlines()), _hunks(lines, theirs.splitlines())
    out: list[str] = []
    conflict = False
    at = i = j = 0
    while i < len(mine) or j < len(their):
        starts = [h[0] for h in (mine[i:i + 1] + their[j:j + 1])]
        lo = hi = min(starts)
        a: list = []
        b: list = []
        grew = True
        while grew:
            grew = False
            if i < len(mine) and mine[i][0] <= hi:
                a.append(mine[i])
                hi = max(hi, mine[i][1])
                i += 1
                grew = True
            if j < len(their) and their[j][0] <= hi:
                b.append(their[j])
                hi = max(hi, their[j][1])
                j += 1
                grew = True
        out += lines[at:lo]

        def side(hunks, lo=lo, hi=hi):
            text, pos = [], lo
            for start, end, new in hunks:
                text += lines[pos:start] + new
                pos = end
            return text + lines[pos:hi]

        left, right = side(a), side(b)
        if not b or left == right:
            out += left
        elif not a:
            out += right
        else:
            conflict = True
            out += ["<<<<<<< HEAD", *left, "=======", *right, f">>>>>>> {label}"]
        at = hi
    out += lines[at:]
    return "\n".join(out) + ("\n" if out else ""), conflict


def merge_trees(base: dict, ours: dict, theirs: dict, label: str) -> tuple[dict, list[str]]:
    """(merged files, conflicting paths)."""
    merged: dict[str, str] = {}
    conflicts: list[str] = []
    for path in sorted(set(base) | set(ours) | set(theirs)):
        b, o, t = base.get(path), ours.get(path), theirs.get(path)
        if o == t or t == b:
            result = o
        elif o == b:
            result = t
        elif o is None or t is None:  # changed on one side, deleted on the other
            result = o if o is not None else t
            conflicts.append(path)
        else:
            result, clash = merge_text(b or "", o, t, label)
            if clash:
                conflicts.append(path)
        if result is not None:
            merged[path] = result
    return merged, conflicts


# ── ignore rules ─────────────────────────────────────────────────────────────

def ignore_rule(gitignore: str, path: str) -> tuple[int, str] | None:
    """(line number, pattern) of the root .gitignore rule that ignores `path`, or None."""
    found = None
    parts = path.split("/")
    for number, raw in enumerate(gitignore.splitlines(), 1):
        pattern = raw.strip()
        if not pattern or pattern.startswith("#"):
            continue
        negated = pattern.startswith("!")
        body = pattern.lstrip("!")
        directory = body.endswith("/")
        body = body.rstrip("/")
        anchored = "/" in body
        body = body.lstrip("/")
        names = parts[:-1] if directory else parts
        if anchored:
            hit = any(fnmatch.fnmatch("/".join(parts[:i + 1]), body) for i in range(len(names)))
        else:
            hit = any(fnmatch.fnmatch(name, body) for name in names)
        if hit:
            found = None if negated else (number, pattern)
    return found
