"""Skill map from graded results: what the learner has shown they can do, where checks failed, and what to try next.

A skill is a set of labs (by their tags and names). Each statement is backed by the labs it came from, and a skill with
fewer than ``MIN_LABS`` graded labs says so instead of judging.
"""
from __future__ import annotations

import re

from apps.labs.models import LabSession
from apps.question_bank.models import Scenario

from .attempts import checks
from .models import UserScenarioProgress
from .services import learner_date

MIN_LABS = 3          # fewer graded labs than this in a skill: not enough data
MANY_CHECKS = 3       # passing only on the third check or later counts as trial and error

# id, label, tags, and words matched against the lab's slug
SKILLS = (
    ("disk", "Disks and hardware faults", {"raid", "smart", "disk", "hardware", "thermal"},
     r"disk|raid|smart|drive|psu|dimm|nvme|xid|ecc"),
    ("storage", "Filesystems and storage", {"storage", "lvm", "nfs", "filesystem", "snapshots", "datastore", "lun"},
     r"fstab|lvm|filesystem|mount|inode|nfs|volume|lun|datastore|quota"),
    ("dns", "DNS and name resolution", {"dns"}, r"dns|resolv|bind-zone|coredns"),
    ("network", "Networking and firewalls", {"networking", "firewall", "firewalld", "routing", "vlan", "bgp", "ospf"},
     r"network|route|routing|firewall|iptables|vlan|bgp|ospf|subnet|port-blocked"),
    ("services", "Services and startup", {"systemd", "service", "services", "boot", "scheduler", "cron"},
     r"service|systemd|unit|boot|grub|cron|timer"),
    ("access", "Permissions and identity", {"users", "permissions", "permission", "iam", "rbac", "selinux", "ssh"},
     r"perm|acl|sudo|user|selinux|iam|rbac|ssh|kerberos|ldap"),
    ("tls", "Certificates and TLS", {"tls", "certificates"}, r"tls|cert|https"),
    ("performance", "Processes and performance", {"process", "performance", "latency", "capacity", "sysctl"},
     r"cpu|memory|oom|zombie|latency|slow|load|leak"),
    ("database", "Databases", {"database", "mysql", "postgresql", "sqlite", "redis", "replication", "index"},
     r"sql|database|postgres|mysql|redis|deadlock"),
    ("containers", "Containers and Kubernetes", {"docker", "kubernetes", "probes"}, r"docker|k8s|kube|pod|container|helm"),
    ("backup", "Backup and restore", {"backup", "restore", "retention"}, r"backup|restore|recover"),
    ("monitoring", "Monitoring and alerting", {"monitoring", "observability", "alerts", "prometheus", "grafana"},
     r"alert|prometheus|grafana|metric|monitor"),
)
_COMPILED = [(sid, label, tags, re.compile(rf"(?:^|-)(?:{words})")) for sid, label, tags, words in SKILLS]
LABELS = {sid: label for sid, label, *_ in SKILLS}


def skills_of(slug: str, tags) -> list[str]:
    tags = set(tags)
    return [sid for sid, _label, wanted, words in _COMPILED if tags & wanted or words.search(slug)]


def _scored():
    return Scenario.objects.filter(is_active=True, certification_only=False, technology__isnull=False)


def graded_labs(user) -> list[dict]:
    """One row per lab the learner has had graded: checks that failed before the first pass, hints, outcome."""
    rows: dict[int, dict] = {}
    sessions = (LabSession.objects.filter(user=user).select_related("scenario", "scenario__technology")
                .order_by("started_at"))
    for session in sessions:
        made = checks(session)
        if not made and not session.validation_passed:
            continue
        row = rows.setdefault(session.scenario_id, {
            "scenario": session.scenario, "passed": False, "recorded": False, "failed_checks": 0, "hints": 0,
            "failed_tasks": [], "when": session.started_at})
        row["when"] = session.started_at
        if row["passed"]:
            continue  # how the lab was first solved is what shows the skill; later runs are practice
        row["recorded"] = row["recorded"] or bool(made)
        row["hints"] = max(row["hints"], session.hints_used)
        for check in made:
            if check.get("passed"):
                break
            row["failed_checks"] += 1
            row["failed_tasks"] = check.get("failed") or row["failed_tasks"]
        row["passed"] = session.validation_passed
    # Solved before checks were recorded (or history cleared): known to be solved, not how.
    solved = (UserScenarioProgress.objects.filter(user=user, completed=True)
              .select_related("scenario", "scenario__technology"))
    for progress in solved:
        if progress.scenario_id not in rows:
            rows[progress.scenario_id] = {
                "scenario": progress.scenario, "passed": True, "recorded": False, "failed_checks": 0,
                "hints": progress.hints_used_best, "failed_tasks": [], "when": progress.completed_at}
        else:
            rows[progress.scenario_id]["passed"] = True
    return list(rows.values())


