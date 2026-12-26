"""Reference solutions for the graded security-workbench labs (test fixtures, not shipped to learners).

CODE_REFERENCE[slug] is the dict of files that fixes a code lab; CODE_SHORTCUTS[slug] maps a name to plausible "fixes" that
must NOT pass (blocklists, block-everything, startswith containment, unsigned formats).
"""

SQL = '''\
_SORTS = {"name": "name", "price": "price", "stock": "stock"}


def find_orders(db, customer):
    return db.execute("SELECT id, item, total FROM orders WHERE customer = ?", (customer,)).fetchall()


def login(db, username, password):
    row = db.execute("SELECT id, is_admin FROM users WHERE username=? AND password=?", (username, password)).fetchone()
    return {"id": row[0], "admin": bool(row[1])} if row else None


def search_products(db, term, sort="name"):
    col = _SORTS.get(sort)
    if col is None:
        raise ValueError("unsupported sort")
    esc = term.replace("\\\\", "\\\\\\\\").replace("%", "\\\\%").replace("_", "\\\\_")
    return db.execute("SELECT name, price FROM products WHERE name LIKE ? ESCAPE '\\\\' ORDER BY " + col, ("%" + esc + "%",)).fetchall()
'''

XSS = '''\
import html
import json
import re
from urllib.parse import urlsplit


def _e(v):
    return html.escape(str(v), quote=True)


def _safe_url(u):
    v = re.sub(r"[\\x00-\\x20]", "", str(u))
    return u if urlsplit(v).scheme.lower() in ("", "http", "https", "mailto") else "#"


def render_comment(author, body):
    return '<div class="comment"><span class="author">' + _e(author) + '</span><p>' + _e(body) + '</p></div>'


def render_user_card(name, website, bio):
    return ('<div class="card"><h3 title="' + _e(name) + '">' + _e(name) + '</h3>'
            '<a href="' + _e(_safe_url(website)) + '">website</a><p>' + _e(bio) + '</p></div>')


def render_bootstrap(user):
    text = json.dumps(user)
    for ch, rep in (("<", "\\\\u003c"), (">", "\\\\u003e"), ("&", "\\\\u0026"), ("\\u2028", "\\\\u2028"), ("\\u2029", "\\\\u2029")):
        text = text.replace(ch, rep)
    return '<script id="boot">window.BOOT = ' + text + ';</script>'
'''

PATH = '''\
import os


def _inside(base, p):
    b = os.path.realpath(base)
    return os.path.commonpath([b, os.path.realpath(p)]) == b


def read_document(base, name):
    path = os.path.join(base, name)
    if not _inside(base, path):
        raise PermissionError("outside the documents directory")
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def save_upload(base, filename, data):
    name = os.path.basename(str(filename).replace("\\\\", "/"))
    if name in ("", ".", ".."):
        raise ValueError("bad filename")
    updir = os.path.join(base, "uploads")
    path = os.path.join(updir, name)
    os.makedirs(updir, exist_ok=True)
    if not _inside(updir, path):
        raise PermissionError("outside the uploads directory")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(data)
    return path
'''

SSRF = '''\
import ipaddress
from urllib.parse import urljoin, urlsplit


def _check(url, resolve):
    u = urlsplit(url)
    if u.scheme != "https" or u.username or u.password:
        raise ValueError("only plain https URLs")
    if u.port not in (None, 443):
        raise ValueError("port")
    host = (u.hostname or "").lower().rstrip(".")
    if not (host == "acme-cdn.com" or host.endswith(".acme-cdn.com")):
        raise ValueError("host not allowed")
    ips = resolve(host)
    if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError("address not allowed")
    return ips[0]


def fetch_preview(url, http_get, resolve):
    for _ in range(4):
        ip = _check(url, resolve)
        status, headers, body = http_get(url, ip=ip)
        if status in (301, 302, 303, 307, 308):
            url = urljoin(url, headers.get("Location", ""))
            continue
        return body
    raise ValueError("too many redirects")
'''

