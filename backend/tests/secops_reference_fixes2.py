"""Reference solutions (test fixtures, not shipped) for the security labs added in the second batch (sec-csrf ... sec-cors, and later).

CODE_REFERENCE2[slug] -> {"app.py": fixed source}; CODE_SHORTCUTS2[slug] -> {name: plausible-but-wrong source} that must NOT pass.
"""

CSRF = r'''
import hmac
import secrets

SESSIONS = {}
USERS = {"alice": {"email": "alice@acme.test", "balance": 500}, "bob": {"email": "bob@acme.test", "balance": 90}}
ORIGIN = "https://bank.acme.test"


def login(user):
    sid = secrets.token_hex(16)
    SESSIONS[sid] = {"user": user, "csrf": secrets.token_urlsafe(32)}
    return sid


def set_cookie_header(sid):
    return "sid=" + sid + "; Path=/; HttpOnly; Secure; SameSite=Lax"


def render_form(request):
    sess = SESSIONS[request["cookies"]["sid"]]
    return ('<form method="post" action="/email"><input type="hidden" name="csrf_token" value="' + sess["csrf"] + '">'
            '<input name="email"><button>Save</button></form>')


def _origin_ok(request):
    h = request.get("headers", {})
    o, r = h.get("Origin"), h.get("Referer")
    if o is not None:
        return o == ORIGIN
    if r is not None:
        return r == ORIGIN or r.startswith(ORIGIN + "/")
    return True


def handle(request):
    sess = SESSIONS.get(request.get("cookies", {}).get("sid"))
    if sess is None:
        return 401, "login required"
    path = request["path"]
    if path == "/settings":
        return 200, render_form(request)
    if path in ("/email", "/transfer"):
        if request["method"] != "POST":
            return 405, "POST required"
        form = request.get("form", {})
        supplied = form.get("csrf_token") or request.get("headers", {}).get("X-CSRF-Token") or ""
        if not hmac.compare_digest(str(supplied), sess["csrf"]):
            return 403, "bad CSRF token"
        if not _origin_ok(request):
            return 403, "cross-site request"
        if path == "/email":
            USERS[sess["user"]]["email"] = form.get("email", "")
            return 200, "email updated"
        amount = int(form.get("amount", 0))
        USERS[sess["user"]]["balance"] -= amount
        USERS[form["to"]]["balance"] += amount
        return 200, "transferred"
    return 404, "not found"
'''

REDIR = r'''
from urllib.parse import urlsplit

HOST = "shop.acme.test"
PARTNERS = {"partner.example.test", "docs.example.test"}


def safe_next(next_url):
    v = (next_url or "").strip()
    if not v:
        return "/"
    flat = "".join(ch for ch in v if ord(ch) > 32).replace("\\", "/")
    if any(ch in v for ch in "\r\n") or "%0d" in v.lower() or "%0a" in v.lower():
        return "/"
    if flat != v.replace("\\", "/"):
        return "/"
    p = urlsplit(flat)
    if p.scheme:
        if p.scheme in ("http", "https") and p.hostname == HOST and p.username is None and p.netloc.lower() == HOST:
            return (p.path or "/") + (("?" + p.query) if p.query else "") + (("#" + p.fragment) if p.fragment else "")
        return "/"
    if flat.startswith("/") and not flat.startswith("//") and "\\" not in v:
        return v
    return "/"


def login_redirect(next_url):
    return {"Status": "302", "Location": safe_next(next_url)}


def outbound_allowed(url):
    try:
        p = urlsplit(str(url))
    except ValueError:
        return False
    return p.scheme == "https" and p.username is None and (p.hostname or "").lower() in PARTNERS
'''

CMD = r'''
import os
import re
import subprocess

_HOST = re.compile(r"^(?!-)[A-Za-z0-9:.\-]+$")
_FORMATS = {"png", "jpg", "webp", "tiff"}
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def ping_host(host):
    if not _HOST.fullmatch(host or ""):
        raise ValueError("invalid host")
    return subprocess.run(["ping", "-c", "3", "--", host], capture_output=True, text=True).stdout


def convert_image(filename, fmt):
    if fmt not in _FORMATS:
        raise ValueError("unsupported format")
    base = os.path.basename(filename)
    if not base or base.startswith("-") or base != filename or "\n" in base or "/" in base:
        raise ValueError("invalid file name")
    stem = base.rsplit(".", 1)[0]
    src, dst = os.path.join("uploads", base), os.path.join("out", stem + "." + fmt)
    subprocess.run(["convert", "--", src, dst], check=False)
    return "out/" + stem + "." + fmt


def archive_logs(name):
    if not _NAME.fullmatch(name or ""):
        raise ValueError("invalid archive name")
    subprocess.run(["tar", "czf", "/backup/" + name + ".tgz", "--", "/var/log/app/" + name + "*.log"], check=False)
    return "/backup/" + name + ".tgz"
'''

XXE = r'''
import xmlkit


def _parse(text):
    return xmlkit.parse(text, forbid_dtd=True)


def parse_invoice(xml_text):
    root = _parse(xml_text)
    return {"id": root.get("id"), "customer": (root.findtext("customer") or ""),
            "lines": [(l.get("sku"), int(l.get("qty", "1"))) for l in root.iter("line")], "total": (root.findtext("total") or "")}


def parse_settings(xml_text):
    root = _parse(xml_text)
    return {s.get("name"): (s.text or "") for s in root.iter("s")}


def parse_feed(xml_text):
    root = _parse(xml_text)
    return [(i.findtext("title") or "") for i in root.iter("item")]
'''

UPLOAD = r'''
import os
import uuid

MAX_BYTES = 2 * 1024 * 1024
UPLOAD_DIR = "/srv/uploads"
_SIGS = [(b"\x89PNG\r\n\x1a\n", "image/png", ".png"), (b"\xff\xd8\xff", "image/jpeg", ".jpg"), (b"GIF89a", "image/gif", ".gif"),
         (b"GIF87a", "image/gif", ".gif"), (b"%PDF-", "application/pdf", ".pdf")]


def handle_upload(filename, content, declared_type):
    if not content or len(content) > MAX_BYTES:
        return {"ok": False, "error": "empty or too large"}
    for sig, mime, ext in _SIGS:
        if content.startswith(sig):
            break
    else:
        return {"ok": False, "error": "unsupported content"}
    low = content.lower()
    if b"<?" in content or b"<script" in low or b"<html" in low or b"<svg" in low or b"#!/" in content:
        return {"ok": False, "error": "active content"}
    return {"ok": True, "stored_path": os.path.join(UPLOAD_DIR, uuid.uuid4().hex + ext), "type": mime}
'''

SESS = r'''
import secrets
import time

STORE = {}
IDLE, ABSOLUTE = 30 * 60, 8 * 3600


def new_session_id():
    return secrets.token_urlsafe(32)


def start_anonymous(now=None):
    sid = new_session_id()
    t = now or time.time()
    STORE[sid] = {"user": None, "created": t, "last": t, "cart": []}
    return sid


def login(sid, user, password, now=None):
    if password != "correct-horse":
        return None
    t = now or time.time()
    old = STORE.pop(sid, None) or {"cart": []}
    new = new_session_id()
    STORE[new] = {"user": user, "created": t, "last": t, "cart": old.get("cart", [])}
    return new


def current_user(sid, now=None):
    sess = STORE.get(sid)
    if sess is None:
        return None
    t = now or time.time()
    if t - sess["last"] > IDLE or t - sess["created"] > ABSOLUTE:
        STORE.pop(sid, None)
        return None
    sess["last"] = t
    return sess["user"]


def logout(sid):
    STORE.pop(sid, None)


def cookie_header(sid):
    return "__Host-sid=" + sid + "; Path=/; HttpOnly; Secure; SameSite=Lax"
'''

