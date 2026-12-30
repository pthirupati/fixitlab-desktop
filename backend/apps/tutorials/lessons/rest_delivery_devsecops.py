"""DevSecOps: eight lessons on secrets, images, downloads, permissions and release gates."""
from __future__ import annotations

import hashlib

from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile

from ._kit import write
from .base import task
from .rest_delivery_git import repo, saved, saved_yaml, working_yaml
from .rest_delivery_kit import L, after, every, step
from .track_kit import has_text
from .util import mode, text_of

_P = "/srv/pay"
_AT = {"cwd": _P}


def _machine(files: dict, modes: dict | None = None, root: str = _P):
    """Plain files on the lesson machine, with chosen permissions."""
    def setup(env) -> None:
        mkdir(env.state, root)
        for name, content in files.items():
            path = f"{root}/{name}"
            mkdir(env.state, path.rsplit("/", 1)[0])
            mkfile(env.state, path, content, mode=(modes or {}).get(name, "644"))
    return setup


def _mode_is(path: str, *allowed: str, why: str):
    def check(env):
        return text_of(env, path) is not None and mode(env, path) in allowed, why
    return check


# --------------------------------------------------------------------------- beginner
_GREP = (r"grep\s+-\S*r.*", "a recursive grep")

B1 = L(
    "devsecops-search-a-tree-for-secrets", "DevSecOps", "beginner", "Find the passwords lying around",
    "Search a whole project for credentials and list the files that hold them.",
    simple="A secret is anything that lets someone in: a password, a key, a token. Before you can protect them you must find them.",
    analogy="Checking every coat pocket for keys before giving the coats away.",
    why="A password in a file is copied to every laptop, backup and build server that has the project.",
    words=["secret | a value that grants access", "token | a secret a program uses instead of a password",
           "recursive search | looking in a folder and everything under it", "false positive | a match that is not really a secret"],
    diagram="flowchart LR\n  tree[\"project files\"] --> search[\"grep -rnE\"] --> list[\"files with secrets\"] --> fix[\"move them out and rotate\"]",
    parts=["search pattern | what counts as suspicious | real secrets are missed", "file list | where to act | one copy is forgotten",
           "rotation | makes the old value useless | a leaked value still works"],
    failures=["Nothing found | is the pattern case sensitive | add -i or more words",
              "Too many matches | read each line | tighten the pattern, never skip the reading",
              "Secret found again next week | how did it get there | add a scan to the pipeline"],
    real="Dedicated scanners know the shapes of many providers' keys; grep is the quick first look.",
    setup=_machine({"app.env": "DB_HOST=db.internal\nDB_PASSWORD=Sup3r-pay-pw\n",
                    "deploy/notify.conf": "url=https://chat.internal/hooks\nTOKEN=hk_live_44d1\n",
                    "docs/setup.md": "Ask the platform team for access.\n",
                    "src/main.py": "import os\n\nkey = os.environ['DB_HOST']\n"}),
    **_AT,
    steps=[
        step("tree", "Look at the project", "See what is in it.", "ls", r"ls", how="One settings file and three folders."),
        step("search", "Search everything", "Find lines that set a password or token.", "grep -rnE 'PASSWORD|TOKEN' .",
             r"grep\s+-\S*r.*", how="Each result shows file, line number and text."),
        task("list", "List the files", "Write the two files that hold secrets to secret-files.txt, one per line.",
             after(every(has_text(f"{_P}/secret-files.txt", r"app\.env\s*$", r"deploy/notify\.conf\s*$", why="Both files with a secret must be listed."),
                         lambda env: (len((text_of(env, f"{_P}/secret-files.txt") or "").split()) == 2,
                                      "List only the files that really hold a secret.")), _GREP),
             write("secret-files.txt", "app.env", "deploy/notify.conf"), ["echo name > secret-files.txt, then >> for the next."]),
    ],
    ask=("You delete a leaked token from the file. Is the leak fixed?", "No, the token must also be revoked and replaced",
         ["Yes, it is gone", "Yes, once you restart", "Only if the file was small"], "Anyone who copied it can still use it."),
)

