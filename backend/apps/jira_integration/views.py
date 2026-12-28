"""Jira integration REST endpoints."""

from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.question_bank.models import Scenario

from apps.billing.subscription_utils import user_has_technology_access, user_has_complimentary_access

from .models import JiraCommentLog, JiraTicketRun, UserScenarioJiraTicket
from .helpers import is_jira_closed, resolve_jira_issue_url
from .sync import ensure_scenario_ticket


def _user_has_free_lab_quota(user) -> bool:
    """True while a free-plan user still has one of their daily free labs left.

    Mirrors the lab-start gate (`apps.billing.services.can_start_lab`, enforced in
    `public_api.views`): the Free plan grants `max_labs_per_day` (5) labs/day, and
    `labs_remaining` is `max_labs_per_day - labs_started_today`. Staff/admins read
    as unlimited there, so this returns True for them too.
    """
    try:
        from apps.billing.services import get_user_plan_info
        return get_user_plan_info(user)["usage"]["labs_remaining"] > 0
    except Exception:
        return False


def _user_can_open_scenario_jira(user, scenario: Scenario) -> bool:
    """Open Jira when subscribed to the scenario's technology (or complimentary/staff).

    Free-plan daily quota only unlocks Jira for *free* scenarios. Paid scenarios
    required a tech subscription — free quota alone was a revenue leak (ticket
    copy + cross-tech companion links without buying the tech).
    """
    if not user or not user.is_authenticated:
        return False
    if user_has_complimentary_access(user):
        return True
    if scenario.technology_id and user_has_technology_access(user, scenario.technology_id):
        return True
    if getattr(scenario, "is_free", False):
        return _user_has_free_lab_quota(user)
    tech = getattr(scenario, "technology", None)
    if tech is not None and getattr(tech, "is_free", False):
        return _user_has_free_lab_quota(user)
    return False


