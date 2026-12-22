"""Pure models behind the TLS and security-header labs: an nginx configuration parser, a TLS handshake model, nginx's
`add_header` inheritance rules and a Content-Security-Policy evaluator. No I/O, no network; deterministic.

The parser follows nginx's grammar (directives end in `;`, blocks in `{}`, `#` comments, quoted strings) and reports errors in
nginx's own wording with file:line. The TLS model implements OpenSSL cipher-string expansion for the subset of cipher
names used by the labs and picks a version and cipher the way a server does. The CSP evaluator implements fallback
(`default-src`), source matching (self, hosts, schemes, nonce, hash, unsafe-inline/eval) and the rule that a nonce or hash
makes `unsafe-inline` ignored.
"""

from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

CONF_PATH = "/etc/nginx/nginx.conf"
TODAY = (2026, 10, 26)


# ── nginx parser ─────────────────────────────────────────────────────────────

class ConfError(Exception):
    def __init__(self, msg: str, line: int) -> None:
        super().__init__(msg)
        self.line = line


@dataclass
class Directive:
    name: str
    args: list
    line: int
    block: list = field(default_factory=list)
    is_block: bool = False


KNOWN = {
    "main": {"events", "http", "worker_processes", "user", "pid", "error_log", "include"},
    "events": {"worker_connections"},
    "http": {"server", "include", "default_type", "sendfile", "keepalive_timeout", "server_tokens", "add_header", "log_format",
             "access_log", "ssl_protocols", "ssl_ciphers", "ssl_prefer_server_ciphers", "ssl_session_cache", "ssl_session_timeout",
             "map", "proxy_cookie_flags", "ssl_session_tickets", "ssl_stapling", "ssl_stapling_verify", "gzip", "client_max_body_size"},
    "server": {"listen", "server_name", "location", "return", "rewrite", "ssl_certificate", "ssl_certificate_key", "ssl_protocols",
               "ssl_ciphers", "ssl_prefer_server_ciphers", "ssl_session_cache", "ssl_session_timeout", "add_header", "server_tokens",
               "root", "index", "error_page", "ssl_stapling", "ssl_stapling_verify", "ssl_session_tickets", "access_log",
               "proxy_cookie_flags", "if", "ssl_trusted_certificate", "include", "client_max_body_size"},
    "location": {"proxy_pass", "proxy_set_header", "add_header", "return", "root", "index", "try_files", "expires", "proxy_cookie_flags",
                 "proxy_redirect", "if", "rewrite", "include", "deny", "allow", "error_page", "access_log"},
}


def tokenize(text: str) -> list[tuple[str, int]]:
    out, i, line, n = [], 0, 1, len(text)
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
        elif c.isspace():
            i += 1
        elif c == "#":
            while i < n and text[i] != "\n":
                i += 1
        elif c in "{};":
            out.append((c, line))
            i += 1
        elif c in "\"'":
            j, buf = i + 1, []
            while j < n and text[j] != c:
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                    continue
                if text[j] == "\n":
                    line += 1
                buf.append(text[j])
                j += 1
            if j >= n:
                raise ConfError("unexpected end of file, expecting closing quote", line)
            out.append(("S" + "".join(buf), line))
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in "{};":
                j += 1
            out.append(("W" + text[i:j], line))
            i = j
    return out