B2 = L(
    "devsecops-lock-down-secret-files", "DevSecOps", "beginner", "Who can read the secret file?",
    "Read file permissions and restrict a secrets file to its owner.",
    simple="Every file says what its owner, its group and everyone else may do. A secret file should be readable by the owner only.",
    analogy="A diary left on the kitchen table versus one in a locked drawer.",
    why="Any program or user on the machine can read a world-readable password, including an attacker who got in elsewhere.",
    words=["permission | the right to read, write or run", "octal mode | the three digits, such as 600",
           "owner | the user a file belongs to", "least privilege | give no more access than needed"],
    diagram="flowchart LR\n  f[\"secrets.env 644\"] --> all[\"everyone can read\"]\n  g[\"secrets.env 600\"] --> own[\"owner only\"]",
    parts=["owner bits | the service's own access | the service cannot read its secret",
           "group bits | teammates | too many people can read", "other bits | everybody else | any account can read"],
    failures=["Service cannot start after chmod | is it running as the owner | change the owner, do not open the mode",
              "Mode reverts after deploy | who creates the file | set the mode in the deploy step",
              "Copies are readable | check backups and temporary files | restrict those too"],
    real="Prefer a secret store over files; where a file is unavoidable, 600 or 400 and one owner.",
    setup=_machine({"secrets.env": "API_KEY=pk_live_9a2\n", "public.html": "<h1>pay</h1>\n", "keys/signing.pem": "KEY-MATERIAL\n"},
                   modes={"secrets.env": "644", "keys/signing.pem": "666"}),
    **_AT,
    steps=[
        step("look", "Read the permissions", "Who can read secrets.env?", "ls -l secrets.env keys/signing.pem", r"ls\s+-l",
             how="rw-r--r-- means everyone can read."),
        task("secret", "Restrict the secrets file", "Make secrets.env readable and writable by its owner only.",
             _mode_is(f"{_P}/secrets.env", "600", "400", why="secrets.env should be 600."), ["chmod 600 secrets.env"],
             ["chmod 600 gives rw to the owner and nothing to others."]),
        task("key", "Restrict the signing key", "Everyone can currently overwrite the signing key. Make it read-only for its owner.",
             _mode_is(f"{_P}/keys/signing.pem", "400", why="keys/signing.pem should be 400."), ["chmod 400 keys/signing.pem"],
             ["4 is read only."]),
        step("confirm", "Confirm", "Read the permissions again.", "ls -l secrets.env keys/signing.pem", r"ls\s+-l\s+secrets\.env",
             how="No r or w after the first group of three."),
    ],
    ask=("What does mode 640 allow?", "Owner reads and writes, group reads, others nothing",
         ["Everyone reads", "Owner only", "Group writes, owner reads"], "6 is read and write, 4 is read, 0 is nothing."),
)

# --------------------------------------------------------------------------- intermediate
_DOCKER_OLD = ("FROM python:latest\nENV PAY_API_KEY=pk_live_9a2\nWORKDIR /app\nADD . .\nRUN pip install -r requirements.txt\n"
               "CMD [\"python\", \"main.py\"]\n")
_DOCKER = ("FROM python:3.12-slim", "WORKDIR /app", "COPY requirements.txt .", "RUN pip install -r requirements.txt",
           "COPY src/ .", "USER 10001", 'CMD ["python", "main.py"]')


def _hardened(text: str) -> bool:
    lines = [line.split() for line in text.splitlines() if line.strip() and not line.startswith("#")]
    first = {words[0].upper(): words[1:] for words in lines}
    images = [words[1] for words in lines if words[0].upper() == "FROM"]
    users = [words[1] for words in lines if words[0].upper() == "USER"]
    return (bool(images) and all(":" in image and not image.endswith(":latest") for image in images)
            and bool(users) and users[-1] not in ("root", "0", "0:0") and "ADD" not in first
            and "PAY_API_KEY" not in text and "CMD" in first)


