"""DevOps: eight lessons on changing, shipping and reverting a small service kept in Git."""
from __future__ import annotations

from ._kit import write
from .base import task
from .rest_delivery_git import new_commit, repo, saved, saved_yaml, tagged, working_yaml
from .rest_delivery_kit import L, after, every, step
from .track_kit import has_text

_R = "/srv/notify"
_AT = {"cwd": _R}

B1 = L(
    "devops-commit-and-tag-a-change", "DevOps", "beginner", "Ship a version: commit and tag it",
    "Change a version number, commit it and give that commit a release name.",
    simple="Git keeps every saved version of your files. A commit is one saved version, and a tag is a name you stick on a commit "
           "so a release can be found again.",
    analogy="A commit is a dated photo of the whole project; a tag is the label you write on one photo, such as holiday 2026.",
    why="When something breaks you must know exactly which code is running. A tag answers that in one word.",
    words=["commit | a saved snapshot of the files, with a message", "staging | choosing what goes into the next commit",
           "tag | a fixed name for one commit", "semantic version | major.minor.patch, such as 1.1.0"],
    diagram="flowchart LR\n  edit[\"edit VERSION\"] --> add[\"git add\"] --> commit[\"git commit\"] --> tag[\"git tag v1.1.0\"]",
    parts=["working tree | the files you edit | changes are lost if never committed",
           "index | what the next commit will hold | the wrong files get committed",
           "tag | names the release | nobody can tell which commit is running"],
    failures=["Release has the old version number | git show v1.1.0:VERSION | the tag was made before the commit, delete and retag",
              "Commit is empty | git status | stage the file with git add first",
              "Two releases share a name | git tag | never move a published tag, make a new version"],
    real="Teams let the pipeline build and publish whenever a tag that starts with v is pushed.",
    setup=repo(_R, [("Start the notify service", {"VERSION": "1.0.0\n", "app.conf": "queue=mail\nworkers=4\n"}),
                    ("Add the SMS queue", {"app.conf": "queue=mail,sms\nworkers=4\n"})]),
    **_AT,
    steps=[
        step("history", "Read the history", "See what has been committed so far.", "git log --oneline", r"git\s+log",
             how="Two commits, newest first."),
        task("edit", "Raise the version", "This release adds a feature, so set VERSION to 1.1.0.",
             has_text(f"{_R}/VERSION", r"^1\.1\.0$", why="VERSION should contain 1.1.0."), ["echo '1.1.0' > VERSION"],
             ["A new feature raises the middle number."]),
        task("commit", "Commit the change", "Stage VERSION and commit it with a message.",
             saved(_R, "VERSION", lambda t: t.strip() == "1.1.0", "The newest commit still has the old VERSION."),
             ["git add VERSION", "git commit -m 'Release 1.1.0'"], ["git add, then git commit -m 'message'."]),
        task("tag", "Tag the release", "Name that commit v1.1.0.",
             tagged(_R, "v1.1.0", lambda files: files.get("VERSION", "").strip() == "1.1.0",
                    "There is no tag v1.1.0 on a commit that holds version 1.1.0."),
             ["git tag v1.1.0"], ["git tag NAME tags the current commit."]),
        step("show", "Prove it", "Read the file as the tag sees it.", "git show v1.1.0:VERSION", r"git\s+show\s+v1\.1\.0:VERSION",
             how="It prints 1.1.0, whatever you edit later."),
    ],
    ask=("Why tag a release when the commit already has a hash?",
         "A tag is a readable, fixed name people and pipelines can ask for",
         ["A hash changes every day", "Tags make the code run faster", "Git deletes untagged commits at once"],
         "The hash identifies the commit; the tag says which commit is the release."),
)

