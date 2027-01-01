"""`git` command implementation for the RHEL terminal simulation.

Backed by GitSimState (git_state.py); working-tree contents live in the shared
VFS so file edits made with echo/vi/sed are what git sees.
"""

from __future__ import annotations

import re
import time

from . import git_history as gh
from .git_state import GitRepo, GitSimState, _short_hash

IGNORED_DIRS = (".git/",)


def _worktree(state, root: str) -> dict[str, str]:
    """All files under repo root in the VFS, as {relpath: content}."""
    prefix = root.rstrip("/") + "/"
    out: dict[str, str] = {}
    for path, node in state.vfs.items():
        if not path.startswith(prefix):
            continue
        if not isinstance(node, dict) or node.get("type") != "file":
            continue
        rel = path[len(prefix):]
        if any(rel.startswith(d) for d in IGNORED_DIRS):
            continue
        out[rel] = node.get("content", "")
    return out


def _changes(repo: GitRepo, tree: dict[str, str]) -> tuple[list[str], list[str], list[str]]:
    """(modified, untracked, deleted) relative to HEAD commit + staging."""
    tracked = repo.tracked_files()
    modified, untracked, deleted = [], [], []
    for rel, content in tree.items():
        if rel in repo.staged:
            continue
        if rel not in tracked:
            if not _ignored(tree, rel):
                untracked.append(rel)
        elif tracked[rel] != content:
            modified.append(rel)
    for rel in tracked:
        if rel not in tree and rel not in repo.staged:
            deleted.append(rel)
    return sorted(modified), sorted(untracked), sorted(deleted)


def _fmt_date(ts: float) -> str:
    # The day has no leading zero, and Windows' strftime has no "%-d" for that.
    when = time.gmtime(ts)
    return f"{time.strftime('%a %b', when)} {when.tm_mday} {time.strftime('%H:%M:%S %Y', when)} +0000"


def run_git(state, parts: list[str], line: str) -> str:
    if not hasattr(state, "git") or state.git is None:
        state.git = GitSimState()
    git: GitSimState = state.git
    state.last_exit_code = 0
    args = parts[1:]
    if not args or args[0] in ("--help", "help"):
        return _help()

    sub = args[0]
    rest = args[1:]

    if sub == "--version":
        return "git version 2.43.5"
    if sub == "init":
        return _git_init(git, state, rest)
    if sub == "clone":
        return _git_clone(git, state, rest)
    if sub == "config":
        return _git_config(git, state, rest)

    repo = git.repo_for(state.cwd)
    if repo is None:
        state.last_exit_code = 128
        return "fatal: not a git repository (or any of the parent directories): .git"

    dispatch = {
        "status": _git_status,
        "add": _git_add,
        "commit": _git_commit,
        "log": _git_log,
        "branch": _git_branch,
        "checkout": _git_checkout,
        "switch": _git_switch,
        "merge": _git_merge,
        "diff": _git_diff,
        "remote": _git_remote,
        "push": _git_push,
        "pull": _git_pull,
        "fetch": _git_fetch,
        "stash": _git_stash,
        "reset": _git_reset,
        "revert": _git_revert,
        "tag": _git_tag,
        "rebase": _git_rebase,
        "cherry-pick": _git_cherry_pick,
        "show": _git_show,
        "rm": _git_rm,
        "mv": _git_mv,
        "restore": _git_restore,
        "reflog": _git_reflog,
        "check-ignore": _git_check_ignore,
    }
    fn = dispatch.get(sub)
    if fn is None:
        state.last_exit_code = 1
        return f"git: '{sub}' is not a git command. See 'git --help'."
    gh.remember(repo)
    before = (repo.head, _tip_hash(repo))
    out = fn(repo, state, rest)
    after = (repo.head, _tip_hash(repo))
    gh.remember(repo)
    if after != before and after[1]:
        commit = repo.objects[after[1]]
        if before[0] != after[0]:
            label = f"checkout: moving from {before[0]} to {after[0]}"
        elif sub == "reset":
            label = f"reset: moving to {' '.join(a for a in rest if not a.startswith('-')) or 'HEAD'}"
        else:
            label = f"{sub}: {commit['message']}"
        repo.reflog.append([after[1], label])
    return out


def _tip_hash(repo: GitRepo) -> str:
    commits = repo.commits()
    return commits[-1]["hash"] if commits else ""


def _fail(state, message: str, code: int = 1) -> str:
    state.last_exit_code = code
    return message


def _write_tree(repo: GitRepo, state, old: dict, new: dict) -> None:
    """Make the working tree follow a move from one snapshot to another; untracked files are left alone."""
    prefix = repo.root.rstrip("/") + "/"
    for rel in old:
        if rel not in new:
            state.vfs.pop(prefix + rel, None)
    for rel, content in new.items():
        if old.get(rel) != content or state.read_file(prefix + rel) is None:
            state.write_file(prefix + rel, content)


def _ignored(tree: dict, rel: str):
    return gh.ignore_rule(tree.get(".gitignore", ""), rel)


def _git_check_ignore(repo: GitRepo, state, rest: list[str]) -> str:
    tree = _worktree(state, repo.root)
    out = []
    for path in [a for a in rest if not a.startswith("-")]:
        rel = _rel_to_root(state, repo, path)
        rule = _ignored(tree, rel)
        if rule and rel not in repo.tracked_files():
            out.append(f".gitignore:{rule[0]}:{rule[1]}\t{path}" if "-v" in rest else path)
    if not out:
        state.last_exit_code = 1
    return "\n".join(out)


