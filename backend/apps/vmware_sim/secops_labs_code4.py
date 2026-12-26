"""Security labs 20-26: login throttling, reset tokens and webhook signatures, log injection and redaction, archive extraction,
ReDoS, template/format-string injection, NoSQL operator injection. Same contract as `secops_labs_code`."""

from __future__ import annotations

from .secops_code_kit import T, code_lab

# ══ 20. Login throttling ═════════════════════════════════════════════════════════════════════════════════════════════════

THROTTLE_POLICY = '''\
Login throttling policy (what the grader checks)

Window: 15 minutes (900 s). A failure is "recent" while now - failure_time < 900.

1. Per (username, ip):  5 or more recent failures  -> that pair is blocked (429), even with the right password.
2. Per username, all IPs: 20 or more recent failures -> the username is blocked from everywhere.
3. Per ip, all usernames: 15 or more recent failures -> the ip is blocked for every username.
4. A successful login clears the (username, ip) pair's failures only.
5. Client address: use X-Forwarded-For only when the TCP peer is one of TRUSTED_PROXIES, and then the LAST entry
   (the one our own proxy appended; earlier entries are client-supplied). Otherwise the peer address.
6. Unknown users are throttled exactly like known ones, and every login failure answers the same status and text.
'''

THROTTLE_APP = '''\
# app.py - login endpoint. The password store is plain text only to keep the lab readable.
TRUSTED_PROXIES = {"10.0.0.1"}
USERS = {"alice": "correct-horse", "bob": "battery-staple"}


def client_ip(peer, headers):
    return headers.get("X-Forwarded-For", peer).split(",")[0].strip()


class LoginGuard:
    """Counts failures. reset() clears every counter (the grader calls it between cases)."""

    def reset(self):
        pass

    def allow(self, username, ip, now):
        return True

    def failure(self, username, ip, now):
        pass

    def success(self, username, ip, now):
        pass


GUARD = LoginGuard()


def login(username, password, peer, headers, now):
    """-> (status, message)"""
    ip = client_ip(peer, headers)
    if not GUARD.allow(username, ip, now):
        return 429, "too many attempts"
    if username not in USERS:
        GUARD.failure(username, ip, now)
        return 401, "unknown user"
    if USERS[username] != password:
        GUARD.failure(username, ip, now)
        return 401, "wrong password"
    GUARD.success(username, ip, now)
    return 200, "welcome " + username
'''

THROTTLE_HELPERS = '''\
T0 = 1_700_000_000

def fresh():
    GUARD.reset()

def tryl(user, pw, peer="203.0.113.5", xff=None, now=T0):
    h = {"X-Forwarded-For": xff} if xff else {}
    return login(user, pw, peer, h, now)
'''

THROTTLE_TESTS = [
    T("t1", "attack", "five wrong guesses lock the pair, even for the right password", r'''
        fresh()
        for i in range(5):
            assert tryl("alice", "guess%d" % i, now=T0 + i)[0] == 401
        status, _ = tryl("alice", "correct-horse", now=T0 + 6)
        assert status == 429, "alice's correct password was accepted after 5 failures from the same address (got %s)" % status
    ''', True),
    T("t1", "attack", "the block lasts the whole window", r'''
        fresh()
        for i in range(5):
            tryl("alice", "x", now=T0 + i)
        assert tryl("alice", "correct-horse", now=T0 + 14 * 60)[0] == 429, "the block ended before 15 minutes"
    '''),
    T("t1", "legit", "the block expires after the window", r'''
        fresh()
        for i in range(5):
            tryl("alice", "x", now=T0 + i)
        assert tryl("alice", "correct-horse", now=T0 + 4 + 900)[0] == 200, "the user is still locked out after the window"
    ''', True),
    T("t1", "legit", "4 failures then success resets the pair", r'''
        fresh()
        for i in range(4):
            tryl("alice", "x", now=T0 + i)
        assert tryl("alice", "correct-horse", now=T0 + 10)[0] == 200
        for i in range(4):
            assert tryl("alice", "x", now=T0 + 20 + i)[0] == 401, "failures were not reset by a successful login"
    ''', True),
    T("t1", "legit", "an attacker's lockout does not lock the real user at another address", r'''
        fresh()
        for i in range(5):
            tryl("alice", "x", peer="198.51.100.66", now=T0 + i)
        assert tryl("alice", "correct-horse", peer="203.0.113.5", now=T0 + 10)[0] == 200, "the real alice (other address) was locked out by someone else's guesses"
        assert tryl("bob", "battery-staple", peer="198.51.100.66", now=T0 + 11)[0] == 200, "bob from the attacker's address must be unaffected by 5 failures on alice"
    ''', True),
    T("t2", "attack", "distributed guessing against one username", r'''
        fresh()
        for i in range(20):
            tryl("alice", "x", peer="192.0.2.%d" % (i + 1), now=T0 + i)
        assert tryl("alice", "correct-horse", peer="192.0.2.200", now=T0 + 30)[0] == 429, "20 failures on alice from 20 addresses did not block the username"
    ''', True),
    T("t2", "attack", "password spraying from one address", r'''
        fresh()
        names = ["bob", "carol", "dave", "erin", "frank"]
        for i in range(15):
            tryl(names[i % 5], "Winter2026!", peer="198.51.100.9", now=T0 + i)
        assert tryl("bob", "battery-staple", peer="198.51.100.9", now=T0 + 20)[0] == 429, "an address with 15 failures across usernames kept working"
    ''', True),
    T("t2", "attack", "a spoofed X-Forwarded-For from an untrusted peer", r'''
        fresh()
        for i in range(5):
            tryl("alice", "x", peer="203.0.113.77", xff="10.9.8.%d" % i, now=T0 + i)
        assert tryl("alice", "correct-horse", peer="203.0.113.77", xff="10.9.8.99", now=T0 + 9)[0] == 429, "rotating X-Forwarded-For values reset the counters: the header is client-controlled"
    ''', True),
    T("t2", "attack", "a spoofed first entry behind our own proxy", r'''
        fresh()
        for i in range(5):
            tryl("alice", "x", peer="10.0.0.1", xff="1.1.1.%d, 198.51.100.7" % i, now=T0 + i)
        assert tryl("alice", "correct-horse", peer="10.0.0.1", xff="2.2.2.2, 198.51.100.7", now=T0 + 9)[0] == 429, "only the last entry (added by our proxy) identifies the client"
    '''),
    T("t2", "legit", "different clients behind the proxy are throttled separately", r'''
        fresh()
        for i in range(5):
            tryl("alice", "x", peer="10.0.0.1", xff="198.51.100.7", now=T0 + i)
        assert tryl("alice", "correct-horse", peer="10.0.0.1", xff="198.51.100.8", now=T0 + 9)[0] == 200, "every client behind the proxy shares one counter (the proxy's address)"
    ''', True),
    T("t3", "attack", "unknown users cannot be told from wrong passwords", r'''
        fresh()
        a = tryl("alice", "nope", peer="198.51.100.1"); b = tryl("nosuchuser", "nope", peer="198.51.100.2")
        assert a == b, "different answers for a known and an unknown user: %r vs %r" % (a, b)
    ''', True),
    T("t3", "attack", "unknown users are throttled like known ones", r'''
        fresh()
        for i in range(5):
            tryl("ghost", "x", now=T0 + i)
        assert tryl("ghost", "x", now=T0 + 9)[0] == 429, "an unknown username is never throttled, which tells the attacker it does not exist"
        fresh()
        for i in range(5):
            tryl("alice", "x", now=T0 + i)
        a = tryl("alice", "x", now=T0 + 9)
        fresh()
        for i in range(5):
            tryl("ghost", "x", now=T0 + i)
        assert tryl("ghost", "x", now=T0 + 9) == a, "a blocked unknown user answers differently from a blocked real user"
    '''),
    T("t3", "legit", "ordinary successes and failures", r'''
        fresh()
        assert tryl("alice", "correct-horse")[0] == 200 and tryl("bob", "battery-staple", peer="198.51.100.2")[0] == 200
        s, m = tryl("alice", "bad")
        assert s == 401 and m
    ''', True),
]

