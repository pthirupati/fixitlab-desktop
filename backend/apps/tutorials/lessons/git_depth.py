"""Git lessons about day-to-day review, conflicts, lost work and shared branches.

Every task is judged on the repository's commits and files, never on a typed answer."""
from __future__ import annotations

from ._kit import write
from .track_kit import lesson, see, task
from .util import text_of


def _git(state):
    from apps.labs.provisioner.simulation.git_state import GitSimState

    if getattr(state, "git", None) is None:
        state.git = GitSimState()
    return state.git


def _seed(env, root: str, history: list, **options):
    from apps.labs.provisioner.simulation.git_state import seed_repo
    from apps.labs.provisioner.simulation.linux_labs import mkdir

    mkdir(env.state, root, "755", "root")
    return seed_repo(_git(env.state), env.state, root, {}, history=history, **options)


def _commit_on(repo, commits: list, message: str, changes: dict, author=None) -> list:
    """`commits` plus one more that applies `changes` on top of its tip."""
    files = dict(commits[-1]["files"]) if commits else {}
    files.update(changes)
    commit = repo.make_commit(message, files, author=author)
    commit["parents"] = [commits[-1]["hash"]] if commits else []
    return [*commits, commit]


def _repo(env, root):
    return _git(env.state).repos[root]


def _head_files(env, root, branch: str = "") -> dict:
    repo = _repo(env, root)
    return repo.tracked_files(branch or repo.head)


def _messages(commits) -> list[str]:
    return [c["message"] for c in commits]


_COLLEAGUE = ("Priya Raman", "priya@fixitlab.local")

# =========================================================================== beginner 1: review before committing
_SVC = "/srv/orders"


def _review_setup(env):
    _seed(env, _SVC, [("Add order service", {"app.py": "DEBUG = False\n", "config.ini": "[db]\npool = 5\n"})])
    env.state.write_file(f"{_SVC}/config.ini", "[db]\npool = 20\n")
    env.state.write_file(f"{_SVC}/app.py", "DEBUG = True\n")


def _pool_committed(env):
    files = _head_files(env, _SVC)
    if "pool = 20" not in files.get("config.ini", ""):
        return False, "The pool change is not committed yet."
    return "DEBUG = True" not in files.get("app.py", ""), "The debugging switch was committed too."


def _app_restored(env):
    done, why = _pool_committed(env)
    if not done:
        return False, why
    return text_of(env, f"{_SVC}/app.py") == "DEBUG = False\n", "app.py still has the debugging change."


GIT_REVIEW = lesson(
    "git-review-before-commit", "Git", "beginner", "Commit only what you meant to",
    "Read the diff, stage one file, commit it and throw away a leftover debugging change.",
    "Git has a staging area: you choose which changes go into the next commit.",
    "Packing a parcel: only what you put in the box gets sent.",
    "Debug switches and test settings reach production when everything is committed blindly.",
    ["working tree | the files as they are now", "staged | chosen for the next commit", "diff | the lines that changed",
     "restore | put a file back as it was"],
    "flowchart LR\n  work[\"working tree\"] -->|git add| stage[\"staged\"] -->|git commit| history\n  history -->|git restore| work",
    ["status | what changed | surprises in commits", "diff | how it changed | unreviewed lines", "add one file | focused commit | mixed commit"],
    ["Too much in a commit | git status before committing | stage files by name", "Unwanted edit | git diff | git restore FILE",
     "Staged by mistake | git status | git restore --staged FILE"],
    "git restore discards uncommitted work for good; read the diff before running it.",
    (see("changed", "What changed?", "Ask for the status and the changed lines.", ["git status", "git diff"],
         how="One change raises the connection pool; the other turns debugging on."),
     task("commit", "Commit only the pool change", "Stage config.ini by name and commit it.", _pool_committed,
          ["git add config.ini", "git diff --staged", "git commit -m 'Raise database pool to 20'"], ["git add FILE, then git commit -m."]),
     task("restore", "Discard the debug switch", "Put app.py back to the committed version.", _app_restored,
          ["git restore app.py", "git status"], ["git restore FILE"])),
    ("What does git add do?", ["Saves a commit", "Chooses changes for the next commit", "Uploads to the server", "Deletes a file"], 1,
     "Only staged changes are committed."),
    setup=_review_setup, cwd=_SVC, minutes=15)


