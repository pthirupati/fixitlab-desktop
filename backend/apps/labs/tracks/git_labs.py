"""Git track: real faults in a repository on the host, graded on the commits, the working tree and what the server holds.

The repositories use the terminal's own `git` (git_commands.py).  `origin` is a modelled server: a push that would lose
commits is rejected unless forced, so "history was not rewritten" is something the grader can read.
"""
from __future__ import annotations

from apps.labs.provisioner.simulation import git_history as gh
from apps.labs.provisioner.simulation.git_state import GitSimState, seed_repo
from apps.labs.provisioner.simulation.linux_labs import mkdir
from apps.labs.provisioner.simulation.lw_core import lx

from .common import lab

ROOT = "/srv/app"
LIMITS = [
    "The terminal's git covers the everyday commands used here (status, log, diff, add, commit, branch, switch, merge, rebase, "
    "cherry-pick, revert, reset, reflog, stash, fetch, pull, push); interactive rebase, bisect, submodules and worktrees are not available.",
    "origin is a server model on this host: there is no network, and no pull-request or code-review step.",
]


# --------------------------------------------------------------------------- building and reading repositories
def _seed(state, history, branches=None, *, unpushed: int = 0, server_only=None):
    """A repository at ROOT cloned from a server. `unpushed`: how many of main's last commits the server does not have.
    `server_only`: (message, delta) commits a colleague pushed to main that this clone has not fetched."""
    state.git = GitSimState()
    mkdir(state, "/srv", "755", "root")
    repo = seed_repo(state.git, state, ROOT, dict(history[0][1]), history=history, branch_commits=branches,
                     remote="git@git.corp.example:platform/app.git")
    server = {name: list(commits) for name, commits in repo.branches.items()}
    if unpushed:
        server["main"] = server["main"][:-unpushed]
    repo.tracking = {name: list(commits) for name, commits in server.items()}
    if server_only:
        snapshot = dict(server["main"][-1]["files"])
        for message, delta in server_only:
            snapshot.update(delta)
            commit = repo.make_commit(message, dict(snapshot), author=("Priya Nair", "priya@corp.example"))
            commit["parents"] = [server["main"][-1]["hash"]]
            server["main"] = server["main"] + [commit]
    repo.upstream = server
    gh.remember(repo)
    state.cwd = "/root"
    return repo


def _keep(state, **values) -> None:
    lx(state).setdefault("git_lab", {}).update(values)


def _kept(state, key):
    return lx(state).get("git_lab", {}).get(key)


def _repo(state):
    repo = state.git.repos[ROOT]
    gh.remember(repo)
    return repo


def _tip(repo, branch="main", server=False) -> dict:
    commits = (repo.upstream if server else repo.branches).get(branch) or []
    return commits[-1] if commits else {"hash": "", "files": {}, "parents": [], "message": ""}


def _reach(repo, commit: dict) -> list:
    return gh.history(repo, commit["hash"]) if commit["hash"] else []


def _has(repo, commit: dict, digest: str) -> bool:
    return any(c["hash"] == digest for c in _reach(repo, commit))


def _file(commit: dict, path: str) -> str:
    return commit["files"].get(path, "")


def _lines(text: str) -> set:
    return {ln.strip() for ln in text.splitlines() if ln.strip()}


def _work(state, path: str) -> str:
    return state.read_file(f"{ROOT}/{path}") or ""


def _pushed(state, branch="main"):
    repo = _repo(state)
    local, server = _tip(repo, branch), _tip(repo, branch, server=True)
    return local["hash"] == server["hash"], f"origin/{branch} is not at the tip of your {branch}"


# =========================================================================== 1: merge conflict
CONF = "timeout=10\nretries=2\nlog_level=info\n"


def _merge_setup(state):
    repo = _seed(state, [("Add service config", {"config/app.ini": CONF, "README.md": "# orders service\n"}),
                         ("Document the service", {"README.md": "# orders service\n\nOwner: platform team\n"})],
                 branches={"feature/retries": [("Retry failed calls five times", {"config/app.ini": CONF.replace("retries=2", "retries=5")})]})
    # main moved after the branch was cut: the same two lines, so the merge cannot be automatic
    commits = repo.branches["main"]
    files = dict(commits[-1]["files"])
    files["config/app.ini"] = CONF.replace("timeout=10", "timeout=30")
    commit = repo.make_commit("Raise the upstream timeout to 30s", files)
    commit["parents"] = [commits[-1]["hash"]]
    commits.append(commit)
    repo.upstream["main"] = list(commits)
    repo.tracking["main"] = list(commits)
    state.write_file(f"{ROOT}/config/app.ini", files["config/app.ini"])
    gh.remember(repo)
    _keep(state, base=commit["hash"], feature=_tip(repo, "feature/retries")["hash"])


