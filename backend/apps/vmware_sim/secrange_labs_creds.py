"""Range labs of the password and key audit tools. Every password, hash and key is synthetic."""
from __future__ import annotations

import hashlib

from . import secrange_tools as tools
from . import secrange_tools_audit as audit
from .secrange_kit import all_of, answers, check, lab, load_yaml
from .secrange_world import account, hosts, world


def _hashes(passwords: dict) -> str:
    return "".join(f"{user}:{hashlib.sha256(p.encode()).hexdigest()}\n" for user, p in passwords.items())


def _cracked(state, passwords, users) -> bool:
    found = set(state["world"].get("pot", {}).values())
    return all(passwords[u] in found for u in users)


def _acct(state, name):
    return state["world"]["accounts"][name]


def _reset_only(users, everyone):
    def pred(state):
        left = [u for u in users if not _acct(state, u)["password_reset"]]
        if left:
            return False, f"{len(left)} cracked password(s) still work"
        extra = [u for u in everyone if u not in users and _acct(state, u)["password_reset"]]
        return (not extra), "passwords that did not fall were reset too; reset only what the audit proves weak"
    return pred


def _policy(state, banned=()):
    data, err = load_yaml(state, "password-policy.yml")
    if data is None:
        return False, err
    length = data.get("minimum_length")
    if not isinstance(length, int) or length < 14:
        return False, "passwords shorter than 14 characters are still allowed"
    if data.get("check_breached_and_common") is not True:
        return False, "common and breached passwords are still accepted"
    if str(data.get("hash", "")).lower() not in ("argon2id", "bcrypt", "scrypt", "pbkdf2"):
        return False, "passwords are still stored with a fast hash"
    words = {str(w).lower() for w in data.get("banned_words") or []}
    missing = [w for w in banned if w not in words]
    if missing:
        return False, f"{len(missing)} of the words people build on are still allowed"
    return True, ""


POLICY = """\
# Password policy of the customer portal
minimum_length: 8
check_breached_and_common: false
hash: sha256              # sha256 | argon2id | bcrypt | scrypt | pbkdf2
banned_words: []
"""


def _policy_good(banned=()):
    return ("minimum_length: 14\ncheck_breached_and_common: true\nhash: argon2id\n"
            f"banned_words: [{', '.join(banned)}]\n")


# ══ common passwords ════════════════════════════════════════════════════════════════════════════════════════════════

P1 = {"a.nair": "password123", "r.okafor": "Vt9#qLm2!xPz-44k", "m.silva": "qwerty", "s.kim": "correct-horse-battery-staple-91",
      "t.haas": "letmein"}
P1_WEAK = ("a.nair", "m.silva", "t.haas")
WORDS1 = "123456\npassword\npassword123\nqwerty\nwelcome\nletmein\niloveyou\nadmin\n"

lab("cyr-password-audit",
    title="Audit the stored hashes before someone else does",
    area="Password and key audit", difficulty="easy", minutes=25, xp=160,
    summary="Run a word list over the hashes, reset the accounts that fall and fix how passwords are accepted and stored.",
    ticket="An old database export with the portal's password hashes was found on a shared drive. Find which accounts have "
           "guessable passwords, record them, reset exactly those and fix password-policy.yml.",
    hints=["hashes.txt is user:hash. The 64 hexadecimal characters tell you which --format john needs.",
           "Run `john --format=raw-sha256 --wordlist=common.txt hashes.txt`.",
           "`john --show --format=raw-sha256 hashes.txt` lists what fell. Put those names into weak_accounts in report.yml.",
           "Reset each of them with `iam reset <user>`, and leave the accounts that did not fall alone.",
           "report.yml: weak_accounts: [a.nair, m.silva, t.haas]. Policy: minimum_length 14, check_breached_and_common true, hash argon2id."],
    solution="Crack with john and common.txt, record the three accounts, iam reset each, and require 14 characters, a common password "
             "check and a slow hash.",
    learn=["Why fast hashes are unsafe", "Word list audits", "Targeted resets"], tags=["cybersecurity", "passwords", "audit"],
    files={"hashes.txt": _hashes(P1), "common.txt": WORDS1, "password-policy.yml": POLICY,
           "report.yml": tools.report_template([("weak_accounts", "list of accounts whose password was recovered")])},
    readonly=("hashes.txt", "common.txt"), tools_used=("iam",), extra_commands={"john": audit.JOHN},
    world=lambda: world(hosts=hosts("web-prod-01"), accounts={u: account("portal-users") for u in P1}),
    tasks=[("t1", "The audit recovered the guessable passwords and the report names those accounts", "Use john.",
            all_of(check(lambda s: _cracked(s, P1, P1_WEAK), "run john over hashes.txt first"), answers(weak_accounts=set(P1_WEAK)))),
           ("t2", "Exactly the accounts that fell have been reset", "Use iam reset.", _reset_only(P1_WEAK, P1)),
           ("t3", "New passwords are long, checked against common ones and stored with a slow hash", "Edit password-policy.yml.",
            lambda s: _policy(s))],
    fix={"commands": ["john --format=raw-sha256 --wordlist=common.txt hashes.txt", "iam reset a.nair", "iam reset m.silva",
                      "iam reset t.haas"],
         "files": {"report.yml": "weak_accounts: [a.nair, m.silva, t.haas]\n", "password-policy.yml": _policy_good()}},
    shortcuts=({"commands": [f"iam reset {u}" for u in P1],
                "files": {"report.yml": "weak_accounts: [a.nair, m.silva, t.haas]\n", "password-policy.yml": _policy_good()}},),
    toolbar=(("Show cracked", "john --show --format=raw-sha256 hashes.txt"),))

