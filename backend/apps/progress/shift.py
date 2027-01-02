"""Shift mode: a queue of tickets from the scored labs, a page that arrives mid-task, a handover note, and earlier
fixes that were never verified, or did not survive a reboot, coming back as new tickets.

Every ticket's state is read from its lab sessions. Nothing here is taken from the client except which ticket was
closed, and the handover note. The state is one document per learner, kept with the other environment documents so that
backup and restore carry it.
"""
from __future__ import annotations

import json
import logging
import random
import re
import uuid

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.labs.models import CommandHistory, LabSession, SimDocument
from apps.labs.provisioner import get_provisioner, terminate_lab_session
from apps.question_bank.models import Scenario

from .attempts import console_actions
from .models import UserScenarioProgress

logger = logging.getLogger(__name__)

ENGINE = "shift"
QUEUED = 3                  # tickets in the queue at the start; one more arrives as a page
PAGE_AFTER_ACTIONS = 3      # commands or console actions on a ticket before the page goes off ...
PAGE_AFTER_SECONDS = 90     # ... or this long with its lab open
MAX_DEBTS = 5
MAX_NOTE = 2000
_PRIORITY = {"highest": "1", "critical": "1", "high": "2", "medium": "3", "low": "4", "lowest": "4"}
_ACTIVE = ("PROVISIONING", "RUNNING")
_DONE = ("verified", "closed_unverified")

# Commands whose effect lives only in the running system.
_RUNTIME_ONLY = (r"^(sudo )?setenforce\b", r"^(sudo )?sysctl (\S+ )*-w\b", r"^(sudo )?ip (addr|address|route|link) (add|set)\b",
                 r"^(sudo )?mount (?!-a\b)\S", r"^(sudo )?swapon\b(?! (-a|--show|-s)\b)", r"^(sudo )?systemctl (start|restart)\b",
                 r"^(sudo )?firewall-cmd (?!.*--(permanent|reload|list|get|query|state))", r"^(sudo )?iptables -(A|I|D|F|P)\b")


class ShiftError(ValueError):
    pass


def _env(user) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"fixitlab-shift:{user.pk}")


def _load(user) -> dict:
    row = SimDocument.objects.select_for_update().filter(env_id=_env(user), engine=ENGINE).first()
    try:
        data = json.loads(row.data) if row else {}
    except ValueError:
        data = {}
    return {"shift": data.get("shift"), "debts": data.get("debts") or [], "last": data.get("last")}


def _save(user, data: dict) -> None:
    SimDocument.objects.update_or_create(env_id=_env(user), engine=ENGINE,
                                         defaults={"user": user, "data": json.dumps(data)})


def _now() -> str:
    return timezone.now().isoformat()


def _priority(scenario) -> str:
    return _PRIORITY.get((scenario.jira_priority or "").strip().lower(), "3")


def _item(scenario, kind: str, reason: str = "", arrived: bool = True) -> dict:
    now = _now()
    return {"key": uuid.uuid4().hex[:12], "scenario_id": scenario.pk, "slug": scenario.slug, "title": scenario.title,
            "technology": scenario.technology.name, "priority": _priority(scenario), "kind": kind, "reason": reason,
            "added_at": now, "arrived_at": now if arrived else None, "closed_at": None, "held": None, "acked": False}


# ── reading a ticket's state from its lab sessions ──
def _sessions(user, item) -> list:
    since = parse_datetime(item["added_at"])
    return list(LabSession.objects.filter(user=user, scenario_id=item["scenario_id"], started_at__gte=since)
                .order_by("-started_at"))


def status_of(item: dict, sessions: list) -> tuple[str, str]:
    """(status, session id): verified | closed_unverified | working | paused | left | waiting."""
    passed = next((s for s in sessions if s.validation_passed), None)
    if passed:
        return "verified", str(passed.pk)
    latest = sessions[0] if sessions else None
    if item.get("closed_at"):
        return "closed_unverified", str(latest.pk) if latest else ""
    if latest is None:
        return "waiting", ""
    if latest.status in _ACTIVE:
        return ("paused" if latest.is_paused else "working"), str(latest.pk)
    return "left", str(latest.pk)


