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
from apps.tutorials.notes_code import lesson_for
from apps.tutorials.notes_dev import added_text
from .quiz_bank import quiz_for_tutorial
from .tutorial_enrichment import (
    ENRICHMENT_HEADER,
    architecture_diagram,
    fix_broken_prose,
    reference_table,
    shell_practice_block,
    strip_auto_enrichment,
    topic_illustration,
)

MERMAID_RE = re.compile(r"```mermaid\b", re.I)
CODE_RE = re.compile(r"```(?!mermaid\b)[a-zA-Z0-9_+-]*\n", re.I)
TABLE_RE = re.compile(r"^\s*\|.+\|\s*$\n^\s*\|?[\s:|-]+\|", re.M)
CALLOUT_RE = re.compile(r"^\s*>\s*\[!(NOTE|TIP|WARNING|DANGER|GOTCHA)\]", re.I | re.M)
SHELL_RE = re.compile(r"```(bash|shell|sh)\b", re.I)
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
FLOWCHART_RE = re.compile(r"```mermaid\s*\n\s*flowchart\b", re.I)
SEQUENCE_RE = re.compile(r"```mermaid\s*\n\s*sequenceDiagram\b", re.I)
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


def validate_tutorial(tutorial) -> TutorialCompleteness:
    """Validate a tutorial against the lean six-section structure.

    Course modules (``course_slug`` set) are held to the full new contract:
    exactly six sections, exactly one architecture (flowchart) diagram + one
    sequenceDiagram, a shell block with expected output, a 5-question quiz, a
    linked lab, and >=2 callouts — and they FAIL if the old 20-section bloat or
    duplicate diagrams are present.

    Flat/standalone tutorials (no ``course_slug``) keep the looser contract: the
    required rich blocks must appear somewhere in the lesson.
    """
    sections = list(tutorial.sections.all())
    blob = _section_blob(sections)
    lower = blob.lower()
    headings = " ".join((s.heading or "").lower() for s in sections)
    is_course_module = bool(tutorial.course_slug)
    gaps: list[str] = []

    # Written notes may add their own diagrams; the limit is on the generated lesson.
    generated = blob
    for text in added_text(tutorial.course_slug, tutorial.module_order):
        generated = generated.replace(text, "")
    mermaid_count = len(MERMAID_RE.findall(generated))
    flowcharts = len(FLOWCHART_RE.findall(generated))
    sequences = len(SEQUENCE_RE.findall(generated))

    # ── Diagrams ──────────────────────────────────────────────────────────
    written = lesson_for(tutorial.course_slug, tutorial.module_order) is not None
    if mermaid_count == 0:
        gaps.append("missing Mermaid/diagram block")
    # Fully written lessons draw what their subject needs, as many diagrams and in whatever language it teaches.
    if is_course_module and not written and tutorial.slug not in authored_ops.lessons():
        if flowcharts != 1:
            gaps.append(f"expected exactly 1 architecture (flowchart) diagram, found {flowcharts}")
        if sequences != 1:
            gaps.append(f"expected exactly 1 sequenceDiagram, found {sequences}")
        if mermaid_count > 2:
            gaps.append(f"duplicate/extra diagrams: {mermaid_count} Mermaid blocks (max 2: 1 arch + 1 sequence)")

    # ── Shell walkthrough with expected output ────────────────────────────
    has_shell = SHELL_RE.search(blob) or any(
        (s.code_language or "").lower() in {"bash", "shell", "sh"} and (s.code or "").strip()
        for s in sections
    )
    if written:
        if not CODE_RE.search(blob):
            gaps.append("missing code example")
    elif not has_shell:
        gaps.append("missing shell command block")
    elif is_course_module and not SHELL_WITH_OUTPUT_RE.search(blob):
        gaps.append("shell block has no expected output ($-prefixed command + output)")

    if len(CALLOUT_RE.findall(blob)) < 2:
        gaps.append("fewer than 2 callouts")
    if not has_quiz(tutorial):
        gaps.append("missing 5-question quiz")
    if not tutorial.scenario_slug:
        gaps.append("missing linked lab/scenario_slug")

    # ── Section structure ─────────────────────────────────────────────────
    if is_course_module:
        # Reject the old 20-section bloat.
        legacy_hits = [h for h in LEGACY_SECTION_HEADINGS if h in headings]
        if len(legacy_hits) >= 2:
            gaps.append(f"legacy 20-section bloat detected (headings: {', '.join(legacy_hits[:4])}…)")
        if len(sections) > 8:
            gaps.append(f"too many sections ({len(sections)}); lean lesson is 6 (+ optional quiz)")
        # Require all six lean sections by heading.
        for key, aliases in REQUIRED_SECTION_HINTS.items():
            if not any(alias in headings for alias in aliases):
                gaps.append(f"missing required lesson section: {key}")
        # A comparison table belongs in Key concepts.
        if not TABLE_RE.search(blob):
            gaps.append("missing comparison table (Key concepts)")
    else:
        # Flat tutorials: the blocks must appear somewhere.
        if not TABLE_RE.search(blob):
            gaps.append("missing comparison/cheat-sheet table")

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