I1 = L(
    "devsecops-harden-a-dockerfile", "DevSecOps", "intermediate", "Harden a container build file",
    "Pin the base image, remove the baked-in key and stop running as root.",
    simple="A Dockerfile is the recipe for an image. Whatever it copies in or sets stays in the image for anyone who pulls it.",
    analogy="Posting a parcel: do not tape your house key to the outside, and say exactly which item is inside.",
    why="An image with a key inside, built on a moving base and run as root, gives an intruder almost everything.",
    words=["base image | what your image starts from", "pinned tag | an exact version instead of latest",
           "root | the user allowed to do anything", "layer | one saved step of a build, readable later"],
    diagram="flowchart LR\n  base[\"pinned base\"] --> deps[\"install\"] --> code[\"copy src\"] --> user[\"USER 10001\"] --> run[\"CMD\"]",
    parts=["FROM | chooses the base | a surprise upgrade breaks or weakens the build",
           "ENV | settings baked into the image | a key ships to everyone", "USER | who the program runs as | a break-in starts as root",
           "COPY | adds your files | secrets and history slip in"],
    failures=["Key visible in image history | was it ever in ENV or COPY | rebuild without it and rotate",
              "Permission error at run time | the app writes where root owned | give that folder to the run user",
              "Build changes on its own | tag is latest | pin a version, better a digest"],
    real="Supply secrets when the container starts, never while it is built.",
    setup=repo(_P, [("Add the service", {"Dockerfile": _DOCKER_OLD, "requirements.txt": "flask==3.0.3\n", "src/main.py": "print('pay')\n"})]),
    **_AT,
    steps=[
        step("read", "Read the build file", "Find three risks.", "cat Dockerfile", r"cat\s+Dockerfile",
             how="latest, a key in ENV, and no USER line."),
        task("harden", "Rewrite it", "Pin python:3.12-slim, remove the key, use COPY instead of ADD, and run as user 10001.",
             lambda env: (_hardened(text_of(env, f"{_P}/Dockerfile") or ""),
                          "Check the base tag, the ENV line, ADD and the USER line."),
             write("Dockerfile", *_DOCKER), ["FROM python:3.12-slim", "USER 10001 goes before CMD."]),
        step("diff", "Review it", "Read the change.", "git diff", r"git\s+diff", how="The key line is removed."),
        task("commit", "Commit it", "Save the new Dockerfile.", saved(_P, "Dockerfile", _hardened, "The committed Dockerfile is still the old one."),
             ["git commit -am 'Harden the image build'"], ["git commit -am."]),
    ],
    ask=("Why is deleting a secret in a later Dockerfile line not enough?", "Earlier layers still contain it",
         ["Docker encrypts it", "Later lines run first", "Images cannot be shared"], "Each layer is kept and can be unpacked."),
)

_OLD_KEY = "pk_live_OLD_7730"


def _rotated(env):
    text = (text_of(env, "/etc/pay/api.key") or "").strip()
    return (len(text) >= 12 and text != _OLD_KEY and "OLD" not in text,
            "/etc/pay/api.key needs a new key that is different from the leaked one.")


