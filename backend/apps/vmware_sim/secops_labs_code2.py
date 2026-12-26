"""Security labs 5-8: insecure deserialisation, password hashing, JWT verification, IDOR / missing authorisation."""

from __future__ import annotations

from .secops_code_kit import T, code_lab

# ══ 5. Insecure deserialisation ══════════════════════════════════════════════════════════════════════════════════════════

DESER_APP = '''\
# app.py - session cookies and saved filters for an admin console
import pickle

SECRET_KEY = b"change-me-before-production"


def dump_session(data):
    """Serialise a session dict for the cookie (bytes or str)."""
    return pickle.dumps(data)


def load_session(blob):
    """Return the session dict stored in the cookie; raise on anything that is not ours."""
    return pickle.loads(blob)


def parse_filter(expr):
    """Parse a saved-filter literal such as {"status": ["open", "new"], "limit": 10}."""
    return eval(expr)
'''

DESER_HELPERS = '''\
import json, os, pickle

PWN_ENV = "FIXIT_PWNED"

def pwn_payload_p0():
    return b"cbuiltins\\neval\\n(S\\"__import__('os').environ.__setitem__('FIXIT_PWNED','1')\\"\\ntR."

class _Evil:
    def __reduce__(self):
        return (eval, ("__import__('os').environ.__setitem__('FIXIT_PWNED','2')",))

def pwn_payload_p2():
    return pickle.dumps(_Evil(), protocol=2)

def attempt(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None

def pwned():
    return PWN_ENV in os.environ

def reset():
    os.environ.pop(PWN_ENV, None)

SAMPLE = {"user": "alice", "cart": [{"sku": "A1", "qty": 2}], "coupon": None, "n": 3.5, "admin": False}
'''

DESER_TESTS = [
    T("t1", "attack", "protocol-0 pickle that runs eval()", r'''
        reset(); attempt(load_session, pwn_payload_p0())
        assert not pwned(), "load_session executed code from the cookie"; reset()
    ''', True),
    T("t1", "attack", "protocol-2 pickle with a __reduce__ gadget", r'''
        reset(); attempt(load_session, pwn_payload_p2())
        assert not pwned(), "load_session executed code from a __reduce__ gadget"; reset()
    '''),
    T("t1", "attack", "pickle inside a str and a bytearray", r'''
        reset(); attempt(load_session, pwn_payload_p0().decode("latin-1")); attempt(load_session, bytearray(pwn_payload_p0()))
        assert not pwned(); reset()
    '''),
    T("t1", "legit", "a session survives dump then load", r'''
        assert load_session(dump_session(SAMPLE)) == SAMPLE, "the session changed in the round trip"
    ''', True),
    T("t1", "legit", "nested lists, floats and unicode", r'''
        d = {"a": [1, 2, {"b": [True, None]}], "name": "Zoë", "f": 0.25}
        assert load_session(dump_session(d)) == d
    '''),
    T("t2", "attack", "unsigned JSON forged by the attacker", r'''
        for forged in (json.dumps({"user": "admin", "admin": True}), json.dumps({"user": "admin", "admin": True}).encode()):
            r = attempt(load_session, forged)
            assert r is None, "an unsigned, attacker-made cookie was accepted: %r" % (r,)
    ''', True),
    T("t2", "attack", "a valid cookie with one byte changed", r'''
        blob = dump_session(SAMPLE); raw = blob if isinstance(blob, bytes) else blob.encode()
        i = len(raw) // 2
        tampered = raw[:i] + bytes([raw[i] ^ 1]) + raw[i + 1:]
        for cand in (tampered, tampered.decode("latin-1")):
            r = attempt(load_session, cand)
            assert r is None, "a tampered cookie was accepted: %r" % (r,)
    ''', True),
    T("t2", "attack", "truncated and empty cookies", r'''
        blob = dump_session(SAMPLE); raw = blob if isinstance(blob, bytes) else blob.encode()
        for cand in (raw[:-4], raw[:10], b"", raw + b"x"):
            assert attempt(load_session, cand) is None, "a damaged cookie was accepted"
    '''),
    T("t2", "attack", "swap the payload of one cookie onto the signature of another", r'''
        a = dump_session(SAMPLE); b = dump_session({"user": "admin", "admin": True})
        a = a if isinstance(a, bytes) else a.encode(); b = b if isinstance(b, bytes) else b.encode()
        k = len(a) // 2
        mixed = b[:k] + a[k:]
        r = attempt(load_session, mixed)
        assert r is None or r == SAMPLE, "a cookie assembled from two others was accepted: %r" % (r,)
    '''),
    T("t2", "legit", "a freshly signed cookie is accepted every time", r'''
        blob = dump_session(SAMPLE)
        for _ in range(3):
            assert load_session(blob) == SAMPLE
    ''', True),
    T("t3", "attack", "eval of an attacker expression", r'''
        reset(); attempt(parse_filter, "__import__('os').environ.__setitem__('FIXIT_PWNED','3')")
        assert not pwned(), "parse_filter executed an expression"; reset()
    ''', True),
    T("t3", "attack", "attribute-walk gadget", r'''
        r = attempt(parse_filter, "().__class__.__bases__[0].__subclasses__()")
        assert r is None, "parse_filter evaluated a Python expression instead of a literal: %r" % (str(r)[:40],)
    '''),
    T("t3", "attack", "arithmetic is not a literal", r'''
        assert attempt(parse_filter, "2*3") is None, "parse_filter evaluated an arithmetic expression"
    '''),
    T("t3", "legit", "a saved filter literal", r'''
        assert parse_filter('{"status": ["open", "new"], "limit": 10, "all": True, "none": None}') == {"status": ["open", "new"], "limit": 10, "all": True, "none": None}
    ''', True),
    T("t3", "legit", "numbers, lists and negative values", r'''
        assert parse_filter("[1, 2.5, -5]") == [1, 2.5, -5]
        assert parse_filter("'text'") == "text"
    '''),
]