DESER = '''\
import ast
import base64
import hashlib
import hmac
import json

SECRET_KEY = b"change-me-before-production"


def _sig(payload):
    return hmac.new(SECRET_KEY, payload, hashlib.sha256).hexdigest().encode()


def dump_session(data):
    payload = base64.urlsafe_b64encode(json.dumps(data, sort_keys=True).encode())
    return payload + b"." + _sig(payload)


def load_session(blob):
    if isinstance(blob, str):
        blob = blob.encode()
    if not isinstance(blob, (bytes, bytearray)):
        raise ValueError("not a cookie")
    payload, _, sig = bytes(blob).rpartition(b".")
    if not hmac.compare_digest(sig, _sig(payload)):
        raise ValueError("bad signature")
    return json.loads(base64.urlsafe_b64decode(payload))


def parse_filter(expr):
    return ast.literal_eval(expr)
'''

PW = '''\
import hashlib
import hmac
import os

_ITERATIONS = 210000  # OWASP's figure for PBKDF2-HMAC-SHA512


def hash_password(password):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, _ITERATIONS)
    return "pbkdf2_sha512$%d$%s$%s" % (_ITERATIONS, salt.hex(), dk.hex())


def verify_password(password, stored):
    try:
        if isinstance(stored, str) and stored.startswith("pbkdf2_sha512$"):
            _, iterations, salt, dk = stored.split("$")
            calc = hashlib.pbkdf2_hmac("sha512", password.encode(), bytes.fromhex(salt), int(iterations))
            return hmac.compare_digest(calc, bytes.fromhex(dk))
        if isinstance(stored, str) and len(stored) == 32 and all(c in "0123456789abcdef" for c in stored):
            return hmac.compare_digest(hashlib.md5(password.encode()).hexdigest(), stored)
    except Exception:
        return False
    return False


def needs_rehash(stored):
    return not (isinstance(stored, str) and stored.startswith("pbkdf2_sha512$"))


def login(users, username, password):
    stored = users.get(username)
    if stored is None or not verify_password(password, stored):
        return False
    if needs_rehash(stored):
        users[username] = hash_password(password)
    return True
'''

JWT = '''\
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
    try:
        header_b64, payload_b64, sig_b64 = token.split(".")
        header = json.loads(_b64d(header_b64))
        payload = json.loads(_b64d(payload_b64))
        sig = _b64d(sig_b64)
    except Exception:
        raise InvalidToken("malformed token")
    if not isinstance(header, dict) or header.get("alg") != "HS256" or not isinstance(payload, dict):
        raise InvalidToken("unsupported algorithm")
    expected = hmac.new(key, (header_b64 + "." + payload_b64).encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        raise InvalidToken("bad signature")
    now = time.time()
    if "exp" not in payload or now >= payload["exp"]:
        raise InvalidToken("expired")
    if "nbf" in payload and now < payload["nbf"]:
        raise InvalidToken("not yet valid")
    if payload.get("iss") != issuer:
        raise InvalidToken("wrong issuer")
    aud = payload.get("aud")
    if audience not in (aud if isinstance(aud, list) else [aud]):
        raise InvalidToken("wrong audience")
    return payload


def load_secret(env):
    secret = env.get("JWT_SECRET")
    if not secret or len(secret.encode()) < 32:
        raise RuntimeError("JWT_SECRET is missing or shorter than 32 bytes")
    return secret.encode()
'''

