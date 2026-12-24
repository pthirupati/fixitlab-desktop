"""Run an ``InterviewRound`` on the desktop dialogue engine behind the existing round API.

State lives in ``round.metadata['dialogue']``. Messages, scores, the report and host mode work exactly as for the other
engines; a round that started here stays here.
"""

from __future__ import annotations

import logging
import zlib

from django.conf import settings
from django.utils import timezone

from . import brain

log = logging.getLogger(__name__)

PRACTICAL_AFTER = 3  # spoken questions before the hands-on one (English technical rounds)


def is_dialogue_round(round_obj) -> bool:
    meta = round_obj.metadata if isinstance(getattr(round_obj, "metadata", None), dict) else {}
    return bool(isinstance(meta.get("dialogue"), dict) and meta["dialogue"])


def wants_dialogue(round_obj) -> bool:
    if is_dialogue_round(round_obj):
        return True
    from ..v2 import adapter as v2

    if not (getattr(settings, "DESKTOP_MODE", False) and getattr(settings, "INTERVIEW_DIALOGUE", True)):
        return False
    return not v2.wants_v2(round_obj)


def interviewer_for(snapshot: dict | None) -> tuple[str, str]:
    """One interviewer, one voice, for every round of a desktop interview: (name, voice code)."""
    chosen = str((snapshot or {}).get("voice_id") or "").lower()
    if "male" in chosen and "female" not in chosen or "_m_" in chosen:
        return "Arjun Rao", "indian-male"
    return "Priya Sharma", "indian-female"


def _state(round_obj) -> dict:
    return dict(round_obj.metadata["dialogue"])


def _save(round_obj, state: dict, *fields: str) -> None:
    meta = dict(round_obj.metadata or {})
    meta["dialogue"] = state
    round_obj.metadata = meta
    round_obj.save(update_fields=["metadata", *fields])


def _message(round_obj, text: str, message_type: str, **extra):
    from apps.interviews.models import InterviewMessage

    return InterviewMessage.objects.create(round=round_obj, role="interviewer", content=text, message_type=message_type, **extra)


def _question_message(round_obj, state: dict, text: str, *, kind: str = "generated"):
    current = state["current"]
    msg = _message(round_obj, text, "question", metadata={
        "category": "behavioral" if current["topic"] == "behaviour" else "technical", "practical_config": {},
        "topic": current["topic"], "difficulty": current["level"], "kind": kind, "source": "dialogue",
    })
    round_obj.questions_asked += 1
    return msg


def _already_asked(round_obj) -> set[str]:
    """Question ids used in this campaign's other rounds, so nothing is asked twice."""
    used: set[str] = set()
    for meta in round_obj.campaign.rounds.exclude(pk=round_obj.pk).values_list("metadata", flat=True):
        if isinstance(meta, dict):
            used.update((meta.get("dialogue") or {}).get("asked") or [])
    return used


def _tech_names(round_obj) -> list[str]:
    snap = round_obj.campaign.profile_snapshot or {}
    primary = getattr(round_obj.campaign.primary_technology, "name", "") or snap.get("primary_technology_name") or ""
    others = [s for s in (snap.get("secondary_technologies") or []) if isinstance(s, str)]
    return [primary or snap.get("target_role") or "", *others]


def _level(round_obj) -> int:
    from ..v2.blueprints._common import level_of

    level = min(3, level_of(round_obj.campaign.profile_snapshot or {"experience_level": round_obj.campaign.experience_level}))
    return min(3, level + 1) if round_obj.round_type in ("deep_dive", "leadership") else level


def start(round_obj) -> dict:
    """Called by ``engine.start_round`` once the round is locked and ``in_progress``. Idempotent."""
    ends_at = round_obj.ends_at.isoformat() if round_obj.ends_at else None
    intro = round_obj.messages.filter(role="interviewer", message_type="introduction").order_by("created_at").first()
    if intro is not None and is_dialogue_round(round_obj):
        return {"message": intro, "ends_at": ends_at, "already_started": True}
    lang = round_obj.language if round_obj.language in ("en", "hi", "te") else "en"
    # Campaigns created before the interviewer became one person get the same one here.
    round_obj.persona_name, round_obj.persona_voice_id = interviewer_for(round_obj.campaign.profile_snapshot)
    round_obj.save(update_fields=["persona_name", "persona_voice_id"])
    techs = _tech_names(round_obj)
    minutes = round_obj.duration_minutes or 30
    pool = brain.build_pool(lang=lang, round_type=round_obj.round_type, level=_level(round_obj), tech_names=techs,
                            seed=str(round_obj.id), exclude=_already_asked(round_obj))
    target = max(3, min(10, round(minutes / 4)))
    state = {
        "lang": lang, "stage": "warmup", "pool": pool[: target + 8], "asked": [], "target": target, "count": 0,
        "current": {"id": "warmup", "topic": "intro", "level": 1, "q": "", "probe": "", "keywords": []},
        "on_table": "", "nudged": False, "probed": False, "practical_done": False, "cq": 0,
        "offset": zlib.crc32(str(round_obj.id).encode()) % 7,
    }
    again = round_obj.round_number > 1
    name = _first_name(round_obj)
    greeting = _tidy(brain.phrase(state, "greeting_again" if again else "greeting", name=name, persona=round_obj.persona_name or "Priya",
                                  minutes=minutes))
    intro = _message(round_obj, greeting, "introduction")
    state["on_table"] = state["current"]["q"] = brain.phrase(state, "warmup_again" if again else "warmup")
    first = _question_message(round_obj, state, state["on_table"], kind="intro")
    _save(round_obj, state, "questions_asked")
    return {"message": intro, "first_question": first, "ends_at": ends_at}


