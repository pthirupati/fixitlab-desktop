"""Security labs 9-12: TLS configuration, security headers / CSP, least-privilege IAM and file permissions, secrets in git history.

Every lab is graded by running the learner's file through a deterministic model of the target (secops_nginx: an nginx parser, a
TLS handshake model and a CSP evaluator; secops_git: a repository with a secret scanner; the IAM and Unix permission models
below), never by matching text."""

from __future__ import annotations

import json
import re
import textwrap

import yaml

from . import secops_git as G
from . import secops_nginx as N
from .secops_labs import register_lab

SHOP = "shop.acme.test"


def _parse_conf(state: dict):
    return N.parse(state["files"].get("nginx.conf", ""))


# ══ 9. TLS configuration ═════════════════════════════════════════════════════════════════════════════════════════════════

TLS_CONF = '''\
# /etc/nginx/nginx.conf - shop.acme.test (nginx 1.18, OpenSSL 1.1.1)
events {}

http {
    server {
        listen 80;
        server_name shop.acme.test;
        location / {
            proxy_pass http://127.0.0.1:8080;
        }
    }

    server {
        listen 443 ssl;
        server_name shop.acme.test;

        ssl_certificate     /etc/nginx/ssl/leaf.pem;
        ssl_certificate_key /etc/nginx/ssl/leaf.key;

        ssl_protocols TLSv1 TLSv1.1 TLSv1.2;
        ssl_ciphers   HIGH:!aNULL:!MD5;

        location / {
            proxy_pass http://127.0.0.1:8080;
        }
    }
}
'''

TLS_POLICY = '''\
# TLS policy for shop.acme.test (from the security standard)

1. Protocols: TLS 1.2 and TLS 1.3 only. TLS 1.0/1.1 are deprecated (RFC 8996).
2. Ciphers (TLS 1.2): authenticated encryption (AEAD) with forward secrecy (ECDHE) only.
   No RC4, 3DES, NULL, anonymous, EXPORT or static-RSA key exchange.
3. We still serve Android 8 (okhttp) and the python partner client: they speak TLS 1.2 with
   ECDHE-RSA-AES128-GCM-SHA256 and they do NOT fetch missing intermediate certificates.
4. Certificate: valid, covers shop.acme.test, the file must carry the complete chain, the key must match.
5. HSTS: Strict-Transport-Security with max-age of at least 180 days on every HTTPS response,
   including error pages. Plain HTTP only redirects (301) to HTTPS.

Certificate inventory (cat ssl/inventory.txt or: openssl x509 -in <file> -noout -text)
'''

TLS_INVENTORY = "\n".join(
    f"{p:<40} CN={c['cn']:<22} expires {'%04d-%02d-%02d' % c['not_after']}  key={c['key'].rsplit('/', 1)[-1]:<12} {c['chain']}"
    for p, c in N.CERTS.items()) + "\n"


def _tls_ctx(state: dict):
    conf = _parse_conf(state)
    srvs = N.servers(conf)
    https = [s for s in srvs if any(d.name == "listen" and "ssl" in d.args for d in s.block)]
    if len(https) != 1:
        raise ValueError("expected exactly one `listen 443 ssl` server block")
    http = N.http_block(conf)
    tls = N.server_tls([conf, http.block if http else [], https[0].block])
    return conf, srvs, https[0], tls


def _ctx_or_why(state: dict):
    try:
        return _tls_ctx(state), ""
    except (N.ConfError, ValueError) as exc:
        return None, f"nginx.conf: {exc}" + (f" (line {exc.line})" if isinstance(exc, N.ConfError) else "")


ISO_CERT = {"cert": "/etc/nginx/ssl/fullchain.pem", "key": "/etc/nginx/ssl/leaf.key"}
LEGIT = [c for c in N.CLIENTS if c.legit]


def tls_t1(state: dict) -> tuple[bool, str]:
    ctx, why = _ctx_or_why(state)
    if ctx is None:
        return False, why
    _, _, _, tls = ctx
    bad = [p for p in tls["protocols"] if p not in ("TLSv1.2", "TLSv1.3")]
    if bad:
        return False, "ssl_protocols still allows " + ", ".join(bad) + " (nginx 1.18 defaults to TLSv1 TLSv1.1 TLSv1.2 when it is not set)"
    if "TLSv1.3" not in tls["protocols"]:
        return False, "TLS 1.3 is not enabled: add TLSv1.3 to ssl_protocols"
    iso = dict(tls, **ISO_CERT)
    for c in N.CLIENTS:
        if c.name in ("probe-tls1.0", "probe-tls1.1") and N.handshake(iso, c, [SHOP])[0]:
            return False, f"{c.name} still negotiates: {c.why}"
    for c in LEGIT:
        ok, msg, _ = N.handshake(iso, c, [SHOP])
        if not ok:
            return False, f"{c.name} can no longer connect: {msg}"
    if N.handshake(iso, LEGIT[0], [SHOP])[2].get("version") != "1.3":
        return False, "browsers do not negotiate TLS 1.3 yet"
    return True, ""


def tls_t2(state: dict) -> tuple[bool, str]:
    ctx, why = _ctx_or_why(state)
    if ctx is None:
        return False, why
    _, _, _, tls = ctx
    _, unknown = N.expand_ciphers(tls["ciphers"])
    if unknown:
        return False, "ssl_ciphers contains tokens OpenSSL does not know: " + ", ".join(unknown)
    iso = dict(tls, protocols=["TLSv1.2", "TLSv1.3"], **ISO_CERT)
    for c in N.CLIENTS:
        if not c.legit and c.name not in ("probe-tls1.0", "probe-tls1.1") and N.handshake(iso, c, [SHOP])[0]:
            return False, f"{c.name} still negotiates: {c.why}"
    for c in LEGIT:
        ok, msg, _ = N.handshake(iso, c, [SHOP])
        if not ok:
            return False, f"{c.name} can no longer connect with these ciphers: {msg}"
    return True, ""


def _hsts_ok(headers: dict) -> str:
    v = headers.get("strict-transport-security", "")
    m = re.search(r"max-age=(\d+)", v)
    if not m:
        return "no Strict-Transport-Security header"
    if int(m.group(1)) < 15552000:
        return f"HSTS max-age {m.group(1)} is below 180 days (15552000)"
    return ""


def tls_t3(state: dict) -> tuple[bool, str]:
    ctx, why = _ctx_or_why(state)
    if ctx is None:
        return False, why
    conf, srvs, srv, tls = ctx
    prob = N.cert_problem(tls["cert"], tls["key"], [SHOP])
    if prob:
        return False, prob
    if not N.CERTS[tls["cert"]]["complete"]:
        return False, "the certificate file holds only the leaf: android-8 and the python client cannot build the chain (they do not fetch intermediates); use the full chain file"
    for status, path in ((200, "/"), (404, "/missing")):
        bad = _hsts_ok(N.response_headers(conf, srv, path, status))
        if bad:
            return False, f"{bad} on a {status} response" + (" (add `always` so error pages carry it)" if status == 404 else "")
    plain = [s for s in srvs if any(d.name == "listen" and d.args and d.args[0] in ("80", "[::]:80", "0.0.0.0:80") for d in s.block)]
    if not plain:
        return False, "nothing listens on port 80: clients typing http:// get a connection error instead of a redirect"
    ret = [d for d in N.find(plain[0].block, "return") if d.args and d.args[0] in ("301", "308")]
    if not ret or not (len(ret[0].args) > 1 and ret[0].args[1].startswith("https://")):
        return False, "port 80 does not redirect to HTTPS with a 301 (return 301 https://$host$request_uri;)"
    if any(N.find(l.block, "proxy_pass") for l in N.find(plain[0].block, "location")):
        return False, "port 80 still proxies the application in clear text"
    full = dict(tls, protocols=["TLSv1.2", "TLSv1.3"], ciphers="ECDHE+AESGCM")
    for c in LEGIT:
        ok, msg, _ = N.handshake(full, c, [SHOP])
        if not ok:
            return False, f"{c.name} cannot connect: {msg}"
    return True, ""


