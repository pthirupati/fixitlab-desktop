"""Delivery and security operations lessons: CI/CD, GitOps, DevSecOps, SOC, Nmap and Wireshark."""
from __future__ import annotations

from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile
from apps.vmware_sim.wireshark_labs_defs import _truth

from .base import Lesson, quiz, run, task
from .util import all_tasks, engine_task, mode, no_setup, text_of

_WF = ".github/workflows/api.yml"
_CM = "apps/web-frontend/configmap.yaml"

DEVOPS = Lesson(
    slug="devops-ci-working-directory", tech="DevOps", title="The pipeline looks in the old folder", level="intermediate",
    minutes=20, summary="Read a failing CI run and follow a moved service through the workflow.",
    simple="A pipeline is a script in the repository. When files move, the script must follow.",
    analogy="Sat-nav still driving to the old address.",
    why="Red pipelines block every release behind them.",
    words=(("workflow", "the pipeline definition"), ("cache key", "what decides reuse of downloads"), ("working-directory", "where commands run")),
    diagram="flowchart LR\n  push --> wf[\"api.yml\"] --> cache[\"restore cache\"] --> steps[\"run in services/api\"] --> green",
    parts=(("workflow file", "defines the steps", "nothing runs"), ("paths", "locate the project", "file not found"), ("required check", "guards main", "broken code merges")),
    failures=(("Paths were not resolved", "cache-dependency-path", "point at the real lock file"), ("No such file or directory", "working-directory",
              "update it"), ("Fixed one error, another appears", "failures are layered", "read the log again")),
    real_world="Change the workflow in the same commit that moves the code.",
    setup=no_setup, cwd="/root/repo", consoles=(("cicd", "ci-wrong-working-directory"),),
    steps=(
        run("log", "Read the failure", "Show the run log of the API workflow.", ["pipeline log api.yml"], [r"pipeline\s+log"],
            how="The first error is the one to fix."),
        task("cache", "Fix the cache path", "The service now lives in services/api.", engine_task("cicd", "cache-path"),
             [f"sed -i 's|backend/package-lock.json|services/api/package-lock.json|' {_WF}"], ["cache-dependency-path", "Saving commits to main."]),
        task("dir", "Fix the working directory", "Make every run step use services/api.", all_tasks("cicd"),
             [f"sed -i 's|working-directory: backend|working-directory: services/api|' {_WF}"], ["working-directory:"]),
        run("runs", "Confirm green", "List the runs.", ["pipeline runs"], [r"pipeline\s+runs"], how="Latest API run succeeded."),
        quiz("quiz", "Check your understanding", "Why did a second error appear after the first fix?",
             ["The fix was wrong", "The first failure stopped the job before it reached the second", "Random", "Caches expire"], 1,
             "Jobs stop at the first failing step."),
    ),
)

GITOPS = Lesson(
    slug="gitops-config-drift", tech="GitOps", title="The hotfix that keeps disappearing", level="advanced", minutes=20,
    summary="Make the change in Git so that self-heal keeps it, then roll the pods.",
    simple="With GitOps, Git is the truth. A change made only on the cluster is undone.",
    analogy="Writing on a whiteboard that is redrawn from the plan every few minutes.",
    why="Manual fixes that vanish cause repeat incidents.",
    words=(("desired state", "what Git says"), ("self-heal", "revert live differences"), ("rollout restart", "replace pods")),
    diagram="flowchart LR\n  git --> argo[\"Argo CD\"] --> cm[\"ConfigMap\"] --> pod[\"pods read it at start\"]\n  hand[\"live edit\"] -. reverted .-> cm",
    parts=(("Git", "source of truth", "no history"), ("sync and self-heal", "enforce it", "drift"), ("pods", "consume config", "old values linger")),
    failures=(("Change reverts", "sync history", "commit it"), ("Synced but old behaviour", "envFrom is read at start", "restart the rollout"),
              ("Turning self-heal off", "hides drift", "leave it on")),
    real_world="In an emergency, commit first; it is usually as fast and leaves a record.",
    setup=no_setup, cwd="/root/repo", consoles=(("cicd", "gitops-config-drift"),),
    steps=(
        run("history", "Read the sync history", "Who keeps changing it back?", ["argocd history web-frontend"], [r"argocd\s+history"],
            how="trigger: self-heal."),
        task("commit", "Change Git", "Set RATE_LIMIT_RPS to 200 in the repository.", engine_task("cicd", "promote-to-git", "synced"),
             [f"sed -i 's/RATE_LIMIT_RPS: \"50\"/RATE_LIMIT_RPS: \"200\"/' {_CM}"], ["Edit the ConfigMap file."]),
        task("restart", "Roll the pods", "Make the running pods read the new value.", all_tasks("cicd"),
             ["kubectl rollout restart deployment/web-frontend -n web"], ["kubectl rollout restart deployment/NAME -n NS"]),
        run("after", "Review history", "Read it again.", ["argocd history web-frontend"], [r"argocd\s+history"], how="The last change came from Git."),
        quiz("quiz", "Check your understanding", "Where should a permanent change be made under GitOps?",
             ["On the cluster", "In the repository", "In a pod shell", "In the browser"], 1, "Anything else is temporary."),
    ),
)