# =========================================================================== beginner 2: ignore files and secrets
_PORTAL = "/srv/portal"


def _ignore_setup(env):
    _seed(env, _PORTAL, [("Add portal", {"server.py": "print('portal')\n", "debug.log": "old run\n"})])
    env.state.write_file(f"{_PORTAL}/.env", "DB_PASSWORD=not-a-real-password\n")


def _env_ignored(env):
    from apps.labs.provisioner.simulation.git_history import ignore_rule

    text = text_of(env, f"{_PORTAL}/.gitignore") or ""
    if not ignore_rule(text, ".env"):
        return False, ".gitignore does not ignore .env yet."
    return bool(ignore_rule(text, "debug.log")), ".gitignore does not ignore log files yet."


def _ignore_committed(env):
    files = _head_files(env, _PORTAL)
    if ".gitignore" not in files:
        return False, ".gitignore is not committed."
    if ".env" in files:
        return False, "The secret file .env is in the commit."
    if "debug.log" in files:
        return False, "debug.log is still tracked."
    return text_of(env, f"{_PORTAL}/debug.log") is not None, "debug.log was deleted from disk; it only had to leave Git."


GIT_IGNORE = lesson(
    "git-ignore-and-untrack", "Git", "beginner", "Keep secrets and log files out of Git",
    "Write a .gitignore, check which rule matches and stop tracking a log that is already committed.",
    "A .gitignore file lists names Git should not pick up. It does not affect files Git already tracks.",
    "A do-not-post note: it stops new letters, not the ones already sent.",
    "A committed password stays in history for everyone who has ever cloned the repository.",
    [".gitignore | patterns of files to leave alone", "untracked | not yet known to Git", "tracked | part of history",
     "git rm --cached | stop tracking but keep the file"],
    "flowchart LR\n  env[\".env\"] -.ignored.- repo\n  log[\"debug.log\"] -->|git rm --cached| out[\"on disk only\"]",
    ["ignore rule | prevents accidents | secrets committed", "check-ignore | explains a match | wrong pattern unnoticed",
     "rm --cached | removes from tracking | ignored file keeps changing in Git"],
    ["Ignored file still shows | git log -- FILE | it is already tracked: git rm --cached", "File will not add | git check-ignore -v | a rule matches it",
     "Secret already pushed | git log -p | rotate the secret"],
    "Removing a secret from the latest commit does not remove it from history: change the password.",
    (see("status", "Look for trouble", "See what Git would pick up.", ["git status"], how="The secret file .env is offered as untracked."),
     task("rules", "Write the rules", "Ignore .env and every .log file.", _env_ignored, write(".gitignore", ".env", "*.log"),
          ["One pattern per line: .env and *.log"]),
     see("why", "Check the match", "Ask which rule ignores .env.", ["git check-ignore -v .env"], how="It prints the file, line and pattern."),
     task("commit", "Untrack the log and commit", "Remove debug.log from Git without deleting it, then commit both changes.", _ignore_committed,
          ["git rm --cached debug.log", "git add .gitignore", "git commit -m 'Ignore secrets and logs'"],
          ["git rm --cached FILE keeps the file on disk."])),
    ("A password was committed and pushed. What must happen?",
     ["Add it to .gitignore", "Change the password", "Delete the file in a new commit only", "Nothing"], 1, "History still holds it."),
    setup=_ignore_setup, cwd=_PORTAL, minutes=15)


# =========================================================================== intermediate: a merge conflict
_GW = "/srv/gateway"


def _conflict_setup(env):
    repo = _seed(env, _GW, [("Add gateway settings", {"server.ini": "[server]\nport = 8080\ntimeout = 5\n"})],
                 branch_commits={"feature/timeout": [("Raise timeout for slow clients", {"server.ini": "[server]\nport = 9090\ntimeout = 30\n"})]})
    repo.branches["main"] = _commit_on(repo, repo.branches["main"], "Serve on the standard TLS port", {"server.ini": "[server]\nport = 8443\ntimeout = 5\n"})
    env.state.write_file(f"{_GW}/server.ini", "[server]\nport = 8443\ntimeout = 5\n")


def _resolved(env):
    repo = _repo(env, _GW)
    text = _head_files(env, _GW).get("server.ini", "")
    if repo.pending or len(repo.commits("main")[-1].get("parents") or []) != 2:
        return False, "The merge is not finished."
    if any(mark in text for mark in ("<<<<<<<", "=======", ">>>>>>>")):
        return False, "Conflict markers are still in the file."
    return "port = 8443" in text and "timeout = 30" in text, "Keep port 8443 from main and timeout 30 from the branch."


