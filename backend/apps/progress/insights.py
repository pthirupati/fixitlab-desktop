"""Learner insights computed from progress already on record: review queue, weekly goal, skill map, report export."""

from __future__ import annotations

import csv
import io
from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from apps.question_bank.models import Scenario

from .models import LearningGoal, UserScenarioProgress
from .services import completions_by_day, learner_date

# Days until a solved lab is worth doing again: the cleaner the solve, the longer the gap.
_SHAKY_DAYS, _SOLID_DAYS, _CLEAN_DAYS = 3, 10, 30


def review_interval(row: UserScenarioProgress) -> int:
    if row.best_score >= 90 and not row.hints_used_best:
        base = _CLEAN_DAYS
    elif row.best_score >= 70:
        base = _SOLID_DAYS
    else:
        base = _SHAKY_DAYS
    # Each further attempt spaces the next one out, up to three times the base gap.
    return base * max(1, min(3, row.attempts))


def review_queue(user, limit: int = 10, now=None) -> list[dict]:
    """Solved labs that are due again, the longest overdue first."""
    now = now or timezone.now()
    due = []
    rows = (UserScenarioProgress.objects.filter(user=user, completed=True)
            .filter(Scenario.browsable_q("scenario__")).select_related("scenario", "scenario__technology"))
    for row in rows:
        last = row.last_attempt_at or row.completed_at
        if last is None:
            continue
        due_at = last + timedelta(days=review_interval(row))
        if due_at <= now:
            due.append((due_at, row))
    due.sort(key=lambda pair: (pair[0], pair[1].pk))
    return [{"slug": r.scenario.slug, "title": r.scenario.title,
             "technology": r.scenario.technology.name if r.scenario.technology_id else "",
             "best_score": r.best_score, "due_days_ago": (now - due_at).days} for due_at, r in due[:limit]]


def goal_status(user) -> dict:
    goal = LearningGoal.objects.filter(user=user).first()
    today = learner_date()
    monday = today - timedelta(days=today.weekday())
    # One day of slack in the query covers any time zone; the dates are filtered exactly below.
    since = timezone.now() - timedelta(days=today.weekday() + 2)
    solved = sum(n for day, n in completions_by_day(user, since).items() if day >= monday)
    weekly = goal.weekly_labs if goal else 0
    remind = goal.remind if goal else True
    message = ""
    if weekly and remind and solved < weekly:
        left = weekly - solved
        days_left = 7 - today.weekday()
        message = (f"{left} more lab{'s' if left != 1 else ''} to reach your goal of {weekly} this week, "
                   f"{days_left} day{'s' if days_left != 1 else ''} left.")
    return {"weekly_labs": weekly, "remind": remind, "solved_this_week": solved, "reminder": message}


def skill_map(user) -> list[dict]:
    """Per technology: scored labs solved out of the labs there are."""
    totals = (Scenario.objects.filter(is_active=True, certification_only=False, technology__isnull=False)
              .values("technology__slug", "technology__name")
              .annotate(total=Count("id"),
                        solved=Count("id", filter=Q(user_progress__user=user, user_progress__completed=True)))
              .order_by("technology__name"))
    return [{"slug": t["technology__slug"], "name": t["technology__name"], "total": t["total"], "solved": t["solved"]}
            for t in totals]


def _safe_cell(value) -> str:
    """A spreadsheet must not run a title that starts like a formula."""
    text = str(value if value is not None else "")
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def progress_report_csv(user) -> str:
    """What a trainer needs to see: every attempted lab and every finished interview round."""
    from apps.interviews.models import InterviewRound

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["type", "technology", "title", "attempts", "solved", "score", "hints used", "date"])
    rows = (UserScenarioProgress.objects.filter(user=user)
            .select_related("scenario", "scenario__technology").order_by("scenario__technology__name", "scenario__title"))
    for r in rows:
        when = r.completed_at or r.last_attempt_at
        tech = r.scenario.technology.name if r.scenario.technology_id else ""
        writer.writerow([_safe_cell(c) for c in ("lab", tech, r.scenario.title, r.attempts, "yes" if r.completed else "no",
                                                  r.best_score, r.hints_used_best, learner_date(when) if when else "")])
    rounds = (InterviewRound.objects.filter(campaign__user=user, overall_score__isnull=False)
              .select_related("campaign").order_by("ended_at"))
    for r in rounds:
        writer.writerow([_safe_cell(c) for c in ("interview", r.round_type, r.campaign.title, "", "",
                                                  round(r.overall_score), "", learner_date(r.ended_at) if r.ended_at else "")])
    return out.getvalue()