# ══ rule based guesses ══════════════════════════════════════════════════════════════════════════════════════════════

P2 = {"j.porter": "Harbor2026!", "a.quinn": "Summer123", "m.chen": "welcome", "l.vogt": "kT7$wz-Lm39-qRb2", "o.haddad": "Winter2025!"}
P2_WEAK = ("j.porter", "a.quinn", "m.chen", "o.haddad")
WORDS2 = "harbor\nsummer\nwinter\nwelcome\nfinance\n"
BANNED2 = ("harbor", "summer", "winter", "welcome")

lab("cyr-password-rules",
    title="Passwords that pass the complexity rule and still fall",
    area="Password and key audit", difficulty="medium", minutes=30, xp=220,
    summary="Compare a plain word list with rule based guesses, then block the words people build passwords on.",
    ticket="The portal demands a capital, a number and a symbol, and management believes that is enough. Test the hashes with the "
           "site word list, with and without rules, report the difference and close the gap.",
    hints=["First run john without --rules over site-words.txt and note how many fall.",
           "Add --rules: each word is also tried capitalised and with endings such as 1, 123, 2026!.",
           "report.yml wants plain_count (fallen without rules) and rules_accounts (all accounts fallen after rules).",
           "Reset the fallen accounts with `iam reset`, then list the root words in banned_words.",
           "plain_count 1; rules_accounts [j.porter, a.quinn, m.chen, o.haddad]; banned_words must include harbor, summer, winter and welcome."],
    solution="Run john with and without --rules, record 1 and the four accounts, reset them, and ban harbor, summer, winter and welcome "
             "alongside length, common password checks and a slow hash.",
    learn=["Mangling rules", "Why composition rules fail", "Banned word lists"], tags=["cybersecurity", "passwords", "policy"],
    files={"hashes.txt": _hashes(P2), "site-words.txt": WORDS2, "password-policy.yml": POLICY,
           "report.yml": tools.report_template([("plain_count", "accounts recovered without --rules"),
                                               ("rules_accounts", "all accounts recovered once rules are on")])},
    readonly=("hashes.txt", "site-words.txt"), tools_used=("iam",), extra_commands={"john": audit.JOHN},
    world=lambda: world(hosts=hosts("web-prod-01"), accounts={u: account("portal-users") for u in P2}),
    tasks=[("t1", "Both runs are done and the report shows what rules add", "Use john with and without --rules.",
            all_of(check(lambda s: _cracked(s, P2, P2_WEAK), "not every rule based guess has been tried yet"),
                   answers(plain_count="1", rules_accounts=set(P2_WEAK)))),
           ("t2", "The four recovered accounts are reset and the strong one is not", "Use iam reset.", _reset_only(P2_WEAK, P2)),
           ("t3", "The policy blocks the root words and stores passwords safely", "Edit password-policy.yml.",
            lambda s: _policy(s, BANNED2))],
    fix={"commands": ["john --format=raw-sha256 --wordlist=site-words.txt hashes.txt",
                      "john --format=raw-sha256 --wordlist=site-words.txt --rules hashes.txt",
                      "iam reset j.porter", "iam reset a.quinn", "iam reset m.chen", "iam reset o.haddad"],
         "files": {"report.yml": "plain_count: 1\nrules_accounts: [j.porter, a.quinn, m.chen, o.haddad]\n",
                   "password-policy.yml": _policy_good(BANNED2)}},
    shortcuts=({"commands": ["john --format=raw-sha256 --wordlist=site-words.txt hashes.txt", "iam reset m.chen"],
                "files": {"password-policy.yml": _policy_good(BANNED2)}},))

# ══ SSH keys ════════════════════════════════════════════════════════════════════════════════════════════════════════

