"""Adapter: run an ``InterviewRound`` on the v2 conversation engine behind the v1 round API.

Enabled per deployment by ``settings.INTERVIEW_ENGINE == "v2"`` (env ``INTERVIEW_ENGINE``; the default stays ``"v1"``).  A round that was
started on v2 stays on v2 (the session lives in ``round.metadata['v2']``, JSON), whatever the setting says later.

The adapter preserves the v1 contract exactly (see ``views.py`` / ``engine.py``):

* ``start``: an ``introduction`` message and the first ``question`` message, idempotent;
* ``submit``: ``candidate_message`` / ``interviewer_reply`` / ``next_question`` / ``advanced`` / ``correctness`` / ``score`` / ``coaching``
  / speech hints, the same message types (``question``, ``follow_up``, ``introduction``, ``skip``) and metadata keys, the answer lock and
  timing handled by the view, private metadata (``expected_keywords``) never serialised, host mode, skip, unclear audio;
* ``after_end``: ``end_round`` itself is the unchanged v1 aggregate scoring and report; this only adds v2 notes to the report.

Each answer is scored by the existing v1 scorer (``scoring.score_answer``) so reports and scorecards keep working; v2's own understanding
drives the CONVERSATION (what to ask next, how to react), never the stored score.  Optional response keys: ``chunks``,
``pause_ms_before``, ``backchannel``, ``answer_summary``, ``stage``, ``round_kind``, ``time_budget`` (returned under ``v2_extra``).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from django.conf import settings
from django.utils import timezone

from . import plan as plan_mod
from .blueprints import BLUEPRINTS
from .session import UNSCORED_KINDS, StepResult, V2Session, default_persona
from .types import Question

log = logging.getLogger(__name__)

ROUND_KINDS = tuple(BLUEPRINTS)
ROUND_STYLES = ("auto", *ROUND_KINDS)  # what a learner can pick for one round; "auto" takes the kind from the round type
KIND_FOR_TYPE = {"technical": "technical_deep_dive", "manager": "hiring_manager", "hr": "recruiter_screen",
                 "leadership": "bar_raiser", "deep_dive": "system_design"}
_DESIGN_WORDS = re.compile(r"design|architect|scal|distributed|system", re.I)
_BEHAVIOURAL_KINDS = ("star", "bar_raiser", "hm", "hm_project", "hr")


# ── switches and ids ──────────────────────────────────────────────────────────
def engine_setting() -> str:
    return str(getattr(settings, "INTERVIEW_ENGINE", "v1") or "v1").strip().lower()


def v2_enabled() -> bool:
    return engine_setting() == "v2"


def is_v2_round(round_obj) -> bool:
    meta = round_obj.metadata if isinstance(getattr(round_obj, "metadata", None), dict) else {}
    return isinstance(meta.get("v2"), dict) and bool(meta["v2"])


def chosen_style(round_obj) -> str:
    """The style picked on screen for this round ("" = the deployment's usual engine)."""
    meta = round_obj.metadata if isinstance(getattr(round_obj, "metadata", None), dict) else {}
    style = str(meta.get("v2_kind") or "")
    return style if style in ROUND_STYLES else ""


def wants_v2(round_obj) -> bool:
    """True when this round must run on v2: it already did, the deployment switch is on, or the learner picked a style for
    it. v2 speaks English only, so a Hindi or Telugu round stays with the usual engine."""
    if is_v2_round(round_obj) or v2_enabled():
        return True
    return bool(chosen_style(round_obj)) and (getattr(round_obj, "language", "") or "en") == "en"


def resolve_kind(round_obj, snapshot: dict | None = None) -> str:
    """Blueprint kind for a stored round: an explicit ``metadata['v2_kind']`` wins (this is how ``behavioural`` and ``system_design`` are
    reached on any stored round type without a schema change), else the type mapping; ``deep_dive`` is a system design round when the
    topic agenda or seniority says design, otherwise a technical deep dive."""
    meta = round_obj.metadata if isinstance(round_obj.metadata, dict) else {}
    forced = str(meta.get("v2_kind") or "")
    if forced in ROUND_KINDS:
        return forced
    rtype = round_obj.round_type
    if rtype == "deep_dive":
        snap = snapshot or {}
        agenda = meta.get("topic_agenda") or []
        if not agenda:
            try:
                from apps.interviews.services.question_generator import plan_round_topics

                agenda = plan_round_topics(rtype, snap)
            except Exception:  # noqa: BLE001
                agenda = []
        text = " ".join(str(a) for a in agenda) + " " + str(snap.get("target_role") or "")
        if _DESIGN_WORDS.search(text):
            return "system_design"
        from .blueprints._common import level_of

        return "system_design" if level_of(snap) >= 3 else "technical_deep_dive"
    return KIND_FOR_TYPE.get(rtype, "technical_deep_dive")


# ── persistence ───────────────────────────────────────────────────────────────
def load_session(round_obj) -> V2Session | None:
    meta = round_obj.metadata if isinstance(round_obj.metadata, dict) else {}
    data = meta.get("v2")
    if not isinstance(data, dict) or not data.get("plan"):
        return None
    try:
        return V2Session.from_dict(data)
    except Exception:  # noqa: BLE001
        log.exception("v2 session state unreadable for round %s", getattr(round_obj, "id", None))
        return None


def save_session(round_obj, sess: V2Session, **extra_fields) -> None:
    """Persist the session into ``round.metadata['v2']`` (JSON) together with whatever else this request changed in the metadata
    (the v1 conversation memory that the end-of-round narrative reads), exactly like v1 saves its own state."""
    meta = dict(round_obj.metadata) if isinstance(round_obj.metadata, dict) else {}
    meta["v2"] = sess.to_dict()
    round_obj.metadata = meta
    for k, v in extra_fields.items():
        setattr(round_obj, k, v)
    round_obj.save(update_fields=["metadata", *extra_fields])


# ── helpers ───────────────────────────────────────────────────────────────────
def _elapsed_fraction(round_obj) -> float:
    ends = round_obj.ends_at
    if not ends:
        return 0.0
    total = max(60.0, float((round_obj.duration_minutes or 30) + (round_obj.extension_minutes or 0)) * 60.0)
    remaining = (ends - timezone.now()).total_seconds()
    return max(0.0, min(2.0, 1.0 - remaining / total))


def _category_for(q: Question | None) -> str:
    kind = q.kind if q else ""
    if kind.startswith("design_"):
        return "system_design"
    if kind in _BEHAVIOURAL_KINDS or kind in ("warmup", "greeting", "agenda"):
        return "behavioral"
    return "technical"


def _v1_kind(q: Question | None) -> str:
    """Kind label the v1 scorer / aggregate understands.  Only the real warm-up is ``intro`` (excluded from the technical evidence)."""
    if q is None:
        return "generated"
    if q.kind in ("warmup", "greeting", "agenda"):
        return "intro"
    if q.kind == "probe":
        return "followup"
    return "behavioral" if q.kind in _BEHAVIOURAL_KINDS else "generated"


def _expected_keywords(q: Question | None) -> list[str]:
    """Concepts the v1 scorer grades against: the rubric's keywords (server side only; stripped from API output)."""
    if q is None:
        return []
    sig = (q.rubric or {}).get("signals") or {}
    out: list[str] = []
    if isinstance(sig, dict):
        for kws in sig.values():
            out += [k for k in (kws if isinstance(kws, list) else [kws]) if isinstance(k, str)]
    else:
        out += [s if isinstance(s, str) else str(s.get("name", "")) for s in sig]
    return list(dict.fromkeys(k.strip() for k in out if k and k.strip()))[:24]


def _question_meta(q: Question | None, difficulty: int | None = None) -> dict:
    return {
        "category": _category_for(q), "practical_config": {}, "topic": (q.topic if q else "") or "",
        "difficulty": int(difficulty if difficulty is not None else (q.difficulty if q else 2) or 2), "kind": _v1_kind(q),
        "source": "v2",  # the rubric stays in round.metadata['v2'] (server side); it is never copied into message metadata
    }


def _create_question_message(round_obj, text: str, q: Question | None):
    from apps.interviews.models import InterviewMessage

    msg = InterviewMessage.objects.create(round=round_obj, role="interviewer", content=text, message_type="question", question=None,
                                          metadata=_question_meta(q))
    round_obj.questions_asked += 1
    return msg


def _chunks(res: StepResult) -> list[dict]:
    return [{"text": c, "pause_ms_before": 0 if i == 0 else 220} for i, c in enumerate(res.utterance.chunks) if c.strip()]


def _extra(res: StepResult, sess: V2Session) -> dict:
    return {
        "chunks": _chunks(res), "pause_ms_before": int(res.utterance.pause_ms_before or 0), "backchannel": res.utterance.backchannel or "",
        "answer_summary": res.answer_summary or "", "stage": res.stage, "round_kind": sess.kind, "time_budget": res.time_budget,
    }


def _latest_question_message(round_obj):
    return round_obj.messages.filter(role="interviewer", message_type__in=("question", "practical")).order_by("-created_at").first()


# ── start ─────────────────────────────────────────────────────────────────────
def _split_opening(text: str) -> tuple[str, str]:
    """Greeting = everything before the final question sentence; the final question sentence is the first question."""
    sents = [s for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s]
    if len(sents) >= 2 and sents[-1].endswith("?"):
        return " ".join(sents[:-1]), sents[-1]
    return text.strip(), ""


def start(round_obj) -> dict:
    """Called by ``engine.start_round`` once the round is locked and ``in_progress``.  Idempotent."""
    from apps.interviews.models import InterviewMessage

    ends_at = round_obj.ends_at.isoformat() if round_obj.ends_at else None
    existing = load_session(round_obj)
    if existing is not None and existing.state.get("started"):
        intro = round_obj.messages.filter(role="interviewer", message_type="introduction").order_by("created_at").first()
        if intro is not None:
            return {"message": intro, "ends_at": ends_at, "already_started": True}
    snap = round_obj.campaign.profile_snapshot if round_obj.campaign_id and isinstance(round_obj.campaign.profile_snapshot, dict) else {}
    kind = resolve_kind(round_obj, snap)
    profile = dict(snap)
    profile["duration_minutes"] = round_obj.duration_minutes or 30
    try:
        first = (round_obj.campaign.user.first_name or "").strip()
    except Exception:  # noqa: BLE001
        first = ""
    if first and not profile.get("candidate_name"):
        profile["candidate_name"] = first
    sess = V2Session.new(kind, profile, default_persona(kind, round_obj.persona_name or "Priya"), seed=str(round_obj.id))
    res = sess.start()
    greeting, question = _split_opening(res.utterance.text)
    intro_msg = InterviewMessage.objects.create(round=round_obj, role="interviewer", content=greeting, message_type="introduction")
    first_q_msg = None
    if question and res.new_question is not None:
        first_q_msg = _create_question_message(round_obj, question, res.new_question)
    save_session(round_obj, sess, **({"questions_asked": round_obj.questions_asked} if first_q_msg else {}))
    out: dict[str, Any] = {"message": intro_msg, "ends_at": ends_at, "v2_extra": {**_extra(res, sess), "chunks": _chunks(res)}}
    if first_q_msg is not None:
        out["first_question"] = first_q_msg
    return out


def current_question_message(round_obj):
    """``engine.ask_next_question`` for a v2 round: the question already on the table (the session decides what is asked next)."""
    return _latest_question_message(round_obj)


# ── submit ────────────────────────────────────────────────────────────────────
def _score(round_obj, base: Question | None, answer_text: str, meta: dict, question_text: str) -> dict:
    from apps.interviews.services.realism.timing import wall_ms
    from apps.interviews.services.scoring import score_answer

    smeta = dict(meta)
    smeta["question_category"] = _category_for(base)
    smeta["question_kind"] = _v1_kind(base)
    smeta["question_text"] = question_text
    smeta["expected_keywords"] = _expected_keywords(base)
    smeta["topic"] = base.topic if base else ""
    t0 = wall_ms()
    result = score_answer(None, answer_text, smeta)
    result.pop("expected_keywords", None)  # rubric-derived: the report's question_breakdown must not teach the next candidate the key
    result["_elapsed_ms"] = wall_ms() - t0
    if meta.get("transcription_confidence") is not None:
        result["stt_confidence"] = meta.get("transcription_confidence")
    result["question_category"] = smeta["question_category"]
    result["question_kind"] = smeta["question_kind"]
    result["question_difficulty"] = base.difficulty if base else 2
    result["question_topic"] = base.topic if base else None
    result["question_key"] = f"v2:{base.id}" if base else "v2:none"
    return result


def _update_difficulty(round_obj, score_result: dict, kind_label: str) -> None:
    if kind_label in ("intro", "discussion"):
        return
    q = score_result.get("quality")
    if q == "strong":
        round_obj.strong_answers_streak += 1
        if round_obj.strong_answers_streak >= 3:
            round_obj.difficulty_level = min(5, round_obj.difficulty_level + 1)
    else:
        round_obj.strong_answers_streak = 0
    val = float(score_result.get("score") or 0)
    if val >= 72 and q == "strong":
        round_obj.difficulty_level = min(5, round_obj.difficulty_level + 1)
    elif val < 42 and q in ("weak", "brief"):
        round_obj.difficulty_level = max(1, round_obj.difficulty_level - 1)
    round_obj.save(update_fields=["strong_answers_streak", "difficulty_level"])


def _reply_message(round_obj, text: str, metadata: dict):
    from apps.interviews.models import InterviewMessage

    if not text.strip():
        return None
    return InterviewMessage.objects.create(round=round_obj, role="interviewer", content=text, message_type="follow_up", metadata=metadata)


def submit(round_obj, answer_text: str, metadata: dict | None = None) -> dict:
    """Run one candidate turn on v2.  Returns the v1 result dict (plus ``v2_extra``)."""
    from apps.interviews.models import InterviewMessage
    from apps.interviews.services import engine as E
    from apps.interviews.services.answer_text import sanitize_answer
    from apps.interviews.services.conversation_intelligence import empty_memory, update_memory

    meta = metadata or {}
    meta.setdefault("round_type", round_obj.round_type)
    answer_text = answer_text or ""
    sess = load_session(round_obj)
    if sess is None:  # a round marked v2 with unreadable state: fail loudly to the view (it answers 400), never mis-score
        raise RuntimeError("v2 session state missing")
    base = plan_mod.current_question(sess.plan)
    pending = sess.pending_question() or base
    question_text = (pending.text if pending else "") or (base.text if base else "")
    elapsed = _elapsed_fraction(round_obj)
    step_meta: dict[str, Any] = {"elapsed_fraction": elapsed, "stt_confidence": meta.get("transcription_confidence"),
                                 "input_type": meta.get("input_type")}
    last_q_msg = _latest_question_message(round_obj)

    # ---- host mode: a human hosts, the AI stays silent; the answer is still stored and scored ------------------------------
    if not E._ai_may_speak(round_obj):  # noqa: SLF001
        score_result = None
        if answer_text.strip() and base is not None and base.kind not in UNSCORED_KINDS:
            score_result = _score(round_obj, base, answer_text, meta, question_text)
        cand = InterviewMessage.objects.create(
            round=round_obj, role="candidate", content=answer_text, message_type=meta.get("input_type", "text"), question=None,
            score=score_result["score"] if score_result else None, metadata=score_result or {})
        return E._host_mode_response(round_obj, cand_msg=cand, score_result=score_result, acknowledge=bool(answer_text.strip()))  # noqa: SLF001

    # ---- skip / "next question" -----------------------------------------------------------------------------------------
    if meta.get("force_advance") or meta.get("user_skip"):
        partial = answer_text.strip()
        step_meta["force"] = "skip"
        res = sess.step(partial, step_meta)
        cand = InterviewMessage.objects.create(round=round_obj, role="candidate", content=partial, message_type="skip" if not partial else "text",
                                               question=None, score=None, metadata={"user_skip": True, "force_advance": True})
        return _finish(round_obj, sess, res, cand, answer_text=answer_text, meta=meta, score_result=None, flags={"force_advance": True},
                       skipped=not partial, last_q_msg=last_q_msg)

    # ---- unclear audio: ask again, do not judge --------------------------------------------------------------------------
    if meta.get("audio_unclear"):
        partial = answer_text.strip()
        step_meta["unclear_audio"] = True
        res = sess.step(partial, step_meta)
        cand = InterviewMessage.objects.create(
            round=round_obj, role="candidate", content=partial or "[voice unclear]", message_type="text", question=None, score=None,
            metadata={"audio_unclear": True, "transcription_confidence": meta.get("transcription_confidence")})
        return _finish(round_obj, sess, res, cand, answer_text=answer_text, meta=meta, score_result=None, flags={"audio_unclear": True},
                       skipped=False, last_q_msg=last_q_msg)

    # ---- the normal turn -------------------------------------------------------------------------------------------------
    res = sess.step(answer_text, step_meta)
    score_result = None
    if res.scored and answer_text.strip():
        score_result = _score(round_obj, res.base, answer_text, meta, (res.base.text if res.base else question_text))
        elapsed_ms = score_result.pop("_elapsed_ms", None)
    else:
        elapsed_ms = None
    intent = res.understanding.intent if res.understanding else ""
    asking = intent in ("clarify_request", "meta_question", "repeat_request") or meta.get("input_type") == "question"
    if score_result is None:
        cand_meta: dict = {"input_type": "question"} if asking else {"v2_intent": intent}
    else:
        cand_meta = score_result
        # v1 conversation memory feeds the end-of-round narrative; off-topic / flagged text must not seed what is quoted back
        try:
            clean, _ = sanitize_answer(answer_text)
            gated = any(f in (score_result.get("flags") or []) for f in ("off_topic", "question_echo", "keyword_stuffing", "prompt_injection"))
            conv = E._conversation_meta(round_obj)  # noqa: SLF001
            mem = update_memory(conv.get("memory") if isinstance(conv.get("memory"), dict) else empty_memory(),
                                answer_text="" if gated else clean, score_result=score_result,
                                question_topic=res.base.topic if res.base else None)
            conv["memory"] = mem
            score_result["memory_tone"] = mem.get("tone")
        except Exception:  # noqa: BLE001
            log.exception("v2 adapter: conversation memory update failed")
    cand = InterviewMessage.objects.create(
        round=round_obj, role="candidate", content=answer_text, message_type="question" if asking and score_result is None else meta.get("input_type", "text"),
        question=None, score=score_result["score"] if score_result else None, metadata=cand_meta)
    if score_result is not None:
        _update_difficulty(round_obj, score_result, score_result.get("question_kind", ""))
    return _finish(round_obj, sess, res, cand, answer_text=answer_text, meta=meta, score_result=score_result, flags={},
                   skipped=bool(score_result and score_result.get("quality") == "skipped"), last_q_msg=last_q_msg, scoring_ms=elapsed_ms,
                   asking=asking)


def _finish(round_obj, sess: V2Session, res: StepResult, cand, *, answer_text: str, meta: dict, score_result: dict | None, flags: dict,
            skipped: bool, last_q_msg, scoring_ms: float | None = None, asking: bool = False) -> dict:
    """Create the interviewer's messages, persist the session and build the v1 result dict."""
    from apps.interviews.services import engine as E

    advanced = res.new_question is not None
    next_q_msg = None
    if advanced:
        next_q_msg = _create_question_message(round_obj, res.question_text or res.new_question.text, res.new_question)
    reply_text = res.reply_text if advanced else res.utterance.text
    mv = res.move.type
    imeta: dict[str, Any] = dict(flags)
    if score_result is not None:
        imeta["prior_score"] = score_result.get("score")
    if mv in ("clarify", "repeat", "answer_candidate_question") and not advanced:
        imeta["clarification"] = True
    if mv in ("probe", "rephrase", "redirect", "hold", "encourage") and not advanced and not flags:
        imeta["reprompt"] = True
    imeta["advanced"] = advanced
    interviewer_msg = _reply_message(round_obj, reply_text, imeta)
    save_fields = {"questions_asked": round_obj.questions_asked} if advanced else {}
    save_session(round_obj, sess, **save_fields)

    q_meta = {"category": _category_for(res.base), "kind": _v1_kind(res.base), "difficulty": res.base.difficulty if res.base else 2,
              "reprompt": bool(imeta.get("reprompt"))}
    hints = E._speech_hints_for_round(  # noqa: SLF001
        round_obj, next_q_msg, question_meta=q_meta, answer_text=answer_text,
        next_move="probe" if mv in ("probe", "rephrase") else ("reprompt" if imeta.get("reprompt") else ""), scoring_elapsed_ms=scoring_ms)
    coaching = E._maybe_coaching(round_obj, meta, score_result, answer_text) if score_result is not None else None  # noqa: SLF001
    correctness = (score_result or {}).get("correctness", "unknown")
    out: dict[str, Any] = {
        "candidate_message": cand, "interviewer_reply": interviewer_msg, "reply": reply_text, "advanced": advanced,
        "correctness": correctness, "score": score_result, "next_question": next_q_msg, "coaching": coaching, "skipped": skipped,
        **hints, "v2_extra": _extra(res, sess),
    }
    if res.move.type in ("probe", "rephrase"):
        out["probe_action"] = "narrow" if res.move.type == "rephrase" else "probe"
    return out


# ── end ───────────────────────────────────────────────────────────────────────
def after_end(round_obj, result: dict) -> dict:
    """``end_round`` (v1 aggregate scoring and report) has run: add the v2 notes.  Never raises."""
    try:
        sess = load_session(round_obj)
        report = result.get("report") if isinstance(result, dict) else None
        if sess is None or report is None:
            return result
        mem = sess.memory
        notes = {
            "engine": "v2", "round_kind": sess.kind, "stage_reached": sess.stage,
            "topics_covered": list(mem.topics_covered)[:20], "strengths": list(mem.strengths)[:10], "gaps": list(mem.gaps)[:10],
            "heard": [s for s in mem.summary_points if s][:12],
        }
        conf = dict(report.confidence_analysis or {})
        conf["v2"] = notes
        report.confidence_analysis = conf
        report.save(update_fields=["confidence_analysis"])
        if sess.done:
            result["closing_remark"] = ""  # the interviewer already said goodbye in the room
    except Exception:  # noqa: BLE001
        log.exception("v2 adapter: after_end failed")
    return result