def _leak_setup(env):
    mkdir(env.state, "/opt/release")
    mkfile(env.state, "/opt/release/deploy.sh", "#!/bin/sh\nAPI_" "TOKEN=EXAMPLE-NOT-A-REAL-VALUE\necho \"deploying with $API_TOKEN\"\n", "755")


def _no_secret(env):
    text = text_of(env, "/opt/release/deploy.sh") or ""
    ok = "EXAMPLE-NOT-A-REAL-VALUE" not in text and '"${API_TOKEN:?' in text and "echo \"deploying with $API_TOKEN" not in text
    return ok, "deploy.sh must require API_TOKEN from the environment and never print it."


def _ignored(env):
    path = "/opt/release/.env"
    ok = ".env" in (text_of(env, "/opt/release/.gitignore") or "").split() and mode(env, path) == "600"
    return ok, ".env must be listed in .gitignore and have mode 600."


DEVSECOPS = Lesson(
    slug="devsecops-remove-hardcoded-secret", tech="DevSecOps", title="A token is in the script and in the log", level="intermediate",
    minutes=20, summary="Remove a hard-coded token, stop printing it and keep the local file out of Git.",
    simple="A secret in code is copied with every clone. Supply it at run time instead.",
    analogy="Do not tape the key to the door.",
    why="Leaked tokens are a leading way into build systems.",
    words=(("secret", "a value that grants access"), ("rotation", "replace and revoke"), (".gitignore", "files Git must not track")),
    diagram="flowchart LR\n  store[\"secret store\"] --> env[\"environment\"] --> sh[\"deploy.sh\"]\n  repo[\"repository\"] -. never holds it .- store",
    parts=(("environment", "delivers the value", "hard-coding"), ("fail fast", "stops if missing", "runs with an empty token"),
           ("rotation", "ends the exposure", "old token still works")),
    failures=(("Token in history", "it was committed once", "rotate: deleting the line is not enough"), ("Token in logs", "echo or set -x", "remove it"),
              ("Secret file committed", "no ignore rule", "ignore and rotate")),
    real_world="Add secret scanning to the pipeline so this is caught before merge.",
    setup=_leak_setup, cwd="/opt/release",
    steps=(
        run("find", "Find it", "Search the folder.", ["grep -rn API_TOKEN /opt/release"], [r"grep\s+.*API_TOKEN"], how="Assigned and printed."),
        task("fix", "Require it instead", "Replace the assignment with a check that API_TOKEN is set, and stop printing it.", _no_secret,
             ["sed -i 's/^API_TOKEN=.*/: \"${API_TOKEN:?set API_TOKEN}\"/' deploy.sh", "sed -i 's/^echo .*/echo deploying/' deploy.sh"],
             [": \"${NAME:?message}\"", "Do not echo the value."]),
        task("local", "Protect the local file", "Create .env (mode 600) and ignore it in Git.", _ignored,
             ["touch .env", "chmod 600 .env", "echo .env >> .gitignore"], ["touch, chmod, echo"]),
        run("verify", "Search again", "Read the result.", ["cat deploy.sh"], [r"cat\s+\S*deploy\.sh"], how="No value anywhere."),
        quiz("quiz", "Check your understanding", "You removed the token from the file. What else must happen?",
             ["Nothing", "Rotate it: it must be considered exposed", "Rename the file", "Reboot"], 1, "History and logs still hold it."),
    ),
)