B2 = L(
    "devops-env-config-per-environment", "DevOps", "beginner", "Same code, different settings",
    "Compare the settings of two environments and fix what production is missing.",
    simple="The same program runs in development and in production. What differs is kept outside the code, in settings files.",
    analogy="One recipe, cooked at home and in a restaurant: same steps, different quantities.",
    why="Most first-day production failures are a setting that exists on the laptop and nowhere else.",
    words=["environment | a place the program runs, such as dev or prod", "variable | a name and a value read at start-up",
           "diff | the lines that differ between two files", "debug mode | extra detail meant for developers only"],
    diagram="flowchart LR\n  code[\"one build\"] --> dev[\"dev.env\"] --> d[\"development\"]\n  code --> prod[\"prod.env\"] --> p[\"production\"]",
    parts=["dev.env | developer settings | laptops behave differently from each other",
           "prod.env | production settings | the service starts without something it needs",
           "diff | shows the gap | missing keys are found by users"],
    failures=["Requests hang forever | diff the two files | add the missing timeout",
              "Stack traces shown to users | grep DEBUG config/prod.env | set DEBUG=false",
              "Works in dev only | compare key names | keep the same keys in every environment"],
    real="Keep the key list identical across environments and let a check fail the build when one is missing.",
    setup=repo(_R, [("Add settings for two environments",
                     {"config/dev.env": "DEBUG=true\nWORKERS=1\nREQUEST_TIMEOUT=30\nMAIL_HOST=localhost\n",
                      "config/prod.env": "DEBUG=true\nWORKERS=8\nMAIL_HOST=smtp.internal\n"})]),
    **_AT,
    steps=[
        step("read", "Read production", "What would production start with?", "cat config/prod.env", r"cat\s+config/prod\.env",
             how="Three settings."),
        step("diff", "Compare the two", "Differences are expected; missing names are not.", "diff config/dev.env config/prod.env",
             r"diff\s+config/dev\.env\s+config/prod\.env", how="diff ends with status 1 when the files differ.", ok_codes=(1,)),
        task("fix", "Fix production", "Turn debug off and add the missing request timeout of 30.",
             every(has_text(f"{_R}/config/prod.env", r"^DEBUG=false$", why="Debug must be off in production."),
                   has_text(f"{_R}/config/prod.env", r"^REQUEST_TIMEOUT=30$", why="Production has no REQUEST_TIMEOUT=30.")),
             ["sed -i 's/^DEBUG=true/DEBUG=false/' config/prod.env", "echo 'REQUEST_TIMEOUT=30' >> config/prod.env"],
             ["sed -i 's/old/new/' file changes a line.", ">> adds a line."]),
        task("commit", "Commit it", "Save the settings change in Git.",
             saved(_R, "config/prod.env", lambda t: "DEBUG=false" in t and "REQUEST_TIMEOUT=30" in t,
                   "The committed prod.env does not have both fixes yet."),
             ["git commit -am 'Complete the production settings'"], ["git commit -am stages changed files and commits."]),
    ],
    ask=("Where should a database password for production go?",
         "In a secret store that hands it to the program at start-up",
         ["In prod.env committed to Git", "Hard coded next to the query", "In the commit message"],
         "Settings can live in Git; secrets must not."),
)

_PIPE = ("jobs:", "  test:", "    run: make test", "  build:", "    needs: test", "    run: make build",
         "  deploy:", "    needs: build", "    run: make deploy")


def _jobs(doc):
    return doc["jobs"]


def _needs(job, name):
    value = job.get("needs")
    return value == name or value == [name]