def parse(text: str) -> list[Directive]:
    toks = tokenize(text)
    pos = 0

    def block(ctx: str, depth: int) -> list[Directive]:
        nonlocal pos
        items: list[Directive] = []
        while pos < len(toks):
            tok, ln = toks[pos]
            if tok == "}":
                if depth == 0:
                    raise ConfError('unexpected "}"', ln)
                pos += 1
                return items
            if tok in "{;":
                raise ConfError(f'unexpected "{tok}"', ln)
            name = tok[1:]
            args: list[str] = []
            pos += 1
            while pos < len(toks) and toks[pos][0] not in "{};":
                args.append(toks[pos][0][1:])
                pos += 1
            if pos >= len(toks):
                raise ConfError(f'directive "{name}" is not terminated by ";"', ln)
            end, eln = toks[pos]
            if end == "}":
                raise ConfError(f'directive "{name}" is not terminated by ";"', ln)
            pos += 1
            known = KNOWN.get("location" if ctx == "if" else ctx, set())
            if name not in known:
                raise ConfError(f'unknown directive "{name}"', ln)
            if end == ";":
                items.append(Directive(name, args, ln))
            else:
                sub_ctx = {"http": "http", "events": "events", "server": "server", "location": "location", "if": "location",
                           "map": "map"}.get(name)
                if sub_ctx is None:
                    raise ConfError(f'directive "{name}" has no opening "{{"', ln)
                items.append(Directive(name, args, ln, block(sub_ctx, depth + 1), True))
        if depth:
            raise ConfError('unexpected end of file, expecting "}"', toks[-1][1] if toks else 1)
        return items

    return block("main", 0)


def syntax_check(text: str, path: str = CONF_PATH) -> tuple[bool, str]:
    try:
        parse(text)
    except ConfError as exc:
        return False, f"nginx: [emerg] {exc} in {path}:{exc.line}\nnginx: configuration file {path} test failed"
    return True, f"nginx: the configuration file {path} syntax is ok\nnginx: configuration file {path} test is successful"


def find(items: list[Directive], name: str) -> list[Directive]:
    return [d for d in items if d.name == name]


def servers(conf: list[Directive]) -> list[Directive]:
    out = []
    for http in find(conf, "http"):
        out += find(http.block, "server")
    return out


def http_block(conf: list[Directive]) -> Directive | None:
    h = find(conf, "http")
    return h[0] if h else None


def effective(block_chain: list[list[Directive]], name: str) -> Directive | None:
    """Last value of a single-valued directive, inherited from the enclosing blocks (innermost wins)."""
    for blk in reversed(block_chain):
        got = find(blk, name)
        if got:
            return got[-1]
    return None


def effective_add_headers(block_chain: list[list[Directive]]) -> list[Directive]:
    """nginx rule: add_header is inherited from the enclosing level only if the current level defines NONE of its own."""
    for blk in reversed(block_chain):
        got = find(blk, "add_header")
        if got:
            return got
    return []


# ── certificates and clients ─────────────────────────────────────────────────

CERTS = {
    "/etc/nginx/ssl/leaf.pem": {"cn": "shop.acme.test", "san": ["shop.acme.test", "www.shop.acme.test"], "issuer": "Acme Issuing CA 1",
                                "not_after": (2027, 8, 30), "chain": "leaf only (intermediate missing)", "key": "/etc/nginx/ssl/leaf.key", "complete": False},
    "/etc/nginx/ssl/fullchain.pem": {"cn": "shop.acme.test", "san": ["shop.acme.test", "www.shop.acme.test"], "issuer": "Acme Issuing CA 1",
                                     "not_after": (2027, 8, 30), "chain": "leaf + Acme Issuing CA 1 (complete)", "key": "/etc/nginx/ssl/leaf.key", "complete": True},
    "/etc/nginx/ssl/old-fullchain.pem": {"cn": "shop.acme.test", "san": ["shop.acme.test"], "issuer": "Acme Issuing CA 1",
                                         "not_after": (2025, 9, 1), "chain": "leaf + intermediate", "key": "/etc/nginx/ssl/old.key", "complete": True},
    "/etc/nginx/ssl/staging-fullchain.pem": {"cn": "*.staging.acme.test", "san": ["*.staging.acme.test"], "issuer": "Acme Issuing CA 1",
                                             "not_after": (2027, 3, 1), "chain": "leaf + intermediate", "key": "/etc/nginx/ssl/staging.key", "complete": True},
}
KEYS = ["/etc/nginx/ssl/leaf.key", "/etc/nginx/ssl/old.key", "/etc/nginx/ssl/staging.key"]