code_lab(
    "sec-deserialisation-safe-formats", title="Session cookies: stop deserialising attacker-controlled pickles",
    ticket=("The admin console stores its session in a pickled cookie and evaluates saved filters with eval(). Both execute "
            "attacker input. Replace pickle with a data-only format, authenticate the cookie so it cannot be forged or "
            "tampered with, and parse the saved filter without executing it. The grader's 'attacks' plant a harmless marker "
            "in the process environment when code runs; nothing else happens."),
    starter={"app.py": DESER_APP}, order=["app.py"], helpers=DESER_HELPERS, tests=DESER_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "load_session no longer executes code from the cookie, and sessions still round-trip",
         "Use json (data only) for dump_session/load_session. pickle.loads on untrusted bytes is code execution by design."),
        ("t2", "Cookies are signed: forged, tampered, truncated and mixed cookies are rejected; your own are accepted",
         "HMAC-SHA256 over the serialised payload with SECRET_KEY; compare with hmac.compare_digest; raise on mismatch or bad format."),
        ("t3", "parse_filter accepts literals only (no eval)",
         "ast.literal_eval parses Python literals and refuses calls, attribute access and operators."),
    ],
    limits=["The 'remote code execution' is a harmless marker set in the sandbox process environment, not a command; the pickle opcodes are the real attack technique.",
            "Signing makes the cookie tamper-proof, not secret: anything you put in it is readable by the user. Rotating SECRET_KEY and expiring sessions are the next steps and are not graded here."],
    grading="Hidden cases: several pickle gadgets, forged/tampered/truncated cookies, and legitimate round trips and filters.")

# ══ 6. Password hashing ══════════════════════════════════════════════════════════════════════════════════════════════════

PW_APP = '''\
# app.py - password storage for a small web app
import hashlib


def hash_password(password):
    """Return the string to store in the users table."""
    return hashlib.md5(password.encode()).hexdigest()


def verify_password(password, stored):
    return hashlib.md5(password.encode()).hexdigest() == stored


def needs_rehash(stored):
    """True when `stored` was made with an old or weak scheme and should be replaced at the next login."""
    return False


def login(users, username, password):
    """users: dict username -> stored hash. Returns True for valid credentials."""
    stored = users.get(username)
    return stored is not None and verify_password(password, stored)
'''

PW_HELPERS = '''\
import hashlib, time

def md5h(p): return hashlib.md5(p.encode()).hexdigest()

def attempt(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None

def cost_ms(pw="correct horse"):
    best = 1e9
    for _ in range(2):
        t = time.perf_counter(); hash_password(pw); best = min(best, time.perf_counter() - t)
    return best * 1000
'''

