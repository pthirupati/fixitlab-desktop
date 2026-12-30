"""GitOps: eight lessons on a fleet repository and a cluster that a reconciler keeps matching it."""
from __future__ import annotations

from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile

from ._kit import write
from .base import task
from .rest_delivery_git import repo
from .rest_delivery_kit import L, every, step
from .util import text_of

_F = "/srv/fleet"
_ARGO = (("delivery-argo", "delivery-argo"),)
_AT = {"cwd": _F, "consoles": _ARGO}


def _deploy(image: str, replicas: int, name: str = "cart") -> str:
    return (f"kind: Deployment\nmetadata:\n  name: {name}\nspec:\n  replicas: {replicas}\n"
            f"  image: registry.internal/{image}\n")


def _cluster(history: list, live: dict):
    """The fleet repository (every commit pushed) and the files running in the cluster."""
    seed = repo(_F, history)

    def setup(env) -> None:
        seed(env)
        for path, content in live.items():
            mkdir(env.state, f"/srv/live/{path}".rsplit("/", 1)[0])
            mkfile(env.state, f"/srv/live/{path}", content)
    return setup


def _pushed(env) -> dict:
    """The files of the newest commit that reached the server: what the reconciler can see."""
    repo_ = env.state.git.repo_for(_F)
    return repo_.commits("main")[repo_.pushed_counts.get("main", 1) - 1]["files"]


def _git_has(path: str, test, why: str):
    def check(env):
        return bool(test(_pushed(env).get(path, ""))), why
    return check


def _live(path: str, test, why: str):
    def check(env):
        return bool(test(text_of(env, f"/srv/live/{path}") or "")), why
    return check


def _get(app: str, sid: str, title: str, say: str, how: str):
    return step(sid, title, say, f"argocd app get {app}", rf"argocd\s+app\s+get\s+{app}", how=how)


def _diff(app: str, say: str, how: str, ok_codes: tuple = (1,)):
    return step("diff", "Read the difference", say, f"argocd app diff {app}", rf"argocd\s+app\s+diff\s+{app}", how=how,
                ok_codes=ok_codes)


def _sync(app: str, check, say: str, title: str = "Sync the application", flags: str = "", sid: str = "sync"):
    command = f"argocd app sync {app}{flags}"
    return task(sid, title, say, check, [command], [f"argocd app sync {app}{flags}"])


def _publish(message: str, check, say: str):
    return task("publish", "Commit and push", say, check, [f"git commit -am '{message}'", "git push"],
                ["The reconciler sees only pushed commits."])


_V31, _V32 = _deploy("cart:2.3.1", 3), _deploy("cart:2.3.0", 2)

B1 = L(
    "gitops-see-what-differs", "GitOps", "beginner", "Is the cluster what Git says?",
    "Ask the reconciler what differs between the repository and the cluster, then make them match.",
    simple="In GitOps a repository describes what should run. A program compares it with what is running and can apply the difference.",
    analogy="A seating plan on the door and a helper who checks the chairs against it.",
    why="Without the comparison nobody knows whether the running system is the one that was reviewed.",
    words=["desired state | what Git says should run", "live state | what is actually running", "OutOfSync | the two differ",
           "sync | apply the desired state"],
    diagram="flowchart LR\n  git[\"Git: desired\"] --> argo{\"compare\"}\n  live[\"cluster: live\"] --> argo\n  argo -->|differs| out[\"OutOfSync\"] --> sync[\"sync\"] --> live",
    parts=["repository | holds the desired state | nothing to compare with", "reconciler | compares and applies | drift goes unnoticed",
           "cluster | runs the workloads | there is nothing to manage"],
    failures=["App shows OutOfSync | argocd app diff | read the difference before syncing",
              "Sync changes nothing | was the commit pushed | push to the server",
              "Synced but broken | health is a separate column | check health, not only sync"],
    real="Argo CD and Flux are the common reconcilers; both read the repository on the server, not your laptop.",
    setup=_cluster([("Describe the cart service", {"shop/deployment.yaml": _V31})], {"shop/deployment.yaml": _V32}),
    **_AT,
    steps=[
        _get("shop", "status", "Ask for the status", "Does the cluster match Git?", "Sync Status says OutOfSync."),
        _diff("shop", "Lines starting < are live, > are wanted.", "The command ends with status 1 when there are differences."),
        _sync("shop", _live("shop/deployment.yaml", lambda t: t == _V31, "The cluster still differs from Git."),
              "Apply what Git says."),
        step("again", "Confirm", "Check both columns.", "argocd app list", r"argocd\s+app\s+list", how="Synced and Healthy."),
    ],
    ask=("Which side is changed by a sync?", "The cluster, to match Git", ["Git, to match the cluster", "Both are deleted", "Neither"],
         "Git is the source; the cluster follows."),
)

