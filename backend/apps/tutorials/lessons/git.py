"""Git: first commits, a change on a branch, and undoing a bad commit."""
from __future__ import annotations

from apps.labs.provisioner.simulation.git_state import GitSimState, seed_repo
from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile

from .base import Lesson, quiz, run, task


def _git(state) -> GitSimState:
    if getattr(state, "git", None) is None:
        state.git = GitSimState()
    return state.git


def _commits(env, root: str, branch: str = "main") -> list:
    repo = _git(env.state).repos.get(root)
    return repo.commits(branch) if repo else []


def _file_at(env, root: str, name: str, branch: str = "main") -> str:
    repo = _git(env.state).repos.get(root)
    return repo.tracked_files(branch).get(name, "") if repo else ""


# =========================================================================== 1: first commits
_CONF = "/srv/webconf"
_NGINX = "events {\n    worker_connections 512;\n}\n"


def _first_setup(env):
    s = env.state
    mkdir(s, _CONF, "755", "root")
    mkfile(s, f"{_CONF}/nginx.conf", _NGINX)
    mkfile(s, f"{_CONF}/README.md", "Web server configuration.\n")


def _first_commit(env):
    if not _commits(env, _CONF):
        return False, f"There is no commit in {_CONF} yet."
    missing = [n for n in ("nginx.conf", "README.md") if not _file_at(env, _CONF, n)]
    if missing:
        return False, f"{missing[0]} is not part of the commit."
    return True, ""


def _second_commit(env):
    if len(_commits(env, _CONF)) < 2:
        return False, "The change has not been committed yet."
    return "worker_connections 1024;" in _file_at(env, _CONF, "nginx.conf"), "The committed nginx.conf does not contain 1024."


FIRST_COMMITS = Lesson(
    slug="git-first-commits", tech="Git", title="Put configuration under version control", level="beginner", minutes=15,
    summary="Initialise a repository, commit, change a file, read the diff and commit again.",
    simple="Git takes snapshots of a folder. Each snapshot, a commit, records what changed, who did it and why.",
    analogy="Save points in a game, each with a note saying what you did.",
    why="\"Who changed the web server config and why?\" has an answer only if the config is in Git.",
    words=(("repository", "a folder Git is tracking"), ("staging area", "the changes chosen for the next commit"),
           ("commit", "a saved snapshot with a message"), ("diff", "the lines that differ from the last commit")),
    diagram="flowchart LR\n  work[\"working folder\"] -->|git add| stage[\"staging area\"]\n  stage -->|git commit| repo[\"history\"]\n  repo -.git diff compares.-> work",
    parts=(("working folder", "the files you edit", "nothing to record"), ("staging area", "lets you choose what goes in", "unrelated changes get mixed into one commit"),
           ("history", "every snapshot with author and message", "no way back and no explanation")),
    failures=(("not a git repository", "pwd", "cd into the project, or git init"),
              ("nothing to commit", "git status", "add the files first; the change may already be committed"),
              ("A secret was committed", "git log, git show", "rotate the secret: removing it in a later commit does not erase history")),
    real_world="Infrastructure teams keep server configuration, pipelines and runbooks in Git so every change is reviewable.",
    setup=_first_setup, cwd=_CONF,
    steps=(
        run("init", "Start tracking", "You are in /srv/webconf. Create a repository and see what Git sees.",
            ["git init", "git status"], [r"git\s+init", r"git\s+status"],
            how="Both files are listed as untracked: Git sees them but does not record them yet."),
        task("commit", "Take the first snapshot", "Stage both files and commit them with a message that says what this is.", _first_commit,
             ["git add .", "git commit -m 'Add web server configuration'"], ["git add . stages everything in the folder.", "git commit -m 'message'"]),
        run("change", "Change and compare", "Raise the connection limit with sed, then ask Git what changed.",
            ["sed -i 's/worker_connections 512/worker_connections 1024/' nginx.conf", "git diff"],
            [r"sed\s+-i\s+.*1024.*nginx\.conf", r"git\s+diff"],
            how="The line starting with - was removed, the line starting with + was added."),
        task("second", "Record why", "Commit the change.", _second_commit,
             ["git commit -a -m 'Raise worker connections to 1024'"], ["-a stages files Git already tracks.", "git commit -a -m 'message'"]),
        run("log", "Read the history", "List the commits, one per line.", ["git log --oneline"], [r"git\s+log"],
            how="Newest first. The short code on the left identifies the commit."),
        quiz("check", "Check your understanding", "What makes a good commit message?",
             ["\"fix\"", "The date", "What changed and why, in one line", "The file name"], 2,
             "The diff already shows which lines changed; the message has to carry the reason."),
    ),
)

# =========================================================================== 2: branch and merge
_APP = "/srv/app"


def _branch_setup(env):
    mkdir(env.state, _APP, "755", "root")
    seed_repo(_git(env.state), env.state, _APP, {}, history=[
        ("Add service skeleton", {"app.py": "# gateway client\n", "config.ini": "[gateway]\ntimeout = 5\n"}),
        ("Document configuration", {"README.md": "Settings live in config.ini.\n"})])


def _on_branch(env):
    if "timeout = 30" not in _file_at(env, _APP, "config.ini", "fix/timeout"):
        return False, "There is no commit with timeout = 30 on a branch called fix/timeout."
    return True, ""


def _merged(env):
    repo = _git(env.state).repos[_APP]
    if repo.head != "main":
        return False, "You are not on main."
    return "timeout = 30" in _file_at(env, _APP, "config.ini"), "main does not have the new timeout yet."


