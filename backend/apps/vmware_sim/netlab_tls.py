"""A web server's certificate on a network-lab host: which certificate nginx serves and whether a client accepts it.

A host with a ``tls`` entry has one nginx site file and a directory of certificates, each with its names, expiry date and
matching key file. The running nginx serves the pair it loaded at its last start or reload, not what the file says now.
Handshakes, ciphers and chains are not modelled: every certificate is issued by the company CA, which the hosts trust.
"""

from __future__ import annotations

import re
import time

from . import netlab_boot as boot

CONF = "/etc/nginx/conf.d/site.conf"
CERT_DIR = "/etc/nginx/certs"
ISSUER = "CN = FixitLab Internal CA"


def site(server_name: str, cert: str, key: str) -> str:
    return (f"server {{\n    listen 443 ssl;\n    server_name {server_name};\n"
            f"    ssl_certificate     {CERT_DIR}/{cert};\n    ssl_certificate_key {CERT_DIR}/{key};\n}}\n")


def cert(cn: str, not_after: str, key: str) -> dict:
    return {"cn": cn, "not_after": not_after, "key": key}


def _pair(conf: str) -> tuple[str, str]:
    got = dict(re.findall(r"(?m)^\s*(ssl_certificate(?:_key)?)\s+(\S+?);", conf))
    return got.get("ssl_certificate", ""), got.get("ssl_certificate_key", "")


def load_error(tls: dict) -> str:
    """Why nginx would refuse the file on disk, or ''."""
    path, key = _pair(tls["conf"])
    certs = tls["certs"]
    if "listen 443 ssl" not in tls["conf"] or not path or not key:
        return "no ssl_certificate and ssl_certificate_key are defined for the listener on 443"
    entry = certs.get(path.rsplit("/", 1)[-1]) if path.startswith(CERT_DIR + "/") else None
    if entry is None:
        return f'cannot load certificate "{path}": No such file or directory'
    if key not in [f"{CERT_DIR}/{c['key']}" for c in certs.values()]:
        return f'cannot load certificate key "{key}": No such file or directory'
    if key != f"{CERT_DIR}/{entry['key']}":
        return f'SSL_CTX_use_PrivateKey("{key}") failed (key values mismatch)'
    return ""


def served(dev: dict) -> dict:
    return dev["tls"]["certs"][dev["tls"]["active"]]


def _expired(entry: dict) -> bool:
    return entry["not_after"] < time.strftime("%Y-%m-%d", time.gmtime(boot.clock()))


def verify(dev: dict, host: str) -> str:
    """The client's complaint about the served certificate when it asked for ``host``, or ''."""
    entry = served(dev)
    if _expired(entry):
        return "SSL certificate problem: certificate has expired"
    if entry["cn"] != host:
        return f"SSL: no alternative certificate subject name matches target host name '{host}'"
    return ""


def describe(entry: dict) -> list[str]:
    when = time.strftime("%b %d 00:00:00 %Y GMT", time.strptime(entry["not_after"], "%Y-%m-%d"))
    return [f"subject=CN = {entry['cn']}", f"issuer={ISSUER}", f"notAfter={when}",
            "X509v3 Subject Alternative Name: ", f"    DNS:{entry['cn']}"]
