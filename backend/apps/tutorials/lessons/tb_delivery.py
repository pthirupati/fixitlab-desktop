"""Track lessons: Ansible, DevOps, DevSecOps, GitOps and Git."""
from __future__ import annotations

from apps.labs.provisioner.simulation.git_state import GitSimState, seed_repo
from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile

from ._kit import cat, data, doc, files, has, lesson, run, task, write
from .track_kit import after
from .util import all_tasks, engine_task, mode, no_setup, text_of

# --------------------------------------------------------------------------- Ansible
_CTL = (("control-node", "ans-terminal-check-diff-fix-drift"),)
_HOSTS = ("web01", "web02", "web03")


def _play(env, name: str) -> dict:
    """The first play of a playbook on the control node, or nothing."""
    import yaml

    output, code = env.consoles["control-node"].run(f"cat {name}")
    try:
        loaded = yaml.safe_load(output) if code == 0 else None
    except yaml.YAMLError:
        return {}
    return loaded[0] if isinstance(loaded, list) and loaded and isinstance(loaded[0], dict) else {}


def _on_hosts(path: str, expected: str, why: str, restarted: str = ""):
    def check(env):
        from apps.vmware_sim import awx_world

        state = env.consoles["control-node"].state()
        for host in _HOSTS:
            if expected not in awx_world.conf(state, host, path):
                return False, why
            if restarted and not awx_world.svc_current(state, host, restarted, path):
                return False, f"{restarted} on {host} is still running with the old file."
        return True, ""
    return check


_HANDLER_PLAY = ("- hosts: webservers", "  become: true", "  tasks:", "    - name: Turn X11 forwarding off",
                 "      ansible.builtin.lineinfile:", "        path: /etc/ssh/sshd_config", '        regexp: "^#?X11Forwarding"',
                 "        line: X11Forwarding no", "      notify: Restart sshd", "  handlers:", "    - name: Restart sshd",
                 "      ansible.builtin.service:", "        name: sshd", "        state: restarted")

ANS_ADVANCED = lesson(
    "ansible-handlers", "Ansible", "advanced", "Restart only when something changed",
    "Edit one setting on every web server and restart the service through a handler.",
    simple="A handler is a task that runs at the end of the play, and only if a task that notified it made a change.",
    analogy="You only restart the dishwasher if you actually loaded something.",
    why="Restarting on every run causes outages; never restarting leaves the old configuration running.",
    words={"lineinfile": "manage one line of a file", "notify": "ask a handler to run", "handler": "a task run on change", "idempotent": "safe to repeat"},
    diagram="flowchart LR\n  t[\"lineinfile\"] -->|changed| n[\"notify\"] --> h[\"handler: restart sshd\"]\n  t -->|ok| skip[\"no restart\"]",
    parts=[("task", "sets the line", "nothing changes"), ("notify", "links task to handler", "stale service"), ("handler", "restarts once", "new file never loaded")],
    failures=[("Handler never runs", "did the task report changed?", "names in notify and handler must match"), ("Restart on every run", "the task is not idempotent", "use a state-checking module"),
              ("Play failed before handlers", "read the failed task", "use force_handlers or fix the task")],
    real="Validate a config (sshd -t) before restarting a remote access service.",
    consoles=_CTL,
    steps=[
        cat("baseline_sshd.yml", "An existing play with a handler, to copy the shape from.", "Read an example"),
        task("write", "Write the play", "Create x11.yml: set X11Forwarding no in /etc/ssh/sshd_config on webservers and notify a restart handler.",
             lambda env: (bool(_play(env, "x11.yml").get("handlers")) and "notify" in str(_play(env, "x11.yml").get("tasks")),
                          "x11.yml needs a task with notify and a matching handler."),
             write("x11.yml", *_HANDLER_PLAY), ["Write it line by line with echo and >>.", "ansible.builtin.lineinfile with regexp and line."]),
        run("check", "Preview", "See the change without making it.", ["ansible-playbook x11.yml --check --diff"], [r"ansible-playbook\s+x11\.yml\s+.*--check"],
            how="One added line per host."),
        task("apply", "Apply", "Run it for real.", _on_hosts("/etc/ssh/sshd_config", "X11Forwarding no", "Not every web server has the line yet.", "sshd"),
             ["ansible-playbook x11.yml"], ["Run without --check."]),
        run("again", "Run it again", "A second run changes nothing and restarts nothing.", ["ansible-playbook x11.yml"], [r"ansible-playbook\s+x11\.yml"],
            how="changed=0."),
    ],
    ask=("Three tasks notify the same handler and all change. How often does it run?", "Once, at the end of the play", ["Three times", "Before each task", "Never"],
         "Handlers are deduplicated."),
)