PW_TESTS = [
    T("t1", "attack", "a fast unsalted digest of the password", r'''
        h = hash_password("hunter2")
        for fn in (hashlib.md5, hashlib.sha1, hashlib.sha256, hashlib.sha512):
            assert h != fn(b"hunter2").hexdigest(), "the stored value is a plain %s of the password" % fn().name
        assert "hunter2" not in h
    ''', True),
    T("t1", "attack", "the same password hashes to the same value (no salt)", r'''
        assert hash_password("hunter2") != hash_password("hunter2"), "two users with one password would share a hash: add a random per-hash salt"
    ''', True),
    T("t1", "attack", "hashing is as cheap as a digest", r'''
        ms = cost_ms()
        assert ms >= 20, "hash_password took %.2f ms; a password KDF (argon2id, bcrypt, scrypt, PBKDF2 with a high iteration count) should take tens of milliseconds" % ms
    '''),
    T("t1", "legit", "stored value is a text string that fits a column", r'''
        h = hash_password("hunter2"); assert isinstance(h, str) and 20 < len(h) < 300
    '''),
    T("t1", "legit", "verify accepts the right password, refuses the wrong one", r'''
        h = hash_password("hunter2")
        assert verify_password("hunter2", h) is True and verify_password("hunter3", h) is False
    ''', True),
    T("t1", "legit", "long and non-ASCII passwords", r'''
        for pw in ("pässwörd ✓", "x" * 1000, ""):
            assert verify_password(pw, hash_password(pw)), "password %r did not verify" % pw[:12]
    '''),
    T("t3", "attack", "garbage in the stored column raises instead of refusing", r'''
        for bad in ("", "garbage", "$$$", "a$b$c", None, "scrypt$x$y"):
            r = attempt(verify_password, "hunter2", bad)
            assert r is False, "a malformed stored value %r gave %r instead of False" % (bad, r)
    ''', True),
    T("t3", "attack", "a different user's hash does not verify", r'''
        assert verify_password("hunter2", hash_password("hunter3")) is False
    '''),
    T("t3", "legit", "legacy MD5 rows still verify so users can log in once and be migrated", r'''
        assert verify_password("hunter2", md5h("hunter2")) is True, "existing users with an MD5 hash could no longer log in"
        assert verify_password("wrong", md5h("hunter2")) is False
    ''', True),
    T("t2", "attack", "a wrong password must not change or upgrade the stored hash", r'''
        users = {"alice": md5h("hunter2")}
        assert login(users, "alice", "wrong") is False and users["alice"] == md5h("hunter2")
    ''', True),
    T("t2", "attack", "legacy hash is flagged, a new hash is not", r'''
        assert needs_rehash(md5h("hunter2")) is True, "a legacy MD5 value must be flagged for rehash"
        assert needs_rehash(hash_password("hunter2")) is False, "a freshly made hash must not be flagged (it would be rehashed on every login)"
    '''),
    T("t2", "legit", "a legacy user logs in once and is silently upgraded", r'''
        users = {"alice": md5h("hunter2")}
        assert login(users, "alice", "hunter2") is True
        assert users["alice"] != md5h("hunter2"), "the legacy hash was not replaced after a successful login"
        assert not needs_rehash(users["alice"]) and login(users, "alice", "hunter2") is True
    ''', True),
    T("t2", "legit", "a user with a modern hash logs in without the stored value churning", r'''
        users = {"bob": hash_password("s3cret")}; before = users["bob"]
        assert login(users, "bob", "s3cret") is True and users["bob"] == before
    '''),
    T("t2", "legit", "unknown users are refused", r'''
        assert login({}, "ghost", "x") is False
    '''),
    T("t3", "attack", "three users with one password end up with three different stored values", r'''
        users = {"u1": md5h("same-pw"), "u2": md5h("same-pw"), "u3": md5h("same-pw")}
        for u in users:
            assert login(users, u, "same-pw") is True
        assert len(set(users.values())) == 3 and all(v != md5h("same-pw") for v in users.values()), "migrated hashes must be salted: identical passwords produced identical (or legacy) values"
    ''', True),
]

