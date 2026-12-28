"""Engagement 2, Meridian Bank: single sign-on, user provisioning and audit integration."""
from fde_common import add

ENG = "Meridian Bank"

# ---------------------------------------------------------------------------------------------- 5. architecture review
_CONSTRAINTS = '''
"""Meridian's agreed non-functional requirements and price list (read-only)."""

PEAK_RPS = 450            # requests per second at month end
RPS_PER_API_REPLICA = 120
MONTHLY_BUDGET = 5200
PII_REGION = "eu-central"
MONTHLY_COST_PER_REPLICA = {"gateway": 200, "api": 350, "audit_worker": 150, "db": 900, "audit_log": 300}

# Zones, from most exposed to least: internet, dmz, app, data
'''

_DESIGN_STARTER = '''
"""The design you will defend at Meridian's architecture board.

Rules from the board:
  * the browser (internet) reaches the gateway and nothing else; only the app zone talks to the data zone;
  * every flow is encrypted; users authenticate with "oidc" at the edge, services with "mtls";
  * anything holding personal data runs in the permitted region;
  * the service that takes money requests survives the loss of one replica at peak; gateway, database and audit log
    are never single instances;
  * every change made through the API reaches an append-only audit log that is separate from the database, directly or
    through the audit worker;
  * the monthly bill stays inside budget.

Edit DESIGN. Component names must stay: gateway, api, audit_worker, db, audit_log ("browser" is the user's and is not listed).
"""
DESIGN = {
    "components": {
        "gateway": {"zone": "dmz", "region": "us-east", "replicas": 1, "stores_pii": False},
        "api": {"zone": "app", "region": "us-east", "replicas": 3, "stores_pii": True},
        "audit_worker": {"zone": "app", "region": "us-east", "replicas": 1, "stores_pii": True},
        "db": {"zone": "data", "region": "us-east", "replicas": 1, "stores_pii": True},
        "audit_log": {"zone": "data", "region": "us-east", "replicas": 1, "stores_pii": True},
    },
    "flows": [
        {"from": "browser", "to": "gateway", "auth": "none", "tls": True},
        {"from": "gateway", "to": "api", "auth": "none", "tls": False},
        {"from": "browser", "to": "db", "auth": "none", "tls": False},
        {"from": "api", "to": "db", "auth": "mtls", "tls": True},
    ],
}
'''

_DESIGN_SOLUTION = '''
DESIGN = {
    "components": {
        "gateway": {"zone": "dmz", "region": "eu-central", "replicas": 2, "stores_pii": False},
        "api": {"zone": "app", "region": "eu-central", "replicas": 5, "stores_pii": True},
        "audit_worker": {"zone": "app", "region": "eu-central", "replicas": 2, "stores_pii": True},
        "db": {"zone": "data", "region": "eu-central", "replicas": 2, "stores_pii": True},
        "audit_log": {"zone": "data", "region": "eu-central", "replicas": 2, "stores_pii": True},
    },
    "flows": [
        {"from": "browser", "to": "gateway", "auth": "oidc", "tls": True},
        {"from": "gateway", "to": "api", "auth": "mtls", "tls": True},
        {"from": "api", "to": "db", "auth": "mtls", "tls": True},
        {"from": "api", "to": "audit_worker", "auth": "mtls", "tls": True},
        {"from": "audit_worker", "to": "audit_log", "auth": "mtls", "tls": True},
    ],
}
'''