_ROLL = ("- hosts: webservers", "  become: true", "  serial: 1", "  max_fail_percentage: 0", "  tasks:", "    - name: Publish the release banner",
         "      ansible.builtin.copy:", "        dest: /etc/motd", '        content: "release 2"')

ANS_PRODUCTION = lesson(
    "ansible-rolling-release", "Ansible", "production", "Roll out one host at a time",
    "Limit the blast radius with serial and prove the plan before running it.",
    simple="serial makes Ansible finish a small batch of hosts before starting the next, and a failure stops the rest.",
    analogy="Changing one wheel at a time.",
    why="A bad release applied to every server at once takes the whole service down.",
    words={"serial": "hosts per batch", "max_fail_percentage": "how many failures stop the play", "syntax check": "parse without running", "change window": "agreed time for changes"},
    diagram="flowchart LR\n  syn[\"--syntax-check\"] --> chk[\"--check --diff\"] --> b1[\"web01\"] --> ok{\"healthy?\"}\n  ok -->|yes| b2[\"web02\"] --> b3[\"web03\"]\n  ok -->|no| stop[\"stop\"]",
    parts=[("serial", "batching", "all hosts change at once"), ("health gate", "detects a bad release", "failure spreads"), ("check mode", "preview", "surprises")],
    failures=[("All hosts changed at once", "no serial", "add serial: 1"), ("Play continued after a failure", "failure limit", "max_fail_percentage: 0"), ("Syntax error", "--syntax-check", "fix indentation")],
    real="Attach the check output to the change ticket and agree the rollback before starting.",
    consoles=_CTL,
    steps=[
        task("write", "Write the rolling play", "Create release.yml: webservers, become, serial 1, max_fail_percentage 0, copy 'release 2' to /etc/motd.",
             lambda env: (_play(env, "release.yml").get("serial") == 1 and _play(env, "release.yml").get("max_fail_percentage") == 0,
                          "release.yml needs serial: 1 and max_fail_percentage: 0."), write("release.yml", *_ROLL), ["serial: 1 is a play keyword, not a task."]),
        run("syntax", "Check syntax", "Parse it first.", ["ansible-playbook release.yml --syntax-check"], [r"ansible-playbook\s+release\.yml\s+--syntax"], how="No errors."),
        run("preview", "Preview", "Show the difference.", ["ansible-playbook release.yml --check --diff"], [r"ansible-playbook\s+release\.yml\s+--check"], how="Nothing is changed yet."),
        task("apply", "Release", "Run it.", _on_hosts("/etc/motd", "release 2", "Not every web server shows release 2."), ["ansible-playbook release.yml"],
             ["Run without --check."]),
    ],
    ask=("With serial: 1 and the first host failing, what happens to the others?", "They are not touched", ["They run anyway", "They are rebooted", "They roll back"],
         "The play stops after the failed batch."),
)

# --------------------------------------------------------------------------- DevOps
_WF = ".github/workflows/"
_CI = (("cicd", "devops-ci-pipeline-cache-poisoned"),)

DEVOPS_BEGINNER = lesson(
    "devops-read-a-pipeline", "DevOps", "beginner", "Read a pipeline run",
    "Follow a failing build to a stale cache and fix the cache key.",
    simple="A pipeline runs your build and tests on every change. A cache reuses downloads, and its key decides when.",
    analogy="Reheating yesterday's meal: fine until the recipe changed.",
    why="Reading run logs is the first skill of delivery work.",
    words={"run": "one execution of the pipeline", "job": "steps on one machine", "cache key": "name under which files are reused", "lock file": "exact dependency versions"},
    diagram="flowchart LR\n  push[\"commit\"] --> ci[\"ci.yml\"] --> cache[\"restore by key\"] --> test[\"npm test\"] --> pkg[\"package image\"] --> reg[\"registry\"]",
    parts=[("trigger", "starts the run", "nothing is tested"), ("cache", "saves time", "stale files"), ("tests", "guard the package", "broken images ship")],
    failures=[("Cannot find module", "was the cache restored from an old key?", "include the lock file hash in the key"), ("Cache never hits", "key changes every run", "hash only the lock file"),
              ("Package skipped", "tests failed", "fix the tests first")],
    real="Put a hash of the lock file in every dependency cache key.",
    consoles=_CI, cwd="/root/repo",
    steps=[
        run("runs", "List runs", "What happened lately?", ["pipeline runs"], [r"pipeline\s+runs"], how="The newest failed."),
        run("log", "Read the log", "Find the first error.", ["pipeline log ci.yml"], [r"pipeline\s+log"], how="Note the line about the cache."),
        task("key", "Fix the key", "Add the lock file hash to the key and save: saving commits and runs again.", all_tasks("cicd"),
             [f"sed -i \"s|-node-modules$|-node-modules-\\${{{{ hashFiles('**/package-lock.json') }}}}|\" {_WF}ci.yml"],
             ["hashFiles('**/package-lock.json') inside ${{ }}."]),
        run("again", "Check the new run", "It should be green.", ["pipeline runs"], [r"pipeline\s+runs"], how="success."),
    ],
    ask=("Why did a new dependency not get installed?", "The old cache was restored under an unchanged key", ["npm was removed", "The runner is too old", "Tests install it"],
         "The key did not depend on the lock file."),
)

