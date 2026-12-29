"""Course pictures and prose repairs for seeded tutorial text.

Also removes the generated appendices that older seeds added to lesson bodies.
"""
from __future__ import annotations

import re
from functools import lru_cache

ENRICHMENT_HEADER = "## Architecture, commands & reference"
LEGACY_ENRICHMENT_HEADERS = (
    "## Cheat-sheet, diagram, and practice",
    ENRICHMENT_HEADER,
)

# Old auto-appended mermaid that showed up on every lesson.
_LEGACY_GENERIC_MERMAID = re.compile(
    r"\n+```mermaid\nflowchart LR\n\s+concept\[Core concept\].*?```\s*",
    re.DOTALL | re.I,
)

# Line-wrap hyphenation repairs (soft hyphen across a space or a newline).
_HYPHEN_SPACE_RE = re.compile(r"(\w)- (\w)")
_HYPHEN_NEWLINE_RE = re.compile(r"(\w)-\n(\w)")

# Common seed typos / missing spaces. Precompiled once at import time so the
# per-section enrichment loop (16k+ sections during a full seed) does not pay
# regex-compile/lookup cost on every call — this was the dominant seed hot path.
_PROSE_FIX_SPECS = (
    (r"\btutorela\b", "tutorial"),
    (r"\btutorelas\b", "tutorials"),
    (r"\bmnay\b", "many"),
    (r"\beperince\b", "experience"),
    (r"\btechnolpogy\b", "technology"),
    (r"\bscinario\b", "scenario"),
    (r"\bscinarios\b", "scenarios"),
    (r"\bscinarp\b", "script"),
    (r"\bceritifate\b", "certificate"),
    (r"\bconfiguraton\b", "configuration"),
    (r"\bconfigura\s*tion\b", "configuration"),
    (r"\barchitecure\b", "architecture"),
    (r"\bfrom ero\b", "from zero"),
    (r"\bsratch\b", "scratch"),
    (r"\bteh\b", "the"),
    (r"\bwiht\b", "with"),
    (r"\btaht\b", "that"),
    (r"\bhte\b", "the"),
    (r"\brecieve\b", "receive"),
    (r"\boccured\b", "occurred"),
    (r"\bseperate\b", "separate"),
    (r"\bdefinately\b", "definitely"),
    (r"\benviroment\b", "environment"),
    (r"\bparamaters\b", "parameters"),
    (r"\bpriviledge\b", "privilege"),
    (r"\bauthentica\s*tion\b", "authentication"),
    (r"\bauthoriza\s*tion\b", "authorization"),
)
_PROSE_FIXES = tuple(
    (re.compile(pat, re.I), repl) for pat, repl in _PROSE_FIX_SPECS
)

# Single-pass equivalent of the per-pattern loop above: one compiled alternation
# scanned once over the body instead of ~40 separate full-text passes. Each typo
# token is distinct and non-chaining, so first-alternative-wins matching yields
# the same result as applying the patterns in sequence. Replacement is resolved
# by normalizing the matched text (lowercase + collapse the two ``\s*`` gaps)
# and looking it up in a dict — preserving byte-identical output.
_PROSE_FIX_LOOKUP = {
    "tutorela": "tutorial",
    "tutorelas": "tutorials",
    "mnay": "many",
    "eperince": "experience",
    "technolpogy": "technology",
    "scinario": "scenario",
    "scinarios": "scenarios",
    "scinarp": "script",
    "ceritifate": "certificate",
    "configuraton": "configuration",
    "configuration": "configuration",  # matches ``configura\s*tion``
    "architecure": "architecture",
    "from ero": "from zero",
    "sratch": "scratch",
    "teh": "the",
    "wiht": "with",
    "taht": "that",
    "hte": "the",
    "recieve": "receive",
    "occured": "occurred",
    "seperate": "separate",
    "definately": "definitely",
    "enviroment": "environment",
    "paramaters": "parameters",
    "priviledge": "privilege",
    "authentication": "authentication",  # matches ``authentica\s*tion``
    "authorization": "authorization",  # matches ``authoriza\s*tion``
}
_PROSE_FIX_COMBINED = re.compile(
    "|".join(f"(?:{pat})" for pat, _ in _PROSE_FIX_SPECS), re.I
)
_WS_RE = re.compile(r"\s+")


def _prose_fix_sub(match: re.Match) -> str:
    # Resolve the replacement for a matched typo token. Try the raw lowercased
    # text first (covers "from ero" whose key keeps its space), then the
    # whitespace-collapsed form (covers the ``\s*`` gaps in configura/authentica/
    # authoriza patterns, e.g. "configura tion" -> "configuration").
    text = match.group(0)
    lower = text.lower()
    repl = _PROSE_FIX_LOOKUP.get(lower)
    if repl is None:
        repl = _PROSE_FIX_LOOKUP.get(_WS_RE.sub("", lower), text)
    # A correctly spelled word keeps its capitals ("Authentication-Results").
    return text if repl.lower() == lower else repl


def strip_auto_enrichment(body: str) -> str:
    """Remove prior enrich_body appendices so content can be refreshed."""
    text = body or ""
    for header in LEGACY_ENRICHMENT_HEADERS:
        idx = text.find(header)
        if idx >= 0:
            text = text[:idx].rstrip()
    text = _LEGACY_GENERIC_MERMAID.sub("\n", text).rstrip()
    return text