def cert_problem(cert_path: str | None, key_path: str | None, server_names: list[str]) -> str | None:
    if not cert_path:
        return "ssl_certificate is not set"
    c = CERTS.get(cert_path)
    if c is None:
        return f"cannot load certificate \"{cert_path}\": no such file"
    if not key_path or key_path not in KEYS:
        return f"cannot load certificate key \"{key_path}\": no such file"
    if c["key"] != key_path:
        return "SSL_CTX_use_PrivateKey failed: key values mismatch (the key does not match the certificate)"
    if c["not_after"] < TODAY:
        return "the certificate expired on %04d-%02d-%02d" % c["not_after"]
    names = c["san"]
    for sn in server_names:
        if not any(n == sn or (n.startswith("*.") and sn.endswith(n[1:]) and sn.count(".") == n.count(".")) for n in names):
            return f"the certificate does not cover {sn} (names: {', '.join(names)})"
    return None


# OpenSSL cipher table: name -> (kx, auth, enc, mac, min_tls, groups)
C = {
    "ECDHE-ECDSA-AES256-GCM-SHA384": ("ECDHE", "ECDSA", "AESGCM", "AEAD", "1.2", {"HIGH"}),
    "ECDHE-RSA-AES256-GCM-SHA384": ("ECDHE", "RSA", "AESGCM", "AEAD", "1.2", {"HIGH"}),
    "ECDHE-ECDSA-AES128-GCM-SHA256": ("ECDHE", "ECDSA", "AESGCM", "AEAD", "1.2", {"HIGH"}),
    "ECDHE-RSA-AES128-GCM-SHA256": ("ECDHE", "RSA", "AESGCM", "AEAD", "1.2", {"HIGH"}),
    "ECDHE-RSA-CHACHA20-POLY1305": ("ECDHE", "RSA", "CHACHA20", "AEAD", "1.2", {"HIGH"}),
    "ECDHE-RSA-AES256-SHA384": ("ECDHE", "RSA", "AES", "SHA384", "1.2", {"HIGH"}),
    "ECDHE-RSA-AES128-SHA256": ("ECDHE", "RSA", "AES", "SHA256", "1.2", {"HIGH"}),
    "ECDHE-RSA-AES128-SHA": ("ECDHE", "RSA", "AES", "SHA1", "1.0", {"HIGH"}),
    "AES128-GCM-SHA256": ("RSA", "RSA", "AESGCM", "AEAD", "1.2", {"HIGH"}),
    "AES256-SHA": ("RSA", "RSA", "AES", "SHA1", "1.0", {"HIGH"}),
    "DES-CBC3-SHA": ("RSA", "RSA", "3DES", "SHA1", "1.0", {"HIGH"}),
    "RC4-SHA": ("RSA", "RSA", "RC4", "SHA1", "1.0", {"MEDIUM"}),
    "RC4-MD5": ("RSA", "RSA", "RC4", "MD5", "1.0", {"MEDIUM"}),
    "EXP-RC4-MD5": ("RSA", "RSA", "RC4", "MD5", "1.0", {"EXPORT", "LOW"}),
    "NULL-SHA": ("RSA", "RSA", "eNULL", "SHA1", "1.0", {"eNULL"}),
    "ADH-AES128-SHA": ("DH", "aNULL", "AES", "SHA1", "1.0", {"aNULL"}),
}
TLS13_SUITES = ["TLS_AES_256_GCM_SHA384", "TLS_CHACHA20_POLY1305_SHA256", "TLS_AES_128_GCM_SHA256"]
VERSIONS = ["1.0", "1.1", "1.2", "1.3"]
NGINX_DEFAULT_PROTOCOLS = ["TLSv1", "TLSv1.1", "TLSv1.2"]  # nginx 1.18 / OpenSSL 1.1.1 defaults


