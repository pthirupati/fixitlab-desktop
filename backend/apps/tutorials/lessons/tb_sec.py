"""Track lessons: security, cybersecurity, SOC, forward deployed engineering and PeopleSoft.

The security exercises work on files of the lesson machine only; every address and name is from documentation ranges."""
from __future__ import annotations

import hashlib

from apps.labs.provisioner.simulation import lw_net
from apps.labs.provisioner.simulation.linux_labs import add_user, mkdir, mkfile

from ._kit import cat, files, has, lesson, run, task, write
from .track_kit import after
from .util import all_tasks, mode, text_of

_W = "/srv/case"


def _setup(**contents):
    return files(_W, **contents)


def _f(name: str) -> str:
    return f"{_W}/{name}"


def _lines(env, name: str) -> list[str]:
    return [x.strip() for x in (text_of(env, _f(name)) or "").splitlines() if x.strip()]


def _exactly(name: str, expected: list[str], why: str):
    def check(env):
        return sorted(_lines(env, name)) == sorted(expected), why
    return check


def _locked(*users: str):
    def check(env):
        still = [u for u in users if u not in env.state.users or not env.state.users[u].locked]
        return not still, f"The account {still[0] if still else ''} can still log in with its password."
    return check


def _dropped(address: str):
    """The firewall drops the address now and after a reload or reboot."""
    def check(env):
        wall = lw_net.fw(env.state)
        ok = all(any(address in rule and rule.rstrip().endswith("drop") for rule in wall[where]["public"]["rich"]) for where in ("run", "perm"))
        return ok, f"No firewall rule drops {address} both now and permanently."
    return check


def _drop_commands(address: str) -> list[str]:
    return [f"""firewall-cmd --permanent --add-rich-rule='rule family="ipv4" source address="{address}" drop'""",
            "firewall-cmd --reload", "firewall-cmd --list-rich-rules"]


# --------------------------------------------------------------------------- Security
def _host_setup(env):
    add_user(env.state, "deployer")
    mkdir(env.state, "/etc/ssh/sshd_config.d")
    mkdir(env.state, _W)
    mkfile(env.state, "/etc/ssh/sshd_config.d/10-lab.conf", "PermitRootLogin yes\nPasswordAuthentication yes\n", "644")
    mkfile(env.state, f"{_W}/api.token", "demo-token-not-real\n", "666")


SEC_PRODUCTION = lesson(
    "security-harden-and-evidence", "Security", "production", "Harden a server and keep the evidence",
    "Close remote root login, protect a token and record what changed.",
    simple="Hardening removes ways in that nobody needs, and writes down the result so it can be checked again.",
    analogy="Locking the unused doors and noting it in the building log.",
    why="Auditors and incident responders ask what the setting was and when it changed.",
    words={"hardening": "reducing attack surface", "baseline": "the agreed secure settings", "evidence": "proof of the state", "key login": "authentication without a password"},
    diagram="flowchart LR\n  base[\"baseline\"] --> check[\"compare\"] --> fix[\"change\"] --> verify[\"verify\"] --> ev[\"evidence.txt\"]",
    parts=[("sshd settings", "who can log in", "password guessing against root"), ("file modes", "who can read secrets", "any local user reads them"), ("evidence", "proof", "claims without support")],
    failures=[("Locked out", "was key login tested first?", "keep a session open while changing"), ("Setting not applied", "sshd -T", "an earlier file wins"), ("Mode returns", "a deploy rewrites it", "fix the deployment too")],
    real="Apply the baseline with configuration management so drift is corrected automatically.",
    setup=_host_setup, cwd=_W,
    steps=[
        run("audit", "Audit", "Read the drop-in and the token's permissions.", ["cat /etc/ssh/sshd_config.d/10-lab.conf", "ls -l"], [r"cat\s+/etc/ssh", r"ls\s+-l"],
            how="Root may log in and the token is world writable."),
        task("ssh", "Close the doors", "Set PermitRootLogin no and PasswordAuthentication no.",
             has("/etc/ssh/sshd_config.d/10-lab.conf", r"^PermitRootLogin no$", r"^PasswordAuthentication no$", why="Both settings must be no.", lacks=(r" yes$",)),
             ["sed -i 's/ yes$/ no/' /etc/ssh/sshd_config.d/10-lab.conf"], ["sed -i on the drop-in."]),
        task("token", "Protect the token", "Only its owner may read or write it.",
             lambda env: (mode(env, _f("api.token")) == "600", "api.token should be mode 600."), ["chmod 600 api.token"], ["chmod 600"]),
        task("evidence", "Record the evidence", "Write the two settings into evidence.txt.",
             after(has(_f("evidence.txt"), r"PermitRootLogin no", r"PasswordAuthentication no", why="evidence.txt should show both settings."),
                   (r"(?:cat|grep)\b.*10-lab\.conf", "a command that reads the drop-in")),
             ["cat /etc/ssh/sshd_config.d/10-lab.conf > evidence.txt"], ["Redirect cat."]),
    ],
    ask=("Before disabling password login you should", "Confirm key login works", ["Reboot", "Delete all users", "Open the firewall"], "Otherwise you lock yourself out."),
)

# --------------------------------------------------------------------------- Cybersecurity
_DOC = "Pay 100 to account 4411\n"


def _integrity_setup(env):
    good = hashlib.sha256(_DOC.encode()).hexdigest()
    _setup(payment__txt="Pay 900 to account 9999\n", original__sha256=f"{good}  payment.txt\n", payment__bak=_DOC)(env)