DEVOPS_ADVANCED = lesson(
    "devops-immutable-image-tags", "DevOps", "advanced", "Deploy exactly what you built",
    "Make the deploy step use the tag the build step pushed.",
    simple="Tag each image with the commit that produced it, and deploy that tag.",
    analogy="A parcel tracking number: the same number at dispatch and delivery.",
    why="If build and deploy name images differently, you deploy nothing or the wrong thing.",
    words={"tag": "a name for an image", "github.sha": "the commit being built", "rollout": "replacing running pods", "registry": "image store"},
    diagram="flowchart LR\n  build[\"build job: push app:SHA\"] --> reg[\"registry\"]\n  reg --> deploy[\"deploy job: set image app:SHA\"] --> k8s[\"production pods\"]",
    parts=[("build job", "creates the image", "nothing to deploy"), ("deploy job", "updates the cluster", "old version stays"), ("rollout status", "waits for health", "false success")],
    failures=[("ImagePullBackOff", "compare pushed and deployed tags", "use one expression"), ("Rollout deadline exceeded", "kubectl describe pod", "fix image or probe"),
              ("latest drifts", "a moving tag", "deploy by SHA or digest")],
    real="Promote the same image between environments; do not rebuild it.",
    consoles=(("cicd", "devops-ci-pipeline-bad-image-tag"),), cwd="/root/repo",
    steps=[
        run("log", "Read the failure", "Which tag was requested?", ["pipeline log deploy.yml"], [r"pipeline\s+log"], how="It differs from the one pushed."),
        cat(f"{_WF}deploy.yml", "Compare tags: in build with args in deploy.", "Read the workflow"),
        task("tag", "Use one tag", "Deploy ${{ github.sha }}.", all_tasks("cicd"),
             [f"sed -i 's/github.ref_name }}}}-${{{{ github.run_number/github.sha/' {_WF}deploy.yml"], ["The build job uses github.sha."]),
        run("again", "Verify", "The run is green.", ["pipeline runs"], [r"pipeline\s+runs"], how="success."),
    ],
    ask=("Why deploy by commit SHA rather than latest?", "You know exactly which code is running", ["It is shorter", "latest is not allowed", "It builds faster"],
         "It also makes rollback exact."),
)


def _release_setup(env):
    s = env.state
    mkdir(s, "/srv/shop/releases/v1")
    mkdir(s, "/srv/shop/releases/v2")
    mkfile(s, "/srv/shop/releases/v1/health", "ok\n")
    mkfile(s, "/srv/shop/releases/v2/health", "fail: database migration missing\n")
    mkfile(s, "/srv/shop/current", "v2\n")
    mkfile(s, "/srv/shop/previous", "v1\n")


DEVOPS_PRODUCTION = lesson(
    "devops-release-rollback", "DevOps", "production", "Roll back first, investigate second",
    "A release failed its health check: return to the last good version and record it.",
    simple="Every release needs a tested way back to the previous one.",
    analogy="Leaving the old bridge standing until the new one is proven.",
    why="Restoring service quickly matters more than explaining the fault while users wait.",
    words={"release": "a deployable version", "health check": "a test that the app works", "rollback": "return to the previous release", "postmortem": "blameless write-up"},
    diagram="flowchart LR\n  dep[\"deploy v2\"] --> hc{\"health check\"}\n  hc -->|ok| keep[\"keep\"]\n  hc -->|fail| rb[\"point current to v1\"] --> note[\"record and investigate\"]",
    parts=[("versioned releases", "old ones stay available", "nothing to return to"), ("health check", "objective signal", "users are the monitor"), ("incident note", "shared memory", "it happens again")],
    failures=[("Rollback does not help", "was the database changed?", "make migrations backward compatible"), ("Health is ok but users fail", "the check is too shallow", "test a real request"),
              ("No one knows what runs", "read current", "record every deploy")],
    real="Practise rollback regularly; an untested rollback is a hope.",
    setup=_release_setup, cwd="/srv/shop",
    steps=[
        run("look", "What is live?", "Read the pointer and both health files.", ["cat current previous", "cat releases/v2/health releases/v1/health"],
            [r"cat\s+current", r"cat\s+releases"], how="v2 is live and failing."),
        task("rollback", "Roll back", "Point current at v1.", has("/srv/shop/current", r"^v1$", why="current should name v1."),
             ["echo v1 > current"], ["The previous file names the last good one."]),
        run("verify", "Verify", "Check the health of what is live now.", ["cat releases/$(cat current)/health"], [r"cat\s+releases/"], how="ok."),
        task("record", "Record it", "Write incident.txt naming the bad release, the action and the cause.",
             after(has("/srv/shop/incident.txt", r"v2", r"(?i)roll", r"(?i)migration", why="incident.txt needs v2, the rollback and the migration cause."),
                   (r"cat\b.*health", "a read of the health files")),
             ["echo 'v2 failed health: migration missing. Rolled back to v1.' > incident.txt"], ["One honest sentence is enough."]),
    ],
    ask=("Production is down after a release. What first?", "Restore the last good version", ["Find the root cause", "Write the postmortem", "Add more servers"],
         "Restore service, then investigate."),
)