_TWO, _THREE = _deploy("cart:2.3.1", 2), _deploy("cart:2.3.1", 3)

B2 = L(
    "gitops-change-the-cluster-through-git", "GitOps", "beginner", "Make a change by committing it",
    "Scale a service by editing the repository, pushing, and letting the sync apply it.",
    simple="You never edit the running system. You change the description, commit, push, and the reconciler does the rest.",
    analogy="You change the recipe card, not the soup already in the customer's bowl.",
    why="Changes made through Git are reviewed, dated and easy to undo.",
    words=["manifest | a file describing something to run", "commit | a saved change", "push | send commits to the server",
           "replicas | how many copies run"],
    diagram="flowchart LR\n  edit[\"edit manifest\"] --> commit --> push --> argo[\"reconciler reads\"] --> sync --> live[\"cluster\"]",
    parts=["edit | states the wish | nothing changes", "push | publishes it | the reconciler cannot see it",
           "sync | applies it | Git and cluster disagree"],
    failures=["Committed but still Synced | git status says ahead | git push", "Wrong file edited | argocd app diff is empty | edit the file the app reads",
              "Change disappears later | someone edited the cluster only | put it in Git"],
    real="Protect the main branch and require a review, so every change to production has a second pair of eyes.",
    setup=_cluster([("Describe the cart service", {"shop/deployment.yaml": _TWO})], {"shop/deployment.yaml": _TWO}),
    **_AT,
    steps=[
        step("read", "Read the manifest", "How many copies are asked for?", "cat shop/deployment.yaml",
             r"cat\s+shop/deployment\.yaml", how="replicas: 2."),
        task("edit", "Ask for three", "Change replicas to 3 in the repository.",
             lambda env: ("replicas: 3" in (text_of(env, f"{_F}/shop/deployment.yaml") or ""), "The manifest still asks for 2."),
             ["sed -i 's/replicas: 2/replicas: 3/' shop/deployment.yaml"], ["sed -i 's/old/new/' file."]),
        _publish("Run three cart copies", _git_has("shop/deployment.yaml", lambda t: "replicas: 3" in t, "The server does not have the change yet."),
                 "Commit the change and push it."),
        _diff("shop", "See what a sync would do.", "Only the replicas line."),
        _sync("shop", _live("shop/deployment.yaml", lambda t: t == _THREE, "The cluster does not run three copies yet."), "Apply it."),
    ],
    ask=("You commit but do not push. What does the reconciler see?", "The old version", ["The new version", "Nothing at all", "Both"],
         "It reads the server."),
)

_WORKER = _deploy("legacy-mailer:1.0.0", 1, "legacy-mailer")