add(
    slug="fde-architecture-review-bank", engagement=ENG, stage="Architecture", language="python",
    title="Get Meridian's design past the architecture review board",
    difficulty="medium", minutes=35, xp=240,
    summary="Repair a design so it meets exposure, residency, availability, audit and budget rules at the same time.",
    ticket="The first design for Meridian's payments integration was sent back: it exposes the database, holds personal data "
           "outside the permitted region, has no audit path and would not survive month end. Submit a design that passes.",
    objectives=["Fix trust boundaries, authentication and encryption on every flow",
                "Size each tier for peak load and the loss of an instance, inside the budget",
                "Keep personal data in region and give every change an audit path"],
    edit="solution.py",
    files={"constraints.py": _CONSTRAINTS, "solution.py": _DESIGN_STARTER},
    prelude="""
        C = DESIGN["components"]
        F = DESIGN["flows"]
        NAMES = {"gateway", "api", "audit_worker", "db", "audit_log"}
        def zone(n):
            return "internet" if n == "browser" else C[n]["zone"]
    """,
    visible=[("the components are the agreed five", """
        assert set(C) == NAMES, sorted(C)
        assert C["gateway"]["zone"] == "dmz" and C["api"]["zone"] == "app" and C["db"]["zone"] == "data"
        assert C["audit_worker"]["zone"] == "app" and C["audit_log"]["zone"] == "data"
    """)],
    hidden=[
        ("trust boundaries hold", """
            for f in F:
                if f["from"] == "browser":
                    assert f["to"] == "gateway", "the browser reaches " + f["to"]
                if zone(f["to"]) == "data":
                    assert zone(f["from"]) == "app", f["from"] + " reaches the data zone"
        """),
        ("every flow is encrypted and authenticated", """
            for f in F:
                assert f["tls"] is True, f
                assert f["auth"] == ("oidc" if f["from"] == "browser" else "mtls"), f
        """),
        ("the request path exists", """
            edges = {(f["from"], f["to"]) for f in F}
            assert {("browser", "gateway"), ("gateway", "api"), ("api", "db")} <= edges, sorted(edges)
        """),
        ("changes reach a separate audit log", """
            edges = {(f["from"], f["to"]) for f in F}
            assert ("api", "audit_log") in edges or {("api", "audit_worker"), ("audit_worker", "audit_log")} <= edges, sorted(edges)
        """),
        ("personal data stays in region", """
            for name in ("api", "audit_worker", "db", "audit_log"):
                assert C[name]["stores_pii"] is True, name + " handles personal data"
                assert C[name]["region"] == PII_REGION, name + " is outside the permitted region"
        """),
        ("capacity survives a lost instance", """
            need = -(-PEAK_RPS // RPS_PER_API_REPLICA) + 1
            assert C["api"]["replicas"] >= need, "peak load fails when one api replica is lost"
            for name in ("gateway", "db", "audit_log"):
                assert C[name]["replicas"] >= 2, name + " is a single instance"
        """),
        ("the bill fits the budget", """
            bill = sum(MONTHLY_COST_PER_REPLICA[n] * C[n]["replicas"] for n in C)
            assert bill <= MONTHLY_BUDGET, "monthly cost %d is over budget" % bill
        """),
    ],
    hints=[
        (0, "Edit solution.py. Read constraints.py first, then walk each entry of DESIGN['flows'] and ask who can reach what."),
        (10, "Remove the browser-to-db flow. Add the api to audit_worker to audit_log path."),
        (25, "Peak is 450 requests per second and one api replica takes 120: four are needed, and one more for a failure."),
        (40, "Over-provisioning fails too: multiply replicas by MONTHLY_COST_PER_REPLICA and stay within 5200."),
        (60, "All in eu-central; gateway 2, api 5, audit_worker 2, db 2, audit_log 2; browser uses oidc, every other flow mtls, all tls."),
    ],
    solution=_DESIGN_SOLUTION,
    explanation="An architecture is a set of claims that can be checked: who reaches what, where data lives, what fails, what it costs.",
    learn=["Trust boundaries and residency", "N+1 sizing", "Cost as a design constraint"],
    limits=["The board's rules are checked on the declared design; nothing is provisioned."],
)