I1 = L(
    "devops-write-a-pipeline", "DevOps", "intermediate", "Write a pipeline that stops on failure",
    "Describe test, build and deploy as jobs that wait for each other.",
    simple="A pipeline is a list of jobs the server runs on every change. needs says which job must succeed before another may start.",
    analogy="A car wash: rinse, soap, dry. You do not dry a car that was never rinsed.",
    why="Without an order, untested code can be deployed while its tests are still running.",
    words=["job | a set of commands run together", "needs | wait for this job to succeed", "stage gate | a step that blocks what follows",
           "artifact | the file a build produces"],
    diagram="flowchart LR\n  test[\"test\"] -->|passes| build[\"build\"] -->|passes| deploy[\"deploy\"]\n  test -->|fails| stop[\"stop\"]",
    parts=["test | finds defects | broken code moves on", "build | makes what is shipped | nothing to deploy",
           "deploy | puts it into service | users get whatever arrived"],
    failures=["Deploy ran although tests failed | read needs on each job | chain deploy to build and build to test",
              "Job never starts | the needed name is spelled differently | match the job names exactly",
              "Pipeline file rejected | YAML indentation | use spaces, two per level"],
    real="Build once, then promote that same artifact to each environment instead of building again.",
    setup=repo(_R, [("Add the build targets",
                     {"Makefile": "test:\n\tpytest\nbuild:\n\tdocker build -t notify .\ndeploy:\n\t./ship.sh\n"})], dirs=(".ci",)),
    **_AT,
    steps=[
        step("targets", "Read the build targets", "These are the three things the pipeline must run.", "cat Makefile",
             r"cat\s+Makefile", how="test, build, deploy."),
        task("write", "Write the pipeline", "Create .ci/pipeline.yml with jobs test, build and deploy. Each runs its make target and needs the one before.",
             working_yaml(_R, ".ci/pipeline.yml",
                          lambda d: _jobs(d)["test"]["run"] == "make test" and not _jobs(d)["test"].get("needs")
                          and _needs(_jobs(d)["build"], "test") and _jobs(d)["build"]["run"] == "make build"
                          and _needs(_jobs(d)["deploy"], "build") and _jobs(d)["deploy"]["run"] == "make deploy",
                          "The file needs jobs test, build and deploy, chained with needs."),
             write(".ci/pipeline.yml", *_PIPE), ["jobs: then one block per job with run: and needs:."]),
        step("review", "Review it", "Read it back before committing.", "cat .ci/pipeline.yml", r"cat\s+\.ci/pipeline\.yml",
             how="test has no needs."),
        task("commit", "Commit the pipeline", "A pipeline only runs what is in the repository.",
             saved_yaml(_R, ".ci/pipeline.yml", lambda d: _needs(_jobs(d)["deploy"], "build"), "The pipeline is not committed yet."),
             ["git add .ci/pipeline.yml", "git commit -m 'Add the delivery pipeline'"], ["New files need git add."]),
    ],
    ask=("Tests fail. What happens to a deploy job that needs build, which needs test?", "Neither build nor deploy starts",
         ["Deploy runs anyway", "Only deploy is skipped", "The tests are retried forever"], "A failed need blocks the whole chain behind it."),
)

_COMPOSE_OLD = ("services:\n  web:\n    image: notify:1.4.0\n    depends_on:\n      - db\n    ports:\n      - 8080:8080\n"
                "  db:\n    image: postgres:16\n")
_COMPOSE = ("services:", "  web:", "    image: notify:1.4.0", "    depends_on:", "      db:", "        condition: service_healthy",
            "    ports:", "      - 8080:8080", "  db:", "    image: postgres:16", "    healthcheck:",
            '      test: ["CMD", "pg_isready"]', "      interval: 5s", "      retries: 10")


def _waits_for_healthy(doc):
    services = doc["services"]
    check = services["db"]["healthcheck"]
    return ("pg_isready" in str(check["test"]) and int(check["retries"]) >= 3
            and services["web"]["depends_on"]["db"]["condition"] == "service_healthy")


