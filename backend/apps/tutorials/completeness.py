"""Tutorial richness checks and deterministic enrichment helpers.

The public tutorial model intentionally stores lesson content as Markdown-ish
text. These helpers define the required authoring surface without adding a risky
schema migration: diagrams, callouts, tables, shell/code examples, quizzes, and
linked labs are all discoverable from the current Tutorial/TutorialSection
fields and from the deterministic quiz generator.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from apps.tutorials import authored_ops
from .quiz_bank import quiz_for_tutorial
from .tutorial_enrichment import fix_broken_prose, strip_auto_enrichment, topic_illustration

MERMAID_RE = re.compile(r"```mermaid\b", re.I)
CODE_RE = re.compile(r"```(?!mermaid\b)[a-zA-Z0-9_+-]*\n", re.I)
TABLE_RE = re.compile(r"^\s*\|.+\|\s*$\n^\s*\|?[\s:|-]+\|", re.M)
CALLOUT_RE = re.compile(r"^\s*>\s*\[!(NOTE|TIP|WARNING|DANGER|GOTCHA)\]", re.I | re.M)
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
# A ``$``-prefixed command line inside a bash block, with at least one following
# non-command line == a shell block that carries expected output.
SHELL_WITH_OUTPUT_RE = re.compile(
    r"```(?:bash|shell|sh)\s*\n(?:.*\n)*?\s*\$ .+\n(?!\s*\$)(?!```).+", re.I
)

# The lean six-section lesson. Every course module must expose all six.
REQUIRED_SECTION_HINTS = {
    "overview": ("overview",),
    "concepts": ("key concepts", "concept"),
    "walkthrough": ("hands-on walkthrough", "walkthrough", "hands-on"),
    "pitfalls": ("common pitfalls", "pitfall"),
    "assess": ("practice & assess", "practice", "assess", "quiz"),
    "takeaways": ("key takeaways", "takeaway"),
}

# Legacy 20-section headings — if two or more of these still appear, the lesson
# is the old bloated structure and must fail the gate.
LEGACY_SECTION_HEADINGS = (
    "interactive simulations", "projects", "scenario questions",
    "certification exam prep", "enterprise production examples",
    "performance tuning", "real incidents", "root cause analysis",
    "interview questions", "use cases",
)

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[3]
SCENARIOS_ROOT = ROOT / "scenarios"


@dataclass(frozen=True)
class TutorialCompleteness:
    slug: str
    gaps: list[str]


def _section_blob(sections: Iterable) -> str:
    chunks: list[str] = []
    for section in sections:
        chunks.extend([
            getattr(section, "heading", "") or "",
            getattr(section, "body", "") or "",
            getattr(section, "code", "") or "",
        ])
    return "\n\n".join(chunks)


QUIZ_HEADING_HINTS = ("assess", "assessment", "quiz", "checkpoint", "practice & assess")


def has_quiz(tutorial) -> bool:
    for section in tutorial.sections.all():
        heading = (section.heading or "").lower()
        if section.quiz_json or any(k in heading for k in QUIZ_HEADING_HINTS):
            quiz = section.quiz_json or quiz_for_tutorial(tutorial)
            if len(quiz.get("questions") or []) >= 5:
                return True
    return False


def _words_in(body: str, heading: str) -> int:
    """Words of a section, not counting its own heading line or pictures."""
    text = IMAGE_RE.sub("", (body or "").strip())
    return len(text.removeprefix(f"## {heading}").split())


def validate_tutorial(tutorial) -> TutorialCompleteness:
    """Every lesson needs written text, a code block, a five-question quiz and a lab.

    Course modules (``course_slug`` set) also keep the lean six-section structure.
    Diagrams, tables and callouts are not required: a gate that demands them gets
    them generated, and generated filler is what made lessons wrong.
    """
    sections = list(tutorial.sections.all())
    blob = _section_blob(sections)
    headings = " ".join((s.heading or "").lower() for s in sections)
    gaps: list[str] = []

    if not CODE_RE.search(blob) and not any((s.code or "").strip() for s in sections):
        gaps.append("missing code or command block")
    if not has_quiz(tutorial):
        gaps.append("missing 5-question quiz")
    if not tutorial.scenario_slug:
        gaps.append("missing linked lab/scenario_slug")

    if tutorial.course_slug:
        # Reject the old 20-section bloat.
        legacy_hits = [h for h in LEGACY_SECTION_HEADINGS if h in headings]
        if len(legacy_hits) >= 2:
            gaps.append(f"legacy 20-section bloat detected (headings: {', '.join(legacy_hits[:4])}…)")
        if len(sections) > 8:
            gaps.append(f"too many sections ({len(sections)}); lean lesson is 6 (+ optional quiz)")
        for key, aliases in REQUIRED_SECTION_HINTS.items():
            if not any(alias in headings for alias in aliases):
                gaps.append(f"missing required lesson section: {key}")
        for section in sections:
            if _words_in(section.body, section.heading) < 10:
                gaps.append(f"empty section: {section.heading}")

    return TutorialCompleteness(slug=tutorial.slug, gaps=gaps)


def _slugish(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")


# ACTIVE scenario slugs for topics whose technology folder has no usable
# academy-<tech>-001-* lab any more (the backup clone was retired; the PITR restore-plan lab
# is its honest replacement; MongoDB has no active lab, so it shows no lab link). tests/test_seed_references_active.py
# asserts every value is an active scenario.
_TOPIC_FIRST_LAB_OVERRIDES = {
    "database": "database-pitr-restore-plan-from-catalogue",
    "redis": "redis-bind-wrong",
    # academy-rhel-linux-001 (subscription/repos) was retired with no rhel-linux replacement;
    # first graded RHEL lab instead.
    "rhel-linux": "rhel-firewalld-down",
    "packer": "academy-ai-infra-010-integration-packer",
}


def default_linked_lab_slug(topic: str) -> str:
    """Best-effort lab link used by the seeder when a tutorial lacks one."""
    tech = _slugish(topic)
    aliases = {
        "ai": "ai-ml",
        "ai-agents": "ai-ml",
        "ai-engineering": "ai-ml",
        "ai-infrastructure": "ai-infra",
        "ai-infra": "ai-infra",
        "ai-infra-engineering": "ai-infra",
        "argocd": "devops",
        "argocd-gitops": "devops",
        # NOTE: aws / azure / gcp deliberately have NO alias here.
        # They used to map to "terraform", which meant every AWS tutorial linked
        # to a Terraform lab even though scenarios/aws/ holds 420 scenarios of
        # its own (and azure/gcp 150 each). The glob fallback below resolves
        # them correctly on their own — academy-aws-001-learn-ec2,
        # academy-azure-001-learn-virtual-machines,
        # academy-gcp-001-learn-compute-engine. Do not re-add these aliases.
        "backend": "nodejs",
        "backend-api": "nodejs",
        "bare-metal": "baremetal",
        "bash": "shell-script",
        "bitbucket": "devops",
        "cisco": "networking",
        "cloudformation": "terraform",
        "containerd": "docker",
        "css": "html",
        "cybersecurity": "security",
        "devsecops": "security",
        "django": "python",
        "elk": "opentelemetry",
        "express": "nodejs",
        "express-js": "nodejs",
        "fastapi": "python",
        "frontend": "react",

        "git": "devops",
        "github": "devops",
        "gitlab": "devops",
        "helm": "kubernetes",
        "iam": "security",
        "jaeger": "opentelemetry",
        "jenkins": "devops",
        "loki": "grafana",
        "maas": "baremetal",
        "mikrotik": "networking",
        "mongodb": "database",
        "monitoring": "prometheus",
        "next-js": "react",
        "nextjs": "react",
        "nginx": "linux",
        "node-js": "nodejs",
        "openshift": "kubernetes",
        "pfsense": "networking",
        "podman": "docker",
        "pulumi": "terraform",
        "redis": "database",
        "siem": "security",
        "simulation": "datacenter",
        "soc": "security",
        "tempo": "grafana",
        "typescript": "javascript",
        "vyos": "networking",
        "html-css": "html",
        "rhel": "rhel-linux",
    }
    # Topics that share a technology folder but need their own first lab.
    override = _TOPIC_FIRST_LAB_OVERRIDES.get(tech)
    if override:
        return override
    tech = aliases.get(tech, tech)
    candidate = f"academy-{tech}-001-learn-{_topic_first_concept(tech)}"
    if (SCENARIOS_ROOT / tech / candidate / "scenario.yaml").is_file():
        return _active_lab_or_empty(candidate, SCENARIOS_ROOT / tech / candidate / "scenario.yaml", topic)
    matches = sorted((SCENARIOS_ROOT / tech).glob(f"academy-{tech}-001-*/scenario.yaml")) if (SCENARIOS_ROOT / tech).is_dir() else []
    if matches:
        return _active_lab_or_empty(matches[0].parent.name, matches[0], topic)
    # No same-name scenario folder and no alias to one. Returning the Linux
    # users/groups lab here used to be silent, which is how MongoDB, Redis,
    # Jaeger and 9 other topics ended up shipping a Linux lab as their
    # "hands-on" link. Prefer no link over a misleading one: the seeder leaves
    # scenario_slug empty and simply hides the CTA. Log it so a new topic that
    # needs an alias shows up in seed output instead of being papered over.
    logger.warning(
        "default_linked_lab_slug: no scenario for topic %r (resolved tech %r); "
        "leaving the tutorial unlinked. Add an alias in completeness.py or author "
        "scenarios/%s/academy-%s-001-*.",
        topic, tech, tech, tech,
    )
    return ""


def _scenario_yaml_retired(path) -> bool:
    """True when the scenario.yaml opens with ``is_active: false`` (retired clone)."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            head = fh.read(600)
    except OSError:
        return False
    return any(line.strip() == "is_active: false" for line in head.splitlines())