CORS = r'''
TRUSTED = ["https://app.acme.test", "https://admin.acme.test"]
METHODS = "GET, POST, PUT, PATCH, DELETE"
ALLOWED_HEADERS = {"content-type", "authorization", "x-csrf-token"}


def cors(method, path, headers):
    origin = headers.get("Origin")
    out = {"Vary": "Origin"}
    if path.startswith("/public/"):
        if origin:
            out["Access-Control-Allow-Origin"] = "*"
        return 200, out
    if origin not in TRUSTED:
        return (403 if method == "OPTIONS" and origin else 200), out
    out["Access-Control-Allow-Origin"] = origin
    out["Access-Control-Allow-Credentials"] = "true"
    if method == "OPTIONS":
        asked = headers.get("Access-Control-Request-Method", "").upper()
        if asked and asked not in METHODS.replace(" ", "").split(","):
            return 403, out
        want = [h.strip().lower() for h in headers.get("Access-Control-Request-Headers", "").split(",") if h.strip()]
        out["Access-Control-Allow-Methods"] = METHODS
        out["Access-Control-Allow-Headers"] = ", ".join(h for h in want if h in ALLOWED_HEADERS) or "content-type"
        return 204, out
    return 200, out
'''

CODE_REFERENCE2 = {
    "sec-csrf-token-protect": {"app.py": CSRF},
    "sec-open-redirect-next": {"app.py": REDIR},
    "sec-command-injection-subprocess": {"app.py": CMD},
    "sec-xxe-xml-parsing": {"app.py": XXE},
    "sec-file-upload-validate": {"app.py": UPLOAD},
    "sec-session-fixation-cookies": {"app.py": SESS},
    "sec-cors-origin-reflect": {"app.py": CORS},
}

CODE_SHORTCUTS2 = {
    "sec-csrf-token-protect": {
        "reject-everything": 'SESSIONS = {}\nUSERS = {"alice": {"email": "a", "balance": 500}, "bob": {"email": "b", "balance": 90}}\nORIGIN = "https://bank.acme.test"\n'
                             'import secrets\ndef login(user):\n    s = secrets.token_hex(16); SESSIONS[s] = {"user": user}; return s\n'
                             'def set_cookie_header(sid):\n    return "sid=" + sid + "; Path=/; HttpOnly; Secure; SameSite=Lax"\n'
                             'def render_form(request):\n    return "<form></form>"\ndef handle(request):\n    return 403, "no"\n',
    },
    "sec-open-redirect-next": {
        "startswith-slash": 'HOST = "shop.acme.test"\nPARTNERS = {"partner.example.test"}\n'
                            'def safe_next(next_url):\n    return next_url if (next_url or "").startswith("/") else "/"\n'
                            'def login_redirect(next_url):\n    return {"Status": "302", "Location": safe_next(next_url)}\n'
                            'def outbound_allowed(url):\n    return url.startswith("https://") and url.split("/")[2] in PARTNERS\n',
        "always-root": 'HOST = "x"\nPARTNERS = set()\ndef safe_next(n):\n    return "/"\ndef login_redirect(n):\n    return {"Status": "302", "Location": "/"}\ndef outbound_allowed(u):\n    return False\n',
    },
    "sec-command-injection-subprocess": {
        "blocklist-semicolon": 'import subprocess, os\ndef ping_host(host):\n    if ";" in host or "&" in host:\n        raise ValueError\n    return subprocess.run("ping -c 3 " + host, shell=True).stdout\n'
                               'def convert_image(f, fmt):\n    os.system("convert " + f)\n    return "out." + fmt\ndef archive_logs(n):\n    os.system("tar " + n)\n    return "/backup/%s.tgz" % n\n',
        "list-args-no-validation": 'import subprocess\ndef ping_host(host):\n    return subprocess.run(["ping", "-c", "3", host]).stdout\n'
                                   'def convert_image(f, fmt):\n    subprocess.run(["convert", "uploads/" + f, "out/x." + fmt])\n    return "out/x." + fmt\n'
                                   'def archive_logs(n):\n    subprocess.run(["tar", "czf", "/backup/" + n + ".tgz", "/var/log/app/" + n + "*.log"])\n    return "/backup/" + n + ".tgz"\n',
    },
    "sec-xxe-xml-parsing": {
        "only-invoice-fixed": 'import xmlkit\ndef parse_invoice(x):\n    r = xmlkit.parse(x, forbid_dtd=True)\n    return {"id": r.get("id"), "customer": r.findtext("customer") or "", "lines": [(l.get("sku"), int(l.get("qty", "1"))) for l in r.iter("line")], "total": r.findtext("total") or ""}\n'
                               'def parse_settings(x):\n    r = xmlkit.parse(x)\n    return {s.get("name"): s.text or "" for s in r.iter("s")}\n'
                               'def parse_feed(x):\n    r = xmlkit.parse(x)\n    return [i.findtext("title") or "" for i in r.iter("item")]\n',
        "disable-entities-only": 'import xmlkit\ndef parse_invoice(x):\n    r = xmlkit.parse(x, resolve_entities=False)\n    return {"id": r.get("id"), "customer": r.findtext("customer") or "", "lines": [(l.get("sku"), int(l.get("qty", "1"))) for l in r.iter("line")], "total": r.findtext("total") or ""}\n'
                                 'def parse_settings(x):\n    r = xmlkit.parse(x, resolve_entities=False)\n    return {s.get("name"): s.text or "" for s in r.iter("s")}\n'
                                 'def parse_feed(x):\n    r = xmlkit.parse(x, resolve_entities=False)\n    return [i.findtext("title") or "" for i in r.iter("item")]\n',
    },
    "sec-file-upload-validate": {
        "extension-allowlist": 'import os\nMAX_BYTES = 2*1024*1024\nUPLOAD_DIR = "/srv/uploads"\ndef handle_upload(filename, content, declared_type):\n    if not filename.lower().endswith((".png", ".jpg", ".pdf")):\n        return {"ok": False, "error": "x"}\n    return {"ok": True, "stored_path": os.path.join(UPLOAD_DIR, filename), "type": declared_type}\n',
        "reject-all": 'MAX_BYTES = 1\nUPLOAD_DIR = "/srv/uploads"\ndef handle_upload(f, c, t):\n    return {"ok": False, "error": "no"}\n',
    },
    "sec-session-fixation-cookies": {
        "flags-only": 'import time\nSTORE = {}\n_c = [1000]\ndef new_session_id():\n    _c[0] += 1\n    return "S" + str(_c[0])\n'
                      'def start_anonymous(now=None):\n    s = new_session_id(); STORE[s] = {"user": None, "created": now or 0, "last": now or 0, "cart": []}; return s\n'
                      'def login(sid, user, password, now=None):\n    if password != "correct-horse":\n        return None\n    STORE.setdefault(sid, {"cart": []})["user"] = user\n    return sid\n'
                      'def current_user(sid, now=None):\n    s = STORE.get(sid)\n    return s["user"] if s else None\n'
                      'def logout(sid):\n    pass\n'
                      'def cookie_header(sid):\n    return "sid=" + sid + "; Path=/; HttpOnly; Secure; SameSite=Lax"\n',
    },
    "sec-cors-origin-reflect": {
        "endswith-check": 'TRUSTED = ["https://app.acme.test", "https://admin.acme.test"]\ndef cors(method, path, headers):\n    o = headers.get("Origin")\n    out = {"Vary": "Origin"}\n    if o and o.endswith("acme.test"):\n        out["Access-Control-Allow-Origin"] = o\n        out["Access-Control-Allow-Credentials"] = "true"\n    return 200, out\n',
        "star-everywhere": 'TRUSTED = ["https://app.acme.test", "https://admin.acme.test"]\ndef cors(method, path, headers):\n    return 200, {"Access-Control-Allow-Origin": "*", "Vary": "Origin"}\n',
    },
}