# Headings that own a specific rich block. Enrichment is TARGETED: a diagram,
# hero image, table, or shell block is only ever injected into the single section
# that is supposed to carry it — so the same diagram/image never repeats across a
# lesson (that per-section injection was the old duplication source).
_OVERVIEW_HINTS = ("overview", "theory")
_WALKTHROUGH_HINTS = ("hands-on", "walkthrough", "worked example")
_CONCEPTS_HINTS = ("concept", "key concepts")


_STRUCTURED_HINTS = _OVERVIEW_HINTS + _WALKTHROUGH_HINTS + _CONCEPTS_HINTS + (
    "pitfall", "common pitfalls", "takeaway", "key takeaways", "assess",
    "prerequisite", "use case", "summary",
)


def enrich_body(topic: str, title: str, body: str, heading: str = "", is_first: bool = False) -> str:
    """Fill in any missing rich block for THIS section, idempotently and targeted.

    Unlike the old behaviour (which appended a diagram/image/table/shell to *every*
    section — the source of duplicate diagrams), enrichment now only adds the block
    a given section is meant to carry, based on its heading:

    * Overview            → hero image + exactly one architecture diagram
    * Hands-on walkthrough→ one shell block (with expected output)
    * Key concepts        → one comparison/cheat-sheet table

    For flat/standalone tutorials whose headings are free-text (not one of the
    structured phase headings), the block top-up is applied ONCE, on the first
    section (``is_first``), so those pages still clear the completeness gate without
    repeating diagrams/images across every section.

    A section that already contains a block is left untouched (idempotent). Strips
    any prior auto-enrichment (including the legacy generic mermaid) so re-seeding
    refreshes lessons cleanly.
    """
    if authored_ops.is_authored(body):
        return body  # fully written: nothing is added
    body = fix_broken_prose(strip_auto_enrichment(body or ""))
    h = (heading or "").lower()
    additions: list[str] = []

    structured = bool(h) and any(k in h for k in _STRUCTURED_HINTS)
    # The "Practice & assess" section is the quiz/lab-CTA carrier — never inject a
    # diagram/image/shell/table there (its "practice" text must not trip walkthrough).
    is_assess = "assess" in h
    is_overview = (not is_assess) and any(k in h for k in _OVERVIEW_HINTS)
    is_walkthrough = (not is_assess) and any(k in h for k in _WALKTHROUGH_HINTS)
    is_concepts = (not is_assess) and any(k in h for k in _CONCEPTS_HINTS)
    # A free-text heading that is not part of the structured lesson: this is a flat
    # tutorial. Carry the full top-up on the first section only.
    flat_carrier = (not structured) and (is_first or not h)

    # Hero image: exactly once per lesson — Overview section (or a flat carrier).
    if (is_overview or flat_carrier) and not IMAGE_RE.search(body):
        additions.append(topic_illustration(topic, title))

    # Architecture diagram: Overview only (or a flat carrier missing any diagram).
    if (is_overview or flat_carrier) and not MERMAID_RE.search(body):
        additions.append(architecture_diagram(topic, title=title))

    # Shell block with expected output: walkthrough only (or a flat carrier).
    if (is_walkthrough or flat_carrier) and not CODE_RE.search(body):
        additions.append(shell_practice_block(topic, title))

    # One comparison table: concepts section only (or a flat carrier).
    if (is_concepts or flat_carrier) and not TABLE_RE.search(body):
        additions.append(reference_table(topic, title))

    # Ensure at least one callout on any section that has none, so the lesson as
    # a whole always clears the ≥2-callout gate without stacking duplicates.
    if not CALLOUT_RE.search(body):
        additions.append(
            f"> [!NOTE] **{title or topic}** — keep the Overview diagram in mind, run each "
            "command, and compare the output before and after every change."
        )

    if additions:
        # A hero image or a callout alone does not earn a heading of its own.
        if any(not block.lstrip().startswith(("![", "> [!")) for block in additions):
            additions.insert(0, ENRICHMENT_HEADER)
        return body.rstrip() + "\n\n" + "\n\n".join(additions)
    return body