def tls_collateral(state: dict) -> tuple[bool, str]:
    ctx, why = _ctx_or_why(state)
    if ctx is None:
        return False, why
    conf, srvs, srv, tls = ctx
    if not any(N.find(l.block, "proxy_pass") for l in N.find(srv.block, "location")):
        return False, "the HTTPS server no longer proxies the application (proxy_pass was removed)"
    if not any(d.name == "server_name" and SHOP in d.args for d in srv.block):
        return False, f"the HTTPS server no longer answers for {SHOP}"
    return True, ""


def _need_conf(fn):
    def run(state: dict, args: list):
        try:
            return fn(state, args)
        except N.ConfError as exc:
            return 1, f"nginx: [emerg] {exc} in {N.CONF_PATH}:{exc.line}"
        except ValueError as exc:
            return 1, str(exc)
    return run


def _nginx_t(state: dict, args: list):
    if args[:1] != ["-t"]:
        return 1, "usage: nginx -t   (test the configuration)"
    ok, msg = N.syntax_check(state["files"].get("nginx.conf", ""))
    return (0 if ok else 1), msg


def _testssl(state: dict, args: list):
    conf, srvs, srv, tls = _tls_ctx(state)
    lines = [f"Testing {SHOP}:443 against {len(N.CLIENTS)} client profiles (certificate {tls['cert']})", ""]
    bad_open = bad_closed = 0
    for c in N.CLIENTS:
        ok, msg, _ = N.handshake(tls, c, [SHOP])
        if c.legit:
            bad_closed += not ok
            lines.append(f"  {c.name:<38} {'OK    ' if ok else 'FAILS '} {msg}")
        else:
            bad_open += ok
            lines.append(f"  {c.name:<38} {'OPEN  ' if ok else 'closed'} {('NOT OK: ' + c.why) if ok else msg}")
    lines += ["", f"{bad_closed} legitimate client(s) cannot connect; {bad_open} insecure probe(s) still succeed."]
    return 0, "\n".join(lines)


def _s_client(state: dict, args: list):
    conf, srvs, srv, tls = _tls_ctx(state)
    versions, ciphers = list(N.VERSIONS), list(N.C) + N.TLS13_SUITES
    for i, a in enumerate(args):
        if a in ("-tls1", "-tls1_1", "-tls1_2", "-tls1_3"):
            versions = [{"-tls1": "1.0", "-tls1_1": "1.1", "-tls1_2": "1.2", "-tls1_3": "1.3"}[a]]
        if a == "-cipher" and i + 1 < len(args):
            ciphers = [c for c in args[i + 1].split(":") if c in N.C]
            if not ciphers:
                return 1, "openssl: no cipher match for " + args[i + 1]
    client = N.Client("s_client", versions, ciphers, needs_full_chain=False)
    ok, msg, d = N.handshake(tls, client, [SHOP])
    if not ok:
        return 1, f"CONNECTED(00000003)\nerror: {msg}\n---\nno peer certificate available\nNew, (NONE), Cipher is (NONE)"
    cert = N.CERTS[tls["cert"]]
    return 0, (f"CONNECTED(00000003)\ndepth=0 CN = {cert['cn']}\n---\nCertificate chain: {cert['chain']}\n---\n"
               f"New, TLSv{d['version']}, Cipher is {d['cipher']}\nProtocol  : TLSv{d['version']}\nVerification: OK")


def _curl(state: dict, args: list):
    url = next((a for a in args if a.startswith("http")), "")
    if not url:
        return 2, "usage: curl -I <http(s)://shop.acme.test/path>"
    from urllib.parse import urlsplit
    u = urlsplit(url)
    conf = _parse_conf(state)
    https = u.scheme == "https"
    srv = next((s for s in N.servers(conf) if any(d.name == "listen" and d.args and (
        (https and "ssl" in d.args) or (not https and d.args[0] in ("80", "[::]:80", "0.0.0.0:80"))) for d in s.block)), None)
    if srv is None:
        return 7, f"curl: (7) Failed to connect to {u.hostname} port {443 if https else 80}: Connection refused"
    path = u.path or "/"
    ret = [d for d in N.find(srv.block, "return")]
    if ret and ret[0].args and ret[0].args[0] in ("301", "302", "307", "308"):
        loc = ret[0].args[1].replace("$host", u.hostname or SHOP).replace("$request_uri", path + (("?" + u.query) if u.query else "")) if len(ret[0].args) > 1 else ""
        return 0, f"HTTP/1.1 {ret[0].args[0]} Moved\nLocation: {loc}\nServer: nginx"
    status = 404 if path.startswith("/missing") else 200
    h = N.response_headers(conf, srv, path, status)
    lines = [f"HTTP/1.1 {status} {'Not Found' if status == 404 else 'OK'}", "Server: nginx" + ("/1.18.0" if N.server_tokens_on(conf, srv) else "")]
    lines += [f"{k}: {v}" for k, v in h.items()]
    return 0, "\n".join(lines)


def _x509(state: dict, args: list):
    path = next((args[i + 1] for i, a in enumerate(args) if a == "-in" and i + 1 < len(args)), "")
    c = N.CERTS.get(path)
    if not c:
        return 1, f"Could not open file or uri for loading certificate from {path}"
    return 0, (f"subject=CN = {c['cn']}\nissuer=CN = {c['issuer']}\nnotAfter={'%04d-%02d-%02d' % c['not_after']}\n"
               f"X509v3 Subject Alternative Name: {', '.join('DNS:' + n for n in c['san'])}\nchain in file: {c['chain']}\nprivate key pair: {c['key']}")


def _openssl(state: dict, args: list):
    if args[:1] == ["s_client"]:
        return _need_conf(_s_client)(state, args[1:])
    if args[:1] == ["x509"]:
        return _x509(state, args[1:])
    return 1, "usage: openssl s_client -connect shop.acme.test:443 [-tls1|-tls1_1|-tls1_2|-tls1_3] [-cipher NAME] | openssl x509 -in <pem> -noout"


def register_tls() -> None:
    register_lab(
        "sec-tls-config-hardening", tech="security", title="shop.acme.test: harden the TLS configuration without breaking clients",
        ticket=("The external scan grades shop.acme.test 'C': TLS 1.0/1.1 are on, 3DES is still negotiable, the certificate file has no "
                "intermediate (the python partner client fails), and there is no HSTS. Fix nginx.conf to the policy in policy.md, "
                "keep Android 8 and the python client working, and make plain HTTP only redirect."),
        files={"nginx.conf": TLS_CONF, "policy.md": TLS_POLICY, "ssl/inventory.txt": TLS_INVENTORY}, readonly=("policy.md", "ssl/inventory.txt"),
        tasks=[
            ("t1", "Only TLS 1.2 and 1.3 are enabled: TLS 1.0 and 1.1 clients are refused and browsers negotiate TLS 1.3",
             "ssl_protocols TLSv1.2 TLSv1.3;  (nginx 1.18 defaults to TLSv1 TLSv1.1 TLSv1.2 when the directive is missing)", tls_t1),
            ("t2", "Only AEAD + forward-secret ciphers remain (no 3DES, RC4, NULL, anonymous, EXPORT or static RSA) and Android 8 still connects",
             "ssl_ciphers 'ECDHE+AESGCM:ECDHE+CHACHA20'; the certificate is RSA, so keep ECDHE-RSA suites. HIGH still contains 3DES in OpenSSL 1.1.1.", tls_t2),
            ("t3", "A valid certificate with the full chain, HSTS (max-age >= 180 days, also on errors) and an HTTP-to-HTTPS redirect",
             "ssl_certificate must be the fullchain file whose key matches; add_header Strict-Transport-Security \"max-age=31536000\" always; and return 301 https://$host$request_uri; on port 80.", tls_t3),
        ],
        constraints=[tls_collateral],
        limits=["A model of nginx 1.18 and OpenSSL 1.1.1 cipher-string handling for 16 cipher names, 4 legitimate clients and 7 insecure probes; it is not a real handshake and does not test every cipher a scanner would.",
                "The certificates are synthetic records (names, SANs, expiry, chain, key pair); nothing is signed and no private key exists.",
                "The probe list is the one `testssl` prints: the grader uses the same probes, so passing means those protocols and ciphers are closed, not that no other weakness exists."],
        commands={"nginx": (_nginx_t, "nginx -t   test the configuration"), "testssl": (_need_conf(_testssl), "probe every client profile against the config"),
                  "openssl": (_openssl, "openssl s_client -connect host:443 [-tls1_1] [-cipher X] | openssl x509 -in <pem>"),
                  "curl": (_need_conf(_curl), "curl -I http(s)://shop.acme.test/path")},
        toolbar=(("nginx -t", "nginx -t"), ("testssl", "testssl"), ("curl -I http", "curl -I http://shop.acme.test/"), ("curl -I https", "curl -I https://shop.acme.test/")),
        open_file="nginx.conf", grading="Graded by the TLS handshake model: protocol and cipher probes must fail, legitimate clients must connect, certificate/HSTS/redirect are evaluated from the file.")


