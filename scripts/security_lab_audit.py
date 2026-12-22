#!/usr/bin/env python3
"""Audit the grading of the `security` and `devsecops-supplychain` scenario families.

Neither technology has an engine of its own: the legacy scenarios run in the simulated RHEL shell
(`simulation_type: generic|rhel`) and are graded by `SimulationProvisioner.run_validation`, which feeds the scenario's
`check.sh` through `validation.validate_simulation_state`.  This script probes every ACTIVE slug through that real path
and classifies it (first match wins):

  untouched   the real simulated validation PASSES on a fresh, untouched session (fail-open)
  dead        the validation cannot pass at all (no check line the simulator understands, command not found)
  marker      grading is a planted sentinel (`grep -q FIXED-OK <file>`), or the check names no object of the lab
  mismatch    what check.sh probes (e.g. `systemctl is-active auditd`) shares no topic with the lab's title/slug
  sound       none of the above

Rebuilt `secops` labs (registered in `apps/vmware_sim/secops_labs.py`) are graded by the engine, not check.sh, and are
reported separately as `engine`.

  backend/.venv/bin/python scripts/security_lab_audit.py [--json out.json] [--list]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

TECHS = ("security", "devsecops-supplychain")

# subject groups of a title/slug vs the thing check.sh probes
GROUPS = {
    "ssh": ("ssh", "sshd", "sshd_config", "brute", "knocking"),
    "firewall": ("firewall", "firewalld", "iptables", "nftables", "port", "lockout", "knock"),
    "audit": ("audit", "auditd", "tamper", "tampering", "tripwire", "integrity", "hids", "ossec", "log", "logs"),
    "tls": ("tls", "ssl", "cert", "certificate", "openssl", "heartbleed", "revoked", "expired", "crypto", "cipher"),
    "selinux": ("selinux", "avc", "context"),
    "perm": ("permission", "permissions", "chmod", "suid", "sudo", "sudoers", "world-writable", "writable", "cron"),
    "iam": ("iam", "least", "privilege", "pam", "ldap", "password", "policy", "auth", "authn", "rbac"),
    "web": ("nginx", "apache", "csp", "xss", "header", "headers", "directory", "listing", "tokens", "log4shell", "jndi"),
    "supply": ("sbom", "slsa", "provenance", "cosign", "signed", "unsigned", "trivy", "syft", "attestation", "registry",
               "dependency", "confusion", "lockfile", "npm", "image", "base", "layer", "secret", "scanner"),
    "ids": ("snort", "falco", "ids", "fail2ban", "rootkit", "nmap", "scan"),
}
W2G: dict = {}
for _g, _ws in GROUPS.items():
    for _w in _ws:
        W2G.setdefault(_w, set()).add(_g)
UNIT_GROUP = {"auditd": "audit", "sshd": "ssh", "firewalld": "firewall", "fail2ban": "ids", "nginx": "web",
              "httpd": "web", "falco": "ids", "snort": "ids"}


def topics(slug: str, title: str) -> set:
    s = re.sub(r"^academy-[a-z\-]*?-\d{3}-(learn|build|operate|troubleshoot|production|security|automation|observability|"
               r"backup|integration|detection|cis|enabled|all|lookup|flag|do|audit)-?", "", slug)
    toks = set(re.split(r"[^a-z0-9]+", (s + " " + re.sub(r"—.*$", "", title)).lower())) - {""}
    out: set = set()
    for t in toks:
        out |= W2G.get(t, set())
    return out


def subjects(check: str) -> tuple:
    g, things = set(), []
    for raw in check.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line in ("exit 0",):
            continue
        if re.search(r"systemctl\s+is-failed\s+--quiet\b", line):
            things.append("any-unit-failed")
            continue
        m = re.search(r"systemctl\s+(?:is-active|is-enabled|status)\s+(?:--quiet\s+)?([A-Za-z][\w.@\-]*)", line)
        if m:
            things.append("unit:" + m.group(1))
            g.add(UNIT_GROUP.get(m.group(1), "service"))
            continue
        if re.search(r"FIXED-OK", line):
            things.append("marker")
            continue
        for path in re.findall(r"(/(?:etc|var|opt|srv|home|usr|root|tmp)[\w./\-]*)", line):
            things.append("path:" + path)
            for w in re.split(r"[^a-z0-9]+", path.lower()):
                g |= W2G.get(w, set())
        for w in re.split(r"[^a-z0-9]+", line.lower()):
            g |= {x for x in W2G.get(w, set())} if w in ("iptables", "nginx", "sudo", "stat") else set()
    return g, things


def probe(slug: str, sim_type: str, tech: str, check: str) -> dict:
    out = {"untouched": None, "msg": "", "dead": False}
    try:
        from apps.labs.provisioner.simulation.sim_types import infer_sim_type
        from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
        from apps.labs.provisioner.simulation.validation import (
            resolve_simulation_validation_script, validate_simulation_state)
        eng = UnifiedSimulationEngine(slug, infer_sim_type(sim_type, slug=slug, technology=tech))
        script = resolve_simulation_validation_script(slug, check)
        ok, msg = validate_simulation_state(eng.shell.state, script, engine=eng)
        out["untouched"], out["msg"] = bool(ok), str(msg)[:140]
        if not ok and ("No validation checks matched" in msg or "command not found" in msg or msg == "NO_VALIDATION_SCRIPT"):
            out["dead"] = True
    except Exception as exc:  # noqa: BLE001
        out["msg"] = f"probe error {type(exc).__name__}: {exc}"[:140]
    return out


def audit() -> list:
    import django
    import yaml
    django.setup()
    try:
        from apps.vmware_sim import secops_labs
        secops_labs.LABS._load()
        has_lab = secops_labs.LABS.has_lab
    except (ModuleNotFoundError, ImportError):  # before the secops engine exists
        has_lab = lambda _s: False  # noqa: E731
    rows = []
    for tech in TECHS:
        for d in sorted((ROOT / "scenarios" / tech).iterdir()):
            y = d / "scenario.yaml"
            if not y.is_file():
                continue
            data = yaml.safe_load(y.read_text(encoding="utf-8")) or {}
            slug = data.get("slug") or d.name
            retired = data.get("is_active") is False
            check = (d / "check.sh").read_text(encoding="utf-8") if (d / "check.sh").is_file() else ""
            rec = {"tech": tech, "slug": slug, "title": data.get("title", ""), "retired": retired,
                   "engine": has_lab(slug)}
            if rec["engine"]:
                rec["verdict"] = "engine"
                rows.append(rec)
                continue
            g, things = subjects(check)
            t = topics(slug, str(data.get("title", "")))
            rec["things"] = things[:4]
            rec["marker"] = ("marker" in things) or bool(re.search(r"FIXED-OK|broken configuration for", check))
            rec["mismatch"] = bool(t and g and not (t & g)) or ("any-unit-failed" in things) or (
                bool(g) and not t)
            rec.update(probe(slug, str(data.get("simulation_type", "generic")), tech, check))
            rec["verdict"] = ("untouched" if rec["untouched"] else "dead" if rec["dead"] else
                              "marker" if rec["marker"] else "mismatch" if rec["mismatch"] else "sound")
            rows.append(rec)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    rows = audit()
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1))
    for tech in TECHS:
        rs = [r for r in rows if r["tech"] == tech and r["verdict"] != "engine"]
        act = [r for r in rs if not r["retired"]]
        c = Counter(r["verdict"] for r in rs)
        print(f"{tech}: legacy scenarios={len(rs)} (active {len(act)}, already retired {len(rs) - len(act)}); "
              f"engine labs={sum(1 for r in rows if r['tech'] == tech and r['verdict'] == 'engine')}")
        print("   verdict:", dict(sorted(c.items())))
        print("   check.sh that passes untouched:", sum(1 for r in rs if r.get('untouched')),
              "| marker:", sum(1 for r in rs if r.get('marker')), "| title/grader mismatch:", sum(1 for r in rs if r.get('mismatch')),
              "| check.sh probes only a service state:", sum(1 for r in rs if any(t.startswith(('unit:', 'any-unit')) for t in r.get('things', []))))
    if a.list:
        for r in rows:
            if r["verdict"] != "engine":
                print(f"{r['verdict']:<10} {r['slug']:<62} {','.join(r.get('things', []))[:40]:<42} {r.get('msg', '')[:50]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