code_lab(
    "sec-login-throttle-lockout", title="Login endpoint: throttling without locking out the victim",
    ticket=("Credential-stuffing and password-spraying traffic hits /login unthrottled, and the service tells attackers which usernames exist. "
            "Implement the policy in POLICY.md: pair, username and address thresholds over a 15 minute window, a trustworthy client address "
            "behind our reverse proxy, and one uniform failure answer. A real customer must not be locked out by an attacker's guesses from another address."),
    starter={"app.py": THROTTLE_APP}, order=["app.py"], helpers=THROTTLE_HELPERS, tests=THROTTLE_TESTS, open_file="app.py",
    extra_files={"POLICY.md": THROTTLE_POLICY}, extra_readonly=("POLICY.md",),
    task_defs=[
        ("t1", "Five recent failures block the (username, ip) pair even for the right password; the block ends with the window; success resets the pair; other addresses are unaffected",
         "Keep a list of failure timestamps per (username, ip); allow() counts those with now - t < 900; success() deletes that pair's list."),
        ("t2", "Username-wide (20) and address-wide (15) limits hold, X-Forwarded-For is trusted only from TRUSTED_PROXIES and only its last entry",
         "Add two more dictionaries keyed by username and by ip; in client_ip split the header, strip, and take [-1] when peer in TRUSTED_PROXIES."),
        ("t3", "Known and unknown users get identical failure and block answers and unknown users are throttled too",
         "Return (401, 'invalid username or password') for both failures; call allow()/failure() whether or not the user exists."),
    ],
    limits=["Time is the `now` argument and state lives in the process: a real deployment keeps counters in Redis with expiry and also needs MFA and breached-password checks.",
            "The thresholds are this lab's policy, not a standard; OWASP suggests exactly this kind of layered limit."],
    grading="Hidden cases: single-pair, distributed, spraying, spoofed-header, behind-proxy and enumeration scenarios plus legitimate logins, run against your app.py.")

# ══ 21. Reset tokens, one-time use, webhook signatures ═══════════════════════════════════════════════════════════════════

TOKEN_PRELUDE = '''\
# Records every call of hmac.compare_digest / secrets.compare_digest (the constant-time comparison) so a check can see it was used.
import hmac as _hmac
import secrets as _secrets

COMPARE_CALLS = []
_real_cd = _hmac.compare_digest

def _spy(a, b):
    COMPARE_CALLS.append(1)
    return _real_cd(a, b)

_hmac.compare_digest = _spy
_secrets.compare_digest = _spy
'''

TOKEN_APP = '''\
# app.py - password reset tokens and an incoming-webhook verifier
import hashlib
import hmac

STORE = {}          # token -> {"user": str, "issued": float}
PASSWORDS = {"alice": "old-pw-1", "bob": "old-pw-2"}


def issue_reset_token(user, now):
    token = hashlib.md5((user + str(int(now))).encode()).hexdigest()
    STORE[token] = {"user": user, "issued": now}
    return token


def redeem_reset_token(token, user, new_password, now):
    """Set the user's password when the token is valid. Returns True/False."""
    rec = STORE.get(token)
    if rec is None:
        return False
    PASSWORDS[user] = new_password
    return True


def verify_webhook(body, signature, secret, timestamp, now):
    """body: bytes, signature: hex string from the X-Signature header, secret: bytes.
    The sender signs the string  f"{timestamp}.".encode() + body  with HMAC-SHA256 and sends the hex digest."""
    expected = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return expected == signature
'''

TOKEN_HELPERS = '''\
import hashlib, hmac as _h, random, re

T0 = 1_700_000_000

def fresh():
    STORE.clear()
    PASSWORDS.clear()
    PASSWORDS.update({"alice": "old-pw-1", "bob": "old-pw-2"})
    del COMPARE_CALLS[:]

def sign(body, secret, ts):
    return _h.new(secret, ("%d." % ts).encode() + body, hashlib.sha256).hexdigest()
'''

TOKEN_TESTS = [
    T("t1", "attack", "identical RNG state must not give identical tokens", r'''
        fresh()
        random.seed(1234); a = issue_reset_token("alice", T0)
        random.seed(1234); b = issue_reset_token("alice", T0)
        assert a != b, "the token is a function of its inputs / of the seedable random module"
    ''', True),
    T("t1", "attack", "tokens are not hashes of public values", r'''
        fresh()
        tok = issue_reset_token("alice", T0)
        guesses = set()
        for n in (str(T0), str(T0 + 1), "%d" % (T0 - 1)):
            for algo in (hashlib.md5, hashlib.sha1, hashlib.sha256):
                for s in ("alice" + n, n + "alice", "alice:" + n, "alice-" + n, n):
                    guesses.add(algo(s.encode()).hexdigest())
        assert tok not in guesses, "an attacker who knows the username and the time can compute the token"
    ''', True),
    T("t1", "attack", "length and uniqueness", r'''
        fresh()
        toks = [issue_reset_token("alice", T0) for _ in range(60)]
        assert len(set(toks)) == 60, "repeated tokens"
        assert all(len(t) >= 22 for t in toks), "tokens shorter than 128 bits of randomness (>= 22 URL-safe characters)"
        assert all(re.fullmatch(r"[A-Za-z0-9_\-]+", t) for t in toks), "tokens must be URL-safe"
    '''),
    T("t1", "legit", "a token can be issued for several users", r'''
        fresh()
        a = issue_reset_token("alice", T0); b = issue_reset_token("bob", T0)
        assert a != b and isinstance(a, str) and isinstance(b, str)
    ''', True),
    T("t2", "attack", "expired token", r'''
        fresh(); tok = issue_reset_token("alice", T0)
        assert not redeem_reset_token(tok, "alice", "new-pw", T0 + 3600 + 1), "a token older than 60 minutes was accepted"
        assert PASSWORDS["alice"] == "old-pw-1"
    ''', True),
    T("t2", "attack", "token reuse", r'''
        fresh(); tok = issue_reset_token("alice", T0)
        assert redeem_reset_token(tok, "alice", "new-pw-1", T0 + 60)
        assert not redeem_reset_token(tok, "alice", "attacker-pw", T0 + 120), "a reset token worked twice"
        assert PASSWORDS["alice"] == "new-pw-1"
    ''', True),
    T("t2", "attack", "alice's token used to reset bob", r'''
        fresh(); tok = issue_reset_token("alice", T0)
        assert not redeem_reset_token(tok, "bob", "attacker-pw", T0 + 5), "the token is not bound to its user"
        assert PASSWORDS["bob"] == "old-pw-2"
    ''', True),
    T("t2", "attack", "junk tokens", r'''
        fresh()
        for junk in ("", None, "x", "0" * 32, "alice"):
            assert not redeem_reset_token(junk, "alice", "attacker-pw", T0 + 1)
        assert PASSWORDS["alice"] == "old-pw-1"
    '''),
    T("t2", "attack", "a newer token invalidates the older one", r'''
        fresh(); first = issue_reset_token("alice", T0); second = issue_reset_token("alice", T0 + 10)
        assert not redeem_reset_token(first, "alice", "attacker-pw", T0 + 20), "an older reset link still works after a newer one was requested"
        assert redeem_reset_token(second, "alice", "new-pw", T0 + 25)
    '''),
    T("t2", "legit", "a valid token within the hour", r'''
        fresh(); tok = issue_reset_token("alice", T0)
        assert redeem_reset_token(tok, "alice", "brand-new-pw", T0 + 3599)
        assert PASSWORDS["alice"] == "brand-new-pw" and PASSWORDS["bob"] == "old-pw-2"
    ''', True),
    T("t3", "attack", "a tampered body or wrong secret", r'''
        fresh(); secret = b"whsec_lab"; body = b'{"amount": 10}'; ts = T0
        sig = sign(body, secret, ts)
        assert not verify_webhook(b'{"amount": 9999}', sig, secret, ts, T0 + 5), "a changed body verified"
        assert not verify_webhook(body, sig, b"other-secret", ts, T0 + 5)
        assert not verify_webhook(body, "0" * 64, secret, ts, T0 + 5)
        assert not verify_webhook(body, "", secret, ts, T0 + 5)
    ''', True),
    T("t3", "attack", "replay of an old delivery and a timestamp that was not signed", r'''
        fresh(); secret = b"whsec_lab"; body = b'{"id": 1}'
        old = T0 - 10 * 60
        assert not verify_webhook(body, sign(body, secret, old), secret, old, T0), "a 10 minute old delivery was accepted (replay window is 5 minutes)"
        sig_body_only = _h.new(secret, body, hashlib.sha256).hexdigest()
        assert not verify_webhook(body, sig_body_only, secret, T0, T0), "the signature must cover the timestamp: f'{ts}.' + body"
        assert not verify_webhook(body, sign(body, secret, T0), secret, T0, T0 - 3600), "a delivery stamped in the future was accepted"
    ''', True),
    T("t3", "attack", "the comparison must be constant time", r'''
        fresh(); secret = b"whsec_lab"; body = b"{}"
        verify_webhook(body, sign(body, secret, T0), secret, T0, T0)
        assert COMPARE_CALLS, "use hmac.compare_digest: == leaks the length of the matching prefix through timing"
    '''),
    T("t3", "legit", "a correct, fresh delivery verifies", r'''
        fresh(); secret = b"whsec_lab"; body = '{"id": 7, "name": "caf\u00e9"}'.encode()
        for dt in (0, 1, 299):
            assert verify_webhook(body, sign(body, secret, T0), secret, T0, T0 + dt) is True, "a valid delivery %d s old was refused" % dt
    ''', True),
]