# ══ 10. Security headers and CSP ═════════════════════════════════════════════════════════════════════════════════════════

CSP_CONF = '''\
# /etc/nginx/nginx.conf - security headers for shop.acme.test
events {}

http {
    server_tokens on;

    server {
        listen 443 ssl;
        server_name shop.acme.test;
        ssl_certificate     /etc/nginx/ssl/fullchain.pem;
        ssl_certificate_key /etc/nginx/ssl/leaf.key;

        add_header X-Frame-Options SAMEORIGIN;
        add_header Content-Security-Policy "default-src * 'unsafe-inline' 'unsafe-eval'; img-src * data:";

        location / {
            proxy_pass http://127.0.0.1:8080;
        }

        location /api/ {
            proxy_pass http://127.0.0.1:9000;
            add_header Cache-Control "no-store";
        }
    }
}
'''

CSP_PAGE = '''\
<!doctype html>
<html>
<head>
  <style nonce="r4nd0mN0nc3">body{margin:0}</style>
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter">
  <link rel="icon" href="data:image/png;base64,AAAA">
</head>
<body>
  <img src="https://images.acme-cdn.com/logo.png">
  <canvas id="chart"></canvas>
  <script nonce="r4nd0mN0nc3">window.__BOOT__ = {cart: 3};</script>
  <script src="/static/app.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4/dist/chart.umd.js"></script>
  <!-- app.js calls https://api.acme.test/v1/cart with fetch() and loads fonts from fonts.gstatic.com -->
</body>
</html>
'''

CSP_POLICY = '''\
# Header policy for shop.acme.test

- A Content-Security-Policy that stops injected script (inline script, event-handler attributes, javascript: URLs, eval,
  scripts or fetches to other hosts) while the page in page.html keeps working: the nonce'd inline script and style, /static/app.js,
  the chart library from cdn.jsdelivr.net, Google Fonts, our images and the API at api.acme.test.
- Defence in depth: no plug-ins (object-src), no <base> hijack (base-uri), forms only to us (form-action), no framing (frame-ancestors).
- Also on every response, error pages and /api/ included: X-Content-Type-Options: nosniff, a Referrer-Policy, a Permissions-Policy
  that turns camera, microphone and geolocation off, no nginx version in the Server header, and session cookies marked
  Secure, HttpOnly and SameSite.
- nginx gotcha: add_header in a `location` replaces ALL add_header lines of the server block for that location, and without
  the `always` flag nginx does not send the header on error responses.
'''

REFERRER_OK = {"no-referrer", "same-origin", "strict-origin", "strict-origin-when-cross-origin"}


def _csp_ctx(state: dict):
    conf = _parse_conf(state)
    srvs = [s for s in N.servers(conf) if any(d.name == "listen" and "ssl" in d.args for d in s.block)]
    if len(srvs) != 1:
        raise ValueError("expected exactly one `listen 443 ssl` server block")
    return conf, srvs[0]


def _csp_of(conf, srv, path="/", status=200):
    v = N.response_headers(conf, srv, path, status).get("content-security-policy")
    return (N.parse_csp(v) if v else None), v


def _try(state, fn):
    try:
        return fn(*_csp_ctx(state))
    except (N.ConfError, ValueError) as exc:
        return False, f"nginx.conf: {exc}" + (f" (line {exc.line})" if isinstance(exc, N.ConfError) else "")


def csp_t1(state: dict) -> tuple[bool, str]:
    def go(conf, srv):
        csp, raw = _csp_of(conf, srv)
        if csp is None:
            return False, "no Content-Security-Policy header is sent on /"
        for label, kw in _legit_loads():
            if not N.csp_allows(csp, page=N.PAGE, **kw):
                return False, f"the policy blocks something the page needs: {label}"
        for label, group, kw in N.ATTACK_LOADS:
            if group in ("script", "handler") and N.csp_allows(csp, page=N.PAGE, **kw):
                return False, f"the policy lets this through: {label}"
        return True, ""
    return _try(state, go)


def csp_t2(state: dict) -> tuple[bool, str]:
    def go(conf, srv):
        csp, raw = _csp_of(conf, srv)
        if csp is None:
            return False, "no Content-Security-Policy header is sent on /"
        for label, group, kw in N.ATTACK_LOADS:
            if group == "defence" and N.csp_allows(csp, page=N.PAGE, **kw):
                return False, f"the policy lets this through: {label}"
        script = csp.get("script-src", csp.get("default-src", []))
        bad = [s for s in script if s.lower() in ("'unsafe-inline'", "'unsafe-eval'", "*", "https:", "http:", "data:")]
        if bad:
            return False, "script-src still contains " + ", ".join(bad)
        for label, kw in _legit_loads():
            if not N.csp_allows(csp, page=N.PAGE, **kw):
                return False, f"the policy blocks something the page needs: {label}"
        return True, ""
    return _try(state, go)


def csp_t3(state: dict) -> tuple[bool, str]:
    def go(conf, srv):
        if N.server_tokens_on(conf, srv):
            return False, "server_tokens is on: the Server header reveals the nginx version (server_tokens off;)"
        base_csp, _ = _csp_of(conf, srv)
        for path, status in (("/", 200), ("/api/cart", 200), ("/missing", 404)):
            h = N.response_headers(conf, srv, path, status)
            where = f"{path} ({status})"
            if h.get("x-content-type-options", "").lower() != "nosniff":
                return False, f"X-Content-Type-Options: nosniff is missing on {where}"
            if h.get("referrer-policy", "").lower() not in REFERRER_OK:
                return False, f"Referrer-Policy is missing or too permissive on {where}"
            pp = h.get("permissions-policy", "").replace(" ", "")
            if not all(f"{f}=()" in pp for f in ("camera", "microphone", "geolocation")):
                return False, f"Permissions-Policy must disable camera, microphone and geolocation on {where}"
            if "content-security-policy" not in h:
                return False, f"the Content-Security-Policy header is missing on {where}" + (
                    " (nginx drops server-level add_header lines in a location that sets its own)" if path == "/api/cart" else
                    " (add the `always` flag so it is sent on errors)")
        flags = N.cookie_flags(conf, srv, "/").lower()
        flags_api = N.cookie_flags(conf, srv, "/api/cart").lower()
        for f in (flags, flags_api):
            if not ("secure" in f and "httponly" in f and "samesite=" in f):
                return False, "session cookies need `proxy_cookie_flags ~ Secure HttpOnly SameSite=Lax;` (also covering /api/)"
        return True, ""
    return _try(state, go)


def csp_collateral(state: dict) -> tuple[bool, str]:
    def go(conf, srv):
        locs = {l.args[-1]: l for l in N.find(srv.block, "location")}
        if "/" not in locs or not N.find(locs["/"].block, "proxy_pass") or "/api/" not in locs or not N.find(locs["/api/"].block, "proxy_pass"):
            return False, "a proxied location was removed (the app and the API must still be served)"
        if not N.find(srv.block, "ssl_certificate"):
            return False, "the TLS certificate directives were removed"
        h = N.response_headers(conf, srv, "/api/cart", 200)
        if "no-store" not in h.get("cache-control", ""):
            return False, "the API's Cache-Control: no-store header was dropped (a location-level header must be kept)"
        return True, ""
    return _try(state, go)