I2 = L(
    "devsecops-removed-is-not-gone", "DevSecOps", "intermediate", "Deleted from the file, still in history",
    "Recover a removed key from Git history, then replace it properly.",
    simple="Git keeps old versions. A secret removed today can still be read from yesterday's commit.",
    analogy="Crossing out a number in pencil on a page that was already photocopied.",
    why="Attackers search history first, because people forget it is there.",
    words=["history | every earlier commit", "rotate | replace a secret with a new one and disable the old",
           "revoke | make a credential stop working", "out of band | stored outside the repository"],
    diagram="flowchart LR\n  c1[\"commit with key\"] --> c2[\"key removed\"]\n  c1 --> read[\"git show still prints it\"] --> rotate[\"rotate\"]",
    parts=["history | keeps old content | a false sense of safety", "new key | replaces the leaked one | the leaked one keeps working",
           "file mode | limits who reads it | the new key leaks the same way"],
    failures=["Scanner still reports it | it scans history | rotate, then record it as revoked",
              "Service fails after rotation | does it read the new place | point it at the new file and restart",
              "History rewrite planned | others hold copies | rotate first; rewriting is only tidying"],
    real="Treat any pushed secret as public, whoever can see the repository.",
    setup=repo(_P, [("Add payment settings", {"config.env": f"REGION=eu\nPAY_API_KEY={_OLD_KEY}\n"}),
                    ("Remove the key from the config", {"config.env": "REGION=eu\nPAY_API_KEY_FILE=/etc/pay/api.key\n"})]),
    **_AT,
    steps=[
        step("now", "Read the current file", "The key looks gone.", "cat config.env", r"cat\s+config\.env",
             how="Only a path to a key file."),
        step("then", "Read the earlier version", "Ask Git for the file as it was one commit ago.", "git show HEAD~1:config.env",
             r"git\s+show\s+HEAD~1:config\.env", how="The old key is printed."),
        task("rotate", "Issue a new key", "Create /etc/pay and put a new key of at least 12 characters in /etc/pay/api.key, outside the repository.",
             after(_rotated, (r"git\s+show\s+.*config\.env", "git show of the old config.env")),
             ["mkdir -p /etc/pay", "echo 'pk_live_N3W_5521_qd' > /etc/pay/api.key"], ["mkdir -p, then echo a new value."]),
        task("mode", "Protect it", "Only the owner may read the new key.", _mode_is("/etc/pay/api.key", "600", "400", why="api.key should be 600."),
             ["chmod 600 /etc/pay/api.key"], ["chmod 600."]),
    ],
    ask=("A key was pushed and removed five minutes later. What now?", "Rotate it: assume it has been copied",
         ["Nothing, it was quick", "Delete the branch only", "Rename the variable"], "Automated scanners find public keys within minutes."),
)

# --------------------------------------------------------------------------- advanced
_GOOD = {"agent.tar": "agent build 4.2\n", "cli.tar": "cli build 9.1\n", "plugin.tar": "plugin build 1.7\n"}
_SUMS = "".join(f"{hashlib.sha256(body.encode()).hexdigest()}  {name}\n" for name, body in _GOOD.items())
_RECEIVED = {**_GOOD, "cli.tar": "cli build 9.1\nextra payload\n", "SHA256SUMS": _SUMS}


def _quarantined(env):
    moved = text_of(env, "/srv/downloads/quarantine/cli.tar") is not None
    gone = text_of(env, "/srv/downloads/cli.tar") is None
    kept = all(text_of(env, f"/srv/downloads/{n}") is not None for n in ("agent.tar", "plugin.tar"))
    return moved and gone and kept, "Move only the file that failed into quarantine/."


def _verified_then(check):
    """The check counts once the checksums were really verified here (that command ends with status 1)."""
    def done(env):
        if not any(e["code"] in (0, 1) and e["cmd"].startswith("sha256sum ") and "SHA256SUMS" in e["cmd"] for e in env.history):
            return False, "Verify first: run sha256sum -c SHA256SUMS."
        return check(env)
    return done


A1 = L(
    "devsecops-catch-a-tampered-download", "DevSecOps", "advanced", "Catch a file that changed on the way",
    "Check downloaded tools against published checksums and isolate the bad one.",
    simple="A checksum is a fingerprint of a file. If one byte changes, the fingerprint changes.",
    analogy="A tamper seal on a medicine bottle.",
    why="Build tools run with access to your code and keys. A swapped download owns the pipeline.",
    words=["checksum | a fingerprint computed from content", "SHA-256 | a widely used fingerprint method",
           "signature | proves who published the fingerprint", "quarantine | set aside so nothing can use it"],
    diagram="flowchart LR\n  pub[\"publisher: SHA256SUMS\"] --> check[\"sha256sum -c\"]\n  dl[\"downloads\"] --> check\n  check -->|OK| use[\"use\"]\n  check -->|FAILED| q[\"quarantine\"]",
    parts=["checksum list | the expected values | nothing to compare with", "verification | compares | a swapped tool is installed",
           "quarantine | keeps evidence | the bad file is used or lost"],
    failures=["Every file fails | wrong list or release | fetch the list for that exact version",
              "One file fails | download again from the publisher | if it still differs, report it",
              "List and files from the same place | an attacker can change both | verify a signature on the list"],
    real="Pin the expected checksum in your repository so a later swap cannot update it silently.",
    setup=_machine(_RECEIVED, root="/srv/downloads"),
    cwd="/srv/downloads",
    steps=[
        step("list", "Read the published values", "These came from the publisher.", "cat SHA256SUMS", r"cat\s+SHA256SUMS",
             how="One fingerprint per file."),
        step("verify", "Verify the downloads", "Compare what you have with the list.", "sha256sum -c SHA256SUMS",
             r"sha256sum\s+(-c|--check)\s+SHA256SUMS", how="One line says FAILED; the command ends with status 1.", ok_codes=(1,)),
        task("isolate", "Isolate the bad file", "Create quarantine/ and move only the failed file into it. Keep it for the investigation.",
             _verified_then(_quarantined),
             ["mkdir quarantine", "mv cli.tar quarantine/cli.tar"], ["mkdir, then mv."]),
    ],
    ask=("Why keep the bad file instead of deleting it?", "It is evidence of what was changed",
         ["It may repair itself", "Checksums need it for the other files", "Deleting needs a reboot"],
         "Investigators compare it with the real one."),
)