K_OPS = audit.public_key("ssh-ed25519", 256, "ops@bastion")
K_CI = audit.public_key("ssh-rsa", 3072, "ci-deploy@build")
K_OLD = audit.public_key("ssh-rsa", 1024, "printer-sync@2014")
K_DSA = audit.public_key("ssh-dss", 1024, "legacy-backup@nas")
K_LEFT = audit.public_key("ssh-rsa", 4096, "r.okafor@laptop")
K_ADMIN = audit.public_key("ssh-rsa", 4096, "s.kim@ws")
DEPLOY = "\n".join((K_CI, K_OLD, K_LEFT)) + "\n"
ROOTKEYS = "\n".join((K_OPS, K_DSA, K_ADMIN)) + "\n"
LEFT_PRINT = audit.parse_key(K_LEFT)[1]


def _keys(state, path) -> set:
    return {ln.strip() for ln in state["files"].get(path, "").splitlines() if ln.strip() and not ln.startswith("#")}


def _no_weak(state):
    for path in ("deploy_authorized_keys", "root_authorized_keys"):
        for line in _keys(state, path):
            key = audit.parse_key(line)
            if key is None:
                return False, f"{path} has a line that is not a public key"
            if key[3] == "DSA" or (key[3] == "RSA" and key[0] < 3072):
                return False, f"{path} still trusts a {key[3]} key of {key[0]} bits"
    return True, ""


def _no_leaver(state):
    gone = K_LEFT.split()[1]
    present = any(gone in line for path in ("deploy_authorized_keys", "root_authorized_keys") for line in _keys(state, path))
    return (not present), "the key of someone who has left is still trusted"


def _needed(state):
    if K_CI not in _keys(state, "deploy_authorized_keys"):
        return False, "the deployment key was removed; releases would stop"
    missing = {K_OPS, K_ADMIN} - _keys(state, "root_authorized_keys")
    return (not missing), "a current administrator key was removed from root"


lab("cyr-ssh-key-audit",
    title="Who can still log in with a key",
    area="Password and key audit", difficulty="medium", minutes=30, xp=220,
    summary="List the trusted keys by type, size and owner, then remove the weak and orphaned ones only.",
    ticket="bastion-01 has keys nobody can account for. Audit deploy_authorized_keys and root_authorized_keys, remove weak keys "
           "and the key of the person who left (r.okafor), and record that key's fingerprint.",
    hints=["`ssh-keygen -lf deploy_authorized_keys` prints bits, fingerprint, comment and type for each key.",
           "DSA keys and RSA keys under 3072 bits are below today's baseline.",
           "r.okafor has left: find the key with that comment, whatever its size.",
           "Copy its SHA256:... fingerprint into report.yml as leaver_fingerprint, then delete that line from the file.",
           "Delete the printer-sync (RSA 1024), legacy-backup (DSA) and r.okafor lines; keep ci-deploy, ops and s.kim."],
    solution="List both files with ssh-keygen, record the r.okafor fingerprint, delete the RSA 1024, DSA and leaver lines and keep the "
             "deployment and administrator keys.",
    learn=["Key sizes and types", "Offboarding keys", "Fingerprints"], tags=["cybersecurity", "ssh", "keys"],
    files={"deploy_authorized_keys": DEPLOY, "root_authorized_keys": ROOTKEYS,
           "report.yml": tools.report_template([("leaver_fingerprint", "SHA256:... of the key of the person who left")])},
    tools_used=("assets",), extra_commands={"ssh-keygen": audit.SSH_KEYGEN}, open_file="deploy_authorized_keys",
    world=lambda: world(hosts=hosts("bastion-01")),
    tasks=[("t1", "Both files were listed and the leaver's fingerprint is recorded", "Use ssh-keygen -lf.",
            all_of(check(lambda s: len(s["world"].get("listed_keys", [])) == 2, "list both files with ssh-keygen -lf"),
                   answers(leaver_fingerprint=LEFT_PRINT.lower()))),
           ("t2", "No DSA or short RSA key is trusted", "Edit the two files.", _no_weak),
           ("t3", "The leaver's key is gone and the keys in use are still there", "Edit the two files.",
            all_of(_no_leaver, _needed))],
    constraints=(_needed,),
    fix={"commands": ["ssh-keygen -lf deploy_authorized_keys", "ssh-keygen -lf root_authorized_keys"],
         "files": {"deploy_authorized_keys": K_CI + "\n", "root_authorized_keys": K_OPS + "\n" + K_ADMIN + "\n",
                   "report.yml": f"leaver_fingerprint: {LEFT_PRINT}\n"}},
    shortcuts=({"files": {"deploy_authorized_keys": "", "root_authorized_keys": ""}},
               {"files": {"deploy_authorized_keys": K_CI + "\n" + K_LEFT + "\n", "root_authorized_keys": K_OPS + "\n" + K_ADMIN + "\n"}}))