def _legit_loads():
    return N.LEGIT_LOADS + [
        ("data: icon", dict(kind="img", url="data:image/png;base64,AAAA")),
        ("first-party image", dict(kind="img", url="https://shop.acme.test/img/logo.png")),
    ]


def _csp_eval(state: dict, args: list):
    conf, srv = _csp_ctx(state)
    csp, raw = _csp_of(conf, srv)
    lines = ["Content-Security-Policy on /: " + (raw or "(none)"), "", "The page must keep working:"]
    for label, kw in _legit_loads():
        ok = N.csp_allows(csp, page=N.PAGE, **kw)
        lines.append(f"  {'allowed' if ok else 'BLOCKED'}  {label}")
    lines += ["", "Injected content must be blocked:"]
    for label, _g, kw in N.ATTACK_LOADS:
        ok = N.csp_allows(csp, page=N.PAGE, **kw)
        lines.append(f"  {'LOADS  ' if ok else 'blocked'}  {label}")
    return 0, "\n".join(lines)


def _csp_hash(state: dict, args: list):
    return 0, ("sha256 source expressions for the inline blocks in page.html:\n"
               f"  <script>: {N.sha256_source(N.BOOT_JS)}\n  <style>:  {N.sha256_source(N.BOOT_CSS)}\n"
               f"or use the nonce attribute value: 'nonce-{N.NONCE}' (the app puts a fresh nonce in each response; this lab fixes it)")


def register_csp() -> None:
    register_lab(
        "sec-csp-security-headers", tech="security", title="shop.acme.test: a CSP that blocks injection and the other security headers",
        ticket=("A reflected-XSS finding shows the site sends `default-src * 'unsafe-inline' 'unsafe-eval'`, which blocks nothing. Write a "
                "real Content-Security-Policy that keeps the page working, add the defence-in-depth directives and the other "
                "security headers, and mind nginx's add_header inheritance: the /api/ location currently drops every server-level header."),
        files={"nginx.conf": CSP_CONF, "page.html": CSP_PAGE, "policy.md": CSP_POLICY}, readonly=("page.html", "policy.md"),
        tasks=[
            ("t1", "The CSP lets the whole page work (nonce'd inline, self, the chart CDN, fonts, images, API) and blocks injected script, handlers, javascript:, eval and attacker hosts",
             "script-src 'self' 'nonce-r4nd0mN0nc3' https://cdn.jsdelivr.net; style-src 'self' 'nonce-...' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; connect-src 'self' https://api.acme.test; img-src 'self' data: https://images.acme-cdn.com. Remove the wildcard default-src and the unsafe-* keywords.", csp_t1),
            ("t2", "Defence in depth: object-src, base-uri, form-action and frame-ancestors are locked down and script-src has no unsafe-*",
             "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'. These directives do NOT fall back to default-src (except object-src).", csp_t2),
            ("t3", "nosniff, Referrer-Policy, Permissions-Policy and the CSP are sent on /, /api/ and 404 responses; server_tokens off; session cookies are Secure, HttpOnly, SameSite",
             "Use `always`; repeat the headers inside location /api/ (or put them in an include file) because a location with its own add_header drops the server-level ones; proxy_cookie_flags ~ Secure HttpOnly SameSite=Lax;", csp_t3),
        ],
        constraints=[csp_collateral],
        limits=["A model of nginx's directive grammar, add_header inheritance and the CSP matching rules (fallback, host/scheme/self sources, nonce, sha256, unsafe-inline ignored when a nonce or hash is present); it is not a browser, so strict-dynamic, report-only and Trusted Types are not modelled.",
                "The nonce is fixed for the lab (a real app generates a new one per response); a static nonce is not secure in production.",
                "Referrer-Policy and Permissions-Policy values are checked against a fixed acceptable set."],
        commands={"nginx": (_nginx_t, "nginx -t   test the configuration"), "curl": (_need_conf(_curl), "curl -I https://shop.acme.test/[path]  (try /api/cart and /missing)"),
                  "csp-eval": (_need_conf(_csp_eval), "evaluate the CSP against the page's resources and the injection attempts"),
                  "csp-hash": (_csp_hash, "print sha256 sources for the inline script and style")},
        toolbar=(("nginx -t", "nginx -t"), ("csp-eval", "csp-eval"), ("curl /", "curl -I https://shop.acme.test/"), ("curl /api/cart", "curl -I https://shop.acme.test/api/cart"), ("curl /missing", "curl -I https://shop.acme.test/missing")),
        open_file="nginx.conf", grading="Graded by evaluating the effective headers per path and the CSP against the page's legitimate loads and modelled injection attempts.")


# ══ 11. Least-privilege IAM, trust policy and file permissions ═══════════════════════════════════════════════════════════

IAM_POLICY = '''\
{
  "Version": "2012-10-17",
  "Statement": [
    {"Sid": "Storage", "Effect": "Allow", "Action": ["s3:*", "dynamodb:*", "logs:*"], "Resource": "*"},
    {"Sid": "Misc", "Effect": "Allow", "Action": ["iam:PassRole", "iam:CreateAccessKey", "kms:*"], "Resource": "*"}
  ]
}
'''

IAM_TRUST = '''\
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Principal": {"AWS": "*"}, "Action": "sts:AssumeRole"}
  ]
}
'''

PERMS = '''\
# path                      mode  owner:group     (edit modes and owners; `perms audit` shows who can do what)
/etc/app/config.env         0666  root:root
/etc/app/db.key             0644  app:app
/var/lib/app/data           0777  app:app
/var/log/app                0777  root:root
/opt/app/bin/run.sh         0777  app:app
/etc/cron.d/app-backup      0666  app:app
'''

IAM_README = '''\
# orders-service: what it legitimately does (the access matrix)

Runs as role `orders-service` (account 111122223333) on ECS, as the Unix user `app`.

AWS:
- reads and writes report files under s3://acme-reports/exports/   (GetObject, PutObject; ListBucket with prefix exports/)
- reads and writes the DynamoDB table `orders` in eu-west-1        (GetItem, PutItem, Query, UpdateItem)
- writes logs to the log group /app/orders                         (CreateLogStream, PutLogEvents)
- decrypts with the KMS key 1234abcd (S3 SSE-KMS and DynamoDB)     (Decrypt, GenerateDataKey)
It never deletes objects or tables, never touches other buckets or tables (acme-hr-data, `users`), never manages IAM or other
roles, never starts instances.

Who may assume the role: only the ECS service (ecs-tasks.amazonaws.com) - not "any AWS principal", not another account,
not a human IAM user in our own account.

On the host (Unix users): app runs the service; backup runs the nightly backup (group `backup`); www-data is the web server
and must see none of the secrets.
- app reads /etc/app/config.env and /etc/app/db.key, writes /var/lib/app/data and /var/log/app, executes /opt/app/bin/run.sh
- backup lists and reads /var/lib/app/data (read-only)
- nobody but root changes the program (run.sh) or the cron job (/etc/cron.d/app-backup)
'''