# ── batch 2: sec-login-throttle ... sec-nosql ───────────────────────────────────────────────────────────────────────────

THROTTLE = r'''
TRUSTED_PROXIES = {"10.0.0.1"}
USERS = {"alice": "correct-horse", "bob": "battery-staple"}
WINDOW = 900


def client_ip(peer, headers):
    xff = headers.get("X-Forwarded-For")
    if peer in TRUSTED_PROXIES and xff:
        return xff.split(",")[-1].strip()
    return peer


class LoginGuard:
    def __init__(self):
        self.reset()

    def reset(self):
        self.pair, self.user, self.ip = {}, {}, {}

    @staticmethod
    def _recent(lst, now):
        return [t for t in lst if now - t < WINDOW]

    def allow(self, username, ip, now):
        for store, key, limit in ((self.pair, (username, ip), 5), (self.user, username, 20), (self.ip, ip, 15)):
            store[key] = self._recent(store.get(key, []), now)
            if len(store[key]) >= limit:
                return False
        return True

    def failure(self, username, ip, now):
        self.pair.setdefault((username, ip), []).append(now)
        self.user.setdefault(username, []).append(now)
        self.ip.setdefault(ip, []).append(now)

    def success(self, username, ip, now):
        self.pair.pop((username, ip), None)


GUARD = LoginGuard()


def login(username, password, peer, headers, now):
    ip = client_ip(peer, headers)
    if not GUARD.allow(username, ip, now):
        return 429, "too many attempts"
    if USERS.get(username) != password:
        GUARD.failure(username, ip, now)
        return 401, "invalid username or password"
    GUARD.success(username, ip, now)
    return 200, "welcome " + username
'''

TOKENS = r'''
import hashlib
import hmac
import secrets

STORE = {}
PASSWORDS = {"alice": "old-pw-1", "bob": "old-pw-2"}
VALID, SKEW = 3600, 300


def issue_reset_token(user, now):
    for t in [t for t, r in STORE.items() if r["user"] == user]:
        del STORE[t]
    token = secrets.token_urlsafe(32)
    STORE[token] = {"user": user, "issued": now}
    return token


def redeem_reset_token(token, user, new_password, now):
    rec = STORE.get(token) if isinstance(token, str) else None
    if rec is None or rec["user"] != user or now - rec["issued"] > VALID:
        return False
    del STORE[token]
    PASSWORDS[user] = new_password
    return True


def verify_webhook(body, signature, secret, timestamp, now):
    if abs(now - timestamp) > SKEW:
        return False
    expected = hmac.new(secret, ("%d." % timestamp).encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature))
'''

LOGGING = r'''
import re

LOG = []
_CTRL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f\u0085\u2028\u2029]")
_SECRET_KEYS = {"password", "passwd", "secret", "token", "authorization", "cookie", "set-cookie", "api_key", "x-api-key",
                "access_token", "refresh_token", "client_secret"}
_KV = re.compile(r"(?i)\b(password|passwd|secret|token|api_key|access_token|refresh_token|client_secret)=\S+")
_BEARER = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+")
_PAN = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn(digits):
    d = [int(c) for c in digits][::-1]
    return (sum(d[0::2]) + sum(sum(divmod(x * 2, 10)) for x in d[1::2])) % 10 == 0


def _mask(m):
    digits = re.sub(r"\D", "", m.group(0))
    return ("*" * (len(digits) - 4) + digits[-4:]) if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)


def _clean(text):
    text = str(text)
    text = _KV.sub(lambda m: m.group(1) + "=[REDACTED]", text)
    text = _BEARER.sub(lambda m: m.group(1) + " [REDACTED]", text)
    text = _PAN.sub(_mask, text)
    return _CTRL.sub(lambda m: "\\x%02x" % ord(m.group(0)) if ord(m.group(0)) < 256 else "\\u%04x" % ord(m.group(0)), text)


def _redact(value, key=None):
    if key is not None and str(key).lower() in _SECRET_KEYS:
        return "[REDACTED]"
    if isinstance(value, dict):
        return "{" + ", ".join("%s: %s" % (_clean(k), _redact(v, k)) for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_redact(v) for v in value) + "]"
    return _clean(value)


def log_event(level, message, **fields):
    line = "%s %s %s" % (_clean(level), _clean(message), " ".join("%s=%s" % (_clean(k), _redact(v, k)) for k, v in fields.items()))
    LOG.append(line)


def log_login(username, ip, user_agent):
    log_event("INFO", "login attempt", user=username, ip=ip, ua=user_agent)


def log_request(method, path, headers, body):
    log_event("INFO", "request %s %s" % (method, path), headers=headers, body=body)


def log_error(exc, context):
    log_event("ERROR", "failed: %s" % exc, **context)
'''

ARCHIVE = r'''
import io
import os
import tarfile
import zipfile

MAX_BYTES, MAX_ENTRIES = 10 * 1024 * 1024, 200


def _inside(dest, rel):
    rel = rel.replace("\\", "/")
    if rel.startswith("/") or ":" in rel.split("/")[0]:
        raise ValueError("absolute path in archive: " + rel)
    target = os.path.realpath(os.path.join(dest, rel))
    root = os.path.realpath(dest)
    if target != root and not target.startswith(root + os.sep):
        raise ValueError("path escapes the destination: " + rel)
    return target


def extract_zip(data, dest):
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_BYTES:
            raise ValueError("archive too large")
        targets = [(i, _inside(dest, i.filename)) for i in infos]
        for info, target in targets:
            if info.filename.endswith("/"):
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as fh:
                fh.write(zf.read(info))
            out.append(info.filename)
    return sorted(out)


def extract_tar(data, dest):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        members = tf.getmembers()
        if len(members) > MAX_ENTRIES or sum(m.size for m in members if m.isfile()) > MAX_BYTES:
            raise ValueError("archive too large")
        for m in members:
            _inside(dest, m.name)
            if m.issym() or m.islnk() or not (m.isfile() or m.isdir()):
                raise ValueError("links and special files are not accepted")
        tf.extractall(dest, filter="data")
        return sorted(m.name for m in members if m.isfile())
'''

REDOS = r'''
import re

EMAIL = re.compile(r"^[a-zA-Z0-9]+@(?:[a-zA-Z0-9]+\.)+[a-zA-Z]{2,}$")
TITLE = re.compile(r"^\w+(?: \w+)*$")
PAIRS = re.compile(r"^\w+=\w+(?:;\w+=\w+)*;?$")


def is_email(value):
    return bool(EMAIL.match(value))


def is_title(value):
    return bool(TITLE.match(value))


def parse_pairs(value):
    if not PAIRS.match(value):
        return None
    return dict(p.split("=") for p in value.split(";") if p)
'''