def _first_name(round_obj) -> str:
    """The candidate's own name; the desktop app's placeholder account name is not one."""
    name = (getattr(round_obj.campaign.user, "first_name", "") or "").strip()
    return "" if name == "FixItLab" else name


def _tidy(text: str) -> str:
    """Punctuation left behind when there is no name to say."""
    return text.replace(" ,", ",").replace(", .", ".").replace(", ।", "।").replace("  ", " ")


def current_question_message(round_obj):
    return round_obj.messages.filter(role="interviewer", message_type__in=("question", "practical")).order_by("-created_at").first()


def _elapsed(round_obj) -> float:
    if not round_obj.ends_at:
        return 0.0
    total = max(60.0, ((round_obj.duration_minutes or 30) + (round_obj.extension_minutes or 0)) * 60.0)
    return 1.0 - (round_obj.ends_at - timezone.now()).total_seconds() / total


def _practical_message(round_obj, state: dict):
    """A hands-on question from the bank (needs an editor), or None."""
    from apps.interviews.services import engine as E

    asked = list(round_obj.messages.filter(question__isnull=False).values_list("question_id", flat=True))
    banked = E._maybe_supplemental_practical(round_obj, round_obj.campaign.profile_snapshot or {}, asked, "practical")  # noqa: SLF001
    if banked is None or banked.category != "practical":
        return None
    text = banked.question_text
    if banked.practical_config.get("setup"):
        text = f"{text}\n\n{banked.practical_config['setup']}"
    state["current"] = {"id": f"bank.{banked.id}", "topic": "practical", "level": 2, "q": text, "probe": "",
                        "keywords": [k for k in (banked.expected_keywords or []) if isinstance(k, str)]}
    round_obj.questions_asked += 1
    return _message(round_obj, text, "practical", question=banked, metadata={
        "category": "practical", "practical_config": banked.practical_config, "source": "bank_supplement"})


def _advance(round_obj, state: dict, lead: list[str], *, after_intro_answer: str = ""):
    """Move to the next question, the candidate's questions, or the end. Returns (reply, next_question_message)."""
    state["nudged"] = state["probed"] = False
    elapsed = _elapsed(round_obj)
    if state["stage"] in ("warmup", "core") and elapsed < 0.85 and state["count"] < state["target"] and state["pool"]:
        state["stage"] = "core"
        if (state["lang"] == "en" and round_obj.round_type == "technical" and not state["practical_done"]
                and state["count"] >= PRACTICAL_AFTER):
            state["practical_done"] = True
            msg = _practical_message(round_obj, state)
            if msg is not None:
                state["count"] += 1
                state["on_table"] = brain.phrase(state, "practical")
                return " ".join([*lead, state["on_table"]]), msg
        index = 0
        if after_intro_answer:  # start where the candidate's own introduction points
            mentioned = brain.topics_for([brain.to_latin(after_intro_answer) + " "])
            index = next((i for i, q in enumerate(state["pool"]) if q["topic"] in mentioned), 0)
            if index or (mentioned and state["pool"][0]["topic"] in mentioned):
                term = state["pool"][index]["topic"].title()
                lead = [*lead, brain.phrase(state, "from_intro", term=term)]
        question = state["pool"].pop(index)
        state["current"] = question
        state["asked"].append(question["id"])
        state["count"] += 1
        state["on_table"] = question["q"]
        return " ".join(lead), _question_message(round_obj, state, question["q"])
    if state["stage"] in ("warmup", "core") and elapsed < 1.0:
        state["stage"] = "candidate_questions"
        state["on_table"] = brain.phrase(state, "cq")
        return " ".join([*lead, state["on_table"]]), None
    state["stage"] = "done"
    return " ".join([*lead, _closing(round_obj, state)]), None