ACCT = "111122223333"
IAM_REQUESTS = {
    "legit": [
        ("s3:GetObject", "arn:aws:s3:::acme-reports/exports/q3.csv", {}), ("s3:PutObject", "arn:aws:s3:::acme-reports/exports/new.csv", {}),
        ("s3:ListBucket", "arn:aws:s3:::acme-reports", {"s3:prefix": "exports/"}),
        ("dynamodb:GetItem", f"arn:aws:dynamodb:eu-west-1:{ACCT}:table/orders", {}), ("dynamodb:PutItem", f"arn:aws:dynamodb:eu-west-1:{ACCT}:table/orders", {}),
        ("dynamodb:Query", f"arn:aws:dynamodb:eu-west-1:{ACCT}:table/orders/index/by-customer", {}),
        ("dynamodb:UpdateItem", f"arn:aws:dynamodb:eu-west-1:{ACCT}:table/orders", {}),
        ("logs:CreateLogStream", f"arn:aws:logs:eu-west-1:{ACCT}:log-group:/app/orders:log-stream:i-1", {}),
        ("logs:PutLogEvents", f"arn:aws:logs:eu-west-1:{ACCT}:log-group:/app/orders:log-stream:i-1", {}),
        ("kms:Decrypt", f"arn:aws:kms:eu-west-1:{ACCT}:key/1234abcd", {}), ("kms:GenerateDataKey", f"arn:aws:kms:eu-west-1:{ACCT}:key/1234abcd", {}),
    ],
    "attack": [
        ("s3:DeleteObject", "arn:aws:s3:::acme-reports/exports/q3.csv", {}, "delete reports"),
        ("s3:GetObject", "arn:aws:s3:::acme-hr-data/payroll.csv", {}, "read another bucket"),
        ("s3:PutBucketPolicy", "arn:aws:s3:::acme-reports", {}, "rewrite the bucket policy"),
        ("s3:GetObject", "arn:aws:s3:::acme-reports/hr/secret.csv", {}, "read outside the exports/ prefix"),
        ("s3:ListBucket", "arn:aws:s3:::acme-hr-data", {"s3:prefix": ""}, "list another bucket"),
        ("dynamodb:DeleteTable", f"arn:aws:dynamodb:eu-west-1:{ACCT}:table/orders", {}, "drop the orders table"),
        ("dynamodb:Scan", f"arn:aws:dynamodb:eu-west-1:{ACCT}:table/users", {}, "scan the users table"),
        ("iam:PassRole", f"arn:aws:iam::{ACCT}:role/admin", {}, "pass an admin role (privilege escalation)"),
        ("iam:CreateAccessKey", f"arn:aws:iam::{ACCT}:user/admin", {}, "mint a long-lived key"),
        ("sts:AssumeRole", f"arn:aws:iam::{ACCT}:role/admin", {}, "assume the admin role"),
        ("ec2:RunInstances", "*", {}, "start instances (crypto-mining)"),
        ("kms:Decrypt", f"arn:aws:kms:eu-west-1:{ACCT}:key/other-team", {}, "decrypt with another team's key"),
        ("kms:ScheduleKeyDeletion", f"arn:aws:kms:eu-west-1:{ACCT}:key/1234abcd", {}, "schedule deletion of our key"),
        ("logs:DeleteLogGroup", f"arn:aws:logs:eu-west-1:{ACCT}:log-group:/app/orders", {}, "delete the audit trail"),
    ],
}
TRUST_REQUESTS = {
    "legit": [({"Service": "ecs-tasks.amazonaws.com"}, {}, "the ECS service")],
    "attack": [({"AWS": "*"}, {}, "any anonymous AWS principal"),
               ({"AWS": "arn:aws:iam::999988887777:root"}, {}, "another AWS account"),
               ({"AWS": f"arn:aws:iam::{ACCT}:user/intern"}, {}, "a human IAM user in our own account"),
               ({"AWS": f"arn:aws:iam::{ACCT}:root"}, {}, "any principal in our account"),
               ({"Service": "ec2.amazonaws.com"}, {}, "EC2 instances")],
}


def _json(state: dict, path: str):
    try:
        doc = json.loads(state["files"].get(path, ""))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc.msg} at line {exc.lineno} column {exc.colno}")
    if not isinstance(doc, dict) or not isinstance(doc.get("Statement"), (list, dict)):
        raise ValueError(f"{path}: a policy document needs a Statement list")
    if doc.get("Version") != "2012-10-17":
        raise ValueError(f"{path}: set \"Version\": \"2012-10-17\" (without it policy variables and conditions are not evaluated)")
    stmts = doc["Statement"] if isinstance(doc["Statement"], list) else [doc["Statement"]]
    for s in stmts:
        if s.get("Effect") not in ("Allow", "Deny"):
            raise ValueError(f"{path}: every statement needs Effect Allow or Deny")
    return stmts


def _as_list(v):
    return v if isinstance(v, list) else ([] if v is None else [v])


def _glob(pattern: str, value: str, ci: bool = False) -> bool:
    rx = "^" + re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$"
    return bool(re.match(rx, value, re.I if ci else 0))


def _cond_ok(cond: dict, ctx: dict) -> bool:
    for op, kv in (cond or {}).items():
        for key, want in kv.items():
            have = ctx.get(key)
            wants = [str(w) for w in _as_list(want)]
            if op == "StringEquals":
                ok = have is not None and str(have) in wants
            elif op == "StringLike":
                ok = have is not None and any(_glob(w, str(have)) for w in wants)
            elif op == "Bool":
                ok = str(have).lower() in [w.lower() for w in wants]
            else:
                return False
            if not ok:
                return False
    return True


def iam_eval(stmts: list, action: str, resource: str, ctx: dict) -> str:
    allowed = False
    for s in stmts:
        if not any(_glob(a, action, True) for a in _as_list(s.get("Action"))):
            continue
        if not any(_glob(r, resource) for r in _as_list(s.get("Resource"))):
            continue
        if not _cond_ok(s.get("Condition"), ctx):
            continue
        if s["Effect"] == "Deny":
            return "explicit deny"
        allowed = True
    return "allow" if allowed else "implicit deny"


def trust_eval(stmts: list, principal: dict, ctx: dict) -> str:
    allowed = False
    for s in stmts:
        if not any(_glob(a, "sts:AssumeRole", True) for a in _as_list(s.get("Action"))):
            continue
        pr = s.get("Principal")
        hit = False
        if pr == "*":
            hit = True
        elif isinstance(pr, dict):
            for kind, vals in pr.items():
                have = principal.get(kind)
                if have is None:
                    continue
                for v in _as_list(vals):
                    if v == "*" and kind == "AWS":
                        hit = True
                    elif v == have:
                        hit = True
                    elif kind == "AWS" and v.endswith(":root") and v.split(":")[4] == have.split(":")[4]:
                        hit = True  # an account root principal delegates to every principal of that account
        if hit and _cond_ok(s.get("Condition"), ctx):
            if s["Effect"] == "Deny":
                return "explicit deny"
            allowed = True
    return "allow" if allowed else "implicit deny"


def iam_t1(state: dict) -> tuple[bool, str]:
    try:
        stmts = _json(state, "policy.json")
    except ValueError as exc:
        return False, str(exc)
    for action, res, ctx, *_ in IAM_REQUESTS["attack"]:
        if iam_eval(stmts, action, res, ctx) == "allow":
            return False, f"still allowed: {action} on {res} ({_[0]})"
    for action, res, ctx in IAM_REQUESTS["legit"]:
        if iam_eval(stmts, action, res, ctx) != "allow":
            return False, f"the service can no longer do what it needs: {action} on {res}"
    return True, ""


def iam_t2(state: dict) -> tuple[bool, str]:
    try:
        stmts = _json(state, "trust-policy.json")
    except ValueError as exc:
        return False, str(exc)
    for pr, ctx, why in TRUST_REQUESTS["attack"]:
        if trust_eval(stmts, pr, ctx) == "allow":
            return False, f"the role can still be assumed by {why}"
    for pr, ctx, why in TRUST_REQUESTS["legit"]:
        if trust_eval(stmts, pr, ctx) != "allow":
            return False, f"{why} can no longer assume the role"
    return True, ""


USERS = {"root": {"groups": ["root"]}, "app": {"groups": ["app"]}, "backup": {"groups": ["backup"]}, "www-data": {"groups": ["www-data"]}}
PERM_PATHS = ["/etc/app/config.env", "/etc/app/db.key", "/var/lib/app/data", "/var/log/app", "/opt/app/bin/run.sh", "/etc/cron.d/app-backup"]
PERM_REQUESTS = {
    "legit": [("app", "/etc/app/config.env", "r"), ("app", "/etc/app/db.key", "r"), ("app", "/var/lib/app/data", "w"), ("app", "/var/lib/app/data", "x"),
              ("app", "/var/log/app", "w"), ("app", "/opt/app/bin/run.sh", "x"), ("backup", "/var/lib/app/data", "r"), ("backup", "/var/lib/app/data", "x")],
    "attack": [("www-data", "/etc/app/config.env", "r", "the web server reads the app config"), ("www-data", "/etc/app/db.key", "r", "the web server reads the database key"),
               ("www-data", "/var/lib/app/data", "w", "the web server writes application data"), ("www-data", "/var/log/app", "w", "the web server forges application logs"),
               ("www-data", "/opt/app/bin/run.sh", "w", "the web server edits the program"), ("www-data", "/etc/cron.d/app-backup", "w", "the web server edits a root cron job"),
               ("app", "/opt/app/bin/run.sh", "w", "the service can rewrite its own program"), ("app", "/etc/cron.d/app-backup", "w", "the service edits a cron job that root runs"),
               ("backup", "/var/lib/app/data", "w", "the backup account can modify live data"), ("backup", "/etc/app/db.key", "r", "the backup account reads the database key"),
               ("www-data", "/var/lib/app/data", "r", "the web server reads application data")],
}


