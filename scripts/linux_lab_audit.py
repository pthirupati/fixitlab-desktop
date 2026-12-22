#!/usr/bin/env python3
"""Audit the grading of the Linux-family labs (rhel-linux, linux, shell-script).

These technologies have no tech engine.  A lab runs in the simulated RHEL shell
(`rhel_shell.py` / `rhel_os.py`, `simulation_type: rhel|generic|shell`) and is
graded by `SimulationProvisioner.run_validation`, which feeds the scenario's
`check.sh` (stored as `Scenario.validation_script`) through
`validation.validate_simulation_state`.  The per-task `validation:` blocks in
scenario.yaml (`service_active`, `script/hidden_tests`, `custom_script`, ...)
are metadata only; they are never evaluated in simulation.  Coding labs
(`coding_mode: true`) are graded by `CodeValidateView` against `coding_spec`
hidden tests instead.

For every ACTIVE scenario this script computes, deterministically:

  mismatch      the grader's subject (what check.sh probes) shares no topic with
                the lab's slug/title/objectives (a "dnf modules" lab that grades
                `systemctl is-active sssd`)
  marker        grading is a planted sentinel (FIXED-OK file, "# broken
                configuration for <slug>" sweep, or an e2e marker-fix slug)
  untouched     the REAL simulated validation PASSES on a fresh, untouched
                session (fail-open)
  dead          the simulated validation cannot pass at all (no check line the
                simulator understands, or a command the shell does not have)
  vacuous       coding lab whose hidden tests are `assert(true)` /
                `typeof f === "function"` style, or whose language is not the
                technology's (JavaScript for a shell-script lab)
  masked        check.sh ends `exit 0` after bare commands (always passes if it
                is ever run by a real shell instead of the simulator)
  sound         none of the above AND, where checkable, a trivial remediation
                (`systemctl enable --now <unit>`) flips the verdict to pass

The primary verdict is the first of: untouched, dead, marker, mismatch,
vacuous, sound.  The rule used by `scripts/linux_lab_retire.py` is: retire
every active scenario whose primary verdict is not `sound`.

Usage:
  backend/.venv/bin/python scripts/linux_lab_audit.py            # table + totals
  backend/.venv/bin/python scripts/linux_lab_audit.py --json out.json
  backend/.venv/bin/python scripts/linux_lab_audit.py --tech linux --list
  backend/.venv/bin/python scripts/linux_lab_audit.py --no-sim   # heuristics only
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

TECHS = ("rhel-linux", "linux", "shell-script")

# --- topic vocabulary -------------------------------------------------------
# Each group is one subject area.  A lab's topics come from its slug/title/
# objectives, the grader's subjects from the commands in check.sh.  A lab is a
# mismatch when the two sets of groups do not intersect.
GROUPS: dict[str, tuple[str, ...]] = {
    "firewall": ("firewall", "firewalld", "firewall-cmd", "iptables", "nftables", "zone", "port"),
    "selinux": ("selinux", "getenforce", "setenforce", "sestatus", "semanage", "restorecon", "chcon",
                "avc", "audit2allow", "context", "boolean"),
    "ssh": ("ssh", "sshd", "sshd_config", "maxstartups"),
    "time": ("chrony", "chronyd", "ntp", "time", "timesync", "clock", "iburst"),
    "cron": ("cron", "crond", "crontab", "timer", "timers", "at", "atd", "schedule"),
    "lvm": ("lvm", "lvs", "pvs", "vgs", "lvextend", "volume", "pv", "vg", "lv", "storage", "disk",
            "xfs", "ext4", "fstab", "mount", "swap", "partition", "inode", "df", "quota", "raid"),
    "user": ("user", "users", "group", "groups", "useradd", "passwd", "getent", "pam", "faillock",
             "lockout", "login", "chage", "account", "sssd", "ldap", "identity", "logind"),
    "sudo": ("sudo", "sudoers", "visudo", "wheel"),
    "package": ("dnf", "yum", "rpm", "repo", "repos", "subscription", "package", "packages", "module",
                "modules", "stream", "gpgcheck", "patch", "patching", "update", "needs-restarting",
                "automatic"),
    "audit": ("audit", "auditd", "auditctl", "ausearch", "fapolicyd"),
    "log": ("log", "logs", "rsyslog", "journal", "journald", "journalctl", "syslog", "logrotate",
            "coredump"),
    "kdump": ("kdump", "kexec", "vmcore", "crash"),
    "network": ("network", "networking", "nmcli", "ip", "route", "routing", "dns", "resolv",
                "resolved", "nsswitch", "nic", "bond", "bonding", "vlan", "interface", "ping", "curl",
                "proxy", "hostname", "ss", "netstat", "bridge", "team"),
    "boot": ("boot", "grub", "kernel", "dracut", "initramfs", "mbr", "panic", "target", "rescue"),
    "tuning": ("sysctl", "tuned", "swappiness", "somaxconn", "oomd", "limits", "performance", "tune"),
    "service": ("systemd", "systemctl", "service", "services", "unit", "units", "daemon", "execstart"),
    "perm": ("permission", "permissions", "acl", "chmod", "chown", "ownership", "umask", "setfacl",
             "getfacl", "sticky", "setgid", "suid"),
    "process": ("process", "ps", "top", "kill", "signal", "nice", "renice", "pgrep", "cpu", "memory",
                "oom", "hog", "zombie"),
    "web": ("nginx", "httpd", "apache", "web", "http", "https"),
    "db": ("mysql", "mariadb", "postgres", "postgresql", "database"),
    "container": ("podman", "docker", "container", "containers"),
    "virt": ("libvirt", "libvirtd", "kvm", "virsh", "iscsi", "iscsid", "multipath", "multipathd",
             "nfs", "autofs", "cockpit", "postfix", "mail"),
    "crypto": ("crypto", "policy", "openssl", "tls", "certificate", "ssl", "fips"),
    "shell": ("shell", "script", "bash", "sh", "variable", "variables", "conditionals", "loops",
              "functions", "pipes", "pipe", "pipefail", "trap", "glob", "quoting", "heredoc",
              "getopts", "arithmetic", "array", "subshell", "set", "exit", "eval", "ifs", "stdin",
              "stdout", "redirect", "redirection", "parsing", "regex", "sed", "awk", "text", "find",
              "xargs", "mktemp", "lockfile", "signal", "wait", "background", "readonly", "command",
              "substitution", "positional", "shift", "unset", "unbound", "printf", "echo", "date",
              "tar", "rsync", "source", "cd", "rm", "curl"),
}
WORD_TO_GROUPS: dict[str, set[str]] = {}
for _g, _words in GROUPS.items():
    for _w in _words:
        WORD_TO_GROUPS.setdefault(_w, set()).add(_g)

# Commands/services in check.sh -> the group they grade.
SUBJECT_COMMANDS = {
    "firewall-cmd": "firewall", "iptables": "firewall", "getenforce": "selinux", "sestatus": "selinux",
    "semanage": "selinux", "restorecon": "selinux", "ausearch": "audit", "auditctl": "audit",
    "crontab": "cron", "getfacl": "perm", "setfacl": "perm", "stat": "perm", "lvs": "lvm", "pvs": "lvm",
    "vgs": "lvm", "df": "lvm", "lsblk": "lvm", "mount": "lvm", "findmnt": "lvm", "getent": "user",
    "id": "user", "visudo": "sudo", "sudo": "sudo", "dnf": "package", "rpm": "package", "yum": "package",
    "nmcli": "network", "ip": "network", "ss": "network", "ping": "network", "dig": "network",
    "curl": "web", "chronyc": "time", "timedatectl": "time", "sysctl": "tuning", "tuned-adm": "tuning",
    "journalctl": "log", "grep": None, "ps": "process", "pgrep": "process", "kill": "process",
    "bash": "shell", "shellcheck": "shell",
}
SERVICE_GROUP = {
    "firewalld": "firewall", "auditd": "audit", "chronyd": "time", "ntpd": "time", "sshd": "ssh",
    "sssd": "user", "rsyslog": "log", "crond": "cron", "atd": "cron", "nginx": "web", "httpd": "web",
    "mysqld": "db", "mariadb": "db", "postgresql": "db", "postfix": "virt", "cockpit": "virt",
    "cockpit.socket": "virt", "libvirtd": "virt", "iscsid": "virt", "multipathd": "virt",
    "nfs-server": "virt", "tuned": "tuning", "systemd-oomd": "tuning", "systemd-resolved": "network",
    "NetworkManager": "network", "fapolicyd": "audit", "docker": "container", "podman": "container",
    "kdump": "kdump", "systemd-journald": "log", "dnf-automatic": "package", "dnf-automatic.timer": "package",
}
STOP = {"lab", "build", "learn", "operate", "troubleshoot", "production", "security", "automation",
        "observability", "fix", "broken", "down", "missing", "wrong", "not", "the", "a", "in", "of",
        "to", "and", "for", "with", "on", "is", "are", "be", "by", "or", "no", "do", "rhel", "linux",
        "academy", "shell", "script"}


def words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9_.\-]+", (text or "").lower()) if w]


def topic_groups(slug: str, title: str, objectives: list[str], tech: str) -> set[str]:
    """Groups named by the lab's own slug and title (objectives are generic in templates)."""
    s = re.sub(r"^academy-[a-z\-]*?-\d{3}-(learn|build|operate|troubleshoot|production|security|automation|"
               r"observability|scale|migrate|optimize)-", "", slug)
    toks = set(words(s.replace("-", " ") + " " + re.sub(r"—.*$", "", title)))
    toks |= {t.replace("-", "") for t in toks}
    groups: set[str] = set()
    for t in toks:
        if tech == "shell-script" and t in ("shell", "script", "bash", "sh"):
            continue
        groups |= WORD_TO_GROUPS.get(t, set())
    for svc, g in SERVICE_GROUP.items():
        if svc.lower().replace(".socket", "") in toks:
            groups.add(g)
    return groups