CY_BEGINNER = lesson(
    "cyber-confidentiality-integrity", "Cybersecurity", "beginner", "Confidentiality, integrity, availability",
    "Detect that a file was altered and restore it from a good copy.",
    simple="Security protects three things: who can read, whether it was changed, and whether it is there when needed.",
    analogy="A sealed letter: nobody reads it, the seal shows tampering, and it arrives.",
    why="Every control you meet serves at least one of the three.",
    words={"confidentiality": "only the right people read", "integrity": "no unnoticed change", "availability": "usable when needed", "hash": "fingerprint of content"},
    diagram="flowchart TB\n  asset[\"payment file\"] --> c[\"confidentiality: permissions, encryption\"]\n  asset --> i[\"integrity: hashes, signatures\"]\n  asset --> a[\"availability: backups\"]",
    parts=[("hash record", "detects change", "tampering unnoticed"), ("backup", "restores", "data lost"), ("permissions", "limit access", "anyone edits")],
    failures=[("Check FAILED", "the content differs", "restore and find who changed it"), ("Hash also altered", "stored beside the file", "keep hashes somewhere else"), ("Backup is bad too", "verify it", "test restores")],
    real="Signed and offline backups keep an attacker from altering the evidence and the copy together.",
    setup=_integrity_setup, cwd=_W,
    steps=[
        run("check", "Verify integrity", "Fingerprint the file and read the recorded hash.", ["sha256sum payment.txt", "cat original.sha256"],
            [r"sha256sum\s+\S*payment\.txt", r"cat\s+\S*original\.sha256"], how="The two hashes differ: the file was changed."),
        run("diff", "See what differs", "Compare with the backup.", ["cat payment.txt payment.bak"], [r"cat\s+payment"], how="Amount and account."),
        task("restore", "Restore", "Put the good copy back.", _exactly("payment.txt", [_DOC.strip()], "payment.txt should match the good copy."),
             ["cp payment.bak payment.txt"], ["cp"]),
        task("protect", "Limit writing", "Make payment.txt read-only for everyone.", lambda env: (mode(env, _f("payment.txt")) == "444", "payment.txt should be mode 444."),
             ["chmod 444 payment.txt"], ["chmod 444"]),
    ],
    ask=("A website is flooded and unreachable. Which property is hit?", "Availability", ["Confidentiality", "Integrity", "None"], "Users cannot use it."),
)

_MAIL = ("From: it-support@examp1e.test\nSubject: URGENT password expires today\nLink: http://198.51.100.23/login\n"
         "Body: Reply with your password within 1 hour.\n")

CY_INTERMEDIATE = lesson(
    "cyber-spot-phishing", "Cybersecurity", "intermediate", "Take a phishing mail apart",
    "Collect the indicators, block them and tell people.",
    simple="A phishing message pretends to be someone you trust so that you hand over access.",
    analogy="A caller claiming to be your bank and asking for your PIN.",
    why="Stolen credentials open many real incidents.",
    words={"indicator": "a clue such as a domain or address", "lookalike domain": "a near copy of a real name", "MFA": "a second proof of identity", "report": "tell the security team"},
    diagram="flowchart LR\n  mail --> user{\"suspicious?\"} -->|report| sec[\"security team\"] --> block[\"block domain and address\"] --> warn[\"warn staff\"]",
    parts=[("sender domain", "who really sent it", "trusting the display name"), ("link target", "where it leads", "credentials stolen"), ("blocklist", "stops repeats", "others click")],
    failures=[("Someone entered a password", "when and where", "reset it and revoke sessions"), ("Mail keeps arriving", "new sender names", "block on the address and URL"), ("Nobody reports", "it is hard or blamed", "make reporting easy and thank people")],
    real="Phishing resistant MFA such as security keys defeats most credential theft.",
    setup=_setup(mail__txt=_MAIL), cwd=_W,
    steps=[
        cat("mail.txt", "Urgency, a lookalike domain, a raw address, a request for a password.", "Read the message"),
        task("iocs", "List the indicators", "Write examp1e.test and 198.51.100.23 into indicators.txt, one per line.",
             after(_exactly("indicators.txt", ["examp1e.test", "198.51.100.23"], "indicators.txt needs exactly the domain and the address."),
                   (r"cat\b.*mail\.txt", "cat mail.txt")),
             write("indicators.txt", "examp1e.test", "198.51.100.23"), ["Look at the sender and the link."]),
        task("sinkhole", "Sinkhole the domain", "Make examp1e.test resolve to 0.0.0.0 on this machine with a line in /etc/hosts.",
             has("/etc/hosts", r"^0\.0\.0\.0\s+examp1e\.test\b", why="/etc/hosts needs the line: 0.0.0.0 examp1e.test"),
             ["echo '0.0.0.0 examp1e.test' >> /etc/hosts", "getent hosts examp1e.test"], ["Append with >>, never overwrite /etc/hosts."]),
        task("block", "Block the address", "Add a firewalld rich rule that drops 198.51.100.23, permanently, and load it.", _dropped("198.51.100.23"),
             _drop_commands("198.51.100.23"), ["firewall-cmd --permanent --add-rich-rule='rule family=\"ipv4\" source address=\"ADDRESS\" drop'",
                                              "--permanent is not in force until firewall-cmd --reload."]),
        task("warn", "Warn staff", "Write warning.txt that tells people not to reply with a password and to report it.",
             has(_f("warning.txt"), r"(?i)password", r"(?i)report", why="The warning needs the words password and report."),
             ["echo 'Do not reply with your password. Report the message to security.' > warning.txt"], ["Short and clear."]),
    ],
    ask=("Which is the strongest sign in this mail?", "It asks you to send your password", ["It has a subject", "It has a link at all", "It is short"], "Legitimate support does not ask for it."),
)