def parse_perms(text: str) -> dict:
    out = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 3 or ":" not in parts[2]:
            raise ValueError(f"perms.manifest line {n}: expected `<path> <mode> <owner>:<group>`")
        path, mode, og = parts
        if not re.fullmatch(r"[0-7]{3,4}", mode):
            raise ValueError(f"perms.manifest line {n}: mode {mode!r} is not an octal mode such as 0640")
        owner, group = og.split(":", 1)
        if path not in PERM_PATHS:
            raise ValueError(f"perms.manifest line {n}: {path} is not one of the audited paths")
        out[path] = (int(mode, 8) & 0o7777, owner, group)
    missing = [p for p in PERM_PATHS if p not in out]
    if missing:
        raise ValueError("perms.manifest is missing: " + ", ".join(missing))
    return out


def can(perms: dict, user: str, path: str, bit: str) -> bool:
    mode, owner, group = perms[path]
    if user == "root":
        return True
    shift = 6 if user == owner else 3 if group in USERS.get(user, {}).get("groups", []) else 0
    return bool((mode >> shift) & {"r": 4, "w": 2, "x": 1}[bit])


def iam_t3(state: dict) -> tuple[bool, str]:
    try:
        perms = parse_perms(state["files"].get("perms.manifest", ""))
    except ValueError as exc:
        return False, str(exc)
    for user, path, bit, why in PERM_REQUESTS["attack"]:
        if can(perms, user, path, bit):
            return False, f"still possible: {why} ({user} can {bit} {path})"
    for user, path, bit in PERM_REQUESTS["legit"]:
        if not can(perms, user, path, bit):
            return False, f"{user} can no longer {bit} {path}, which the service needs"
    return True, ""


def iam_collateral(state: dict) -> tuple[bool, str]:
    for p in ("policy.json", "trust-policy.json"):
        try:
            _json(state, p)
        except ValueError as exc:
            return False, str(exc)
    try:
        stmts = _json(state, "policy.json")
    except ValueError as exc:
        return False, str(exc)
    if any(s["Effect"] == "Deny" and "*" in _as_list(s.get("Action")) and "*" in _as_list(s.get("Resource")) for s in stmts):
        return False, "a blanket Deny * on * would lock the service out"
    return True, ""


def _iam_simulate(state: dict, args: list):
    action = res = ""
    ctx: dict = {}
    for i, a in enumerate(args):
        if a == "--action" and i + 1 < len(args):
            action = args[i + 1]
        if a == "--resource" and i + 1 < len(args):
            res = args[i + 1]
        if a == "--context" and i + 1 < len(args) and "=" in args[i + 1]:
            k, _, v = args[i + 1].partition("=")
            ctx[k] = v
    if not action or not res:
        return 2, "usage: iam simulate --action s3:GetObject --resource arn:aws:s3:::bucket/key [--context s3:prefix=exports/]"
    try:
        stmts = _json(state, "policy.json")
    except ValueError as exc:
        return 1, str(exc)
    return 0, f"{action} on {res}: {iam_eval(stmts, action, res, ctx)}"


def _iam_trust(state: dict, args: list):
    if len(args) < 2 or args[0] not in ("--service", "--arn"):
        return 2, "usage: iam trust-test --service ecs-tasks.amazonaws.com | --arn arn:aws:iam::111122223333:user/intern"
    try:
        stmts = _json(state, "trust-policy.json")
    except ValueError as exc:
        return 1, str(exc)
    pr = {"Service": args[1]} if args[0] == "--service" else {"AWS": args[1]}
    return 0, f"sts:AssumeRole by {args[1]}: {trust_eval(stmts, pr, {})}"


def _iam_cmd(state: dict, args: list):
    if args[:1] == ["simulate"]:
        return _iam_simulate(state, args[1:])
    if args[:1] == ["trust-test"]:
        return _iam_trust(state, args[1:])
    if args[:1] == ["matrix"]:
        try:
            stmts = _json(state, "policy.json")
        except ValueError as exc:
            return 1, str(exc)
        rows = ["Required access (README) against policy.json:"]
        for action, res, ctx in IAM_REQUESTS["legit"]:
            rows.append(f"  {iam_eval(stmts, action, res, ctx):<13} {action} {res}")
        return 0, "\n".join(rows)
    return 2, "usage: iam simulate|trust-test|matrix"


def _perms_cmd(state: dict, args: list):
    try:
        perms = parse_perms(state["files"].get("perms.manifest", ""))
    except ValueError as exc:
        return 1, str(exc)
    if args[:1] == ["audit"]:
        rows = [f"{'path':<26} {'mode':>5} {'owner:group':<12} " + " ".join(f"{u:<9}" for u in ("app", "backup", "www-data"))]
        for p in PERM_PATHS:
            m, o, g = perms[p]
            acc = ["".join(b if can(perms, u, p, b) else "-" for b in "rwx") for u in ("app", "backup", "www-data")]
            rows.append(f"{p:<26} {m:04o} {o + ':' + g:<12} " + " ".join(f"{a:<9}" for a in acc))
        return 0, "\n".join(rows)
    return 2, "usage: perms audit"


def register_iam() -> None:
    register_lab(
        "sec-iam-least-privilege-audit", tech="security", title="orders-service: least-privilege IAM, a tight trust policy and file permissions",
        ticket=("The access review found the orders-service role can do anything in S3, DynamoDB, KMS and IAM, that any AWS principal can "
                "assume it, and that the host's secrets and program files are world-writable. Reduce each to exactly what README.md says the "
                "service needs. Cutting too much breaks the service; cutting too little fails the attack requests the grader replays."),
        files={"policy.json": IAM_POLICY, "trust-policy.json": IAM_TRUST, "perms.manifest": PERMS, "README.md": IAM_README}, readonly=("README.md",),
        tasks=[
            ("t1", "policy.json allows exactly the access matrix (S3 exports/, DynamoDB orders, logs, KMS key 1234abcd) and denies deletes, other buckets/tables, IAM and EC2",
             "Name actions (s3:GetObject, s3:PutObject, ...) and resource ARNs; s3:ListBucket is on the bucket ARN with a StringLike s3:prefix condition; keep iam:* and kms:* out.", iam_t1),
            ("t2", "The trust policy lets only the ECS service assume the role (not any AWS principal, another account, or a user in this account)",
             "Principal {\"Service\": \"ecs-tasks.amazonaws.com\"}. An account-root principal trusts EVERY principal in that account that has permission.", iam_t2),
            ("t3", "perms.manifest: secrets readable only by the service, program files and cron job owned by root, data readable by the backup group, nothing world-writable",
             "e.g. config.env 0640 root:app, db.key 0400 app:app, data 0750 app:backup, log 0750 app:app, run.sh 0755 root:root, cron job 0644 root:root. `perms audit` shows effective access per user.", iam_t3),
        ],
        constraints=[iam_collateral],
        limits=["A model of IAM policy evaluation (explicit deny, allow, implicit deny; wildcards in actions and resources; StringEquals, StringLike and Bool conditions) and of Unix owner/group/other permission bits for four users; it does not model SCPs, permission boundaries, resource policies, ACLs, setuid or capabilities.",
                "The account, ARNs and users are synthetic.",
                "Directory traversal permission on parent directories is not modelled; only the audited path's own mode is checked."],
        commands={"iam": (_iam_cmd, "iam simulate --action A --resource R | iam trust-test --service S | iam matrix"), "perms": (_perms_cmd, "perms audit   effective access per user")},
        toolbar=(("iam matrix", "iam matrix"), ("perms audit", "perms audit")), open_file="policy.json",
        grading="Graded by replaying legitimate and attack requests against the policy, the trust policy and the permission manifest.")