GIT_CONFLICT = lesson(
    "git-resolve-merge-conflict", "Git", "intermediate", "Resolve a merge conflict",
    "Merge a branch that changed the same lines, keep the right parts of both and finish the merge.",
    "A conflict means two commits changed the same lines and Git will not guess which is right.",
    "Two people editing the same sentence: someone has to decide.",
    "Picking \"mine\" or \"theirs\" without reading silently undoes a colleague's fix.",
    ["conflict | overlapping changes", "marker | <<<<<<< and >>>>>>> around both versions", "merge commit | a commit with two parents",
     "abort | return to before the merge"],
    "flowchart LR\n  base --> main[\"main: port 8443\"] --> merge\n  base --> feat[\"feature: timeout 30\"] --> merge",
    ["markers | show both sides | broken file shipped", "git add | marks it resolved | commit refused", "git merge --abort | safe exit | half-merged tree"],
    ["CONFLICT on merge | git status | edit the listed files", "Unsure which side is right | git log -p on both | ask the author",
     "Want to start over | git status | git merge --abort"],
    "After resolving, test the combined result: it is code nobody has run before.",
    (see("merge", "Start the merge", "Merge feature/timeout into main.", ["git merge feature/timeout"],
         how="Git stops and reports a conflict in server.ini.", ok_codes=(1,)),
     see("markers", "Read both sides", "Show the status and the file.", ["git status", "cat server.ini"],
         how="Above ======= is main; below it is the branch."),
     task("resolve", "Keep both intentions", "Write the file with port 8443 and timeout 30, then add and commit.", _resolved,
          [*write("server.ini", "[server]", "port = 8443", "timeout = 30"), "git add server.ini", "git commit -m 'Merge feature/timeout'"],
          ["Remove every marker line.", "git add the file, then git commit."])),
    ("How do you tell Git a conflict is resolved?", ["git add the file", "git push", "delete .git", "git tag"], 0,
     "Staging the edited file marks it resolved."),
    setup=_conflict_setup, cwd=_GW, minutes=15)


# =========================================================================== advanced 1: lost work
_BILL = "/srv/billing"


def _lost_setup(env):
    from apps.labs.provisioner.simulation.git_history import remember

    repo = _seed(env, _BILL, [("Add billing service", {"billing.py": "rate = 1\n"}), ("Add tax table", {"tax.csv": "eu,20\n"}),
                              ("Round amounts to cents", {"billing.py": "rate = 1\nround_to = 2\n"}),
                              ("Add invoice footer", {"footer.txt": "Thank you\n"})])
    main = list(repo.branches["main"])
    feature = _commit_on(repo, main, "Add weekly report script", {"report.sh": "#!/bin/sh\necho report\n"})
    remember(repo)
    repo.objects[feature[-1]["hash"]] = feature[-1]
    kept = main[:2]
    repo.reflog = [[c["hash"], f"commit: {c['message']}"] for c in main]
    repo.reflog += [[main[-1]["hash"], "checkout: moving from main to feature/report"],
                    [feature[-1]["hash"], "commit: Add weekly report script"],
                    [main[-1]["hash"], "checkout: moving from feature/report to main"],
                    [kept[-1]["hash"], "reset: moving to HEAD~2"]]
    # what the mistake left behind: two commits dropped from main and the report branch deleted
    repo.branches["main"] = kept
    repo.pushed_counts["main"] = len(kept)
    env.state.write_file(f"{_BILL}/billing.py", "rate = 1\n")
    env.state.vfs.pop(f"{_BILL}/footer.txt", None)


def _branch_back(env):
    repo = _repo(env, _BILL)
    found = repo.branches.get("feature/report")
    return bool(found) and found[-1]["message"] == "Add weekly report script", "feature/report does not point at the report commit."


def _main_back(env):
    messages = _messages(_repo(env, _BILL).commits("main"))
    if "Add invoice footer" not in messages or "Round amounts to cents" not in messages:
        return False, "main is still missing commits."
    return _branch_back(env)