I1 = L(
    "gitops-prune-what-git-removed", "GitOps", "intermediate", "Removed from Git, still running",
    "Delete a retired service from the repository and prune it from the cluster.",
    simple="A normal sync creates and updates. Deleting something needs pruning to be switched on, because deletion is risky.",
    analogy="Taking a dish off the menu does not clear the plates already on the tables.",
    why="Forgotten services cost money and keep old, unpatched code reachable.",
    words=["prune | delete live objects that Git no longer lists", "orphan | something running that nothing describes",
           "git rm | delete a file and record the deletion", "safety default | the careful choice unless you ask"],
    diagram="flowchart LR\n  rm[\"git rm\"] --> push --> sync{\"sync\"}\n  sync -->|without prune| stays[\"still running\"]\n  sync -->|--prune| gone[\"deleted\"]",
    parts=["manifest removal | says it should not exist | it keeps being recreated", "sync | applies changes | cluster stays old",
           "prune | performs the deletion | orphans pile up"],
    failures=["App stays OutOfSync after sync | status says requires pruning | sync with --prune",
              "Something vanished unexpectedly | what did the last commit remove | restore the file and sync",
              "Prune deletes too much | wrong path in the application | check the diff first"],
    real="Always read the diff before pruning; a moved folder can look like everything being deleted.",
    setup=_cluster([("Describe the shop", {"shop/deployment.yaml": _TWO, "shop/legacy-mailer.yaml": _WORKER})],
                   {"shop/deployment.yaml": _TWO, "shop/legacy-mailer.yaml": _WORKER}),
    **_AT,
    steps=[
        task("remove", "Retire the old mailer", "Remove shop/legacy-mailer.yaml from the repository, commit and push.",
             lambda env: ("shop/legacy-mailer.yaml" not in _pushed(env), "The server still lists the old mailer."),
             ["git rm shop/legacy-mailer.yaml", "git commit -m 'Retire the legacy mailer'", "git push"],
             ["git rm, git commit, git push."]),
        step("plain", "Sync without pruning", "See what an ordinary sync does.", "argocd app sync shop", r"argocd\s+app\s+sync\s+shop",
             how="It says the file requires pruning."),
        _get("shop", "status", "Check the status", "Is it in sync?", "Still OutOfSync."),
        _sync("shop", _live("shop/legacy-mailer.yaml", lambda t: t == "", "The old mailer is still running."),
              "Sync again and allow pruning.", title="Prune it", flags=" --prune", sid="prune"),
    ],
    ask=("Why is pruning not the default?", "A mistake in Git would delete running services",
         ["It is slow", "Git cannot delete files", "It needs a reboot"], "Creating by mistake is cheaper to fix than deleting."),
)

_BAD = _deploy("cart:2.4.0", 3)

I2 = L(
    "gitops-roll-back-with-revert", "GitOps", "intermediate", "Roll back a bad release through Git",
    "A new image is failing: undo the commit, push and sync.",
    simple="Rolling back means making Git describe the last good version again, then syncing.",
    analogy="Going back to yesterday's timetable by printing it again, so everyone can see the change.",
    why="A rollback done only in the cluster is overwritten by the next sync and the fault returns.",
    words=["Degraded | running but unhealthy", "revert | a new commit that cancels an old one", "rollback | return to a known good version",
           "audit trail | the record of what happened"],
    diagram="flowchart LR\n  bad[\"commit: 2.4.0\"] --> deg[\"Degraded\"] --> rev[\"git revert\"] --> push --> sync --> ok[\"Healthy\"]",
    parts=["health | shows whether it works | a broken release looks fine", "history | names the change | you guess the old version",
           "revert | restores it in Git | the next sync breaks it again"],
    failures=["Still Degraded after revert | was it pushed and synced | do both", "Revert removes other work | did you revert the right commit | read it with git show",
              "Old version also fails | the cause is elsewhere | check config and dependencies"],
    real="Decide the rollback rule before the release: who may do it, and what signal triggers it.",
    setup=_cluster([("Describe the cart service", {"shop/deployment.yaml": _THREE}),
                    ("Upgrade cart to 2.4.0", {"shop/deployment.yaml": _BAD})], {"shop/deployment.yaml": _BAD}),
    **_AT,
    steps=[
        _get("shop", "status", "Check health", "It is in sync. Is it well?", "Synced, but Degraded."),
        step("log", "Find the release", "Which commit changed it?", "git log --oneline", r"git\s+log", how="The newest commit."),
        task("revert", "Revert and push", "Revert the upgrade commit and publish the revert.",
             _git_has("shop/deployment.yaml", lambda t: "cart:2.3.1" in t, "The server still asks for 2.4.0."),
             ["git revert HEAD", "git push"], ["git revert HEAD, then git push."]),
        _sync("shop", _live("shop/deployment.yaml", lambda t: t == _THREE, "The cluster still runs the bad image."), "Apply the revert."),
        _get("shop", "healthy", "Confirm health", "Both columns matter.", "Synced and Healthy."),
    ],
    ask=("The app is Synced but Degraded. What does that mean?", "The cluster matches Git, and what Git asks for does not work",
         ["Git is unreachable", "The sync failed", "Pruning is needed"], "Sync and health answer different questions."),
)