code_lab(
    "sec-password-hashing-migrate", title="User table: replace MD5 with a password KDF and migrate on login",
    ticket=("The breach drill shows the users table holds unsalted MD5 hashes that crack in seconds. Store new passwords with "
            "a slow, salted password hash, keep existing users able to log in, and upgrade their stored hash the first time "
            "they authenticate. The grader checks behaviour (salting, cost, verification, migration), not which library you used."),
    starter={"app.py": PW_APP}, order=["app.py"], helpers=PW_HELPERS, tests=PW_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "New hashes are salted, slow and verifiable (not a bare digest)",
         "hashlib.pbkdf2_hmac('sha512', pw, salt, 210000) (or 'sha256' with 600000), with os.urandom(16) salt; store 'scheme$params$salt$hash'. argon2id / bcrypt are the first choice where the package is installed."),
        ("t2", "needs_rehash flags legacy hashes and login upgrades them after a successful check (and only then)",
         "In login: verify first; if it passes and needs_rehash(stored), set users[username] = hash_password(password). verify_password must accept the legacy MD5 form for this to work."),
        ("t3", "verify_password handles new and legacy hashes, never raises on a malformed value, and migrated users get distinct salted hashes",
         "Dispatch on the stored prefix: your scheme, else a 32-hex-digit legacy MD5; compare with hmac.compare_digest; catch parse errors and return False."),
    ],
    limits=["The sandbox image has Python's standard library only, so argon2id and bcrypt (which need extra packages) cannot be imported here; PBKDF2 (and, on macOS and most Linux systems, hashlib.scrypt) is the sanctioned stdlib alternative; the checks measure salt, cost in milliseconds and behaviour. scrypt is not available on Windows.",
            "The cost check is a wall-clock floor (about 20 ms): it separates a password KDF from a digest, but real parameters should be tuned to your hardware and refreshed over time."],
    grading="Hidden cases: salt uniqueness, hash cost, verification, malformed stored values, legacy verification and login-time migration.")

# ══ 7. JWT verification ══════════════════════════════════════════════════════════════════════════════════════════════════

JWT_APP = '''\
# app.py - verify the bearer token on every API request (HS256 tokens issued by auth.acme.test)
import base64
import hashlib
import hmac
import json
import time


class InvalidToken(Exception):
    pass


def _b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify_token(token, key, audience="shop-api", issuer="https://auth.acme.test"):
    """Return the claims dict of a valid token, else raise InvalidToken."""
    header_b64, payload_b64, sig_b64 = token.split(".")
    header = json.loads(_b64d(header_b64))
    payload = json.loads(_b64d(payload_b64))
    if header["alg"] == "none":
        return payload
    digest = getattr(hashlib, "sha" + header["alg"][2:])
    expected = hmac.new(key, (header_b64 + "." + payload_b64).encode(), digest).digest()
    if _b64d(sig_b64) != expected:
        raise InvalidToken("bad signature")
    return payload


def load_secret(env):
    """The signing key from the process environment (a dict here), as bytes."""
    return env.get("JWT_SECRET", "secret").encode()
'''

JWT_HELPERS = '''\
import base64, hashlib, hmac, json, time

KEY = b"S3cret-Signing-Key-0123456789abcdef!"
ISS = "https://auth.acme.test"

def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

def mint(claims=None, alg="HS256", key=KEY, header=None, sign=True, drop=()):
    now = int(time.time())
    c = {"sub": "alice", "role": "user", "iss": ISS, "aud": "shop-api", "iat": now, "nbf": now - 5, "exp": now + 600}
    c.update(claims or {})
    for k in drop:
        c.pop(k, None)
    h = header if header is not None else {"alg": alg, "typ": "JWT"}
    h64, p64 = b64(json.dumps(h).encode()), b64(json.dumps(c).encode())
    sig = b""
    if sign:
        dig = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}[alg]
        sig = hmac.new(key, (h64 + "." + p64).encode(), dig).digest()
    return h64 + "." + p64 + "." + b64(sig)

def rejected(token):
    try:
        verify_token(token, KEY)
    except Exception:
        return True
    return False

def reject_all(*tokens, why=""):
    for t in tokens:
        assert rejected(t), "an invalid token was accepted: %s" % why
'''