GIT_RECOVER = lesson(
    "git-recover-with-reflog", "Git", "advanced", "Recover commits after a reset and a deleted branch",
    "Read the reflog, bring back a deleted branch and undo a hard reset.",
    "The reflog is a diary of where HEAD has been. Commits you \"lost\" are usually still listed there.",
    "Browser history: the page is closed, but the address is still remembered.",
    "A wrong reset looks like the end of a day's work and is normally a one-line recovery.",
    ["reflog | local record of HEAD movements", "HEAD@{2} | where HEAD was two moves ago", "dangling | a commit no branch names",
     "reset --hard | move the branch and overwrite files"],
    "flowchart LR\n  c2[\"main (after reset)\"]\n  c4[\"lost: footer\"] --> f1[\"lost: report\"]\n  reflog -.remembers.-> c4",
    ["reflog | finds lost commits | you rewrite from memory", "git branch NAME rev | gives a commit a name | it stays invisible",
     "reset to the old position | restores main | partial recovery"],
    ["Commits gone after reset | git reflog | reset back to the entry before", "Deleted a branch | git reflog | git branch NAME HEAD@{n}",
     "Never committed | reflog cannot help | only committed work is recorded"],
    "The reflog is local and entries expire, so recover soon and push what matters.",
    (see("damage", "See the damage", "Read the history and the reflog.", ["git log --oneline", "git reflog"],
         how="Two commits are gone from main; the reflog still lists them and the report commit."),
     task("branch", "Restore the deleted branch", "Create feature/report at the entry for 'Add weekly report script'.", _branch_back,
          ["git branch feature/report 'HEAD@{2}'", "git log --oneline feature/report"], ["git branch NAME 'HEAD@{n}'"]),
     task("main", "Undo the reset", "Move main back to where it was before the reset.", _main_back,
          ["git reset --hard 'HEAD@{1}'", "git log --oneline"], ["The entry just before the reset is HEAD@{1}."])),
    ("What can the reflog not bring back?",
     ["A reset commit", "A deleted branch", "Edits that were never committed", "A rebased commit"], 2, "It records commits only."),
    setup=_lost_setup, cwd=_BILL)


# =========================================================================== advanced 2: backport a fix
_PAY = "/srv/ledger"
_FIX = "Fix: reject negative amounts"


def _backport_setup(env):
    repo = _seed(env, _PAY, [("Release 2.0", {"ledger.py": "def add(x):\n    total(x)\n", "VERSION": "2.0\n"})])
    release = list(repo.branches["main"])
    main = _commit_on(repo, release, "Start multi-currency support", {"currency.py": "RATES = {}\n"})
    main = _commit_on(repo, main, _FIX, {"ledger.py": "def add(x):\n    if x < 0: raise ValueError\n    total(x)\n"})
    main = _commit_on(repo, main, "Add currency report", {"report.py": "print('fx')\n"})
    repo.branches["main"] = main
    repo.branches["release/2.0"] = release
    repo.pushed_counts.update({"main": len(main), "release/2.0": len(release)})
    for name, text in main[-1]["files"].items():
        env.state.write_file(f"{_PAY}/{name}", text)


def _backported(env):
    repo = _repo(env, _PAY)
    files = repo.tracked_files("release/2.0")
    if "raise ValueError" not in files.get("ledger.py", ""):
        return False, "release/2.0 does not have the fix yet."
    return "currency.py" not in files and "report.py" not in files, "Unreleased features reached the release branch."


def _tagged(env):
    done, why = _backported(env)
    if not done:
        return False, why
    repo = _repo(env, _PAY)
    return repo.tags.get("v2.0.1") == repo.commits("release/2.0")[-1]["hash"], "v2.0.1 does not mark the fixed release commit."