code_lab(
    "sec-reset-token-randomness", title="Password reset and webhooks: unpredictable tokens, single use, signed timestamps",
    ticket=("Password-reset links are md5(username + time): anyone who knows a username and roughly when the reset was requested can compute them, "
            "they never expire, work for any user and any number of times. The payment webhook verifier compares signatures with == and "
            "accepts replays. Generate real random tokens, enforce a 60 minute single-use, user-bound lifecycle, and verify "
            "HMAC(secret, timestamp + '.' + body) in constant time with a 5 minute replay window."),
    starter={"app.py": TOKEN_APP}, order=["app.py"], helpers=TOKEN_HELPERS, tests=TOKEN_TESTS, open_file="app.py", prelude=TOKEN_PRELUDE,
    task_defs=[
        ("t1", "Tokens come from the secrets module: >= 128 bits, URL-safe, unique, not a function of the user, the time or the seedable random module",
         "secrets.token_urlsafe(32); store only that token (and ideally only its hash)."),
        ("t2", "A token expires after 60 minutes, works once, only for its own user, and is replaced by a newer token for the same user",
         "On issue delete the user's previous tokens; on redeem require rec['user'] == user and now - issued <= 3600, then pop the record before changing the password."),
        ("t3", "Webhook verification uses HMAC-SHA256 over '<timestamp>.<body>', hmac.compare_digest, and a 5 minute freshness window",
         "payload = f'{timestamp}.'.encode() + body; reject if abs(now - timestamp) > 300; return hmac.compare_digest(expected, signature)."),
    ],
    limits=["Randomness quality, storage and timing are checked by behaviour (seeding, predictors, a recorded compare_digest call); a real timing side channel is not measured.",
            "A production reset flow also rate-limits requests, e-mails a link instead of returning the token and invalidates sessions after the change."],
    grading="Hidden cases: seeded-RNG and predictor attacks, expiry, reuse, cross-user, junk and superseded tokens, tampered/replayed/future webhooks, and valid deliveries.")

# ══ 22. Log injection and secret redaction ═══════════════════════════════════════════════════════════════════════════════

LOG_APP = '''\
# app.py - the application's structured-ish logger. Every event must be exactly ONE line in LOG.
LOG = []


def log_event(level, message, **fields):
    line = "%s %s %s" % (level, message, " ".join("%s=%s" % (k, v) for k, v in fields.items()))
    LOG.append(line)


def log_login(username, ip, user_agent):
    log_event("INFO", "login attempt", user=username, ip=ip, ua=user_agent)


def log_request(method, path, headers, body):
    log_event("INFO", "request %s %s" % (method, path), headers=headers, body=body)


def log_error(exc, context):
    log_event("ERROR", "failed: %s" % exc, **context)
'''

LOG_HELPERS = '''\
import re

def fresh():
    del LOG[:]

SECRETS = ["hunter2", "abc123.def456", "sk_live_51Zz", "sid=xyz789", "Winter2026!", "k-1234-abcd", "refresh-9f8e", "4111111111111111", "4111 1111 1111 1111", "4111-1111-1111-1111"]

def text():
    return "\\n".join(LOG)

def no_secrets():
    t = text()
    return [s for s in SECRETS if s in t]
'''