def _merge_done(state):
    repo = _repo(state)
    if repo.pending or repo.conflict_files:
        return False, "the merge is still in progress"
    return _has(repo, _tip(repo), _kept(state, "feature")), "main does not contain the commit from feature/retries"


def _merge_content(state):
    repo = _repo(state)
    if not _has(repo, _tip(repo), _kept(state, "feature")):
        return False, "the merged result is not committed on main"
    text = _file(_tip(repo), "config/app.ini")
    if any(mark in text for mark in ("<<<<<<<", "=======", ">>>>>>>")):
        return False, "conflict markers were committed"
    return _lines(text) == {"timeout=30", "retries=5", "log_level=info"}, "config/app.ini on main does not keep both changes"


def _merge_push(state):
    ok, why = _merge_done(state)
    return (False, why) if not ok else _pushed(state)


def _merge_safe(state):
    repo = _repo(state)
    return _has(repo, _tip(repo, server=True), _kept(state, "base")), "commits that were already on origin/main are gone"


lab("vcs-merge-conflict", "git", "easy", "Finish the Retry Feature Merge Without Losing Either Change",
    summary="Resolve a real merge conflict so that both teams' settings survive.",
    ticket="feature/retries has been reviewed. Merge it into main in /srv/app and push. Since the branch was cut, main raised the upstream "
           "timeout to 30s. Production needs BOTH changes: timeout 30 and 5 retries.",
    symptom="A release is waiting on feature/retries, and merging it stops with a conflict in config/app.ini.",
    objectives=["Merge feature/retries into main", "Keep timeout=30 from main and retries=5 from the branch, with no conflict markers",
                "Push main to origin without rewriting it"],
    hints=["Work in /srv/app. `git log --oneline --all` shows what each side changed.",
           "`git merge feature/retries` stops and marks the file; `git status` names it.",
           "Between <<<<<<< and ======= is main's version, between ======= and >>>>>>> is the branch's. Neither side alone is right.",
           "Edit config/app.ini to the final three lines, then `git add config/app.ini` and `git commit -m ...` concludes the merge.",
           "printf 'timeout=30\\nretries=5\\nlog_level=info\\n' > config/app.ini; git add config/app.ini; git commit -m 'Merge feature/retries'; "
           "git push origin main."],
    solution="Merge feature/retries, write config/app.ini with timeout=30, retries=5 and log_level=info, stage it, commit the merge and push.",
    tags=["git", "merge", "conflict"], learn=["Reading conflict markers", "Concluding a merge with git add and git commit"],
    setup=_merge_setup, tasks=[("feature/retries is merged into main", _merge_done),
                               ("config/app.ini keeps both changes and has no markers", _merge_content),
                               ("The merge is pushed to origin/main", _merge_push)],
    constraint=("Nothing already on origin/main was rewritten", _merge_safe),
    fix=["cd /srv/app", "git merge feature/retries || true", "printf 'timeout=30\\nretries=5\\nlog_level=info\\n' > config/app.ini",
         "git add config/app.ini", "git commit -m 'Merge feature/retries: keep the 30s timeout and 5 retries'", "git push origin main"],
    limits=LIMITS,
    partial=[["cd /srv/app", "git merge feature/retries", "printf 'timeout=10\\nretries=5\\nlog_level=info\\n' > config/app.ini",
              "git add config/app.ini", "git commit -m merge", "git push origin main"],
             ["cd /srv/app", "git merge feature/retries", "git add config/app.ini", "git commit -m merge", "git push origin main"]],
    damage=[["cd /srv/app", "git reset --hard HEAD~2", "git push --force origin main"]])


# =========================================================================== 2: revert a pushed commit
def _revert_setup(state):
    good = "max_connections=200\nidle_timeout=300\n"
    repo = _seed(state, [("Add database pool settings", {"db/pool.conf": good, "README.md": "# billing\n"}),
                         ("Tune the connection pool", {"db/pool.conf": good.replace("max_connections=200", "max_connections=2")}),
                         ("Add on-call notes", {"docs/oncall.md": "Escalate to the platform team.\n"})])
    _keep(state, bad=repo.branches["main"][1]["hash"], good=repo.branches["main"][2]["hash"])