_APP = "kind: Application\nmetadata:\n  name: shop\nspec:\n  path: shop\n  syncPolicy: {}\n"
_AUTO = ("kind: Application", "metadata:", "  name: shop", "spec:", "  path: shop", "  syncPolicy:", "    automated:",
         "      prune: true", "      selfHeal: true")


def _automated(text: str) -> bool:
    flat = " ".join(text.split())
    return "syncPolicy: automated:" in flat and "selfHeal: true" in flat and "prune: true" in flat


A1 = L(
    "gitops-turn-on-self-heal", "GitOps", "advanced", "Let the cluster repair itself",
    "Switch on automated sync with self-heal, then edit the cluster by hand and watch it return.",
    simple="With automated sync the reconciler applies new commits by itself. Self-heal also undoes hand edits.",
    analogy="A thermostat: you set the number, and it corrects the room whenever it drifts.",
    why="Hand edits during busy days are how clusters end up unlike anything in the repository.",
    words=["automated sync | apply without being asked", "selfHeal | undo changes made in the cluster",
           "drift | live state moving away from Git", "Application | the object that tells the reconciler what to watch"],
    diagram="flowchart LR\n  git --> argo[\"reconciler\"] --> live\n  hand[\"hand edit\"] --> live\n  live -->|drift seen| argo",
    parts=["automated | applies new commits | releases wait for a person", "selfHeal | reverts hand edits | drift stays",
           "prune | removes retired objects | orphans remain"],
    failures=["Emergency edit keeps vanishing | selfHeal is on | make the change in Git",
              "New commit not applied | is automated set on this application | check the pushed manifest",
              "Retired object stays | prune is off | turn it on after reading the diff"],
    real="Teams often automate staging first and keep production manual until the pipeline has earned trust.",
    setup=_cluster([("Describe the shop and its application", {"shop/deployment.yaml": _THREE, "apps/shop.yaml": _APP})],
                   {"shop/deployment.yaml": _deploy("cart:2.3.1", 1)}),
    **_AT,
    steps=[
        _get("shop", "status", "Find the drift", "Somebody changed the cluster by hand.", "OutOfSync."),
        task("policy", "Automate it", "Rewrite apps/shop.yaml with automated sync, prune and selfHeal, then commit and push.",
             every(_git_has("apps/shop.yaml", _automated, "The pushed application has no automated policy with prune and selfHeal."),
                   _live("shop/deployment.yaml", lambda t: t == _THREE, "The cluster has not returned to Git's version.")),
             [*write("apps/shop.yaml", *_AUTO), "git commit -am 'Automate the shop application'", "git push"],
             ["spec.syncPolicy.automated holds prune and selfHeal."]),
        step("break", "Edit the cluster by hand", "Change the live replica count and see what happens.",
             "sed -i 's/replicas: 3/replicas: 9/' /srv/live/shop/deployment.yaml", r"sed\s+.*/srv/live/shop/deployment\.yaml",
             how="The command works."),
        step("healed", "Look again", "Read the live file.", "cat /srv/live/shop/deployment.yaml",
             r"cat\s+/srv/live/shop/deployment\.yaml", how="Back to 3."),
    ],
    ask=("Self-heal is on. How should a scale-up be done?", "Commit the new number to Git",
         ["Edit the cluster twice", "Delete the application", "Restart the cluster"], "Anything else is undone."),
)

_STAGE, _PROD_OLD, _PROD_NEW = _deploy("cart:2.5.0", 1), _deploy("cart:2.3.1", 5), _deploy("cart:2.5.0", 5)