# ---------------------------------------------------------------------------------------------- 6. token validation
_TOKEN_STARTER = '''
"""Access-token validation for Meridian's payments API.

validate(token, now, fetch_jwks, cache) -> claims dict, or raise TokenError(code)
    token       compact JWT: base64url(header).base64url(claims).base64url(signature), no padding
    now         current time in seconds
    fetch_jwks  call it to get {kid: secret bytes} from the identity provider
    cache       a dict you may use to keep the key set between calls

    Checks, in this order, with the code raised:
      malformed   not three parts, or header/claims are not base64url JSON objects
      alg         header alg is not exactly "HS256"
      kid         the key id is unknown, even after fetching the key set once more
      signature   HMAC-SHA256 of "header.claims" does not match (compare in constant time)
      iss         iss is not ISSUER
      aud         AUDIENCE is not the aud string or in the aud list
      expired     exp missing, or now is past exp by more than LEEWAY
      not_yet     nbf present and more than LEEWAY in the future
    Fetch the key set at most once per call, and not at all when the cached set already has the key.

roles(claims) -> sorted list of application roles for claims["groups"] using GROUP_ROLES; unknown groups grant nothing.
"""
import base64
import hashlib
import hmac
import json

ISSUER = "https://id.meridian.example"
AUDIENCE = "payments-api"
LEEWAY = 60
GROUP_ROLES = {"pay-initiators": "payments:create", "pay-approvers": "payments:approve", "auditors": "audit:read"}


class TokenError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def validate(token, now, fetch_jwks, cache):
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=="))


def roles(claims):
    return sorted(claims.get("groups", []))
'''

_TOKEN_SOLUTION = '''
import base64
import hashlib
import hmac
import json

ISSUER = "https://id.meridian.example"
AUDIENCE = "payments-api"
LEEWAY = 60
GROUP_ROLES = {"pay-initiators": "payments:create", "pay-approvers": "payments:approve", "auditors": "audit:read"}


class TokenError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _b64(part):
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def validate(token, now, fetch_jwks, cache):
    try:
        head64, body64, sig64 = token.split(".")
        header, claims, signature = json.loads(_b64(head64)), json.loads(_b64(body64)), _b64(sig64)
    except (ValueError, TypeError):
        raise TokenError("malformed")
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise TokenError("malformed")
    if header.get("alg") != "HS256":
        raise TokenError("alg")
    kid = header.get("kid")
    if kid not in cache.get("keys", {}):
        cache["keys"] = fetch_jwks()
    if kid not in cache["keys"]:
        raise TokenError("kid")
    expected = hmac.new(cache["keys"][kid], (head64 + "." + body64).encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(expected, signature):
        raise TokenError("signature")
    if claims.get("iss") != ISSUER:
        raise TokenError("iss")
    aud = claims.get("aud")
    if AUDIENCE not in (aud if isinstance(aud, list) else [aud]):
        raise TokenError("aud")
    if "exp" not in claims or now > claims["exp"] + LEEWAY:
        raise TokenError("expired")
    if "nbf" in claims and claims["nbf"] > now + LEEWAY:
        raise TokenError("not_yet")
    return claims


def roles(claims):
    return sorted({GROUP_ROLES[g] for g in claims.get("groups", []) if g in GROUP_ROLES})
'''