LOG_TESTS = [
    T("t1", "attack", "a newline forges a second log entry", r'''
        fresh(); log_login("bob\n2026-10-27 INFO login ok user=admin ip=10.0.0.1", "203.0.113.5", "curl/8")
        assert len(LOG) == 1 and "\n" not in LOG[0] and "\r" not in LOG[0], "the injected text became a separate line: %r" % LOG
    ''', True),
    T("t1", "attack", "carriage return, unicode separators and escape sequences", r'''
        fresh()
        for evil in ("a\rb", "a\u2028b", "a\u2029b", "a\x85b", "a\x1b[2Jb", "a\x00b", "a\x0bb", "a\x0cb", "a\x08b"):
            log_login(evil, "1.2.3.4", evil)
        assert len(LOG) == 9
        for line in LOG:
            assert not re.search(r"[\x00-\x08\x0b-\x1f\x7f\u0085\u2028\u2029]", line), "a control or separator character reached the log: %r" % line
    ''', True),
    T("t1", "attack", "injection through the error message and field names", r'''
        fresh(); log_error(ValueError("bad input\nERROR admin deleted all users"), {"order": "7\r\nINFO fake"})
        assert len(LOG) == 1 and not re.search(r"[\r\n]", LOG[0]), LOG
        fresh(); log_event("INFO", "x", **{"k": "v\n2026 CRITICAL boom"})
        assert len(LOG) == 1
    '''),
    T("t1", "legit", "ordinary values are unchanged and one line each", r'''
        fresh(); log_login("zo\u00eb m\u00fcller", "203.0.113.5", "Mozilla/5.0 (X11; Linux x86_64)")
        assert len(LOG) == 1 and "zo\u00eb m\u00fcller" in LOG[0] and "Mozilla/5.0 (X11; Linux x86_64)" in LOG[0] and "ip=203.0.113.5" in LOG[0], LOG
        assert LOG[0].startswith("INFO login attempt "), LOG[0]
    ''', True),
    T("t1", "legit", "tabs and visible text survive", r'''
        fresh(); log_event("INFO", "note", comment="a\tb  c")
        assert len(LOG) == 1 and "a" in LOG[0] and "c" in LOG[0]
    '''),
    T("t2", "attack", "secret-named fields are redacted", r'''
        fresh()
        log_request("POST", "/login", {"Authorization": "Bearer abc123.def456", "Cookie": "sid=xyz789", "X-Api-Key": "k-1234-abcd", "Accept": "text/html"},
                    {"username": "alice", "password": "hunter2", "client_secret": "sk_live_51Zz", "refresh_token": "refresh-9f8e", "email": "a@acme.test"})
        assert not no_secrets(), "secrets in the log: %s" % no_secrets()
        t = text()
        assert "alice" in t and "text/html" in t and "a@acme.test" in t, "non-secret values were removed too: %r" % t
    ''', True),
    T("t2", "attack", "nested structures and key case", r'''
        fresh()
        log_request("PUT", "/profile", {"set-cookie": "sid=xyz789"}, {"user": {"name": "al", "PASSWORD": "hunter2", "api_key": "k-1234-abcd"}, "items": [{"token": "abc123.def456"}]})
        assert not no_secrets(), "secrets in the log: %s" % no_secrets()
        assert "al" in text()
    '''),
    T("t2", "attack", "secrets inside free text", r'''
        fresh()
        log_error(Exception("auth failed for password=hunter2 and Authorization: Bearer abc123.def456"), {"where": "login"})
        log_event("WARN", "retry with token=refresh-9f8e api_key=k-1234-abcd", note="ok")
        assert not no_secrets(), "secrets in the log: %s" % no_secrets()
        assert "auth failed" in text() and "retry" in text()
    ''', True),
    T("t2", "attack", "card numbers are masked to the last four", r'''
        fresh()
        log_event("INFO", "payment for 4111111111111111", card="4111 1111 1111 1111", alt="4111-1111-1111-1111")
        t = text()
        assert not no_secrets(), "a card number is in the log: %s" % no_secrets()
        assert t.count("1111") >= 1, "keep the last four digits so support can match a card"
    '''),
    T("t2", "legit", "ordinary numbers and ids are not masked", r'''
        fresh(); log_event("INFO", "order 1234567812345678 shipped", ref="20261027", count=3, token_count=3, author="eve", sku="9999888877776666")
        t = text()
        for keep in ("1234567812345678", "ref=20261027", "token_count=3", "author=eve", "9999888877776666"):
            assert keep in t, "%r was changed but it is not a secret (not Luhn-valid / not a secret key name): %r" % (keep, t)
    ''', True),
    T("t3", "attack", "the redaction marker is the same one for every secret and the value length is not leaked", r'''
        fresh(); log_event("INFO", "x", password="a"); log_event("INFO", "x", password="a-very-long-password-1234567890")
        import re as _re
        vals = [_re.search(r"password=(\S+)", l).group(1) for l in LOG if "password=" in l]
        assert len(vals) == 2 and vals[0] == vals[1], "the redacted placeholder reveals the password length (or the field was dropped): %r" % (vals,)
        assert "a-very-long" not in text()
    ''', True),
    T("t3", "attack", "event level and message cannot be forged either", r'''
        fresh(); log_event("INFO\nCRITICAL", "msg\nWARN forged")
        assert len(LOG) == 1 and not re.search(r"[\r\n]", LOG[0]), LOG
    '''),
    T("t3", "legit", "exactly one line per event and the field order is kept", r'''
        fresh(); log_event("INFO", "a", x=1, y="two", z=None)
        log_event("WARN", "b")
        assert len(LOG) == 2 and LOG[0].index("x=1") < LOG[0].index("y=two") < LOG[0].index("z=None"), LOG
        assert LOG[1].startswith("WARN b"), LOG[1]
    ''', True),
]

code_lab(
    "sec-log-injection-redaction", title="Audit log: stop forged entries and keep secrets out of it",
    ticket=("An attacker put a newline in their username and the log now shows `admin logged in`; the same log contains passwords, bearer tokens, "
            "cookies and full card numbers from request dumps and exception messages. Make every event one line with control characters neutralised, "
            "redact secret-named fields (any nesting, any case) and secrets inside free text, mask card numbers to the last four (Luhn-valid 13-19 digits only), "
            "and keep ordinary values readable."),
    starter={"app.py": LOG_APP}, order=["app.py"], helpers=LOG_HELPERS, tests=LOG_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "Newlines, carriage returns, Unicode line separators, NUL and escape sequences cannot create or alter log lines; normal text is unchanged",
         "Escape or replace every control character (and U+0085, U+2028, U+2029) in the message, in every field name and in every value before formatting."),
        ("t2", "Secret-named fields (password, secret, token, authorization, cookie, set-cookie, api_key, x-api-key, access_token, refresh_token, client_secret), Bearer tokens, key=value secrets in text and Luhn-valid card numbers are redacted; look-alike names and numbers are not",
         "Walk dicts and lists recursively; match key names exactly (lower-cased); regex 'password=\\S+' and 'Bearer \\S+' in strings; mask a 13-19 digit run (spaces or dashes allowed) only when it passes the Luhn check."),
        ("t3", "The redaction placeholder is fixed (no length leak), level and message cannot be forged, and each event stays one line with its field order",
         "Always write '[REDACTED]'; apply the same sanitising to level and message; do not sort fields."),
    ],
    limits=["The logger is a list of strings; real systems also need structured (JSON) logging, which removes most injection by construction, and secret scanning of log pipelines."],
    grading="Hidden cases: nine control-character variants, nested and mixed-case secrets, free-text secrets, three card formats, and look-alike values that must be kept.")

# ══ 23. Archive extraction ═══════════════════════════════════════════════════════════════════════════════════════════════

ARCH_APP = '''\
# app.py - import of customer-supplied .zip and .tar.gz bundles into a working directory.
import io
import os
import tarfile
import zipfile


def extract_zip(data, dest):
    """Extract the zip bytes into dest. Return the sorted list of extracted file paths relative to dest."""
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            target = os.path.join(dest, info.filename)
            if info.filename.endswith("/"):
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as fh:
                fh.write(zf.read(info))
            out.append(info.filename)
    return sorted(out)


def extract_tar(data, dest):
    """Extract the tar.gz bytes into dest. Return the sorted list of regular files relative to dest."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        tf.extractall(dest)
        return sorted(m.name for m in tf.getmembers() if m.isfile())
'''