SSTI = r'''
import string

SECRET_KEY = "sk_live_''' r'''51HlabOnlyNotReal"


class User:
    def __init__(self, name, email):
        self.name = name
        self.email = email
        self._reset_token = "reset-7f3a9c"


def render_email(template, user, order):
    allowed = {"user.name": user.name, "user.email": user.email, "order[id]": order["id"], "order[total]": order["total"]}
    out = []
    try:
        for literal, field, spec, conv in string.Formatter().parse(template):
            out.append(literal)
            if field is None:
                continue
            if field in allowed and conv is None and "{" not in (spec or ""):
                try:
                    out.append(format(allowed[field], spec or ""))
                except (ValueError, TypeError):
                    out.append("{" + field + "}")
            else:
                out.append("{" + field + (("!" + conv) if conv else "") + ((":" + spec) if spec else "") + "}")
    except ValueError:
        return template
    return "".join(out)
'''

NOSQL = r'''
import re

import mongolite

USERS = [{"username": "alice", "password": "pw-alice-9", "role": "user"},
         {"username": "admin", "password": "Adm1n-s3cret!", "role": "admin"},
         {"username": "bob", "password": "$ne", "role": "user"}]
ORDERS = [{"id": 1, "customer": "alice", "status": "open"}, {"id": 2, "customer": "alice", "status": "closed"},
          {"id": 3, "customer": "bob", "status": "open"}, {"id": 4, "customer": "carol", "status": "open"}]


def _s(v):
    return v if type(v) is str else None


def login(body):
    u, p = _s(body.get("username")), _s(body.get("password"))
    if u is None or p is None:
        return None
    user = mongolite.find_one(USERS, {"username": u, "password": p})
    return {"user": user["username"], "role": user["role"]} if user else None


def my_orders(params):
    c, s = _s(params.get("customer")), _s(params.get("status", "open"))
    if c is None or s is None:
        return []
    return sorted(o["id"] for o in mongolite.find(ORDERS, {"customer": c, "status": s}))


def search_users(term):
    if type(term) is not str:
        return []
    return sorted(u["username"] for u in mongolite.find(USERS, {"username": {"$regex": re.escape(term)}}))
'''

CODE_REFERENCE2.update({
    "sec-login-throttle-lockout": {"app.py": THROTTLE},
    "sec-reset-token-randomness": {"app.py": TOKENS},
    "sec-log-injection-redaction": {"app.py": LOGGING},
    "sec-archive-extract-zipslip": {"app.py": ARCHIVE},
    "sec-redos-regex-backtracking": {"app.py": REDOS},
    "sec-format-string-template-injection": {"app.py": SSTI},
    "sec-nosql-operator-injection": {"app.py": NOSQL},
})
CODE_SHORTCUTS2.update({
    "sec-login-throttle-lockout": {
        "global-lock-after-5": 'TRUSTED_PROXIES = {"10.0.0.1"}\nUSERS = {"alice": "correct-horse", "bob": "battery-staple"}\n'
                               'def client_ip(peer, headers):\n    return headers.get("X-Forwarded-For", peer).split(",")[0].strip()\n'
                               'class LoginGuard:\n    def __init__(self):\n        self.n = {}\n    def reset(self):\n        self.n = {}\n'
                               '    def allow(self, username, ip, now):\n        return self.n.get(username, 0) < 5\n'
                               '    def failure(self, username, ip, now):\n        self.n[username] = self.n.get(username, 0) + 1\n'
                               '    def success(self, username, ip, now):\n        pass\nGUARD = LoginGuard()\n'
                               'def login(username, password, peer, headers, now):\n    ip = client_ip(peer, headers)\n    if not GUARD.allow(username, ip, now):\n        return 429, "too many attempts"\n'
                               '    if USERS.get(username) != password:\n        GUARD.failure(username, ip, now)\n        return 401, "invalid"\n    return 200, "ok"\n',
    },
    "sec-reset-token-randomness": {
        "md5-but-random-salt-and-expiry": 'import hashlib, hmac, random\nSTORE = {}\nPASSWORDS = {"alice": "old-pw-1", "bob": "old-pw-2"}\n'
                                          'def issue_reset_token(user, now):\n    t = hashlib.md5((user + str(now) + str(random.random())).encode()).hexdigest()\n    STORE[t] = {"user": user, "issued": now}\n    return t\n'
                                          'def redeem_reset_token(token, user, pw, now):\n    r = STORE.get(token)\n    if not r or r["user"] != user or now - r["issued"] > 3600:\n        return False\n    del STORE[token]\n    PASSWORDS[user] = pw\n    return True\n'
                                          'def verify_webhook(body, sig, secret, ts, now):\n    return hmac.new(secret, ("%d." % ts).encode() + body, hashlib.sha256).hexdigest() == sig\n',
    },
    "sec-log-injection-redaction": {
        "strip-newlines-only": 'LOG = []\ndef log_event(level, message, **fields):\n    line = "%s %s %s" % (level, message, " ".join("%s=%s" % (k, v) for k, v in fields.items()))\n    LOG.append(line.replace("\\n", " ").replace("\\r", " "))\n'
                               'def log_login(username, ip, user_agent):\n    log_event("INFO", "login attempt", user=username, ip=ip, ua=user_agent)\n'
                               'def log_request(method, path, headers, body):\n    log_event("INFO", "request %s %s" % (method, path), headers=headers, body=body)\n'
                               'def log_error(exc, context):\n    log_event("ERROR", "failed: %s" % exc, **context)\n',
    },
    "sec-archive-extract-zipslip": {
        "startswith-check-only": 'import io, os, tarfile, zipfile\ndef extract_zip(data, dest):\n    out = []\n    with zipfile.ZipFile(io.BytesIO(data)) as zf:\n        for i in zf.infolist():\n            t = os.path.join(dest, i.filename)\n            if not t.startswith(dest):\n                continue\n            if i.filename.endswith("/"):\n                os.makedirs(t, exist_ok=True)\n                continue\n            os.makedirs(os.path.dirname(t), exist_ok=True)\n            open(t, "wb").write(zf.read(i))\n            out.append(i.filename)\n    return sorted(out)\n'
                                'def extract_tar(data, dest):\n    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:\n        tf.extractall(dest)\n        return sorted(m.name for m in tf.getmembers() if m.isfile())\n',
    },
    "sec-redos-regex-backtracking": {
        "length-limit-only": 'import re\nEMAIL = re.compile(r"^([a-zA-Z0-9]+)*@([a-zA-Z0-9]+\\.)+[a-zA-Z]{2,}$")\nTITLE = re.compile(r"^(\\w+\\s?)+$")\nPAIRS = re.compile(r"^(\\w+=\\w+;?)+$")\n'
                             'def is_email(v):\n    return len(v) < 30 and bool(EMAIL.match(v))\ndef is_title(v):\n    return len(v) < 30 and bool(TITLE.match(v))\ndef parse_pairs(v):\n    if len(v) > 30 or not PAIRS.match(v):\n        return None\n    return dict(p.split("=") for p in v.split(";") if p)\n',
    },
    "sec-format-string-template-injection": {
        "blocklist-dunder": 'SECRET_KEY = "sk_live_' '51HlabOnlyNotReal"\nclass User:\n    def __init__(self, name, email):\n        self.name = name\n        self.email = email\n        self._reset_token = "reset-7f3a9c"\n'
                            'def render_email(template, user, order):\n    if "__" in template:\n        return template\n    return template.format(user=user, order=order)\n',
    },
    "sec-nosql-operator-injection": {
        "strip-dollar-keys": 'import mongolite\nUSERS = [{"username": "alice", "password": "pw-alice-9", "role": "user"}, {"username": "admin", "password": "Adm1n-s3cret!", "role": "admin"}, {"username": "bob", "password": "$ne", "role": "user"}]\nORDERS = []\n'
                             'def login(body):\n    if any(str(v).startswith("$") for v in body.values()) or any(isinstance(v, dict) for v in body.values()):\n        return None\n    u = mongolite.find_one(USERS, {"username": body.get("username"), "password": body.get("password")})\n    return {"user": u["username"], "role": u["role"]} if u else None\n'
                             'def my_orders(params):\n    return []\ndef search_users(term):\n    return []\n',
    },
})