SOC = Lesson(
    slug="soc-brute-force", tech="SOC", title="Triage a brute-force alert", level="beginner", minutes=20,
    summary="Gather evidence, classify, block and close with a statement of impact.",
    simple="An alert is a question. Logs answer whether it is real and whether it succeeded.",
    analogy="A knock at the door: was it opened?",
    why="This is the most common alert a junior analyst handles.",
    words=(("triage", "decide what an alert is"), ("disposition", "true or false positive"), ("containment", "stop it spreading")),
    diagram="flowchart LR\n  alert --> search[\"search logs\"] --> judge[\"disposition\"] --> block[\"block source\"] --> verify --> close",
    parts=(("SIEM search", "evidence", "guessing"), ("firewall block", "containment", "attempts continue"), ("closure note", "record", "work is repeated")),
    failures=(("Blocked but already in", "search for successful logins", "reset the account"), ("Blocked your own scanner", "change calendar",
              "check first"), ("Closed without evidence", "no record", "cite the events")),
    real_world="The siem commands stand in for console actions; names and addresses are fictitious.",
    setup=no_setup, consoles=(("soc", "soc-brute-force-block-ip"),),
    steps=(
        task("evidence", "Gather evidence", "Search everything from 198.51.100.23.", engine_task("soc", "evidence"),
             ["siem search src_ip=198.51.100.23"], ["siem search field=value"]),
        task("classify", "Classify", "Alert AL-1002: true positive, brute force, citing L-B01 and L-B02.", engine_task("soc", "classify"),
             ["siem triage AL-1002 true_positive brute_force L-B01,L-B02"], ["siem triage ALERT DISPOSITION ATTACK IDS"]),
        task("block", "Block and verify", "Block the source, then search for any success.", engine_task("soc", "block"),
             ["siem block 198.51.100.23", "siem search src_ip=198.51.100.23 outcome=success"], ["siem block IP", "outcome=success"]),
        task("close", "Close", "Close as contained and state that no login succeeded.", all_tasks("soc"),
             ['siem close AL-1002 contained "Source blocked. No login from the attacker succeeded."'], ["siem close ALERT RESOLUTION \"SUMMARY\""]),
        quiz("quiz", "Check your understanding", "Which search matters most after blocking?",
             ["More failures", "Successful logins from that source", "DNS lookups", "Printer logs"], 1, "Success changes the incident."),
    ),
)

NMAP_SWEEP = Lesson(
    slug="nmap-discover-hosts", tech="Nmap", title="What is really on this network?", level="beginner", minutes=15,
    summary="Sweep an authorised range, respect the exclusions and report the unknown device.",
    simple="A ping sweep asks every address whether someone is there.",
    analogy="Knocking on every door in a corridor you are allowed to check.",
    why="You cannot protect or patch what you do not know exists.",
    words=(("host discovery", "find live addresses"), ("scope", "what you may scan"), ("finding", "a recorded result")),
    diagram="flowchart LR\n  n[\"nmap -sn\"] --> r[\"10.10.10.0/24\"] --> live[\"live hosts\"] --> cmp[\"compare with inventory\"] --> f[\"finding\"]",
    parts=(("-sn", "discovery only", "slow full scans"), ("--exclude", "keeps scope", "scanning forbidden hosts"), ("inventory", "the expectation", "rogues look normal")),
    failures=(("Host missing", "it drops probes", "try other discovery"), ("Needs privileges", "raw sockets", "use sudo"),
              ("Out of scope", "no authorisation", "stop")),
    real_world="Only scan networks you have written permission to scan.",
    setup=no_setup, consoles=(("nmap", "nmap-discover-live-hosts"),),
    steps=(
        task("sweep", "Sweep", "Ping-sweep 10.10.10.0/24, excluding 10.10.10.200-210.", engine_task("nmap", "sweep", "all-found"),
             ["sudo nmap -sn 10.10.10.0/24 --exclude 10.10.10.200-210"], ["-sn and --exclude", "Use sudo."]),
        task("rogue", "Report the unknown device", "Record 10.10.10.66, an unmanaged Raspberry Pi, as high risk.", all_tasks("nmap"),
             ['finding host=10.10.10.66 risk=high service="unmanaged raspberry pi"'], ["finding host=... risk=... service=..."]),
        run("look", "Look closer", "Check that host's ports.", ["nmap 10.10.10.66"], [r"nmap\s+10\."], how="What is it offering?"),
        run("repeat", "Repeat the sweep", "A second run confirms the picture.", ["sudo nmap -sn 10.10.10.0/24 --exclude 10.10.10.200-210"],
            [r"nmap\s+-sn"], how="Same hosts."),
        quiz("quiz", "Check your understanding", "What does -sn do?",
             ["Scans all ports", "Discovers hosts without a port scan", "Detects versions", "Sends nothing"], 1, "It stops after discovery."),
    ),
)

