"""
Sync FixitLab lab sessions with the in-app Jira simulation.

There is no connection to Atlassian: every ticket lives in FixitLab's database and follows
the rules in :mod:`apps.jira_integration.simulated` (statuses, permitted transitions,
comments, history).

When a user starts a lab:
  - Create or reuse a ticket for user+scenario
  - Transition to "In Progress"
  - On restart of same scenario: reset the ticket (To Do → In Progress), increment run_count

When a lab completes/stops: transition accordingly and log the audit trail.
"""

import logging

from django.conf import settings

from apps.question_bank.scenario_copy import public_objectives

from .models import JiraTicketLog

logger = logging.getLogger(__name__)


def _log_action(session, issue_key, issue_url, action, jira_status="", details=None):
    JiraTicketLog.objects.create(
        session=session,
        issue_key=issue_key,
        issue_url=issue_url,
        action=action,
        jira_status=jira_status,
        details=details or {},
    )


def _is_vmware_scenario(scenario) -> bool:
    if not scenario:
        return False
    slug = (getattr(scenario, "slug", "") or "").lower()
    tech_slug = ""
    if getattr(scenario, "technology_id", None) and scenario.technology:
        tech_slug = (scenario.technology.slug or "").lower()
    sim_type = (getattr(scenario, "simulation_type", "") or "").lower()
    return "vmware" in slug or tech_slug == "vmware" or sim_type == "vmware"


def _build_issue_body(session=None, user=None, scenario=None) -> str:
    if session is not None:
        scenario = session.scenario
        user = session.user
    site = settings.SITE_URL.rstrip("/")
    scenario_url = f"{site}/scenarios/{scenario.slug}"
    lab_url = f"{site}/lab/{session.id}" if session else scenario_url

    from string import Template
    custom = (getattr(scenario, "jira_issue_template", "") or "").strip()
    if custom:
        return Template(custom).safe_substitute(
            scenario_title=scenario.title,
            scenario_slug=scenario.slug,
            scenario_description=scenario.description,
            objectives="\n".join(f"- {o}" for o in public_objectives(scenario.objectives or [])),
            initial_state=scenario.initial_state,
            difficulty=scenario.difficulty,
            technology=scenario.technology.name,
            user=user.username,
            user_email=user.email,
            session_id=str(session.id) if session else "",
            lab_url=lab_url,
            scenario_url=scenario_url,
            site_url=site,
        )

    outcomes = public_objectives(scenario.objectives or [])
    outcome_text = (
        "\n".join(f"- {o}" for o in outcomes)
        if outcomes
        else "- Restore normal service for the affected system."
    )
    # Lead with a complete, self-contained incident narrative built from the
    # scenario's description + environment so the ticket reads end-to-end like a
    # real support/ops ticket — no FixitLab plumbing clutter.
    #
    # Body is Markdown (## / ### / **bold** / - bullets). Both consumers speak
    # Markdown: the in-app JiraRichText renderer and the real-Jira ADF converter
    # in client.py. Wiki markup (h2./*bold*) must NOT be used — it renders as
    # literal text in both surfaces.
    description = (scenario.description or "").strip()
    initial = (scenario.initial_state or "").strip()

    # Many scenario descriptions follow a "CONTEXT: … ENVIRONMENT: … SYMPTOM: …
    # OBJECTIVE: …" template. Parse those labelled sections out so the ticket can
    # present them as a clean incident narrative instead of one dense paragraph.
    sections = _parse_labelled_sections(description)
    context = _naturalize_context(sections.get("context"), scenario)
    env_text = sections.get("environment") or (initial if initial != description else "")
    symptom = sections.get("symptom") or sections.get("symptoms")
    impact_line = sections.get("impact")
    happening = context or (description if not sections else "")
    summary_line = (scenario.subtitle or "").strip() or (
        symptom.split(". ")[0] if symptom else (description.split(". ")[0] if description else scenario.title)
    )

    priority = getattr(scenario, "jira_priority", "") or "Medium"
    difficulty = (getattr(scenario, "difficulty", "") or "").title() or "Medium"
    sla = {"Highest": "1 hour", "High": "4 hours", "Medium": "1 business day", "Low": "3 business days"}.get(priority, "1 business day")
    reporter = user.get_full_name() or user.username

    parts = [
        f"## {scenario.title}",
        "",
        f"**Type:** Incident  ·  **Priority:** {priority}  ·  **Technology:** {scenario.technology.name}",
        f"**Reported by:** {reporter}  ·  **Assignee:** You  ·  **Target resolution:** {sla} (SLA)",
        "",
        "### Summary",
        summary_line,
        "",
        "### Impact",
        impact_line or "Affected service is degraded or unavailable for its users until the underlying issue is resolved.",
        "",
        "### What is happening",
        happening or "The affected system is not behaving as expected.",
    ]
    if symptom:
        parts += ["", "### Reported symptoms", symptom]
    if env_text:
        parts += ["", "### Environment & current state", env_text]
    tools = _lab_tools_for_scenario(scenario)
    parts += [
        "",
        "### Steps to reproduce",
        "1. Open this ticket’s lab — use the Terminal / console buttons for the "
        f"{scenario.technology.name} environment.",
        "2. Inspect the relevant service, configuration, and logs on the affected server.",
        "3. Observe the failure described above.",
        "",
        "### Acceptance criteria (definition of done)",
        outcome_text,
        "",
        "### How to complete this ticket",
        "1. Work the incident from this Jira ticket — it is your source of truth.",
        "2. Use the lab terminal and technology consoles (they are the same servers "
        "you would SSH to in production).",
        "3. When you need another team (disk, NIC, backup, firewall), @mention them "
        "in a comment — they will reply and unlock the change window.",
        "4. Apply the smallest safe fix, verify against the acceptance criteria, then "
        "add a resolution comment and mark the lab complete.",
        "",
        "### Collaboration (mention teams in comments)",
        "- `@backup team` — stop services / take backup before patching",
        "- `@database team` / `@application team` — stop or start DB/app services",
        "- `@storage team` — attach or expand disks (LVM / EBS-style)",
        "- `@network team` — add NICs / VLAN / routing changes",
        "- `@security team` — approve firewall / access changes",
        "",
        "### Lab tools for this scenario",
        tools,
        "",
        "### Notes",
        "Investigate from first principles, apply the smallest safe fix, and add a "
        "resolution comment describing the root cause before you close this ticket. "
        "If you are stuck, comment with what you tried — @mention a team or ask for "
        "a hint; the ticket bots will coach you toward the acceptance criteria.",
    ]
    return "\n".join(parts)