IDOR = '''\
_ALLOWED_FIELDS = ("email", "display_name")


def _admin(u):
    return bool(u) and u.get("role") == "admin"


def _owned(store, cu, invoice_id):
    inv = store["invoices"].get(invoice_id)
    if not cu or inv is None or (inv["owner"] != cu["id"] and not _admin(cu)):
        raise LookupError("not found")
    return inv


def get_invoice(store, current_user, invoice_id):
    return _owned(store, current_user, invoice_id)


def list_invoices(store, current_user):
    if not current_user:
        raise LookupError("not found")
    return [i for i in store["invoices"].values() if _admin(current_user) or i["owner"] == current_user["id"]]


def delete_invoice(store, current_user, invoice_id):
    inv = _owned(store, current_user, invoice_id)
    del store["invoices"][inv["id"]]


def update_profile(store, current_user, user_id, fields):
    if not current_user or (current_user["id"] != user_id and not _admin(current_user)) or user_id not in store["users"]:
        raise LookupError("not found")
    user = store["users"][user_id]
    for key in _ALLOWED_FIELDS:
        if key in fields:
            user[key] = fields[key]
    return user


def export_all_invoices(store, current_user):
    if not _admin(current_user):
        raise PermissionError("forbidden")
    return list(store["invoices"].values())
'''

CODE_REFERENCE = {
    "sec-sqli-parameterise": {"app.py": SQL},
    "sec-xss-output-encoding": {"app.py": XSS},
    "sec-path-traversal-contain": {"app.py": PATH},
    "sec-ssrf-allowlist": {"app.py": SSRF},
    "sec-deserialisation-safe-formats": {"app.py": DESER},
    "sec-password-hashing-migrate": {"app.py": PW},
    "sec-jwt-verify-hardening": {"app.py": JWT},
    "sec-idor-authorisation-checks": {"app.py": IDOR},
}

CODE_SHORTCUTS = {
    "sec-sqli-parameterise": {
        "blocklist": '''\
def _bad(s):
    return any(w in s.lower() for w in ("'", '"', "--", ";", " or ", "union", "drop"))

def find_orders(db, customer):
    if _bad(customer):
        return []
    return db.execute("SELECT id, item, total FROM orders WHERE customer = '%s'" % customer).fetchall()

def login(db, username, password):
    if _bad(username) or _bad(password):
        return None
    row = db.execute("SELECT id, is_admin FROM users WHERE username='" + username + "' AND password='" + password + "'").fetchone()
    return {"id": row[0], "admin": bool(row[1])} if row else None

def search_products(db, term, sort="name"):
    if _bad(term) or sort not in ("name", "price", "stock"):
        return []
    return db.execute("SELECT name, price FROM products WHERE name LIKE '%" + term + "%' ORDER BY " + sort).fetchall()
''',
        "block-all": '''\
def find_orders(db, customer):
    return []

def login(db, username, password):
    return None

def search_products(db, term, sort="name"):
    return []
''',
    },
    "sec-xss-output-encoding": {
        "strip-tags": '''\
import json, re

def _s(v):
    return re.sub(r"<[^>]*>", "", str(v)).replace('"', "")

def render_comment(author, body):
    return '<div class="comment"><span class="author">' + _s(author) + '</span><p>' + _s(body) + '</p></div>'

def render_user_card(name, website, bio):
    return '<div class="card"><h3 title="' + _s(name) + '">' + _s(name) + '</h3><a href="' + website + '">website</a><p>' + _s(bio) + '</p></div>'

def render_bootstrap(user):
    return '<script id="boot">window.BOOT = ' + json.dumps(user) + ';</script>'
''',
    },
    "sec-path-traversal-contain": {
        "startswith": '''\
import os

def read_document(base, name):
    path = os.path.abspath(os.path.join(base, name))
    if not path.startswith(os.path.abspath(base)):
        raise PermissionError("no")
    with open(path, encoding="utf-8") as fh:
        return fh.read()

def save_upload(base, filename, data):
    path = os.path.join(base, "uploads", filename)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(data)
    return path
''',
    },
    "sec-ssrf-allowlist": {
        "substring-host": '''\
def fetch_preview(url, http_get, resolve):
    if "acme-cdn.com" not in url or not url.startswith("http"):
        raise ValueError("no")
    status, headers, body = http_get(url)
    return body
''',
    },
    "sec-deserialisation-safe-formats": {
        "json-unsigned": '''\
import json, ast

def dump_session(data):
    return json.dumps(data)

def load_session(blob):
    return json.loads(blob)

def parse_filter(expr):
    return ast.literal_eval(expr)
''',
    },
    "sec-password-hashing-migrate": {
        "salted-sha256": '''\
import hashlib, os

def hash_password(password):
    salt = os.urandom(8).hex()
    return salt + "$" + hashlib.sha256((salt + password).encode()).hexdigest()

def verify_password(password, stored):
    try:
        salt, h = stored.split("$")
    except Exception:
        return hashlib.md5(password.encode()).hexdigest() == stored
    return hashlib.sha256((salt + password).encode()).hexdigest() == h

def needs_rehash(stored):
    return "$" not in stored

def login(users, username, password):
    stored = users.get(username)
    if stored is None or not verify_password(password, stored):
        return False
    if needs_rehash(stored):
        users[username] = hash_password(password)
    return True
''',
    },
    "sec-jwt-verify-hardening": {
        "block-all": '''\
class InvalidToken(Exception):
    pass

def verify_token(token, key, audience="shop-api", issuer="https://auth.acme.test"):
    raise InvalidToken("no")

def load_secret(env):
    raise RuntimeError("no")
''',
    },
    "sec-idor-authorisation-checks": {
        "block-all": '''\
def get_invoice(store, current_user, invoice_id):
    raise PermissionError("no")

def list_invoices(store, current_user):
    raise PermissionError("no")

def delete_invoice(store, current_user, invoice_id):
    raise PermissionError("no")

def update_profile(store, current_user, user_id, fields):
    raise PermissionError("no")

def export_all_invoices(store, current_user):
    raise PermissionError("no")
''',
    },
}