_ROLE_OLD = ("apiVersion: rbac.authorization.k8s.io/v1\nkind: Role\nmetadata:\n  name: pay-worker\n  namespace: pay\n"
             "rules:\n  - apiGroups: ['*']\n    resources: ['*']\n    verbs: ['*']\n")
_ROLE = ("apiVersion: rbac.authorization.k8s.io/v1", "kind: Role", "metadata:", "  name: pay-worker", "  namespace: pay",
         "rules:", '  - apiGroups: [""]', "    resources: [pods]", "    verbs: [get, list]",
         '  - apiGroups: [""]', "    resources: [configmaps]", "    verbs: [get]")
_AUDIT = "".join(f"2026-12-{d:02d} sa=pay-worker verb={v} resource={r}\n" for d, v, r in (
    (1, "get", "pods"), (1, "list", "pods"), (3, "get", "configmaps"), (5, "list", "pods"), (9, "get", "configmaps"), (12, "get", "pods")))


def _narrow(doc):
    granted = {(group, res, verb) for rule in doc["rules"] for group in rule["apiGroups"] for res in rule["resources"] for verb in rule["verbs"]}
    return doc["kind"] == "Role" and granted == {("", "pods", "get"), ("", "pods", "list"), ("", "configmaps", "get")}


A2 = L(
    "devsecops-shrink-a-role-to-what-it-used", "DevSecOps", "advanced", "Shrink a permission to what was used",
    "Replace a do-anything role with the three actions the audit log shows.",
    simple="A role lists what a program may do. Start from what it really did, then allow that and nothing else.",
    analogy="A cleaner needs the office key, not the key to the safe.",
    why="A program with every permission turns one bug into control of the whole namespace.",
    words=["RBAC | permissions granted through roles", "verb | an action such as get or delete",
           "service account | the identity a program uses", "audit log | the record of who did what"],
    diagram="flowchart LR\n  log[\"audit log\"] --> used[\"actions used\"] --> role[\"Role with only those\"]\n  star[\"'*' everything\"] -.->|remove| role",
    parts=["resources | what can be touched | secrets are readable", "verbs | what can be done | things can be deleted",
           "audit log | shows real need | permissions are guessed"],
    failures=["Forbidden after tightening | which verb and resource | add exactly that one",
              "Wildcard came back | who applies the file | review roles like code",
              "Rarely used action missed | log window too short | cover a full cycle such as month end"],
    real="Watch for forbidden responses for a while after tightening, and have the old role ready to restore.",
    setup=repo(_P, [("Add the worker role", {"role.yaml": _ROLE_OLD}), ("Attach the audit sample", {"audit.log": _AUDIT})]),
    **_AT,
    steps=[
        step("role", "Read the role", "What may the worker do today?", "cat role.yaml", r"cat\s+role\.yaml", how="Anything at all."),
        step("used", "Read what it did", "Which actions appear?", "cat audit.log", r"cat\s+audit\.log",
             how="get and list on pods, get on configmaps."),
        task("narrow", "Write the narrow role", "Rewrite role.yaml so it grants only those three actions in the core group.",
             after(working_yaml(_P, "role.yaml", _narrow, "The role must grant get and list on pods, get on configmaps, and nothing else."),
                   (r"cat\s+audit\.log", "cat audit.log")),
             write("role.yaml", *_ROLE), ["Two rules, one per resource.", "The core group is written as \"\"."]),
        task("commit", "Commit it", "Save the reviewed role.", saved_yaml(_P, "role.yaml", _narrow, "The committed role is still too wide."),
             ["git commit -am 'Limit the pay-worker role'"], ["git commit -am."]),
    ],
    ask=("Why is verb '*' risky even on one harmless-looking resource?", "It includes delete and every verb added later",
         ["It makes reads slower", "It only works for admins", "It disables the audit log"], "A wildcard grants more than you reviewed."),
)

