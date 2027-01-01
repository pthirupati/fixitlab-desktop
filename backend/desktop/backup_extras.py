"""Project progress, ticket history, the interview setup profile, the weekly goal and workspace folders in the backup.

Like the rest of a restore this only adds: a record or file that is already here is never changed.
"""
from __future__ import annotations

import base64
import binascii
import io
import os
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile

from apps.interviews.models import CandidateProfile
from apps.itsm.models import ItsmTicket, ItsmWorkNote
from apps.jira_integration.models import JiraTicketRun, UserScenarioJiraTicket
from apps.labs.models import LabSession
from apps.progress.models import LearningGoal
from apps.progress.views import MAX_WEEKLY_LABS
from apps.question_bank.models import Project, ProjectTask, UserProjectProgress, UserTaskProgress

from . import question_packs, workspaces
from .backup_history import BackupError, _create, _dump, _rows, _uuid, _values

SCREENSHOT_BUDGET = 15 * 1024 * 1024
WORKSPACE_BUDGET = 25 * 1024 * 1024
_EXTENSIONS = {"JPEG": ".jpg", "PNG": ".png", "GIF": ".gif", "WEBP": ".webp"}

PROJECT = ("status", "started_at", "completed_at")
TASK = ("status", "notes", "completed_at")
JIRA_TICKET = ("issue_key", "issue_url", "jira_status", "summary", "description", "priority", "simulated",
               "run_count", "created_at")
JIRA_RUN = ("issue_key", "run_number", "final_status", "summary", "priority", "solved", "session_id", "comments",
            "activity", "archived_at")
ITSM = ("number", "ticket_type", "short_description", "description", "state", "priority", "assignment_group",
        "action_kind", "action_params", "action_result", "close_code", "close_notes", "sla_due_at", "opened_at",
        "resolved_at", "closed_at")
ITSM_NOTE = ("kind", "author", "body", "created_at")
# The resume itself (file and text) is left out, as before.
CANDIDATE = ("secondary_technologies", "experience_level", "years_experience", "current_company",
             "current_package_lpa", "target_role", "target_companies", "voice_id", "voice_locale", "location",
             "notice_period_days")
GOAL = ("weekly_labs", "remind")


# ── export ───────────────────────────────────────────────────────────────
def export_extras(user) -> dict:
    budget = [SCREENSHOT_BUDGET]
    tasks = []
    for t in UserTaskProgress.objects.filter(user=user).select_related("task__project"):
        row = {"project": t.task.project.slug, "task": t.task.jira_key, **_dump(t, TASK)}
        row["screenshot"] = _read_screenshot(t, budget)
        tasks.append(row)
    candidate = CandidateProfile.objects.filter(user=user).select_related("primary_technology").first()
    return {
        "projects": [{"project": p.project.slug, **_dump(p, PROJECT)}
                     for p in UserProjectProgress.objects.filter(user=user).select_related("project")],
        "project_tasks": tasks,
        "tickets": [{"scenario": t.scenario.slug, "session": str(t.last_session_id or ""), **_dump(t, JIRA_TICKET)}
                    for t in UserScenarioJiraTicket.objects.filter(user=user).select_related("scenario")],
        "ticket_runs": [{"scenario": t.scenario.slug, **_dump(t, JIRA_RUN)}
                        for t in JiraTicketRun.objects.filter(user=user).select_related("scenario")],
        "company_tickets": [_export_itsm(t) for t in
                            ItsmTicket.objects.filter(user=user).select_related("scenario").order_by("opened_at")],
        "interview_profile": None if candidate is None else {
            "technology": candidate.primary_technology.slug if candidate.primary_technology else None,
            **_dump(candidate, CANDIDATE),
        },
        "learning_goal": next((_dump(g, GOAL) for g in LearningGoal.objects.filter(user=user)), None),
        "workspaces": _export_workspaces(),
        "question_banks": question_packs.export_all(),
    }


def _read_screenshot(progress, budget) -> str | None:
    if not progress.screenshot:
        return None
    try:
        with progress.screenshot.open("rb") as handle:
            data = handle.read(budget[0] + 1)
    except (OSError, ValueError):
        return None
    if len(data) > budget[0]:
        return None
    budget[0] -= len(data)
    return base64.b64encode(data).decode("ascii")


def _export_itsm(t) -> dict:
    return {"id": str(t.id), "scenario": t.scenario.slug if t.scenario else None,
            "session": str(t.session_id or ""), "parent": str(t.parent_id or ""), **_dump(t, ITSM),
            "notes": [{"id": n.id, **_dump(n, ITSM_NOTE)} for n in t.notes.all()]}