_ACCESS = "".join([f"203.0.113.9 GET /search?q=1%27%20OR%201=1-- 200\n", "203.0.113.9 GET /admin 403\n", "203.0.113.9 GET /../../etc/passwd 400\n",
                   "192.0.2.10 GET /index.html 200\n", "192.0.2.11 GET /search?q=disk 200\n", "203.0.113.9 GET /search?q=UNION%20SELECT 200\n"])

CY_ADVANCED = lesson(
    "cyber-web-attack-logs", "Cybersecurity", "advanced", "Find an attack in web logs",
    "Separate hostile requests from normal ones and write a detection.",
    simple="Attacks leave patterns in the requests: quote characters, UNION SELECT, or ../ to climb folders.",
    analogy="Someone trying every door handle shows up on the camera.",
    why="Detection is how you learn that prevention was tested.",
    words={"SQL injection": "altering a query through input", "path traversal": "reading outside the web folder", "WAF": "filter in front of the app", "status code": "what the server answered"},
    diagram="flowchart LR\n  attacker --> waf[\"WAF rule\"] --> web --> app --> db\n  web --> log[\"access log\"] --> detect[\"detection\"]",
    parts=[("access log", "what was asked", "blind"), ("pattern", "finds hostile input", "noise or misses"), ("rule", "blocks or alerts", "repeats succeed")],
    failures=[("Too many hits", "pattern too broad", "narrow it"), ("Attack missed", "URL encoded", "match encoded forms"), ("A 200 to an injection", "the app may be vulnerable", "fix the code, not only the filter")],
    real="A WAF buys time; parameterised queries fix the flaw.",
    setup=_setup(access__log=_ACCESS), cwd=_W,
    steps=[
        cat("access.log", "One address behaves unlike the others.", "Read the log"),
        run("count", "Who sends what?", "Count requests per address.", ["awk '{print $1}' access.log | sort | uniq -c"], [r"awk\b"], how="203.0.113.9 stands out."),
        task("extract", "Extract the hostile requests", "Put lines with OR%201=1, UNION or ../ into hostile.txt.",
             after(lambda env: (len(_lines(env, "hostile.txt")) == 3 and all(x.startswith("203.0.113.9") for x in _lines(env, "hostile.txt")), "hostile.txt should hold the three hostile lines."),
                   (r"grep\b.*access\.log", "a grep of access.log")),
             ["grep -E 'OR%201=1|UNION|\\.\\./' access.log > hostile.txt"], ["grep -E with | between patterns; escape the dots."]),
        task("rule", "Write a detection", "Save the pattern to rule.txt.",
             after(has(_f("rule.txt"), r"UNION", r"\\\.\\\./", why="rule.txt needs UNION and the escaped ../ pattern."),
                   (r"grep\s+-E\b.*UNION.*access\.log", "the same expression with grep -E on access.log")),
             ["echo 'OR%201=1|UNION|\\.\\./' > rule.txt"], ["The same expression as your grep."]),
    ],
    ask=("An injection request returned 200. What does it mean?", "It was served, so the application must be checked", ["It was blocked", "It is harmless", "The log is wrong"], "200 is not proof of success, but it needs checking."),
)

_TL = ("2026-12-29T02:14:05Z login-failed svc-backup from 203.0.113.50\n"
       "2026-12-29T02:16:40Z login-ok svc-backup from 203.0.113.50\n"
       "2026-12-29T02:18:02Z useradd support2 by svc-backup\n"
       "2026-12-29T02:25:11Z outbound 4.2GB to 203.0.113.50\n")


def _incident_setup(env):
    for user in ("svc-backup", "support2", "alice"):
        add_user(env.state, user)
    _setup(events__log=_TL)(env)


def _contained(env):
    ok, why = _locked("svc-backup", "support2")(env)
    if not ok:
        return ok, why
    if env.state.users["alice"].locked:
        return False, "alice is not part of the incident; unlock her account."
    shells = [u for u in ("svc-backup", "support2") if not env.state.users[u].shell.endswith(("nologin", "false"))]
    return not shells, f"{shells[0] if shells else ''} still has a login shell: an SSH key would still get in."