def grader_subjects(check_sh: str) -> tuple[set[str], list[str]]:
    groups: set[str] = set()
    things: list[str] = []
    for raw in check_sh.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line in ("exit 0", "fi", "else", "then"):
            continue
        if re.search(r"systemctl\s+is-failed\s+--quiet\b", line):
            things.append("unit:<none-named>")  # asks if ANY unit failed, names nothing
            groups.add("service")
            continue
        m = re.search(r"systemctl\s+(?:is-active|is-enabled|status|is-failed)\s+(?:--quiet\s+)?([A-Za-z][\w.@\-]*)", line)
        if m:
            unit = m.group(1)
            things.append(f"unit:{unit}")
            g = SERVICE_GROUP.get(unit) or SERVICE_GROUP.get(unit.split(".")[0])
            groups.add(g or "service")
            continue
        for cmd in re.findall(r"[A-Za-z][\w.\-]*", line):
            g = SUBJECT_COMMANDS.get(cmd)
            if g and cmd not in ("sudo", "bash", "grep", "stat", "ip", "curl"):
                groups.add(g)
                things.append(f"cmd:{cmd}")
            elif g and re.search(rf"(?:^|[|;&(]\s*|\$\(|!\s*|sudo\s+){re.escape(cmd)}\b", line):
                groups.add(g)
                things.append(f"cmd:{cmd}")
        for path in re.findall(r"(/(?:etc|var|opt|srv|home|usr|root|tmp|data|mnt)[\w./\-]*)", line):
            things.append(f"path:{path}")
            for w in words(path.replace("/", " ").replace("_", " ").replace(".", " ")):
                groups |= WORD_TO_GROUPS.get(w, set())
    return groups, things