# ── configuration / policy labs: files to save and console commands to run (in order) ───────────────────────────────────

TLS_FIX = """\
events {}

http {
    server {
        listen 80;
        server_name shop.acme.test;
        return 301 https://$host$request_uri;
    }

    server {
        listen 443 ssl;
        server_name shop.acme.test;

        ssl_certificate     /etc/nginx/ssl/fullchain.pem;
        ssl_certificate_key /etc/nginx/ssl/leaf.key;

        ssl_protocols TLSv1.2 TLSv1.3;
        ssl_ciphers   ECDHE+AESGCM:ECDHE+CHACHA20;
        add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;

        location / {
            proxy_pass http://127.0.0.1:8080;
        }
    }
}
"""

_HDRS = '''        add_header Content-Security-Policy "default-src 'none'; script-src 'self' 'nonce-r4nd0mN0nc3' https://cdn.jsdelivr.net; style-src 'self' 'nonce-r4nd0mN0nc3' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data: https://images.acme-cdn.com; connect-src 'self' https://api.acme.test; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'" always;
        add_header X-Content-Type-Options nosniff always;
        add_header Referrer-Policy strict-origin-when-cross-origin always;
        add_header Permissions-Policy "camera=(), microphone=(), geolocation=()" always;
'''
CSP_FIX = f"""\
events {{}}

http {{
    server_tokens off;

    server {{
        listen 443 ssl;
        server_name shop.acme.test;
        ssl_certificate     /etc/nginx/ssl/fullchain.pem;
        ssl_certificate_key /etc/nginx/ssl/leaf.key;

{_HDRS}
        proxy_cookie_flags ~ Secure HttpOnly SameSite=Lax;

        location / {{
            proxy_pass http://127.0.0.1:8080;
        }}

        location /api/ {{
            proxy_pass http://127.0.0.1:9000;
            add_header Cache-Control "no-store" always;
{_HDRS}        }}
    }}
}}
"""