CY_PRODUCTION = lesson(
    "cyber-incident-response", "Cybersecurity", "production", "Contain an intrusion and keep evidence",
    "Preserve logs, disable the right accounts and write the timeline.",
    simple="Response has an order: keep the evidence, stop the damage, remove the attacker, recover, learn.",
    analogy="At a fire you do not sweep before the investigator has looked.",
    why="Hasty cleanup destroys the only record of what was taken.",
    words={"containment": "stop it spreading", "eradication": "remove the foothold", "chain of custody": "proof evidence was not altered", "timeline": "events in order"},
    diagram="flowchart LR\n  prep --> detect --> preserve[\"preserve\"] --> contain --> eradicate --> recover --> learn --> prep",
    parts=[("evidence copy with hash", "trustworthy record", "disputed facts"), ("account disable", "stops reuse", "attacker returns"), ("timeline", "shared understanding", "missed steps")],
    failures=[("Attacker returns", "another account or key", "search for everything they created"), ("Logs gone", "not collected off host", "ship logs centrally"), ("Wrong account disabled", "read the events", "follow the evidence")],
    real="Legal and communication duties start early; follow your organisation's incident plan.",
    setup=_incident_setup, cwd=_W,
    steps=[
        cat("events.log", "Guessing, success, a new account, a large upload.", "Read the events"),
        task("preserve", "Preserve first", "Copy events.log to evidence.log and record its hash in evidence.sha256.",
             lambda env: (text_of(env, _f("evidence.log")) == text_of(env, _f("events.log")) and hashlib.sha256((text_of(env, _f("events.log")) or "").encode()).hexdigest() in (text_of(env, _f("evidence.sha256")) or ""),
                          "Need evidence.log identical to events.log and its sha256 in evidence.sha256."),
             ["cp events.log evidence.log", "sha256sum evidence.log > evidence.sha256"], ["cp, then sha256sum."]),
        task("contain", "Contain", "Lock the passwords of svc-backup and support2 and take away their login shells. Leave alice alone.", _contained,
             ["usermod -L -s /sbin/nologin svc-backup", "usermod -L -s /sbin/nologin support2", "getent passwd svc-backup support2 alice"],
             ["usermod -L locks the password only; -s /sbin/nologin also stops a key login."]),
        task("timeline", "Write the timeline", "report.txt needs the first failure time, the new account and the data sent.",
             after(has(_f("report.txt"), r"02:14", r"support2", r"4\.2", why="Include 02:14, support2 and 4.2GB."), (r"cat\b.*events\.log", "cat events.log")),
             ["echo '02:14 first failed login, 02:18 support2 created, 02:25 4.2GB left.' > report.txt"], ["Times in UTC."]),
    ],
    ask=("Why hash the copied log?", "To show later that it was not changed", ["To encrypt it", "To compress it", "To delete it safely"], "Integrity of evidence matters."),
)

# --------------------------------------------------------------------------- SOC
_AUTH = "".join([f"Dec 29 03:0{i} web01 sshd: Failed password for root from 198.51.100.7\n" for i in range(5)]
                + ["Dec 29 03:06 web01 sshd: Accepted password for root from 198.51.100.7\n",
                   "Dec 29 03:07 web01 sshd: Failed password for alice from 192.0.2.20\n",
                   "Dec 29 03:08 web01 sshd: Accepted publickey for alice from 192.0.2.20\n"])

SOC_INTERMEDIATE = lesson(
    "soc-triage-an-alert", "SOC", "intermediate", "True positive or noise?",
    "Triage a failed-login alert and escalate the one that succeeded.",
    simple="An alert is a question. Triage answers it from the logs: who, from where, and did it work?",
    analogy="A car alarm: check whether a window is broken before ignoring it.",
    why="Analysts drown if they treat every alert the same, and miss incidents if they close them unread.",
    words={"triage": "first assessment", "true positive": "the alert is real", "escalate": "hand to incident response", "enrichment": "adding context"},
    diagram="flowchart LR\n  logs --> siem[\"SIEM rule\"] --> alert --> triage{\"succeeded?\"}\n  triage -->|yes| ir[\"incident\"]\n  triage -->|no| close[\"close with note\"]",
    parts=[("log source", "raw facts", "no alert"), ("rule", "raises the question", "silent attack"), ("case note", "records the decision", "repeated work")],
    failures=[("Many failures, no success", "search for Accepted", "note and block"), ("Success after failures", "same source?", "escalate now"), ("Known user typo", "one failure then key login", "close as benign")],
    real="Write why you closed an alert; the next analyst relies on it.",
    setup=_setup(auth__log=_AUTH), cwd=_W,
    steps=[
        run("count", "Count failures by source", "Which address fails most?", ["grep 'Failed' auth.log | awk '{print $NF}' | sort | uniq -c"], [r"grep\s+.*Failed"], how="Five from 198.51.100.7."),
        run("success", "Did it work?", "Search for accepted logins.", ["grep 'Accepted' auth.log"], [r"grep\s+.*Accepted"], how="Root was accepted from the same address."),
        task("verdict", "Record the verdict", "verdict.txt: the source address, the account and 'escalate'.",
             after(has(_f("verdict.txt"), r"198\.51\.100\.7", r"root", r"(?i)escalate", why="Need the address, root and escalate."), (r"grep\\b.*Failed.*auth\\.log", "a search for the failed logins"), (r"grep\\b.*Accepted.*auth\\.log", "a search for the accepted logins")),
             ["echo 'true positive: 198.51.100.7 guessed root and logged in. escalate' > verdict.txt"], ["Say what, who and what next."]),
        task("benign", "Close the benign one", "benign.txt: alice's address and why it is harmless (key).",
             after(has(_f("benign.txt"), r"192\.0\.2\.20", r"(?i)key", why="Name 192.0.2.20 and the key login."), (r"grep\\b.*Failed.*auth\\.log", "a search for the failed logins"), (r"grep\\b.*Accepted.*auth\\.log", "a search for the accepted logins")),
             ["echo '192.0.2.20: one typo, then alice used her key. benign' > benign.txt"], ["Look at the last line."]),
    ],
    ask=("Which finding makes it urgent?", "A successful login after the failures", ["The number of log lines", "The hostname", "The time zone"], "The attempt worked."),
)

_PROC = "host=ws14 parent=winword.exe child=powershell.exe args=-enc\nhost=ws15 parent=explorer.exe child=notepad.exe args=notes.txt\nhost=ws16 parent=winword.exe child=splwow64.exe args=print\n"