# --------------------------------------------------------------------------- production
_SCAN = "".join(f"{i} severity={s} fixed={f} exposed={e}\n" for i, s, f, e in (
    ("LESSON-101", "CRITICAL", "yes", "yes"), ("LESSON-102", "CRITICAL", "no", "yes"), ("LESSON-103", "HIGH", "yes", "no"),
    ("LESSON-104", "HIGH", "yes", "yes"), ("LESSON-105", "LOW", "yes", "yes"), ("LESSON-106", "CRITICAL", "yes", "no"),
    ("LESSON-107", "MEDIUM", "no", "no")))
_NOW = "grep -E '(CRITICAL|HIGH) fixed=yes exposed=yes' scan.txt"


def _listed(name: str, *ids: str):
    def check(env):
        found = sorted((text_of(env, f"{_P}/{name}") or "").split())
        return found == sorted(ids), f"{name} should list exactly the matching finding ids, one per line."
    return check


P1 = L(
    "devsecops-triage-a-scan-report", "DevSecOps", "production", "Decide what to fix first",
    "Turn a list of findings into what to patch today and what needs another control.",
    simple="A scanner lists known weaknesses. Triage orders them by how bad, whether a fix exists and whether attackers can reach it.",
    analogy="An emergency room sees the worst reachable injuries first, not the first arrival.",
    why="Treating every finding the same means the dangerous one waits behind a hundred harmless ones.",
    words=["CVE | a public id for a weakness", "severity | how bad it could be", "exposed | reachable by an attacker",
           "compensating control | another protection while there is no fix"],
    diagram="flowchart LR\n  f[\"finding\"] --> r{\"exposed and high?\"}\n  r -->|yes, fix exists| now[\"patch now\"]\n  r -->|yes, no fix| guard[\"block or limit\"]\n  r -->|no| plan[\"schedule\"]",
    parts=["severity | ranks damage | everything looks urgent", "fix available | decides the action | effort goes where no patch exists",
           "exposure | decides urgency | internal noise outranks a public hole"],
    failures=["Backlog only grows | is anything accepted or closed | set deadlines by class",
              "Critical without a fix ignored | is it exposed | add a compensating control and recheck",
              "Same finding returns | old base image rebuilt | update the base and rebuild regularly"],
    real="Record every accepted risk with an owner and an expiry date.",
    setup=_machine({"scan.txt": _SCAN}),
    **_AT,
    steps=[
        step("read", "Read the report", "Seven findings. They are not equal.", "cat scan.txt", r"cat\s+scan\.txt",
             how="Each has severity, fix and exposure."),
        step("filter", "Filter for today", "Show critical or high findings that are exposed and have a fix.", _NOW,
             r"grep\s+-E\s+.*fixed=yes exposed=yes.*scan\.txt", how="Two findings."),
        task("now", "List what to patch today", "Write those two ids to patch-today.txt, one per line.",
             after(_listed("patch-today.txt", "LESSON-101", "LESSON-104"), (r"grep\s+.*scan\.txt", "grep on scan.txt")),
             write("patch-today.txt", "LESSON-101", "LESSON-104"), ["Only the ids."]),
        step("nofix", "Find the exposed ones with no fix", "These need protection, not a patch.", "grep 'fixed=no exposed=yes' scan.txt",
             r"grep\s+.*fixed=no exposed=yes.*scan\.txt", how="One."),
        task("guard", "List what needs a control", "Write that id to needs-control.txt.",
             after(_listed("needs-control.txt", "LESSON-102"), (r"grep\s+.*fixed=no.*scan\.txt", "grep for findings without a fix")),
             write("needs-control.txt", "LESSON-102"), ["One id."]),
    ],
    ask=("A critical finding is in a tool that no attacker can reach. Where does it go?", "Scheduled, below exposed findings",
         ["Ignored for ever", "Ahead of everything", "Deleted from the report"], "Exposure changes urgency, not whether to fix it."),
)