def _export_workspaces() -> list:
    if not getattr(settings, "DATA_DIR", None):  # workspaces are folders on the desktop
        return []
    out, used = [], 0
    for ws in workspaces.listing():
        folder = workspaces.root() / ws["id"]
        files, missing = [], 0
        for base, dirs, names in os.walk(folder, followlinks=False):
            dirs.sort()
            for name in sorted(names):
                path = Path(base) / name
                relative = path.relative_to(folder).as_posix()
                if relative == workspaces.META or path.is_symlink() or not path.is_file():
                    continue
                try:
                    size = path.stat().st_size
                    if used + size > WORKSPACE_BUDGET:
                        missing += 1
                        continue
                    data = path.read_bytes()
                except OSError:
                    missing += 1
                    continue
                used += len(data)
                files.append({"path": relative, "data": base64.b64encode(data).decode("ascii")})
        out.append({"id": ws["id"], "name": ws["name"], "notes": ws["notes"], "created_at": ws["created_at"],
                    "files": files, "files_left_out": missing})
    return out


# ── restore ──────────────────────────────────────────────────────────────
def restore_extras(user, data: dict, scenarios: dict, technologies: dict) -> tuple[dict, int]:
    """Database records. The caller holds the transaction. (counts, skipped)"""
    skipped = 0
    counts = {"projects": 0}
    projects = {p.slug: p for p in Project.objects.all()}

    for row in _rows(data, "projects"):
        project = projects.get(str(row.get("project")))
        if project is None:
            skipped += 1
            continue
        values = _values(UserProjectProgress, row, PROJECT)
        obj = UserProjectProgress.objects.filter(user=user, project=project).first()
        if obj is None:
            _create(UserProjectProgress, values, user=user, project=project)
            counts["projects"] += 1
        elif values.get("status") == "completed" and obj.status != "completed":
            obj.status, obj.completed_at = "completed", values.get("completed_at")
            obj.save(update_fields=["status", "completed_at"])

    skipped += _restore_tasks(user, data)
    skipped += _restore_tickets(user, data, scenarios)
    skipped += _restore_itsm(user, data, scenarios)
    _restore_candidate(user, data, technologies)
    _restore_goal(user, data)
    added = question_packs.restore_all(data.get("question_banks"))
    if added:
        counts["question_packs"] = added
    return counts, skipped


def _restore_tasks(user, data) -> int:
    skipped = 0
    rank = {"todo": 0, "in_progress": 1, "done": 2}
    for row in _rows(data, "project_tasks"):
        task = ProjectTask.objects.filter(project__slug=str(row.get("project")), jira_key=str(row.get("task"))).first()
        if task is None:
            skipped += 1
            continue
        values = _values(UserTaskProgress, row, TASK)
        obj, _ = UserTaskProgress.objects.get_or_create(user=user, task=task)
        if rank.get(values.get("status"), 0) > rank.get(obj.status, 0):
            obj.status, obj.completed_at = values["status"], values.get("completed_at")
        obj.notes = obj.notes or values.get("notes", "")
        if not obj.screenshot and isinstance(row.get("screenshot"), str):
            _restore_screenshot(obj, row["screenshot"])
        obj.save()
    return skipped


def _restore_screenshot(obj, text: str) -> None:
    from common.media_utils import _open_image

    try:
        blob = base64.b64decode(text, validate=True)
        if len(blob) > SCREENSHOT_BUDGET:
            return
        _image, kind = _open_image(io.BytesIO(blob))  # only a real picture is written to disk
    except (binascii.Error, ValueError, OSError):
        return
    if kind in _EXTENSIONS:
        obj.screenshot.save(f"restored-{obj.task_id}{_EXTENSIONS[kind]}", ContentFile(blob), save=False)


def _session(user, value):
    pk = _uuid(value) if value else None
    return LabSession.objects.filter(id=pk, user=user).first() if pk else None


def _restore_tickets(user, data, scenarios) -> int:
    skipped = 0
    for row in _rows(data, "tickets"):
        scenario = scenarios.get(str(row.get("scenario")))
        values = _values(UserScenarioJiraTicket, row, JIRA_TICKET)
        if scenario is None or not values.get("issue_key"):
            skipped += 1
        elif not UserScenarioJiraTicket.objects.filter(user=user, scenario=scenario).exists():
            _create(UserScenarioJiraTicket, values, user=user, scenario=scenario,
                    last_session=_session(user, row.get("session")))
    for row in _rows(data, "ticket_runs"):
        scenario = scenarios.get(str(row.get("scenario")))
        values = _values(JiraTicketRun, row, JIRA_RUN)
        if scenario is None or not values.get("issue_key"):
            skipped += 1
        elif not JiraTicketRun.objects.filter(
                user=user, scenario=scenario, issue_key=values["issue_key"],
                run_number=values.get("run_number", 1)).exists():
            _create(JiraTicketRun, values, user=user, scenario=scenario)
    return skipped