def _tokens_for(tok: str) -> set[str]:
    t = tok
    if t in C:
        return {t}
    if t in ("ALL", "DEFAULT"):
        return {n for n, v in C.items() if "eNULL" not in v[5] and "aNULL" not in v[5] and "EXPORT" not in v[5]}
    if t in ("HIGH", "MEDIUM", "LOW", "EXPORT", "eNULL", "aNULL"):
        return {n for n, v in C.items() if t in v[5]}
    if t in ("ECDHE", "kEECDH", "EECDH"):
        return {n for n, v in C.items() if v[0] == "ECDHE"}
    if t in ("ECDSA", "aECDSA"):
        return {n for n, v in C.items() if v[1] == "ECDSA"}
    if t in ("RSA", "aRSA"):
        return {n for n, v in C.items() if v[1] == "RSA" and t == "aRSA" or v[0] == "RSA" and t == "RSA"}
    if t in ("AESGCM", "CHACHA20", "RC4", "3DES", "AES"):
        return {n for n, v in C.items() if v[2] == t or (t == "AES" and v[2] == "AESGCM")}
    if t == "DES":
        return {n for n, v in C.items() if v[2] in ("3DES",)}
    if t in ("MD5", "SHA1"):
        return {n for n, v in C.items() if v[3] == t}
    if t == "SHA":
        return {n for n, v in C.items() if v[3] == "SHA1"}
    if t == "kRSA":
        return {n for n, v in C.items() if v[0] == "RSA"}
    return set()


def expand_ciphers(spec: str) -> tuple[list[str], list[str]]:
    """OpenSSL cipher-string expansion -> (ordered cipher names for TLS<=1.2, unknown tokens)."""
    order = list(C)
    enabled: list[str] = []
    killed: set[str] = set()
    unknown: list[str] = []
    for raw in re.split(r"[:, ]+", spec.strip()):
        if not raw or raw.startswith("@"):
            continue
        op = raw[0] if raw[0] in "!-+" else ""
        tok = raw[1:] if op else raw
        parts = tok.split("+")  # intersection syntax: ECDHE+AESGCM
        sets = [_tokens_for(p) for p in parts]
        if any(not s for s in sets):
            unknown.append(raw)
            continue
        names = set.intersection(*sets)
        if op == "!":
            killed |= names
            enabled = [c for c in enabled if c not in names]
        elif op == "-":
            enabled = [c for c in enabled if c not in names]
        elif op == "+":
            moved = [c for c in enabled if c in names]
            enabled = [c for c in enabled if c not in names] + moved
        else:
            for c in order:
                if c in names and c not in enabled and c not in killed:
                    enabled.append(c)
    return enabled, unknown


@dataclass
class Client:
    name: str
    versions: list
    ciphers: list
    needs_full_chain: bool = False
    legit: bool = True
    why: str = ""