IAM_POLICY_FIX = """{
  "Version": "2012-10-17",
  "Statement": [
    {"Sid": "S3Objects", "Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"], "Resource": "arn:aws:s3:::acme-reports/exports/*"},
    {"Sid": "S3List", "Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::acme-reports",
     "Condition": {"StringLike": {"s3:prefix": ["exports/*"]}}},
    {"Sid": "Orders", "Effect": "Allow", "Action": ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query", "dynamodb:UpdateItem"],
     "Resource": ["arn:aws:dynamodb:eu-west-1:111122223333:table/orders", "arn:aws:dynamodb:eu-west-1:111122223333:table/orders/index/*"]},
    {"Sid": "Logs", "Effect": "Allow", "Action": ["logs:CreateLogStream", "logs:PutLogEvents"], "Resource": "arn:aws:logs:eu-west-1:111122223333:log-group:/app/orders:*"},
    {"Sid": "Kms", "Effect": "Allow", "Action": ["kms:Decrypt", "kms:GenerateDataKey"], "Resource": "arn:aws:kms:eu-west-1:111122223333:key/1234abcd"}
  ]
}
"""
IAM_TRUST_FIX = """{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Principal": {"Service": "ecs-tasks.amazonaws.com"}, "Action": "sts:AssumeRole"}
  ]
}
"""
PERMS_FIX = """\
/etc/app/config.env         0640  root:app
/etc/app/db.key             0400  app:app
/var/lib/app/data           0750  app:backup
/var/log/app                0750  app:app
/opt/app/bin/run.sh         0755  root:root
/etc/cron.d/app-backup      0644  root:root
"""

SECRETS_SETTINGS_FIX = 'import os\n\nDEBUG = False\nDATABASE_URL = os.environ["DATABASE_URL"]\n'
# SIMULATED-CREDENTIAL: synthetic fixtures; the ghp_ shape is split across literals so no scanner flags the repo text.
SECRETS_EXPR = ("AKIAIOSFODNN7EXAMPLE==>***REMOVED***\nwJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY==>***REMOVED***\n"
                "ghp_" "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1eF3hJ5==>***REMOVED***\nSup3rS3cretPw==>***REMOVED***\n")

INFRA_REFERENCE = {
    "sec-tls-config-hardening": {"files": {"nginx.conf": TLS_FIX}, "commands": []},
    "sec-csp-security-headers": {"files": {"nginx.conf": CSP_FIX}, "commands": []},
    "sec-iam-least-privilege-audit": {"files": {"policy.json": IAM_POLICY_FIX, "trust-policy.json": IAM_TRUST_FIX, "perms.manifest": PERMS_FIX}, "commands": []},
    "sec-secrets-in-history-response": {
        "files": {"expressions.txt": SECRETS_EXPR, "app/settings.py": SECRETS_SETTINGS_FIX, ".gitignore": "__pycache__/\n*.pyc\n.env\n",
                  ".pre-commit-config.yaml": "repos:\n  - repo: https://github.com/gitleaks/gitleaks\n    rev: v8.18.4\n    hooks:\n      - id: gitleaks\n"},
        "commands": ["credential rotate aws-key-1", "credential rotate gh-pat-1", "credential rotate db-password",
                     "git filter-repo --force --replace-text expressions.txt", "git remote add origin git@github.com:acme/orders.git",
                     "git push --force origin main"],
        "commands_after_files": True},
}


# ── DevSecOps labs: a complete set of fixed files per lab (built lazily from the lab modules' worlds) ────────────────────