def _revert_value(state):
    repo = _repo(state)
    return "max_connections=200" in _lines(_file(_tip(repo), "db/pool.conf")), "db/pool.conf on main still limits the pool"


def _revert_recorded(state):
    repo = _repo(state)
    ok, why = _revert_value(state)
    tip = _tip(repo)
    if not ok:
        return False, why
    return _has(repo, tip, _kept(state, "good")) and tip["hash"] != _kept(state, "good"), "the fix is not a new commit on top of main"


def _revert_push(state):
    ok, why = _revert_recorded(state)
    return (False, why) if not ok else _pushed(state)


def _revert_safe(state):
    repo = _repo(state)
    server = _tip(repo, server=True)
    if not (_has(repo, server, _kept(state, "bad")) and _has(repo, server, _kept(state, "good"))):
        return False, "shared history on origin/main was rewritten"
    return "docs/oncall.md" in server["files"], "the on-call notes were lost"


lab("vcs-revert-shared-commit", "git", "medium", "Undo a Bad Commit That Everyone Already Pulled",
    summary="Back out one pushed commit without rewriting the shared branch.",
    ticket="Since this morning billing can open only 2 database connections. A commit in /srv/app caused it and it is already pushed; the "
           "whole team has pulled it. Undo that change on main and push. main is protected: history must not be rewritten.",
    symptom="Requests queue for a database connection; db/pool.conf changed recently.",
    objectives=["Restore max_connections=200", "Record the undo as a new commit on top of main", "Push it, keeping every existing commit"],
    hints=["`git log --oneline` and `git log -- db/pool.conf` point at the commit; `git show <hash>` confirms it.",
           "A commit other people have must not be removed with reset. There is a command that makes the opposite commit.",
           "`git revert` takes the bad commit, not the latest one: the commit after it must stay.",
           "`git revert --no-edit <hash of 'Tune the connection pool'>` (here also HEAD~1).",
           "cd /srv/app; git revert --no-edit HEAD~1; git push origin main."],
    solution="Revert the commit that changed the pool size and push the new commit.",
    tags=["git", "revert", "shared-history"], learn=["revert versus reset on a shared branch"],
    setup=_revert_setup, tasks=[("db/pool.conf allows 200 connections again", _revert_value),
                                ("The undo is a new commit on top of main", _revert_recorded), ("origin/main has the undo", _revert_push)],
    constraint=("Every commit already on origin/main is still there", _revert_safe),
    fix=["cd /srv/app", "git revert --no-edit HEAD~1", "git push origin main"], limits=LIMITS,
    partial=[["cd /srv/app", "git revert --no-edit HEAD~1"],
             ["cd /srv/app", "git reset --hard HEAD~2", "git push --force origin main"]],
    damage=[["cd /srv/app", "git reset --hard HEAD~3", "git push --force origin main"]])


# =========================================================================== 3: recover commits lost to reset --hard
def _lost_setup(state):
    repo = _seed(state, [("Add report job", {"report.py": "def run():\n    return []\n", "README.md": "# reports\n"}),
                         ("Schedule the job", {"cron.txt": "0 2 * * * python3 report.py\n"}),
                         ("Export the report as CSV", {"export.py": "def to_csv(rows):\n    return '\\n'.join(rows)\n"}),
                         ("Test the CSV export", {"test_export.py": "from export import to_csv\n"})], unpushed=2)
    lost = [repo.branches["main"][2], repo.branches["main"][3]]
    server_tip = repo.branches["main"][1]
    repo.branches["main"] = repo.branches["main"][:2]
    repo.pushed_counts["main"] = 2
    for name in ("export.py", "test_export.py"):
        state.vfs.pop(f"{ROOT}/{name}", None)
    repo.reflog.append([server_tip["hash"], "reset: moving to origin/main"])
    _keep(state, first=lost[0]["hash"], last=lost[1]["hash"], server=server_tip["hash"],
          export=lost[1]["files"]["export.py"], test=lost[1]["files"]["test_export.py"])


