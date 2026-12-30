"""Round plan: stage machine, timing-aware core selection and probe ladders.

Plan state is a plain JSON-safe ``dict`` (persist it in ``round.metadata['v2']['plan']``).  Public API:

* ``start_plan(kind, profile, persona, seed) -> dict``
* ``stage(plan)``, ``current_question(plan)``
* ``next_question(plan, memory=None, understanding=None, elapsed_fraction=None) -> Question | None`` - commits: moves the cursor,
  sets the plan's current question (and stage), records the id as asked.  Returns ``None`` once the round is done.
* ``peek_next_question(plan, memory, understanding)`` - same as ``next_question`` on a throw-away copy: never consumes a question.
* ``advance(plan, move)`` - bookkeeping for a ``Move`` the policy decided (probe ids asked, candidate questions answered,
  forward-only stage jumps, ``close``).
* ``pick_probe(plan, question, understanding) -> Question | None`` - next rung of the depth ladder for the current question.
* ``answer_candidate_question(plan, text, persona=None) -> dict`` - canned in-character answer, always ``generic`` (no company facts).
* ``time_budget(plan) -> dict`` and ``update_clock(plan, elapsed_fraction)``.

Stages: opening -> warmup -> core -> candidate_questions -> closing -> done.  The close is never skipped: when time runs short the
core is trimmed (tier 3 first, then tier 2, then tier 1 that no longer fits), never the candidate-questions slot or the closing.
All randomness is blake2b-seeded (``blueprints._common.rng_for``); nothing depends on ``hash()`` or PYTHONHASHSEED.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from .blueprints import BLUEPRINTS, hiring_manager, technical_deep_dive
from .blueprints._common import Ctx, level_of, rng_for, safe_fragment, seed_int
from .types import STAGES, Memory, Move, Question, memory_from_dict, question_from_dict, to_dict

PLAN_VERSION = 1
_NEXT_STAGE = {"opening": "warmup", "warmup": "core", "core": "candidate_questions",
               "candidate_questions": "closing", "closing": "done"}
_DEFAULT_DURATION = {"recruiter_screen": 25, "hiring_manager": 40, "technical_deep_dive": 45, "system_design": 45,
                     "behavioural": 40, "bar_raiser": 45,
                     "customer_discovery": 30, "decomposition": 40}
_OPTIONAL_DYNAMIC = {"tech_mention"}
_RESOLVERS = {"project": hiring_manager.resolve_project, "tech_mention": technical_deep_dive.resolve_mention}


# ── helpers ───────────────────────────────────────────────────────────────────
def _persona(persona: Any) -> dict:
    if persona is None:
        persona = {}
    d = to_dict(persona) if hasattr(persona, "__dataclass_fields__") else dict(persona)
    return {"name": str(d.get("name") or "Priya"), "role_title": str(d.get("role_title") or "Engineering Manager"),
            "company": str(d.get("company") or "FixitLab"), "style": str(d.get("style") or "warm"),
            "locale": str(d.get("locale") or "en-IN")}


def _memory(memory: Any) -> Memory:
    if memory is None:
        return Memory()
    if isinstance(memory, dict):
        return memory_from_dict(memory)
    return memory


def _q(qid: str, text: str, kind: str, topic: str = "", difficulty: int = 1, clar: dict | None = None) -> Question:
    return Question(id=qid, text=text, kind=kind, topic=topic, difficulty=difficulty, clarifications=dict(clar or {}))


def _duration(profile: dict, kind: str) -> int:
    raw = (profile or {}).get("duration_minutes") or (profile or {}).get("duration_min") or (profile or {}).get("duration")
    try:
        n = int(float(raw))
    except (TypeError, ValueError):
        n = _DEFAULT_DURATION[kind]
    return max(10, min(90, n))


def _budget_minutes(duration: int) -> dict[str, float]:
    opening = 1.5 if duration >= 15 else 1.0
    warmup = 2.5 if duration >= 20 else 0.0
    cq = max(2.0, min(6.0, round(duration * 0.12, 1)))
    closing = 1.5
    core = max(1.0, duration - opening - warmup - cq - closing)
    return {"opening": opening, "warmup": warmup, "core": round(core, 1), "candidate_questions": cq, "closing": closing}


def _first_name(profile: dict) -> str:
    raw = str((profile or {}).get("candidate_name") or (profile or {}).get("first_name") or "").strip().split(" ")[0]
    return safe_fragment(raw, 1)


# ── opening / candidate questions / closing ──────────────────────────────────
def _opening(kind: str, persona: dict, duration: int, agenda: str, rng) -> list[Question]:
    who = f"I'm {persona['name']}, {persona['role_title']} at {persona['company']}"
    greetings = {
        "warm": [f"Hi, {who}. Thanks for making the time today. How are you doing?",
                 f"Hello, and welcome. {who}. How's your day going so far?"],
        "direct": [f"Hi, {who}. Thanks for joining. How are you?"],
        "formal": [f"Good day. {who}. Thank you for joining. How are you today?"],
        "casual": [f"Hey, {who}. Thanks for hopping on. How's it going?"],
    }
    options = greetings.get(persona["style"], greetings["warm"])
    greeting = _q("open.greet", rng.choice(options), "greeting", "rapport")
    agenda_q = _q("open.agenda", f"We have about {duration} minutes. I'd like to {agenda}, then leave time for your questions. Does that work?",
                  "agenda", "agenda")
    return [greeting, agenda_q]


def _candidate_questions(rng) -> list[Question]:
    invites = ["That's most of what I wanted to ask. What questions do you have for me about the role, the team or the process?",
               "That covers my side. What would you like to ask me about the role, the team or how this works?"]
    return [_q("cq.invite", rng.choice(invites), "candidate_questions", "candidate_questions"),
            _q("cq.more", "Anything else you'd like to ask before we wrap up?", "candidate_questions", "candidate_questions")]


def _closing(profile: dict, rng) -> list[Question]:
    name = _first_name(profile)
    steps = ["Thanks, that gives me what I needed. I'll share my notes with the team, and the recruiting team will be in touch about next steps.",
             "That's everything from me. I'll pass my notes to the team, and the recruiting team will follow up with you on what happens next."]
    thanks = f"Thanks again for your time today{', ' + name if name else ''}. It was a pleasure talking with you. Take care."
    return [_q("close.next_steps", rng.choice(steps), "closing", "closing"), _q("close.thanks", thanks, "closing", "closing")]


# ── plan lifecycle ───────────────────────────────────────────────────────────
def start_plan(kind: str, profile: dict | None, persona: Any = None, seed: Any = 0) -> dict:
    if kind not in BLUEPRINTS:
        raise ValueError(f"unknown round kind {kind!r}")
    profile = dict(profile or {})
    p = _persona(persona)
    duration = _duration(profile, kind)
    mins = _budget_minutes(duration)
    ctx = Ctx(kind=kind, level=level_of(profile), duration_min=duration, core_minutes=mins["core"], seed=seed,
              profile=profile, persona=p)
    bp = BLUEPRINTS[kind].build(ctx)
    rng = rng_for(seed, kind, "frame")
    warmup = list(bp["warmup"])
    if duration < 30:
        warmup = warmup[:1]
    if duration < 15:
        warmup = []
    lists = {
        "opening": _opening(kind, p, duration, BLUEPRINTS[kind].AGENDA, rng),
        "warmup": warmup,
        "candidate_questions": _candidate_questions(rng),
        "closing": _closing(profile, rng),
    }
    reserve = mins["candidate_questions"] + mins["closing"]
    plan = {
        "version": PLAN_VERSION, "kind": kind, "seed": str(seed), "level": ctx.level, "duration_min": duration,
        "persona": p, "minutes": mins, "core_end_fraction": round(1.0 - reserve / duration, 4),
        "stage": "opening", "elapsed_fraction": 0.0,
        "lists": {k: [to_dict(q) for q in v] for k, v in lists.items()},
        "cursor": {"opening": 0, "warmup": 0, "candidate_questions": 0, "closing": 0},
        "core": [{"q": to_dict(e["q"]), "tier": e["tier"], "est": e["est"], "flex": e["flex"], "dynamic": e["dynamic"],
                  "coverable": e["coverable"], "done": False} for e in bp["core"]],
        "asked": [], "current": None, "core_asked": 0, "last_difficulty": None, "cq_answered": 0, "probes_asked": [],
        "design_prompt": bp.get("prompt", ""),
    }
    return plan


def stage(plan: dict) -> str:
    return plan["stage"]


def current_question(plan: dict) -> Question | None:
    return question_from_dict(plan.get("current"))


def update_clock(plan: dict, elapsed_fraction: float) -> dict:
    try:
        f = float(elapsed_fraction)
    except (TypeError, ValueError):
        return plan
    plan["elapsed_fraction"] = max(plan.get("elapsed_fraction", 0.0), max(0.0, min(2.0, f)))
    return plan


def time_budget(plan: dict) -> dict:
    dur = plan["duration_min"]
    f = plan["elapsed_fraction"]
    end_f = plan["core_end_fraction"]
    pending = [e for e in plan["core"] if not e["done"]]
    return {
        "duration_min": dur, "elapsed_fraction": f, "elapsed_min": round(f * dur, 2),
        "remaining_min": round(max(0.0, (1 - f) * dur), 2), "stage_minutes": dict(plan["minutes"]),
        "core_end_fraction": end_f, "core_remaining_min": round(max(0.0, (end_f - f) * dur), 2),
        "reserve_min": round(plan["minutes"]["candidate_questions"] + plan["minutes"]["closing"], 2),
        "core_asked": plan["core_asked"], "core_pending": len(pending),
        "core_pending_must": sum(1 for e in pending if e["tier"] == 1),
    }


# ── core selection ───────────────────────────────────────────────────────────
def _covered(e: dict, mem: Memory) -> bool:
    qd = e["q"]
    if qd["id"] in mem.asked_ids:
        return True
    if e.get("coverable"):
        topic = qd.get("topic", "")
        if topic and topic in mem.topics_covered:
            return True
        if any(isinstance(f, dict) and f.get("kind") == topic for f in mem.facts):
            return True
    return False


def _desired_difficulty(plan: dict, understanding: Any) -> int | None:
    base = plan.get("last_difficulty")
    if base is None or understanding is None:
        return base
    c = getattr(understanding, "correctness", None)
    d = getattr(understanding, "depth", 0.0) or 0.0
    s = c if c is not None else d
    if s >= 0.75:
        return min(4, base + 1)
    if s < 0.3:
        return max(1, base - 1)
    return base


def _select_core(plan: dict, mem: Memory, understanding: Any) -> dict | None:
    dur = plan["duration_min"]
    remaining = (plan["core_end_fraction"] - plan["elapsed_fraction"]) * dur
    while True:
        eligible = []
        for e in plan["core"]:
            if e["done"]:
                continue
            if _covered(e, mem):
                e["done"] = True
                continue
            eligible.append(e)
        if not eligible or remaining <= 0:
            return None
        sum3 = sum(e["est"] for e in eligible)
        sum2 = sum(e["est"] for e in eligible if e["tier"] <= 2)
        allowed = 3 if remaining >= sum3 else 2 if remaining >= 0.85 * sum2 else 1
        cands = [e for e in eligible if e["tier"] <= allowed]
        cands = [e for e in cands if not (e["tier"] > 1 and e["est"] > remaining + 1.5)]
        if not cands:
            return None
        first = cands[0]
        if first["tier"] == 1 and plan["core_asked"] > 0 and remaining < 0.5 * first["est"]:
            return None
        pick = first
        want = _desired_difficulty(plan, understanding)
        if first["flex"] and want is not None:
            window = [e for e in cands if e["flex"]][:3]
            pick = min(window, key=lambda e: (abs(e["q"]["difficulty"] - want), window.index(e)))
        q: Question | None = question_from_dict(pick["q"])
        if pick["dynamic"]:
            resolved = _RESOLVERS[pick["dynamic"]](mem, plan["level"])
            if resolved is not None and resolved.id not in plan["asked"] and resolved.id not in mem.asked_ids:
                q = resolved
            elif pick["dynamic"] in _OPTIONAL_DYNAMIC:
                pick["done"] = True
                continue
        pick["done"] = True
        if not pick["flex"]:
            # ordered blueprints (system design, HR): whatever was passed over is trimmed for good, so a skipped
            # estimates question can never resurface after the scale question.
            order = plan["core"]
            for e in eligible:
                if order.index(e) < order.index(pick) and e not in cands:
                    e["done"] = True
        if q.id in plan["asked"]:
            continue
        return {"q": q, "entry": pick}


def _commit(plan: dict, q: Question, *, core: bool = False) -> None:
    plan["current"] = to_dict(q)
    if q.id not in plan["asked"]:
        plan["asked"].append(q.id)
    if core:
        plan["core_asked"] += 1
        plan["last_difficulty"] = q.difficulty


def next_question(plan: dict, memory: Any = None, understanding: Any = None, elapsed_fraction: float | None = None) -> Question | None:
    if elapsed_fraction is not None:
        update_clock(plan, elapsed_fraction)
    mem = _memory(memory)
    while True:
        st = plan["stage"]
        if st == "done":
            plan["current"] = None
            return None
        if st == "core":
            got = _select_core(plan, mem, understanding)
            if got:
                _commit(plan, got["q"], core=True)
                return got["q"]
        elif st == "warmup" and plan["elapsed_fraction"] >= 0.5:
            pass  # too late for small talk
        else:
            lst = plan["lists"][st]
            i = plan["cursor"][st]
            while i < len(lst):
                qd = lst[i]
                i += 1
                if st == "candidate_questions" and qd["id"] == "cq.more" and (plan["cq_answered"] < 1 or plan["cq_answered"] >= 3
                                                                             or plan["elapsed_fraction"] > 1.05):
                    continue
                plan["cursor"][st] = i
                q = question_from_dict(qd)
                _commit(plan, q)
                return q
            plan["cursor"][st] = i
        plan["stage"] = _NEXT_STAGE[st]


def peek_next_question(plan: dict, memory: Any = None, understanding: Any = None, elapsed_fraction: float | None = None) -> Question | None:
    """What ``next_question`` WOULD return, without consuming anything (works on a copy of the plan).

    ``next_question`` commits (moves cursors, marks core entries done, trims skipped ones); a policy that only wants to know whether a
    follow-on question exists, or what it is, must use this instead.  The same inputs make ``next_question`` return the same question."""
    return next_question(copy.deepcopy(plan), memory, understanding, elapsed_fraction)


def advance(plan: dict, move: Any) -> dict:
    """Bookkeeping for a decided Move (dataclass or dict)."""
    mtype = getattr(move, "type", None) or (move.get("type") if isinstance(move, dict) else "")
    mq = getattr(move, "question", None) if not isinstance(move, dict) else move.get("question")
    stage_after = getattr(move, "stage_after", None) if not isinstance(move, dict) else move.get("stage_after")
    if isinstance(mq, dict):
        mq = question_from_dict(mq)
    if mq is not None and mtype in ("ask", "probe", "rephrase", "transition"):
        if mtype == "probe" and mq.id not in plan["probes_asked"]:
            plan["probes_asked"].append(mq.id)
        if mtype != "rephrase" and mq.id not in plan["asked"]:
            plan["asked"].append(mq.id)
    if mtype == "answer_candidate_question":
        plan["cq_answered"] += 1
    if mtype == "close":
        plan["stage"] = "done"
        plan["current"] = None
    elif mtype in ("transition", "answer_candidate_question") and stage_after in STAGES:
        if STAGES.index(stage_after) > STAGES.index(plan["stage"]):
            plan["stage"] = stage_after
    return plan


# ── probe ladder ─────────────────────────────────────────────────────────────
_STAR_ORDER = ("situation", "task", "action", "result")


def _quality(u: Any) -> str:
    if u is None:
        return "medium"
    c = getattr(u, "correctness", None)
    d = getattr(u, "depth", 0.0) or 0.0
    s = getattr(u, "specificity", 0.0) or 0.0
    base = c if c is not None else 0.6 * d + 0.4 * s
    if base < 0.35 or (s < 0.25 and d < 0.25):
        return "weak"
    if base >= 0.85:
        return "very_strong"
    if base >= 0.7:
        return "strong"
    return "medium"


_WHEN_ORDER = {
    "weak": ("shallow", "always"),
    "medium": ("shallow", "strong", "always"),
    "strong": ("strong", "very_strong", "always"),
    "very_strong": ("strong", "very_strong", "always"),
}


def pick_probe(plan: dict, question: Question | dict | None = None, understanding: Any = None) -> Question | None:
    """Next unasked rung of the question's probe ladder that suits the answer; ``None`` when the ladder is exhausted or the
    last turn was not a substantive answer.  Ladder depth: weak answers get one rung (the easy one), medium two, strong two that skip the easy rung
    (harder probe, then the edge case)."""
    q = question_from_dict(question) if isinstance(question, dict) else question
    if q is None:
        q = current_question(plan)
    if q is None or not q.probes:
        return None
    intent = getattr(understanding, "intent", "answer") if understanding is not None else "answer"
    if intent not in ("answer", "partial_answer"):
        return None
    asked = set(plan["asked"]) | set(plan["probes_asked"])
    used = sum(1 for p in q.probes if p["id"] in asked)
    is_star = q.kind == "star" or bool(q.rubric.get("star"))
    chosen = None
    if is_star and understanding is not None and getattr(understanding, "star", None):
        star = understanding.star
        for part in _STAR_ORDER:
            if part in star and not star[part]:
                chosen = next((p for p in q.probes if p["when"] == f"star_missing:{part}" and p["id"] not in asked), None)
                if chosen:
                    break
    quality = _quality(understanding)
    cap = {"weak": 1, "medium": 2, "strong": 2, "very_strong": 2}[quality]
    if is_star:
        cap = min(cap, 2) if not chosen else 2
    if used >= cap and chosen is None:
        return None
    if used >= 3:
        return None
    if chosen is None:
        for when in _WHEN_ORDER[quality]:
            chosen = next((p for p in q.probes if p["when"] == when and p["id"] not in asked), None)
            if chosen:
                break
    if chosen is None:
        return None
    return Question(id=chosen["id"], text=chosen["text"], kind="probe", topic=q.topic,
                    difficulty=int(chosen.get("difficulty", q.difficulty)), rubric=q.rubric, probes=[],
                    clarifications=q.clarifications)


# ── candidate questions ──────────────────────────────────────────────────────
_CQ_TOPICS: list[tuple[str, re.Pattern]] = [
    ("compensation", re.compile(r"\b(salary|salaries|pay|paid|compensation|bonus|equity|benefits?|stock|ctc)\b", re.I)),
    ("feedback", re.compile(r"\b(how (did|am) i|how do you think i|feedback|how was my|did i do)\b", re.I)),
    ("next_steps", re.compile(r"\b(next steps?|timeline|when will|how long|what happens next|hear back|stages|rounds|interview process)\b", re.I)),
    ("oncall", re.compile(r"\b(on.?call|pager|rota|rotation|out of hours)\b", re.I)),
    ("remote", re.compile(r"\b(remote|hybrid|office|on.?site|relocat\w*|work from|wfh)\b", re.I)),
    ("why_open", re.compile(r"\b(why is (this|the) (role|position|job)|why (is|was) the (role|position)|backfill|open role|previous person)\b", re.I)),
    ("team", re.compile(r"\b(team size|how big|who (would|will) i|team (look|structure|composition)|reporting line|report to|colleagues|my manager)\b", re.I)),
    ("stack", re.compile(r"\b(tech stack|stack|tools?|technolog\w*|languages?|frameworks?|cloud provider|infrastructure)\b", re.I)),
    ("growth", re.compile(r"\b(growth|promotion|career|learning|progress\w*|training|mentor\w*|develop(ment)?)\b", re.I)),
    ("culture", re.compile(r"\b(culture|values|environment|work.?life|what do you like|like (most )?about (working|it))\b", re.I)),
    ("role", re.compile(r"\b(day.to.day|typical day|responsibilit\w*|first (few |three |couple of )?(months?|days|90)|expect(ed|ations)? (of|from) me|success look|day in the life)\b", re.I)),
    ("company", re.compile(r"\b(company|product|roadmap|funding|customers?|competitors?|strategy|mission)\b", re.I)),
]

_CQ_ANSWERS: dict[str, list[str]] = {
    "compensation": ["That's a fair thing to ask. I don't want to quote a figure I can't stand behind, so the recruiting team is the right place to go through compensation properly.",
                     "Good question. Compensation details sit with the recruiting team, and I'd rather they give you accurate numbers than have me guess."],
    "feedback": ["I can't give a verdict in the moment, and I wouldn't want to guess. Feedback and decisions come after the team has looked at everything, and the recruiting team will share what they can.",
                 "Fair to ask. I'll write up my notes after we finish rather than judge it live, and the recruiting team will come back to you."],
    "next_steps": ["I don't want to promise dates I can't guarantee. The recruiting team will tell you the next steps and the timing, and you can ask them directly about the stages.",
                   "I'd rather not guess at the timeline. The recruiting team owns the process and can give you the exact steps and dates."],
    "oncall": ["On-call arrangements vary a lot between teams, so I'd rather not guess. It's a good question for the hiring manager, including how rotations and time off in lieu work.",
               "I don't want to give you a half-right answer on that. Ask the hiring manager how on-call is organised and supported."],
    "remote": ["Working arrangements can differ by team and change over time, so please confirm the current policy with the recruiting team rather than rely on me.",
               "I'd rather you hear the current policy from the recruiting team than from my memory, since it can differ by team and location."],
    "why_open": ["I don't have the background on why the role is open, and I'd rather not guess. The recruiter or the hiring manager can tell you.",
                 "I can't speak to the history of the role. It's a very reasonable question for the hiring manager."],
    "team": ["I can't give exact numbers or names here without risking getting them wrong, so ask the recruiting team for the current structure, and the hiring manager how the team works day to day.",
             "Good thing to want to know. I'd rather you get the real team structure from the hiring manager than a rough picture from me."],
    "stack": ["I won't list specific tools from memory in case I get it wrong. The job description is the best source, and the hiring manager can tell you what's changing.",
              "I'd rather not guess at the exact tooling. Ask the hiring manager what a typical week looks like in terms of tools and systems."],
    "growth": ["Growth depends on the team and the person. A good question for the hiring manager is what progression looked like for people who've been in similar roles.",
               "I can only speak generally here. Ask the hiring manager how they support learning and what development has looked like for the team."],
    "culture": ["I can only give you my own view, and I don't want to speak for everyone. Asking several people the same question, as you're doing, is a good way to get a real picture.",
                "That's personal, and I don't want to oversell it. Talk to a few people on the team and compare what you hear."],
    "role": ["The job description and the hiring manager are the best sources. A good follow-up is to ask what a typical week looks like and what success would be after the first few months.",
             "I'd rather not describe the day to day from memory. The hiring manager can walk you through a typical week and what they'd expect early on."],
    "company": ["I'd rather you get that from the company's own materials than from me paraphrasing, in case I get something wrong.",
                "I don't want to misstate anything about the company. The official materials and the recruiting team will be more reliable than my summary."],
    "other": ["That's a good question, and I don't want to guess. I'd suggest asking the recruiting team, and the hiring manager if you speak with them.",
              "I'm not the right person to give you a reliable answer on that. The recruiting team or the hiring manager can."],
}


def classify_candidate_question(text: str) -> str:
    for topic, pat in _CQ_TOPICS:
        if pat.search(text or ""):
            return topic
    return "other"


def answer_candidate_question(plan: dict, text: str, persona: Any = None) -> dict:
    """Canned in-character answer.  Always ``generic`` (never states a specific company fact) and deflects specifics to the right
    owner.  Deterministic: variant chosen from blake2b(seed, text)."""
    topic = classify_candidate_question(text)
    options = _CQ_ANSWERS[topic]
    idx = seed_int(plan.get("seed", ""), "cq", text) % len(options)
    return {"text": options[idx], "topic": topic, "generic": True, "deflected": True}