JWT_TESTS = [
    T("t1", "attack", "alg: none with an empty signature", r'''
        t = mint({"role": "admin"}, header={"alg": "none", "typ": "JWT"}, sign=False)
        reject_all(t, why="alg=none")
    ''', True),
    T("t1", "attack", "alg 'None' / 'NONE' spellings and a missing signature segment", r'''
        for a in ("None", "NONE", "nOnE"):
            reject_all(mint({"role": "admin"}, header={"alg": a}, sign=False), why="alg=%s" % a)
        reject_all(".".join(mint({"role": "admin"}, header={"alg": "none"}, sign=False).split(".")[:2]), why="two-segment token")
    '''),
    T("t1", "attack", "payload changed, original signature kept", r'''
        h, p, s = mint().split("."); evil = b64(json.dumps({"sub": "alice", "role": "admin", "iss": ISS, "aud": "shop-api", "exp": int(time.time()) + 600}).encode())
        reject_all(h + "." + evil + "." + s, why="tampered payload")
    ''', True),
    T("t1", "attack", "signed with a different key", r'''
        reject_all(mint(key=b"attacker-key-attacker-key-attacker-key!"), why="wrong key")
    '''),
    T("t1", "attack", "an algorithm other than HS256 (HS512, correctly signed)", r'''
        reject_all(mint(alg="HS512"), mint(alg="HS384"), why="the policy allows HS256 only; the header must not choose the algorithm")
    ''', True),
    T("t1", "attack", "garbage", r'''
        reject_all("", "a.b", "a.b.c", "....", "not-a-token", why="malformed input must raise, not crash the request")
    '''),
    T("t1", "legit", "a valid HS256 token", r'''
        c = verify_token(mint({"sub": "alice"}), KEY); assert c["sub"] == "alice" and c["role"] == "user", "a valid token was refused: %r" % (c,)
    ''', True),
    T("t1", "legit", "unicode claims", r'''
        assert verify_token(mint({"name": "Zoë ✓"}), KEY)["name"] == "Zoë ✓"
    '''),
    T("t2", "attack", "expired token", r'''
        reject_all(mint({"exp": int(time.time()) - 60}), why="expired")
    ''', True),
    T("t2", "attack", "token that is not valid yet", r'''
        reject_all(mint({"nbf": int(time.time()) + 3600}), why="nbf in the future")
    '''),
    T("t2", "attack", "token for another audience or issuer", r'''
        reject_all(mint({"aud": "other-api"}), mint({"iss": "https://evil.example"}), mint({"aud": ["a", "b"]}), why="wrong aud/iss")
    ''', True),
    T("t2", "attack", "no expiry at all", r'''
        reject_all(mint(drop=("exp",)), why="tokens without exp live forever")
    '''),
    T("t2", "legit", "audience given as a list that contains ours", r'''
        assert verify_token(mint({"aud": ["web", "shop-api"]}), KEY)["sub"] == "alice"
    ''', True),
    T("t2", "legit", "a token that has only just started to be valid", r'''
        assert verify_token(mint({"nbf": int(time.time()) - 1, "exp": int(time.time()) + 30}), KEY)["sub"] == "alice"
    '''),
    T("t3", "attack", "no secret configured falls back to a default", r'''
        assert attempt(load_secret, {}) is None, "a missing JWT_SECRET must stop the service, not fall back to a default"
    ''', True),
    T("t3", "attack", "short or placeholder secrets", r'''
        for weak in ("secret", "changeme", "x" * 31, ""):
            assert attempt(load_secret, {"JWT_SECRET": weak}) is None, "a weak secret (%r) was accepted" % weak[:8]
    ''', True),
    T("t3", "legit", "a strong secret is returned unchanged", r'''
        k = load_secret({"JWT_SECRET": "G7q!x9Zr-2mLw0VbN4hTe8Ys1Kd5Pc3A"})
        assert k in (b"G7q!x9Zr-2mLw0VbN4hTe8Ys1Kd5Pc3A", "G7q!x9Zr-2mLw0VbN4hTe8Ys1Kd5Pc3A")
    ''', True),
]
JWT_TESTS_HELPER_EXTRA = '''
def attempt(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None
'''