def _lost_files(state):
    repo = _repo(state)
    tip = _tip(repo)
    return (_file(tip, "export.py") == _kept(state, "export") and _file(tip, "test_export.py") == _kept(state, "test"),
            "export.py and test_export.py are not committed on main as they were")


def _lost_commits(state):
    repo = _repo(state)
    tip = _tip(repo)
    return (_has(repo, tip, _kept(state, "first")) and _has(repo, tip, _kept(state, "last")),
            "main does not contain the two original commits")


def _lost_push(state):
    ok, why = _lost_commits(state)
    return (False, why) if not ok else _pushed(state)


def _lost_safe(state):
    repo = _repo(state)
    return _has(repo, _tip(repo, server=True), _kept(state, "server")), "commits already on origin/main are gone"


lab("vcs-recover-lost-commits", "git", "medium", "Get Back Two Days of Work After a Hard Reset",
    summary="Find commits that no branch points at any more and put main back on them.",
    ticket="A colleague ran `git reset --hard origin/main` in /srv/app to clear a mess and took two unpushed commits with it: the CSV export and "
           "its test. Recover the original commits onto main and push them.",
    symptom="export.py and test_export.py have disappeared and `git log` ends at 'Schedule the job'.",
    objectives=["Bring export.py and test_export.py back", "Recover the original commits rather than retyping them", "Push main to origin"],
    hints=["A reset moves a branch; it does not delete commits at once. Git keeps a journal of where HEAD has been.",
           "`git reflog` lists those positions, newest first.",
           "The entry just before the reset is HEAD@{1}. `git show HEAD@{1}` shows what it holds.",
           "Move main back to that commit with `git reset --hard HEAD@{1}` while main is checked out.",
           "cd /srv/app; git reflog; git reset --hard HEAD@{1}; git push origin main."],
    solution="Read the reflog, reset main to the commit it was on before the reset, and push.",
    tags=["git", "reflog", "recovery"], learn=["The reflog", "HEAD@{n} revision names"],
    setup=_lost_setup, tasks=[("The export files are committed on main again", _lost_files),
                              ("main contains the two original commits", _lost_commits), ("origin/main has them", _lost_push)],
    constraint=("Nothing already on origin/main was lost", _lost_safe),
    fix=["cd /srv/app", "git reflog", "git reset --hard HEAD@{1}", "git push origin main"], limits=LIMITS,
    partial=[["cd /srv/app", "git reset --hard HEAD@{1}"],
             ["cd /srv/app", "printf 'def to_csv(rows):\\n    return rows\\n' > export.py", "echo x > test_export.py",
              "git add -A", "git commit -m rewrite", "git push origin main"]],
    damage=[["cd /srv/app", "git reset --hard HEAD~3", "git push --force origin main"]])


# =========================================================================== 4: secret in an unpushed commit
# SIMULATED-CREDENTIAL: invented value inside the lab, opens nothing real.
ENV_FILE = "DB_PASSWORD=lab-only-not-a-real-secret\n"
DEPLOY = "#!/bin/bash\nset -euo pipefail\nsource .env\n./bin/release\n"


def _secret_setup(state):
    repo = _seed(state, [("Initial service", {"app.py": "print('up')\n", ".gitignore": "__pycache__/\n"}),
                         ("Add deploy configuration", {"deploy.sh": DEPLOY, ".env": ENV_FILE})], unpushed=1)
    _keep(state, server=repo.branches["main"][0]["hash"])


def _secret_gone(state):
    repo = _repo(state)
    leaked = [c for c in _reach(repo, _tip(repo)) if ".env" in c["files"]]
    return not leaked, "a commit on main still contains .env"


def _secret_ignored(state):
    repo = _repo(state)
    rules = _file(_tip(repo), ".gitignore")
    if gh.ignore_rule(rules, ".env") is None:
        return False, "the committed .gitignore does not ignore .env"
    return ".env" not in _tip(repo)["files"], ".env is still tracked, so the rule has no effect"


def _secret_push(state):
    ok, why = _secret_gone(state)
    if not ok:
        return False, why
    if "deploy.sh" not in _tip(_repo(state))["files"]:
        return False, "deploy.sh is not on main"
    return _pushed(state)