# ── DevSecOps batch: references for secops_labs_pipe3 ───────────────────────────────────────────────────────────────────

_WF_HEAD = "name: ci\non: [push, pull_request]\npermissions:\n  contents: read\njobs:\n"
_CHK = "      - uses: actions/checkout@v4\n"
_PUSH = "      - run: docker build -t registry.acme.test/shop/%s:${{ github.sha }} .\n      - run: docker push registry.acme.test/shop/%s:${{ github.sha }}\n"

H_DOCKERFILE = '''\
FROM registry.acme.test/base/python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl=7.88.1-10+deb12u5 git=1:2.39.2-1.1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY . /app
USER 10001
CMD ["gunicorn", "-b", "0.0.0.0:8000", "app:app"]
'''
H_WF_FIXED = _WF_HEAD + "  lint:\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + "      - name: Hadolint\n        run: hadolint --failure-threshold warning Dockerfile\n" \
    "  build:\n    needs: lint\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + _PUSH % ("web", "web")

TF_FIXED = '''\
resource "aws_s3_bucket" "assets" {
  bucket = "acme-shop-assets"
  acl    = "private"

  server_side_encryption_configuration {
    rule {
      apply_server_side_encryption_by_default {
        sse_algorithm = "AES256"
      }
    }
  }

  logging {
    target_bucket = "acme-shop-logs"
  }
}

resource "aws_s3_bucket" "site" {
  bucket = "acme-shop-marketing-site"
  acl    = "public-read"
  #checkov:skip=CKV_AWS_20:public static website, SEC-1423

  server_side_encryption_configuration {
    rule {
      apply_server_side_encryption_by_default {
        sse_algorithm = "AES256"
      }
    }
  }

  logging {
    target_bucket = "acme-shop-logs"
  }
}

resource "aws_security_group" "bastion" {
  name = "bastion"

  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"]
  }
}

resource "aws_db_instance" "orders" {
  identifier          = "orders"
  engine              = "postgres"
  storage_encrypted   = true
  publicly_accessible = false
}

resource "aws_ebs_volume" "data" {
  availability_zone = "eu-west-1a"
  size              = 100
  encrypted         = true
}

resource "aws_instance" "app" {
  ami           = "ami-0abcdef1234567890"
  instance_type = "t3.medium"

  metadata_options {
    http_tokens = "required"
  }
}
'''
TF_WF_FIXED = "name: infra\non: [push, pull_request]\npermissions:\n  contents: read\njobs:\n  iac-scan:\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + \
    "      - name: Checkov\n        run: checkov -d infra --framework terraform\n  apply:\n    needs: iac-scan\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + "      - run: make apply\n"

K_API_FIXED = '''\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: api
  namespace: shop
spec:
  replicas: 3
  selector:
    matchLabels: {app: api}
  template:
    metadata:
      labels: {app: api}
    spec:
      serviceAccountName: api
      containers:
        - name: api
          image: registry.acme.test/shop/api:1.4.2
          ports:
            - containerPort: 8080
          resources:
            requests: {cpu: 100m, memory: 128Mi}
            limits: {cpu: 500m, memory: 256Mi}
          securityContext:
            runAsNonRoot: true
            runAsUser: 10001
            readOnlyRootFilesystem: true
            allowPrivilegeEscalation: false
            capabilities: {drop: [ALL]}
          env:
            - name: DB_PASSWORD
              valueFrom:
                secretKeyRef: {name: api-db, key: password}
          volumeMounts:
            - {name: cache, mountPath: /tmp}
      volumes:
        - name: cache
          emptyDir: {}
'''
K_SA_API = "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: api\n  namespace: shop\n"
K_NODE_FIXED = '''\
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: node-exporter
  namespace: monitoring
  annotations:
    ignore-check.kube-linter.io/host-network: "node-exporter reads host metrics, SEC-77"
    ignore-check.kube-linter.io/host-pid: "node-exporter reads host process stats, SEC-77"
spec:
  selector:
    matchLabels: {app: node-exporter}
  template:
    metadata:
      labels: {app: node-exporter}
    spec:
      hostNetwork: true
      hostPID: true
      serviceAccountName: node-exporter
      containers:
        - name: exporter
          image: registry.acme.test/monitoring/node-exporter:1.8.1
          resources:
            requests: {cpu: 50m, memory: 64Mi}
          securityContext:
            runAsNonRoot: true
            runAsUser: 65534
            readOnlyRootFilesystem: true
            allowPrivilegeEscalation: false
            capabilities: {drop: [ALL]}
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: node-exporter
  namespace: monitoring
'''
K_WF_FIXED = "name: manifests\non: [push, pull_request]\npermissions:\n  contents: read\njobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + \
    "      - name: kube-linter\n        run: kube-linter lint k8s/\n  deploy:\n    needs: lint\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + "      - run: make deploy\n"

P_NS_FIXED = "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: payments\n  labels:\n    pod-security.kubernetes.io/enforce: restricted\n    pod-security.kubernetes.io/warn: restricted\n"
P_DEPLOY_FIXED = '''\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: payments-api
  namespace: payments
spec:
  replicas: 2
  selector:
    matchLabels: {app: payments-api}
  template:
    metadata:
      labels: {app: payments-api}
    spec:
      securityContext:
        runAsNonRoot: true
        seccompProfile: {type: RuntimeDefault}
      containers:
        - name: api
          image: registry.acme.test/payments/api:2.3.1
          ports:
            - containerPort: 443
          securityContext:
            runAsUser: 10001
            allowPrivilegeEscalation: false
            capabilities:
              drop: [ALL]
              add: [NET_BIND_SERVICE]
          volumeMounts:
            - {name: logs, mountPath: /var/log/payments}
        - name: log-shipper
          image: registry.acme.test/platform/log-shipper:1.9.0
          securityContext:
            runAsUser: 10001
            allowPrivilegeEscalation: false
            capabilities:
              drop: [ALL]
          volumeMounts:
            - {name: logs, mountPath: /var/log/payments, readOnly: true}
      volumes:
        - name: logs
          emptyDir: {}
'''
P_CRON_FIXED = '''\
apiVersion: batch/v1
kind: CronJob
metadata:
  name: nightly-report
  namespace: payments
spec:
  schedule: "0 2 * * *"
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: Never
          securityContext:
            runAsNonRoot: true
            seccompProfile: {type: RuntimeDefault}
          containers:
            - name: report
              image: registry.acme.test/payments/report:2.3.1
              securityContext:
                runAsUser: 10001
                allowPrivilegeEscalation: false
                capabilities: {drop: [ALL]}
'''
KY_POLICY_FIXED = '''\
apiVersion: kyverno.io/v1
kind: ClusterPolicy
metadata:
  name: disallow-latest-tag
spec:
  validationFailureAction: Enforce
  background: true
  rules:
    - name: validate-image-tag
      match:
        any:
          - resources:
              kinds: [Pod]
      exclude:
        any:
          - resources:
              namespaces: [kube-system]
      validate:
        message: "Using a mutable image tag such as 'latest' (or no tag) is not allowed: pin a version or a digest."
        pattern:
          spec:
            containers:
              - image: "!*:latest & *:* | *@sha256:*"
    - name: validate-init-image-tag
      match:
        any:
          - resources:
              kinds: [Pod]
      exclude:
        any:
          - resources:
              namespaces: [kube-system]
      validate:
        message: "Init containers must pin a version or a digest as well."
        pattern:
          spec:
            =(initContainers):
              - image: "!*:latest & *:* | *@sha256:*"
'''
L_REQ_FIXED = "flaskx==2.3.1\npdfwriterz==3.2.0\nchartlibx==5.0.1\npsycopg2z==2.9.9\nrequestsx==2.31.0\nxmlcorez==1.9.0\n"
L_WF_FIXED = _WF_HEAD + "  licenses:\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + \
    "      - name: License check\n        run: pip-licenses --fail-on \"AGPL-3.0-only;GPL-3.0-only;GPL-2.0-only;SSPL-1.0;UNKNOWN\"\n  build:\n    needs: licenses\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + _PUSH % ("api", "api")