add(
    slug="fde-token-validation-bank", engagement=ENG, stage="Integration", language="python",
    title="Meridian's API accepts any token that decodes",
    difficulty="hard", minutes=45, xp=300,
    summary="Validate signature, algorithm, issuer, audience and time, survive key rotation and map groups to roles.",
    ticket="A penetration tester edited the claims of a token in a text editor and approved a payment with it. Implement "
           "validation for the single sign-on integration before the bank's security review.",
    objectives=["Refuse unsigned, re-signed, mistargeted and expired tokens with a specific code",
                "Pick up a rotated signing key without refetching on every request",
                "Grant only the roles the bank's groups map to"],
    edit="solution.py",
    files={"solution.py": _TOKEN_STARTER},
    prelude="""
        import base64, hashlib, hmac, json
        KEYS = {"k1": b"first-signing-key", "k2": b"rotated-signing-key"}
        def enc(obj):
            raw = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
        def make(claims=None, kid="k1", alg="HS256", key=None):
            body = {"iss": "https://id.meridian.example", "aud": "payments-api", "exp": 2000, "sub": "ana"}
            body.update(claims or {})
            head = enc({"alg": alg, "kid": kid}) + "." + enc(body)
            return head + "." + enc(hmac.new(key or KEYS[kid], head.encode(), hashlib.sha256).digest())
        class Jwks:
            def __init__(self, keys):
                self.keys, self.calls = dict(keys), 0
            def __call__(self):
                self.calls += 1
                return dict(self.keys)
        def code(token, now=1000, jwks=None, cache=None):
            try:
                validate(token, now, jwks or Jwks(KEYS), {} if cache is None else cache)
            except TokenError as e:
                return e.code
            return "accepted"
    """,
    visible=[("a good token is accepted", """
        assert validate(make(), 1000, Jwks(KEYS), {})["sub"] == "ana"
        assert validate(make({"aud": ["other", "payments-api"]}), 1000, Jwks(KEYS), {})["sub"] == "ana"
    """)],
    hidden=[
        ("forged and unsigned tokens are refused", """
            head, body, sig = make().split(".")
            changed = enc({"iss": "https://id.meridian.example", "aud": "payments-api", "exp": 2000, "sub": "mallory"})
            assert code(head + "." + changed + "." + sig) == "signature"
            assert code(make(key=b"attacker-key")) == "signature"
            none = enc({"alg": "none", "kid": "k1"}) + "." + body + "."
            assert code(none) == "alg"
            assert code(make(alg="HS512")) == "alg"
        """),
        ("garbage is malformed", """
            for t in ("", "a.b", "a.b.c.d", "!!!.???.***", enc([1]) + "." + enc([2]) + ".x"):
                assert code(t) == "malformed", t
        """),
        ("claims are checked", """
            assert code(make({"iss": "https://id.evil.example"})) == "iss"
            assert code(make({"aud": "hr-api"})) == "aud"
            assert code(make({"aud": ["hr-api"]})) == "aud"
            assert code(make({"aud": "payments-api-test"})) == "aud"
        """),
        ("time has a small leeway only", """
            assert code(make({"exp": 1000}), now=1060) == "accepted"
            assert code(make({"exp": 1000}), now=1061) == "expired"
            assert code(make({"nbf": 1060})) == "accepted"
            assert code(make({"nbf": 1061})) == "not_yet"
            head = enc({"alg": "HS256", "kid": "k1"}) + "." + enc({"iss": "https://id.meridian.example", "aud": "payments-api"})
            assert code(head + "." + enc(hmac.new(KEYS["k1"], head.encode(), hashlib.sha256).digest())) == "expired"
        """),
        ("rotation refetches once and only when needed", """
            cache, jwks = {}, Jwks({"k1": KEYS["k1"]})
            assert code(make(), jwks=jwks, cache=cache) == "accepted" and jwks.calls == 1
            assert code(make(), jwks=jwks, cache=cache) == "accepted" and jwks.calls == 1
            jwks.keys["k2"] = KEYS["k2"]
            assert code(make(kid="k2"), jwks=jwks, cache=cache) == "accepted" and jwks.calls == 2
            jwks.calls = 0
            assert code(make(kid="k9", key=b"x"), jwks=jwks, cache=cache) == "kid" and jwks.calls == 1
        """),
        ("groups map to roles and nothing else", """
            got = roles({"groups": ["auditors", "pay-approvers", "payments:create", "domain-admins", "auditors"]})
            assert got == ["audit:read", "payments:approve"], got
            assert roles({}) == []
        """),
    ],
    hints=[
        (0, "solution.py only base64-decodes the claims. Split the token into three parts and decode header, claims and signature separately."),
        (10, "Never let the token choose the algorithm: compare header['alg'] with 'HS256' before anything else."),
        (25, "The signature covers the first two parts exactly as sent: hmac.new(key, (head64 + '.' + body64).encode(), hashlib.sha256)."),
        (40, "If the kid is not in cache['keys'], call fetch_jwks() once and look again. Use hmac.compare_digest for the comparison."),
        (60, "After the signature: iss equality; aud as a list or a single string; exp required with now > exp + LEEWAY; nbf > now + LEEWAY."),
    ],
    solution=_TOKEN_SOLUTION,
    explanation="A JWT is only trustworthy after every check, in an order where untrusted fields cannot steer the verification.",
    learn=["Algorithm allow-lists", "Audience and issuer checks", "Key rotation with a cached key set", "Group to role mapping"],
    limits=["HMAC (HS256) stands in for the RSA signatures most identity providers use: the standard library here has no RSA. "
            "The order of checks and the claim rules are the same."],
    shortcuts=[("trust the algorithm named by the token", _TOKEN_SOLUTION.replace('if header.get("alg") != "HS256":',
                                                                                   'if header.get("alg") == "nope":'))],
)