def _closing(round_obj, state: dict) -> str:
    return _tidy(brain.phrase(state, "closing", name=_first_name(round_obj)))


def farewell(round_obj) -> str:
    """Spoken when the round is ended: nothing if the goodbye was already said, else in the round's own language."""
    state = _state(round_obj)
    return "" if state.get("stage") == "done" else _closing(round_obj, state)


def _score(round_obj, state: dict, answer: str, meta: dict, last_q) -> dict:
    from apps.interviews.services import engine as E
    from apps.interviews.services.scoring import score_answer

    current = state["current"]
    warmup = current["id"] == "warmup"
    category = "behavioral" if warmup or current["topic"] == "behaviour" else current["topic"] == "practical" and "practical" or "technical"
    if state["lang"] == "en":
        banked = last_q.question if last_q is not None and last_q.message_type == "practical" else None
        smeta = dict(meta)
        smeta.update(question_category=category, question_kind="intro" if warmup else "generated", question_text=current["q"],
                     expected_keywords=current["keywords"], topic=current["topic"])
        if banked is not None:
            try:
                from apps.interviews.services.practical_lab import practical_validation_passed

                if practical_validation_passed(round_obj, banked.id):
                    smeta["command_validated"] = True
                    answer = E._last_validated_command(round_obj, banked.id) + "\n" + answer  # noqa: SLF001
            except Exception:  # noqa: BLE001 - the bonus lookup must not break scoring
                log.exception("practical validation lookup failed")
        result = score_answer(banked, answer, smeta)
    else:
        result = brain.score_indic(answer, current["keywords"], round_type=round_obj.round_type)
    result.pop("expected_keywords", None)  # server side only
    if meta.get("transcription_confidence") is not None:
        result["stt_confidence"] = meta["transcription_confidence"]
    result.update(question_category=category, question_kind="intro" if warmup else "generated",
                  question_difficulty=current["level"], question_topic=current["topic"], question_key=f"dialogue:{current['id']}")
    return result


def _ack(state: dict, result: dict, answer: str) -> str:
    """Acknowledge what was said without praising an answer that did not earn it."""
    if result.get("quality") not in ("strong", "adequate"):
        return brain.phrase(state, "okay")
    hits = brain.matched_keywords(answer, state["current"]["keywords"])
    terms = [h for h in hits if len(h) > 3]
    if terms and (state["count"] + state.get("offset", 0)) % 3 == 0:
        return brain.phrase(state, "mentioned", term=max(terms, key=len))
    return brain.phrase(state, "good")