NMAP_PORTS = Lesson(
    slug="nmap-all-ports", tech="Nmap", title="The listener outside the top thousand", level="intermediate", minutes=15,
    summary="Scan every port of a server and record the one that should not be open.",
    simple="By default only common ports are checked; -p- checks all 65535.",
    analogy="Trying every window, not only the front door.",
    why="Forgotten services often listen on high ports.",
    words=(("open", "something answers"), ("closed", "refused"), ("filtered", "no answer: a firewall")),
    diagram="flowchart LR\n  d[\"default: top 1000\"] -.misses.-> hi[\"6379 redis\"]\n  all[\"-p-\"] --> hi",
    parts=(("-p-", "all ports", "blind spots"), ("approved list", "what should be open", "no judgement"), ("finding", "record", "nothing is fixed")),
    failures=(("Scan is slow", "timing", "-T4 on a fast LAN"), ("Everything filtered", "firewall", "that is a result"),
              ("Unexpected database", "bind address", "restrict it")),
    real_world="An unauthenticated data store reachable from the network is an urgent finding.",
    setup=no_setup, consoles=(("nmap", "nmap-enumerate-open-ports"),),
    steps=(
        run("default", "Default scan", "Scan web01 normally.", ["nmap 10.10.10.10"], [r"nmap\s+10\."], how="Note what appears."),
        task("full", "Scan everything", "Scan all TCP ports.", engine_task("nmap", "full", "find"), ["nmap -p- -T4 10.10.10.10"], ["-p-"]),
        task("record", "Record it", "Redis on 6379, critical.", all_tasks("nmap"),
             ["finding host=10.10.10.10 port=6379 service=redis risk=critical"], ["finding host= port= service= risk="]),
        run("verify", "Verify one port", "Confirm the state.", ["nmap -p 6379 10.10.10.10"], [r"nmap\s+-p\s+6379"], how="open."),
        quiz("quiz", "Check your understanding", "What does 'filtered' mean?",
             ["Port open", "Probes get no usable answer", "Service crashed", "Host down"], 1, "Usually a firewall drops them."),
    ),
)

_D = _truth("ws-dns-filter")

WIRESHARK = Lesson(
    slug="wireshark-dns-failures", tech="Wireshark", title="Why do names fail?", level="intermediate", minutes=20,
    summary="Filter a capture to the failed and unanswered DNS queries and name the two causes.",
    simple="A display filter hides everything except the packets that answer your question.",
    analogy="Searching a mailbox for bounced letters and letters with no reply.",
    why="'DNS is broken' has several different causes, and the capture tells them apart.",
    words=(("rcode", "DNS reply code"), ("NXDOMAIN", "no such name"), ("display filter", "what to show")),
    diagram="flowchart LR\n  c[\"client\"] --> i[\"internal resolver\"]\n  c --> p[\"public resolver: NXDOMAIN for internal names\"]\n  c --> d[\"dead resolver: silence\"]",
    parts=(("capture", "evidence", "opinions"), ("filter", "focus", "thousands of packets"), ("resolver settings", "who is asked", "internal names fail")),
    failures=(("NXDOMAIN", "is the name right and asked of the right server?", "fix name or resolver"), ("No reply", "server or path",
              "replace the resolver"), ("Intermittent", "several resolvers configured", "make them consistent")),
    real_world="Capture only what you are permitted to and treat the file as sensitive.",
    setup=no_setup, consoles=(("wireshark", "ws-dns-filter"),),
    steps=(
        task("rcode", "Failed responses", "Show only replies with an error code.", engine_task("wireshark", "rcode"),
             ['ws filter "dns.flags.rcode != 0"'], ["dns.flags.rcode"]),
        run("read", "Read them", "Look at the packets shown.", ["ws show"], [r"ws\s+show"], how="Note names, servers and frame numbers."),
        task("silent", "Unanswered queries", "Show queries with no response.", engine_task("wireshark", "silent"),
             ['ws filter "dns.response_missing"'], ["dns.response_missing"]),
        task("names", "Record the names", "Open the typo's NXDOMAIN frame and record typo_name, typo_frame and pub_name.",
             engine_task("wireshark", "names"),
             [f"ws select {_D['typo_frame']}",
              f"ws finding typo_name={_D['typo_name']} typo_frame={_D['typo_frame']} pub_name={_D['pub_name']}"],
             ["ws select FRAME", "ws finding name=value name=value"]),
        task("conclude", "Name the resolvers", "Record pub_resolver and dead_resolver.", all_tasks("wireshark"),
             [f"ws finding pub_resolver={_D['pub_ip']} dead_resolver={_D['dead']}"], ["Which address answered NXDOMAIN? Which never answered?"]),
        quiz("quiz", "Check your understanding", "An internal name gets NXDOMAIN from a public resolver. Why?",
             ["The name is wrong", "Public DNS does not know internal zones", "UDP is blocked", "The cache is full"], 1,
             "Ask the internal resolver."),
    ),
)

LESSONS = (DEVOPS, GITOPS, DEVSECOPS, SOC, NMAP_SWEEP, NMAP_PORTS, WIRESHARK)
