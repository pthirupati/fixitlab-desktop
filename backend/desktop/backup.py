"""Back up and restore the learner's progress as a JSON file.

Restore only ever adds or improves: a solved lab stays solved, the higher score
wins, and existing notes, preferences and history are left as they are. Content is matched
by slug, so a backup works on a fresh install; anything this install does not
have is counted as skipped.
"""
from __future__ import annotations

import json
import re
import uuid

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.account_data.models import UserNote, UserPreference
from apps.account_data.services import (
    MAX_LIVE_NOTES, MAX_NOTE_BODY_BYTES, MAX_NOTE_TITLE, MAX_PREF_KEYS, MAX_PREF_VALUE_BYTES,
)
from apps.accounts.models import Profile
from apps.labs.models import LabSession, SimDocument
from apps.progress.models import LearningPathProgress, UserAchievement, UserScenarioProgress
from apps.question_bank.models import Bookmark, Scenario, Technology
from apps.tutorials.lessons import get_lesson
from apps.tutorials.models import LessonStepProgress, Tutorial, TutorialProgress

from .backup_extras import export_extras, restore_extras, restore_workspaces
from .backup_history import BackupError, _rows, export_history, restore_history

FORMAT = "fixitlab-desktop-backup"
VERSION = 3  # 2 added lab history, interviews and certificates; 3 projects, tickets, workspaces, interview profile
MAX_BYTES = 100 * 1024 * 1024
_MAX_INT = 1_000_000_000
_MAX_DEPTH = 100  # of a restored preference value; the app's own are a few levels


def _iso(value):
    return value.isoformat() if value else None


def export_backup(user, app_version: str) -> dict:
    profile, _ = Profile.objects.get_or_create(user=user)
    return {
        "format": FORMAT,
        "version": VERSION,
        "app_version": app_version,
        "exported_at": timezone.now().isoformat(),
        "profile": {
            "xp": profile.xp,
            "daily_streak": profile.daily_streak,
            "longest_streak": profile.longest_streak,
            "last_activity_date": _iso(profile.last_activity_date),
        },
        "scenarios": [
            {"slug": p.scenario.slug, "attempts": p.attempts, "completed": p.completed,
             "best_score": p.best_score, "best_time": p.best_time, "hints_used_best": p.hints_used_best,
             "completed_at": _iso(p.completed_at)}
            for p in UserScenarioProgress.objects.filter(user=user).select_related("scenario")
        ],
        "tutorials": [
            {"slug": p.tutorial.slug, "completed_sections": p.completed_sections,
             "last_section_order": p.last_section_order, "completed": p.completed}
            for p in TutorialProgress.objects.filter(user=user).select_related("tutorial")
        ],
        "lesson_steps": [
            {"lesson": p.lesson_slug, "step": p.step_id}
            for p in LessonStepProgress.objects.filter(user=user).order_by("lesson_slug", "step_id")
        ],
        "learning_paths": [
            {"technology": p.technology.slug, "completed_slugs": p.completed_slugs}
            for p in LearningPathProgress.objects.filter(user=user).select_related("technology")
        ],
        "achievements": [
            {"key": a.achievement, "earned_at": _iso(a.earned_at)}
            for a in UserAchievement.objects.filter(user=user)
        ],
        "bookmarks": list(Bookmark.objects.filter(user=user).values_list("scenario__slug", flat=True)),
        "notes": [
            {"id": str(n.id), "scenario_slug": n.scenario_slug, "title": n.title, "body": n.body}
            for n in UserNote.objects.filter(user=user, deleted_at__isnull=True)
        ],
        "preferences": {p.key: p.value for p in UserPreference.objects.filter(user=user)},
        "environments": _export_environments(user),
        **export_history(user),
        **export_extras(user),
    }


def _export_environments(user) -> list:
    """Simulator state the learner keeps between labs (their own cluster, for one). The state of a lab is not
    included: a restored lab has nothing running behind it."""
    lab_ids = LabSession.objects.filter(user=user).values_list("id", flat=True)
    return [
        {"env_id": str(d.env_id), "engine": d.engine, "schema_version": d.schema_version, "data": d.data}
        for d in SimDocument.objects.filter(user=user).exclude(env_id__in=list(lab_ids)).order_by("env_id", "engine")
    ]