# --------------------------------------------------------------------------- DevSecOps
_APP = "/srv/ds"

DSO_BEGINNER = lesson(
    "devsecops-ignore-secrets", "DevSecOps", "beginner", "Keep secrets out of the repository",
    "Stop an environment file from being committed and publish a safe example.",
    simple="Anything committed to Git stays in its history. Secrets belong outside it.",
    analogy="Do not photocopy your house key into the company archive.",
    why="Leaked repository credentials are a common way into systems.",
    words={".gitignore": "files Git must not track", "secret": "password, token or key", "example file": "names without values", "rotate": "replace a leaked secret"},
    diagram="flowchart LR\n  env[\".env (real values)\"] -. ignored .-x repo[\"repository\"]\n  ex[\".env.example (names)\"] --> repo\n  vault[\"secret store\"] --> run[\"running app\"]",
    parts=[("ignore rule", "blocks accidents", "secrets committed"), ("example file", "documents settings", "new people guess"), ("secret store", "holds values", "values copied around")],
    failures=[("Already committed", "git log", "rotate the secret; ignoring does not erase history"), ("Still shown as untracked", "pattern does not match", "check the name"),
              ("Readable by all", "ls -l", "chmod 600")],
    real="Turn on secret scanning on the server as well, so a mistake is blocked at push.",
    setup=files(_APP, __env="DB_PASS" "WORD=S3cret-demo-only\n", app__py="import os\n"), cwd=_APP,
    steps=[
        run("look", "Look", "What would be committed?", ["ls -la", "cat .env"], [r"ls\b", r"cat\s+\.env"], how="A password in a plain file."),
        task("ignore", "Ignore it", "Add .env to .gitignore.", has(f"{_APP}/.gitignore", r"^\.env$", why=".gitignore needs a line .env"), ["echo .env > .gitignore"], ["One line."]),
        task("example", "Publish the names only", "Create .env.example with DB_PASSWORD= and no value.",
             has(f"{_APP}/.env.example", r"^DB_PASSWORD=$", why=".env.example should be exactly DB_PASSWORD= with no value."), ["echo DB_PASSWORD= > .env.example"], ["Nothing after =."]),
        task("protect", "Restrict the real file", "Only the owner may read .env.",
             lambda env: (mode(env, f"{_APP}/.env") == "600", ".env should be mode 600."), ["chmod 600 .env"], ["chmod 600"]),
    ],
    ask=("A token was pushed an hour ago. First action?", "Revoke and replace it", ["Delete the file", "Add it to .gitignore", "Rename the repo"],
         "Assume it has been copied."),
)

_SHA_APP = "console.log('release')\n"


def _artifact_setup(env):
    import hashlib

    good = hashlib.sha256(_SHA_APP.encode()).hexdigest()
    bad = hashlib.sha256(b"tampered").hexdigest()
    files(_APP, app__js=_SHA_APP, tool__tgz="altered download\n", SHA256SUMS=f"{good}  app.js\n{bad}  tool.tgz\n",
          Dockerfile="FROM node:latest\nCOPY . .\n")(env)