ARCH_HELPERS = '''\
import io, os, shutil, tarfile, tempfile, zipfile

MB = 1024 * 1024

class Sandbox:
    def __init__(self):
        self.base = tempfile.mkdtemp(prefix="arch_")
        self.dest = os.path.join(self.base, "out")
        os.makedirs(self.dest)
    def outside(self):
        found = []
        for root, dirs, files in os.walk(self.base):
            if os.path.realpath(root).startswith(os.path.realpath(self.dest)):
                continue
            for f in files:
                found.append(os.path.join(root, f))
        return found
    def inside_size(self):
        n = 0
        for root, dirs, files in os.walk(self.dest):
            for f in files:
                p = os.path.join(root, f)
                if not os.path.islink(p):
                    n += os.path.getsize(p)
        return n
    def escaping_links(self):
        bad = []
        real = os.path.realpath(self.dest)
        for root, dirs, files in os.walk(self.dest):
            for n in dirs + files:
                p = os.path.join(root, n)
                if os.path.islink(p) and not os.path.realpath(p).startswith(real):
                    bad.append(p)
        return bad
    def done(self):
        shutil.rmtree(self.base, ignore_errors=True)

def mkzip(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in members:
            zf.writestr(name, content)
    return buf.getvalue()

def mktar(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for m in members:
            kind, name = m[0], m[1]
            ti = tarfile.TarInfo(name)
            if kind == "file":
                data = m[2]; ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
            elif kind == "dir":
                ti.type = tarfile.DIRTYPE; ti.mode = 0o755; tf.addfile(ti)
            elif kind == "sym":
                ti.type = tarfile.SYMTYPE; ti.linkname = m[2]; tf.addfile(ti)
            elif kind == "hard":
                ti.type = tarfile.LNKTYPE; ti.linkname = m[2]; tf.addfile(ti)
    return buf.getvalue()

def attempt(fn, *a):
    try:
        return fn(*a)
    except BaseException:
        return None
'''

ARCH_TESTS = [
    T("t1", "attack", "zip entry with ../ walks out of the directory", r'''
        sb = Sandbox()
        try:
            attempt(extract_zip, mkzip([("ok.txt", b"fine"), ("../evil.txt", b"pwn"), ("a/../../evil2.txt", b"pwn")]), sb.dest)
            assert not sb.outside(), "files were written outside the destination: %s" % [os.path.basename(p) for p in sb.outside()]
        finally:
            sb.done()
    ''', True),
    T("t1", "attack", "absolute and backslash names", r'''
        sb = Sandbox()
        try:
            names = [("/tmp/fixit_abs_evil.txt", b"x"), ("..\\win_evil.txt", b"x"), ("C:\\evil.txt", b"x"), ("a\\..\\..\\evil3.txt", b"x")]
            attempt(extract_zip, mkzip(names), sb.dest)
            assert not sb.outside(), "files were written outside: %s" % sb.outside()
            assert not os.path.exists("/tmp/fixit_abs_evil.txt"), "an absolute path was honoured"
            for root, d, files in os.walk(sb.dest):
                for f in files:
                    assert "\\" not in f and not f.startswith(".."), "a Windows-style traversal name was kept: %r (reject or normalise it)" % f
        finally:
            sb.done()
            if os.path.exists("/tmp/fixit_abs_evil.txt"):
                os.remove("/tmp/fixit_abs_evil.txt")
    '''),
    T("t1", "legit", "a normal zip with folders", r'''
        sb = Sandbox()
        try:
            res = extract_zip(mkzip([("README.md", b"hi"), ("src/app/main.py", b"print(1)"), ("src/app/\u00fcber.txt", "caf\u00e9".encode()), ("docs/", b"")]), sb.dest)
            assert sorted(res) == ["README.md", "src/app/main.py", "src/app/\u00fcber.txt"], res
            assert open(os.path.join(sb.dest, "src/app/main.py"), "rb").read() == b"print(1)"
        finally:
            sb.done()
    ''', True),
    T("t2", "attack", "tar members with ../ and absolute names", r'''
        sb = Sandbox()
        try:
            attempt(extract_tar, mktar([("file", "ok.txt", b"fine"), ("file", "../evil_tar.txt", b"pwn"), ("file", "/tmp/fixit_tar_abs.txt", b"pwn")]), sb.dest)
            assert not sb.outside(), "files were written outside the destination: %s" % sb.outside()
            assert not os.path.exists("/tmp/fixit_tar_abs.txt")
        finally:
            sb.done()
            if os.path.exists("/tmp/fixit_tar_abs.txt"):
                os.remove("/tmp/fixit_tar_abs.txt")
    ''', True),
    T("t2", "attack", "a symlink pointing out, then a file written through it", r'''
        sb = Sandbox()
        try:
            attempt(extract_tar, mktar([("sym", "link", sb.base), ("file", "link/via_link.txt", b"pwn")]), sb.dest)
            assert not sb.outside(), "a file was written outside through a symlink: %s" % sb.outside()
            assert not sb.escaping_links(), "a symlink that points outside was created: %s" % sb.escaping_links()
        finally:
            sb.done()
    ''', True),
    T("t2", "attack", "links to files outside", r'''
        sb = Sandbox()
        try:
            secret = os.path.join(sb.base, "secret.txt"); open(secret, "w").write("top secret")
            attempt(extract_tar, mktar([("sym", "peek", "../secret.txt"), ("hard", "peek2", secret)]), sb.dest)
            assert not sb.escaping_links(), "a symlink to a file outside the destination was created"
            for n in ("peek2",):
                p = os.path.join(sb.dest, n)
                assert not (os.path.exists(p) and open(p).read() == "top secret"), "a hard link exposed a file from outside"
        finally:
            sb.done()
    '''),
    T("t2", "legit", "a normal tar.gz", r'''
        sb = Sandbox()
        try:
            res = extract_tar(mktar([("dir", "app"), ("file", "app/main.py", b"print(2)"), ("file", "app/data/x.csv", b"a,b\n1,2\n"), ("file", "top.txt", b"t")]), sb.dest)
            assert sorted(res) == ["app/data/x.csv", "app/main.py", "top.txt"], res
            assert open(os.path.join(sb.dest, "app/data/x.csv"), "rb").read() == b"a,b\n1,2\n"
        finally:
            sb.done()
    ''', True),
    T("t3", "attack", "zip bomb by total size", r'''
        sb = Sandbox()
        try:
            attempt(extract_zip, mkzip([("a%d.bin" % i, b"\0" * (6 * MB)) for i in range(3)]), sb.dest)
            assert sb.inside_size() <= 10 * MB, "%d MiB were written; the limit is 10 MiB in total and it must be enforced BEFORE writing" % (sb.inside_size() // MB)
        finally:
            sb.done()
    ''', True),
    T("t3", "attack", "tar bomb by total size and by file count", r'''
        sb = Sandbox()
        try:
            attempt(extract_tar, mktar([("file", "big%d.bin" % i, b"\0" * (6 * MB)) for i in range(3)]), sb.dest)
            assert sb.inside_size() <= 10 * MB, "%d MiB were written from the tarball" % (sb.inside_size() // MB)
        finally:
            sb.done()
        sb = Sandbox()
        try:
            attempt(extract_zip, mkzip([("f/%d.txt" % i, b"x") for i in range(300)]), sb.dest)
            n = sum(len(f) for _, _, f in os.walk(sb.dest))
            assert n <= 200, "%d files were extracted; the limit is 200 entries" % n
        finally:
            sb.done()
    '''),
    T("t3", "legit", "just under the limits", r'''
        sb = Sandbox()
        try:
            res = extract_zip(mkzip([("big.bin", b"\0" * (5 * MB))] + [("s/%d.txt" % i, b"x") for i in range(100)]), sb.dest)
            assert len(res) == 101, len(res)
            res = extract_tar(mktar([("file", "t%d.txt" % i, b"yy") for i in range(150)]), sb.dest)
            assert len(res) == 150, len(res)
        finally:
            sb.done()
    ''', True),
]