SOC_ADVANCED = lesson(
    "soc-write-a-detection", "SOC", "advanced", "Write and tune a detection",
    "Detect a document spawning a shell without flagging normal printing.",
    simple="A detection describes behaviour, such as a word processor starting a command shell.",
    analogy="A librarian does not expect a book to start a chainsaw.",
    why="Behaviour rules catch new malware that file signatures miss.",
    words={"detection rule": "condition that raises an alert", "false positive": "alert on harmless activity", "process tree": "who started what", "tuning": "reducing noise safely"},
    diagram="flowchart TB\n  doc[\"winword.exe\"] --> ps[\"powershell.exe -enc\"] --> net[\"network\"]\n  doc --> print[\"splwow64.exe (normal)\"]",
    parts=[("parent", "context", "cannot tell normal from odd"), ("child", "the action", "miss"), ("test data", "proves the rule", "blind changes")],
    failures=[("Rule fires on printing", "only the parent is matched", "require a shell child"), ("Missed cmd.exe", "only one shell listed", "include cmd and powershell"), ("Silenced too much", "broad exclusion", "exclude narrowly")],
    real="Keep detections in version control with test events for hit and miss.",
    setup=_setup(process__log=_PROC), cwd=_W,
    steps=[
        cat("process.log", "Three process starts.", "Read the events"),
        run("broad", "Try a broad rule", "Match the parent only.", ["grep -c 'parent=winword.exe' process.log"], [r"grep\s+-c"], how="2, one of them is printing."),
        task("rule", "Write the rule", "Save a regular expression to rule.txt: parent winword.exe and child powershell.exe or cmd.exe.",
             after(has(_f("rule.txt"), r"parent=winword\.exe child=\(powershell\|cmd\)", why="rule.txt: parent=winword.exe child=(powershell|cmd)"),
                   (r"cat\b.*process\.log", "cat process.log")),
             ["echo 'parent=winword.exe child=(powershell|cmd)' > rule.txt"], ["Use (a|b)."]),
        task("test", "Test it", "Run it and save the hits to hits.txt.",
             after(lambda env: (len(_lines(env, "hits.txt")) == 1 and "ws14" in _lines(env, "hits.txt")[0], "hits.txt should hold only the ws14 event."),
                   (r"grep\s+-E\b.*process\.log", "grep -E with your rule on process.log")),
             ["grep -E 'parent=winword.exe child=(powershell|cmd)' process.log > hits.txt"], ["grep -E with the expression in quotes."]),
    ],
    ask=("Why require the child process too?", "Word starts harmless helpers", ["It is faster", "Parents are unreliable", "SIEMs require two fields"], "Specific behaviour, less noise."),
)

_ALERT = "alert=ransomware-note host=fs01 address=192.0.2.51 user=bob share=finance time=04:12Z\n"


def _ransomware_setup(env):
    for user in ("bob", "carol"):
        add_user(env.state, user)
    _setup(alert__txt=_ALERT, backups__txt="nightly-28 immutable verified\nnightly-29 online encrypted\n")(env)


def _only_bob(env):
    ok, why = _locked("bob")(env)
    if ok and env.state.users["carol"].locked:
        return False, "carol is not named in the alert; unlock her account."
    return ok, why

SOC_PRODUCTION = lesson(
    "soc-contain-ransomware", "SOC", "production", "Run the playbook under pressure",
    "Isolate the host, disable the account, check backups and hand over.",
    simple="A playbook is the agreed list of actions for one kind of incident, so nobody invents it at 4 a.m.",
    analogy="A fire drill card on the wall.",
    why="Minutes decide how far ransomware spreads.",
    words={"playbook": "agreed response steps", "isolate": "cut a host off the network", "immutable backup": "a copy that cannot be altered", "handover": "what the next shift needs"},
    diagram="flowchart LR\n  alert --> confirm --> isolate[\"isolate fs01\"] --> disable[\"disable bob\"] --> backups[\"check backups\"] --> handover",
    parts=[("isolation", "stops spread", "more shares encrypted"), ("account disable", "removes access", "continues elsewhere"), ("clean backup", "recovery", "pay or lose")],
    failures=[("Host powered off", "memory evidence lost", "isolate instead"), ("Backups encrypted too", "reachable and writable", "keep offline or immutable copies"), ("Two people change the same thing", "no lead", "name an incident lead")],
    real="Do not restore onto a network the attacker still controls.",
    setup=_ransomware_setup, cwd=_W,
    steps=[
        cat("alert.txt", "Host, user and share.", "Read the alert"),
        task("isolate", "Cut the host off", "This server is the file gateway. Drop all traffic from fs01 (the address is in the alert), permanently and now.",
             after(_dropped("192.0.2.51"), (r"cat\b.*alert\.txt", "cat alert.txt")), _drop_commands("192.0.2.51"),
             ["Do not power fs01 off.", "A firewalld rich rule with source address and drop, then --reload."]),
        task("account", "Disable the account", "Lock bob on this gateway. carol keeps working.", _only_bob,
             ["usermod -L -s /sbin/nologin bob", "getent passwd bob carol"], ["usermod -L locks, -s /sbin/nologin also stops key logins."]),
        run("backups", "Check backups", "Which copy is usable?", ["grep verified backups.txt"], [r"grep\s+.*backups"], how="The immutable one from the 28th."),
        task("handover", "Hand over", "handover.txt: host, user and the backup to restore.",
             after(has(_f("handover.txt"), r"fs01", r"bob", r"nightly-28", why="Name fs01, bob and nightly-28."), (r"(?:grep|cat)\b.*backups\.txt", "a command that reads backups.txt")),
             ["echo 'fs01 isolated, bob disabled, restore from nightly-28 after cleanup.' > handover.txt"], ["One clear paragraph."]),
    ],
    ask=("Why isolate and not power off?", "Memory holds evidence", ["Power off is slower", "Isolation decrypts files", "Licences require it"], "Keep the evidence and stop the spread."),
)