DSO_ADVANCED = lesson(
    "devsecops-verify-supply-chain", "DevSecOps", "advanced", "Verify what you download and build on",
    "Check artifact hashes and pin the base image by digest.",
    simple="Check that a downloaded file has the fingerprint its publisher announced, and name base images by content, not by label.",
    analogy="Checking the seal on a medicine bottle.",
    why="Attackers target the dependencies and images that many builds trust.",
    words={"checksum": "fingerprint of a file", "digest": "content address of an image", "provenance": "where and how it was built", "SBOM": "list of components"},
    diagram="flowchart LR\n  pub[\"publisher: SHA256SUMS\"] --> v{\"sha256sum, compare\"}\n  dl[\"download\"] --> v -->|ok| build[\"build\"] --> img[\"image@sha256\"]\n  v -->|fail| stop[\"reject\"]",
    parts=[("checksum file", "expected values", "nothing to compare"), ("verification", "detects change", "tampering passes"), ("digest pin", "same base every build", "latest changes under you")],
    failures=[("FAILED line", "download again from the official source", "do not use the file"), ("Works today, breaks tomorrow", "floating tag", "pin a digest"), ("No such file", "wrong directory", "run next to the files")],
    real="Prefer signed artifacts: a checksum from the same compromised server proves little.",
    setup=_artifact_setup, cwd=_APP,
    steps=[
        run("verify", "Verify the downloads", "Fingerprint each file and compare with the published list.", ["sha256sum app.js tool.tgz", "cat SHA256SUMS"],
            [r"sha256sum\s+app\.js", r"cat\s+SHA256SUMS"], how="app.js matches; tool.tgz does not."),
        task("reject", "Remove the bad file", "Delete the file whose hash does not match.",
             lambda env: (text_of(env, f"{_APP}/tool.tgz") is None and text_of(env, f"{_APP}/app.js") is not None, "Remove tool.tgz and keep app.js."),
             ["rm tool.tgz"], ["Only the failing one."]),
        task("pin", "Pin the base image", "Replace node:latest with a version and a sha256 digest.",
             has(f"{_APP}/Dockerfile", r"^FROM node:\d+[\w.-]*@sha256:[0-9a-f]{64}$", why="Use FROM node:<version>@sha256:<64 hex characters>."),
             ["sed -i 's/FROM node:latest/FROM node:22-alpine@sha256:" + "0123456789abcdef" * 4 + "/' Dockerfile"],
             ["FROM image:tag@sha256:...", "In real work copy the digest from your registry; here any 64 hex characters stand in."]),
        run("check", "Read the Dockerfile", "The build input is now fixed.", ["cat Dockerfile"], [r"cat\s+Dockerfile"], how="Version and digest."),
    ],
    ask=("What does a digest pin guarantee?", "The exact same image content", ["The image has no bugs", "Automatic updates", "Smaller size"],
         "Updating it then becomes a reviewed change."),
)

_POLICY = {"block_severity": ["critical"], "require_signature": False, "require_sbom": False, "exceptions": [{"id": "DEMO-1", "expires": ""}]}


def _gate_ok(d):
    return (set(d["block_severity"]) >= {"critical", "high"} and d["require_signature"] is True and d["require_sbom"] is True
            and all(x["expires"][:4].isdigit() for x in d["exceptions"]))


DSO_PRODUCTION = lesson(
    "devsecops-release-policy", "DevSecOps", "production", "A release gate that means something",
    "Turn a permissive policy into one that blocks risk and lets exceptions expire.",
    simple="A policy file states what may be deployed. The pipeline or cluster enforces it for every release.",
    analogy="Airport security: the same rules for every bag, with rare, dated exceptions.",
    why="Reviews by memory are inconsistent; permanent exceptions become permanent holes.",
    words={"gate": "a step that can stop a release", "signature": "proof of who built it", "SBOM": "component inventory", "exception": "a risk accepted for a time"},
    diagram="flowchart LR\n  build --> sbom[\"SBOM\"] --> scan[\"vulnerability scan\"] --> sign[\"sign\"] --> gate{\"policy\"}\n  gate -->|pass| deploy\n  gate -->|fail| fix",
    parts=[("policy file", "reviewable rules", "tribal knowledge"), ("enforcement point", "applies them", "advice that is ignored"), ("expiry", "forces review", "risk forgotten")],
    failures=[("Everything passes", "read the policy", "block high and critical"), ("Teams bypass the gate", "too noisy", "tune and offer dated exceptions"), ("Unsigned image deployed", "no admission check", "enforce in the cluster too")],
    real="Start a new gate in report-only mode, fix the findings, then make it blocking.",
    setup=files(_APP, policy__json='{"block_severity": ["critical"], "require_signature": false, "require_sbom": false, "exceptions": [{"id": "DEMO-1", "expires": ""}]}\n'), cwd=_APP,
    steps=[
        cat("policy.json", "Little is blocked and the exception never ends.", "Read the policy"),
        task("policy", "Tighten it", "Block critical and high, require signature and SBOM, and give the exception an expiry date.",
             doc(f"{_APP}/policy.json", _gate_ok, "Need critical and high blocked, both requirements true and a dated exception."),
             ['echo \'{"block_severity": ["critical", "high"], "require_signature": true, "require_sbom": true, "exceptions": [{"id": "DEMO-1", "expires": "2027-03-31"}]}\' > policy.json'],
             ["JSON booleans are true and false."]),
        run("check", "Read it back", "Confirm valid JSON.", ["cat policy.json"], [r"cat\s+policy\.json"], how="Reviewable in Git."),
        task("owner", "Record ownership", "Write owner.txt naming who reviews exceptions.",
             has(f"{_APP}/owner.txt", r"(?i)security", why="owner.txt should name the reviewing team (security)."), ["echo 'security team reviews exceptions monthly' > owner.txt"], ["Name the team."]),
    ],
    ask=("Why must exceptions expire?", "So the risk is looked at again", ["JSON requires it", "Scanners delete them", "To speed builds"], "Accepted risk changes over time."),
)