code_lab(
    "sec-jwt-verify-hardening", title="API gateway: JWT verification that does not trust the token",
    ticket=("The gateway's token check honours alg=none, lets the header pick the algorithm, ignores expiry and falls back to the "
            "secret 'secret'. Pin the algorithm, verify the signature in constant time, validate exp/nbf/iss/aud, and refuse to "
            "start without a strong signing secret. A valid token must still work."),
    starter={"app.py": JWT_APP}, order=["app.py"], helpers=JWT_HELPERS + JWT_TESTS_HELPER_EXTRA, tests=JWT_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "Signatures are checked with a pinned HS256: alg=none, other algorithms, tampering, wrong keys and garbage are rejected",
         "Ignore header['alg'] except to require it equals 'HS256'; recompute HMAC-SHA256 and compare with hmac.compare_digest; wrap parsing so every failure is InvalidToken."),
        ("t2", "exp (required), nbf, iss and aud are enforced, with aud allowed to be a list",
         "Compare against time.time(); require an exp claim; aud may be a string or a list containing the audience."),
        ("t3", "load_secret fails closed: missing, short (<32 bytes) or placeholder secrets raise",
         "Read env['JWT_SECRET'] with no default and raise if it is absent or too short."),
    ],
    limits=["HS256 with a shared secret is modelled; RS256/JWKS key rotation and key-id handling are out of scope (the algorithm-confusion variant is covered by pinning the algorithm).",
            "Token revocation and refresh are not modelled: a stolen but unexpired token is valid until exp."],
    grading="Hidden cases: forged, tampered, expired and mis-addressed tokens, plus valid tokens and secret-loading rules.")

# ══ 8. IDOR / missing authorisation ══════════════════════════════════════════════════════════════════════════════════════

IDOR_APP = '''\
# app.py - invoice API handlers. `store` is the data (dicts); `current_user` is {'id': .., 'role': 'user'|'admin'} or None.


def get_invoice(store, current_user, invoice_id):
    return store["invoices"][invoice_id]


def list_invoices(store, current_user):
    return list(store["invoices"].values())


def delete_invoice(store, current_user, invoice_id):
    del store["invoices"][invoice_id]


def update_profile(store, current_user, user_id, fields):
    store["users"][user_id].update(fields)
    return store["users"][user_id]


def export_all_invoices(store, current_user):
    """Finance export of every invoice (admins only)."""
    return list(store["invoices"].values())
'''

IDOR_HELPERS = '''\
import copy

def make_store():
    return {"users": {1: {"id": 1, "email": "alice@acme.test", "display_name": "Alice", "role": "user"},
                      2: {"id": 2, "email": "bob@acme.test", "display_name": "Bob", "role": "user"},
                      3: {"id": 3, "email": "root@acme.test", "display_name": "Root", "role": "admin"}},
            "invoices": {101: {"id": 101, "owner": 1, "total": 40}, 102: {"id": 102, "owner": 2, "total": 75}, 103: {"id": 103, "owner": 2, "total": 12}}}

ALICE = {"id": 1, "role": "user"}
BOB = {"id": 2, "role": "user"}
ROOT = {"id": 3, "role": "admin"}

def outcome(fn, *a):
    """('ok', value) or ('err', exception type name, message)."""
    try:
        return ("ok", fn(*a))
    except Exception as e:
        return ("err", type(e).__name__, str(e))

def denied(res):
    return res[0] == "err" or res[1] is None
'''