# --------------------------------------------------------------------------- Forward deployed engineering
FDE_BEGINNER = lesson(
    "fde-discovery-notes", "Forward deployed engineering", "beginner", "Understand the problem before the solution",
    "Turn a customer's wish into a problem, a user and a measure.",
    simple="A forward deployed engineer works beside the customer and builds what their work actually needs.",
    analogy="A doctor asks where it hurts before writing a prescription.",
    why="Teams often build exactly what was asked and not what was needed.",
    words={"discovery": "learning the real work", "user": "who does the task", "success measure": "a number that should change", "scope": "what is in and out"},
    diagram="flowchart LR\n  req[\"we want a dashboard\"] --> why[\"why? who?\"] --> prob[\"problem\"] --> measure[\"success measure\"] --> build",
    parts=[("problem statement", "shared aim", "features without purpose"), ("named user", "someone to test with", "nobody adopts it"), ("measure", "done is visible", "endless polish")],
    failures=[("Customer is unhappy with what they asked for", "was the task observed?", "watch the work"), ("Scope grows weekly", "nothing is written", "agree in and out"), ("No adoption", "users never consulted", "test with them early")],
    real="Send your notes back to the customer and ask them to correct them.",
    setup=_setup(meeting__txt="Ops lead: we want a dashboard. Night shift checks 40 servers by hand every 2 hours, takes 30 minutes.\n"), cwd=_W,
    steps=[
        cat("meeting.txt", "The wish and the work behind it.", "Read the notes"),
        task("problem", "State the problem", "brief.txt needs a line starting problem: about checking servers by hand.",
             after(has(_f("brief.txt"), r"^problem: .*(hand|manual)", why="Add: problem: ... by hand ..."), (r"cat\b.*meeting\.txt", "cat meeting.txt")), ["echo 'problem: night shift checks 40 servers by hand' > brief.txt"], ["Describe the pain, not the screen."]),
        task("user", "Name the user", "Add a user: line.", has(_f("brief.txt"), r"^user: .*night", why="Add: user: night shift"), ["echo 'user: night shift operator' >> brief.txt"], ["Who does it?"]),
        task("measure", "Set the measure", "Add a measure: line with a number of minutes.", has(_f("brief.txt"), r"^measure: .*\d+ minutes", why="Add: measure: ... N minutes"),
             ["echo 'measure: check takes under 2 minutes instead of 30 minutes' >> brief.txt"], ["From 30 minutes to what?"]),
    ],
    ask=("The customer asks for a dashboard. First step?", "Learn what decision or task it serves", ["Pick a chart library", "Estimate the price", "Start coding"], "The task defines the solution."),
)

_FEED = "id,site,temp\n1,lon,21\n2,LON,22\n2,LON,22\n3,fra,\n4,fra,19\n"

FDE_ADVANCED = lesson(
    "fde-idempotent-integration", "Forward deployed engineering", "advanced", "A load that can be run twice",
    "Normalise, deduplicate and prove a rerun changes nothing.",
    simple="Customer systems resend data. A good integration gives the same result however often it runs.",
    analogy="Pressing the lift button twice does not call two lifts.",
    why="Retries are normal; duplicated invoices or readings are not.",
    words={"idempotent": "repeatable without extra effect", "natural key": "the field that identifies a record", "normalise": "one spelling", "reconciliation": "counts that match"},
    diagram="flowchart LR\n  feed --> norm[\"lower case\"] --> dedup[\"unique by id\"] --> rej[\"reject incomplete\"] --> target",
    parts=[("normalisation", "one spelling", "split groups"), ("unique key", "no duplicates", "double counting"), ("reject file", "visible gaps", "silent loss")],
    failures=[("Totals double", "ran twice with append", "overwrite or upsert by key"), ("Two sites for one", "case differs", "normalise"), ("Rows missing", "not reconciled", "count in, out and rejected")],
    real="Keep the raw file, the output and the rejects for every run.",
    setup=_setup(feed__csv=_FEED), cwd=_W,
    steps=[
        cat("feed.csv", "A duplicate, mixed case and a missing value.", "Read the feed"),
        task("clean", "Build the output", "Write clean.csv: rows with a temperature, lower-case, unique, without header. Use > so a rerun replaces it.",
             _exactly("clean.csv", ["1,lon,21", "2,lon,22", "4,fra,19"], "clean.csv needs rows 1, 2 and 4 once each, lower case."),
             ["grep -E '^[0-9]+,[A-Za-z]+,[0-9]+$' feed.csv | tr 'A-Z' 'a-z' | sort -u > clean.csv"], ["grep, tr, sort -u."]),
        run("rerun", "Run it again", "The same command, the same result.", ["grep -E '^[0-9]+,[A-Za-z]+,[0-9]+$' feed.csv | tr 'A-Z' 'a-z' | sort -u > clean.csv", "wc -l clean.csv"],
            [r"grep\s+-E", r"wc\s+-l"], how="Still 3."),
        task("reject", "Keep the reject", "Put the row without a temperature into rejects.csv.", after(_exactly("rejects.csv", ["3,fra,"], "rejects.csv should hold row 3."), (r"(?:grep|awk)\b.*feed\.csv", "a filter of feed.csv")),
             ["grep ',$' feed.csv > rejects.csv"], ["Lines ending in a comma."]),
    ],
    ask=("What makes this load safe to rerun?", "It rebuilds the output from the input", ["It runs quickly", "It uses sort", "It has a header"], "Same input, same output."),
)