class UserJiraTicketsView(APIView):
    """GET /api/jira/tickets/ — user's Jira tickets across scenarios."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        tickets_qs = UserScenarioJiraTicket.objects.filter(
            user=request.user,
            issue_key__gt="",
        ).select_related("scenario", "last_session").order_by("-updated_at")

        open_tickets = []
        closed_tickets = []
        for t in tickets_qs:
            if t.scenario is None:
                continue
            status = t.jira_status or ""
            entry = {
                "issue_key": t.issue_key,
                "issue_url": resolve_jira_issue_url(t.issue_key, t.issue_url),
                "jira_status": status,
                "is_closed": is_jira_closed(status),
                "run_count": t.run_count,
                "scenario": {
                    "id": t.scenario_id,
                    "slug": t.scenario.slug,
                    "title": t.scenario.title,
                },
                "last_session_id": str(t.last_session_id) if t.last_session_id else None,
                "updated_at": t.updated_at.isoformat(),
            }
            if entry["is_closed"]:
                closed_tickets.append(entry)
            else:
                open_tickets.append(entry)

        all_tickets = open_tickets + closed_tickets
        return Response({
            "tickets": all_tickets,
            "open_tickets": open_tickets,
            "closed_tickets": closed_tickets,
            "count": len(all_tickets),
        })


def _scenario_ticket_payload(ticket, user=None, include_details=False):
    from .helpers import resolve_jira_issue_url
    from .simulated import ticket_detail_payload

    session_filter = {"session": ticket.last_session} if ticket.last_session_id else {}
    comments = (
        JiraCommentLog.objects.filter(issue_key=ticket.issue_key, **session_filter)
        .order_by("-created_at")[:10]
    )
    payload = {
        "ticket": {
            "issue_key": ticket.issue_key,
            "issue_url": resolve_jira_issue_url(ticket.issue_key, ticket.issue_url),
            "jira_status": ticket.jira_status,
            "run_count": ticket.run_count,
            "simulated": True,
            "created_at": ticket.created_at.isoformat(),
        },
        "recent_comments": [
            {"author": c.author, "text": c.text, "created_at": c.created_at.isoformat()}
            for c in comments
        ],
    }
    if include_details:
        detail = ticket_detail_payload(ticket)
        payload["ticket"]["summary"] = detail["summary"]
        payload["ticket"]["description"] = detail["description"]
        payload["ticket"]["priority"] = detail["priority"]
        payload["ticket"]["jira_status"] = detail["jira_status"]
        payload["ticket"]["allowed_transitions"] = detail["allowed_transitions"]
        payload["activity"] = detail.get("activity", [])
    return payload


class ScenarioJiraTicketView(APIView):
    """GET/POST /api/jira/tickets/scenario/<scenario_id>/"""

    permission_classes = [IsAuthenticated]

    def get(self, request, scenario_id):
        scenario = get_object_or_404(Scenario, pk=scenario_id, is_active=True)
        if not _user_can_open_scenario_jira(request.user, scenario):
            return Response(
                {
                    "ticket": None,
                    "recent_comments": [],
                    "code": "SUBSCRIPTION_REQUIRED",
                    "error": "Subscribe to this technology to open the incident ticket.",
                },
                status=403,
            )
        ticket = UserScenarioJiraTicket.objects.filter(
            user=request.user, scenario_id=scenario_id
        ).first()
        if not ticket or not ticket.issue_key:
            return Response({"ticket": None, "recent_comments": []})
        include_details = request.query_params.get("details") == "1"
        return Response(_scenario_ticket_payload(ticket, user=request.user, include_details=include_details))

    def post(self, request, scenario_id):
        """Ensure a Jira ticket exists for this user+scenario (create if missing)."""
        scenario = get_object_or_404(Scenario, pk=scenario_id, is_active=True)
        if not _user_can_open_scenario_jira(request.user, scenario):
            return Response(
                {
                    "ticket": None,
                    "recent_comments": [],
                    "code": "SUBSCRIPTION_REQUIRED",
                    "error": "Subscribe to this technology to open the incident ticket.",
                },
                status=403,
            )
        result = ensure_scenario_ticket(request.user, scenario)
        if not result.get("jira_enabled"):
            return Response(
                {
                    "ticket": None,
                    "recent_comments": [],
                    "jira_error": result.get("jira_error", "Ticket could not be created"),
                },
                status=200,
            )
        ticket = UserScenarioJiraTicket.objects.get(user=request.user, scenario=scenario)
        payload = _scenario_ticket_payload(ticket, user=request.user, include_details=True)
        payload["jira_created"] = result.get("jira_created", False)
        return Response(payload, status=201 if result.get("jira_created") else 200)


class JiraIssueDetailView(APIView):
    """GET /api/jira/issues/<issue_key>/ — full in-app ticket view."""

    permission_classes = [IsAuthenticated]

    def get(self, request, issue_key):
        from .simulated import get_ticket_for_user, ticket_detail_payload

        ticket = get_ticket_for_user(issue_key, request.user)
        if not ticket:
            return Response({"error": "Ticket not found"}, status=404)
        return Response(ticket_detail_payload(ticket))


class JiraIssueTransitionView(APIView):
    """POST /api/jira/issues/<issue_key>/transition/ — change ticket status."""

    permission_classes = [IsAuthenticated]

    def post(self, request, issue_key):
        from .simulated import get_ticket_for_user, ticket_detail_payload, transition_ticket

        ticket = get_ticket_for_user(issue_key, request.user)
        if not ticket:
            return Response({"error": "Ticket not found"}, status=404)

        new_status = (request.data.get("status") or "").strip()
        if not new_status:
            return Response({"error": "status is required"}, status=400)

        try:
            transition_ticket(ticket, request.user, new_status, session=ticket.last_session)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=400)

        ticket.refresh_from_db()
        return Response(ticket_detail_payload(ticket))


class JiraIssueCommentView(APIView):
    """POST /api/jira/issues/<issue_key>/comments/ — add a comment."""

    permission_classes = [IsAuthenticated]

    def post(self, request, issue_key):
        from .simulated import add_comment, get_ticket_for_user, ticket_detail_payload

        ticket = get_ticket_for_user(issue_key, request.user)
        if not ticket:
            return Response({"error": "Ticket not found"}, status=404)

        text = (request.data.get("text") or "").strip()
        if not text:
            return Response({"error": "text is required"}, status=400)

        add_comment(ticket, request.user, text, session=ticket.last_session)

        from .team_bots import parse_team_mentions, schedule_team_replies
        from .simulated import add_customer_reply

        teams = parse_team_mentions(text)
        team_meta = {}
        if teams:
            team_meta = schedule_team_replies(ticket, text, session=ticket.last_session)
            # Customer bot only when not a pure team-ops request
            if any(w in text.lower() for w in ("customer", "reporter", "impact", "when was")):
                add_customer_reply(ticket, text, session=ticket.last_session)
        else:
            from .team_bots import (
                is_help_request,
                build_coach_reply,
                build_mention_coach_reply,
                looks_like_failed_team_mention,
                deliver_team_reply_now,
            )

            if looks_like_failed_team_mention(text):
                author, message = build_mention_coach_reply()
                session_id = str(ticket.last_session_id) if ticket.last_session_id else ""
                deliver_team_reply_now(
                    ticket.issue_key, session_id, author, message, [],
                    scenario_slug=ticket.scenario.slug if ticket.scenario_id else "",
                )
                team_meta = {
                    "scheduled": False,
                    "teams": ["changemgmt"],
                    "coached": True,
                    "mention_hint": True,
                    "delivered": True,
                }
            elif is_help_request(text):
                author, message = build_coach_reply(ticket)
                session_id = str(ticket.last_session_id) if ticket.last_session_id else ""
                deliver_team_reply_now(
                    ticket.issue_key, session_id, author, message, [], scenario_slug=ticket.scenario.slug if ticket.scenario_id else "",
                )
                team_meta = {"scheduled": False, "teams": ["changemgmt"], "coached": True, "delivered": True}
            else:
                add_customer_reply(ticket, text, session=ticket.last_session)

        payload = ticket_detail_payload(ticket)
        payload["team_reply"] = team_meta
        return Response(payload)


def _board_item(ticket) -> dict:
    return {
        "key": ticket.issue_key,
        "summary": ticket.summary or ticket.scenario.title,
        "status": ticket.jira_status or "To Do",
        "priority": ticket.priority or "Medium",
        "run_count": ticket.run_count,
        "updated_at": ticket.updated_at.isoformat(),
        "scenario": {"slug": ticket.scenario.slug, "title": ticket.scenario.title},
    }


class JiraBoardView(APIView):
    """GET /api/jira/board/ — the learner's board: live tickets by status, finished runs and change requests."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.itsm import constants as C
        from apps.itsm.models import ItsmTicket

        columns = {"To Do": [], "In Progress": [], "On Hold": [], "Done": []}
        live = (
            UserScenarioJiraTicket.objects.filter(user=request.user, issue_key__gt="")
            .select_related("scenario")
            .order_by("-updated_at")
        )
        for t in live:
            item = _board_item(t)
            status = item["status"]
            columns["Done" if is_jira_closed(status) else status if status in columns else "To Do"].append(item)

        runs = JiraTicketRun.objects.filter(user=request.user).select_related("scenario")[:100]
        history = [
            {
                "id": r.id,
                "key": r.issue_key,
                "summary": r.summary or r.scenario.title,
                "status": r.final_status,
                "closed": is_jira_closed(r.final_status),
                "solved": r.solved,
                "run_number": r.run_number,
                "priority": r.priority,
                "archived_at": r.archived_at.isoformat(),
                "scenario": {"slug": r.scenario.slug, "title": r.scenario.title},
                "comments": r.comments,
            }
            for r in runs
        ]

        changes = [
            {
                "id": str(c.id),
                "number": c.number,
                "summary": c.short_description,
                "state": c.state,
                "state_label": c.get_state_display(),
                "stage": ((c.action_params or {}).get("change") or {}).get("stage", ""),
                "risk": ((c.action_params or {}).get("change") or {}).get("risk", ""),
                "open": c.state not in C.TERMINAL_STATES,
                "updated_at": c.updated_at.isoformat(),
                "scenario": {"slug": c.scenario.slug, "title": c.scenario.title} if c.scenario else None,
            }
            for c in ItsmTicket.objects.filter(user=request.user, ticket_type=C.TYPE_CHANGE)
            .select_related("scenario")
            .order_by("-updated_at")[:100]
        ]

        return Response({"columns": columns, "history": history, "changes": changes})