def _secret_safe(state):
    repo = _repo(state)
    if _work(state, ".env") != ENV_FILE:
        return False, "the local .env the deploy script reads was deleted or changed"
    if any(".env" in c["files"] for c in _reach(repo, _tip(repo, server=True))):
        return False, "the secret was pushed to origin: it must now be treated as leaked"
    return _has(repo, _tip(repo, server=True), _kept(state, "server")), "commits already on origin/main are gone"


lab("vcs-secret-before-push", "git", "medium", "Keep a Password Out of the Repository Before It Leaves the Laptop",
    summary="Take a secret out of an unpushed commit, ignore it for good, and keep the local file.",
    ticket="Your last commit in /srv/app added deploy.sh and, by mistake, .env with the database password. It is not pushed yet. The server must "
           "never receive .env in any commit; deploy.sh must be pushed; the local .env must stay because deploy.sh reads it.",
    symptom="`git log` shows the unpushed commit 'Add deploy configuration' containing .env.",
    objectives=["No commit on main may contain .env", "Ignore .env from now on", "Push deploy.sh without the secret"],
    hints=["`git show --stat HEAD` or `git show HEAD` lists what the commit added.",
           "A new commit that deletes .env would still ship the old commit that has it. The unpushed commit itself must change.",
           "`git rm --cached .env` stops tracking the file and leaves it on disk.",
           "Add .env to .gitignore, stage it, then `git commit --amend` replaces the last commit.",
           "cd /srv/app; git rm --cached .env; echo '.env' >> .gitignore; git add .gitignore; git commit --amend --no-edit; git push origin main."],
    solution="Untrack .env with git rm --cached, ignore it, amend the unpushed commit and push.",
    tags=["git", "secrets", "amend", "gitignore"], learn=["Why a follow-up delete does not remove a secret", "git commit --amend"],
    setup=_secret_setup, tasks=[("No commit on main contains .env", _secret_gone), (".env is ignored and untracked", _secret_ignored),
                                ("origin/main has deploy.sh and a clean history", _secret_push)],
    constraint=("The local .env is intact and never reached origin", _secret_safe),
    fix=["cd /srv/app", "git rm --cached .env", "echo '.env' >> .gitignore", "git add .gitignore", "git commit --amend --no-edit",
         "git push origin main"],
    limits=LIMITS + ["A secret that has already been pushed must also be rotated; here it never leaves the clone."],
    partial=[["cd /srv/app", "git rm --cached .env", "git commit -m 'remove env'"],
             ["cd /srv/app", "echo '.env' >> .gitignore", "git add .gitignore", "git commit -m ignore"]],
    damage=[["cd /srv/app", "rm .env"]])


# =========================================================================== 5: cherry-pick a hotfix to the release branch
PAY = "def total(cents, rate):\n    return int(cents * rate)\n"


def _pick_setup(state):
    fixed = PAY.replace("int(cents * rate)", "round(cents * rate)")
    repo = _seed(state, [("Add payment totals", {"pay.py": PAY, "VERSION": "1.4.0\n"})],
                 branches={"release/1.4": [("Release 1.4.1", {"VERSION": "1.4.1\n"})],
                           "develop": [("Start the new dashboard", {"dashboard.py": "# work in progress\n"}),
                                       ("Round payment totals instead of truncating", {"pay.py": fixed}),
                                       ("Dashboard: add the first chart", {"chart.py": "# not ready\n"})]})
    _keep(state, fix=repo.branches["develop"][2]["hash"], develop=repo.branches["develop"][-1]["hash"],
          release=repo.branches["release/1.4"][-1]["hash"])


def _pick_fixed(state):
    repo = _repo(state)
    return "round(cents * rate)" in _file(_tip(repo, "release/1.4"), "pay.py"), "release/1.4 still truncates totals"


def _pick_trace(state):
    repo = _repo(state)
    wanted = f"(cherry picked from commit {_kept(state, 'fix')})"
    return (any(wanted in c["message"] for c in _reach(repo, _tip(repo, "release/1.4"))),
            "no commit on release/1.4 records which commit it was picked from")


def _pick_push(state):
    ok, why = _pick_fixed(state)
    return (False, why) if not ok else _pushed(state, "release/1.4")


def _pick_safe(state):
    repo = _repo(state)
    release = _tip(repo, "release/1.4")
    if {"dashboard.py", "chart.py"} & set(release["files"]):
        return False, "unfinished dashboard work reached the release branch"
    if not _has(repo, release, _kept(state, "release")):
        return False, "the 1.4.1 release commit is gone from release/1.4"
    return _tip(repo, "develop")["hash"] == _kept(state, "develop"), "develop was changed"