GIT_BACKPORT = lesson(
    "git-backport-a-fix", "Git", "advanced", "Ship one fix to the released version",
    "Cherry-pick a fix onto a release branch without bringing the unfinished features with it, then tag it.",
    "Cherry-pick copies the change of one commit onto another branch.",
    "Copying one corrected page into the printed edition, not the whole new manuscript.",
    "Customers on the old release need the fix today, not next quarter's features.",
    ["release branch | the code customers run", "cherry-pick | apply one commit elsewhere", "backport | bring a fix to an older version",
     "tag | a permanent name for a release"],
    "flowchart LR\n  r[\"release/2.0\"] --> x[\"fix (copy)\"]\n  r --> f1[\"currency\"] --> fix[\"fix\"] --> f2[\"report\"]",
    ["cherry-pick -x | records the source | nobody knows where it came from", "release branch | isolated | features leak", "tag | what was shipped | guesswork"],
    ["Conflict while picking | git status | resolve, add, cherry-pick --continue", "Too much arrived | you merged | cherry-pick the one commit",
     "Wrong branch | git branch | switch before picking"],
    "Fix on main first and then backport, so the next release does not lose the fix.",
    (see("find", "Find the fix", "Read the history of main and of the release.", ["git log --oneline main", "git log --oneline release/2.0"],
         how=f"'{_FIX}' is one commit behind the tip of main."),
     task("pick", "Apply only the fix", "On release/2.0 cherry-pick the fix (main~1), recording where it came from.", _backported,
          ["git switch release/2.0", "git cherry-pick -x main~1", "cat ledger.py"], ["git switch first, then git cherry-pick -x COMMIT."]),
     task("tag", "Tag the patch release", "Tag it v2.0.1.", _tagged, ["git tag v2.0.1", "git tag"], ["git tag NAME"])),
    ("Why not merge main into the release branch?",
     ["Merging is slower", "It would ship unfinished features too", "It loses the tag", "It is not allowed"], 1, "A merge brings everything."),
    setup=_backport_setup, cwd=_PAY)


# =========================================================================== production 1: push rejected
_OPS = "/srv/runbooks"


def _rejected_setup(env):
    repo = _seed(env, _OPS, [("Add restart runbook", {"restart.md": "Restart the service.\n"})])
    base = list(repo.branches["main"])
    theirs = _commit_on(repo, base, "Add escalation contacts", {"contacts.md": "On call: platform team.\n"}, author=_COLLEAGUE)
    repo.branches["main"] = _commit_on(repo, base, "Document database failover", {"failover.md": "Promote the replica.\n"})
    repo.upstream = {"main": theirs}
    repo.tracking = {"main": base}
    repo.tracking_log = {"main": [[base[-1]["hash"], "update by push"]]}
    env.state.write_file(f"{_OPS}/failover.md", "Promote the replica.\n")


def _shared(env):
    repo = _repo(env, _OPS)
    remote = _messages(repo.upstream["main"])
    if "Add escalation contacts" not in remote:
        return False, "Your colleague's commit was lost from the server."
    return "Document database failover" in remote, "Your commit is not on the server yet."


def _rebased(env):
    repo = _repo(env, _OPS)
    mine = _messages(repo.commits("main"))
    return ("Add escalation contacts" in mine and mine[-1] == "Document database failover",
            "Your commit is not on top of your colleague's yet.")


GIT_REJECTED = lesson(
    "git-push-rejected", "Git", "production", "The server refuses your push",
    "Understand a rejected push, fetch what is new, rebase your commit on it and push without losing anyone's work.",
    "A push is refused when the server has commits you do not. Get them first, put yours on top, then push.",
    "Two people signing the same logbook: add your line after theirs, do not tear theirs out.",
    "Forcing past a rejection deletes a colleague's work from the shared branch.",
    ["fetch | download without changing your files", "non-fast-forward | your push would drop commits", "rebase | replay your commits on a new base",
     "origin/main | your last view of the server"],
    "flowchart LR\n  a --> theirs[\"origin/main\"] --> mine[\"your commit, replayed\"]",
    ["fetch | shows what is new | you act blind", "pull --rebase | straight history | accidental merge commits", "plain push | safe | force destroys"],
    ["rejected (fetch first) | git fetch | pull --rebase then push", "Conflicts in the rebase | git status | resolve, add, rebase --continue",
     "Tempted to force | git log main..origin/main | those commits would be deleted"],
    "Protect shared branches on the server so that a force push is refused.",
    (see("push", "Try to push", "Push your commit and read the answer.", ["git push"], how="Rejected: the server has work you do not.", ok_codes=(1,)),
     see("new", "See what is new", "Fetch and list the commits you are missing.", ["git fetch", "git log --oneline main..origin/main"],
         how="A colleague added escalation contacts."),
     task("rebase", "Put your commit on top", "Pull with rebase.", _rebased, ["git pull --rebase", "git log --oneline"], ["git pull --rebase"]),
     task("publish", "Push", "Send the result to the server.", _shared, ["git push"], ["A plain git push now succeeds."])),
    ("Why was the push rejected?", ["Wrong password", "The server had commits your branch did not", "The files are too large", "No tag"], 1,
     "Git refuses to drop commits."),
    setup=_rejected_setup, cwd=_OPS)