def submit(round_obj, answer_text: str, metadata: dict | None = None) -> dict:
    """One candidate turn. Returns the same result dict as ``engine.submit_answer``."""
    from apps.interviews.models import InterviewMessage
    from apps.interviews.services import engine as E

    meta = dict(metadata or {})
    meta.setdefault("round_type", round_obj.round_type)
    answer = (answer_text or "").strip()
    state = _state(round_obj)
    last_q = current_question_message(round_obj)
    stage = state["stage"]
    scored_stage = stage in ("warmup", "core")

    def record(content: str, result: dict | None = None, **cand_meta):
        return InterviewMessage.objects.create(
            round=round_obj, role="candidate", content=content, message_type=cand_meta.pop("message_type", "text"), question=None,
            score=result["score"] if result else None, metadata=result if result is not None else cand_meta)

    if not E._ai_may_speak(round_obj):  # noqa: SLF001 - a human is hosting
        result = _score(round_obj, state, answer, meta, last_q) if answer and scored_stage else None
        return E._host_mode_response(round_obj, cand_msg=record(answer, result), score_result=result,  # noqa: SLF001
                                     acknowledge=bool(answer))

    said = brain.intent(answer)
    reply, next_q, result, skipped = "", None, None, False

    if meta.get("force_advance") or meta.get("user_skip"):
        skipped = True
        cand = record(answer, None, message_type="skip" if not answer else "text", user_skip=True, force_advance=True)
        reply, next_q = _advance(round_obj, state, [brain.phrase(state, "skip")])
    elif meta.get("audio_unclear") or said == "silent":
        cand = record(answer or "[voice unclear]", None, audio_unclear=True)
        reply = brain.phrase(state, "unclear")
    elif stage == "candidate_questions":
        cand = record(answer, None, message_type="question")
        state["cq"] += 1
        if said == "repeat":
            state["cq"] -= 1
            reply = f"{brain.phrase(state, 'repeat')} {state['on_table']}"
        elif brain.is_no(answer) or state["cq"] > 2:
            state["stage"] = "done"
            reply = _closing(round_obj, state)
        else:
            reply = f"{brain.phrase(state, 'cq_answer')} {brain.phrase(state, 'cq_more')}"
    elif stage == "done":
        cand = record(answer)
        reply = _closing(round_obj, state)
    elif said in ("repeat", "rephrase", "think") or meta.get("input_type") == "question":
        cand = record(answer, None, message_type="question", input_type="question")
        if said == "think":
            reply = brain.phrase(state, "take_time")
        elif said == "rephrase":
            reply = f"{brain.phrase(state, 'rephrase')} {state['on_table']}"
        else:
            reply = f"{brain.phrase(state, 'repeat')} {state['on_table']}"
    elif said == "unsure":
        result = _score(round_obj, state, answer, meta, last_q)
        cand = record(answer, result)
        reply, next_q = _advance(round_obj, state, [brain.phrase(state, "unsure")])
    else:
        result = _score(round_obj, state, answer, meta, last_q)
        cand = record(answer, result)
        words = len(answer.split())
        current = state["current"]
        if stage == "warmup":
            reply, next_q = _advance(round_obj, state, [brain.phrase(state, "warm_reply")], after_intro_answer=answer)
        elif words < 7 and current["topic"] != "practical" and not state["nudged"] and not state["probed"]:
            state["nudged"] = True
            reply = brain.phrase(state, "more")
        else:
            follow_up = None
            if not state["probed"] and current["topic"] != "practical" and _elapsed(round_obj) < 0.8:
                if state["lang"] == "en":
                    follow_up = brain.follow_up_from_model(current["q"], answer, str(round_obj.id))
                # Without a model, follow up when the answer left gaps, and on every other good one.
                if not follow_up and (result["quality"] in ("weak", "adequate", "brief") or state["count"] % 2 == 1):
                    # Pick up what they actually said before falling back to the prepared follow-up.
                    term = brain.term_to_follow(state, answer, current["keywords"])
                    follow_up = brain.phrase(state, "about_term", term=term) if term else current["probe"]
            if follow_up:
                state["probed"] = True
                state["on_table"] = follow_up
                lead_in = [_ack(state, result, answer), brain.phrase(state, "probe")]
                if any(term.lower() in follow_up.lower() for term in state.get("followed", [])[-1:]):
                    lead_in = [brain.phrase(state, "okay")]   # the follow-up already quotes them
                reply = " ".join([*lead_in, follow_up])
            else:
                lead = [_ack(state, result, answer)]
                if state["count"] < state["target"]:
                    lead.append(brain.phrase(state, "next"))
                reply, next_q = _advance(round_obj, state, lead)

    imeta = {"advanced": next_q is not None, "stage": state["stage"]}
    if next_q is None:
        imeta["reprompt"] = True
    reply_msg = _message(round_obj, reply, "follow_up", metadata=imeta) if reply else None
    if result is not None and result.get("question_kind") != "intro":
        # Hindi and Telugu wording is never quoted back in the report, only its scores are kept.
        _remember(round_obj, answer if state["lang"] == "en" else "", result)
    _save(round_obj, state, "questions_asked")

    hints = E._speech_hints_for_round(  # noqa: SLF001
        round_obj, next_q, question_meta={"category": "technical", "kind": "generated"}, answer_text=answer,
        next_move="")
    # Recognition and waiting for the answer to end have already taken a moment.
    pause = 0 if not answer else min(350, 150 + 4 * len(answer.split()))
    return {
        "candidate_message": cand, "interviewer_reply": reply_msg, "reply": reply, "advanced": next_q is not None,
        "correctness": (result or {}).get("correctness", "unknown"), "score": result, "next_question": next_q,
        "coaching": E._maybe_coaching(round_obj, meta, result, answer) if result and state["lang"] == "en" else None,  # noqa: SLF001
        "skipped": skipped, **hints, "v2_extra": {"stage": state["stage"], "pause_ms_before": pause},
    }


def _remember(round_obj, answer: str, result: dict) -> None:
    """Feed the conversation memory that the end-of-round report narrative reads."""
    try:
        from apps.interviews.services import engine as E
        from apps.interviews.services.answer_text import sanitize_answer
        from apps.interviews.services.conversation_intelligence import empty_memory, update_memory

        conv = E._conversation_meta(round_obj)  # noqa: SLF001
        clean, _ = sanitize_answer(answer)
        gated = any(f in (result.get("flags") or []) for f in ("off_topic", "question_echo", "keyword_stuffing", "prompt_injection"))
        conv["memory"] = update_memory(conv.get("memory") or empty_memory(), answer_text="" if gated else clean,
                                       score_result=result, question_topic=result.get("question_topic"))
    except Exception:  # noqa: BLE001
        log.exception("dialogue: conversation memory update failed")