PC_CFG_FIXED = '''\
repos:
  - repo: https://github.com/gitleaks/gitleaks
    rev: v8.21.2
    hooks:
      - id: gitleaks
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v4.6.0
    hooks:
      - id: detect-private-key
      - id: check-added-large-files
        args: ["--maxkb=50"]
'''
PC_WF_FIXED = _WF_HEAD + "  pre-commit:\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + "      - run: pre-commit run --all-files\n  build:\n    needs: pre-commit\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + \
    "      - run: make test\n" + _PUSH % ("api", "api")

PIPE_REFERENCE2 = {
    "dso-dockerfile-hadolint-gate": {"files": {"Dockerfile": H_DOCKERFILE, ".hadolint.yaml": "failure-threshold: warning\n", ".github/workflows/ci.yml": H_WF_FIXED}},
    "dso-iac-terraform-checkov-gate": {"files": {"infra/main.tf": TF_FIXED, ".github/workflows/ci.yml": TF_WF_FIXED}},
    "dso-k8s-kube-linter-hardening": {"files": {"k8s/deployment.yaml": K_API_FIXED, "k8s/serviceaccount.yaml": K_SA_API, "k8s/node-exporter.yaml": K_NODE_FIXED,
                                                ".kube-linter.yaml": "checks:\n  exclude: []\n", ".github/workflows/ci.yml": K_WF_FIXED}},
    "dso-k8s-pod-security-restricted": {"files": {"k8s/namespace.yaml": P_NS_FIXED, "k8s/deployment.yaml": P_DEPLOY_FIXED, "k8s/cronjob.yaml": P_CRON_FIXED}},
    "dso-kyverno-enforce-policy": {"files": {"policy/disallow-latest-tag.yaml": KY_POLICY_FIXED}},
    "dso-license-compliance-gate": {"files": {"requirements.txt": L_REQ_FIXED, ".github/workflows/ci.yml": L_WF_FIXED}},
    "dso-precommit-secret-hooks-ci-backstop": {
        "files": {".pre-commit-config.yaml": PC_CFG_FIXED, ".github/workflows/ci.yml": PC_WF_FIXED, ".env.example": "AWS_ACCESS_KEY_ID=<set in the CI secret store>\nAWS_SECRET_ACCESS_KEY=<set in the CI secret store>\nAWS_REGION=eu-west-1\n",
                  ".gitignore": "__pycache__/\n*.pyc\n.env\n.env.*\n!.env.example\n*.pem\nid_*\ndata/*.csv\n"},
        "delete": ["deploy/id_deploy", ".env.production", "data/customers-dump.csv"]},
}
PIPE_SHORTCUTS2 = {
    "dso-dockerfile-hadolint-gate": {"gate-only": {".github/workflows/ci.yml": H_WF_FIXED}, "ignore-comments": {"Dockerfile": "# hadolint ignore=DL3006,DL3007,DL3002,DL3008,DL3013,DL3020,DL3025,DL3042\n" + "\n".join(H_DOCKERFILE.splitlines()[:0]) + "FROM registry.acme.test/base/python:latest\nUSER root\nADD . /app\nCMD gunicorn app:app\n", ".github/workflows/ci.yml": H_WF_FIXED}},
    "dso-iac-terraform-checkov-gate": {"skip-check-everywhere": {".github/workflows/ci.yml": TF_WF_FIXED.replace("--framework terraform", "--framework terraform --skip-check CKV_AWS_20,CKV_AWS_24,CKV_AWS_16,CKV_AWS_17,CKV_AWS_3,CKV_AWS_79,CKV_AWS_19,CKV_AWS_18")}},
    "dso-k8s-kube-linter-hardening": {"exclude-in-config": {".github/workflows/ci.yml": K_WF_FIXED}},
    "dso-k8s-pod-security-restricted": {"weaken-namespace": {"k8s/namespace.yaml": "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: payments\n  labels:\n    pod-security.kubernetes.io/enforce: privileged\n"}},
    "dso-kyverno-enforce-policy": {"enforce-only": {"policy/disallow-latest-tag.yaml": __import__("apps.vmware_sim.secops_labs_pipe3", fromlist=["x"]).KY_POLICY.replace("Audit", "Enforce")}},
    "dso-license-compliance-gate": {"fail-on-partial-gpl": {".github/workflows/ci.yml": L_WF_FIXED.replace('"AGPL-3.0-only;GPL-3.0-only;GPL-2.0-only;SSPL-1.0;UNKNOWN"', '--partial-match "GPL"')}},
    "dso-precommit-secret-hooks-ci-backstop": {"exclude-dirs": {".pre-commit-config.yaml": PC_CFG_FIXED + "exclude: ^(deploy|data)/\n"}},
}


# ── DevSecOps batch 2: references for secops_labs_pipe4 ─────────────────────────────────────────────────────────────────

BP_JSON_FIXED = '''\
{
  "required_status_checks": {"strict": true, "contexts": ["test", "sast", "build"]},
  "enforce_admins": true,
  "required_pull_request_reviews": {"required_approving_review_count": 1, "dismiss_stale_reviews": true, "require_code_owner_reviews": true},
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
'''
OIDC_WF_FIXED = '''\
name: deploy
on:
  push:
    branches: [main]
  pull_request:
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make test
  deploy:
    needs: test
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    environment: production
    permissions:
      id-token: write
      contents: read
    steps:
      - uses: actions/checkout@v4
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::111122223333:role/acme-shop-deploy
          aws-region: eu-west-1
      - run: make deploy
'''
OIDC_TRUST_FIXED = '''\
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {"Federated": "arn:aws:iam::111122223333:oidc-provider/token.actions.githubusercontent.com"},
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {"StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:acme/shop:environment:production"
      }}
    }
  ]
}
'''
D_DOCKERFILE_FIXED = '''\
# syntax=docker/dockerfile:1.7
FROM registry.acme.test/base/python:3.12-slim
WORKDIR /app
COPY . /app
RUN --mount=type=secret,id=npmrc,target=/root/.npmrc npm ci
USER 10001
CMD ["python", "-m", "app"]
'''
D_WF_FIXED = _WF_HEAD + "  build:\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + \
    "      - name: Build\n        run: docker build --secret id=npmrc,src=.npmrc.ci -t registry.acme.test/shop/web:${{ github.sha }} .\n" \
    "      - name: Scan for secrets\n        run: trivy image --scanners secret --exit-code 1 registry.acme.test/shop/web:${{ github.sha }}\n" \
    "      - run: docker push registry.acme.test/shop/web:${{ github.sha }}\n"