A2 = L(
    "gitops-promote-the-image-not-the-settings", "GitOps", "advanced", "Promote one value between environments",
    "Move the tested image from staging to production without copying staging's small size.",
    simple="Each environment has its own folder. Promotion copies the version that was tested, not every setting.",
    analogy="A play moves from rehearsal room to theatre: same script, different stage.",
    why="Copying a whole staging file into production can quietly shrink production to one copy.",
    words=["environment folder | the manifests of one environment", "promotion | moving a tested version forward",
           "image tag | the version of the software", "setting | a value that belongs to one environment"],
    diagram="flowchart LR\n  s[\"shop-staging: 2.5.0, 1 copy\"] -->|image only| p[\"shop-prod: 2.5.0, 5 copies\"]",
    parts=["staging | proves the version | production is the test", "production folder | keeps its own settings | wrong size or secrets",
           "promotion commit | records the move | nobody knows when it changed"],
    failures=["Production lost capacity | diff the folders | restore replicas, promote only the image",
              "Versions drift for months | compare the image lines | promote regularly", "Promoted untested tag | is it the one staging runs | copy that exact tag"],
    real="Tools such as Kustomize overlays keep shared parts once and differences per environment.",
    setup=_cluster([("Describe both environments", {"shop-staging/deployment.yaml": _STAGE, "shop-prod/deployment.yaml": _PROD_OLD})],
                   {"shop-staging/deployment.yaml": _STAGE, "shop-prod/deployment.yaml": _PROD_OLD}),
    **_AT,
    steps=[
        step("compare", "Compare the environments", "Which lines differ?", "diff shop-staging/deployment.yaml shop-prod/deployment.yaml",
             r"diff\s+shop-staging/deployment\.yaml\s+shop-prod/deployment\.yaml", how="The image and the replica count.", ok_codes=(1,)),
        task("edit", "Promote the image", "Give production the image staging runs. Leave replicas alone.",
             lambda env: (text_of(env, f"{_F}/shop-prod/deployment.yaml") == _PROD_NEW,
                          "Production should run cart:2.5.0 and keep 5 replicas."),
             ["sed -i 's/cart:2.3.1/cart:2.5.0/' shop-prod/deployment.yaml"], ["Change only the tag."]),
        _publish("Promote cart 2.5.0 to production", _git_has("shop-prod/deployment.yaml", lambda t: t == _PROD_NEW, "The server does not have the promotion."),
                 "Commit and push the promotion."),
        _sync("shop-prod", _live("shop-prod/deployment.yaml", lambda t: t == _PROD_NEW, "Production has not been synced."),
              "Sync production only."),
    ],
    ask=("What should be promoted between environments?", "The tested version, leaving each environment's own settings",
         ["The whole staging folder", "The staging database", "Nothing, rebuild it"], "Same artifact, different settings."),
)

_EIGHT = _deploy("cart:2.3.1", 8)

P1 = L(
    "gitops-adopt-an-emergency-change", "GitOps", "production", "Sync would cause the next outage",
    "Someone scaled up by hand during a traffic peak: record it in Git before anything syncs it away.",
    simple="Sometimes the cluster is right and Git is out of date. Then you update Git, not the cluster.",
    analogy="The road crew moved a sign for good reason; update the map before someone moves it back.",
    why="A routine sync would shrink the service while it is still under load.",
    words=["emergency change | made directly, to stop harm", "reconcile | bring the two states together", "adopt | write the live value into Git",
           "freeze | hold syncs while you decide"],
    diagram="flowchart LR\n  live[\"live: 8\"] --> d{\"diff\"}\n  git[\"git: 2\"] --> d --> fix[\"commit 8\"] --> same[\"Synced, nothing restarts\"]",
    parts=["diff | shows the hand change | it is overwritten unseen", "commit | adopts it with a reason | the next sync removes it",
           "review | agrees the new size | emergencies become permanent by accident"],
    failures=["Service slows after a sync | what did the diff show | restore the size, then commit it",
              "Nobody knows who scaled | no record | write the reason in the commit", "Self-heal undoes the fix | it is on | change Git first"],
    real="Follow up after the incident: decide whether 8 is the new normal or a temporary measure with an end date.",
    setup=_cluster([("Describe the cart service", {"shop/deployment.yaml": _TWO})], {"shop/deployment.yaml": _EIGHT}),
    **_AT,
    steps=[
        _get("shop", "status", "Check the status", "Do not sync yet.", "OutOfSync."),
        _diff("shop", "Which way does the difference go?", "Live has 8, Git asks for 2."),
        task("adopt", "Put the live size in Git", "Set replicas to 8 in the repository, commit with the reason, and push.",
             every(_git_has("shop/deployment.yaml", lambda t: t == _EIGHT, "Git on the server does not ask for 8 yet."),
                   _live("shop/deployment.yaml", lambda t: t == _EIGHT, "The live service was shrunk; it must stay at 8.")),
             ["sed -i 's/replicas: 2/replicas: 8/' shop/deployment.yaml", "git commit -am 'Keep cart at 8 for the traffic peak'", "git push"],
             ["sed, commit, push. Do not sync before that."]),
        step("clean", "Confirm there is no difference", "A sync is now harmless.", "argocd app diff shop", r"argocd\s+app\s+diff\s+shop",
             how="No output."),
    ],
    ask=("When is it right to change Git to match the cluster?", "When the live change was deliberate and correct",
         ["Always", "Never", "Whenever sync is slow"], "Drift must be judged, then recorded or reverted."),
)