BRANCHING = Lesson(
    slug="git-branch-and-merge", tech="Git", title="Make a change on a branch and merge it", level="intermediate", minutes=15,
    summary="Keep main safe while you work, then bring the finished change back.",
    simple="A branch is a separate line of commits. You try things there while main stays as it was.",
    analogy="Editing a copy of a document and folding it into the original once it is approved.",
    why="Teams review changes before they reach the branch that gets deployed.",
    words=(("branch", "a movable name for a line of commits"), ("main", "the branch that is normally deployed"),
           ("merge", "bring another branch's commits into the current one"), ("fast-forward", "main simply moves ahead because it had nothing new")),
    diagram="flowchart LR\n  a[\"commit A\"] --> b[\"commit B (main)\"]\n  b --> c[\"commit C (fix/timeout)\"]\n  c -.merge.-> m[\"main now at C\"]",
    parts=(("main", "what is released", "half-done work reaches production"), ("feature branch", "isolated work", "changes cannot be reviewed separately"),
           ("merge", "joins them", "the fix never ships")),
    failures=(("Committed on main by mistake", "git branch shows the star on main", "create the branch before committing"),
              ("Change \"disappeared\" after switching", "git branch", "it is on the other branch"),
              ("Merge conflict", "git status", "edit the marked lines, git add, git commit")),
    real_world="Pull requests are this flow with a review step before the merge.",
    setup=_branch_setup, cwd=_APP,
    steps=(
        run("look", "Look around", "Read the history and list the branches.", ["git log --oneline", "git branch"], [r"git\s+log", r"git\s+branch"],
            how="The star marks the branch you are on."),
        task("branch", "Fix it on a branch", "Create the branch fix/timeout, set timeout = 30 in config.ini and commit it there.", _on_branch,
             ["git switch -c fix/timeout", "sed -i 's/timeout = 5/timeout = 30/' config.ini", "git commit -a -m 'Raise gateway timeout to 30s'"],
             ["git switch -c NAME creates and switches.", "Edit with sed -i, then git commit -a -m."]),
        run("main", "See that main is untouched", "Switch back and print the file.", ["git switch main", "cat config.ini"],
            [r"git\s+(?:switch|checkout)\s+main", r"cat\s+config\.ini"], how="It still says 5: the change lives only on your branch."),
        task("merge", "Ship it", "Merge fix/timeout into main.", _merged, ["git merge fix/timeout"], ["Be on main, then git merge BRANCH."]),
        quiz("check", "Check your understanding", "Why did Git report a fast-forward?",
             ["There was a conflict", "main had no commits of its own since the branch started", "The branch was deleted", "It skipped the tests"], 1,
             "With nothing to combine, Git only moves main to the branch's latest commit."),
    ),
)

# =========================================================================== 3: revert
_SEC = "/srv/payments"
_BAD = "Disable TLS verification to debug"


def _revert_setup(env):
    mkdir(env.state, _SEC, "755", "root")
    seed_repo(_git(env.state), env.state, _SEC, {}, history=[
        ("Add payment client", {"settings.ini": "[tls]\nverify_tls = true\n"}),
        ("Add health check", {"health.txt": "/healthz\n"}),
        (_BAD, {"settings.ini": "[tls]\nverify_tls = false\n"})])


def _reverted(env):
    if "verify_tls = true" not in _file_at(env, _SEC, "settings.ini"):
        return False, "TLS verification is still switched off in the last commit."
    messages = [c["message"] for c in _commits(env, _SEC)]
    if _BAD not in messages or len(messages) < 4:
        return False, "History was rewritten. Keep the bad commit and add a new commit that reverses it."
    return True, ""


REVERT = Lesson(
    slug="git-revert", tech="Git", title="Undo a bad commit without rewriting history", level="intermediate", minutes=10,
    summary="Reverse a dangerous change that others already have, safely.",
    simple="Revert makes a new commit that does the opposite of an old one. The old one stays in the history.",
    analogy="A bank does not erase a wrong transfer; it books the reverse transfer.",
    why="Rewriting a shared branch breaks everyone's copy and destroys the record of what happened.",
    words=(("HEAD", "the commit you are on"), ("revert", "new commit that cancels another"), ("reset", "move the branch back; rewrites history")),
    diagram="flowchart LR\n  a[\"client\"] --> b[\"health check\"] --> c[\"TLS off (bad)\"] --> d[\"revert: TLS on\"]",
    parts=(("history", "record of every change", "no audit trail"), ("revert", "safe undo on shared branches", "people reach for force push")),
    failures=(("Colleagues' pulls fail after an undo", "someone used reset and force push", "use revert on shared branches"),
              ("Revert conflicts", "git status", "later commits touched the same lines: resolve and commit")),
    real_world="During an incident, reverting the last change is often the fastest safe recovery.",
    setup=_revert_setup, cwd=_SEC,
    steps=(
        run("find", "Find the bad change", "Read the history and the current setting.", ["git log --oneline", "cat settings.ini"],
            [r"git\s+log", r"cat\s+settings\.ini"], how="The newest commit switched certificate checking off."),
        task("undo", "Revert it", "Restore certificate checking with a new commit, keeping the history.", _reverted, ["git revert HEAD"],
             ["git revert takes the commit to cancel.", "HEAD is the newest commit."]),
        run("after", "Check the record", "Read the history again.", ["git log --oneline"], [r"git\s+log"],
            how="There are now four commits: the mistake and its reversal are both visible."),
        quiz("check", "Check your understanding", "The bad commit is already on the shared main branch. Which is right?",
             ["git reset --hard and force push", "git revert", "Delete the repository", "Edit the log"], 1,
             "Revert adds to history, so nobody else's copy breaks."),
    ),
)

LESSONS = (FIRST_COMMITS, BRANCHING, REVERT)