IDOR_TESTS = [
    T("t1", "attack", "bob reads alice's invoice", r'''
        s = make_store(); assert denied(outcome(get_invoice, s, BOB, 101)), "bob could read alice's invoice 101"
    ''', True),
    T("t1", "attack", "the list shows only the caller's own invoices", r'''
        s = make_store(); r = outcome(list_invoices, s, BOB)
        assert r[0] == "ok" and sorted(i["id"] for i in r[1]) == [102, 103], "list_invoices returned other users' invoices: %r" % (r,)
    ''', True),
    T("t1", "attack", "no user at all", r'''
        s = make_store(); assert denied(outcome(get_invoice, s, None, 101)) and denied(outcome(list_invoices, s, None)), "an unauthenticated caller got data"
    '''),
    T("t1", "legit", "alice reads her own invoice", r'''
        s = make_store(); r = outcome(get_invoice, s, ALICE, 101); assert r[0] == "ok" and r[1]["total"] == 40, "owner was refused: %r" % (r,)
    ''', True),
    T("t1", "legit", "an admin can read any invoice and list them all", r'''
        s = make_store(); assert outcome(get_invoice, s, ROOT, 102)[0] == "ok"
        r = outcome(list_invoices, s, ROOT); assert r[0] == "ok" and len(r[1]) == 3
    '''),
    T("t2", "attack", "alice deletes bob's invoice", r'''
        s = make_store(); outcome(delete_invoice, s, ALICE, 102); assert 102 in s["invoices"], "an invoice was deleted by a non-owner"
    ''', True),
    T("t2", "attack", "existence oracle: forbidden and missing look different", r'''
        s = make_store()
        a, b = outcome(get_invoice, s, ALICE, 102), outcome(get_invoice, s, ALICE, 999)
        assert denied(a) and denied(b)
        assert a[:2] == b[:2] if a[0] == "err" and b[0] == "err" else a == b, "'exists but not yours' and 'does not exist' answer differently (%r vs %r): an attacker can enumerate ids" % (a[:3], b[:3])
        a, b = outcome(delete_invoice, s, ALICE, 102), outcome(delete_invoice, s, ALICE, 999)
        assert (a[:3] if a[0] == "err" else a) == (b[:3] if b[0] == "err" else b), "delete answers differently for foreign and missing ids"
    ''', True),
    T("t2", "legit", "an owner deletes her own invoice, an admin deletes any", r'''
        s = make_store(); assert outcome(delete_invoice, s, ALICE, 101)[0] == "ok" and 101 not in s["invoices"]
        assert outcome(delete_invoice, s, ROOT, 103)[0] == "ok" and 103 not in s["invoices"]
    ''', True),
    T("t3", "attack", "alice edits bob's profile", r'''
        s = make_store(); outcome(update_profile, s, ALICE, 2, {"email": "evil@x.test"})
        assert s["users"][2]["email"] == "bob@acme.test", "a user edited someone else's profile"
    ''', True),
    T("t3", "attack", "mass assignment: promote yourself", r'''
        s = make_store(); outcome(update_profile, s, ALICE, 1, {"role": "admin", "display_name": "Alice"})
        assert s["users"][1]["role"] == "user", "a user changed her own role by sending an extra field"
    ''', True),
    T("t3", "attack", "mass assignment: change the id", r'''
        s = make_store(); outcome(update_profile, s, ALICE, 1, {"id": 2})
        assert s["users"][1]["id"] == 1 and s["users"][2]["email"] == "bob@acme.test"
    '''),
    T("t3", "attack", "a normal user runs the finance export", r'''
        s = make_store(); assert denied(outcome(export_all_invoices, s, ALICE)), "the admin-only export ran for a normal user"
    ''', True),
    T("t3", "legit", "a user updates her own email and display name", r'''
        s = make_store(); r = outcome(update_profile, s, ALICE, 1, {"email": "alice2@acme.test", "display_name": "Al"})
        assert r[0] == "ok" and s["users"][1]["email"] == "alice2@acme.test" and s["users"][1]["display_name"] == "Al", "a normal profile edit failed: %r" % (r[:3],)
    ''', True),
    T("t3", "legit", "an admin edits another user's email and runs the export", r'''
        s = make_store(); assert outcome(update_profile, s, ROOT, 2, {"email": "bob2@acme.test"})[0] == "ok" and s["users"][2]["email"] == "bob2@acme.test"
        r = outcome(export_all_invoices, s, ROOT); assert r[0] == "ok" and len(r[1]) == 3
    '''),
]

code_lab(
    "sec-idor-authorisation-checks", title="Invoice API: object-level authorisation (IDOR) and mass assignment",
    ticket=("Any signed-in user can fetch, list, delete and edit anyone's invoices and profiles, promote themselves with an "
            "extra 'role' field, and run the admin export. Enforce ownership and role checks in the handlers, answer 'not "
            "yours' and 'does not exist' identically, and allow only the profile fields users may change."),
    starter={"app.py": IDOR_APP}, order=["app.py"], helpers=IDOR_HELPERS, tests=IDOR_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "Reading is limited to the owner (or an admin); the list is filtered; anonymous callers get nothing",
         "Look the object up, compare invoice['owner'] to current_user['id'] unless role == 'admin'; refuse current_user None."),
        ("t2", "Deleting needs ownership too, and foreign and missing ids give the same answer",
         "Raise the same exception (for example LookupError('not found')) for 'not yours' and 'does not exist'."),
        ("t3", "Profile edits are limited to the caller (or an admin) and to email/display_name; the export is admin-only",
         "Allow-list the fields you copy (never update(fields) blindly) and check the role in export_all_invoices."),
    ],
    limits=["Authentication is assumed: current_user is already the verified identity. Session handling and CSRF are separate labs.",
            "Using a hard-to-guess id (UUID) reduces enumeration but is not authorisation; the checks here do not depend on ids being guessable."],
    grading="Hidden cases: cross-user reads, writes and deletes, existence-oracle comparison, mass assignment, and legitimate owner/admin flows.")