VACUOUS_HIDDEN = re.compile(
    r"^\s*(assert\s*\(\s*true\s*\)|assert\s*\(\s*typeof\s+\w+\s*===?\s*[\"']function[\"'][^;]*\|\|[^;]*\)|"
    r"assert\s*\(\s*1\s*===?\s*1\s*\))\s*;?\s*$")


def static_flags(tech: str, slug: str, data: dict, check_sh: str) -> dict:
    flags: dict = {}
    title = str(data.get("title") or "")
    objectives = [str(o) for o in (data.get("objectives") or [])]
    flags["coding"] = bool(data.get("coding_mode"))
    tasks = data.get("tasks") or []
    vtypes = sorted({str((t.get("validation") or {}).get("type", "")) for t in tasks if isinstance(t, dict)})
    flags["validation_types"] = vtypes
    topics = topic_groups(slug, title, objectives, tech)
    subjects, things = grader_subjects(check_sh)
    flags["topics"] = sorted(topics)
    flags["subjects"] = sorted(subjects)
    flags["grader_things"] = things[:6]
    flags["mismatch"] = False
    if not flags["coding"]:
        if topics and subjects and not (topics & subjects):
            flags["mismatch"] = True
        named_unit = any(t.startswith("unit:") and t != "unit:<none-named>" for t in things)
        if "service" in topics and named_unit:
            flags["mismatch"] = False  # a systemd-services lab grading a named unit is on topic
        if "unit:<none-named>" in things:
            # "is any unit failed" says nothing about the lab's topic
            flags["mismatch"] = True
        if not topics and tech == "shell-script":
            # a shell lab graded by a system-service probe is never about the script
            if subjects & {"service", "firewall", "audit", "time", "log"}:
                flags["mismatch"] = True
    flags["marker"] = bool(
        re.search(r"FIXED-OK|broken configuration for|grep\s+-q\s+['\"]?(FIXED|DONE|OK)", check_sh))
    flags["masked"] = bool(re.search(r"^\s*exit 0\s*$", check_sh, re.M)) and not re.search(
        r"\|\|\s*exit\s+[1-9]|exit\s+1|\bif\b", check_sh)
    vac = False
    if flags["coding"]:
        spec = data.get("coding_spec") or {}
        lang = str(spec.get("language") or "").lower()
        hidden = spec.get("hidden_tests") or []
        codes = [str(h.get("code", "")) for h in hidden if isinstance(h, dict)]
        n_vac = sum(1 for c in codes if VACUOUS_HIDDEN.match(c))
        flags["hidden_tests"] = len(codes)
        flags["hidden_vacuous"] = n_vac
        if tech == "shell-script" and lang not in ("bash", "shell", "sh"):
            flags["lang"] = lang
            vac = True
        if codes and n_vac >= max(1, len(codes) // 2):
            vac = True
    flags["vacuous"] = vac
    return flags


# --- simulated validation (REAL code path) -----------------------------------
def _sim_probe(args: tuple) -> dict:
    slug, sim_type, tech, check_sh, coding, solution_cmds = args
    out = {"untouched": None, "untouched_msg": "", "dead": False, "fix_flips": None, "sim_error": ""}
    if coding:
        out["untouched"] = None  # graded by hidden tests, never by the simulator
        out["untouched_msg"] = "coding_mode: hidden tests"
        return out
    try:
        import django
        django.setup()
        from apps.labs.provisioner.simulation.state_assertions import evaluate_slug_assertions  # noqa: F401
        from apps.labs.provisioner.simulation.sim_types import infer_sim_type
        from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
        from apps.labs.provisioner.simulation.validation import (
            resolve_simulation_validation_script, validate_simulation_state)
        st = infer_sim_type(sim_type, slug=slug, technology=tech)
        eng = UnifiedSimulationEngine(slug, st)
        script = resolve_simulation_validation_script(slug, check_sh)
        ok, msg = validate_simulation_state(eng.shell.state, script, engine=eng)
        out["untouched"], out["untouched_msg"] = bool(ok), str(msg)[:160]
        if not ok and ("No validation checks matched" in msg or "command not found" in msg
                       or "not configured" in msg or msg == "NO_VALIDATION_SCRIPT"):
            out["dead"] = True
        units = re.findall(r"systemctl\s+is-active\s+([\w.@\-]+)", check_sh)
        if not ok and solution_cmds and not (units and all(re.fullmatch(r"systemctl is-active [\w.@\-]+", c.strip()) for c in solution_cmds)):
            # the scenario's own documented remediation (solution.commands_run), replayed in the same session
            for c in solution_cmds:
                if c.strip() and not c.strip().startswith("#"):
                    eng.shell.run(c)
            ok3, msg3 = validate_simulation_state(eng.shell.state, script, engine=eng)
            # most commands_run entries are placeholders (`bash check.sh`, `firewall-cmd --list-ports`), so a replay that
            # does not pass proves nothing; only a pass counts, as positive evidence that the grader can be satisfied.
            if ok3:
                out["fix_flips"] = True
                out["fix_msg"] = "documented solution passes"
        elif units and not ok:
            for u in sorted(set(units)):
                eng.shell.run(f"systemctl enable --now {u}")
            ok2, msg2 = validate_simulation_state(eng.shell.state, script, engine=eng)
            out["fix_flips"] = bool(ok2)
            out["fix_msg"] = str(msg2)[:120]
    except Exception as exc:  # noqa: BLE001
        out["sim_error"] = f"{type(exc).__name__}: {exc}"[:200]
    return out


def load(tech: str):
    import yaml
    base = ROOT / "scenarios" / tech
    for d in sorted(base.iterdir()):
        y = d / "scenario.yaml"
        if not y.is_file():
            continue
        data = yaml.safe_load(y.read_text(encoding="utf-8")) or {}
        if data.get("is_active") is False:
            continue
        check = d / "check.sh"
        yield d.name, data, (check.read_text(encoding="utf-8") if check.is_file() else "")


def primary(rec: dict) -> str:
    if rec.get("untouched") is True:
        return "untouched"
    if rec.get("dead"):
        return "dead"
    if rec["marker"]:
        return "marker"
    if rec["mismatch"]:
        return "mismatch"
    if rec["vacuous"]:
        return "vacuous"
    if rec.get("fix_flips") is False:
        return "dead"
    return "sound"


def evidence(rec: dict) -> str:
    """How strongly a `sound` verdict is supported."""
    if rec.get("fix_flips") is True:
        return "fix-verified"
    if rec.get("untouched") is False:
        return "fails-untouched"
    return "heuristic-only"


def registry_slugs() -> set:
    """Labs graded in-process on the host's state (linux_labs.LABS); they are not judged by check.sh heuristics."""
    try:
        import django
        django.setup()
        from apps.labs.provisioner.simulation.linux_labs import LABS
        return set(LABS)
    except Exception:  # noqa: BLE001
        return set()


def audit(techs, run_sim=True, workers=4):
    rows = []
    jobs = []
    reg = registry_slugs()
    for tech in techs:
        for slug, data, check in load(tech):
            if slug in reg:
                rows.append({"tech": tech, "slug": slug, "title": data.get("title", ""), "sim_type": data.get("simulation_type", ""),
                             "coding": False, "mismatch": False, "marker": False, "masked": False, "vacuous": False, "topics": [],
                             "subjects": [], "grader_things": [], "validation_types": [], "untouched": None, "dead": False,
                             "verdict": "registry", "evidence": "graded on host state / by running the script"})
                continue
            rec = {"tech": tech, "slug": slug, "title": data.get("title", ""),
                   "sim_type": data.get("simulation_type", "generic")}
            rec.update(static_flags(tech, slug, data, check))
            rows.append(rec)
            sol = (data.get("solution") or {}).get("commands_run") or []
            jobs.append((slug, rec["sim_type"], tech, check, rec["coding"], [str(x) for x in sol]))
    probe_rows = [r for r in rows if r.get("verdict") != "registry"]
    if run_sim:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            for rec, res in zip(probe_rows, ex.map(_sim_probe, jobs, chunksize=4)):
                rec.update(res)
    for rec in probe_rows:
        rec["verdict"] = primary(rec)
        rec["evidence"] = evidence(rec) if rec["verdict"] == "sound" else ""
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tech", action="append", choices=TECHS)
    ap.add_argument("--json")
    ap.add_argument("--list", action="store_true", help="print one line per scenario")
    ap.add_argument("--no-sim", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    techs = a.tech or list(TECHS)
    rows = audit(techs, run_sim=not a.no_sim, workers=a.workers)
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1))
    print(f"{'technology':<12} {'active':>6} | {'mismatch':>8} {'marker':>6} {'untouched':>9} {'dead':>5} "
          f"{'vacuous':>7} {'masked':>6} | {'primary: sound':>14} {'retire':>6}   (registry labs, graded on state, are excluded from the flags)")
    tot = Counter()
    for tech in techs:
        rs = [r for r in rows if r["tech"] == tech]
        c = Counter()
        for r in rs:
            c["n"] += 1
            c["mismatch"] += r["mismatch"]
            c["marker"] += r["marker"]
            c["untouched"] += r.get("untouched") is True
            c["dead"] += bool(r.get("dead")) or r.get("fix_flips") is False
            c["vacuous"] += r["vacuous"]
            c["masked"] += r["masked"]
            c["sound"] += r["verdict"] == "sound"
            c["registry"] += r["verdict"] == "registry"
        print(f"{tech:<12} {c['n']:>6} | {c['mismatch']:>8} {c['marker']:>6} {c['untouched']:>9} "
              f"{c['dead']:>5} {c['vacuous']:>7} {c['masked']:>6} | {c['sound']:>14} {c['n'] - c['sound'] - c['registry']:>6}")
        tot.update(c)
        by = Counter(r["verdict"] for r in rs)
        print("   primary verdict:", dict(sorted(by.items())))
        ev = Counter(r["evidence"] for r in rs if r["verdict"] == "sound")
        print("   sound evidence :", dict(sorted(ev.items())))
    print(f"{'TOTAL':<12} {tot['n']:>6} | {tot['mismatch']:>8} {tot['marker']:>6} {tot['untouched']:>9} "
          f"{tot['dead']:>5} {tot['vacuous']:>7} {tot['masked']:>6} | {tot['sound']:>14} {tot['n'] - tot['sound'] - tot['registry']:>6}")
    errs = [r for r in rows if r.get("sim_error")]
    if errs:
        print(f"\nsim errors: {len(errs)} (first: {errs[0]['slug']}: {errs[0]['sim_error']})")
    if a.list:
        for r in rows:
            print(f"{r['verdict']:<10} {r['tech']:<11} {r['slug']:<58} subj={','.join(r['subjects']) or '-':<22} "
                  f"topic={','.join(r['topics']) or '-':<22} untouched={r.get('untouched')} "
                  f"{r.get('untouched_msg', '')[:60]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
