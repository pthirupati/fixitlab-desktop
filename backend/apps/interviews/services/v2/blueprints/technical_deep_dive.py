"""Technical deep dive: role and technology specific depth ladders built from the in-module banks.

Track choice comes from the profile (primary technology, role, skills).  The primary track gets most slots; the opener at the
candidate's level leads each ladder (opener -> probe -> harder probe -> edge case).  Rubrics stay private in ``Question.rubric``.
"""

from __future__ import annotations

import re

from ..types import Question
from . import tech_bank_data, tech_bank_fde, tech_bank_infra, tech_bank_platform
from ._common import Ctx, entry, make_question, safe_fragment

AGENDA = "talk through some hands-on technical problems, going a level deeper where it's useful"

BANK: dict[str, list[tuple]] = {}
DEFAULT_CLARS: dict[str, dict[str, str]] = {}
for _mod in (tech_bank_infra, tech_bank_platform, tech_bank_data, tech_bank_fde):
    for _track, _entries in _mod.TRACKS.items():
        BANK[_track] = _entries
        DEFAULT_CLARS[_track] = _mod.DEFAULT_CLAR

TRACK_ORDER = ["linux", "sre", "devops", "kubernetes", "cloud", "networking", "security", "appsec", "blueteam", "offensive", "cloudsec",
               "database", "fde", "backend"]

RELATED = {
    "linux": ["sre", "devops"], "sre": ["devops", "kubernetes"], "devops": ["kubernetes", "cloud"], "kubernetes": ["devops", "cloud"],
    "cloud": ["networking", "security"], "networking": ["linux", "security"], "security": ["blueteam", "appsec"],
    "appsec": ["security", "backend"], "blueteam": ["security", "linux"], "offensive": ["appsec", "networking"],
    "cloudsec": ["security", "cloud"],
    "database": ["backend", "linux"], "backend": ["database", "devops"], "fde": ["backend", "cloud"],
}

_KEYWORDS = {
    "linux": ["linux", "rhel", "redhat", "red hat", "ubuntu", "centos", "bash", "sysadmin", "unix", "systemd"],
    "sre": ["sre", "reliability", "observability", "prometheus", "grafana", "on-call", "oncall", "monitoring", "incident", "slo"],
    "devops": ["devops", "jenkins", "ci/cd", "cicd", "ci_cd", "terraform", "ansible", "gitlab", "github actions", "argocd", "pipeline", "git", "iac"],
    "kubernetes": ["kubernetes", "k8s", "helm", "eks", "gke", "aks", "openshift", "docker", "container"],
    "cloud": ["aws", "azure", "gcp", "cloud", "ec2", "s3", "lambda", "digitalocean"],
    "networking": ["network", "cisco", "bgp", "dns", "tcp", "load balanc", "f5", "firewall", "routing", "nginx"],
    "security": ["security", "cyber", "vault", "iam"],
    "appsec": ["appsec", "application security", "devsecops", "secure code"],
    "blueteam": ["soc ", "soc analyst", "siem", "blue team", "incident response", "detection engineer", "dfir"],
    "offensive": ["pentest", "penetration", "red team", "offensive security", "ethical hack"],
    "cloudsec": ["cloud security", "cspm", "cnapp"],
    "database": ["database", "sql", "postgres", "mysql", "mongodb", "oracle", "redis", "dba", "kafka", "rabbitmq"],
    "fde": ["forward deployed", "forward-deployed", "fde"],
    "backend": ["backend", "back-end", "python", "java", "golang", "node", "django", "api", "spring", "software engineer", "developer"],
}


def _words(profile: dict) -> tuple[str, str]:
    p = profile or {}
    primary = " ".join(str(p.get(k) or "") for k in ("primary_technology_name", "technology", "role", "role_title", "target_role")).lower()
    parsed = p.get("resume_parsed") or {}
    rest_parts = [str(s) for s in (parsed.get("skills_detected") or [])] + [str(s) for s in (p.get("secondary_technologies") or [])]
    return primary, " ".join(rest_parts).lower()


def pick_tracks(profile: dict, limit: int = 3) -> list[str]:
    """Ordered tracks (primary first).  Deterministic: ties break on TRACK_ORDER."""
    primary, rest = _words(profile)
    scores = {}
    for track, kws in _KEYWORDS.items():
        s = 0
        for kw in kws:
            if re.search(r"(?<![a-z])" + re.escape(kw), primary):
                s += 3
            if re.search(r"(?<![a-z])" + re.escape(kw), rest):
                s += 1
        scores[track] = s
    ranked = sorted((t for t in TRACK_ORDER if scores[t] > 0), key=lambda t: (-scores[t], TRACK_ORDER.index(t)))
    if not ranked:
        ranked = ["devops", "linux", "kubernetes"]
    for t in list(ranked):  # pad with neighbouring tracks so one-technology profiles still get a varied round
        for rel in RELATED[t]:
            if rel not in ranked:
                ranked.append(rel)
    return ranked[:limit]