def _restore_itsm(user, data, scenarios) -> int:
    skipped = 0
    rows = _rows(data, "company_tickets")
    for row in sorted(rows, key=lambda r: bool(r.get("parent"))):  # parents before their sub-tickets
        pk = _uuid(row.get("id"))
        values = _values(ItsmTicket, row, ITSM)
        if not pk or not values.get("number") or not values.get("short_description"):
            skipped += 1
            continue
        if ItsmTicket.objects.filter(id=pk).exists():
            continue
        if ItsmTicket.objects.filter(number=values["number"]).exists():
            skipped += 1
            continue
        parent_id = _uuid(row.get("parent")) if row.get("parent") else None
        ticket = _create(ItsmTicket, values, id=pk, user=user, scenario=scenarios.get(str(row.get("scenario"))),
                         session=_session(user, row.get("session")),
                         parent=ItsmTicket.objects.filter(id=parent_id, user=user).first() if parent_id else None)
        for note in _rows(row, "notes"):
            fields = _values(ItsmWorkNote, note, ITSM_NOTE)
            if fields.get("body"):
                _create(ItsmWorkNote, fields, ticket=ticket)
    return skipped


def _restore_candidate(user, data, technologies) -> None:
    saved = data.get("interview_profile")
    if saved is None:
        return
    if not isinstance(saved, dict):
        raise BackupError("The backup file is damaged (interview_profile).")
    values = _values(CandidateProfile, saved, CANDIDATE)
    technology = technologies.get(str(saved.get("technology")))
    current = CandidateProfile.objects.filter(user=user).first()
    if current is None:
        CandidateProfile.objects.create(user=user, primary_technology=technology, **values)
        return
    # Fill in only what the learner has not filled in here.
    for name, value in values.items():
        if getattr(current, name) in ("", None, []):
            setattr(current, name, value)
    current.primary_technology = current.primary_technology or technology
    current.save()


def _restore_goal(user, data) -> None:
    """A goal set on this install stays."""
    saved = data.get("learning_goal")
    if saved is None:
        return
    if not isinstance(saved, dict):
        raise BackupError("The backup file is damaged (learning_goal).")
    values = _values(LearningGoal, saved, GOAL)
    if "weekly_labs" in values:
        values["weekly_labs"] = min(values["weekly_labs"], MAX_WEEKLY_LABS)
    LearningGoal.objects.get_or_create(user=user, defaults=values)


def restore_workspaces(data: dict) -> tuple[int, int]:
    """Workspace folders. Files are only added, never replaced. (workspaces added to, files skipped)"""
    touched = skipped = 0
    for row in _rows(data, "workspaces"):
        ws_id = str(row.get("id") or "")
        if not workspaces._ID.match(ws_id):
            skipped += 1
            continue
        folder = workspaces.root() / ws_id
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            skipped += 1
            continue
        changed = False
        try:
            folder.mkdir(exist_ok=True)
            if not (folder / workspaces.META).is_file():
                workspaces._write_meta(folder, {
                    "name": str(row.get("name") or ws_id)[:workspaces.MAX_NAME],
                    "notes": str(row.get("notes") or "")[:workspaces.MAX_NOTES],
                    "created_at": str(row.get("created_at") or ""),
                })
                changed = True
        except (OSError, UnicodeError):
            skipped += 1
            continue
        for item in _rows(row, "files"):
            try:
                changed = _restore_file(folder, item) or changed
            except (OSError, ValueError, binascii.Error):
                skipped += 1
        touched += changed
    return touched, skipped


def _restore_file(folder: Path, item: dict) -> bool:
    parts = workspaces._safe_parts(str(item.get("path") or ""))
    if not parts or parts == [workspaces.META]:
        raise ValueError("unusable name")
    blob = base64.b64decode(str(item.get("data") or ""), validate=True)
    target = folder
    for part in parts[:-1]:
        target = target / part
        if target.is_symlink():  # never write through a link out of the workspace
            raise ValueError("link in the way")
    target.mkdir(parents=True, exist_ok=True)
    target = target / parts[-1]
    if target.exists() or target.is_symlink():
        return False
    with open(target, "xb") as handle:
        handle.write(blob)
    return True