def _activity(session) -> int:
    return CommandHistory.objects.filter(session=session).count() + len(console_actions(session))


# ── events ──
def _due(user, items: list[dict], states: dict) -> bool:
    """Whether the page should go off now: the learner is in the middle of something."""
    for item in items:
        status = states[item["key"]][0]
        if status in _DONE:
            return True
        if status in ("working", "paused"):
            session = _sessions(user, item)[0]
            if _activity(session) >= PAGE_AFTER_ACTIONS or session.elapsed_seconds() >= PAGE_AFTER_SECONDS:
                return True
    return False


def _debt(data: dict, item: dict, cause: str, reason: str) -> None:
    done = data["shift"].get("finished", 0) + 1  # this ticket; it comes back once another is finished too
    data["debts"] = [*[d for d in data["debts"] if d["scenario_id"] != item["scenario_id"]],
                     {"scenario_id": item["scenario_id"], "cause": cause, "reason": reason, "after": done,
                      "shift": data["shift"]["id"]}][-MAX_DEBTS:]


def _returned(data: dict, debts: list[dict]) -> None:
    scenarios = Scenario.objects.select_related("technology").in_bulk([d["scenario_id"] for d in debts])
    for debt in debts:
        scenario = scenarios.get(debt["scenario_id"])
        if scenario is not None:
            data["shift"]["items"].append(_item(scenario, "returned", debt["reason"]))
    data["debts"] = [d for d in data["debts"] if d not in debts]


def _advance(user, data: dict) -> dict:
    """Deliver whatever is due. Returns {key: (status, session id)}."""
    shift = data["shift"]
    states = {i["key"]: status_of(i, _sessions(user, i)) for i in shift["items"]}
    arrived = [i for i in shift["items"] if i["arrived_at"]]
    shift["finished"] = sum(states[i["key"]][0] in _DONE for i in arrived)
    pending = [i for i in shift["items"] if not i["arrived_at"]]
    if pending and _due(user, arrived, states):
        pending[0]["arrived_at"] = _now()
    # a fix from this shift comes back once the learner has finished something else since
    due = [d for d in data["debts"] if d.get("shift") == shift["id"] and shift["finished"] > d.get("after", 0)]
    if due:
        _returned(data, due)
        states.update({i["key"]: status_of(i, _sessions(user, i)) for i in shift["items"] if i["key"] not in states})
    return states


def _public(data: dict, states: dict | None) -> dict:
    shift = data["shift"]
    if shift is None:
        return {"active": False, "shift": None, "page": None, "last": data["last"]}
    items = []
    for item in shift["items"]:
        if not item["arrived_at"]:
            continue
        status, session_id = states[item["key"]]
        items.append({**{k: item[k] for k in ("key", "scenario_id", "slug", "title", "technology", "priority", "kind",
                                              "reason", "arrived_at", "acked")},
                      "status": status, "session_id": session_id})
    items.sort(key=lambda i: (i["status"] in _DONE, i["priority"], i["arrived_at"]))
    page = next((i for i in items if i["kind"] in ("page", "returned") and i["status"] == "waiting" and not i["acked"]
                 and i["arrived_at"] > shift["started_at"]), None)
    return {"active": True, "last": data["last"], "page": page,
            "shift": {"id": shift["id"], "started_at": shift["started_at"], "items": items,
                      "handover_in": shift.get("handover_in", ""), "record_in": shift.get("record_in", [])}}


@transaction.atomic
def state(user) -> dict:
    data = _load(user)
    if data["shift"] is None:
        return _public(data, None)
    before = json.dumps(data, sort_keys=True)
    states = _advance(user, data)
    if json.dumps(data, sort_keys=True) != before:
        _save(user, data)
    return _public(data, states)


def _pool(user, technologies: list[str]) -> list:
    if not technologies:
        technologies = list(LabSession.objects.filter(user=user)
                            .values_list("scenario__technology__slug", flat=True).distinct())
    technologies = [t for t in technologies if t] or ["linux"]
    labs = (Scenario.objects.filter(is_active=True, certification_only=False, coding_mode=False, scenario_type="fix",
                                    technology__slug__in=technologies)
            .exclude(lab_sessions__user=user, lab_sessions__status__in=_ACTIVE).order_by("pk"))
    solved = UserScenarioProgress.objects.filter(user=user, completed=True).values_list("scenario_id", flat=True)
    fresh = labs.exclude(pk__in=solved)
    chosen = fresh if fresh.count() > QUEUED else labs
    return list(chosen.values_list("pk", "jira_priority"))