# ---------------------------------------------------------------------------------------------- 7. provisioning sync
_SYNC_WORLD = '''
"""Meridian's HR feed and the application's user store (read-only). The same interfaces are used by the grader."""


class RateLimited(Exception):
    def __init__(self, retry_after):
        super().__init__("429 Too Many Requests")
        self.retry_after = retry_after


class SyncError(Exception):
    pass


class HrDirectory:
    """list_page(cursor) -> (users, next_cursor). Pass None first; next_cursor is None on the last page."""

    def __init__(self, users, page_size=2, fail=()):
        self.users, self.size, self.fail, self.calls = users, page_size, list(fail), 0

    def list_page(self, cursor=None):
        self.calls += 1
        if self.fail:
            wait = self.fail.pop(0)
            if wait is not None:
                raise RateLimited(wait)
        start = cursor or 0
        end = start + self.size
        return [dict(u) for u in self.users[start:end]], (end if end < len(self.users) else None)


class AppUsers:
    def __init__(self, users):
        self.users = {u["id"]: dict(u) for u in users}
        self.writes = []

    def list_users(self):
        return {k: dict(v) for k, v in self.users.items()}

    def create(self, user):
        self.writes.append(("create", user["id"]))
        self.users[user["id"]] = dict(user)

    def update(self, user_id, fields):
        self.writes.append(("update", user_id))
        self.users[user_id].update(fields)

    def deactivate(self, user_id):
        self.writes.append(("deactivate", user_id))
        self.users[user_id]["active"] = False
'''

_SYNC_STARTER = '''
"""Nightly provisioning: make the application's users match HR.

sync(hr, app, sleep, max_deactivate_ratio=0.2, dry_run=False) -> {"create": [ids], "update": [ids], "deactivate": [ids]}
    Users are dicts {"id", "email", "department", "active"}.
    * Read every page. On RateLimited call sleep(e.retry_after) and ask for the same page again; after 5 attempts on one
      page raise SyncError.
    * create: active in HR and absent from the app.
    * update: present in both, active in HR, and email, department or active differ (this re-activates a returning user).
    * deactivate: active in the app but inactive in, or missing from, HR. Users are never deleted.
    * If the deactivations exceed max_deactivate_ratio of the app's active users, raise SyncError and write nothing:
      a truncated feed must not lock the bank out.
    * dry_run returns the same report and writes nothing. Lists are sorted.
"""


def sync(hr, app, sleep, max_deactivate_ratio=0.2, dry_run=False):
    users, _ = hr.list_page()
    for u in users:
        if u["active"]:
            app.create(u)
    return {"create": [u["id"] for u in users], "update": [], "deactivate": []}
'''