I2 = L(
    "devops-wait-for-a-healthy-database", "DevOps", "intermediate", "Started is not the same as ready",
    "Make the web service wait until the database can answer, not just until its container exists.",
    simple="A health check is a small command that asks a service whether it can do its job yet. Others can wait for a yes.",
    analogy="A shop with the lights on may still have its door locked.",
    why="An app that connects one second too early crashes, restarts and fills the logs on every deployment.",
    words=["container | a running copy of an image", "depends_on | start order between services", "healthcheck | a command repeated until it succeeds",
           "service_healthy | wait until the check passes"],
    diagram="sequenceDiagram\n  participant C as compose\n  participant D as db\n  participant W as web\n  C->>D: start\n  C->>D: pg_isready?\n  D-->>C: healthy\n  C->>W: start",
    parts=["healthcheck | decides ready or not | a starting database counts as ready", "condition | makes web wait | web starts too early",
           "retries | gives up after a limit | a broken database is waited on for ever"],
    failures=["Connection refused at start-up | is there a condition on depends_on | wait for service_healthy",
              "Service stays unhealthy | run the check command by hand | fix the command or lengthen the retries",
              "Works on the second start | the race is still there | do not rely on restarts"],
    real="Applications should also retry their connections: a database can restart long after start-up.",
    setup=repo(_R, [("Add the compose file", {"compose.yaml": _COMPOSE_OLD})]),
    **_AT,
    steps=[
        step("read", "Read the compose file", "What does web wait for today?", "cat compose.yaml", r"cat\s+compose\.yaml",
             how="Only that the db container was started."),
        task("check", "Add the health check", "Rewrite compose.yaml so db has a pg_isready healthcheck with retries, and web waits for service_healthy.",
             working_yaml(_R, "compose.yaml", _waits_for_healthy, "db needs a pg_isready healthcheck and web a service_healthy condition."),
             write("compose.yaml", *_COMPOSE), ["depends_on becomes a mapping: db, then condition.", "healthcheck needs test, interval and retries."]),
        step("diff", "Review the change", "Read the difference before you commit.", "git diff", r"git\s+diff",
             how="Removed lines start with -, added with +."),
        task("commit", "Commit it", "Save the new compose file.",
             saved_yaml(_R, "compose.yaml", _waits_for_healthy, "The committed compose file has no health gate yet."),
             ["git commit -am 'Wait for a healthy database'"], ["git commit -am."]),
    ],
    ask=("What does plain depends_on guarantee?", "Only that the other container was started first",
         ["That it accepts connections", "That it has finished migrations", "That it can never stop"],
         "Readiness needs a health check and a condition."),
)

_DEPLOY_OLD = ("apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: notify\nspec:\n  replicas: 4\n  strategy:\n    type: Recreate\n"
               "  template:\n    spec:\n      containers:\n        - name: notify\n          image: notify:1.4.0\n")
_DEPLOY = ("apiVersion: apps/v1", "kind: Deployment", "metadata:", "  name: notify", "spec:", "  replicas: 4", "  strategy:",
           "    type: RollingUpdate", "    rollingUpdate:", "      maxUnavailable: 0", "      maxSurge: 1", "  template:", "    spec:",
           "      containers:", "        - name: notify", "          image: notify:1.4.0", "          readinessProbe:",
           "            httpGet:", "              path: /ready", "              port: 8080")


def _rolls_safely(doc):
    spec = doc["spec"]
    rolling = spec["strategy"]["rollingUpdate"]
    probe = spec["template"]["spec"]["containers"][0]["readinessProbe"]["httpGet"]
    return (spec["strategy"]["type"] == "RollingUpdate" and rolling["maxUnavailable"] == 0 and rolling["maxSurge"] >= 1
            and spec["replicas"] == 4 and probe["path"] == "/ready" and probe["port"] == 8080)