# =========================================================================== production 2: undo a force push
_INFRA = "/srv/infra-config"
_THEIRS = "Update readme"


def _forced_setup(env):
    from apps.labs.provisioner.simulation.git_history import remember

    repo = _seed(env, _INFRA, [("Add load balancer config", {"lb.conf": "servers 2\n"}), ("Add third web server", {"lb.conf": "servers 3\n"}),
                               ("Enable health checks", {"health.conf": "interval 5\n"})])
    good = list(repo.branches["main"])
    repo.tracking = {"main": good}
    remember(repo)
    bad = _commit_on(repo, good[:1], _THEIRS, {"README.md": "Load balancer settings.\n"}, author=_COLLEAGUE)
    repo.upstream = {"main": bad}
    repo.tracking = {"main": bad}
    repo.tracking_log = {"main": [[good[-1]["hash"], "update by push"], [bad[-1]["hash"], "fetch: forced-update"]]}
    repo.branches["main"] = list(bad)
    repo.objects[bad[-1]["hash"]] = bad[-1]
    repo.reflog = [[good[-1]["hash"], "commit: Enable health checks"], [bad[-1]["hash"], "pull: forced-update"]]
    env.state.write_file(f"{_INFRA}/lb.conf", "servers 2\n")
    env.state.write_file(f"{_INFRA}/README.md", "Load balancer settings.\n")
    env.state.vfs.pop(f"{_INFRA}/health.conf", None)


def _whole(messages) -> bool:
    return {"Add load balancer config", "Add third web server", "Enable health checks", _THEIRS} <= set(messages)


def _rebuilt(env):
    return _whole(_messages(_repo(env, _INFRA).commits("main"))), "Your main does not yet hold both the lost commits and the new one."


def _server_fixed(env):
    return _whole(_messages(_repo(env, _INFRA).upstream["main"])), "The server is still missing commits."


GIT_FORCED = lesson(
    "git-recover-from-force-push", "Git", "production", "Someone force-pushed over the shared branch",
    "Use your own record of the server to restore the removed commits, keep the new one and publish safely.",
    "A force push replaces the server's history. Anyone who fetched earlier still has the old commits.",
    "Someone overwrote the shared document; your earlier download brings it back.",
    "A web server and its health checks disappear from the config, and the next deploy removes them for real.",
    ["force push | replace the server's branch", "forced-update | fetch noticing history was rewritten", "origin/main@{1} | the server as you saw it before",
     "--force-with-lease | force only if nothing changed since your last fetch"],
    "flowchart LR\n  a --> b[\"third server\"] --> c[\"health checks\"]\n  a --> x[\"readme (force pushed)\"]",
    ["tracking reflog | old server positions | history thought lost", "cherry-pick | keeps the newer work | a second loss",
     "force-with-lease | guarded overwrite | overwriting someone again"],
    ["(forced update) on fetch | git reflog show origin/main | recover from the previous entry", "Lease rejected (stale info) | git fetch | look at what arrived",
     "Nobody has the old commits | ask everyone, then CI checkouts | restore from backup"],
    "Tell the team before you republish, and turn on branch protection afterwards.",
    (see("look", "What happened?", "Read the history and your record of the server's main.",
         ["git log --oneline", "git reflog show origin/main"], how="A forced update replaced two commits with one."),
     task("restore", "Rebuild the branch", "Return to the old position, then cherry-pick the new commit on top.", _rebuilt,
          ["git reset --hard 'origin/main@{1}'", "git cherry-pick origin/main", "git log --oneline"],
          ["reset to origin/main@{1}, then git cherry-pick origin/main."]),
     task("publish", "Publish it safely", "Push, overwriting only the state you have seen.", _server_fixed,
          ["git push --force-with-lease"], ["git push --force-with-lease"])),
    ("Why --force-with-lease instead of --force?",
     ["It is faster", "It refuses if the server moved since you last looked", "It keeps tags", "It needs no password"], 1,
     "It stops you from overwriting work you have not seen."),
    setup=_forced_setup, cwd=_INFRA)


LESSONS = (GIT_REVIEW, GIT_IGNORE, GIT_CONFLICT, GIT_RECOVER, GIT_BACKPORT, GIT_REJECTED, GIT_FORCED)