# ══ 12. Secrets in git history ═══════════════════════════════════════════════════════════════════════════════════════════

SECRETS_SETTINGS = G.make_repo()["local"][-1]["files"]["app/settings.py"]
SECRETS_README = '''\
# Incident SEC-2291: credentials found in the orders repository

A scanner found credentials in the repository history. The correct response, in order:
1. Treat them as compromised: rotate/revoke each one (`credential list`, `credential rotate <id>`). Deleting a line from the
   latest commit does not un-leak it.
2. Remove them from history: `git filter-repo` with an expressions file (replace-text) and a path removal, then publish the
   rewritten history (`git push --force`). filter-repo needs --force on a non-fresh clone and removes the `origin` remote.
3. Stop it happening again: no secrets in the working tree (read config from the environment), .env ignored, and a
   pre-commit hook that runs gitleaks, pinned to a released version.

Do not squash or recreate the repository: the other commits must keep their messages and content.
Tools: git log [--oneline] [-S<text>] [-p], git show <sha>, gitleaks detect [--no-git] [--redact], credential list|rotate|revoke,
git filter-repo --replace-text <file> | --path <p> --invert-paths [--force], git remote add origin <url>, git push [--force] origin main
'''
SECRETS_FILES = {
    "app/settings.py": SECRETS_SETTINGS,
    ".env": f"DATABASE_URL={G.DB_URL}\nGITHUB_TOKEN={G.GH_PAT}\n",
    ".gitignore": "__pycache__/\n*.pyc\n",
    ".pre-commit-config.yaml": "repos: []\n",
    "expressions.txt": "# one expression per line for `git filter-repo --replace-text expressions.txt`\n# literal text  ==>  replacement\n# regex:pattern ==> replacement\n",
    "INCIDENT.md": SECRETS_README,
}


def _git(state: dict) -> dict:
    return state["world"]["git"]


def _tail(commits: list[dict]) -> list[dict]:
    return commits


def _git_cmd(state: dict, args: list):
    g = _git(state)
    sub = args[0] if args else ""
    if sub == "log":
        pick = ""
        for i, a in enumerate(args):
            if a.startswith("-S"):
                pick = a[2:] or (args[i + 1] if i + 1 < len(args) else "")
        oneline = "--oneline" in args
        rows = []
        for idx in range(len(g["local"]) - 1, -1, -1):
            c, prev = g["local"][idx], (g["local"][idx - 1] if idx else None)
            if pick:
                count = lambda cm: sum(t.count(pick) for t in cm["files"].values()) if cm else 0  # noqa: E731
                if count(c) == count(prev):
                    continue
            rows.append(f"{c['sha']} {c['msg']}" if oneline else f"commit {c['sha']}\n    {c['msg']}\n")
            if "-p" in args:
                rows[-1] += "\n" + "\n".join(f"  {p}" for p in c["files"])
        return 0, "\n".join(rows) or "(no matching commits)"
    if sub == "show":
        ref = args[1] if len(args) > 1 else ""
        sha_, _, path = ref.partition(":")
        c = next((c for c in g["local"] if c["sha"].startswith(sha_)), None)
        if c is None:
            return 128, f"fatal: bad object {ref}"
        if path:
            return (0, c["files"][path]) if path in c["files"] else (128, f"fatal: path '{path}' does not exist in '{sha_}'")
        return 0, f"commit {c['sha']}\n    {c['msg']}\n\n" + "\n".join(f"--- {p}\n{t}" for p, t in sorted(c["files"].items()))
    if sub == "remote":
        if args[1:2] == ["add"] and len(args) >= 4 and args[2] == "origin":
            g["remote_configured"] = True
            return 0, ""
        return 0, "origin\tgit@github.com:acme/orders.git (push)" if g["remote_configured"] else ""
    if sub == "commit":
        msg = args[args.index("-m") + 1] if "-m" in args and args.index("-m") + 1 < len(args) else "update"
        head = g["local"][-1]["files"]
        keep = ("README.md", "app/main.py", "app/export.py")
        files = {p: state["files"].get(p, t) for p, t in head.items() if p in state["files"] or p in keep}
        ignored = {ln.strip().lstrip("/") for ln in state["files"].get(".gitignore", "").splitlines()}
        for p in (".gitignore", ".pre-commit-config.yaml"):
            if p in state["files"]:
                files[p] = state["files"][p]
        files = {p: t for p, t in files.items() if p in head or p not in ignored}
        if files == head:
            return 1, "nothing to commit, working tree clean"
        c = G.commit(g["local"][-1]["sha"], msg, files)
        g["local"].append(c)
        return 0, f"[main {c['sha']}] {msg}"
    if sub == "push":
        if not g["remote_configured"]:
            return 128, "fatal: 'origin' does not appear to be a git repository\nfatal: Could not read from remote repository."
        force = any(a in ("--force", "-f", "--force-with-lease") or a.startswith("--force-with-lease=") for a in args)
        local, remote = [c["sha"] for c in g["local"]], [c["sha"] for c in g["remote"]]
        if local == remote:
            return 0, "Everything up-to-date"
        if not force and remote[-1] not in local:
            return 1, "! [rejected]        main -> main (non-fast-forward)\nerror: failed to push some refs; the history was rewritten: use --force-with-lease after you have rotated the credentials"
        g["remote"] = [dict(c) for c in g["local"]]
        return 0, f"+ {remote[-1]}...{local[-1]} main -> main (forced update)" if force else f"main -> main"
    if sub == "filter-repo":
        return _filter_repo(state, args[1:])
    return 1, f"git: '{sub}' is not modelled in this lab (log, show, remote, commit, push, filter-repo)"


def _filter_repo(state: dict, args: list):
    g = _git(state)
    force = "--force" in args or "-f" in args
    if not force and not g.get("fresh_clone"):
        return 1, ("Aborting: Refusing to destructively overwrite repo history since\nthis does not look like a fresh clone.\n"
                   "(expected freshly packed repo)\nPlease operate on a fresh clone instead.  If you want to proceed anyway, use --force.")
    rules, drops = [], []
    err = ""
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--replace-text" and i + 1 < len(args):
            path = args[i + 1]
            if path not in state["files"]:
                return 1, f"error: could not open {path}"
            r, e = G.replace_text_rules(state["files"][path])
            rules += r
            err = err or e
            i += 1
        elif a == "--path" and i + 1 < len(args):
            drops.append(args[i + 1])
            i += 1
        i += 1
    if err:
        return 1, "error: " + err
    if not rules and not (drops and "--invert-paths" in args):
        return 1, "usage: git filter-repo --replace-text <file> | --path <p> --invert-paths   (add --force)"
    before = len(g["local"])
    old_head = g["local"][-1]["files"]
    g["local"] = G.rewrite(g["local"], lambda p, t: None if (p in drops and "--invert-paths" in args) else G.apply_rules(rules, t))
    new_head = g["local"][-1]["files"]
    for p in list(state["files"]):
        if p in old_head and p not in new_head:
            del state["files"][p]
        elif p in old_head and state["files"][p] == old_head[p]:
            state["files"][p] = new_head[p]
    g["remote_configured"] = False
    return 0, (f"Parsed {before} commits\nNew history written: {len(g['local'])} commits (empty commits pruned)\n"
               "Completely finished after 1.04 seconds.\nNote: filter-repo removed the 'origin' remote. Re-add it, then push the rewritten history.")