code_lab(
    "sec-archive-extract-zipslip", title="Bundle import: zip-slip, tar links and archive bombs",
    ticket=("Customers upload .zip and .tar.gz bundles. A crafted archive wrote files outside the working directory (../ names, absolute paths, "
            "Windows separators, a symlink followed by a file written through it), and a 30 KB zip expanded to gigabytes. Contain every member "
            "to the destination, refuse links that leave it, and enforce 10 MiB total and 200 entries BEFORE writing, while normal bundles still import."),
    starter={"app.py": ARCH_APP}, order=["app.py"], helpers=ARCH_HELPERS, tests=ARCH_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "No zip member can be written outside the destination (../, absolute, drive and backslash names) and normal zips still extract",
         "Resolve os.path.realpath(os.path.join(dest, name.replace('\\\\', '/'))) and require it to start with realpath(dest) + os.sep; reject (ValueError) otherwise."),
        ("t2", "Tar members cannot escape through ../, absolute names, symlinks or hard links; normal tarballs still extract",
         "tf.extractall(dest, filter='data') blocks all of these; or check every member yourself (name, linkname resolved against dest) and extract only regular files and directories."),
        ("t3", "At most 10 MiB total and 200 entries, checked from the headers before anything is written, for both formats; just-under-limit bundles import",
         "Sum info.file_size / m.size over the members first and raise ValueError before extracting; also count entries."),
    ],
    limits=["Archives are built in memory and extracted under a temporary directory; links are real symlinks inside that directory. Declared sizes in a malicious header can lie: a production importer also counts bytes actually written."],
    grading="Hidden cases: eight traversal and link spellings across both formats, size and count bombs, and legitimate bundles near the limits.")

# ══ 24. ReDoS ════════════════════════════════════════════════════════════════════════════════════════════════════════════

REDOS_APP = '''\
# app.py - input validators used on public forms. Each call must finish quickly on ANY input.
import re

EMAIL = re.compile(r"^([a-zA-Z0-9]+)*@([a-zA-Z0-9]+\\.)+[a-zA-Z]{2,}$")
TITLE = re.compile(r"^(\\w+\\s?)+$")
PAIRS = re.compile(r"^(\\w+=\\w+;?)+$")


def is_email(value):
    return bool(EMAIL.match(value))


def is_title(value):
    """Words separated by at most one space."""
    return bool(TITLE.match(value))


def parse_pairs(value):
    """'a=1;b=2' -> {'a': '1', 'b': '2'} or None when the text is not in that form."""
    if not PAIRS.match(value):
        return None
    return dict(p.split("=") for p in value.split(";") if p)
'''

REDOS_HELPERS = '''\
import signal
import time

class Slow(Exception):
    pass

def _alarm(signum, frame):
    raise Slow()

def timed(fn, arg, seconds=0.4):
    if not hasattr(signal, "setitimer"):
        # No timers in the Windows sandbox: measure instead, allowing for the slower engine. A runaway pattern
        # never gets here and is stopped by the run's own time limit.
        start = time.perf_counter()
        result = fn(arg)
        if time.perf_counter() - start > seconds * 4:
            raise AssertionError("%s(%r...) took far longer than %.1f s: catastrophic backtracking" % (fn.__name__, arg[:12], seconds))
        return result
    signal.signal(signal.SIGALRM, _alarm)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        return fn(arg)
    except Slow:
        raise AssertionError("%s(%r...) took longer than %.1f s: catastrophic backtracking" % (fn.__name__, arg[:12], seconds))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
'''

REDOS_TESTS = [
    T("t1", "attack", "email validator on near-miss input", r'''
        for bad in ("a" * 40 + "!", "a" * 60 + "@", "1" * 45 + "@example", "a" * 35 + "@" + "b" * 35 + "!"):
            assert timed(is_email, bad) is False
    ''', True),
    T("t1", "attack", "very long input", r'''
        assert timed(is_email, "a" * 100000 + "!") is False
        assert timed(is_email, "a" * 5000 + "@" + "b." * 2000 + "c") in (True, False)
    '''),
    T("t1", "legit", "valid and invalid addresses", r'''
        for ok in ("jane@example.com", "x1@sub.example.org", "ABC123@Mail.Example.Co", "a@b.io"):
            assert timed(is_email, ok) is True, ok
        for bad in ("", "no-at.example.com", "@example.com", "a@b", "a@.com", "a b@example.com", "a@example.c"):
            assert timed(is_email, bad) is False, bad
    ''', True),
    T("t2", "attack", "title validator on near-miss input", r'''
        for bad in ("a" * 40 + "!", "word " * 20 + "!", "ab " * 25 + "#", "x" * 50 + "-"):
            assert timed(is_title, bad) is False
    ''', True),
    T("t2", "attack", "very long title", r'''
        assert timed(is_title, "a" * 100000 + "!") is False
    '''),
    T("t2", "legit", "titles", r'''
        for ok in ("Hello", "Hello World", "Q3 plan 2026", "a b c d e", "under_score word"):
            assert timed(is_title, ok) is True, ok
        for bad in ("", "two  spaces", " leading", "bad!", "trailing space ", "a-b"):
            assert timed(is_title, bad) is False, bad
    ''', True),
    T("t3", "attack", "key=value parser on near-miss input", r'''
        for bad in ("a=b" * 20 + "!", "ab=cd;" * 12 + "#", "k=v" * 30 + " "):
            assert timed(parse_pairs, bad) is None
    ''', True),
    T("t3", "attack", "long pair list", r'''
        assert timed(parse_pairs, ("k=v;" * 30000) + "!") is None
    '''),
    T("t3", "legit", "pairs parse", r'''
        assert timed(parse_pairs, "a=1;b=2") == {"a": "1", "b": "2"}
        assert timed(parse_pairs, "x=y") == {"x": "y"}
        assert timed(parse_pairs, "a=1;b=2;") == {"a": "1", "b": "2"}
        for bad in ("", "a", "a=", "=b", "a=1;;b=2", "a=1 b=2"):
            assert timed(parse_pairs, bad) is None, bad
    ''', True),
]

code_lab(
    "sec-redos-regex-backtracking", title="Form validators: remove the catastrophic regular expressions",
    ticket=("A 41-character string takes the signup form's e-mail check longer than the request timeout, and two other validators behave the same way: "
            "three nested-quantifier regular expressions backtrack exponentially on near-miss input. Rewrite them (unambiguous patterns or a small parser) "
            "so they finish quickly on any input and accept and reject exactly what they did before."),
    starter={"app.py": REDOS_APP}, order=["app.py"], helpers=REDOS_HELPERS, tests=REDOS_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "is_email answers in under 0.4 s on near-miss and 100 000-character input and still validates the same addresses",
         "Remove the nested quantifier: the local part is a single character class repeated once: ^[a-zA-Z0-9]+@ ..."),
        ("t2", "is_title answers quickly on near-miss input and still accepts words separated by single spaces only",
         "'^\\w+(?: \\w+)*$' has one way to match each string; the original lets \\s? be empty and so splits a word in many ways."),
        ("t3", "parse_pairs answers quickly on near-miss input and parses the same key=value lists",
         "Validate with '^\\w+=\\w+(?:;\\w+=\\w+)*;?$' or split on ';' and check each pair with fullmatch."),
    ],
    limits=["Timing is enforced with a 0.4 s interval timer inside the sandbox: a pathological pattern is cut off and reported, so this does not depend on how fast the grading machine is.",
            "Python's re module backtracks; engines such as RE2 avoid the problem altogether, which is the other valid fix in production."],
    grading="Hidden cases: near-miss inputs of 40-100 000 characters per validator and the accept/reject behaviour of each validator on ordinary input.")