CLIENTS = [
    Client("chrome-120", ["1.3", "1.2"], ["TLS_AES_128_GCM_SHA256", "TLS_AES_256_GCM_SHA384", "TLS_CHACHA20_POLY1305_SHA256", "ECDHE-ECDSA-AES128-GCM-SHA256",
           "ECDHE-RSA-AES128-GCM-SHA256", "ECDHE-ECDSA-AES256-GCM-SHA384", "ECDHE-RSA-AES256-GCM-SHA384", "ECDHE-RSA-CHACHA20-POLY1305", "ECDHE-RSA-AES128-SHA", "AES128-GCM-SHA256", "AES256-SHA"]),
    Client("firefox-esr-115", ["1.3", "1.2"], ["TLS_AES_128_GCM_SHA256", "TLS_CHACHA20_POLY1305_SHA256", "TLS_AES_256_GCM_SHA384", "ECDHE-ECDSA-AES128-GCM-SHA256",
           "ECDHE-RSA-AES128-GCM-SHA256", "ECDHE-RSA-CHACHA20-POLY1305", "ECDHE-RSA-AES256-GCM-SHA384", "ECDHE-RSA-AES128-SHA", "AES128-GCM-SHA256"]),
    Client("python-requests-2.31 (OpenSSL 3)", ["1.3", "1.2"], ["TLS_AES_256_GCM_SHA384", "TLS_CHACHA20_POLY1305_SHA256", "TLS_AES_128_GCM_SHA256",
           "ECDHE-RSA-AES256-GCM-SHA384", "ECDHE-RSA-AES128-GCM-SHA256", "ECDHE-RSA-CHACHA20-POLY1305"], needs_full_chain=True),
    Client("android-8-okhttp", ["1.2"], ["ECDHE-RSA-AES128-GCM-SHA256", "ECDHE-RSA-AES256-GCM-SHA384", "ECDHE-RSA-AES128-SHA", "ECDHE-RSA-AES256-SHA384", "AES128-GCM-SHA256", "AES256-SHA"],
           needs_full_chain=True),
    Client("probe-tls1.0", ["1.0"], ["ECDHE-RSA-AES128-SHA", "AES256-SHA"], legit=False, why="TLS 1.0 (BEAST, POODLE-TLS, deprecated by RFC 8996)"),
    Client("probe-tls1.1", ["1.1", "1.0"], ["ECDHE-RSA-AES128-SHA", "AES256-SHA"], legit=False, why="TLS 1.1 (deprecated by RFC 8996)"),
    Client("probe-3des-sweet32", ["1.2"], ["DES-CBC3-SHA"], legit=False, why="3DES (SWEET32: 64-bit block birthday attack)"),
    Client("probe-rc4", ["1.2"], ["RC4-SHA", "RC4-MD5"], legit=False, why="RC4 (biased keystream, banned by RFC 7465)"),
    Client("probe-anonymous-null", ["1.2"], ["ADH-AES128-SHA", "NULL-SHA"], legit=False, why="anonymous / NULL ciphers (no authentication or no encryption)"),
    Client("probe-export", ["1.2"], ["EXP-RC4-MD5"], legit=False, why="EXPORT ciphers (FREAK / Logjam)"),
    Client("probe-no-forward-secrecy", ["1.2"], ["AES128-GCM-SHA256", "AES256-SHA"], legit=False,
           why="static RSA key exchange: no forward secrecy (a stolen key decrypts past traffic)"),
]


def server_tls(chain: list[list[Directive]]) -> dict:
    """Effective TLS settings of an `ssl` server block from its directive chain [main, http, server]."""
    proto = effective(chain, "ssl_protocols")
    ciph = effective(chain, "ssl_ciphers")
    pref = effective(chain, "ssl_prefer_server_ciphers")
    cert = effective(chain, "ssl_certificate")
    key = effective(chain, "ssl_certificate_key")
    protocols = [p for p in (proto.args if proto else NGINX_DEFAULT_PROTOCOLS)]
    return {"protocols": protocols, "ciphers": ciph.args[0] if ciph and ciph.args else "HIGH:!aNULL:!MD5",
            "prefer_server": bool(pref and pref.args and pref.args[0] == "on"),
            "cert": cert.args[0] if cert and cert.args else None, "key": key.args[0] if key and key.args else None}


def version_names(protocols: list[str]) -> list[str]:
    m = {"TLSv1": "1.0", "TLSv1.1": "1.1", "TLSv1.2": "1.2", "TLSv1.3": "1.3"}
    return [m[p] for p in protocols if p in m]


def handshake(tls: dict, client: Client, server_names: list[str]) -> tuple[bool, str, dict]:
    """(ok, reason_or_summary, detail) of one client negotiating with the server's TLS settings."""
    prob = cert_problem(tls["cert"], tls["key"], server_names)
    if prob:
        return False, "server certificate problem: " + prob, {}
    versions = [v for v in version_names(tls["protocols"]) if v in client.versions]
    if not versions:
        return False, "alert protocol version (no TLS version in common)", {}
    chain_ok = CERTS[tls["cert"]]["complete"]
    if client.needs_full_chain and not chain_ok:
        return False, "unable to verify the first certificate: the server sent only the leaf certificate (no intermediate)", {}
    suites, _ = expand_ciphers(tls["ciphers"])
    for ver in sorted(versions, key=VERSIONS.index, reverse=True):
        if ver == "1.3":
            common = [s for s in client.ciphers if s in TLS13_SUITES]
            if common:
                return True, f"TLSv1.3, {common[0]}", {"version": "1.3", "cipher": common[0]}
            continue
        usable = []
        for name in (suites if tls["prefer_server"] else [c for c in client.ciphers if c in suites]):
            if name not in client.ciphers or name not in C:
                continue
            kx, auth, enc, mac, min_tls, _g = C[name]
            if auth == "ECDSA":  # the lab's certificate is RSA
                continue
            if VERSIONS.index(ver) < VERSIONS.index(min_tls):
                continue
            usable.append(name)
        if usable:
            return True, f"TLSv{ver}, {usable[0]}", {"version": ver, "cipher": usable[0]}
    return False, "alert handshake failure (no cipher suite in common)", {}