_SYNC_SOLUTION = '''
def _read_all(hr, sleep):
    users, cursor = [], None
    while True:
        for attempt in range(5):
            try:
                page, following = hr.list_page(cursor)
                break
            except RateLimited as e:
                if attempt == 4:
                    raise SyncError("still rate limited after 5 attempts")
                sleep(e.retry_after)
        users += page
        if following is None:
            return {u["id"]: u for u in users}
        cursor = following


def sync(hr, app, sleep, max_deactivate_ratio=0.2, dry_run=False):
    source = _read_all(hr, sleep)
    current = app.list_users()
    create = sorted(i for i, u in source.items() if u["active"] and i not in current)
    update = sorted(i for i, u in source.items() if u["active"] and i in current
                    and any(current[i][k] != u[k] for k in ("email", "department", "active")))
    deactivate = sorted(i for i, u in current.items() if u["active"] and not source.get(i, {}).get("active"))
    active = sum(1 for u in current.values() if u["active"])
    if len(deactivate) > max_deactivate_ratio * active:
        raise SyncError("refusing to deactivate %d of %d users" % (len(deactivate), active))
    report = {"create": create, "update": update, "deactivate": deactivate}
    if dry_run:
        return report
    for i in create:
        app.create(source[i])
    for i in update:
        app.update(i, {k: source[i][k] for k in ("email", "department", "active")})
    for i in deactivate:
        app.deactivate(i)
    return report
'''

add(
    slug="fde-provisioning-sync-bank", engagement=ENG, stage="Integration", language="python",
    title="The nightly user sync duplicates people and ignores leavers",
    difficulty="hard", minutes=45, xp=300,
    summary="Build a paginated, rate-limit aware, idempotent provisioning sync with a safety brake on mass deactivation.",
    ticket="Meridian's auditors found leavers who could still sign in, and a truncated HR export once disabled half a branch. "
           "Rewrite the sync so it is safe to run every night, twice if need be.",
    objectives=["Read every page of the HR feed and back off when rate limited",
                "Create, update and deactivate so that a second run changes nothing",
                "Refuse to write when the feed would deactivate an implausible share of users"],
    edit="solution.py",
    files={"world.py": _SYNC_WORLD, "solution.py": _SYNC_STARTER},
    prelude="""
        def u(i, active=True, dept="ops", email=None):
            return {"id": i, "email": email or i + "@meridian.example", "department": dept, "active": active}
        def world(fail=()):
            hr = HrDirectory([u("a"), u("b", dept="risk"), u("c", active=False), u("d"), u("e"), u("f"), u("g"), u("n")], 2, fail)
            app = AppUsers([u("a"), u("b"), u("c"), u("d"), u("e", active=False), u("f"), u("g")])
            return hr, app
        WANT = {"create": ["n"], "update": ["b", "e"], "deactivate": ["c"]}
    """,
    visible=[("the first run makes the expected changes", """
        hr, app = world()
        assert sync(hr, app, lambda s: None) == WANT
        assert app.users["c"]["active"] is False and app.users["e"]["active"] is True and app.users["b"]["department"] == "risk"
    """)],
    hidden=[
        ("a second run is a no-op", """
            hr, app = world()
            sync(hr, app, lambda s: None)
            app.writes.clear()
            assert sync(hr, app, lambda s: None) == {"create": [], "update": [], "deactivate": []} and app.writes == []
        """),
        ("rate limits are honoured", """
            hr, app = world(fail=[3, 7])
            slept = []
            assert sync(hr, app, slept.append) == WANT
            assert slept == [3, 7], slept
        """),
        ("a feed that never answers changes nothing", """
            hr, app = world(fail=[1] * 20)
            slept = []
            try:
                sync(hr, app, slept.append)
            except SyncError:
                pass
            else:
                raise AssertionError("expected SyncError")
            assert app.writes == [] and len(slept) <= 5 and hr.calls == 5, (slept, hr.calls)
        """),
        ("a truncated feed is refused before any write", """
            app = world()[1]
            try:
                sync(HrDirectory([u("a"), u("b")]), app, lambda s: None)
            except SyncError:
                pass
            else:
                raise AssertionError("expected SyncError")
            assert app.writes == []
        """),
        ("dry run writes nothing and missing users are leavers", """
            hr, app = world()
            assert sync(hr, app, lambda s: None, dry_run=True) == WANT and app.writes == []
            app = AppUsers([u(x) for x in "abcde"] + [u("z")])
            hr = HrDirectory([u(x) for x in "abcde"])
            assert sync(hr, app, lambda s: None)["deactivate"] == ["z"] and "z" in app.users
        """),
    ],
    hints=[
        (0, "In solution.py, sync() reads one page and creates everyone on it. Loop on the cursor returned by hr.list_page() first."),
        (10, "Wrap the page request in a retry loop: on RateLimited, sleep(e.retry_after) and request the same cursor."),
        (25, "Compute the three id lists from two dicts before writing anything: what HR says and what the app holds."),
        (40, "Count the app's currently active users. If len(deactivate) is larger than ratio times that, raise SyncError."),
        (60, "Order: read all pages, diff, safety check, return early on dry_run, then create, update and deactivate."),
    ],
    solution=_SYNC_SOLUTION,
    explanation="Integrations run unattended: they need to be repeatable, patient with the other system and unwilling to destroy on bad input.",
    learn=["Cursor pagination", "Retry-After", "Idempotent reconciliation", "Blast-radius limits"],
    limits=["The HR system and application are in-process objects with the same shape as a SCIM-style API; no network is used."],
)