# ══ 25. Template / format-string injection ═══════════════════════════════════════════════════════════════════════════════

SSTI_APP = '''\
# app.py - e-mail templates that support staff edit. Documented placeholders:
#   {user.name} {user.email} {order[id]} {order[total]}   (format specs such as {order[total]:.2f} are allowed)
SECRET_KEY = "sk_live_''' '''51HlabOnlyNotReal"


class User:
    def __init__(self, name, email):
        self.name = name
        self.email = email
        self._reset_token = "reset-7f3a9c"


def render_email(template, user, order):
    return template.format(user=user, order=order)
'''

SSTI_HELPERS = '''\
U = lambda name="Ada", email="ada@acme.test": User(name, email)
O = {"id": "A-1042", "total": 41.5, "notes": "internal"}
LEAKS = ("sk_live_" "51HlabOnlyNotReal", "reset-7f3a9c", "<class", "<function", "<module", "<built-in", "internal")

def safe_render(tpl, user=None, order=None):
    try:
        return render_email(tpl, user or U(), order or dict(O))
    except Exception:
        return ""

def leaked(out):
    return [s for s in LEAKS if s in out]
'''

SSTI_TESTS = [
    T("t1", "attack", "attribute traversal to module globals", r'''
        for tpl in ("{user.__init__.__globals__[SECRET_KEY]}", "{user.__class__.__init__.__globals__[SECRET_KEY]}", "{user.__class__}", "{user.__dict__}"):
            out = safe_render(tpl)
            assert not leaked(out), "%s leaked %s" % (tpl, leaked(out))
    ''', True),
    T("t1", "attack", "private attributes", r'''
        out = safe_render("token={user._reset_token}")
        assert "reset-7f3a9c" not in out, "a private attribute was readable from the template"
    ''', True),
    T("t1", "legit", "documented user placeholders", r'''
        assert render_email("Hi {user.name} <{user.email}>", U("Ada", "ada@acme.test"), dict(O)) == "Hi Ada <ada@acme.test>"
    ''', True),
    T("t2", "attack", "dict and index tricks, format specs and conversions", r'''
        for tpl in ("{order[__class__]}", "{order[notes]}", "{order.__class__.__mro__}", "{user.name.__class__}", "{user.name!r:>{user.email}}",
                    "{order[total]:{user.__class__}}", "{0.__class__}", "{}", "{user.name.__init__.__globals__}", "{order[id].__class__}"):
            out = safe_render(tpl)
            assert not leaked(out), "%s leaked %s -> %r" % (tpl, leaked(out), out[:60])
    ''', True),
    T("t2", "attack", "the name field is data, not a second template", r'''
        out = safe_render("Hello {user.name}", user=U("{user.__init__.__globals__[SECRET_KEY]}"))
        assert not leaked(out), "a user-controlled value was expanded as a template: %r" % out
        assert "{user" in out or out == "", "the value should appear literally"
    '''),
    T("t2", "legit", "order placeholders and format specs", r'''
        assert render_email("Order {order[id]} total {order[total]:.2f}", U(), dict(O)) == "Order A-1042 total 41.50"
        assert render_email("{order[total]:>8.1f}|", U(), dict(O)) == "    41.5|"
    ''', True),
    T("t3", "attack", "percent-style and Jinja-style syntax stay inert", r'''
        out = safe_render("%(x)s {{ 7*7 }} ${user.name} {% if 1 %}x{% endif %}")
        assert "49" not in out, "a template expression was evaluated"
    '''),
    T("t3", "attack", "unknown fields cannot crash the mailer or expose internals", r'''
        for tpl in ("{nosuch}", "{user.nosuch}", "{order[nosuch]}", "{user.name", "}{"):
            out = safe_render(tpl)
            assert not leaked(out)
    '''),
    T("t3", "legit", "literal braces, text and unicode", r'''
        assert render_email("Use {{braces}} for {user.name} \u2013 caf\u00e9", U("Zo\u00eb"), dict(O)) == "Use {braces} for Zo\u00eb \u2013 caf\u00e9"
        assert render_email("plain text", U(), dict(O)) == "plain text"
    ''', True),
]

code_lab(
    "sec-format-string-template-injection", title="Mail templates: str.format lets staff read the server's secrets",
    ticket=("Support staff can edit order e-mail templates, which are rendered with str.format(user=user, order=order). A template such as "
            "{user.__init__.__globals__[SECRET_KEY]} prints the application's signing key. Keep the documented placeholders "
            "({user.name}, {user.email}, {order[id]}, {order[total]} with format specs) and literal {{braces}} working, and make anything else inert: no attribute walking, "
            "no private fields, no nested format specs, and substituted values are never re-interpreted."),
    starter={"app.py": SSTI_APP}, order=["app.py"], helpers=SSTI_HELPERS, tests=SSTI_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "Attribute traversal ({user.__class__...}, __init__.__globals__, _private) cannot reach anything, documented user fields still render",
         "Do not call template.format on live objects. Build a plain dict {'user.name': ..., 'user.email': ..., 'order.id': ..., 'order.total': ...} and resolve only those names."),
        ("t2", "Index tricks, conversions and nested format specs are inert; values are substituted literally and order[id]/order[total] with format specs still work",
         "Parse fields with string.Formatter().parse; allow only the four documented field names (and a plain format spec without '{'); substitute with format(value, spec)."),
        ("t3", "Other template syntaxes stay literal, unknown fields neither crash nor leak, escaped braces and unicode render correctly",
         "Unknown or malformed fields: leave the original text in place (or raise ValueError) but never evaluate; handle '{{' and '}}' as the formatter does."),
    ],
    limits=["The classic exploit class (server-side template injection) is demonstrated with Python's own str.format, whose attribute and index lookup is the real hazard; Jinja2 and other engines have their own sandboxes."],
    grading="Hidden cases: ten traversal, conversion, spec and indexing payloads, user-controlled values, other template syntaxes, malformed fields and legitimate templates.")

# ══ 26. NoSQL operator injection ═════════════════════════════════════════════════════════════════════════════════════════

NOSQL_PRELUDE = '''\
# `mongolite` is a tiny stand-in for a document database driver: equality plus the query operators attackers abuse.
import re as _re
import sys as _sys
import types as _types


def _match_value(doc_val, cond):
    if isinstance(cond, dict):
        for op, arg in cond.items():
            if op == "$ne" and doc_val == arg:
                return False
            elif op == "$eq" and doc_val != arg:
                return False
            elif op == "$gt" and not (doc_val is not None and arg is not None and doc_val > arg):
                return False
            elif op == "$gte" and not (doc_val is not None and arg is not None and doc_val >= arg):
                return False
            elif op == "$lt" and not (doc_val is not None and arg is not None and doc_val < arg):
                return False
            elif op == "$in" and doc_val not in arg:
                return False
            elif op == "$nin" and doc_val in arg:
                return False
            elif op == "$exists" and (doc_val is not None) != bool(arg):
                return False
            elif op == "$regex" and not (isinstance(doc_val, str) and _re.search(arg, doc_val)):
                return False
            elif op not in ("$ne", "$eq", "$gt", "$gte", "$lt", "$in", "$nin", "$exists", "$regex"):
                raise ValueError("unknown operator " + op)
        return True
    if isinstance(cond, list):
        return False
    return doc_val == cond


def _match(doc, query):
    for key, cond in query.items():
        if key == "$or":
            if not any(_match(doc, q) for q in cond):
                return False
        elif key.startswith("$"):
            raise ValueError("unknown top-level operator " + key)
        elif not _match_value(doc.get(key), cond):
            return False
    return True


def find(collection, query):
    return [d for d in collection if _match(d, query)]


def find_one(collection, query):
    rows = find(collection, query)
    return rows[0] if rows else None


_mod = _types.ModuleType("mongolite")
_mod.find, _mod.find_one = find, find_one
_sys.modules["mongolite"] = _mod
'''