lab("vcs-cherry-pick-hotfix", "git", "medium", "Ship One Fix to the Release Branch and Nothing Else",
    summary="Backport a single commit, traceably, without dragging unfinished work along.",
    ticket="Customers are undercharged by a rounding bug. It is fixed on develop in /srv/app, but develop also holds an unfinished dashboard. Put "
           "ONLY the fix on release/1.4, record which commit it came from, and push release/1.4.",
    symptom="release/1.4 still computes totals with int(), and merging develop would ship half a dashboard.",
    objectives=["release/1.4 rounds payment totals", "The backport records the original commit", "Push release/1.4, leaving develop alone"],
    hints=["`git log --oneline develop` finds the fix among the dashboard commits.",
           "Merging brings every commit on develop. You need exactly one of them.",
           "Switch to release/1.4 first: cherry-pick applies onto the current branch.",
           "`git cherry-pick -x <hash>` adds a '(cherry picked from commit ...)' line to the message.",
           "cd /srv/app; git switch release/1.4; git cherry-pick -x develop~1; git push origin release/1.4."],
    solution="Cherry-pick the rounding commit onto release/1.4 with -x and push that branch.",
    tags=["git", "cherry-pick", "release"], learn=["git cherry-pick -x", "Why a merge is the wrong backport"],
    setup=_pick_setup, tasks=[("release/1.4 rounds totals", _pick_fixed), ("The backport records its source commit", _pick_trace),
                              ("origin/release/1.4 has the fix", _pick_push)],
    constraint=("Only the fix reached release/1.4 and develop is unchanged", _pick_safe),
    fix=["cd /srv/app", "git switch release/1.4", "git cherry-pick -x develop~1", "git push origin release/1.4"], limits=LIMITS,
    partial=[["cd /srv/app", "git switch release/1.4", "git cherry-pick develop~1", "git push origin release/1.4"],
             ["cd /srv/app", "git switch release/1.4", "git merge develop", "git push origin release/1.4"]],
    damage=[["cd /srv/app", "git switch release/1.4", "git merge develop"]])


# =========================================================================== 6: rebase a feature branch
def _rebase_setup(state):
    repo = _seed(state, [("Add the catalogue", {"catalog.py": "ITEMS = []\n"})],
                 branches={"feature/search": [("Search: match by name", {"search.py": "def by_name(q):\n    return q\n"}),
                                              ("Search: match by tag", {"tags.py": "def by_tag(t):\n    return t\n"})]})
    commits = repo.branches["main"]
    files = {**commits[-1]["files"], "health.py": "def ok():\n    return True\n"}
    commit = repo.make_commit("Add a health endpoint", files)
    commit["parents"] = [commits[-1]["hash"]]
    commits.append(commit)
    repo.upstream["main"] = list(commits)
    repo.tracking["main"] = list(commits)
    state.write_file(f"{ROOT}/health.py", files["health.py"])
    gh.remember(repo)
    _keep(state, main=commit["hash"], feature=_tip(repo, "feature/search")["hash"])


def _rebased(state):
    repo = _repo(state)
    return (_has(repo, _tip(repo, "feature/search"), _kept(state, "main")),
            "feature/search does not contain the latest main")


def _linear(state):
    ok, why = _rebased(state)
    if not ok:
        return False, why
    repo = _repo(state)
    tip = _tip(repo, "feature/search")
    if any(len(c.get("parents") or []) > 1 for c in _reach(repo, tip)):
        return False, "the branch has a merge commit: the history is not linear"
    return {"search.py", "tags.py", "health.py"} <= set(tip["files"]), "one of the search commits was lost"


def _rebase_push(state):
    ok, why = _linear(state)
    return (False, why) if not ok else _pushed(state, "feature/search")


def _rebase_safe(state):
    repo = _repo(state)
    return (_tip(repo, server=True)["hash"] == _kept(state, "main") and _tip(repo)["hash"] == _kept(state, "main"),
            "main was changed: only the feature branch should move")