def _question_from(track: str, e: tuple) -> Question:
    slug, d, text, sigs, anti, p1, p2, p3, clar = e
    clars = dict(DEFAULT_CLARS[track])
    clars.update(clar)
    return make_question(
        f"tech.{track}.{slug}", text, "tech_opener", track, d, signals=sigs, anti=anti,
        probes=[("shallow", p1), ("strong", p2), ("very_strong", p3)], clarifications=clars,
        extra_rubric={"track": track},
    )


def all_questions() -> list[Question]:
    return [_question_from(t, e) for t, es in BANK.items() for e in es]


def _choose(track: str, level: int, k: int, rng, used: set[str]) -> list[Question]:
    cands = [e for e in BANK[track] if f"tech.{track}.{e[0]}" not in used]
    target = {1: 1.3, 2: 2.3, 3: 3.1, 4: 3.8}.get(level, 2.3)  # a touch above the label so ties go to the harder rung
    near = [e for e in cands if abs(e[1] - level) <= 1]
    if len(near) >= k:
        cands = near  # stay inside the level window; harder/easier rungs come from the probe ladder
    order = sorted(cands, key=lambda e: (round(abs(e[1] - target), 2), rng.random()))
    return [_question_from(track, e) for e in order[:k]]


WARMUP = [
    make_question("tech.warm.daily", "To start, what kind of systems or technology are you working with day to day?", "warmup",
                  "intro", 1, clarifications={"scope": "Just a quick picture of your current work, no need for detail yet."}),
    make_question("tech.warm.enjoy", "What's a technical problem you've enjoyed working on recently?", "warmup", "intro", 1,
                  clarifications={"scope": "Anything you found interesting, big or small."}),
]

MENTION_FALLBACK = make_question(
    "tech.mention", "Pick a tool or system from your recent work that you know well, and tell me about the trickiest problem you've had with it.",
    "tech_mention", "tech_mention", 3,
    clarifications={"scope": "Whatever you know best is fine."},
    probes=[("shallow", "What did you try first, and what did you learn from that?")],
)


def resolve_mention(memory, level: int) -> Question | None:
    """Dynamic opener from a technology the candidate actually mentioned (memory facts of kind 'tech')."""
    facts = [f for f in (getattr(memory, "facts", None) or []) if isinstance(f, dict) and f.get("kind") == "tech"]
    for f in reversed(facts):
        val = safe_fragment(f.get("value"), 3)
        if val:
            from ._common import short_hash
            q = make_question(
                f"tech.mention.{short_hash(val.lower())}",
                f"You mentioned {val}. What's the trickiest problem you've had to solve with it?",
                "tech_mention", "tech_mention", min(4, max(2, level)),
                clarifications={"scope": "Any real problem will do; walk me through what happened."},
                probes=[("shallow", "What did you try first, and what did you learn from that?"),
                        ("strong", "How would you stop that problem happening again?")],
            )
            return q
    return None


def build(ctx: Ctx) -> dict:
    tracks = pick_tracks(ctx.profile)
    target = max(3, round(ctx.core_minutes / 4.0))
    pool_size = target + 3
    shares = [0.6, 0.25, 0.15][: len(tracks)]
    total = sum(shares)
    counts = [max(1, round(pool_size * s / total)) for s in shares]
    while sum(counts) < pool_size:
        counts[0] += 1
    used: set[str] = set()
    per_track: list[list[Question]] = []
    for track, k in zip(tracks, counts):
        qs = _choose(track, ctx.level, min(k, len(BANK[track])), ctx.rng("tech", track), used)
        used.update(q.id for q in qs)
        per_track.append(qs)
    # Interleave: primary leads, then secondaries; inside the pool order is easier-first so the round warms up.
    merged: list[Question] = []
    idx = 0
    while any(per_track):
        for lst in per_track:
            if lst:
                merged.append(lst.pop(0))
        idx += 1
    head = sorted(merged[:3], key=lambda q: q.difficulty)
    merged = head + merged[3:]
    core = []
    for i, q in enumerate(merged):
        tier = 1 if i < 3 else 2 if i < target else 3
        core.append(entry(q, tier, 4.0 if q.difficulty >= 3 else 3.5, flex=True))
    # a dynamic slot after the second opener, trimmed first when short on time
    core.insert(2, entry(MENTION_FALLBACK, 3, 3.5, flex=False, dynamic="tech_mention"))
    return {"warmup": WARMUP, "core": core}