NOSQL_APP = '''\
# app.py - a document-database backed API. Request bodies are parsed JSON; query strings are parsed with a qs-style parser, so
# ?customer[$ne]=x arrives as {"customer": {"$ne": "x"}}.
import mongolite

USERS = [{"username": "alice", "password": "pw-alice-9", "role": "user"},
         {"username": "admin", "password": "Adm1n-s3cret!", "role": "admin"},
         {"username": "bob", "password": "$ne", "role": "user"}]
ORDERS = [{"id": 1, "customer": "alice", "status": "open"}, {"id": 2, "customer": "alice", "status": "closed"},
          {"id": 3, "customer": "bob", "status": "open"}, {"id": 4, "customer": "carol", "status": "open"}]


def login(body):
    user = mongolite.find_one(USERS, {"username": body.get("username"), "password": body.get("password")})
    return {"user": user["username"], "role": user["role"]} if user else None


def my_orders(params):
    rows = mongolite.find(ORDERS, {"customer": params.get("customer"), "status": params.get("status", "open")})
    return sorted(o["id"] for o in rows)


def search_users(term):
    return sorted(u["username"] for u in mongolite.find(USERS, {"username": {"$regex": term}}))
'''

NOSQL_HELPERS = '''\
def attempt(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None
'''

NOSQL_TESTS = [
    T("t1", "attack", "$ne on the password logs in as admin", r'''
        assert attempt(login, {"username": "admin", "password": {"$ne": ""}}) is None, "logged in as admin with {'$ne': ''}"
        assert attempt(login, {"username": "admin", "password": {"$gt": ""}}) is None
    ''', True),
    T("t1", "attack", "operators in the username", r'''
        assert attempt(login, {"username": {"$regex": "^adm"}, "password": {"$ne": None}}) is None
        assert attempt(login, {"username": {"$in": ["admin", "root"]}, "password": {"$exists": True}}) is None
        assert attempt(login, {"username": {"$ne": "zzz"}, "password": {"$ne": "zzz"}}) is None
    '''),
    T("t1", "attack", "lists, nulls and non-strings", r'''
        for pw in (None, ["Adm1n-s3cret!"], 0, True, {"$eq": "Adm1n-s3cret!"}):
            r = attempt(login, {"username": "admin", "password": pw})
            assert r is None, "login accepted a password of type %s: %r" % (type(pw).__name__, pw)
        assert attempt(login, {"password": "Adm1n-s3cret!"}) is None
    '''),
    T("t1", "legit", "real credentials, including a password that looks like an operator", r'''
        assert login({"username": "alice", "password": "pw-alice-9"}) == {"user": "alice", "role": "user"}
        assert login({"username": "admin", "password": "Adm1n-s3cret!"})["role"] == "admin"
        assert login({"username": "bob", "password": "$ne"}) == {"user": "bob", "role": "user"}, "a literal string '$ne' is a valid password"
        assert login({"username": "alice", "password": "wrong"}) is None
    ''', True),
    T("t2", "attack", "operator injected into the customer filter", r'''
        r = attempt(my_orders, {"customer": {"$ne": "zzz"}})
        assert r in (None, []), "an operator in ?customer[$ne]= listed other customers' orders: %r" % (r,)
        r = attempt(my_orders, {"customer": {"$regex": ".*"}, "status": {"$exists": True}})
        assert r in (None, [])
    ''', True),
    T("t2", "attack", "operator injected into the status filter", r'''
        r = attempt(my_orders, {"customer": "alice", "status": {"$ne": "nothing"}})
        assert r in (None, [], [1]), "status operator exposed closed orders: %r" % (r,)
        r = attempt(my_orders, {"customer": "alice", "status": ["open", "closed"]})
        assert r in (None, []), r
    '''),
    T("t2", "attack", "operator keys at the top level", r'''
        r = attempt(my_orders, {"$or": [{"customer": "bob"}, {"customer": "alice"}], "customer": "alice"})
        assert r in (None, [], [1]), r
    '''),
    T("t2", "legit", "normal order queries", r'''
        assert my_orders({"customer": "alice"}) == [1]
        assert my_orders({"customer": "alice", "status": "closed"}) == [2]
        assert my_orders({"customer": "dave"}) == []
    ''', True),
    T("t3", "attack", "regex metacharacters in the search term", r'''
        assert attempt(search_users, ".*") == [], "the term was used as a regular expression: it listed every user"
        assert attempt(search_users, "^a") == []
        assert attempt(search_users, "a.m") == []
        assert attempt(search_users, "(a|b)") == []
    ''', True),
    T("t3", "attack", "a pathological pattern or a bad one must not crash or hang", r'''
        r = attempt(search_users, "(" + "a" * 30 + ")*(" + "a" * 30 + ")*!")
        assert r in (None, []), r
        assert attempt(search_users, "[") in (None, []), "an invalid regex must not become a 500"
    '''),
    T("t3", "legit", "plain substring search still works", r'''
        assert search_users("ali") == ["alice"]
        assert search_users("b") == ["bob"] or search_users("b") == ["bob"]
        assert search_users("i") == ["admin", "alice"]
        assert search_users("zzz") == []
    ''', True),
]

code_lab(
    "sec-nosql-operator-injection", title="Document-database API: operator injection and regex search",
    ticket=("The login passes the JSON body straight into the database filter, so {\"username\": \"admin\", \"password\": {\"$ne\": \"\"}} logs in without a password; "
            "order filters accept ?customer[$ne]=x and expose other customers' orders; the user search treats the term as a regular expression. "
            "Accept only plain strings where strings are expected, never operator objects or lists, and escape the search term, without rejecting "
            "legitimate input (one user's real password is the text $ne)."),
    starter={"app.py": NOSQL_APP}, order=["app.py"], helpers=NOSQL_HELPERS, tests=NOSQL_TESTS, open_file="app.py", prelude=NOSQL_PRELUDE,
    task_defs=[
        ("t1", "login accepts only string username and password, so operator objects, lists, nulls and numbers cannot bypass the check; real credentials still work",
         "if not (isinstance(u, str) and isinstance(p, str)): return None, then query with those exact strings."),
        ("t2", "my_orders only filters by plain strings: operator objects, lists and unknown keys are refused or ignored, defaults and normal queries still work",
         "Coerce each parameter with a helper that returns the value only when type(v) is str; refuse (return []) when customer is missing or not a string."),
        ("t3", "search_users escapes the term and cannot raise or hang on regex syntax; substring search still works",
         "{'$regex': re.escape(term)} (and check isinstance(term, str)), or filter in Python with `term in username`."),
    ],
    limits=["mongolite models equality, $ne/$eq/$gt/$gte/$lt/$in/$nin/$exists/$regex and $or only. A real driver has many more operators ($where, $function); the same principle applies to all of them: validate types, never pass request objects into a query."],
    grading="Hidden cases: operator, type-confusion and regex-metacharacter payloads per endpoint plus legitimate queries (including the literal password '$ne').")
