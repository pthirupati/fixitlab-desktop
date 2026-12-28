"""The cyber range: one invented company estate that every `cybersecurity` lab is set in.

Everything here is data held in the lab session. No module of the range opens a socket, starts a process or resolves a
name: a "scan" reads this table, a "request" calls a Python function, a "log" is a list. The server names and addresses of
the production hosts match the company inventory in `apps.itsm.company`, so a finding names a server the learner already
knows. A lab starts from a copy of the hosts it needs and adds its own events, accounts, files and traffic.
"""

from __future__ import annotations

import copy

DOMAIN = "fixitlab.local"
SIMULATED = "Simulated range: every host, packet, log line and account is invented and nothing leaves the app."


def _svc(port: int, name: str, product: str) -> dict:
    return {"port": port, "name": name, "product": product}


HOSTS = {
    "bastion-01": {"ip": "10.20.30.10", "zone": "dmz", "os": "RHEL 9", "role": "SSH jump host",
                   "services": [_svc(22, "ssh", "OpenSSH 8.7")]},
    "mail-01": {"ip": "10.20.30.25", "zone": "dmz", "os": "RHEL 9", "role": "Mail gateway",
                "services": [_svc(22, "ssh", "OpenSSH 8.7"), _svc(25, "smtp", "Postfix 3.5"), _svc(443, "https", "nginx 1.20")]},
    "web-prod-01": {"ip": "10.20.30.41", "zone": "dmz", "os": "RHEL 9", "role": "Customer web shop",
                    "services": [_svc(22, "ssh", "OpenSSH 8.7"), _svc(443, "https", "nginx 1.20"),
                                 _svc(8080, "http-admin", "shop admin console 2.3")]},
    "api-prod-01": {"ip": "10.20.30.42", "zone": "dmz", "os": "RHEL 9", "role": "Orders API",
                    "services": [_svc(22, "ssh", "OpenSSH 8.7"), _svc(8443, "https-alt", "orders-api 4.1")]},
    "db-prod-01": {"ip": "10.20.30.43", "zone": "data", "os": "RHEL 9", "role": "Orders database",
                   "services": [_svc(22, "ssh", "OpenSSH 8.7"), _svc(5432, "postgresql", "PostgreSQL 15")]},
    "monitor-prod-01": {"ip": "10.20.30.44", "zone": "mgmt", "os": "Ubuntu 22.04", "role": "Monitoring",
                        "services": [_svc(22, "ssh", "OpenSSH 8.9"), _svc(3000, "grafana", "Grafana 10"),
                                     _svc(9090, "prometheus", "Prometheus 2")]},
    "commvault": {"ip": "10.20.30.50", "zone": "mgmt", "os": "Windows Server 2022", "role": "Backup server",
                  "services": [_svc(3389, "rdp", "Remote Desktop"), _svc(8400, "commvault", "CommServe")]},
    "dc-01": {"ip": "10.20.10.5", "zone": "corp", "os": "Windows Server 2022", "role": "Directory and file server",
              "services": [_svc(88, "kerberos", "Active Directory"), _svc(389, "ldap", "Active Directory"),
                           _svc(445, "smb", "File sharing"), _svc(3389, "rdp", "Remote Desktop")]},
    "ws-fin-07": {"ip": "10.20.40.17", "zone": "users", "os": "Windows 11", "role": "Finance workstation",
                  "services": [_svc(445, "smb", "File sharing")]},
    "ws-dev-12": {"ip": "10.20.40.22", "zone": "users", "os": "Ubuntu 22.04", "role": "Developer workstation",
                  "services": [_svc(22, "ssh", "OpenSSH 8.9")]},
}


def hosts(*names: str) -> dict:
    """A private copy of the named hosts (all of them when none is named)."""
    return {n: copy.deepcopy(HOSTS[n]) for n in (names or HOSTS)}


def ev(ts: str, host: str, source: str, **fields) -> dict:
    """One log event. `ts` is MM-DDTHH:MM:SS of December 2026 written in full."""
    return {"ts": ts, "host": host, "source": source, **{k: str(v) for k, v in fields.items()}}


def flow(ts: str, src: str, dst: str, dport: int, proto: str, bytes_out: int, note: str = "") -> dict:
    return {"ts": ts, "src": src, "dst": dst, "dport": dport, "proto": proto, "bytes": bytes_out, "note": note}


def account(*groups: str, kind: str = "user", status: str = "employed", mfa: bool = True, last: str = "2026-12-26",
            note: str = "", keys: tuple = ()) -> dict:
    return {"type": kind, "hr_status": status, "enabled": True, "groups": list(groups), "mfa": mfa, "last_login": last,
            "note": note, "keys": [dict(k) for k in keys], "password_reset": False, "sessions_revoked": False}


def world(**parts) -> dict:
    base = {"hosts": {}, "events": [], "flows": [], "alerts": [], "accounts": {}, "endpoints": {}, "intel": {},
            "buckets": {}, "cloud_keys": {}, "pods": {}, "advisories": [], "blocked": [], "isolated": [], "scanned": [],
            "requests": [], "custody": [], "changes": [], "violations": [], "scope": [], "seq": 0}
    base.update(parts)
    return base