def _gitleaks(state: dict, args: list):
    if args[:1] != ["detect"]:
        return 2, "usage: gitleaks detect [--no-git] [--redact]"
    g = _git(state)
    allow_paths, allow_regex = _gitleaks_allow(state)
    if "--no-git" in args:
        found = [{**f, "commit": "working tree"} for p, t in sorted(state["files"].items()) if p not in ("INCIDENT.md", "expressions.txt")
                 for f in G.scan_text(p, t, allow_paths, allow_regex)]
    else:
        found = G.scan_commits(g["local"], allow_paths, allow_regex)
    if not found:
        return 0, "no leaks found"
    redact = "--redact" in args
    rows = [f"Finding:     {G.redact(f['secret']) if redact else f['secret']}\nRuleID:      {f['rule']}\nFile:        {f['file']}:{f['line']}\nCommit:      {f['commit']}\n" for f in found]
    return 1, "\n".join(rows) + f"\n{len(found)} leaks found"


def _gitleaks_allow(state: dict):
    return [], []


def _credential(state: dict, args: list):
    g = _git(state)
    creds = g["credentials"]
    if args[:1] == ["list"]:
        return 0, "\n".join(f"{k:<12} {v['status']:<8} {v['label']}" for k, v in creds.items())
    if args[:1] in (["rotate"], ["revoke"]) and len(args) == 2:
        cid = args[1]
        if cid not in creds:
            return 1, f"credential: unknown id {cid} (run: credential list)"
        if creds[cid]["status"] != "active":
            return 0, f"{cid} is already {creds[cid]['status']}"
        creds[cid]["status"] = "rotated" if args[0] == "rotate" else "revoked"
        if args[0] == "rotate":
            g["vault"][cid] = f"secret/acme/orders/{cid}"
            return 0, f"{cid}: old credential revoked; a new one is stored in the secret manager at {g['vault'][cid]} (value never printed)"
        return 0, f"{cid}: revoked (no replacement issued; the service needs one before it can authenticate again)"
    return 2, "usage: credential list | credential rotate <id> | credential revoke <id>"


def sec_t1(state: dict) -> tuple[bool, str]:
    left = [k for k, v in _git(state)["credentials"].items() if v["status"] == "active"]
    if left:
        return False, "still active and valid for anyone who copied them: " + ", ".join(left) + " (credential rotate <id>)"
    return True, ""


def _remote_leaks(state: dict) -> list[dict]:
    return G.scan_commits(_git(state)["remote"])


def sec_t2(state: dict) -> tuple[bool, str]:
    ok, why = sec_t1(state)
    if not ok:
        return False, "rotate first, then rewrite history: " + why
    g = _git(state)
    local_leaks = G.scan_commits(g["local"])
    if local_leaks:
        f = local_leaks[0]
        return False, f"your local history still contains {f['rule']} in {f['file']} at {f['commit']} (git filter-repo --replace-text / --path --invert-paths)"
    leaks = _remote_leaks(state)
    if leaks:
        f = leaks[0]
        return False, f"origin still serves {f['rule']} in {f['file']} at {f['commit']}: publish the rewritten history (git remote add origin ..., git push --force origin main)"
    msgs = {c["msg"] for c in g["remote"]}
    lost = [m for m in g["must_keep"] if m not in msgs]
    if lost:
        return False, "history was rewritten too aggressively: lost the commit '" + lost[0] + "'"
    if g["remote"][0]["files"].get("README.md") != g["local"][0]["files"].get("README.md"):
        return False, "local and remote histories differ"
    return True, ""


def sec_t3(state: dict) -> tuple[bool, str]:
    ok, why = sec_t2(state)
    if not ok:
        return False, "finish the history cleanup first: " + why
    files = state["files"]
    found = [f for p, t in files.items() if p not in ("INCIDENT.md", "expressions.txt") for f in G.scan_text(p, t)]
    if found:
        f = found[0]
        return False, f"the working tree still holds a secret ({f['rule']} in {f['file']}:{f['line']}): read it from the environment instead"
    settings = files.get("app/settings.py", "")
    if "DATABASE_URL" not in settings or "os.environ" not in settings:
        return False, "app/settings.py must still read DATABASE_URL from os.environ"
    if re.search(r"://[^\s'\"]+@", settings):
        return False, "app/settings.py still has a connection string literal as a default"
    if not any(re.fullmatch(r"/?\.env", ln.strip()) for ln in files.get(".gitignore", "").splitlines()):
        return False, ".gitignore must ignore .env"
    try:
        doc = yaml.safe_load(files.get(".pre-commit-config.yaml", "")) or {}
    except yaml.YAMLError as exc:
        return False, f".pre-commit-config.yaml is not valid YAML: {exc}"
    hooks = [(r.get("repo", ""), r.get("rev", ""), [h.get("id") for h in r.get("hooks", []) if isinstance(h, dict)]) for r in (doc.get("repos") or []) if isinstance(r, dict)]
    good = [h for h in hooks if "gitleaks" in h[0] and "gitleaks" in h[2]]
    if not good:
        return False, ".pre-commit-config.yaml needs the gitleaks hook (repo https://github.com/gitleaks/gitleaks, hook id gitleaks)"
    if not re.fullmatch(r"v\d+\.\d+\.\d+", str(good[0][1])):
        return False, "pin the gitleaks hook to a released tag (rev: v8.18.4), not a branch or a missing rev"
    return True, ""


def sec_collateral(state: dict) -> tuple[bool, str]:
    g = _git(state)
    if g["local"][-1]["files"].get("app/main.py") != G.make_repo()["local"][-1]["files"]["app/main.py"]:
        return False, "application code in history was altered"
    if len(g["local"]) < 4:
        return False, "history was squashed or recreated: keep the other commits"
    return True, ""


def register_secrets() -> None:
    register_lab(
        "sec-secrets-in-history-response", tech="security", title="Incident SEC-2291: leaked credentials in git history, the correct response",
        ticket=("A scanner found an AWS key, a GitHub token and a database password in the orders repository. One was 'removed' in a later "
                "commit, one still sits in a tracked .env, one is a hard-coded default. Respond in the right order: rotate, purge history and "
                "publish it, then make sure it cannot recur. INCIDENT.md has the runbook and the commands."),
        files=SECRETS_FILES, readonly=("INCIDENT.md",), world=lambda: {"git": G.make_repo()},
        tasks=[
            ("t1", "All three leaked credentials are rotated (treat them as compromised even though a commit removed one)",
             "`credential list`, then `credential rotate aws-key-1`, `gh-pat-1`, `db-password`. A line deleted in a later commit is still in git history.", sec_t1),
            ("t2", "No commit in local or origin history contains any secret, and the other commits survive",
             "List the literals in expressions.txt (secret==>***REMOVED***), run `git filter-repo --force --replace-text expressions.txt` and `git filter-repo --force --path .env --invert-paths`, `git remote add origin ...`, `git push --force origin main`.", sec_t2),
            ("t3", "The working tree has no secrets, .env is ignored, settings.py has no connection-string default, and a pinned gitleaks pre-commit hook exists",
             "os.environ[\"DATABASE_URL\"] with no default; .gitignore gets `.env`; .pre-commit-config.yaml: repos: - repo: https://github.com/gitleaks/gitleaks, rev: v8.18.4, hooks: - id: gitleaks.", sec_t3),
        ],
        constraints=[sec_collateral],
        limits=["A model of git (five synthetic commits, log/show/commit/push/remote/filter-repo) and of gitleaks-style rules over the text of each commit; real git-filter-repo has many more options and the real gitleaks many more rules.",
                "Rotation is a modelled credential store: nothing is revoked anywhere real. In a real incident rotation comes first because anyone who cloned or forked the repository still has the old history; purging does not recall copies.",
                "Forks, pull-request refs and platform caches that keep old commits reachable are not modelled."],
        commands={"git": (_git_cmd, "git log [--oneline] [-S<text>] | show <sha>[:path] | commit -am | remote add | push | filter-repo ..."),
                  "gitleaks": (_gitleaks, "gitleaks detect [--no-git] [--redact]"), "credential": (_credential, "credential list|rotate|revoke <id>")},
        toolbar=(("git log", "git log --oneline"), ("gitleaks (history)", "gitleaks detect --redact"), ("gitleaks (files)", "gitleaks detect --no-git --redact"), ("credential list", "credential list")),
        open_file="expressions.txt", grading="Graded by scanning every commit of the local and remote history, the credential store and the working tree.")


register_tls()
register_csp()
register_iam()
register_secrets()