def _lab_tools_for_scenario(scenario) -> str:
    """Describe which consoles/terminals the learner should open for this tech."""
    tech = ""
    if getattr(scenario, "technology", None):
        tech = (scenario.technology.slug or scenario.technology.name or "").lower()
    sim = (getattr(scenario, "simulation_type", "") or "").lower()
    slug = (getattr(scenario, "slug", "") or "").lower()
    blob = f"{tech} {sim} {slug}"

    lines = [
        "- **Lab terminal** — the production-like server for this incident "
        "(same host identity as the VMware VM or AWS EC2 guest when those apply).",
    ]
    if any(k in blob for k in ("vmware", "esxi", "vcenter")):
        lines.append("- **VMware console** — power, hardware (CPU/RAM/NIC/disk), guest console.")
    if any(k in blob for k in ("aws", "ec2", "s3", "iam", "terraform", "cloud")):
        lines.append(
            "- **AWS console** — EC2 / VPC / SG / EBS; SSH via Instance Connect "
            "(security groups must allow port 22)."
        )
    if any(k in blob for k in ("awx", "ansible", "tower", "ai-infra")):
        lines.append("- **AWX GUI** — job templates, inventories, credentials; Terminal for the control node.")
    if any(k in blob for k in ("rhel", "redhat", "subscription-manager", "rhsm")):
        # Credentials for subscription-manager register/refresh (learner-facing ticket).
        lines.append(
            "- **Red Hat Subscription Manager** — use these practice credentials on the lab host:\n"
            "  - Username: `lab-admin@fixitlab.internal`\n"
            "  - Password: `RedHatLab!Practice2024`\n"
            "  - Org ID: `15678901`\n"
            "  - Activation key: `lab-rhel9-prod`\n"
            "  - Pool ID: `8a85f9817a3c4e2f017a3c5b9d0e0001`\n"
            "  Typical fix: `subscription-manager refresh` or "
            "`subscription-manager register --username … --password … --org …` "
            "then `subscription-manager attach --pool …` and `subscription-manager repos --list`."
        )
    if any(k in blob for k in ("grafana", "prometheus", "monitor", "alertmanager")):
        lines.append("- **Monitoring GUI** — Grafana / Prometheus dashboards; Terminal for scrape targets.")
    if any(k in blob for k in ("k8s", "kubernetes", "openshift", "gpu")):
        lines.append("- **Cluster / GPU console** — nodes and workloads; Terminal for kubectl / host OS.")
    if any(k in blob for k in ("windows", "ad", "active-directory")):
        lines.append("- **Windows console** — RDP-style desktop / PowerShell on the affected host.")
    if len(lines) == 1:
        lines.append(
            "- Open any technology-specific GUI from the lab action bar when the "
            "scenario provides one; otherwise work entirely in the lab terminal."
        )
    return "\n".join(lines)