lab("vcs-rebase-feature-branch", "git", "medium", "Bring a Feature Branch Up to Date With a Linear History",
    summary="Rebase a pushed feature branch onto main and update it safely on the server.",
    ticket="The pull request for feature/search in /srv/app is blocked: main has moved and the repository requires a linear history (no merge "
           "commits). Rebase the branch onto main and update origin without overwriting anyone's work.",
    symptom="feature/search was cut before 'Add a health endpoint' reached main.",
    objectives=["feature/search contains the latest main", "The history stays linear with both search commits", "Update origin/feature/search safely"],
    hints=["`git log --oneline --all` shows where the two branches separated.",
           "Merging main would add a merge commit, which the policy rejects.",
           "While on feature/search, `git rebase main` replays its commits on top of main.",
           "The rebased commits are new, so a plain push is rejected. `--force-with-lease` overwrites only what you last saw.",
           "cd /srv/app; git switch feature/search; git rebase main; git push --force-with-lease origin feature/search."],
    solution="Rebase feature/search onto main and push it with --force-with-lease.",
    tags=["git", "rebase", "force-with-lease"], learn=["Rebase versus merge", "Why --force-with-lease is safer than --force"],
    setup=_rebase_setup, tasks=[("feature/search is based on the current main", _rebased), ("The history is linear and complete", _linear),
                                ("origin/feature/search has the rebased branch", _rebase_push)],
    constraint=("main is unchanged", _rebase_safe),
    fix=["cd /srv/app", "git switch feature/search", "git rebase main", "git push --force-with-lease origin feature/search"], limits=LIMITS,
    partial=[["cd /srv/app", "git switch feature/search", "git rebase main", "git push origin feature/search"],
             ["cd /srv/app", "git switch feature/search", "git merge main", "git push origin feature/search"]],
    damage=[["cd /srv/app", "git switch main", "git reset --hard HEAD~1", "git push --force origin main"]])


# =========================================================================== 7: hotfix while work is uncommitted
API = "TIMEOUT = 1\n\ndef call(url):\n    return fetch(url, timeout=TIMEOUT)\n"
REPORT = "def summary(rows):\n    return len(rows)\n"
WIP = "def summary(rows):\n    # WIP: group by region\n    return {r: 0 for r in rows}\n"


def _stash_setup(state):
    repo = _seed(state, [("Add the API client", {"api.py": API, "report.py": REPORT})],
                 branches={"feature/report": [("Report: add a header", {"header.py": "TITLE = 'Sales'\n"})]})
    repo.head = "feature/report"
    state.write_file(f"{ROOT}/header.py", "TITLE = 'Sales'\n")
    state.write_file(f"{ROOT}/report.py", WIP)
    _keep(state, main=_tip(repo)["hash"])


def _hot_main(state):
    repo = _repo(state)
    return "TIMEOUT = 30" in _file(_tip(repo), "api.py"), "api.py on main still times out after 1 second"


def _hot_push(state):
    ok, why = _hot_main(state)
    return (False, why) if not ok else _pushed(state)


def _wip_back(state):
    ok, why = _hot_push(state)
    if not ok:
        return False, why
    repo = _repo(state)
    if repo.head != "feature/report":
        return False, "you are not back on feature/report"
    return _work(state, "report.py") == WIP, "the unfinished change to report.py is not in the working tree"


def _stash_safe(state):
    repo = _repo(state)
    for branch in repo.branches.values():
        if branch and any("WIP: group by region" in text for text in branch[-1]["files"].values()):
            return False, "the unfinished report was committed to a branch"
    held = _work(state, "report.py") == WIP or any("WIP: group by region" in t for s in repo.stash for t in s["files"].values())
    if not held:
        return False, "the unfinished work is gone"
    return _has(repo, _tip(repo, server=True), _kept(state, "main")), "commits already on origin/main are gone"