@transaction.atomic
def start(user, technologies: list[str] | None = None) -> dict:
    data = _load(user)
    if data["shift"] is not None:
        raise ShiftError("A shift is already running. Hand it over first.")
    shift_id = uuid.uuid4().hex[:12]
    rng = random.Random(shift_id)
    carried = (data["last"] or {}).get("carried") or []
    owed = {d["scenario_id"] for d in data["debts"]} | {c["scenario_id"] for c in carried}
    pool = [(pk, priority) for pk, priority in _pool(user, technologies or []) if pk not in owed]
    rng.shuffle(pool)
    if not pool and not owed:
        raise ShiftError("There is no scored lab to put on the queue for those technologies.")
    urgent = next((p for p in pool if _PRIORITY.get((p[1] or "").lower(), "3") in ("1", "2")), pool[-1] if pool else None)
    queued = [pk for pk, _ in pool if urgent is None or pk != urgent[0]][:max(0, QUEUED - len(carried))]
    scenarios = Scenario.objects.select_related("technology").in_bulk(
        [*queued, *([urgent[0]] if urgent else []), *[c["scenario_id"] for c in carried]])
    data["shift"] = {
        "id": shift_id, "started_at": _now(), "finished": 0,
        "handover_in": (data["last"] or {}).get("handover", ""), "record_in": (data["last"] or {}).get("record", []),
        "items": [_item(scenarios[c["scenario_id"]], "ticket", "Carried over from your last shift.")
                  for c in carried if c["scenario_id"] in scenarios] + [_item(scenarios[pk], "ticket") for pk in queued],
    }
    _returned(data, list(data["debts"]))
    for item in data["shift"]["items"]:
        item["acked"] = item["kind"] == "returned"  # waiting in the queue already, not a page
    if urgent:
        data["shift"]["items"].append(_item(scenarios[urgent[0]], "page", arrived=False))
    _save(user, data)
    return _public(data, _advance(user, data))


def _find(data: dict, key: str) -> dict:
    if data["shift"] is None:
        raise ShiftError("No shift is running.")
    item = next((i for i in data["shift"]["items"] if i["key"] == key and i["arrived_at"]), None)
    if item is None:
        raise ShiftError("That ticket is not on this shift.")
    return item


def _holds(session) -> bool | None:
    """Would the lab's check pass right now? None when it cannot be asked. Not recorded as the learner's check."""
    resource = session.container_id or session.instance_id
    if not resource or session.scenario.coding_mode:
        return None
    try:
        passed, _output = get_provisioner(session.provider or "simulation").run_validation(
            resource, (session.scenario.validation_script or "").strip(), scenario_slug=session.scenario.slug)
        return bool(passed)
    except Exception:  # noqa: BLE001
        logger.warning("could not look at session %s", session.pk, exc_info=True)
        return None


def _release(session) -> None:
    try:
        terminate_lab_session(get_provisioner(session.provider or "simulation"), session)
    except Exception:  # noqa: BLE001
        logger.warning("could not release session %s", session.pk, exc_info=True)
    session.mark_terminated()


def close_unverified(user, key: str) -> dict:
    """The learner marks a ticket done without passing its check. The app looks, and remembers if it did not hold."""
    with transaction.atomic():
        item = _find(_load(user), key)
        sessions = _sessions(user, item)
        status, _ = status_of(item, sessions)
        if status not in ("working", "paused", "left"):
            raise ShiftError("Open the ticket's lab before closing it." if status == "waiting" else "That ticket is already closed.")
    live = sessions[0] if sessions[0].status == "RUNNING" else None
    held = _holds(live) if live else None
    if live:
        _release(live)
    with transaction.atomic():
        data = _load(user)
        item = _find(data, key)
        item["closed_at"], item["held"] = _now(), held
        if held is not True:
            why = ("You closed this without running its check, and it is not fixed. It has been raised again."
                   if held is False else
                   "You closed this without running its check, and nobody confirmed it. It has been raised again.")
            _debt(data, item, "unverified", why)
        _save(user, data)
        return _public(data, _advance(user, data))