_RUNBOOK = r"(?im)^rollback: \S+"

FDE_PRODUCTION = lesson(
    "fde-go-live-handover", "Forward deployed engineering", "production", "Go live and hand it over",
    "Prove readiness, write the rollback and name the owner.",
    simple="Delivery ends when the customer can run it without you.",
    analogy="A builder hands over keys, drawings and the fuse box map.",
    why="An integration only one person understands fails on their holiday.",
    words={"go-live": "first real use", "runbook": "how to operate and repair", "owner": "who is responsible", "rollback": "return to the old way"},
    diagram="flowchart LR\n  test[\"acceptance\"] --> ready{\"checks pass?\"} --> live --> watch[\"monitor\"] --> hand[\"handover\"]\n  live -. problem .-> rb[\"rollback\"]",
    parts=[("acceptance evidence", "agreed proof", "disputes"), ("rollback", "safety", "stuck on a bad day"), ("owner", "accountability", "alerts ignored")],
    failures=[("No one answers the alert", "no owner", "name one"), ("Cannot undo", "old process removed", "keep it until accepted"), ("Secrets sent by mail", "no secret store", "rotate and move them")],
    real="Do the handover as a rehearsal: the customer runs the steps while you watch.",
    setup=_setup(checks__txt="backup: done\nacceptance: pending\nmonitoring: pending\n"), cwd=_W,
    steps=[
        cat("checks.txt", "Two checks are open.", "Read the checklist"),
        task("close", "Close the checks", "Mark acceptance and monitoring done.", after(_exactly("checks.txt", ["backup: done", "acceptance: done", "monitoring: done"], "All three checks must be done."),
                   (r"cat\b.*checks\.txt", "cat checks.txt")),
             ["sed -i 's/pending$/done/' checks.txt"], ["Only after the evidence exists."]),
        task("runbook", "Write the runbook", "runbook.txt needs start:, rollback: and owner: lines.",
             has(_f("runbook.txt"), r"^start: \S+", r"^rollback: \S+", r"^owner: \S+", why="Need start:, rollback: and owner: lines."),
             write("runbook.txt", "start: run the nightly load job", "rollback: restore the previous file and rerun", "owner: customer operations team"), ["Three lines."]),
        run("show", "Read it as the customer", "Could you follow it at night?", ["cat runbook.txt"], [r"cat\s+\S*runbook"], how="Short and complete."),
    ],
    ask=("When is delivery complete?", "When the customer can operate and roll it back", ["At the first demo", "When code is merged", "When invoiced"], "Ownership has moved."),
)

# --------------------------------------------------------------------------- PeopleSoft
_PS = "/home/psadm2/ps_config"
_APPCFG = ("[PSAPPSRV]\nMin Instances=1\nMax Instances=1\n\n[JOLT Listener]\nAddress=%PS_MACH%\nPort=9000\n")
_WEBCFG = "psserver=appsrv01:9100\n"


def _ps_setup(env):
    mkdir(env.state, _PS)
    mkfile(env.state, f"{_PS}/psappsrv.cfg", _APPCFG)
    mkfile(env.state, f"{_PS}/configuration.properties", _WEBCFG)


PSFT_BEGINNER = lesson(
    "peoplesoft-architecture", "PeopleSoft", "beginner", "Browser, web server, application server, database",
    "Follow a request through the tiers and fix a port mismatch.",
    simple="PeopleSoft splits work into tiers. The web server passes requests to the application server, which talks to the database.",
    analogy="Waiter, kitchen and storeroom.",
    why="Most sign-in failures are one tier not reaching the next.",
    words={"PIA": "the Pure Internet Architecture web tier", "Tuxedo": "runs application server processes", "JOLT": "the port the web server connects to", "PeopleTools": "the underlying platform"},
    diagram="flowchart LR\n  browser --> pia[\"web server (PIA)\"] -->|\"JOLT port\"| app[\"application server (Tuxedo)\"] --> db[\"database\"]\n  prcs[\"process scheduler\"] --> db",
    parts=[("web server", "serves pages", "no sign-in page"), ("application server", "business logic", "errors after sign-in"), ("database", "data and metadata", "nothing works")],
    failures=[("Cannot connect to application server", "compare psserver with the JOLT port", "make them match"), ("Domain down", "psadmin status", "start it"), ("Change ignored", "not reconfigured or restarted", "restart the domain")],
    real="configuration.properties lists the application servers the web tier may use.",
    setup=_ps_setup, cwd=_PS,
    steps=[
        run("app", "Read the JOLT listener", "On which port does the application server listen?", ["grep -A 2 'JOLT Listener' psappsrv.cfg"], [r"grep\s+.*JOLT"], how="9000."),
        run("web", "Read the web setting", "Where does the web server connect?", ["cat configuration.properties"], [r"cat\s+\S*configuration"], how="Port 9100: wrong."),
        task("fix", "Make them match", "Point psserver at appsrv01:9000.", has(f"{_PS}/configuration.properties", r"^psserver=appsrv01:9000$", why="psserver should be appsrv01:9000."),
             ["sed -i 's/:9100/:9000/' configuration.properties"], ["Change the web side to the listener's port."]),
        run("verify", "Verify", "Read it back.", ["cat configuration.properties"], [r"cat\s+\S*configuration"], how="Matches the listener."),
    ],
    ask=("Which tier does the browser talk to?", "The web server", ["The database", "Tuxedo directly", "The process scheduler"], "The web server forwards to the application server."),
)