def _restore_environments(user, data) -> tuple[int, int]:
    """Add environments this install does not have; one that exists is left as it is. (restored, skipped)"""
    restored = skipped = 0
    for row in _rows(data, "environments"):
        try:
            env_id = uuid.UUID(str(row.get("env_id")))
            blob = row.get("data")
            if not isinstance(blob, str) or not isinstance(json.loads(blob), (dict, list)):
                raise ValueError
        except (ValueError, RecursionError):
            skipped += 1
            continue
        engine = str(row.get("engine") or "")
        if (not re.fullmatch(r"[a-z0-9_]{1,40}", engine) or LabSession.objects.filter(pk=env_id).exists()
                or SimDocument.objects.filter(env_id=env_id).exclude(user=user).exists()):
            skipped += 1
            continue
        restored += SimDocument.objects.get_or_create(
            env_id=env_id, engine=engine,
            defaults={"user": user, "data": blob, "schema_version": max(1, _int(row.get("schema_version")))},
        )[1]
    return restored, skipped


def _int(value) -> int:
    ok = isinstance(value, int) and not isinstance(value, bool)
    return min(max(value, 0), _MAX_INT) if ok else 0


def _when(value, parse=parse_datetime):
    try:
        out = parse(value) if isinstance(value, str) else None
    except ValueError:
        return None
    if out is not None and hasattr(out, "tzinfo") and timezone.is_naive(out):
        out = timezone.make_aware(out)
    return out


def _nested_past(value, levels: int) -> bool:
    """Whether lists and objects in ``value`` nest deeper than ``levels``. Without recursion, so no depth can break it."""
    layer = [value]
    for _ in range(levels):
        layer = [child for item in layer if isinstance(item, (dict, list))
                 for child in (item.values() if isinstance(item, dict) else item)]
        if not layer:
            return False
    return True


def _union(a, b) -> list:
    out = list(a) if isinstance(a, list) else []
    for item in b if isinstance(b, list) else []:
        if isinstance(item, (str, int)) and item not in out:
            out.append(item)
    return out