def _active_lab_or_empty(slug: str, yaml_path, topic: str) -> str:
    """Return a startable lab for ``slug``: itself, its mapped replacement, or "".

    Tutorial completion requires the linked lab to be solved, so a retired
    (unstartable) slug here would make the tutorial impossible to finish. A retired
    slug is repointed through ``retired_scenario_map``; with no honest replacement
    the tutorial is left unlinked (the CTA is hidden, completion needs no lab).
    """
    from apps.question_bank.retired_scenario_map import is_retired, replacement_for

    if is_retired(slug):
        replacement = replacement_for(slug)
        if replacement:
            return replacement
        logger.warning("default_linked_lab_slug: %r is retired with no replacement (topic %r)", slug, topic)
        return ""
    if _scenario_yaml_retired(yaml_path):
        logger.warning(
            "default_linked_lab_slug: %r is retired and not in retired_scenario_map "
            "(topic %r); leaving the tutorial unlinked.", slug, topic,
        )
        return ""
    return slug


def _topic_first_concept(tech: str) -> str:
    return {
        "linux": "users-groups",
        "rhel-linux": "subscription-repos",
        "docker": "images-layers",
        "kubernetes": "pods",
        "terraform": "providers",
        "ansible": "inventory",
        "devops": "git-flow",
        "python": "venv",
        "nodejs": "express",
        "react": "components",
        "html": "semantic-html",
        "java": "maven",
        "shell-script": "variables",
        "database": "backup",
        "mysql": "indexes",
        "postgresql": "roles",
        "sqlite": "schema",
        "grafana": "datasources",
        "prometheus": "scrape-config",
        "security": "ssh-hardening",
        "nmap": "tcp-scan",
        "wireshark": "filters",
        "vmware": "vm-lifecycle",
        "windows": "active-directory",
    }.get(tech, "fundamentals")


# The one section that carries the course picture.
_OVERVIEW_HINTS = ("overview", "theory")


def enrich_body(topic: str, title: str, body: str, heading: str = "", is_first: bool = False) -> str:
    """Tidy a section body and give the Overview (or a flat lesson's first section) its picture.

    No text is ever added: whatever a lesson says is written by hand.
    """
    if authored_ops.is_authored(body):
        return body  # fully written: nothing is added
    body = fix_broken_prose(strip_auto_enrichment(body or ""))
    h = (heading or "").lower()
    overview = any(k in h for k in _OVERVIEW_HINTS) and "assess" not in h
    flat_first = is_first and not overview
    if (overview or flat_first) and not IMAGE_RE.search(body):
        return body.rstrip() + "\n\n" + topic_illustration(topic, title)
    return body