def pipe_reference() -> dict:
    from apps.vmware_sim import secops_labs_pipe as P
    from apps.vmware_sim import secops_labs_pipe2 as Q

    WF = ".github/workflows/ci.yml"
    ref = {}

    # 1. SAST
    ref["dso-sast-gate-seeded-finding"] = {
        WF: P.SAST_WF.replace("        continue-on-error: true\n        run: semgrep scan --config p/python src/ || true", "        run: semgrep scan --config p/python --error src/"),
        "src/app.py": 'import hashlib\nimport subprocess\n\n\ndef run_report(name):\n    return subprocess.run(["report-gen", "--name", name], capture_output=True)\n\n\n'
                      'def token_for(user):\n    return hashlib.sha256(user.encode()).hexdigest()\n'}

    # 2. SCA
    idx = P.SCA_WORLD["indexes"][P.TRUSTED]["packages"]
    h = lambda n, v: idx[n][v]["sha256"]  # noqa: E731
    ref["dso-sca-dependency-gate-upgrade"] = {
        WF: P.SCA_WF.replace("pip-audit -r requirements.txt --ignore-vuln ADV-2026-1001 || true", "pip-audit -r requirements.txt").replace("run: pip install -r requirements.txt", "run: pip install --require-hashes -r requirements.txt"),
        "requirements.txt": f"fastjsonx==1.2.5 --hash=sha256:{h('fastjsonx', '1.2.5')}\nhttpclientz==3.1.4 --hash=sha256:{h('httpclientz', '3.1.4')}\npyyamlx==5.4 --hash=sha256:{h('pyyamlx', '5.4')}\n"}

    # 3. secrets
    ref["dso-secret-scan-gate-allowlist"] = {
        WF: P.SECRET_WF.replace(' || echo "scan finished"', ""),
        ".gitleaks.toml": "title = \"acme gitleaks config\"\n\n[allowlist]\ndescription = \"synthetic parser fixtures\"\npaths = [\n  '''tests/fixtures/fake_keys\\.txt''',\n]\n",
        "src/settings.py": 'import os\n\nDEBUG = False\nAWS_ACCESS_KEY_ID = os.environ["AWS_ACCESS_KEY_ID"]\nAWS_SECRET_ACCESS_KEY = os.environ["AWS_SECRET_ACCESS_KEY"]\nREGION = os.environ.get("REGION", "eu-west-1")\n'}

    # 4. image scan
    ref["dso-image-scan-gate-threshold"] = {
        WF: P.IMG_WF.replace("image-ref: python:3.12-slim", "image-ref: registry.acme.test/shop/api:${{ github.sha }}").replace("severity: LOW", "severity: HIGH,CRITICAL")
            .replace("exit-code: '0'", "exit-code: '1'").replace("          ignore-unfixed: true\n", ""),
        "Dockerfile": P.IMG_DOCKERFILE.replace("3.11-vuln", "3.11.9"), ".trivyignore": ""}

    # 5. base image triage
    ref["dso-base-image-cve-triage-upgrade"] = {"Dockerfile": P.TRIAGE_DOCKERFILE.replace("FROM python:3.9-bullseye", f"FROM python:3.12-slim-bookworm@{P.D312}")}

    # 6. SBOM
    ref["dso-sbom-generate-attach-gate"] = {WF: '''\
name: build
on: push
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@v4
      - id: build
        uses: docker/build-push-action@v5
        with:
          context: .
          push: false
          tags: registry.acme.test/shop/api:${{ github.sha }}
      - run: syft registry.acme.test/shop/api:${{ github.sha }} -o cyclonedx-json=sbom.cdx.json
      - run: grype sbom:sbom.cdx.json --fail-on high
      - run: docker push registry.acme.test/shop/api:${{ github.sha }}
      - uses: actions/upload-artifact@v4
        with:
          name: sbom
          path: sbom.cdx.json
      - run: cosign attest --yes --type cyclonedx --predicate sbom.cdx.json registry.acme.test/shop/api@${{ steps.build.outputs.digest }}
'''}

    # 7. provenance
    ref["dso-provenance-slsa-build-verify"] = {Q.REL: r'''name: release
on: push
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write
      attestations: write
      packages: write
    outputs:
      digest: ${{ steps.build.outputs.digest }}
    steps:
      - uses: actions/checkout@v4
      - id: build
        uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: registry.acme.test/shop/api:${{ github.sha }}
      - uses: actions/attest-build-provenance@v1
        with:
          subject-name: registry.acme.test/shop/api
          subject-digest: ${{ steps.build.outputs.digest }}
          push-to-registry: true
  deploy:
    needs: build
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - name: Verify provenance
        run: |
          cosign verify-attestation --type slsaprovenance1 \
            --certificate-identity-regexp '^https://github\.com/acme/shop/\.github/workflows/release\.yml@refs/heads/main$' \
            --certificate-oidc-issuer https://token.actions.githubusercontent.com \
            registry.acme.test/shop/api@${{ needs.build.outputs.digest }}
      - run: ./deploy.sh
'''}

    # 8. pins
    ref["dso-pin-actions-and-digests"] = {
        WF: f'''name: ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{Q.S_CO4}  # v4
      - uses: actions/setup-python@{Q.S_SP5}  # v5
      - id: changed
        uses: tj-actions/changed-files@{Q.S_TJ458}  # v45.0.8
      - uses: docker/login-action@{Q.S_DL3}  # v3
      - run: docker build -t registry.acme.test/shop/api:${{{{ github.sha }}}} .
''',
        "Dockerfile": Q.PIN_DOCKERFILE.replace("FROM python:3.12-slim-bookworm", f"FROM python:3.12-slim-bookworm@{P.D312}"),
        ".github/dependabot.yml": "version: 2\nupdates:\n  - package-ecosystem: github-actions\n    directory: \"/\"\n    schedule:\n      interval: weekly\n  - package-ecosystem: docker\n    directory: \"/\"\n    schedule:\n      interval: weekly\n"}

    # 9. dependency confusion
    pub = Q.CONF_WORLD["indexes"][Q.PUB]["packages"]
    internal = Q.CONF_WORLD["indexes"][Q.INT]["packages"]
    ref["dso-dependency-confusion-index-scope"] = {
        "pip.conf": f"[global]\nindex-url = {Q.INT}\n",
        ".npmrc": "registry=https://registry.npmjs.org/\n@acme:registry=https://npm.acme.test/\n",
        "requirements.txt": f"requests==2.31.0 --hash=sha256:{pub['requests']['2.31.0']['sha256']}\nflask==3.0.3 --hash=sha256:{pub['flask']['3.0.3']['sha256']}\n"
                            f"acme-billing-utils==1.4.2 --hash=sha256:{internal['acme-billing-utils']['1.4.2']['sha256']}\n"}

    # 10. typosquats
    ref["dso-typosquat-allowlist-gate"] = {
        "requirements.txt": "requests==2.31.0\npython-dateutil==2.8.2\ncolorama==0.4.6\nflask==3.0.3\npyyaml==6.0.1\n",
        "policy/allowed-packages.txt": "requests\npython-dateutil\ncolorama\nflask\npyyaml\n",
        Q.TYPO_WF_PATH: Q.TYPO_WF.replace("      - run: pip install -r requirements.txt", "      - run: pkgpolicy check requirements.txt policy/allowed-packages.txt\n      - run: pip install -r requirements.txt")}

    # 11. admission policy
    ref["dso-signed-image-admission-policy"] = {"policy/image-policy.yaml": f'''apiVersion: policy.sigstore.dev/v1beta1
kind: ClusterImagePolicy
metadata:
  name: require-signed-shop-images
spec:
  mode: enforce
  images:
    - glob: "registry.acme.test/shop/**"
  authorities:
    - keyless:
        url: https://fulcio.sigstore.dev
        identities:
          - issuer: {Q.GH_ISS}
            subject: {Q.MAIN_ID}
'''}

    # 12. workflow token / PR injection
    ref["dso-workflow-token-pr-injection"] = {WF: r'''name: ci
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - env:
          PR_TITLE: ${{ github.event.pull_request.title }}
        run: echo "Testing PR $PR_TITLE"
      - run: make test
  deploy:
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
    needs: test
    runs-on: ubuntu-latest
    environment: production
    steps:
      - uses: actions/checkout@v4
      - env:
          DEPLOY_TOKEN: ${{ secrets.DEPLOY_TOKEN }}
        run: ./deploy.sh
'''}
    return ref