_PLAIN = "kind: Secret\nmetadata:\n  name: cart-db\nstringData:\n  password: s3cret-cart\n"
_EXTERNAL = ("kind: ExternalSecret", "metadata:", "  name: cart-db", "spec:", "  target: cart-db", "  remoteRef:", "    key: shop/cart-db")


def _is_reference(text: str) -> bool:
    flat = " ".join(text.split())
    return "kind: ExternalSecret" in flat and "remoteRef: key: shop/cart-db" in flat and "s3cret" not in flat


P2 = L(
    "gitops-keep-secrets-out-of-the-fleet-repo", "GitOps", "production", "A password in the fleet repository",
    "Replace a committed secret with a reference to a secret store.",
    simple="Git holds a pointer saying where the secret is. A controller in the cluster fetches the value.",
    analogy="A cloakroom ticket instead of carrying the coat around.",
    why="Everyone who can read the repository, and every copy of it, has the password.",
    words=["ExternalSecret | a reference the cluster resolves", "secret store | the guarded place values live", "remoteRef | which entry to fetch",
           "rotation | replacing the value"],
    diagram="flowchart LR\n  git[\"Git: reference\"] --> ctl[\"controller\"]\n  store[\"secret store: value\"] --> ctl --> sec[\"Secret in cluster\"]",
    parts=["reference | safe to commit | the value is committed", "controller | fetches the value | pods wait for a secret",
           "store | guards and audits | no record of who read it"],
    failures=["Pod cannot start | does the key exist in the store | create it and check the name",
              "Old password still works | history still has it | rotate it", "Value back in Git | copied during debugging | scan pushes for secrets"],
    real="External Secrets, Sealed Secrets and SOPS are the common answers; all still need rotation of anything leaked.",
    setup=_cluster([("Describe the cart database", {"shop/secret.yaml": _PLAIN})], {"shop/secret.yaml": _PLAIN}),
    **_AT,
    steps=[
        step("read", "Read what is committed", "What can any reader see?", "cat shop/secret.yaml", r"cat\s+shop/secret\.yaml",
             how="The password itself."),
        task("replace", "Commit a reference instead", "Rewrite shop/secret.yaml as an ExternalSecret named cart-db with remoteRef key shop/cart-db, commit and push.",
             _git_has("shop/secret.yaml", _is_reference, "The pushed file is not a reference to shop/cart-db."),
             [*write("shop/secret.yaml", *_EXTERNAL), "git commit -am 'Fetch the cart password from the store'", "git push"],
             ["kind: ExternalSecret, spec.target and spec.remoteRef.key."]),
        _sync("shop", _live("shop/secret.yaml", _is_reference, "The cluster still has the plain secret manifest."), "Apply it."),
        step("history", "Remember the history", "The old value is still in an earlier commit.", "git show HEAD~1:shop/secret.yaml",
             r"git\s+show\s+HEAD~1:shop/secret\.yaml", how="So the password must also be rotated."),
    ],
    ask=("The secret file is now a reference. Is the old password safe?", "No, it is in history and must be rotated",
         ["Yes, the file changed", "Yes, after a sync", "Only the tag matters"], "Removing does not erase."),
)

LESSONS: tuple = (B1, B2, I1, I2, A1, A2, P1, P2)
ANSWER_ONLY: tuple = ()