# ── response headers ─────────────────────────────────────────────────────────

def response_headers(conf: list[Directive], server: Directive, path: str, status: int, https: bool = True) -> dict:
    """Headers nginx would send for `path` (longest matching prefix location), honouring add_header inheritance and `always`."""
    http = http_block(conf)
    chain = [conf, http.block if http else [], server.block]
    loc = None
    for d in find(server.block, "location"):
        prefix = d.args[-1] if d.args else "/"
        if path.startswith(prefix) and (loc is None or len(prefix) > len(loc.args[-1])):
            loc = d
    if loc is not None:
        chain.append(loc.block)
    headers: dict[str, str] = {}
    for d in effective_add_headers(chain):
        if len(d.args) < 2:
            continue
        always = len(d.args) > 2 and d.args[2] == "always"
        if status < 400 or status in (201, 204, 206, 301, 302, 303, 304, 307, 308) or always:
            headers[d.args[0].lower()] = d.args[1]
    return headers


def cookie_flags(conf: list[Directive], server: Directive, path: str) -> str:
    http = http_block(conf)
    chain = [conf, http.block if http else [], server.block]
    for d in find(server.block, "location"):
        if path.startswith(d.args[-1] if d.args else "/"):
            chain.append(d.block)
    d = effective(chain, "proxy_cookie_flags")
    return " ".join(d.args) if d else ""


def server_tokens_on(conf: list[Directive], server: Directive) -> bool:
    http = http_block(conf)
    d = effective([conf, http.block if http else [], server.block], "server_tokens")
    return not (d and d.args and d.args[0] == "off")


# ── Content-Security-Policy ──────────────────────────────────────────────────

FETCH = {"script": ["script-src", "default-src"], "style": ["style-src", "default-src"], "img": ["img-src", "default-src"],
         "font": ["font-src", "default-src"], "connect": ["connect-src", "default-src"], "object": ["object-src", "default-src"],
         "frame": ["frame-src", "child-src", "default-src"], "script-attr": ["script-src-attr", "script-src", "default-src"],
         "base": ["base-uri"], "form": ["form-action"], "ancestors": ["frame-ancestors"], "media": ["media-src", "default-src"]}