# ---------------------------------------------------------------------------------------------- 8. audit trail (SQL)
_AUDIT_SCHEMA = """
CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE user_roles (user_id INTEGER NOT NULL, role TEXT NOT NULL);
CREATE TABLE logins (user_id INTEGER NOT NULL, at TEXT NOT NULL);
CREATE TABLE payments (id INTEGER PRIMARY KEY, created_by INTEGER NOT NULL, approved_by INTEGER, amount INTEGER NOT NULL);
CREATE TABLE audit_events (id INTEGER PRIMARY KEY, actor_id INTEGER NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL, at TEXT NOT NULL);
INSERT INTO users VALUES (1,'Ana'),(2,'Bo'),(3,'Cem'),(4,'Dee'),(5,'Eli'),(6,'Fay');
INSERT INTO user_roles VALUES (1,'initiator'),(2,'approver'),(3,'admin'),(4,'approver'),(5,'initiator'),(5,'approver'),(6,'admin');
INSERT INTO logins VALUES (1,'2026-11-28'),(2,'2026-11-30'),(2,'2026-01-05'),(3,'2026-06-10'),(3,'2026-07-01'),(5,'2026-11-15'),(6,'2026-09-02');
INSERT INTO payments VALUES (100,1,2,900),(101,5,5,12000),(102,1,3,400),(103,1,NULL,50),(104,5,4,700),(105,1,1,20);
INSERT INTO audit_events VALUES (1,1,'payment.create','100','2026-11-28'),(2,2,'payment.approve','100','2026-11-28');
"""

_AUDIT_STARTER = """
-- Meridian audit controls. Add:
--   1. audit_events must be append-only: UPDATE and DELETE fail, INSERT still works.
--   2. VIEW sod_violations(payment_id, user_id): approved payments where the approver is the creator,
--      or the approver does not hold the 'approver' role. user_id is the approver.
--   3. VIEW dormant_privileged(user_id): holders of 'admin' or 'approver' whose latest login is more than
--      90 days before 2026-12-01, or who never logged in. One row per user.
"""

_AUDIT_SOLUTION = """
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_events
BEGIN
  SELECT RAISE(ABORT, 'audit_events is append-only');
END;

CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_events
BEGIN
  SELECT RAISE(ABORT, 'audit_events is append-only');
END;

CREATE VIEW sod_violations AS
SELECT p.id AS payment_id, p.approved_by AS user_id
FROM payments p
WHERE p.approved_by IS NOT NULL
  AND (p.approved_by = p.created_by
       OR NOT EXISTS (SELECT 1 FROM user_roles r WHERE r.user_id = p.approved_by AND r.role = 'approver'));

CREATE VIEW dormant_privileged AS
SELECT DISTINCT r.user_id
FROM user_roles r
WHERE r.role IN ('admin', 'approver')
  AND COALESCE((SELECT MAX(l.at) FROM logins l WHERE l.user_id = r.user_id), '0000-00-00') < date('2026-12-01', '-90 days');
"""