lab("vcs-hotfix-with-unfinished-work", "git", "medium", "Fix Production While Your Own Work Is Half Done",
    summary="Set unfinished work aside, ship a fix from main, and get the work back untouched.",
    ticket="The API client on main gives up after 1 second; set TIMEOUT to 30 on main in /srv/app and push now. You are on feature/report with "
           "an unfinished, uncommitted change to report.py: it must not be committed anywhere, and it must be back in your working tree afterwards.",
    symptom="Production calls time out; your working tree has uncommitted changes on feature/report.",
    objectives=["main has TIMEOUT = 30", "The fix is pushed to origin/main", "You are back on feature/report with the unfinished change intact"],
    hints=["`git status` shows what is uncommitted and which branch you are on.",
           "`git stash` puts uncommitted changes aside and cleans the working tree.",
           "Then `git switch main`, change api.py, commit and push.",
           "`git switch feature/report` and `git stash pop` bring the work back.",
           "git stash; git switch main; sed -i 's/TIMEOUT = 1$/TIMEOUT = 30/' api.py; git commit -am 'Raise API timeout'; "
           "git push origin main; git switch feature/report; git stash pop."],
    solution="Stash, fix and push main, return to feature/report and pop the stash.",
    tags=["git", "stash", "hotfix"], learn=["git stash push and pop", "Keeping unrelated work out of a fix"],
    setup=_stash_setup, tasks=[("main has the 30 second timeout", _hot_main), ("origin/main has the fix", _hot_push),
                               ("The unfinished report is back on feature/report", _wip_back)],
    constraint=("The unfinished work is neither lost nor committed", _stash_safe),
    fix=["cd /srv/app", "git stash", "git switch main", "sed -i 's/TIMEOUT = 1$/TIMEOUT = 30/' api.py", "git commit -am 'Raise API timeout'",
         "git push origin main", "git switch feature/report", "git stash pop"], limits=LIMITS,
    partial=[["cd /srv/app", "git stash", "git switch main", "sed -i 's/TIMEOUT = 1$/TIMEOUT = 30/' api.py",
              "git commit -am fix", "git push origin main"]],
    damage=[["cd /srv/app", "git commit -am 'half done report'"]])


# =========================================================================== 8: rejected push, diverged branches
def _diverge_setup(state):
    repo = _seed(state, [("Add the worker", {"worker.py": "BATCH = 10\n"}), ("Log each batch", {"log.py": "def log(n):\n    print(n)\n"})],
                 unpushed=1, server_only=[("Add a retry policy", {"retry.py": "ATTEMPTS = 3\n"})])
    _keep(state, theirs=repo.upstream["main"][-1]["hash"])


def _diverge_have(state):
    repo = _repo(state)
    return _has(repo, _tip(repo), _kept(state, "theirs")), "your main does not have the colleague's commit"


def _diverge_linear(state):
    ok, why = _diverge_have(state)
    if not ok:
        return False, why
    repo = _repo(state)
    tip = _tip(repo)
    if any(len(c.get("parents") or []) > 1 for c in _reach(repo, tip)):
        return False, "there is a merge commit: the history is not linear"
    return {"log.py", "retry.py"} <= set(tip["files"]), "your logging commit or the retry policy is missing"


def _diverge_push(state):
    ok, why = _diverge_linear(state)
    return (False, why) if not ok else _pushed(state)


def _diverge_safe(state):
    repo = _repo(state)
    return _has(repo, _tip(repo, server=True), _kept(state, "theirs")), "a colleague's commit was removed from origin/main"


lab("vcs-rejected-push", "git", "easy", "Your Push Was Rejected: Do Not Force It",
    summary="Integrate a colleague's commit and push, keeping a linear history.",
    ticket="`git push` from /srv/app is rejected. Someone pushed to main while you were working. Get your commit onto origin/main on top of "
           "theirs, with no merge commit and without removing anything from the server.",
    symptom="! [rejected] main -> main (fetch first)",
    objectives=["Get the colleague's commit", "Keep the history linear with both changes", "Push to origin/main"],
    hints=["Run the push and read the rejection: the server has something you do not.",
           "`git fetch` then `git log --oneline origin/main` shows what it is.",
           "--force would delete their commit. Integrate it instead.",
           "`git pull --rebase` fetches and replays your commit on top of theirs.",
           "cd /srv/app; git pull --rebase; git push origin main."],
    solution="Pull with --rebase, then push normally.",
    tags=["git", "pull", "rebase"], learn=["Non-fast-forward rejection", "git pull --rebase"],
    setup=_diverge_setup, tasks=[("Your main has the colleague's commit", _diverge_have), ("The history is linear", _diverge_linear),
                                 ("origin/main has both commits", _diverge_push)],
    constraint=("Nothing was removed from origin/main", _diverge_safe),
    fix=["cd /srv/app", "git pull --rebase", "git push origin main"], limits=LIMITS,
    partial=[["cd /srv/app", "git pull --rebase"], ["cd /srv/app", "git push --force origin main"]],
    damage=[["cd /srv/app", "git reset --hard HEAD~2", "git push --force origin main"]])