A1 = L(
    "devops-rolling-update-without-a-gap", "DevOps", "advanced", "Replace every copy without a gap",
    "Change a deployment from stop-everything to one-at-a-time, gated by a readiness check.",
    simple="A rolling update starts a new copy, waits until it is ready, then stops an old one, and repeats.",
    analogy="Relay runners: the next one is already moving before the baton changes hands.",
    why="Stopping all copies first means every release is an outage.",
    words=["replica | one running copy", "Recreate | stop all old copies, then start new ones",
           "maxUnavailable | how many copies may be missing during a release", "maxSurge | how many extra copies may exist",
           "readiness probe | the question asked before traffic is sent"],
    diagram="flowchart LR\n  four[\"4 old\"] --> surge[\"+1 new\"] --> ready{\"ready?\"}\n  ready -->|yes| drop[\"-1 old\"] --> four\n  ready -->|no| hold[\"rollout waits\"]",
    parts=["strategy | the order of replacement | all copies vanish together",
           "maxUnavailable | protects capacity | the rest are overloaded",
           "readiness probe | holds traffic back | users reach a copy that is still starting"],
    failures=["Errors during every release | check strategy.type | use RollingUpdate",
              "Rollout finishes but requests fail | is there a readiness probe | add one that tests real readiness",
              "Rollout stuck | new copy never ready | read its logs, then roll back"],
    real="Old and new versions run side by side during a rolling update, so database changes must suit both.",
    setup=repo(_R, [("Add the deployment", {"deploy.yaml": _DEPLOY_OLD})]),
    **_AT,
    steps=[
        step("strategy", "Find the strategy", "How is a new version rolled out today?", "grep -n 'type' deploy.yaml",
             r"grep\s+.*deploy\.yaml", how="Recreate: a gap on every release."),
        task("rolling", "Make it roll", "Rewrite deploy.yaml: RollingUpdate with maxUnavailable 0 and maxSurge 1, keep 4 replicas, and add an HTTP readiness probe on /ready port 8080.",
             working_yaml(_R, "deploy.yaml", _rolls_safely, "Check the strategy, the two limits, the replica count and the probe."),
             write("deploy.yaml", *_DEPLOY), ["maxUnavailable: 0 and maxSurge: 1 sit under rollingUpdate.", "readinessProbe belongs to the container."]),
        step("diff", "Review the change", "Read what will differ.", "git diff", r"git\s+diff", how="Recreate is gone."),
        task("commit", "Commit it", "Save the deployment.",
             saved_yaml(_R, "deploy.yaml", _rolls_safely, "The committed deployment is not updated yet."),
             ["git commit -am 'Roll out without a gap'"], ["git commit -am."]),
    ],
    ask=("With 4 replicas, maxUnavailable 0 and maxSurge 1, how many copies can exist during a release?", "Up to 5, and never fewer than 4 ready",
         ["Exactly 4, one of them down", "Up to 8", "Only 1"], "One extra may be created; none may be missing."),
)

_LIMITS = "connections=200\ntimeout_seconds=30\nretries=3\n"
A2 = L(
    "devops-revert-a-buried-bad-commit", "DevOps", "advanced", "Undo one bad commit and keep the good one after it",
    "Find the commit that broke the timeouts and reverse only that one.",
    simple="revert makes a new commit that does the opposite of an old one. History stays, and later work is kept.",
    analogy="A correction slip in an account book: you add a line that cancels the mistake, you do not tear out the page.",
    why="Rewinding the branch would also throw away good work and rewrite history your colleagues already have.",
    words=["revert | a new commit that cancels another", "HEAD | the commit you are on", "HEAD~1 | the commit before HEAD",
           "reset | moves the branch pointer back and can lose work"],
    diagram="flowchart LR\n  a[\"limits added\"] --> b[\"timeout cut to 1\"] --> c[\"runbook added\"] --> d[\"revert of b\"]",
    parts=["history | shows what changed and when | you guess instead of knowing", "revert | cancels one commit | the fault stays",
           "later commits | good work | a reset would delete them"],
    failures=["Timeouts after a release | git log, then git show on the suspects | revert the commit that changed the value",
              "Revert refused | git status shows changes | commit or restore them first",
              "Revert conflicts | a later commit touched the same lines | resolve by hand, then continue"],
    real="Revert first to restore service, then understand the mistake calmly and reapply a corrected change.",
    setup=repo(_R, [("Add connection limits", {"limits.conf": _LIMITS}),
                    ("Tune the limits", {"limits.conf": _LIMITS.replace("timeout_seconds=30", "timeout_seconds=1")}),
                    ("Add the on-call runbook", {"RUNBOOK.md": "Page the delivery on-call when mail stops.\n"})]),
    **_AT,
    steps=[
        step("log", "Read the history", "Which commit sits just before the newest one?", "git log --oneline", r"git\s+log",
             how="Three commits."),
        step("show", "Inspect the suspect", "Read exactly what it changed.", "git show HEAD~1", r"git\s+show\s+HEAD~1",
             how="One value went from 30 to 1."),
        task("revert", "Revert it", "Reverse that commit only. The runbook must stay.",
             every(saved(_R, "limits.conf", lambda t: "timeout_seconds=30" in t, "The committed timeout is still wrong."),
                   saved(_R, "RUNBOOK.md", bool, "The runbook commit has been lost."),
                   new_commit(_R, 3, "Make a new commit that reverts the change.", "revert")),
             ["git revert HEAD~1"], ["git revert takes the commit to cancel."]),
        step("after", "Check the history", "The mistake and its correction are both on record.", "git log --oneline -n 2",
             r"git\s+log\s+.*-n\s*2", how="The newest line starts with Revert."),
    ],
    ask=("Why revert instead of reset on a shared branch?", "It adds history, so nobody else's copy breaks",
         ["Reset is slower", "Revert deletes the bad commit completely", "Reset cannot move branches"],
         "Published history should only grow."),
)