def _naturalize_context(context: str | None, scenario) -> str | None:
    """Rewrite templated academy CONTEXT blocks into natural incident prose.

    Hundreds of generated scenarios share the boilerplate "A team operating X
    needs you to resolve `tech: Title` during a realistic incident..." which
    reads like a template, not a ticket. Detect that shape and rebuild it from
    the scenario's real title/technology so the ticket opens like an incident a
    colleague actually filed.
    """
    if not context:
        return context
    import re

    m = re.match(
        r"A team operating (?P<area>.+?) needs you to resolve\s*`(?P<ref>[^`]+)`",
        context.strip(),
        re.IGNORECASE,
    )
    if not m:
        return context
    area = m.group("area").strip().rstrip(".")
    tech = scenario.technology.name if getattr(scenario, "technology", None) else area
    title = (scenario.title or "").replace(" — Learn Lab", "").replace(" — Fundamentals Lab", "").strip()
    return (
        f"The {area} team has escalated an issue on one of our {tech} systems: "
        f"**{title or m.group('ref')}**. The affected environment is not in its expected "
        f"working state, and the service it supports is degraded until it is repaired. "
        f"You have been assigned as the on-call engineer for this incident — investigate "
        f"the current state, identify what is wrong or missing, and bring the system to "
        f"the expected configuration described in the acceptance criteria below."
    )


def _parse_labelled_sections(text: str) -> dict:
    """Split a "LABEL: body LABEL: body …" description into {label: body}.

    Recognises the common scenario template labels (CONTEXT/ENVIRONMENT/SYMPTOM/
    OBJECTIVE/IMPACT). Returns an empty dict when no labels are present so callers
    can fall back to treating the whole description as one block.
    """
    import re

    if not text:
        return {}
    labels = ["CONTEXT", "ENVIRONMENT", "SYMPTOM", "SYMPTOMS", "OBJECTIVE", "OBJECTIVES", "IMPACT", "TASK"]
    pattern = re.compile(r"\b(" + "|".join(labels) + r")\s*:\s*", re.IGNORECASE)
    matches = list(pattern.finditer(text))
    if not matches:
        return {}
    out: dict[str, str] = {}
    for i, m in enumerate(matches):
        key = m.group(1).lower()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out[key] = text[start:end].strip()
    return out


def mask_jira_url_for_user(info: dict, user) -> dict:
    """All users get in-app simulation URLs (no Atlassian login required)."""
    from .helpers import resolve_jira_issue_url

    if not user:
        return info
    masked = dict(info)
    key = info.get("jira_issue_key") or masked.get("jira_issue_key")
    if key:
        masked["jira_issue_url"] = resolve_jira_issue_url(key, info.get("jira_issue_url", ""))
        masked["simulated"] = True
    return masked


def ensure_scenario_ticket(user, scenario) -> dict:
    """Get or create the ticket when a user opens a scenario (no active lab required).

    Does not transition to In Progress — that happens on lab start.
    """
    from .simulated import ensure_scenario_ticket as _ensure

    return _ensure(user, scenario)


def sync_lab_started(session) -> dict:
    """Create or reuse the ticket and set its status to In Progress."""
    from .simulated import sync_lab_started as _started

    return _started(session)


def sync_lab_in_progress(session) -> dict:
    """Ensure the ticket is In Progress (idempotent)."""
    from .simulated import sync_lab_in_progress as _progress

    return _progress(session)


def sync_lab_completed(session, score=0, time_taken=0) -> dict:
    from .simulated import sync_lab_completed as _completed

    return _completed(session, score=score, time_taken=time_taken)


def sync_lab_expired(session) -> dict:
    from .simulated import sync_lab_expired as _expired

    return _expired(session)


def sync_lab_stopped(session, reason="Lab stopped") -> dict:
    from .simulated import sync_lab_stopped as _stopped

    return _stopped(session, reason=reason)