# --------------------------------------------------------------------------- GitOps
_GOPS = "In GitOps you change Git; a controller makes the cluster match."

GITOPS_BEGINNER = lesson(
    "gitops-git-is-the-source", "GitOps", "beginner", "Git describes the cluster",
    "Fix a namespace typo in an overlay and watch the controller apply it.",
    simple=_GOPS, analogy="A thermostat: you set the wanted value and it acts.",
    why="The repository becomes the record of what runs and who changed it.",
    words={"Application": "what the controller watches", "sync": "make the cluster match Git", "overlay": "environment specific changes", "drift": "cluster differs from Git"},
    diagram="flowchart LR\n  git[\"Git: base and overlays\"] --> argo[\"Argo CD\"] -->|apply| k8s[\"namespace staging\"]\n  k8s -. status .-> argo",
    parts=[("repository", "desired state", "no source of truth"), ("controller", "applies and compares", "nothing happens"), ("overlay", "per environment values", "copied manifests")],
    failures=[("namespaces not found", "read the kustomization", "fix the spelling"), ("Still failing after commit", "read the sync history", "check the path watched"), ("Manual change vanished", "self-heal", "change Git")],
    real="Review manifests like code; a merge is a deployment.",
    consoles=(("cicd", "gitops-kustomize-namespace-mismatch"),), cwd="/root/repo",
    steps=[
        cat("overlays/staging/kustomization.yaml", "Read the namespace carefully.", "Read the overlay"),
        task("fix", "Fix it in Git", "Correct the namespace and save, which commits.", all_tasks("cicd"),
             ["sed -i 's/namespace: stagng/namespace: staging/' overlays/staging/kustomization.yaml"], ["One letter is missing."]),
        run("history", "Read the history", "See the sync.", ["argocd history payments-staging"], [r"argocd\s+history"], how="The newest entry carries your change."),
        run("runs", "Read it again", "Confirm the file.", ["grep namespace overlays/staging/kustomization.yaml"], [r"grep\s+namespace"], how="staging."),
    ],
    ask=("How do you change what runs in GitOps?", "Commit to Git", ["kubectl edit", "SSH to a node", "Restart the controller"], "The controller applies Git."),
)

GITOPS_INTERMEDIATE = lesson(
    "gitops-promote-a-version", "GitOps", "intermediate", "Promote staging to production",
    "Move the tested image tag to production and sync it deliberately.",
    simple="Promotion means writing the version proven in one environment into the next one's files.",
    analogy="Releasing the recipe tried in the test kitchen.",
    why="Production should receive exactly what was tested.",
    words={"promotion": "moving a version onward", "manual sync": "a person applies it", "newTag": "image version in kustomize", "diff": "what will change"},
    diagram="flowchart LR\n  st[\"staging overlay: 2.5.0\"] --> pr[\"commit to prod overlay\"] --> diff[\"argocd app diff\"] --> sync[\"argocd app sync\"] --> prod[\"checkout-prod\"]",
    parts=[("environment overlays", "separate settings", "one change hits all"), ("diff", "preview", "surprises"), ("sync", "apply", "Git and cluster differ")],
    failures=[("OutOfSync after commit", "prod has no auto-sync", "diff then sync"), ("Wrong version", "read the staging overlay", "copy the exact tag"), ("Prod resized", "copied the whole file", "change only the tag")],
    real="Never promote a release candidate or latest.",
    consoles=(("cicd", "gitops-promote-staging-to-prod"),), cwd="/root/repo",
    steps=[
        run("compare", "Compare", "Read both environments.", ["grep newTag environments/staging/kustomization.yaml environments/prod/kustomization.yaml"],
            [r"grep\s+newTag"], how="Staging runs 2.5.0."),
        task("commit", "Promote the tag", "Set prod to the version in staging.", engine_task("cicd", "overlay-promoted"),
             ["sed -i 's/newTag: 2.4.1/newTag: 2.5.0/' environments/prod/kustomization.yaml"], ["Change one line."]),
        run("diff", "Preview", "What would the sync change?", ["argocd app diff checkout-prod"], [r"argocd\s+app\s+diff"], how="Only the image."),
        task("sync", "Sync production", "Apply it.", all_tasks("cicd"), ["argocd app sync checkout-prod"], ["argocd app sync NAME"]),
    ],
    ask=("Why diff before syncing production?", "To see exactly what will change", ["To build the image", "To commit", "To restart Git"], "The preview is your last check."),
)