_DEPLOYS = "".join(f"2026-11-{d:02d} {svc} v{v} result={r}\n" for d, svc, v, r in (
    (2, "notify", 11, "ok"), (4, "billing", 7, "ok"), (5, "notify", 12, "rolled_back"), (9, "notify", 13, "ok"),
    (11, "billing", 8, "ok"), (12, "notify", 14, "rolled_back"), (16, "billing", 9, "ok"), (18, "notify", 15, "ok"),
    (23, "notify", 16, "rolled_back"), (25, "billing", 10, "ok")))

P1 = L(
    "devops-change-failure-rate", "DevOps", "production", "Measure how often releases fail",
    "Count a month of releases and report the change failure rate.",
    simple="The change failure rate is the share of releases that had to be undone or fixed straight away.",
    analogy="A bakery counting how many trays per hundred come out burnt.",
    why="Teams argue about quality from memory. A number from the log shows whether changes are getting safer.",
    words=["deployment frequency | how often you release", "change failure rate | failed releases divided by all releases",
           "lead time | from commit to running in production", "time to restore | how long an outage lasts"],
    diagram="flowchart LR\n  log[\"deploys.log\"] --> all[\"count all\"] --> rate[\"failed / all\"]\n  log --> bad[\"count rolled_back\"] --> rate",
    parts=["deploy log | one line per release | nothing to measure", "failure mark | says which were undone | every release looks fine",
           "report | states the number | the team never sees it"],
    failures=["Rate looks too good | are rollbacks recorded at all | make the rollback write to the log",
              "Rate jumps in one week | which service | look at that service before changing everything",
              "Number is gamed | people stop releasing | read it together with deployment frequency"],
    real="Track the four delivery measures together: speed without stability, or the reverse, misleads.",
    setup=repo(_R, [("Keep the release log", {"deploys.log": _DEPLOYS})]),
    **_AT,
    steps=[
        step("all", "Count every release", "How many releases were there?", "grep -c 'result=' deploys.log",
             r"grep\s+-c\s+.*result=.*deploys\.log", how="10."),
        step("bad", "Count the failures", "How many were rolled back?", "grep -c 'result=rolled_back' deploys.log",
             r"grep\s+-c\s+.*rolled_back.*deploys\.log", how="3."),
        step("which", "Find where they happened", "List the failed releases.", "grep 'rolled_back' deploys.log",
             r"grep\s+['\"]?rolled_back['\"]?\s+deploys\.log", how="All three are one service."),
        task("report", "Write the report", "Create report.txt with the lines deploys=10, failed=3 and change_failure_rate=30.",
             after(every(has_text(f"{_R}/report.txt", r"^deploys=10$", r"^failed=3$", why="report.txt needs deploys=10 and failed=3."),
                         has_text(f"{_R}/report.txt", r"^change_failure_rate=30$", why="The rate is failed over deploys, as a percentage.")),
                   (r"grep\s+.*rolled_back.*deploys\.log", "grep on deploys.log")),
             write("report.txt", "deploys=10", "failed=3", "change_failure_rate=30"), ["3 of 10, as a percentage."]),
    ],
    ask=("Releases double and the failure rate stays at 30 percent. What happened to failed releases?", "Their number doubled too",
         ["It halved", "It stayed the same", "It fell to zero"], "A rate is relative; watch the count and time to restore as well."),
)