@transaction.atomic
def restore_backup(user, data) -> dict:
    """Merge a backup into `user`. All or nothing: a damaged file changes nothing."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise BackupError("This is not a FixItLab backup file.")
    if data.get("version") not in (1, 2, VERSION):
        raise BackupError("This backup was made by a newer version of FixItLab. Update the app first.")

    skipped = 0
    scenarios = {s.slug: s for s in Scenario.objects.all().only("id", "slug")}
    tutorials = {t.slug: t for t in Tutorial.objects.all().only("id", "slug")}
    technologies = {t.slug: t for t in Technology.objects.all().only("id", "slug")}
    counts = dict.fromkeys(("scenarios", "tutorials", "achievements", "bookmarks", "notes"), 0)

    for row in _rows(data, "scenarios"):
        scenario = scenarios.get(str(row.get("slug")))
        if scenario is None:
            skipped += 1
            continue
        p, _ = UserScenarioProgress.objects.get_or_create(user=user, scenario=scenario)
        score = _int(row.get("best_score"))
        if score > p.best_score:
            p.best_score, p.hints_used_best = score, _int(row.get("hints_used_best"))
        times = [t for t in (p.best_time, _int(row.get("best_time"))) if t]
        p.best_time = min(times) if times else None
        p.attempts = max(p.attempts, _int(row.get("attempts")))
        p.completed = p.completed or row.get("completed") is True
        p.completed_at = p.completed_at or _when(row.get("completed_at"))
        p.save()
        counts["scenarios"] += 1

    for row in _rows(data, "tutorials"):
        tutorial = tutorials.get(str(row.get("slug")))
        if tutorial is None:
            skipped += 1
            continue
        p, _ = TutorialProgress.objects.get_or_create(user=user, tutorial=tutorial)
        p.completed_sections = _union(p.completed_sections, row.get("completed_sections"))
        p.last_section_order = max(p.last_section_order, _int(row.get("last_section_order")))
        p.completed = p.completed or row.get("completed") is True
        p.save()
        counts["tutorials"] += 1

    for row in _rows(data, "lesson_steps"):
        lesson = get_lesson(str(row.get("lesson")))
        step = str(row.get("step"))
        if lesson is None or step not in {s.id for s in lesson.graded_steps}:
            skipped += 1
            continue
        LessonStepProgress.objects.get_or_create(user=user, lesson_slug=lesson.slug, step_id=step)

    for row in _rows(data, "learning_paths"):
        technology = technologies.get(str(row.get("technology")))
        if technology is None:
            skipped += 1
            continue
        p, _ = LearningPathProgress.objects.get_or_create(user=user, technology=technology)
        p.completed_slugs = _union(p.completed_slugs, row.get("completed_slugs"))
        p.save()

    known = {key for key, _ in UserAchievement.ACHIEVEMENT_CHOICES}
    for row in _rows(data, "achievements"):
        if str(row.get("key")) not in known:
            skipped += 1
            continue
        obj, created = UserAchievement.objects.get_or_create(user=user, achievement=row["key"])
        if created:
            earned = _when(row.get("earned_at"))
            if earned:
                UserAchievement.objects.filter(pk=obj.pk).update(earned_at=earned)
            counts["achievements"] += 1

    bookmarks = data.get("bookmarks", [])
    if not isinstance(bookmarks, list):
        raise BackupError("The backup file is damaged (bookmarks).")
    for slug in bookmarks:
        scenario = scenarios.get(str(slug))
        if scenario is None:
            skipped += 1
            continue
        counts["bookmarks"] += Bookmark.objects.get_or_create(user=user, scenario=scenario)[1]

    for row in _rows(data, "notes"):
        try:
            note_id = uuid.UUID(str(row.get("id")))
        except ValueError:
            skipped += 1
            continue
        if UserNote.objects.filter(id=note_id).exists():
            continue
        title, body = str(row.get("title") or ""), str(row.get("body") or "")
        if (len(body.encode("utf-8", "replace")) > MAX_NOTE_BODY_BYTES
                or UserNote.objects.filter(user=user, deleted_at__isnull=True).count() >= MAX_LIVE_NOTES):
            skipped += 1
            continue
        UserNote.objects.create(id=note_id, user=user, title=title[:MAX_NOTE_TITLE], body=body,
                                scenario_slug=str(row.get("scenario_slug") or "")[:200])
        counts["notes"] += 1

    preferences = data.get("preferences", {})
    if not isinstance(preferences, dict):
        raise BackupError("The backup file is damaged (preferences).")
    for key, value in preferences.items():
        # Checked here because databases disagree: SQLite refuses JSON nested past 1000 levels, PostgreSQL stores it.
        if _nested_past(value, _MAX_DEPTH):
            raise BackupError("The backup file is damaged (preferences).")
        if (len(key) > 64 or value is None or len(str(value)) > MAX_PREF_VALUE_BYTES
                or UserPreference.objects.filter(user=user).count() >= MAX_PREF_KEYS):
            skipped += 1
            continue
        UserPreference.objects.get_or_create(user=user, key=key, defaults={"value": value})

    saved = data.get("profile") or {}
    if not isinstance(saved, dict):
        raise BackupError("The backup file is damaged (profile).")
    profile, _ = Profile.objects.get_or_create(user=user)
    profile.xp = max(profile.xp, _int(saved.get("xp")))
    profile.longest_streak = max(profile.longest_streak, _int(saved.get("longest_streak")))
    last = _when(saved.get("last_activity_date"), parse_date)
    if last and (profile.last_activity_date is None or last > profile.last_activity_date):
        profile.last_activity_date, profile.daily_streak = last, _int(saved.get("daily_streak"))
    profile.save(update_fields=["xp", "longest_streak", "daily_streak", "last_activity_date"])

    history = restore_history(user, data, scenarios)
    if data.get("environments"):
        counts["environments"], missed = _restore_environments(user, data)
        skipped += missed
    extras, missed_extras = restore_extras(user, data, scenarios, technologies)
    # Last: files on disk are not undone by the transaction, so write them once everything else has worked.
    extras["workspaces"], missed_files = restore_workspaces(data)
    return {**counts, **history, **extras, "skipped": skipped + history["skipped"] + missed_extras + missed_files}