def outcome(row: dict) -> str:
    """clean | helped (hints or a second check) | guessed (many checks) | failed | unknown (solved, how not recorded)."""
    if not row["passed"]:
        return "failed"
    if row["failed_checks"] + 1 >= MANY_CHECKS:
        return "guessed"
    if row["failed_checks"] or row["hints"]:
        return "helped"
    return "clean" if row["recorded"] else "unknown"


def verdict(outcomes: list[str]) -> str:
    if len(outcomes) < MIN_LABS:
        return "not_enough_data"
    total = len(outcomes)
    if outcomes.count("failed") * 2 > total:
        return "not_yet"
    if outcomes.count("guessed") * 2 >= total:
        return "guessing"
    if outcomes.count("clean") * 3 >= total * 2:
        return "can_do"
    return "with_help"


def _statement(label: str, kind: str, outcomes: list[str]) -> str:
    total = len(outcomes)
    clean, failed = outcomes.count("clean"), outcomes.count("failed")
    if kind == "not_enough_data":
        return f"Not enough data: {total} graded lab{'s' if total != 1 else ''}, {MIN_LABS} needed."
    if kind == "can_do":
        return f"You can do this: {clean} of {total} labs passed on the first check without hints."
    if kind == "guessing":
        return (f"You get there by trial and error: {outcomes.count('guessed')} of {total} labs passed only after "
                f"{MANY_CHECKS} or more checks.")
    if kind == "not_yet":
        return f"Not yet: {failed} of {total} labs have not passed a check."
    return f"You get there with retries or hints: {clean} of {total} labs passed cleanly."


def skill_report(user) -> dict:
    labs = graded_labs(user)
    ids = [r["scenario"].pk for r in labs]
    tags: dict[int, set] = {}
    for pk, slug in Scenario.tags.through.objects.filter(scenario_id__in=ids).values_list("scenario_id", "tag__slug"):
        tags.setdefault(pk, set()).add(slug)
    by_skill: dict[str, list[dict]] = {sid: [] for sid in LABELS}
    for row in labs:
        for sid in skills_of(row["scenario"].slug, tags.get(row["scenario"].pk, ())):
            by_skill[sid].append(row)

    solved_ids = {r["scenario"].pk for r in labs if r["passed"]}
    technologies = {r["scenario"].technology_id for r in labs} - {None}
    candidates = _candidates(technologies, solved_ids)

    skills = []
    for sid, label in LABELS.items():
        rows = sorted(by_skill[sid], key=lambda r: r["when"] or r["scenario"].created_at, reverse=True)
        outcomes = [outcome(r) for r in rows]
        kind = verdict(outcomes)
        skills.append({
            "id": sid, "label": label, "verdict": kind, "graded": len(rows),
            "statement": _statement(label, kind, outcomes),
            "evidence": [{
                "slug": r["scenario"].slug, "title": r["scenario"].title, "outcome": o,
                "failed_checks": r["failed_checks"] if r["recorded"] else None, "hints": r["hints"],
                "failed_tasks": r["failed_tasks"][:3] if o != "clean" else [],
                "date": learner_date(r["when"]).isoformat() if r["when"] else "",
            } for r, o in list(zip(rows, outcomes))[:8]],
            "next": [] if kind == "can_do" else candidates.get(sid, [])[:3],
        })
    order = {"not_yet": 0, "guessing": 1, "with_help": 2, "can_do": 3, "not_enough_data": 4}
    skills.sort(key=lambda s: (order[s["verdict"]], -s["graded"], s["label"]))
    weak = next((s for s in skills if s["verdict"] in ("not_yet", "guessing", "with_help") and s["next"]), None)
    unseen = next((s for s in skills if s["verdict"] == "not_enough_data" and s["next"]), None)
    focus = weak or unseen
    return {
        "graded_labs": len(labs), "min_labs": MIN_LABS, "skills": skills,
        "next_step": None if focus is None else {
            "skill": focus["label"], "lab": focus["next"][0],
            "reason": focus["statement"] if focus is weak else
            f"There is not enough data on this skill yet ({focus['graded']} graded labs).",
        },
    }


def _candidates(technologies: set, solved: set) -> dict[str, list[dict]]:
    """Unsolved scored labs per skill, easiest first, from the technologies already worked in (Linux if none)."""
    pool = _scored().exclude(pk__in=solved)
    pool = pool.filter(technology_id__in=technologies) if technologies else pool.filter(technology__slug="linux")
    pool = list(pool.values_list("pk", "slug", "title", "difficulty"))
    tags: dict[int, set] = {}
    links = Scenario.tags.through.objects.filter(scenario_id__in=[p[0] for p in pool])
    for pk, slug in links.values_list("scenario_id", "tag__slug"):
        tags.setdefault(pk, set()).add(slug)
    rank = {"easy": 0, "medium": 1, "hard": 2, "expert": 3}
    out: dict[str, list[dict]] = {}
    for pk, slug, title, difficulty in sorted(pool, key=lambda p: (rank.get(p[3], 4), p[1])):
        for sid in skills_of(slug, tags.get(pk, ())):
            if len(out.setdefault(sid, [])) < 3:
                out[sid].append({"slug": slug, "title": title, "difficulty": difficulty})
    return out