_GATE_OLD = ("jobs:\n  build:\n    run: make image\n  scan:\n    needs: build\n    run: scanner image notify\n"
             "    continue_on_error: true\n  deploy:\n    needs: build\n    run: make deploy\n")
_GATE = ("jobs:", "  build:", "    run: make image", "  scan:", "    needs: build", "    run: scanner image --fail-on high notify",
         "  deploy:", "    needs: [build, scan]", "    run: make deploy")


def _gated(doc):
    jobs = doc["jobs"]
    scan, need = jobs["scan"], jobs["deploy"]["needs"]
    need = [need] if isinstance(need, str) else need
    return (not scan.get("continue_on_error") and "--fail-on high" in scan["run"] and "scan" in need
            and scan["needs"] in ("build", ["build"]) and "if" not in jobs["deploy"])


P2 = L(
    "devsecops-make-the-scan-block-the-release", "DevSecOps", "production", "Make the security check able to say no",
    "Turn a scan that only reports into a gate the release cannot pass.",
    simple="A gate is a check that stops the pipeline. A check whose failure is ignored is only a message.",
    analogy="A smoke alarm with the battery taken out still hangs on the ceiling.",
    why="Teams believe they are protected because the scan runs, while every bad image still ships.",
    words=["gate | a check that blocks on failure", "continue_on_error | carry on even if this job fails",
           "threshold | the severity at which to fail", "exception | an approved, dated reason to let one through"],
    diagram="flowchart LR\n  build --> scan{\"high or worse?\"}\n  scan -->|no| deploy\n  scan -->|yes| stop[\"release blocked\"]",
    parts=["scan job | finds weaknesses | nothing is checked", "exit status | carries the verdict | failures are swallowed",
           "needs | makes deploy wait | deploy runs beside the scan"],
    failures=["Scan red but release green | continue_on_error or a missing need | remove one, add the other",
              "Every build blocked | threshold too strict for today's backlog | fail on new high findings, plan the rest",
              "People skip the job | no quick exception path | allow a reviewed, expiring exception"],
    real="Introduce a gate in report-only mode, agree the backlog, then make it blocking on a set date.",
    setup=repo(_P, [("Add the release pipeline", {"release.yml": _GATE_OLD})]),
    **_AT,
    steps=[
        step("read", "Read the pipeline", "Find two reasons the scan cannot stop anything.", "cat release.yml", r"cat\s+release\.yml",
             how="Its failure is ignored, and deploy does not wait for it."),
        task("gate", "Make it block", "Rewrite release.yml: scan fails on high, errors are not ignored, deploy needs build and scan.",
             working_yaml(_P, "release.yml", _gated, "Check continue_on_error, --fail-on high and deploy's needs."),
             write("release.yml", *_GATE), ["needs: [build, scan]"]),
        step("diff", "Review it", "Read the change.", "git diff", r"git\s+diff", how="The ignore line is gone."),
        task("commit", "Commit it", "Save the pipeline.", saved_yaml(_P, "release.yml", _gated, "The committed pipeline has no gate yet."),
             ["git commit -am 'Block releases on high findings'"], ["git commit -am."]),
    ],
    ask=("A scan job fails and deploy does not list it in needs. What happens?", "Deploy can still run",
         ["The whole server stops", "Deploy is cancelled automatically", "The image is deleted"], "Only needs creates the dependency."),
)

LESSONS: tuple = (B1, B2, I1, I2, A1, A2, P1, P2)
ANSWER_ONLY: tuple = ()