_FLAGS = "new_checkout: true\nsearch_v2: true\ninvoice_pdf: false\n"
_ERRORS = "".join(f"2026-12-01T10:{m:02d} level=error flag={f} status=500\n" for m, f in (
    (1, "new_checkout"), (2, "new_checkout"), (3, "search_v2"), (4, "new_checkout"), (6, "new_checkout"), (7, "new_checkout")))


def _only_checkout_off(doc):
    return doc["new_checkout"] is False and doc["search_v2"] is True and doc["invoice_pdf"] is False


P2 = L(
    "devops-feature-flag-kill-switch", "DevOps", "production", "Switch off a feature without a release",
    "Find which new feature is failing and turn off only that one, leaving a record.",
    simple="A feature flag is an on/off setting checked by the running program. Turning it off hides a feature without shipping new code.",
    analogy="A fuse: you cut power to the kitchen, not to the whole house.",
    why="During an incident, a setting change takes seconds; a rebuild and release takes much longer.",
    words=["feature flag | a runtime on/off switch", "kill switch | a flag kept for turning something off fast",
           "incident | something users can feel is broken", "blast radius | how much a fault or a fix touches"],
    diagram="flowchart LR\n  err[\"errors rise\"] --> who{\"which flag?\"} --> off[\"set it false\"] --> commit[\"commit with reason\"] --> watch[\"watch errors\"]",
    parts=["flag file | what is switched on | the only fix is a release", "error log | points to the feature | the wrong flag is turned off",
           "commit | records who and why | nobody remembers to switch it back"],
    failures=["Errors continue after switching off | were they tagged with another flag | recount by flag",
              "Healthy feature disabled | too broad a change | change one line only",
              "Old flags pile up | list flags that never change | remove them with their dead code"],
    real="Give every flag an owner and a removal date, and test the program with it both on and off.",
    setup=repo(_R, [("Add the feature flags", {"flags.yaml": _FLAGS}), ("Capture the error sample", {"errors.log": _ERRORS})]),
    **_AT,
    steps=[
        step("flags", "See what is on", "Read the flags.", "cat flags.yaml", r"cat\s+flags\.yaml", how="Two new features are on."),
        step("count", "Count errors by flag", "Start with the checkout feature.", "grep -c 'flag=new_checkout' errors.log",
             r"grep\s+-c\s+.*new_checkout.*errors\.log", how="5 of the 6 errors."),
        step("other", "Count the other one", "Compare before you decide.", "grep -c 'flag=search_v2' errors.log",
             r"grep\s+-c\s+.*search_v2.*errors\.log", how="1."),
        task("off", "Switch off the culprit", "Set the failing feature to false in flags.yaml and leave the others alone.",
             after(working_yaml(_R, "flags.yaml", _only_checkout_off, "Only new_checkout should be turned off."),
                   (r"grep\s+.*errors\.log", "grep on errors.log")),
             ["sed -i 's/^new_checkout: true/new_checkout: false/' flags.yaml"], ["sed -i 's/^name: true/name: false/' flags.yaml"]),
        task("record", "Record why", "Commit the change with a message that names the flag.",
             every(saved_yaml(_R, "flags.yaml", _only_checkout_off, "The committed flags still have it on."),
                   new_commit(_R, 2, "The commit message should name new_checkout.", "new_checkout")),
             ["git commit -am 'Turn off new_checkout: 500 errors'"], ["git commit -am 'Turn off ...'"]),
    ],
    ask=("Why commit the flag change?", "So there is a record of what was switched off, when and why",
         ["A flag only works after a commit", "It deletes the feature code", "It restarts every server"],
         "The commit is the audit trail and the reminder."),
)

LESSONS: tuple = (B1, B2, I1, I2, A1, A2, P1, P2)
ANSWER_ONLY: tuple = ()