def _git_reflog(repo: GitRepo, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-") and a not in ("show",)]
    ref = pos[0] if pos else "HEAD"
    if ref.startswith("origin/"):
        entries = repo.tracking_log.get(ref[7:], [])
    else:
        entries = repo.reflog
    return "\n".join(f"{digest[:7]} {ref}@{{{i}}}: {label}" for i, (digest, label) in enumerate(reversed(entries)))


def _help() -> str:
    return (
        "usage: git <command> [<args>]\n\n"
        "Common commands:\n"
        "   clone      Clone a repository into a new directory\n"
        "   init       Create an empty Git repository\n"
        "   add        Add file contents to the index\n"
        "   status     Show the working tree status\n"
        "   commit     Record changes to the repository\n"
        "   log        Show commit logs\n"
        "   branch     List, create, or delete branches\n"
        "   checkout   Switch branches or restore files\n"
        "   merge      Join two or more development histories\n"
        "   diff       Show changes between commits and working tree\n"
        "   push       Update remote refs\n"
        "   pull       Fetch and integrate with another repository\n"
        "   stash      Stash changes in a dirty working directory\n"
        "   reset      Reset current HEAD to the specified state\n"
        "   tag        Create, list, delete tag objects"
    )


def _git_init(git: GitSimState, state, rest: list[str]) -> str:
    branch, quiet, targets, i = "main", False, [], 0
    while i < len(rest):
        arg = rest[i]
        if arg in ("-b", "--initial-branch") and i + 1 < len(rest):
            branch, i = rest[i + 1], i + 2
            continue
        if arg.startswith("--initial-branch="):
            branch = arg.partition("=")[2]
        elif arg in ("-q", "--quiet"):
            quiet = True
        elif arg.startswith("-"):
            return _fail(state, f"error: unknown option `{arg.lstrip('-')}'\nusage: git init [-q | --quiet] [-b <branch-name>] [<directory>]", 129)
        else:
            targets.append(arg)
        i += 1
    root = state.resolve_path(targets[0]) if targets else state.cwd
    state._mkdir(root)
    existed = root in git.repos
    repo = git.init_repo(root)
    if not existed:
        repo.head, repo.branches = branch, {branch: []}
    if quiet:
        return ""
    return f"{'Reinitialized existing' if existed else 'Initialized empty'} Git repository in {root}/.git/"


def _git_clone(git: GitSimState, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-")]
    if not pos:
        state.last_exit_code = 129
        return "fatal: You must specify a repository to clone."
    url = pos[0]
    name = pos[1] if len(pos) > 1 else url.rstrip("/").split("/")[-1].removesuffix(".git")
    root = state.resolve_path(name)
    if _worktree(state, root):
        state.last_exit_code = 128
        return f"fatal: destination path '{name}' already exists and is not an empty directory."
    repo = git.init_repo(root)
    repo.remotes["origin"] = url
    readme = f"# {name}\n\nCloned from {url} in the FixitLab simulation.\n"
    files = {"README.md": readme, ".gitlab-ci.yml": "stages:\n  - build\n  - test\n  - deploy\n"}
    commit = repo.make_commit("Initial commit", files, author=("FixitLab Bot", "bot@fixitlab.local"))
    commit["ts"] = time.time() - 86400
    repo.branches["main"] = [commit]
    repo.pushed_counts["main"] = 1
    state._mkdir(root)
    for rel, content in files.items():
        state.write_file(f"{root}/{rel}", content)
    return (
        f"Cloning into '{name}'...\n"
        "remote: Enumerating objects: 12, done.\n"
        "remote: Total 12 (delta 2), reused 12 (delta 2)\n"
        "Receiving objects: 100% (12/12), done.\n"
        "Resolving deltas: 100% (2/2), done."
    )


def _git_config(git: GitSimState, state, rest: list[str]) -> str:
    flags = [a for a in rest if a.startswith("-")]
    pos = [a for a in rest if not a.startswith("-")]
    repo = git.repo_for(state.cwd)
    store = repo.config if repo else git.init_repo("/root").config
    if "--list" in flags or "-l" in flags:
        return "\n".join(f"{k}={v}" for k, v in sorted(store.items())) or ""
    if len(pos) >= 2:
        store[pos[0]] = " ".join(pos[1:]).strip('"')
        return ""
    if len(pos) == 1:
        val = store.get(pos[0])
        if val is None:
            state.last_exit_code = 1
            return ""
        return val
    return ""


def _git_status(repo: GitRepo, state, rest: list[str]) -> str:
    tree = _worktree(state, repo.root)
    modified, untracked, deleted = _changes(repo, tree)
    modified = [r for r in modified if r not in repo.conflict_files]
    short = "-s" in rest or "--short" in rest

    if short:
        lines = []
        for rel in sorted(repo.staged):
            lines.append(f"A  {rel}" if rel not in repo.tracked_files() else f"M  {rel}")
        lines += [f" M {r}" for r in modified]
        lines += [f" D {r}" for r in deleted]
        lines += [f"?? {r}" for r in untracked]
        return "\n".join(lines)

    out = [f"On branch {repo.head}"]
    unpushed = len(repo.commits()) - repo.pushed_counts.get(repo.head, 0)
    behind = 0
    if repo.upstream is not None:
        theirs = {c["hash"] for c in repo.tracking.get(repo.head, [])}
        mine = {c["hash"] for c in repo.commits()}
        unpushed, behind = len(mine - theirs), len(theirs - mine)
    if repo.upstream is not None and behind:
        if unpushed:
            out.append(f"Your branch and 'origin/{repo.head}' have diverged,\nand have {unpushed} and {behind} different commits each, respectively.")
            out.append('  (use "git pull" if you want to integrate the remote branch with yours)')
        else:
            out.append(f"Your branch is behind 'origin/{repo.head}' by {behind} commit{'s' if behind != 1 else ''}, and can be fast-forwarded.")
            out.append('  (use "git pull" to update your local branch)')
    elif "origin" in repo.remotes:
        if unpushed > 0:
            out.append(f"Your branch is ahead of 'origin/{repo.head}' by {unpushed} commit{'s' if unpushed != 1 else ''}.")
            out.append('  (use "git push" to publish your local commits)')
        else:
            out.append(f"Your branch is up to date with 'origin/{repo.head}'.")
    out.append("")
    if repo.merge_conflict:
        out.append("You have unmerged paths.")
        out.append('  (fix conflicts and run "git commit")')
        out.append("")
        out.append("Unmerged paths:")
        for f in repo.conflict_files:
            out.append(f"\tboth modified:   {f}")
        out.append("")
    if repo.staged:
        out.append("Changes to be committed:")
        out.append('  (use "git restore --staged <file>..." to unstage)')
        tracked = repo.tracked_files()
        for rel in sorted(repo.staged):
            if repo.staged[rel] is None:
                out.append(f"\tdeleted:    {rel}")
            elif rel in tracked:
                out.append(f"\tmodified:   {rel}")
            else:
                out.append(f"\tnew file:   {rel}")
        out.append("")
    if modified or deleted:
        out.append("Changes not staged for commit:")
        out.append('  (use "git add <file>..." to update what will be committed)')
        for rel in modified:
            out.append(f"\tmodified:   {rel}")
        for rel in deleted:
            out.append(f"\tdeleted:    {rel}")
        out.append("")
    if untracked:
        out.append("Untracked files:")
        out.append('  (use "git add <file>..." to include in what will be committed)')
        for rel in untracked:
            out.append(f"\t{rel}")
        out.append("")
    if not repo.staged and not modified and not untracked and not deleted and not repo.merge_conflict:
        out.append("nothing to commit, working tree clean")
    return "\n".join(out).rstrip()


def _rel_to_root(state, repo: GitRepo, path: str) -> str:
    ap = state.resolve_path(path)
    prefix = repo.root.rstrip("/") + "/"
    return ap[len(prefix):] if ap.startswith(prefix) else ap.lstrip("/")


def _git_add(repo: GitRepo, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-")]
    if not pos and not {"-A", "--all", "-u"} & set(rest):
        return "Nothing specified, nothing added.\nhint: Maybe you wanted to say 'git add .'?"
    all_flag = "-A" in rest or "--all" in rest or "." in pos
    tree = _worktree(state, repo.root)
    modified, untracked, deleted = _changes(repo, tree)
    if all_flag:
        for rel in modified + untracked:
            repo.staged[rel] = tree[rel]
        for rel in deleted:
            repo.staged[rel] = None
        if repo.merge_conflict:
            repo.merge_conflict = False
            repo.conflict_files = []
        return ""
    if "-u" in rest and not pos:
        for rel in modified:
            repo.staged[rel] = tree[rel]
        for rel in deleted:
            repo.staged[rel] = None
        return ""
    missing = []
    for p in pos:
        rel = _rel_to_root(state, repo, p)
        if rel in tree and rel not in repo.tracked_files() and _ignored(tree, rel) and "-f" not in rest and "--force" not in rest:
            return _fail(state, f"The following paths are ignored by one of your .gitignore files:\n{rel}\nhint: Use -f if you really want to add them.")
        if rel in tree:
            repo.staged[rel] = tree[rel]
            if rel in repo.conflict_files:
                repo.conflict_files.remove(rel)
                if not repo.conflict_files:
                    repo.merge_conflict = False
        elif rel in repo.tracked_files():
            repo.staged[rel] = None  # deleted
        else:
            missing.append(p)
    if missing:
        state.last_exit_code = 128
        return f"fatal: pathspec '{missing[0]}' did not match any files"
    return ""


def _git_commit(repo: GitRepo, state, rest: list[str]) -> str:
    msg = ""
    for i, a in enumerate(rest):
        if a in ("-m", "--message", "-am") and i + 1 < len(rest):
            msg = rest[i + 1].strip('"').strip("'")
        elif a.startswith("-m"):
            msg = a[2:].strip('"').strip("'")
    if "-am" in rest or "-a" in rest or "--all" in rest:
        tree = _worktree(state, repo.root)
        modified, _, deleted = _changes(repo, tree)
        for rel in modified:
            repo.staged[rel] = tree[rel]
        for rel in deleted:
            repo.staged[rel] = None
    amend = "--amend" in rest
    given = bool(msg)
    if repo.pending:
        if repo.conflict_files:
            return _fail(state, "error: Committing is not possible because you have unmerged files.\nhint: Fix them up in the work tree, "
                                "and then use 'git add <file>' as appropriate to mark resolution.\nfatal: Exiting because of an unresolved conflict.", 128)
        if repo.pending["kind"] == "rebase":
            return _fail(state, "error: a rebase is in progress: run 'git rebase --continue' after adding the resolved files.", 128)
        msg = msg or repo.pending["message"]
    if amend and not repo.commits():
        return _fail(state, "fatal: You have nothing to amend.", 128)
    if amend and not msg:
        msg = repo.commits()[-1]["message"]
    if not repo.staged and not repo.merge_conflict and not repo.pending and not amend:
        return _fail(state, 'nothing to commit, working tree clean\n(use "git add" to stage changes first)')
    if not given and "--no-edit" not in rest and not any(a in ("-m", "--message", "-am") for a in rest):
        # No message on the command line: the shell opens the editor on COMMIT_EDITMSG.
        keep = [a for a in rest if a == "--amend"]
        state.__dict__["git_editor"] = (repo, keep, msg)
        return ""
    if not msg:
        return _fail(state, "Aborting commit due to empty commit message.")
    files = repo.tracked_files()
    added = sum(1 for rel, c in repo.staged.items() if rel not in files and c is not None)
    changed = len(repo.staged)
    for rel, content in repo.staged.items():
        if content is None:
            files.pop(rel, None)
        else:
            files[rel] = content
    old = repo.commits()[-1] if repo.commits() else None
    commit = repo.make_commit(msg, files)
    branch = repo.branches.setdefault(repo.head, [])
    if amend:
        commit["parents"] = list(old.get("parents") or [])
        branch.pop()
    elif repo.pending.get("kind") == "merge":
        other = repo.pending["theirs"]
        have = {c["hash"] for c in branch}
        branch.extend(c for c in gh.history(repo, other) if c["hash"] not in have)
        commit["parents"] = [old["hash"], other]
    branch.append(commit)
    repo.staged = {}
    repo.merge_conflict = False
    repo.conflict_files = []
    repo.pending = {}
    add_note = f", {added} insertion{'s' if added != 1 else ''}(+)" if added else ""
    return (
        f"[{repo.head} {commit['hash'][:7]}] {msg}\n"
        f" {changed} file{'s' if changed != 1 else ''} changed{add_note}"
    )


def _git_log(repo: GitRepo, state, rest: list[str]) -> str:
    paths = rest[rest.index("--") + 1:] if "--" in rest else []
    head = rest[:rest.index("--")] if "--" in rest else rest
    revs = [a for i, a in enumerate(head) if not a.startswith("-") and not (i and head[i - 1] in ("-n", "--max-count"))]
    commits = repo.commits()
    if revs:
        base, sep, tip = revs[0].partition("..")
        target = gh.resolve(repo, (tip or "HEAD") if sep else base)
        if target is None:
            return _fail(state, f"fatal: ambiguous argument '{revs[0]}': unknown revision or path not in the working tree.", 128)
        commits = gh.history(repo, target["hash"])
        if sep:
            low = gh.resolve(repo, base)
            seen = {c["hash"] for c in gh.history(repo, low["hash"])} if low else set()
            commits = [c for c in commits if c["hash"] not in seen]
    if "--all" in head:
        seen = {c["hash"] for c in commits}
        for branch in repo.branches.values():
            commits = commits + [c for c in branch if c["hash"] not in seen]
            seen.update(c["hash"] for c in branch)
    if paths:
        rels = [_rel_to_root(state, repo, p) for p in paths]
        commits = [c for c in commits if any(c["files"].get(r) != gh.parent_snapshot(repo, c).get(r) for r in rels)]
    commits = list(reversed(commits))
    if not commits:
        if revs or paths:
            return ""
        state.last_exit_code = 128
        return f"fatal: your current branch '{repo.head}' does not have any commits yet"
    limit = None
    for i, a in enumerate(rest):
        if a in ("-n", "--max-count") and i + 1 < len(rest) and rest[i + 1].isdigit():
            limit = int(rest[i + 1])
        elif a.startswith("-") and a[1:].isdigit():
            limit = int(a[1:])
    if limit:
        commits = commits[:limit]
    oneline = "--oneline" in rest
    graph = "--graph" in rest
    if oneline:
        rows = [f"{c['hash'][:7]} {c['message'].partition(chr(10))[0]}" for c in commits]  # the subject line only
        if graph:
            rows = [f"* {r}" for r in rows]
        return "\n".join(rows)
    out = []
    for c in commits:
        prefix = "* " if graph else ""
        out.append(f"{prefix}commit {c['hash']}")
        out.append(f"Author: {c['author']} <{c['email']}>")
        out.append(f"Date:   {_fmt_date(c['ts'])}")
        out.append("")
        out.extend(f"    {line}" for line in c["message"].split("\n"))
        out.append("")
    return "\n".join(out).rstrip()


def _git_branch(repo: GitRepo, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-")]
    if "-d" in rest or "-D" in rest:
        if not pos:
            state.last_exit_code = 1
            return "fatal: branch name required"
        name = pos[0]
        if name == repo.head:
            state.last_exit_code = 1
            return f"error: Cannot delete branch '{name}' checked out at '{repo.root}'"
        if name not in repo.branches:
            state.last_exit_code = 1
            return f"error: branch '{name}' not found."
        merged = {c["hash"] for c in repo.commits()}
        if "-D" not in rest and any(c["hash"] not in merged for c in repo.branches[name]):
            return _fail(state, f"error: the branch '{name}' is not fully merged.\nIf you are sure you want to delete it, run 'git branch -D {name}'.")
        tip = repo.branches.pop(name)
        h = tip[-1]["hash"][:7] if tip else "0000000"
        return f"Deleted branch {name} (was {h})."
    if pos:
        name = pos[0]
        if name in repo.branches:
            state.last_exit_code = 128
            return f"fatal: a branch named '{name}' already exists"
        start = list(repo.commits())
        if len(pos) > 1:
            target = gh.resolve(repo, pos[1])
            if target is None:
                return _fail(state, f"fatal: not a valid object name: '{pos[1]}'", 128)
            start = gh.history(repo, target["hash"])
        repo.branches[name] = start
        return ""
    rows = []
    for b in sorted(repo.branches):
        rows.append(f"* {b}" if b == repo.head else f"  {b}")
    if "-a" in rest and "origin" in repo.remotes:
        for b in sorted(repo.pushed_counts):
            rows.append(f"  remotes/origin/{b}")
    return "\n".join(rows)


def _checkout_branch(repo: GitRepo, state, name: str, create: bool, start: str = "") -> str:
    if create and name in repo.branches:
        return _fail(state, f"fatal: a branch named '{name}' already exists", 128)
    if not create and name not in repo.branches and repo.tracking.get(name):
        repo.branches[name] = list(repo.tracking[name])
        create_note = f"branch '{name}' set up to track 'origin/{name}'.\n"
    else:
        create_note = ""
    if create:
        commits = list(repo.commits())
        if start:
            target = gh.resolve(repo, start)
            if target is None:
                return _fail(state, f"fatal: invalid reference: {start}", 128)
            commits = gh.history(repo, target["hash"])
    elif name not in repo.branches:
        return _fail(state, f"error: pathspec '{name}' did not match any file(s) known to git")
    else:
        commits = repo.branches[name]
    old = repo.tracked_files()
    new = dict(commits[-1]["files"]) if commits else {}
    tree = _worktree(state, repo.root)
    dirty = [r for r in old if tree.get(r) != old.get(r) and old.get(r) != new.get(r)]
    if dirty:
        return _fail(state, "error: Your local changes to the following files would be overwritten by checkout:\n\t" + "\n\t".join(sorted(dirty))
                     + "\nPlease commit your changes or stash them before you switch branches.\nAborting")
    if create:
        repo.branches[name] = commits
    repo.head = name
    _write_tree(repo, state, old, new)
    return f"{create_note}Switched to {'a new ' if create else ''}branch '{name}'"


def _git_checkout(repo: GitRepo, state, rest: list[str]) -> str:
    create = "-b" in rest or "-B" in rest
    pos = [a for a in rest if not a.startswith("-")]
    if not pos:
        state.last_exit_code = 1
        return "fatal: branch name required"
    name = pos[0]
    if "--" in rest or (not create and name not in repo.branches and name not in repo.tracking):
        # `git checkout [rev] -- <file>` / checkout a path: restore it
        source = gh.resolve(repo, rest[0]) if "--" in rest and rest[0] != "--" else None
        tracked = gh.snapshot(repo, source) if source else repo.tracked_files()
        rel = _rel_to_root(state, repo, pos[-1])
        if rel in tracked:
            state.write_file(repo.root.rstrip("/") + "/" + rel, tracked[rel])
            if source:
                repo.staged[rel] = tracked[rel]
            return ""
    return _checkout_branch(repo, state, name, create, pos[1] if len(pos) > 1 else "")


def _git_switch(repo: GitRepo, state, rest: list[str]) -> str:
    create = "-c" in rest or "-C" in rest
    pos = [a for a in rest if not a.startswith("-")]
    if not pos:
        state.last_exit_code = 1
        return "fatal: missing branch or commit argument"
    return _checkout_branch(repo, state, pos[0], create, pos[1] if len(pos) > 1 else "")


def _apply_merge(repo: GitRepo, state, base: dict, theirs: dict, label: str) -> tuple[dict, list[str]]:
    """Merge `theirs` into HEAD's snapshot and put the result in the working tree."""
    ours = repo.tracked_files()
    merged, conflicts = gh.merge_trees(base, ours, theirs, label)
    _write_tree(repo, state, ours, merged)
    return merged, conflicts


def _stop_on_conflict(repo: GitRepo, state, kind: str, message: str, merged: dict, conflicts: list[str], **extra) -> str:
    ours = repo.tracked_files()
    repo.pending = {"kind": kind, "message": message, "ours": ours, **extra}
    repo.merge_conflict = True
    repo.conflict_files = list(conflicts)
    repo.staged = {r: merged.get(r) for r in set(ours) | set(merged) if ours.get(r) != merged.get(r) and r not in conflicts}
    state.last_exit_code = 1
    return "\n".join(f"Auto-merging {r}\nCONFLICT (content): Merge conflict in {r}" for r in conflicts)


def _abort(repo: GitRepo, state) -> str:
    if not repo.pending and not repo.merge_conflict:
        return _fail(state, "fatal: There is no merge to abort (MERGE_HEAD missing).", 128)
    if repo.pending:
        tree = _worktree(state, repo.root)
        if repo.pending["kind"] == "rebase":
            repo.branches[repo.head] = list(repo.pending["branch"])
        _write_tree(repo, state, {r: tree[r] for r in tree if r in repo.tracked_files() or r in repo.conflict_files}, repo.tracked_files())
    repo.pending, repo.staged, repo.conflict_files, repo.merge_conflict = {}, {}, [], False
    return ""


def _merge_commit(repo: GitRepo, state, tip: dict, label: str, ff_only: bool = False, no_ff: bool = False) -> str:
    ours = repo.commits()
    theirs = gh.history(repo, tip["hash"])
    ours_hashes = {c["hash"] for c in ours}
    new_commits = [c for c in theirs if c["hash"] not in ours_hashes]
    if not new_commits:
        return "Already up to date."
    theirs_hashes = {c["hash"] for c in theirs}
    old = repo.tracked_files()
    if all(c["hash"] in theirs_hashes for c in ours) and not no_ff:
        repo.branches[repo.head] = list(theirs)
        _write_tree(repo, state, old, repo.tracked_files())
        return (
            f"Updating {ours[-1]['hash'][:7] if ours else '0000000'}..{tip['hash'][:7]}\n"
            "Fast-forward\n"
            f" {len(new_commits)} commit{'s' if len(new_commits) != 1 else ''} applied"
        )
    if ff_only:
        return _fail(state, "fatal: Not possible to fast-forward, aborting.", 128)
    common = [c for c in ours if c["hash"] in theirs_hashes]
    message = f"Merge branch '{label}' into {repo.head}"
    merged, conflicts = _apply_merge(repo, state, gh.snapshot(repo, common[-1] if common else None), dict(tip["files"]), label)
    if conflicts:
        return _stop_on_conflict(repo, state, "merge", message, merged, conflicts, theirs=tip["hash"]) + \
            "\nAutomatic merge failed; fix conflicts and then commit the result."
    commit = repo.make_commit(message, merged)
    commit["parents"] = [ours[-1]["hash"], tip["hash"]]
    repo.branches[repo.head] = ours + new_commits + [commit]
    return (
        f"Merge made by the 'ort' strategy.\n"
        f" {len(new_commits)} commit{'s' if len(new_commits) != 1 else ''} merged from {label}"
    )


def _git_merge(repo: GitRepo, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-")]
    if "--abort" in rest:
        return _abort(repo, state)
    if "--continue" in rest:
        return _git_commit(repo, state, ["--no-edit"])
    if repo.pending:
        return _fail(state, "error: Merging is not possible because you have unmerged files.", 128)
    if not pos:
        state.last_exit_code = 1
        return "fatal: No commit specified and merge.defaultToUpstream not set."
    tip = gh.resolve(repo, pos[-1])
    if tip is None:
        state.last_exit_code = 1
        return f"merge: {pos[-1]} - not something we can merge"
    return _merge_commit(repo, state, tip, pos[-1], "--ff-only" in rest, "--no-ff" in rest)


def _patch(items) -> list[str]:
    out = []
    for rel, old, new in items:
        if old == new:
            continue
        out.append(f"diff --git a/{rel} b/{rel}")
        out.append(f"--- a/{rel}" if old is not None else "--- /dev/null")
        out.append(f"+++ b/{rel}" if new is not None else "+++ /dev/null")
        for ln in (old or "").splitlines():
            if ln not in (new or "").splitlines():
                out.append(f"-{ln}")
        for ln in (new or "").splitlines():
            if ln not in (old or "").splitlines():
                out.append(f"+{ln}")
    return out


def _git_diff(repo: GitRepo, state, rest: list[str]) -> str:
    tree = _worktree(state, repo.root)
    tracked = repo.tracked_files()
    staged_mode = "--staged" in rest or "--cached" in rest
    args = [a for a in rest if not a.startswith("-")]
    if ".." in (args[0] if args else ""):
        args = args[0].split("..", 1) + args[1:]
    revs = []
    while args and gh.resolve(repo, args[0]) is not None:
        revs.append(gh.resolve(repo, args.pop(0)))
    paths = [_rel_to_root(state, repo, p) for p in args]
    if len(revs) >= 2:
        old, new = dict(revs[0]["files"]), dict(revs[1]["files"])
    elif revs:
        old, new = dict(revs[0]["files"]), {r: c for r, c in tree.items() if r in tracked or r in revs[0]["files"]}
    elif staged_mode:
        old, new = tracked, {**tracked, **repo.staged}
    else:
        index = {**tracked, **repo.staged}
        old = index
        new = {r: tree.get(r) for r in index}
    names = sorted(set(old) | set(new))
    if paths:
        names = [r for r in names if r in paths]
    return "\n".join(_patch((r, old.get(r), new.get(r)) for r in names))


def _git_remote(repo: GitRepo, state, rest: list[str]) -> str:
    if rest and rest[0] == "add" and len(rest) >= 3:
        repo.remotes[rest[1]] = rest[2]
        return ""
    if rest and rest[0] == "remove" and len(rest) >= 2:
        repo.remotes.pop(rest[1], None)
        return ""
    if "-v" in rest:
        rows = []
        for name, url in sorted(repo.remotes.items()):
            rows.append(f"{name}\t{url} (fetch)")
            rows.append(f"{name}\t{url} (push)")
        return "\n".join(rows)
    return "\n".join(sorted(repo.remotes))


def _git_push(repo: GitRepo, state, rest: list[str]) -> str:
    if "origin" not in repo.remotes:
        state.last_exit_code = 128
        return "fatal: No configured push destination."
    pos = [a for a in rest if not a.startswith("-")]
    branch = pos[1] if len(pos) > 1 else repo.head
    if branch not in repo.branches:
        state.last_exit_code = 1
        return f"error: src refspec {branch} does not match any"
    if repo.upstream is not None:
        return _push_upstream(repo, state, rest, branch)
    total = len(repo.branches[branch])
    pushed = repo.pushed_counts.get(branch, 0)
    new = total - pushed
    repo.pushed_counts[branch] = total
    url = repo.remotes["origin"]
    if new <= 0:
        return "Everything up-to-date"
    tip = repo.branches[branch][-1]["hash"][:7]
    upstream = f"\nbranch '{branch}' set up to track 'origin/{branch}'." if "-u" in rest or "--set-upstream" in rest else ""
    return (
        f"Enumerating objects: {new * 3}, done.\n"
        f"Counting objects: 100% ({new * 3}/{new * 3}), done.\n"
        f"Writing objects: 100% ({new * 3}/{new * 3}), 1.{new}2 KiB | 1.2 MiB/s, done.\n"
        f"To {url}\n"
        f"   {_short_hash(branch)}..{tip}  {branch} -> {branch}{upstream}"
    )


def _push_upstream(repo: GitRepo, state, rest: list[str], branch: str) -> str:
    """Push to a modelled server, which refuses to lose commits unless told to."""
    url = repo.remotes["origin"]
    local = repo.branches[branch]
    remote = repo.upstream.get(branch, [])
    tracked = repo.tracking.get(branch, [])
    if [c["hash"] for c in remote[-1:]] == [c["hash"] for c in local[-1:]]:
        return "Everything up-to-date"
    fast_forward = not remote or remote[-1]["hash"] in {c["hash"] for c in local}
    lease = any(a.startswith("--force-with-lease") for a in rest)
    force = "--force" in rest or "-f" in rest
    if not fast_forward and not force:
        stale = lease and [c["hash"] for c in tracked[-1:]] != [c["hash"] for c in remote[-1:]]
        if not lease or stale:
            reason = "stale info" if stale else "fetch first" if remote[-1]["hash"] not in {c["hash"] for c in tracked} else "non-fast-forward"
            return _fail(state, f"To {url}\n ! [rejected]        {branch} -> {branch} ({reason})\nerror: failed to push some refs to '{url}'\n"
                         "hint: Updates were rejected because the remote contains work that you do not\nhint: have locally. "
                         "Integrate the remote changes (e.g. 'git pull ...') before pushing again.")
    old = remote[-1]["hash"][:7] if remote else "0000000"
    repo.upstream[branch] = list(local)
    repo.tracking[branch] = list(local)
    repo.tracking_log.setdefault(branch, []).append([local[-1]["hash"], "update by push"])
    forced = "" if fast_forward else " (forced update)"
    return f"To {url}\n {'  ' if fast_forward else '+ '}{old}..{local[-1]['hash'][:7]}  {branch} -> {branch}{forced}"


def _git_pull(repo: GitRepo, state, rest: list[str]) -> str:
    if "origin" not in repo.remotes:
        state.last_exit_code = 1
        return "fatal: no remote repository specified."
    if repo.upstream is None:
        return "Already up to date."
    fetched = _git_fetch(repo, state, [])
    tip = gh.resolve(repo, f"origin/{repo.head}")
    if tip is None:
        return "Already up to date."
    theirs = {c["hash"] for c in gh.history(repo, tip["hash"])}
    mine = [c["hash"] for c in repo.commits()]
    diverged = any(h not in theirs for h in mine) and tip["hash"] not in mine
    if "--rebase" in rest or "-r" in rest or repo.config.get("pull.rebase") == "true":
        done = _git_rebase(repo, state, [f"origin/{repo.head}"])
    elif diverged and "--no-rebase" not in rest and "--ff-only" not in rest and repo.config.get("pull.rebase") != "false":
        return _fail(state, f"{fetched}\nhint: You have divergent branches and need to specify how to reconcile them.\nhint:   git config pull.rebase false  # merge\n"
                     "hint:   git config pull.rebase true   # rebase\nfatal: Need to specify how to reconcile divergent branches.".strip(), 128)
    else:
        done = _merge_commit(repo, state, tip, f"origin/{repo.head}", "--ff-only" in rest)
    return f"{fetched}\n{done}".strip()


def _git_fetch(repo: GitRepo, state, rest: list[str]) -> str:
    out = []
    for branch, commits in (repo.upstream or {}).items():
        before = repo.tracking.get(branch, [])
        if commits and [c["hash"] for c in before[-1:]] != [commits[-1]["hash"]]:
            forced = bool(before) and before[-1]["hash"] not in {c["hash"] for c in commits}
            old = before[-1]["hash"][:7] if before else "0000000"
            mark, note = ("+ ", "  (forced update)") if forced else ("  ", "")
            out.append(f" {mark}{old}{'...' if forced else '..'}{commits[-1]['hash'][:7]}  {branch} -> origin/{branch}{note}")
            repo.tracking[branch] = list(commits)
            repo.tracking_log.setdefault(branch, []).append([commits[-1]["hash"], "fetch: forced-update" if forced else "fetch: fast-forward"])
    return "\n".join([f"From {repo.remotes.get('origin', 'origin')}", *out]) if out else ""


def _git_stash(repo: GitRepo, state, rest: list[str]) -> str:
    tree = _worktree(state, repo.root)
    modified, untracked, deleted = _changes(repo, tree)
    sub = rest[0] if rest else "push"
    if sub == "list":
        return "\n".join(
            f"stash@{{{i}}}: WIP on {s['branch']}: {s['message']}"
            for i, s in enumerate(reversed(repo.stash))
        )
    if sub == "pop" or sub == "apply":
        if not repo.stash:
            state.last_exit_code = 1
            return "No stash entries found."
        entry = repo.stash[-1] if sub == "apply" else repo.stash.pop()
        prefix = repo.root.rstrip("/") + "/"
        for rel, content in entry["files"].items():
            state.write_file(prefix + rel, content)
        return f"On branch {repo.head}\nChanges restored from stash."
    # push / default
    if not modified and not deleted:
        return "No local changes to save"
    files = {rel: tree[rel] for rel in modified}
    repo.stash.append({"branch": repo.head, "message": "local changes", "files": files})
    repo.staged = {}
    tracked = repo.tracked_files()
    prefix = repo.root.rstrip("/") + "/"
    for rel in modified:
        state.write_file(prefix + rel, tracked.get(rel, ""))
    return f"Saved working directory and index state WIP on {repo.head}"


def _git_reset(repo: GitRepo, state, rest: list[str]) -> str:
    hard, soft = "--hard" in rest, "--soft" in rest
    pos = [a for a in rest if not a.startswith("-")]
    target = pos[0] if pos else "HEAD"
    commit = gh.resolve(repo, target)
    if commit is None:
        if pos and re.search(r"[~^@]", target):
            return _fail(state, f"fatal: ambiguous argument '{target}': unknown revision", 128)
        # unstage single files
        rels = [_rel_to_root(state, repo, p) for p in pos]
        for rel in rels:
            if rel not in repo.staged and rel not in repo.tracked_files() and state.read_file(repo.root.rstrip("/") + "/" + rel) is None:
                return _fail(state, f"fatal: ambiguous argument '{rel}': unknown revision or path not in the working tree.", 128)
            repo.staged.pop(rel, None)
        return "Unstaged changes after reset:\n" + "\n".join(f"M\t{rel}" for rel in rels)
    old = repo.tracked_files()
    index = {**old, **repo.staged}
    repo.branches[repo.head] = gh.history(repo, commit["hash"])
    repo.pushed_counts[repo.head] = min(repo.pushed_counts.get(repo.head, 0), len(repo.branches[repo.head]))
    new = repo.tracked_files()
    repo.staged = {r: index.get(r) for r in set(index) | set(new) if index.get(r) != new.get(r)} if soft else {}
    if hard:
        repo.pending, repo.conflict_files, repo.merge_conflict = {}, [], False
        tree = _worktree(state, repo.root)
        _write_tree(repo, state, {r: tree.get(r) for r in set(index) | set(old)}, new)
        return f"HEAD is now at {commit['hash'][:7]} {commit['message']}"
    return ""


def _replay(repo: GitRepo, state, kind: str, source: dict, message: str, base: dict, theirs: dict, label: str, **extra) -> str:
    """Apply the change from `base` to `theirs` as one new commit on HEAD (revert, cherry-pick, one rebase step)."""
    if any(_worktree(state, repo.root).get(r) != c for r, c in repo.tracked_files().items()) or repo.staged:
        return _fail(state, f"error: your local changes would be overwritten by {kind}.\nhint: commit your changes or stash them to proceed.\nfatal: {kind} failed", 128)
    merged, conflicts = _apply_merge(repo, state, base, theirs, label)
    if conflicts:
        return _stop_on_conflict(repo, state, kind, message, merged, conflicts, **extra) + \
            f"\nerror: could not {'revert' if kind == 'revert' else 'apply'} {source['hash'][:7]}... {source['message']}\n" \
            f"hint: After resolving the conflicts, mark them with 'git add', then run 'git {kind} --continue'."
    if merged == repo.tracked_files():
        return _fail(state, f"The previous {kind} is now empty, possibly due to conflict resolution.")
    commit = repo.make_commit(message, merged)
    repo.branches[repo.head].append(commit)
    return f"[{repo.head} {commit['hash'][:7]}] {message}"


def _replay_command(repo: GitRepo, state, rest: list[str], kind: str) -> str:
    if "--abort" in rest:
        return _abort(repo, state)
    if "--continue" in rest:
        return _git_commit(repo, state, ["--no-edit"])
    pos = [a for i, a in enumerate(rest) if not a.startswith("-") and not (i and rest[i - 1] == "-m")]
    if not pos:
        state.last_exit_code = 129
        return f"usage: git {kind} <commit>"
    if repo.pending:
        return _fail(state, f"error: {repo.pending['kind']} is already in progress", 128)
    target = gh.resolve(repo, pos[0])
    if target is None:
        return _fail(state, f"fatal: bad revision '{pos[0]}'", 128)
    if len(target.get("parents") or []) > 1 and "-m" not in rest:
        return _fail(state, f"error: commit {target['hash'][:7]} is a merge but no -m option was given.\nfatal: {kind} failed", 128)
    before, after = gh.parent_snapshot(repo, target), dict(target["files"])
    if kind == "revert":
        return _replay(repo, state, kind, target, f'Revert "{target["message"]}"', after, before, f"parent of {target['hash'][:7]}")
    message = target["message"] + (f"\n\n(cherry picked from commit {target['hash']})" if "-x" in rest else "")
    return _replay(repo, state, kind, target, message, before, after, target["hash"][:7])


def _git_revert(repo: GitRepo, state, rest: list[str]) -> str:
    return _replay_command(repo, state, rest, "revert")


def _git_tag(repo: GitRepo, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-")]
    if "-d" in rest and pos:
        if pos[0] in repo.tags:
            h = repo.tags.pop(pos[0])
            return f"Deleted tag '{pos[0]}' (was {h[:7]})"
        state.last_exit_code = 1
        return f"error: tag '{pos[0]}' not found."
    if pos:
        tip = gh.resolve(repo, pos[1] if len(pos) > 1 and "-m" not in rest else "HEAD")
        if tip is None:
            state.last_exit_code = 128
            return "fatal: Failed to resolve 'HEAD' as a valid ref."
        repo.tags[pos[0]] = tip["hash"]
        return ""
    return "\n".join(sorted(repo.tags))


def _rebase_steps(repo: GitRepo, state, todo: list[str], original: list[dict]) -> str:
    while todo:
        source = repo.objects[todo.pop(0)]
        out = _replay(repo, state, "rebase", source, source["message"], gh.parent_snapshot(repo, source), dict(source["files"]),
                      source["hash"][:7], todo=todo, branch=original)
        if state.last_exit_code:
            return out
    return f"Successfully rebased and updated refs/heads/{repo.head}."


def _git_rebase(repo: GitRepo, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-")]
    if "--abort" in rest:
        return _abort(repo, state) if repo.pending else _fail(state, "fatal: No rebase in progress?", 128)
    if "--continue" in rest:
        if repo.pending.get("kind") != "rebase":
            return _fail(state, "fatal: No rebase in progress?", 128)
        if repo.conflict_files:
            return _fail(state, "error: You must edit all merge conflicts and then mark them as resolved using git add")
        pending, files = repo.pending, repo.tracked_files()
        for rel, content in repo.staged.items():
            if content is None:
                files.pop(rel, None)
            else:
                files[rel] = content
        if files != repo.tracked_files():
            repo.branches[repo.head].append(repo.make_commit(pending["message"], files))
        repo.pending, repo.staged, repo.merge_conflict = {}, {}, False
        return _rebase_steps(repo, state, list(pending["todo"]), pending["branch"])
    if not pos:
        state.last_exit_code = 1
        return "fatal: invalid upstream"
    tip = gh.resolve(repo, pos[0])
    if tip is None:
        return _fail(state, f"fatal: invalid upstream '{pos[0]}'", 128)
    tree = _worktree(state, repo.root)
    if repo.staged or any(tree.get(r) != c for r, c in repo.tracked_files().items()):
        return _fail(state, "error: cannot rebase: You have unstaged changes.\nerror: Please commit or stash them.")
    base = gh.history(repo, tip["hash"])
    base_hashes = {c["hash"] for c in base}
    original = list(repo.commits())
    own = [c["hash"] for c in original if c["hash"] not in base_hashes and len(c.get("parents") or []) < 2]
    if original and original[-1]["hash"] in base_hashes:
        own = []
    elif any(c["hash"] == tip["hash"] for c in original):
        return f"Current branch {repo.head} is up to date."
    old = repo.tracked_files()
    repo.branches[repo.head] = list(base)
    _write_tree(repo, state, old, repo.tracked_files())
    return _rebase_steps(repo, state, own, original)


def _git_cherry_pick(repo: GitRepo, state, rest: list[str]) -> str:
    return _replay_command(repo, state, rest, "cherry-pick")


def _git_show(repo: GitRepo, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-")]
    if not repo.commits():
        state.last_exit_code = 128
        return "fatal: your current branch does not have any commits yet"
    ref, _, path = (pos[0] if pos else "HEAD").partition(":")
    target = gh.resolve(repo, ref)
    if target is None:
        return _fail(state, f"fatal: bad revision '{ref}'", 128)
    if path:
        if path not in target["files"]:
            return _fail(state, f"fatal: path '{path}' does not exist in '{ref}'", 128)
        return target["files"][path].rstrip("\n")
    before = gh.parent_snapshot(repo, target)
    header = (
        f"commit {target['hash']}\n"
        f"Author: {target['author']} <{target['email']}>\n"
        f"Date:   {_fmt_date(target['ts'])}\n\n"
        + "".join(f"    {line}\n" for line in target["message"].split("\n")) + "\n"
    )
    names = sorted(set(before) | set(target["files"]))
    return (header + "\n".join(_patch((r, before.get(r), target["files"].get(r)) for r in names))).rstrip()


def _git_rm(repo: GitRepo, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-")]
    if not pos:
        state.last_exit_code = 129
        return "usage: git rm <file>"
    out = []
    for p in pos:
        rel = _rel_to_root(state, repo, p)
        if rel not in repo.tracked_files():
            state.last_exit_code = 128
            return f"fatal: pathspec '{p}' did not match any files"
        repo.staged[rel] = None
        if "--cached" not in rest:
            state.vfs.pop(repo.root.rstrip("/") + "/" + rel, None)
        out.append(f"rm '{rel}'")
    return "\n".join(out)


def _git_mv(repo: GitRepo, state, rest: list[str]) -> str:
    pos = [a for a in rest if not a.startswith("-")]
    if len(pos) < 2:
        state.last_exit_code = 129
        return "usage: git mv <source> <destination>"
    src_rel = _rel_to_root(state, repo, pos[0])
    dst_rel = _rel_to_root(state, repo, pos[1])
    prefix = repo.root.rstrip("/") + "/"
    content = state.read_file(prefix + src_rel)
    if content is None:
        state.last_exit_code = 128
        return f"fatal: bad source, source={pos[0]}"
    state.write_file(prefix + dst_rel, content)
    state.vfs.pop(prefix + src_rel, None)
    repo.staged[dst_rel] = content
    repo.staged[src_rel] = None
    return ""


def _git_restore(repo: GitRepo, state, rest: list[str]) -> str:
    staged_mode = "--staged" in rest
    pos = [a for a in rest if not a.startswith("-")]
    if not pos:
        state.last_exit_code = 129
        return "fatal: you must specify path(s) to restore"
    for p in pos:
        rel = _rel_to_root(state, repo, p) if p != "." else "."
        if staged_mode:
            if rel == ".":
                repo.staged = {}
            else:
                repo.staged.pop(rel, None)
        else:
            index = {**repo.tracked_files(), **repo.staged}
            tracked = {r: c for r, c in index.items() if c is not None}
            prefix = repo.root.rstrip("/") + "/"
            if rel == ".":
                for r, content in tracked.items():
                    state.write_file(prefix + r, content)
            elif rel in tracked:
                state.write_file(prefix + rel, tracked[rel])
    return ""