add(
    slug="fde-audit-trail-bank", engagement=ENG, stage="Data and audit", language="sql",
    title="Prove to Meridian's auditors who did what",
    difficulty="medium", minutes=30, xp=220,
    summary="Make the audit trail append-only and give auditors views of separation-of-duties breaches and dormant privileged accounts.",
    ticket="The audit is in two weeks. Events can currently be edited, nobody can list self-approved payments, and dormant "
           "administrator accounts are found by hand. Deliver the controls as SQL the bank's DBA can review.",
    objectives=["Stop updates and deletes on the audit table without stopping inserts",
                "List approved payments that break separation of duties",
                "List privileged users who have been inactive for more than 90 days"],
    edit="solution.sql",
    files={"schema.sql": _AUDIT_SCHEMA, "solution.sql": _AUDIT_STARTER},
    prelude="""
        def refused(statement):
            try:
                db.execute(statement)
            except sqlite3.IntegrityError:
                return True
            return False
    """,
    visible=[("new events are still recorded", """
        db.execute("INSERT INTO audit_events VALUES (3, 1, 'login', '1', '2026-12-01')")
        assert scalar("SELECT COUNT(*) FROM audit_events") == 3
        rows("SELECT payment_id, user_id FROM sod_violations")
    """)],
    hidden=[
        ("history cannot be rewritten", """
            assert refused("UPDATE audit_events SET actor_id = 9 WHERE id = 1"), "an event was edited"
            assert refused("DELETE FROM audit_events WHERE id = 2"), "an event was deleted"
            assert rows("SELECT id, actor_id FROM audit_events ORDER BY id") == [(1, 1), (2, 2)]
        """),
        ("separation of duties breaches are exact", """
            got = sorted(rows("SELECT payment_id, user_id FROM sod_violations"))
            assert got == [(101, 5), (102, 3), (105, 1)], got
        """),
        ("dormant privileged accounts are exact", """
            got = sorted(r[0] for r in rows("SELECT user_id FROM dormant_privileged"))
            assert got == [3, 4], got
        """),
        ("the views follow the data", """
            db.execute("INSERT INTO logins VALUES (4, '2026-11-30')")
            db.execute("INSERT INTO payments VALUES (106, 2, 2, 5)")
            assert sorted(r[0] for r in rows("SELECT user_id FROM dormant_privileged")) == [3]
            assert (106, 2) in rows("SELECT payment_id, user_id FROM sod_violations")
        """),
    ],
    hints=[
        (0, "Write the statements in solution.sql. SQLite enforces append-only behaviour with BEFORE UPDATE and BEFORE DELETE triggers."),
        (10, "Inside a trigger, SELECT RAISE(ABORT, 'message') cancels the statement."),
        (25, "For sod_violations, start from payments with approved_by not null and use NOT EXISTS against user_roles."),
        (40, "For dormant_privileged, compare MAX(at) per user with date('2026-12-01', '-90 days'); a user with no login has no maximum, so COALESCE it."),
        (60, "Two triggers on audit_events, then two CREATE VIEW statements; use SELECT DISTINCT so a user with two roles appears once."),
    ],
    solution=_AUDIT_SOLUTION,
    explanation="Controls enforced by the database hold even when an application path forgets them, and views give auditors a repeatable answer.",
    learn=["Append-only tables", "Separation of duties queries", "NULL handling in access reviews"],
    limits=["SQLite stands in for the bank's database; a database owner could still drop the triggers, which production controls with separate roles."],
)