GITOPS_PRODUCTION = lesson(
    "gitops-failed-presync-hook", "GitOps", "production", "A migration hook blocks the release",
    "Read a failed sync, fix the hook in Git and keep the database step.",
    simple="A PreSync hook is a job, often a database migration, that must succeed before new pods are deployed.",
    analogy="Laying the track before the train departs.",
    why="Skipping the hook deploys code against a schema that does not exist.",
    words={"hook": "a job run around a sync", "PreSync": "before the apply", "migration": "a schema change", "secretKeyRef": "reads a value from a Secret"},
    diagram="sequenceDiagram\n  Git->>Argo: new release\n  Argo->>Job: PreSync migrate\n  Job->>DB: schema change\n  Job-->>Argo: success\n  Argo->>Cluster: deploy new pods",
    parts=[("hook job", "prepares the database", "new code crashes"), ("secret reference", "credentials", "job cannot start"), ("sync status", "reports failure", "nobody notices")],
    failures=[("secret not found", "compare the name in the job with the cluster", "fix the reference in Git"), ("Job keeps old result", "hook delete policy", "recreate it on each sync"), ("Tempted to skip the hook", "the app needs the schema", "fix it instead")],
    real="Keep migrations backward compatible so the old version still works if you roll back.",
    consoles=(("cicd", "gitops-argocd-sync-hook-failed"),), cwd="/root/repo",
    steps=[
        run("history", "Read the failure", "Show the application history.", ["argocd history orders-api"], [r"argocd\s+history"], how="Read the message."),
        cat("apps/orders-api/migrate-job.yaml", "Compare the secret name with the error.", "Read the hook"),
        task("fix", "Fix the reference", "The Secret is orders-db-credentials.", all_tasks("cicd"),
             ["sed -i 's/name: orders-db-credential$/name: orders-db-credentials/' apps/orders-api/migrate-job.yaml"], ["A plural is missing."]),
        run("after", "Confirm", "Read the history again.", ["argocd history orders-api"], [r"argocd\s+history"], how="Succeeded."),
    ],
    ask=("Why not delete the hook to get the release out?", "The new version needs the migrated schema", ["Hooks cannot be deleted", "Argo would stop", "It is slower"],
         "You would trade a failed sync for a broken service."),
)

# --------------------------------------------------------------------------- Git
_REPO = "/srv/shop"


def _git(env) -> GitSimState:
    if getattr(env.state, "git", None) is None:
        env.state.git = GitSimState()
    return env.state.git


def _repo(env):
    return _git(env).repos.get(_REPO)


def _messages(env, branch: str = "main") -> list[str]:
    repo = _repo(env)
    return [c["message"] for c in repo.commits(branch)] if repo else []


def _rebase_setup(env):
    seed_repo(_git(env), env.state, _REPO, {}, history=[("Add service", {"app.py": "print('shop')\n"}), ("Add readme", {"README.md": "Shop\n"})])


def _feature_first(env):
    return "Add health endpoint" in _messages(env, "feature/health"), "Commit health.py on branch feature/health."


def _rebased(env):
    msgs = _messages(env, "feature/health")
    ok = "Add licence" in msgs and "Add health endpoint" in msgs and msgs.index("Add health endpoint") > msgs.index("Add licence")
    return ok, "feature/health should sit on top of the new main commit."


def _merged_tagged(env):
    repo = _repo(env)
    ok = "Add health endpoint" in _messages(env) and "v1.1" in repo.tags
    return ok, "main needs the feature and a tag v1.1."