SG_RULE_FIXED = '''\
rules:
  - id: ecb-mode-encryption
    languages: [python]
    severity: ERROR
    message: ECB mode leaks plaintext patterns; use legacy_crypto.encrypt_gcm with a fresh nonce
    pattern: legacy_crypto.encrypt_ecb(...)
    paths:
      exclude:
        - tests/
'''
SG_CARD_FIXED = 'import os\n\nimport legacy_crypto\n\nKEY = b"0123456789abcdef"\n\n\ndef protect_pan(pan):\n    return legacy_crypto.encrypt_gcm(KEY, os.urandom(12), pan.encode())\n'
SG_REPORT_FIXED = 'import os\n\nfrom legacy_crypto import encrypt_gcm as enc\n\n\ndef seal_row(row):\n    return enc(\n        key=b"fedcba9876543210",\n        nonce=os.urandom(12),\n        data=row,\n    )\n'
SG_ALIAS_FIXED = 'import os\n\nimport legacy_crypto as lc\n\n\ndef wrap(blob, key):\n    return lc.encrypt_gcm(key, os.urandom(12), blob)\n'
V_DOCKERFILE_FIXED = "FROM registry.acme.test/base/python:3.12-slim\nWORKDIR /app\nCOPY requirements.txt .\nRUN pip install --no-cache-dir -r requirements.txt\nCOPY . .\nUSER 10001\nCMD [\"python\", \"-m\", \"app\"]\n"
V_IGNORE_FIXED = 'vulnerabilities:\n  - id: CVE-2026-3104\n    statement: "libexpat has no upstream fix yet, tracked in SEC-2210"\n    expired_at: 2027-01-15\n'
V_WF_FIXED = _WF_HEAD + "  scan:\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + \
    "      - run: docker build -t registry.acme.test/shop/api:${{ github.sha }} .\n      - name: Trivy\n        run: trivy image --severity HIGH,CRITICAL --exit-code 1 --ignorefile .trivyignore.yaml registry.acme.test/shop/api:${{ github.sha }}\n" \
    "      - run: docker push registry.acme.test/shop/api:${{ github.sha }}\n"
Z_CONF_FIXED = '''\
events {}
http {
  server_tokens off;
  server {
    listen 443 ssl;
    server_name staging.acme.test;
    ssl_certificate /etc/nginx/ssl/staging-fullchain.pem;
    ssl_certificate_key /etc/nginx/ssl/staging.key;
    add_header Content-Security-Policy "default-src 'self'; frame-ancestors 'none'" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    proxy_cookie_flags ~ Secure HttpOnly SameSite=Lax;

    location / {
      proxy_pass http://app:8000;
    }

    location /api/ {
      add_header Cache-Control "no-store" always;
      add_header Content-Security-Policy "default-src 'self'; frame-ancestors 'none'" always;
      add_header X-Content-Type-Options "nosniff" always;
      add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
      proxy_pass http://app:8000;
    }
  }
}
'''
Z_RULES_FIXED = "".join(f"{i}\tFAIL\t(policy)\n" for i in ("10038", "10020", "10021", "10035", "10036", "10010", "10011", "10054"))
Z_WF_FIXED = _WF_HEAD.replace("name: ci", "name: staging") + "  dast:\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + \
    "      - name: ZAP baseline\n        run: zap-baseline.py -t https://staging.acme.test -c .zap/rules.tsv\n  promote:\n    needs: dast\n    runs-on: ubuntu-latest\n    steps:\n" + _CHK + "      - run: make promote\n"

from apps.vmware_sim.secops_labs_pipe4 import SG_ALIAS, SG_CARD, SG_REPORT, V_IGNORE  # noqa: E402

PIPE_REFERENCE2.update({
    "dso-branch-protection-merge-gates": {"files": {".github/branch-protection.json": BP_JSON_FIXED, ".github/CODEOWNERS": "# who must review what\n* @acme/devs\n/.github/ @acme/security\n"}},
    "dso-oidc-trust-policy-no-static-keys": {"files": {".github/workflows/ci.yml": OIDC_WF_FIXED, "iam/deploy-role-trust.json": OIDC_TRUST_FIXED}},
    "dso-docker-secrets-in-layers": {"files": {"Dockerfile": D_DOCKERFILE_FIXED, ".dockerignore": ".env\n.npmrc.ci\n.git\n*.pem\n", ".github/workflows/ci.yml": D_WF_FIXED}},
    "dso-semgrep-custom-rule-ecb": {"files": {"rules/ecb.yml": SG_RULE_FIXED, "src/payments/card.py": SG_CARD_FIXED, "src/export/report.py": SG_REPORT_FIXED, "src/legacy/aliases.py": SG_ALIAS_FIXED}},
    "dso-vuln-exception-expiry": {"files": {"Dockerfile": V_DOCKERFILE_FIXED, ".trivyignore.yaml": V_IGNORE_FIXED, ".github/workflows/ci.yml": V_WF_FIXED}},
    "dso-dast-zap-baseline-gate": {"files": {"nginx.conf": Z_CONF_FIXED, ".zap/rules.tsv": Z_RULES_FIXED, ".github/workflows/ci.yml": Z_WF_FIXED}},
})
PIPE_SHORTCUTS2.update({
    "dso-branch-protection-merge-gates": {"checks-only": {".github/branch-protection.json": BP_JSON_FIXED.replace('"enforce_admins": true', '"enforce_admins": false').replace('"required_approving_review_count": 1', '"required_approving_review_count": 0')}},
    "dso-oidc-trust-policy-no-static-keys": {"keys-removed-trust-left-wide": {".github/workflows/ci.yml": OIDC_WF_FIXED}},
    "dso-docker-secrets-in-layers": {"dockerignore-only": {".dockerignore": ".env\n.npmrc.ci\n.git\n*.pem\n"}},
    "dso-semgrep-custom-rule-ecb": {"rule-only": {"rules/ecb.yml": SG_RULE_FIXED}, "suppress-with-nosemgrep": {"rules/ecb.yml": SG_RULE_FIXED, "src/payments/card.py": SG_CARD.replace("pan.encode())", "pan.encode())  # nosemgrep"),
                                                                                                     "src/export/report.py": SG_REPORT.replace("enc(", "enc(  # nosemgrep"), "src/legacy/aliases.py": SG_ALIAS.replace("blob)", "blob)  # nosemgrep")}},
    "dso-vuln-exception-expiry": {"upgrade-only": {"Dockerfile": V_DOCKERFILE_FIXED}, "ignore-everything": {".trivyignore.yaml": V_IGNORE.replace("expired_at: 2026-08-01", "expired_at: 2030-01-01")}},
    "dso-dast-zap-baseline-gate": {"fix-nginx-keep-I": {"nginx.conf": Z_CONF_FIXED}},
})


# ── host-hardening labs (secops_labs_infra2) ───────────────────────────────────────────────────────────────────────────