def parse_csp(value: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in value.split(";"):
        bits = part.strip().split()
        if bits and bits[0].lower() not in out:
            out[bits[0].lower()] = bits[1:]
    return out


def sha256_source(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def _host_match(src: str, url: str, page: str) -> bool:
    u, p = urlsplit(url), urlsplit(page)
    if src == "*":
        return u.scheme in ("http", "https", "ws", "wss")
    if src in ("http:", "https:", "data:", "blob:", "ws:", "wss:"):
        return u.scheme == src[:-1] or (src == "http:" and u.scheme == "https") or (src == "ws:" and u.scheme == "wss")
    if src == "'self'":
        return (u.scheme, u.hostname, u.port or (443 if u.scheme == "https" else 80)) == (p.scheme, p.hostname, p.port or 443)
    if src.startswith("'"):
        return False
    s = urlsplit(src if "://" in src else "//" + src)
    host = (u.hostname or "").lower()
    if s.scheme and s.scheme != u.scheme and not (s.scheme == "http" and u.scheme == "https"):
        return False
    sh = (s.hostname or "").lower()
    if s.hostname is None:
        return False
    if sh.startswith("*."):
        ok = host.endswith(sh[1:]) and host != sh[2:]
    else:
        ok = host == sh
    if not ok:
        return False
    if s.path and s.path != "/" and not (u.path or "/").startswith(s.path.rstrip("/")):
        return False
    return True


def _policy_for(csp: dict, kind: str) -> list[str] | None:
    for name in FETCH[kind]:
        if name in csp:
            return csp[name]
    return None


def csp_allows(csp: dict | None, kind: str, url: str = "", page: str = "https://shop.acme.test/", inline: str = "", nonce: str = "",
               text: str = "") -> bool:
    """Would the browser load/run this? kind: script|style|img|font|connect|object|frame|script-attr|base|form|ancestors."""
    if csp is None:
        return True
    srcs = _policy_for(csp, kind)
    if srcs is None:
        return True
    low = [s.lower() for s in srcs]
    if "'none'" in low:
        return False
    if inline:  # inline script/style element, event handler attribute, javascript: URL
        nonces = [s for s in srcs if s.lower().startswith("'nonce-")]
        hashes = [s for s in srcs if s.lower().startswith(("'sha256-", "'sha384-", "'sha512-"))]
        if inline in ("element",):
            if nonce and f"'nonce-{nonce}'" in nonces:
                return True
            if text and sha256_source(text) in hashes:
                return True
            return "'unsafe-inline'" in low and not nonces and not hashes
        if inline in ("handler", "javascript-url"):
            return "'unsafe-inline'" in low and not nonces and not hashes or ("'unsafe-hashes'" in low and bool(text) and sha256_source(text) in hashes)
        if inline == "eval":
            return "'unsafe-eval'" in low
    if kind in ("base", "form", "ancestors") and not url:
        return True
    return any(_host_match(s, url, page) for s in srcs)


PAGE = "https://shop.acme.test/"
NONCE = "r4nd0mN0nc3"
BOOT_JS = "window.__BOOT__ = {cart: 3};"
BOOT_CSS = "body{margin:0}"

LEGIT_LOADS = [
    ("inline bootstrap script with the page nonce", dict(kind="script", inline="element", nonce=NONCE, text=BOOT_JS)),
    ("inline critical CSS with the page nonce", dict(kind="style", inline="element", nonce=NONCE, text=BOOT_CSS)),
    ("first-party script /static/app.js", dict(kind="script", url="https://shop.acme.test/static/app.js")),
    ("chart library from the CDN", dict(kind="script", url="https://cdn.jsdelivr.net/npm/chart.js@4/dist/chart.umd.js")),
    ("Google Fonts stylesheet", dict(kind="style", url="https://fonts.googleapis.com/css2?family=Inter")),
    ("Google Fonts font file", dict(kind="font", url="https://fonts.gstatic.com/s/inter/v13/inter.woff2")),
    ("first-party and CDN images and data: icons", dict(kind="img", url="https://images.acme-cdn.com/logo.png")),
    ("API call to api.acme.test", dict(kind="connect", url="https://api.acme.test/v1/cart")),
]
ATTACK_LOADS = [
    ("injected inline <script> without the nonce", "script", dict(kind="script", inline="element", nonce="", text="alert(1)")),
    ("injected event-handler attribute (onerror=)", "handler", dict(kind="script-attr", inline="handler", text="alert(1)")),
    ("javascript: URL", "handler", dict(kind="script", inline="javascript-url", text="alert(1)")),
    ("script from an attacker host", "script", dict(kind="script", url="https://evil.example/x.js")),
    ("look-alike CDN host", "script", dict(kind="script", url="https://cdn.jsdelivr.net.evil.example/x.js")),
    ("eval() / new Function", "script", dict(kind="script", inline="eval")),
    ("data exfiltration with fetch() to an attacker host", "script", dict(kind="connect", url="https://evil.example/steal")),
    ("plug-in <object> / <embed> content", "defence", dict(kind="object", url="https://shop.acme.test/x.swf")),
    ("<base href> hijack", "defence", dict(kind="base", url="https://evil.example/")),
    ("form posting to an attacker host", "defence", dict(kind="form", url="https://evil.example/collect")),
    ("framing by another origin (clickjacking)", "defence", dict(kind="ancestors", url="https://evil.example/")),
]