GIT_ADVANCED = lesson(
    "git-rebase-and-tag", "Git", "advanced", "Rebase, fast-forward and tag a release",
    "Bring a feature branch up to date, merge it in a straight line and tag it.",
    simple="Rebase replays your commits on top of the latest main, as if you had started from there.",
    analogy="Re-applying your sticky notes to the newest copy of the document.",
    why="A linear history is easier to read and to bisect.",
    words={"rebase": "replay commits on a new base", "fast-forward": "move the pointer, no merge commit", "tag": "a permanent name for a commit", "HEAD": "where you are"},
    diagram="gitGraph\n  commit\n  branch feature\n  commit\n  checkout main\n  commit\n  checkout feature\n  commit id: \"rebased\"",
    parts=[("feature branch", "isolates work", "half-done code on main"), ("rebase", "updates the base", "surprise conflicts at merge"), ("tag", "marks the release", "no way to name what shipped")],
    failures=[("Rebase conflicts", "git status", "edit, add, git rebase --continue"), ("Colleague's branch broken", "you rebased shared history", "rebase only unshared commits"), ("Tag on wrong commit", "git log", "delete and tag again before publishing")],
    real="Protect main, and never force-push a branch others build on.",
    setup=_rebase_setup, cwd=_REPO,
    steps=[
        task("feature", "Work on a branch", "Create feature/health, add health.py and commit 'Add health endpoint'.", _feature_first,
             ["git switch -c feature/health", "echo 'print(1)' > health.py", "git add health.py", "git commit -m 'Add health endpoint'"], ["git switch -c name"]),
        run("main", "Meanwhile on main", "Someone adds a licence.", ["git switch main", "echo MIT > LICENSE", "git add LICENSE", "git commit -m 'Add licence'"],
            [r"git\s+switch\s+main", r"echo\s+", r"git\s+add", r"git\s+commit"], how="The branches have diverged."),
        task("rebase", "Rebase the feature", "Put your commit on top of main.", _rebased, ["git switch feature/health", "git rebase main"], ["git rebase main while on the feature branch."]),
        task("release", "Merge and tag", "Merge into main and tag v1.1.", _merged_tagged, ["git switch main", "git merge feature/health", "git tag v1.1"], ["git merge, then git tag v1.1"]),
        run("log", "Read the history", "It is a straight line.", ["git log --oneline"], [r"git\s+log"], how="Newest first."),
    ],
    ask=("When is rebasing dangerous?", "When others already have the commits", ["On a local branch", "Before a merge", "When files are small"],
         "It rewrites commit ids."),
)


def _hotfix_setup(env):
    seed_repo(_git(env), env.state, _REPO, {}, history=[("Add config", {"config.ini": "workers = 4\n"}), ("Raise workers to 400", {"config.ini": "workers = 400\n"})])


def _reverted(env):
    repo = _repo(env)
    ok = repo.tracked_files("main").get("config.ini") == "workers = 4\n" and any(m.startswith("Revert") for m in _messages(env))
    return ok, "main needs a revert commit restoring workers = 4."


GIT_PRODUCTION = lesson(
    "git-production-hotfix", "Git", "production", "Undo a bad change that is already shared",
    "Set unfinished work aside, revert the bad commit, tag the fix and get your work back.",
    simple="On shared history you undo by adding a new commit that reverses the bad one.",
    analogy="A correction entry in a ledger, not a torn-out page.",
    why="Rewriting history during an incident breaks everyone else's clone.",
    words={"revert": "a commit that undoes another", "stash": "set changes aside", "tag": "name the fixed release", "reset": "moves a branch; avoid on shared history"},
    diagram="flowchart LR\n  a[\"Add config\"] --> b[\"Raise workers to 400\"] --> c[\"Revert\"] --> t[\"tag v1.0.1\"]",
    parts=[("stash", "protects unfinished work", "it gets mixed into the hotfix"), ("revert", "safe undo", "history rewritten"), ("tag", "deployable reference", "unclear what to roll out")],
    failures=[("Revert conflicts", "later edits to the same lines", "resolve and continue"), ("Stash pop conflicts", "same file changed", "resolve by hand"), ("push rejected", "you rewrote history", "use revert instead")],
    real="The hotfix goes through the same review and pipeline, just faster.",
    setup=_hotfix_setup, cwd=_REPO,
    steps=[
        run("stash", "Set your work aside", "You have an unfinished note. Stash it.", ["echo draft >> config.ini", "git stash", "git log --oneline"],
            [r"echo\s+draft", r"git\s+stash", r"git\s+log"], how="The working tree is clean again."),
        task("revert", "Revert", "Undo the last commit with a new commit.", _reverted, ["git revert HEAD"], ["git revert HEAD"]),
        task("tag", "Tag the fix", "Tag it v1.0.1.", lambda env: ("v1.0.1" in _repo(env).tags, "Tag the fixed commit v1.0.1."), ["git tag v1.0.1"], ["git tag v1.0.1"]),
        run("restore", "Get your work back", "Look at the stash list.", ["git stash list"], [r"git\s+stash\s+list"], how="The draft is still there for later."),
    ],
    ask=("Why revert rather than reset on main?", "It keeps shared history intact", ["It is faster", "reset is not a command", "It deletes the bug report"],
         "Others can pull the revert normally."),
)

LESSONS = (ANS_ADVANCED, ANS_PRODUCTION, DEVOPS_BEGINNER, DEVOPS_ADVANCED, DEVOPS_PRODUCTION, DSO_BEGINNER, DSO_ADVANCED, DSO_PRODUCTION,
           GITOPS_BEGINNER, GITOPS_INTERMEDIATE, GITOPS_PRODUCTION, GIT_ADVANCED, GIT_PRODUCTION)