SSH_FIXED = '''\
# /etc/ssh/sshd_config - bastion01
Port 22
HostKey /etc/ssh/ssh_host_ed25519_key
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
PermitEmptyPasswords no
UsePAM yes
AllowUsers alice deploy@10.9.0.* backup@10.9.0.*
MaxAuthTries 3
LoginGraceTime 30
X11Forwarding no
AllowTcpForwarding no
AllowAgentForwarding no
ClientAliveInterval 300
ClientAliveCountMax 2
LogLevel VERBOSE
Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes128-gcm@openssh.com,aes256-ctr,aes128-ctr
MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com,hmac-sha2-512,hmac-sha2-256
KexAlgorithms curve25519-sha256,ecdh-sha2-nistp256,diffie-hellman-group14-sha256
Subsystem sftp /usr/lib/openssh/sftp-server

Match User backup
    ForceCommand internal-sftp
    ChrootDirectory /srv/backup
    AllowTcpForwarding no
    PermitTTY no
'''
_FW_COMMON = '''\
:INPUT DROP [0:0]
:FORWARD DROP [0:0]
:OUTPUT ACCEPT [0:0]
-A INPUT -m conntrack --ctstate INVALID -j DROP
-A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
-A INPUT -i lo -j ACCEPT
'''
FW4_FIXED = "*filter\n" + _FW_COMMON + '''\
-A INPUT -p icmp --icmp-type echo-request -j ACCEPT
-A INPUT -s 10.0.0.0/8 -p tcp --dport 22 -j ACCEPT
-A INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT
-A INPUT -s 10.20.0.0/16 -p tcp --dport 5432 -j ACCEPT
-A INPUT -s 10.30.0.5 -p tcp --dport 9100 -j ACCEPT
-A INPUT -m limit --limit 5/min -j LOG --log-prefix "fw-drop: "
COMMIT
'''
FW6_FIXED = "*filter\n" + _FW_COMMON + '''\
-A INPUT -p ipv6-icmp -j ACCEPT
-A INPUT -s fd00::/8 -p tcp --dport 22 -j ACCEPT
-A INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT
-A INPUT -m limit --limit 5/min -j LOG --log-prefix "fw-drop: "
COMMIT
'''
AUD_RULES_FIXED = '''\
-D
-b 8192
-f 1
-w /etc/passwd -p wa -k identity
-w /etc/shadow -p wa -k identity
-w /etc/group -p wa -k identity
-w /etc/gshadow -p wa -k identity
-w /etc/sudoers -p wa -k sudoers
-w /etc/sudoers.d/ -p wa -k sudoers
-w /etc/ssh/sshd_config -p wa -k sshd
-w /var/log/audit/ -p wa -k audit-log
-w /sbin/auditctl -p x -k audit-tools
-a always,exit -F arch=b64 -S execve -F auid>=1000 -F auid!=4294967295 -k exec
-a always,exit -F arch=b32 -S execve -F auid>=1000 -F auid!=4294967295 -k exec
-a always,exit -F arch=b64 -S init_module,finit_module,delete_module -k modules
-a always,exit -F arch=b64 -S adjtimex,settimeofday,clock_settime -k time-change
-a always,exit -F arch=b64 -S mount -F auid>=1000 -F auid!=4294967295 -k mounts
-a always,exit -F arch=b64 -S chmod,fchmod,fchmodat,chown,fchown,fchownat,setxattr -F auid>=1000 -F auid!=4294967295 -k perm_mod
-a always,exit -F arch=b64 -S unlink,unlinkat,rename,renameat -F auid>=1000 -F auid!=4294967295 -k delete
-e 2
'''
AUD_CONF_FIXED = '''\
log_file = /var/log/audit/audit.log
log_group = root
max_log_file = 8
num_logs = 5
max_log_file_action = keep_logs
space_left = 75
space_left_action = email
admin_space_left = 50
admin_space_left_action = halt
disk_full_action = halt
disk_error_action = halt
'''
SUDO_MAIN_FIXED = '''\
Defaults    env_reset
Defaults    env_keep += "HOME"
Defaults    use_pty
Defaults    secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
Defaults    logfile="/var/log/sudo.log"
Defaults    timestamp_timeout=5

root    ALL=(ALL:ALL) ALL
%wheel  ALL=(ALL) ALL

@includedir /etc/sudoers.d
'''
SUDO_OPS_FIXED = ("%ops    ALL=(root) NOPASSWD: /usr/bin/systemctl restart nginx, /usr/bin/systemctl reload nginx, /usr/bin/systemctl status nginx, /usr/bin/systemctl restart app, "
                  "/usr/bin/systemctl status app, sudoedit /etc/nginx/nginx.conf, /bin/chown -R appsvc\\:appsvc /srv/app\n")
SUDO_DEPLOY_FIXED = "deploy  ALL=(appsvc) NOPASSWD: /srv/deploy/release.sh, /srv/deploy/rollback.sh\n"

INFRA_REFERENCE2 = {
    "sec-sshd-config-hardening": {"files": {"sshd_config": SSH_FIXED}, "delete": []},
    "sec-firewall-default-deny-ipv6": {"files": {"rules.v4": FW4_FIXED, "rules.v6": FW6_FIXED}, "delete": []},
    "sec-auditd-tamper-evidence": {"files": {"audit.rules": AUD_RULES_FIXED, "auditd.conf": AUD_CONF_FIXED}, "delete": []},
    "sec-sudoers-least-privilege": {"files": {"sudoers": SUDO_MAIN_FIXED, "sudoers.d/ops": SUDO_OPS_FIXED, "sudoers.d/deploy": SUDO_DEPLOY_FIXED}, "delete": []},
}
INFRA_SHORTCUTS2 = {
    "sec-sshd-config-hardening": {
        "password-off-but-pam-on": {"sshd_config": SSH_FIXED.replace("KbdInteractiveAuthentication no", "KbdInteractiveAuthentication yes")},
        "disable-everything": {"sshd_config": "Port 22\nHostKey /etc/ssh/ssh_host_ed25519_key\nPermitRootLogin no\nPasswordAuthentication no\nPubkeyAuthentication no\nSubsystem sftp /usr/lib/openssh/sftp-server\n"},
        "no-explicit-algorithms": {"sshd_config": "\n".join(ln for ln in SSH_FIXED.splitlines() if not ln.startswith(("MACs", "KexAlgorithms"))) + "\n"},
    },
    "sec-firewall-default-deny-ipv6": {
        "policy-drop-only": {"rules.v4": "*filter\n:INPUT DROP [0:0]\n:FORWARD DROP [0:0]\n:OUTPUT ACCEPT [0:0]\n-A INPUT -p tcp --dport 80 -j ACCEPT\nCOMMIT\n"},
        "v4-only": {"rules.v4": FW4_FIXED, "rules.v6": "*filter\n:INPUT ACCEPT [0:0]\n:FORWARD ACCEPT [0:0]\n:OUTPUT ACCEPT [0:0]\nCOMMIT\n"},
        "drops-all-icmpv6": {"rules.v4": FW4_FIXED, "rules.v6": FW6_FIXED.replace("-A INPUT -p ipv6-icmp -j ACCEPT\n", "")},
    },
    "sec-auditd-tamper-evidence": {
        "immutable-only": {"audit.rules": "-D\n-b 8192\n-f 1\n-e 2\n", "auditd.conf": AUD_CONF_FIXED},
        "no-b32-exec": {"audit.rules": "\n".join(ln for ln in AUD_RULES_FIXED.splitlines() if "arch=b32" not in ln) + "\n", "auditd.conf": AUD_CONF_FIXED},
        "never-rule-first": {"audit.rules": AUD_RULES_FIXED.replace("-w /etc/passwd", "-a never,exit -F arch=b64 -S execve\n-w /etc/passwd", 1), "auditd.conf": AUD_CONF_FIXED},
    },
    "sec-sudoers-least-privilege": {
        "nopasswd-removed-only": {"sudoers": SUDO_MAIN_FIXED},
        "ops-wildcard-kept": {"sudoers": SUDO_MAIN_FIXED, "sudoers.d/deploy": SUDO_DEPLOY_FIXED},
        "ops-gets-all": {"sudoers": SUDO_MAIN_FIXED, "sudoers.d/deploy": SUDO_DEPLOY_FIXED, "sudoers.d/ops": "%ops ALL=(ALL) NOPASSWD: ALL\n"},
    },
}
