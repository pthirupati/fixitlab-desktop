"""A tiny git repository model plus YAML helpers for the graded CI/CD and GitOps labs.

The repository is plain JSON state: commits hold a full snapshot of the files they touched or inherited, branches point at a
commit. A commit is the only way a file changes, so a pipeline run, an Argo CD sync or a Flux reconcile always reads the
files of a specific commit, exactly as the real systems read a specific revision.

YAML is parsed with the 1.2 booleans GitHub Actions uses, so the workflow key `on:` stays the string "on".
"""

from __future__ import annotations

import fnmatch
import hashlib
import re

import yaml


class _Loader(yaml.SafeLoader):
    """SafeLoader where only true/false are booleans (YAML 1.2): `on`, `off`, `yes`, `no` stay strings."""


_Loader.yaml_implicit_resolvers = {k: [(t, r) for t, r in v if t != "tag:yaml.org,2002:bool"]
                                   for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()}
_Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))


def _err(exc: yaml.YAMLError) -> str:
    mark = getattr(exc, "problem_mark", None)
    problem = getattr(exc, "problem", None) or str(exc)
    return f"line {mark.line + 1}: {problem}" if mark else str(problem)


def parse(text: str) -> tuple[object, str]:
    """Parse one YAML document. Returns (object, "") or (None, "line N: problem")."""
    try:
        return yaml.load(text or "", Loader=_Loader), ""
    except yaml.YAMLError as exc:
        return None, _err(exc)


def parse_all(text: str) -> tuple[list, str]:
    """Parse a multi-document stream, dropping empty documents."""
    try:
        return [d for d in yaml.load_all(text or "", Loader=_Loader) if d is not None], ""
    except yaml.YAMLError as exc:
        return [], _err(exc)


def dump(obj) -> str:
    return yaml.safe_dump(obj, sort_keys=False, default_flow_style=False, width=100)


# ── repository ────────────────────────────────────────────────────────────────

def sha_for(parent: str, message: str, seq: int) -> str:
    return hashlib.blake2b(f"{parent}|{message}|{seq}".encode(), digest_size=4).hexdigest()[:7]


def new_repo(name: str, files: dict[str, str], *, branch: str = "main", author: str = "dev", message: str = "initial commit") -> dict:
    repo = {"name": name, "default_branch": branch, "branches": {}, "commits": {}, "seq": 0}
    sha = sha_for("", message, 0)
    repo["commits"][sha] = {"sha": sha, "parent": "", "message": message, "author": author, "branch": branch, "seq": 0,
                            "files": dict(files), "changed": sorted(files), "reverts": ""}
    repo["branches"][branch] = sha
    return repo


def branch_head(repo: dict, branch: str) -> str:
    return repo["branches"].get(branch, "")


def files_at(repo: dict, ref: str) -> dict[str, str]:
    """Files at a branch name or a commit sha ({} for an unknown ref)."""
    sha = repo["branches"].get(ref) or (ref if ref in repo["commits"] else "")
    return dict(repo["commits"][sha]["files"]) if sha else {}


def commit(repo: dict, branch: str, changes: dict[str, str | None], message: str, author: str = "lab-user") -> str:
    """Create a commit on `branch` (created from the default branch when new). `None` deletes a path."""
    if branch not in repo["branches"]:
        repo["branches"][branch] = repo["branches"][repo["default_branch"]]
    parent = repo["branches"][branch]
    files = dict(repo["commits"][parent]["files"])
    for path, text in changes.items():
        if text is None:
            files.pop(path, None)
        else:
            files[path] = text
    repo["seq"] += 1
    sha = sha_for(parent, message, repo["seq"])
    repo["commits"][sha] = {"sha": sha, "parent": parent, "message": message, "author": author, "branch": branch,
                            "seq": repo["seq"], "files": files, "changed": sorted(changes), "reverts": ""}
    repo["branches"][branch] = sha
    return sha


def log(repo: dict, branch: str, limit: int = 50) -> list[dict]:
    """Commits reachable from the branch head, newest first (metadata only)."""
    out, sha = [], repo["branches"].get(branch, "")
    while sha and len(out) < limit:
        c = repo["commits"][sha]
        out.append({k: c[k] for k in ("sha", "parent", "message", "author", "branch", "changed", "reverts")})
        sha = c["parent"]
    return out


def ancestry(repo: dict, branch: str) -> list[str]:
    return [c["sha"] for c in log(repo, branch, 500)]


def revert(repo: dict, branch: str, sha: str, author: str = "lab-user") -> tuple[bool, str]:
    """`git revert <sha>`: undo the commit's change to each path it touched. Conflicts when a later commit touched the path."""
    if sha not in ancestry(repo, branch):
        return False, f"{sha} is not on {branch}"
    c = repo["commits"][sha]
    if not c["parent"]:
        return False, "cannot revert the root commit"
    parent_files, head = repo["commits"][c["parent"]]["files"], files_at(repo, branch)
    changes: dict[str, str | None] = {}
    for path in c["changed"]:
        if head.get(path) != c["files"].get(path):
            return False, f"error: could not revert {sha}: conflict in {path} (a later commit changed it)"
        changes[path] = parent_files.get(path)
    new = commit(repo, branch, changes, f'Revert "{c["message"]}"', author)
    repo["commits"][new]["reverts"] = sha
    return True, new


def exists_dir(files: dict[str, str], directory: str) -> bool:
    d = directory.strip("/").removeprefix("./")
    if d in ("", "."):
        return True
    return any(p.startswith(d + "/") for p in files)


def norm_path(base: str, rel: str) -> str:
    """Join and normalise a repo-relative path (no leading slash, resolves . and ..)."""
    parts: list[str] = []
    for seg in (base.strip("/") + "/" + rel).split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    return "/".join(parts)


def glob_files(files: dict[str, str], pattern: str) -> list[str]:
    """GitHub-style glob: `**` crosses directories, `*` does not."""
    rx = re.escape(pattern.strip("/")).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
    return sorted(p for p in files if re.fullmatch(rx, p) or fnmatch.fnmatch(p, pattern))


def hash_files(files: dict[str, str], *patterns: str) -> str:
    """Behaves like the `hashFiles()` expression: sha256 over the matched files, "" when nothing matches."""
    paths = sorted({p for pat in patterns for p in glob_files(files, pat)})
    if not paths:
        return ""
    h = hashlib.sha256()
    for p in paths:
        h.update(hashlib.sha256(files[p].encode()).digest())
    return h.hexdigest()