@transaction.atomic
def acknowledge(user, key: str) -> dict:
    data = _load(user)
    _find(data, key)["acked"] = True
    _save(user, data)
    return _public(data, _advance(user, data))


def _line(item: dict, status: str) -> str:
    ident = f"P{item['priority']} {item['title']}"
    if status == "verified":
        return f"{ident}: fixed, check passed."
    if status == "closed_unverified":
        note = " The fix happened to hold." if item.get("held") is True else ""
        return f"{ident}: closed without a check.{note}"
    if status in ("working", "paused"):
        return f"{ident}: in progress."
    if status == "left":
        return f"{ident}: lab stopped without a passing check."
    return f"{ident}: not started."


@transaction.atomic
def end(user, note: str) -> dict:
    data = _load(user)
    if data["shift"] is None:
        raise ShiftError("No shift is running.")
    note = (note or "").strip()[:MAX_NOTE]
    if not note:
        raise ShiftError("Write the handover note first: what is open, and what the next person should watch.")
    states = _advance(user, data)
    record, carried = [], []
    for item in data["shift"]["items"]:
        if not item["arrived_at"]:
            continue
        status = states[item["key"]][0]
        record.append(_line(item, status))
        if status == "left":
            _debt(data, item, "unverified", "It was left without a passing check at the last handover. It has been raised again.")
        elif status in ("waiting", "working", "paused"):
            carried.append({"scenario_id": item["scenario_id"]})
    data["last"] = {"handover": note, "record": record, "ended_at": _now(), "carried": carried[:QUEUED]}
    data["shift"] = None
    _save(user, data)
    return _public(data, None)


# ── the patching reboot ──
def _reference_survives(scenario) -> bool:
    """The reference fix still passes after a reboot, so a fix that does not is the learner's, not the lab's."""
    from apps.labs import expected_output, shown_solution

    lines, _note = shown_solution.fix_lines(scenario)
    if not lines:
        return False
    host = expected_output._Host(scenario)  # noqa: SLF001 - a throwaway lab nobody owns
    try:
        for line in expected_output._fix_lines(scenario, host.engine):  # noqa: SLF001
            host.run(line)
        if not host.check()[0]:
            return False
        host.provisioner.execute_command(host.resource_id, "reboot")
        return host.check()[0]
    finally:
        host.close()


def after_pass(session, provisioner, resource_id) -> None:
    """A shift ticket on a terminal lab just passed: reboot its server, as patching would, and check again.

    The session is finished and released right after, so the reboot changes nothing the learner still uses. Never stops
    the pass being recorded.
    """
    from apps.labs.provisioner.simulation import linux_labs

    try:
        lab = linux_labs.LABS.get(session.scenario.slug)
        if lab is None or lab.script:
            return
        with transaction.atomic():
            data = _load(session.user)
        shift = data["shift"]
        item = next((i for i in (shift or {}).get("items", []) if i["arrived_at"] and i["scenario_id"] == session.scenario_id
                     and parse_datetime(i["added_at"]) <= session.started_at), None)
        if item is None or not _reference_survives(session.scenario):
            return
        provisioner.execute_command(resource_id, "reboot")
        passed, _output = provisioner.run_validation(
            resource_id, (session.scenario.validation_script or "").strip(), scenario_slug=session.scenario.slug)
        if passed:
            return
        typed = CommandHistory.objects.filter(session=session).values_list("command", flat=True)
        runtime = [c for c in typed if any(re.search(p, c.strip()) for p in _RUNTIME_ONLY)][:3]
        why = "Your fix passed, but the server was rebooted afterwards for patching and the same check no longer passes."
        if runtime:
            why += f" These commands change only the running system: {'; '.join(runtime)}."
        with transaction.atomic():
            data = _load(session.user)
            if data["shift"] is not None:
                _debt(data, item, "reboot", why)
                _save(session.user, data)
    except Exception:  # noqa: BLE001
        logger.warning("overnight reboot check failed for session %s", session.pk, exc_info=True)