def _topic_key(topic: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "-", (topic or "").lower()).strip("-")
    aliases = {
        "rhel-linux": "linux",
        "rhel": "linux",
        "shell-script": "shell",
        "bash": "shell",
        "k8s": "kubernetes",
        "amazon-web-services": "aws",
        "amazon-aws": "aws",
        "github-actions": "devops",
        "gitlab-ci": "devops",
        "jenkins": "devops",
        "argocd": "devops",
        "flux": "devops",
        "prometheus": "monitoring",
        "grafana": "monitoring",
        "mysql": "database",
        "postgresql": "database",
        "postgres": "database",
    }
    return aliases.get(key, key.split("-")[0] if key else "general")


# Illustration assets live in frontend/public/tutorials/illustrations/{key}.svg
_ILLUSTRATION_KEYS = frozenset({
    "linux", "kubernetes", "docker", "aws", "terraform", "ansible", "devops",
    "python", "database", "monitoring", "networking", "security", "windows",
    "vmware", "shell", "javascript", "react", "java", "html", "nodejs", "gpu", "ai",
})

_ILLUSTRATIONS_DIR = None
_TOPIC_TO_COURSE = None


def _illustrations_dir():
    global _ILLUSTRATIONS_DIR
    if _ILLUSTRATIONS_DIR is None:
        from pathlib import Path
        # backend/apps/tutorials/tutorial_enrichment.py -> parents[3] == repo root
        _ILLUSTRATIONS_DIR = (
            Path(__file__).resolve().parents[3]
            / "frontend" / "public" / "tutorials" / "illustrations"
        )
    return _ILLUSTRATIONS_DIR


@lru_cache(maxsize=1)
def _existing_illustration_keys() -> frozenset[str]:
    """Set of illustration keys that have an ``<key>.svg`` on disk.

    Listed once (single directory scan) instead of a per-section filesystem
    ``stat`` — illustration selection happens for every section during seeding.
    """
    import os

    try:
        return frozenset(
            name[:-4]
            for name in os.listdir(_illustrations_dir())
            if name.endswith(".svg")
        )
    except OSError:
        return frozenset()


def _topic_to_course_map() -> dict[str, str]:
    """Map a slugified topic to its primary course_slug (for per-course SVGs).

    Built once from the course catalog; falls back to empty on any import
    failure so illustration selection degrades to the per-key SVG.
    """
    global _TOPIC_TO_COURSE
    if _TOPIC_TO_COURSE is None:
        mapping: dict[str, str] = {}
        try:
            from apps.tutorials.management.commands.course_catalog import (
                all_course_definitions,
            )
            for course in all_course_definitions():
                cs = course.get("course_slug", "")
                ts = re.sub(r"[^a-z0-9]+", "-", (course.get("topic") or "").lower()).strip("-")
                if ts and cs and ts not in mapping:
                    mapping[ts] = cs
        except Exception:
            mapping = {}
        _TOPIC_TO_COURSE = mapping
    return _TOPIC_TO_COURSE


@lru_cache(maxsize=None)
def _illustration_key(topic: str, course_slug: str = "") -> str:
    """Pick the best available SVG: per-course → per-key → general.

    Memoized on (topic, course_slug); existence is checked against a set of
    filenames listed once from disk instead of a per-call ``stat``.
    """
    exists = _existing_illustration_keys()

    cs = re.sub(r"[^a-z0-9]+", "-", (course_slug or "").lower()).strip("-")
    if cs and cs in exists:
        return cs
    ts = re.sub(r"[^a-z0-9]+", "-", (topic or "").lower()).strip("-")
    mapped = _topic_to_course_map().get(ts)
    if mapped and mapped in exists:
        return mapped
    key = _topic_key(topic)
    if key in _ILLUSTRATION_KEYS and key in exists:
        return key
    if key in exists:
        return key
    return "general"


def topic_illustration(topic: str, title: str = "", course_slug: str = "") -> str:
    """Markdown hero image for a lesson — maps each course to its own SVG.

    Prefers the per-course illustration (distinct per course_slug), then the
    per-technology SVG, and finally general.svg only when nothing matches.
    """
    key = _illustration_key(topic, course_slug)
    label = re.sub(r"[^A-Za-z0-9 _-]", "", (title or topic))[:64] or key.title()
    return f"![{label} — architecture overview](/tutorials/illustrations/{key}.svg)"


def fix_broken_prose(text: str) -> str:
    """Repair line-wrap hyphenation and glued words from bulk seeding.

    Fenced code is left alone: a command such as ``label ns test istio-injection- istio.io/rev=x``
    must not be rewritten.
    """
    if not text:
        return text
    parts = _FENCE_RE.split(text)
    # Even items are prose, odd items are the fenced blocks.
    parts[::2] = [_fix_prose(part) for part in parts[::2]]
    return "".join(parts)


_FENCE_RE = re.compile(r"(?ms)(^```.*?^```)")


def _fix_prose(text: str) -> str:
    # configura- tion → configuration (soft hyphen across lines)
    text = _HYPHEN_SPACE_RE.sub(r"\1\2", text)
    text = _HYPHEN_NEWLINE_RE.sub(r"\1\2", text)
    # Common seed typos / missing spaces: one combined alternation scanned once
    # instead of ~40 separate full-text passes (the dominant seed hot path).
    return _PROSE_FIX_COMBINED.sub(_prose_fix_sub, text)