PSFT_ADVANCED = lesson(
    "peoplesoft-app-server-sizing", "PeopleSoft", "advanced", "Size application server processes",
    "Raise the number of PSAPPSRV instances within a safe range.",
    simple="Each PSAPPSRV process handles one service request at a time. Too few and users queue.",
    analogy="Checkout counters in a shop.",
    why="Slow pages at month end are often queuing in the application server.",
    words={"PSAPPSRV": "the main server process", "Min/Max Instances": "how many may run", "spawning": "starting extra processes when busy", "queue": "requests waiting"},
    diagram="flowchart LR\n  req[\"requests\"] --> q[\"queue\"] --> s1[\"PSAPPSRV 1\"] & s2[\"PSAPPSRV 2\"] & s3[\"PSAPPSRV n\"] --> db",
    parts=[("Min Instances", "always running", "cold start delays"), ("Max Instances", "ceiling", "queues or memory pressure"), ("restart", "loads the file", "old values remain")],
    failures=[("Requests queue", "tmadmin printqueue", "add instances if the database can take it"), ("Host swaps", "too many processes", "lower the maximum"), ("Spawn never happens", "Min equals Max", "leave headroom")],
    real="More processes mean more database sessions; agree the number with the DBA.",
    setup=_ps_setup, cwd=_PS,
    steps=[
        cat("psappsrv.cfg", "One instance, minimum and maximum.", "Read the configuration"),
        task("min", "Keep two running", "Set Min Instances=3.", has(f"{_PS}/psappsrv.cfg", r"^Min Instances=3$", why="Set Min Instances=3."),
             ["sed -i 's/^Min Instances=1/Min Instances=3/' psappsrv.cfg"], ["More than one, so a long request does not block everyone."]),
        task("max", "Allow growth", "Set Max Instances=8.", has(f"{_PS}/psappsrv.cfg", r"^Max Instances=8$", why="Set Max Instances=8."),
             ["sed -i 's/^Max Instances=1/Max Instances=8/' psappsrv.cfg"], ["Above the minimum."]),
        run("check", "Review the section", "Read it back.", ["grep -A 2 PSAPPSRV psappsrv.cfg"], [r"grep\s+.*PSAPPSRV"], how="Then the domain must be restarted to load it."),
    ],
    ask=("When does the change take effect?", "After the domain is reconfigured or restarted", ["Immediately", "After a browser refresh", "Never"], "The domain reads its configuration at start."),
)

PSFT_PRODUCTION = lesson(
    "peoplesoft-scheduler-runbook", "PeopleSoft", "production", "Recover batch processing and prove it",
    "Restart a failed process scheduler domain and record the incident.",
    simple="Batch jobs such as payroll run in the process scheduler. If its domain is down they stay queued.",
    analogy="Orders piling up because the night crew is not there.",
    why="Missed batch windows have direct business impact.",
    words={"process scheduler": "runs batch work", "queued": "waiting for a server", "run status": "state of a request", "domain": "a configured set of server processes"},
    diagram="flowchart LR\n  user[\"run control\"] --> req[\"process request: Queued\"] --> prcs[\"PRCS domain\"] --> ae[\"Application Engine\"] --> db\n  prcs -. down .-> wait[\"stays queued\"]",
    parts=[("request table", "holds the queue", "nothing to run"), ("scheduler domain", "picks up work", "queued forever"), ("monitor", "shows state", "found by users")],
    failures=[("Jobs stay Queued", "server status", "start the scheduler domain"), ("Down again", "read scheduler logs", "fix the cause"), ("Job Error", "message log", "fix and rerun safely")],
    real="Before rerunning a payroll step, confirm whether it already committed.",
    consoles=(("peoplesoft", "psft-batch-queued-server-down"),),
    steps=[
        run("servers", "Check servers", "Which is down?", ["psft servers"], [r"psft\s+servers"], how="A scheduler is down."),
        run("requests", "Check the queue", "Requests waiting.", ["psft requests"], [r"psft\s+requests"], how="Queued."),
        task("start", "Start the domain", "Start the scheduler domain.", all_tasks("peoplesoft"), ["psft domain PRCS start PRCS_PSNT"], ["psft domain PRCS start DOMAIN"]),
        task("record", "Record it", "Write /root/incident.txt with the domain and the effect.",
             after(has("/root/incident.txt", r"PRCS_PSNT", r"(?i)queued", why="Name PRCS_PSNT and the queued jobs."),
                   (r"psft\s+servers", "psft servers"), (r"psft\s+requests", "psft requests")), ["echo 'PRCS_PSNT scheduler was down; batch jobs stayed queued.' > incident.txt"], ["Domain and impact."]),
    ],
    ask=("Jobs are Queued and no error is shown. What do you check first?", "Whether the process scheduler is running", ["The browser cache", "The web server logo", "DNS for users"], "Queued means nobody picked them up."),
)

LESSONS = (SEC_PRODUCTION, CY_BEGINNER, CY_INTERMEDIATE, CY_ADVANCED, CY_PRODUCTION, SOC_INTERMEDIATE, SOC_ADVANCED, SOC_PRODUCTION,
           FDE_BEGINNER, FDE_ADVANCED, FDE_PRODUCTION, PSFT_BEGINNER, PSFT_ADVANCED, PSFT_PRODUCTION)
