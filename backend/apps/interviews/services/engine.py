"""Core interview session orchestration."""

from __future__ import annotations

import re
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.interviews.models import (
    InterviewCampaign,
    InterviewMessage,
    InterviewReport,
    InterviewRound,
)
from apps.interviews.services.answer_text import sanitize_answer
from apps.interviews.services.campaign_builder import unlock_next_round
from apps.interviews.services.certificate import issue_certificate
from apps.interviews.services.interview_ai import (
    _is_small_talk,
    detect_question_intent,
    generate_clarification_reply,
    generate_clarify_probe,
    generate_force_advance_reply,
    generate_interviewer_reply,
    generate_transition_bridge,
    generate_unclear_audio_reply,
    is_candidate_question,
)
from apps.interviews.services.question_generator import (
    _strip_question_decoration,
    generate_question,
    plan_round_topics,
    starting_difficulty,
)
from apps.interviews.services.conversation_intelligence import (
    empty_memory,
    update_memory,
)
from apps.interviews.services.question_selector import round_category_mix, select_next_question
from apps.interviews.services.scoring import (
    CORRECTNESS_CORRECT,
    CORRECTNESS_OFF_BASE,
    CORRECTNESS_PARTIAL,
    CORRECTNESS_UNKNOWN,
    MIN_SCORED_ANSWERS_TO_PASS,
    aggregate_round_scores,
    best_attempt_per_question,
    build_strengths_and_improvements,
    is_warmup_row,
    score_answer,
)


def _ai_may_speak(round_obj: InterviewRound) -> bool:
    try:
        from apps.interviews.services.admin_host import ai_interviewer_active

        return ai_interviewer_active(round_obj)
    except Exception:  # noqa: BLE001
        return True


def _host_mode_response(
    round_obj: InterviewRound,
    *,
    cand_msg: InterviewMessage,
    score_result: dict | None = None,
    acknowledge: bool = True,
) -> dict:
    """Return after storing the candidate turn while a human admin hosts."""
    from apps.interviews.services.admin_host import host_mode_ack_reply, host_state

    st = host_state(round_obj)
    interviewer_msg = None
    reply = ""
    if acknowledge and (cand_msg.content or "").strip():
        reply = host_mode_ack_reply(st.get("display_name") or "")
        interviewer_msg = InterviewMessage.objects.create(
            round=round_obj,
            role="interviewer",
            content=reply,
            message_type="follow_up",
            metadata={"admin_host": True, "host_ack": True, "advanced": False},
        )
    hints = _speech_hints_for_round(round_obj, question_meta={})
    return {
        "candidate_message": cand_msg,
        "interviewer_reply": interviewer_msg,
        "reply": reply,
        "advanced": False,
        "correctness": (score_result or {}).get("correctness", "unknown"),
        "score": score_result,
        "next_question": None,
        "coaching": None,
        "skipped": (score_result or {}).get("quality") == "skipped",
        "host_mode": True,
        "ai_paused": True,
        **hints,
    }


# WS4 — the intro is now GREETING + AGENDA ONLY. It deliberately does NOT carry
# the first question; ``start_round`` follows it with a separate warm-up question
# ("Tell me about yourself…") so the opening reads like a real interview rather
# than jumping straight into a drill embedded in the greeting.
INTRO_TEMPLATES = {
    "technical": (
        "Hi, I'm {persona}. Thanks for joining — I've got your resume pulled up. "
        "We'll spend about {minutes} minutes on technical depth, troubleshooting, and maybe a hands-on scenario. "
        "Camera and mic stay on please; if either drops for five minutes we'll need to end the session. "
        "Let's ease in first."
    ),
    "manager": (
        "Hey, {persona} here — engineering manager round. We'll talk incidents, SLAs, ITIL-style process, "
        "and how you work with teams. About {minutes} minutes. Let's start with some background."
    ),
    "hr": (
        "Hi! I'm {persona} from people ops. Casual chat — background, motivation, logistics. "
        "Roughly {minutes} minutes. Let's just get to know each other a bit first."
    ),
    "deep_dive": (
        "I'm {persona}. This round goes deeper on gaps or strengths from round one — architecture, trade-offs, war stories. "
        "{minutes} minutes. Let's warm up before we dive in."
    ),
    "leadership": (
        "I'm {persona}. Leadership and stakeholder round — influence without authority, mentoring, delivery under pressure. "
        "Let's start with a bit of background."
    ),
}


def _bare_question(text: str) -> str:
    """The question itself, without spoken stitches, personalisation wrappers or the
    de-duplication angle suffix the generator may have added."""
    try:
        return _strip_question_decoration(text or "")
    except Exception:  # noqa: BLE001
        return (text or "").strip()


def _profile_for_round(round_obj: InterviewRound) -> dict:
    return round_obj.campaign.profile_snapshot or {}


def _detect_topic_from_meta(last_q_msg) -> str | None:
    if last_q_msg is None or not isinstance(getattr(last_q_msg, "metadata", None), dict):
        return None
    return last_q_msg.metadata.get("topic")


def start_round(round_obj: InterviewRound) -> dict:
    # Re-fetch with lock to prevent concurrent starts.
    # "schedulable" is the initial status of round 1 (and of unlocked later
    # rounds); the start endpoint allows starting directly from it, so it must
    # be a valid startable status here too — otherwise we return a payload with
    # no "message" key and the view 500s with KeyError.
    from django.db import transaction as db_transaction
    with db_transaction.atomic():
        locked = InterviewRound.objects.select_for_update().get(pk=round_obj.pk)
        if locked.status == "in_progress":
            # Already started — return the existing intro so the caller can resume
            # instead of 500ing. Idempotent restart.
            round_obj.status = locked.status
            round_obj.started_at = locked.started_at
            round_obj.ends_at = locked.ends_at
            existing_intro = (
                locked.messages.filter(role="interviewer", message_type="introduction")
                .order_by("created_at")
                .first()
            )
            if existing_intro:
                return {
                    "message": existing_intro,
                    "ends_at": locked.ends_at.isoformat() if locked.ends_at else None,
                    "already_started": True,
                }
            # In progress but somehow no intro — fall through to create one below
            # without resetting the running timer.
        elif locked.status not in ("scheduled", "ready", "schedulable"):
            # Ended/cancelled/locked — not startable. Signal to the caller.
            round_obj.status = locked.status
            return {"not_startable": True, "status": locked.status}
        now = timezone.now()
        was_in_progress = locked.status == "in_progress"
        locked.status = "in_progress"
        if not was_in_progress:
            locked.started_at = now
            locked.ends_at = now + timedelta(minutes=locked.duration_minutes + locked.extension_minutes)
        locked.save(update_fields=["status", "started_at", "ends_at"])
    round_obj.status = "in_progress"
    round_obj.started_at = locked.started_at
    round_obj.ends_at = locked.ends_at

    campaign = round_obj.campaign
    if getattr(campaign, "is_sample", False):
        from apps.interviews.services.sample_interview import mark_sample_used
        mark_sample_used(campaign.user)

    # INTERVIEW_ENGINE=v2 (default v1): the conversation engine v2 runs the round behind this same API.
    from apps.interviews.services.v2 import adapter as _v2

    if _v2.wants_v2(round_obj):
        return _v2.start(round_obj)

    # Desktop app: the spoken conversation engine (English, Hindi, Telugu).
    from apps.interviews.services.dialogue import adapter as _dialogue

    if _dialogue.wants_dialogue(round_obj):
        return _dialogue.start(round_obj)

    snap = _profile_for_round(round_obj)

    # Resume/JD analysis drives this round: seed a topic agenda from the resume +
    # chosen tech, and set a seniority/years-aware starting difficulty. Stored on
    # the round so every generated question this round pulls from the same plan.
    # Guarded so a malformed snapshot can never block the start.
    try:
        meta = dict(round_obj.metadata or {})
        if "topic_agenda" not in meta:
            meta["topic_agenda"] = plan_round_topics(round_obj.round_type, snap)
        round_obj.metadata = meta
        seed_difficulty = starting_difficulty(snap)
        # Deep-dive / leadership push one notch harder than the baseline level.
        if round_obj.round_type in ("deep_dive", "leadership"):
            seed_difficulty = min(5, seed_difficulty + 1)
        round_obj.difficulty_level = seed_difficulty
        round_obj.save(update_fields=["metadata", "difficulty_level"])
    except Exception:  # noqa: BLE001 - planning is best-effort, never fatal
        pass
    # Seed conversation memory for cross-turn intelligence + P2.R6 framing beats.
    try:
        conv = _conversation_meta(round_obj)
        dirty = False
        if "memory" not in conv:
            conv["memory"] = empty_memory()
            dirty = True
        if "framing_beats" not in conv:
            from apps.interviews.services.realism.framing import (
                framing_beat_sequence,
                framing_signoff,
            )

            conv["framing_beats"] = framing_beat_sequence(
                duration_minutes=round_obj.duration_minutes or 45,
            )
            conv["framing_signoff"] = framing_signoff()
            dirty = True
        if dirty:
            round_obj.save(update_fields=["metadata"])
    except Exception:  # noqa: BLE001
        pass
    # Resolve these defensively: snapshot values can be explicitly None (not just
    # missing), and "None + ' role'" would raise TypeError and 500 the start.
    level = snap.get("experience_level") or "mid"
    target_role = snap.get("target_role") or ""
    company = snap.get("current_company") or "your current company"
    if getattr(campaign, "is_sample", False):
        intro = (
            f"Hi, I'm {round_obj.persona_name}. Welcome to your free {round_obj.duration_minutes}-minute sample interview. "
            "We'll cover a few quick technical questions so you can experience voice Q&A, scoring, and feedback. "
            "Camera and mic must stay on. This is a preview — subscribe for full 3–5 round cycles and certificates. "
            "Let's ease in first."
        )
    else:
        tpl = INTRO_TEMPLATES.get(round_obj.round_type, INTRO_TEMPLATES["technical"])
        intro = tpl.format(
            persona=round_obj.persona_name or "your interviewer",
            minutes=round_obj.duration_minutes,
            company=company,
            role=target_role or f"{level} role",
        )
    msg = InterviewMessage.objects.create(
        role="interviewer",
        round=round_obj,
        content=intro,
        message_type="introduction",
    )

    # WS4 — follow the greeting with a real warm-up question ("Tell me about
    # yourself and your background") so the round opens like a human interview.
    # Best-effort: a failure here must never block the start (the candidate can
    # still answer and the next /message/ will generate a question).
    try:
        warmup = ask_next_question(round_obj)
        if warmup is not None:
            return {
                "message": msg,
                "first_question": warmup,
                "ends_at": round_obj.ends_at.isoformat() if round_obj.ends_at else None,
            }
    except Exception:  # noqa: BLE001 - opener generation is best-effort
        pass
    return {"message": msg, "ends_at": round_obj.ends_at.isoformat() if round_obj.ends_at else None}


def _last_candidate_answer(round_obj: InterviewRound):
    """Most recent candidate message + its stored quality (for probing)."""
    cand = (
        round_obj.messages.filter(role="candidate")
        .order_by("-created_at")
        .first()
    )
    if not cand:
        return "", ""
    quality = (cand.metadata or {}).get("quality", "") if isinstance(cand.metadata, dict) else ""
    return cand.content or "", quality


def _asked_question_texts(round_obj: InterviewRound) -> list[str]:
    """Texts the generated question must NOT duplicate. Covers every interviewer
    question/practical turn already asked this round (both generated and banked),
    plus the recent conversational follow-up replies — so the next *question*
    never simply echoes the acknowledgement the engine just spoke."""
    questions = list(
        round_obj.messages.filter(
            role="interviewer", message_type__in=("question", "practical")
        ).values_list("content", flat=True)
    )
    recent_replies = list(
        round_obj.messages.filter(role="interviewer", message_type="follow_up")
        .order_by("-created_at")
        .values_list("content", flat=True)[:3]
    )
    return questions + recent_replies


def _conversation_meta(round_obj: InterviewRound) -> dict:
    """The mutable conversation-context bucket on round.metadata used to track
    WS2 reprompt counts and WS3 'turns since last cross'. Lives on the existing
    ``metadata`` JSONField — no migration. Always returns a dict reference whose
    parent (round.metadata) is also normalized to a dict."""
    meta = round_obj.metadata if isinstance(round_obj.metadata, dict) else {}
    round_obj.metadata = meta
    return meta.setdefault("conversation", {})


def _apply_reply_realism(
    round_obj: InterviewRound,
    reply: str,
    *,
    score_result: dict | None = None,
    answer_text: str = "",
    quality: str = "",
    allow_callback: bool = True,
    variety: bool = True,
) -> str:
    """P2.R5 callback memory + P2.R7 phrasing variety on interviewer replies.

    Mutates ``round.metadata.conversation`` (used_openers / callback_phrases).
    Caller should save metadata after. Failures never block the interview.
    """
    text = (reply or "").strip()
    if not text:
        return text
    try:
        from apps.interviews.services.realism.callbacks import (
            extract_callback_phrases,
            maybe_callback_opener,
            phrases_from_meta,
            remember_phrases,
        )
        from apps.interviews.services.realism.phrasing import (
            apply_variety,
            load_used_openers,
            store_used_openers,
        )

        conv = _conversation_meta(round_obj)
        score_result = score_result or {}
        prior_phrases = phrases_from_meta(conv)
        new_phrases = extract_callback_phrases(
            answer_text,
            expected_keywords=list(score_result.get("expected_signals") or []),
        )
        if new_phrases:
            remember_phrases(conv, new_phrases)

        reaction = (quality or score_result.get("quality") or "partial").lower()
        if reaction not in ("strong", "partial", "weak", "off_topic", "skipped", "reprompt"):
            if reaction in ("adequate", "good"):
                reaction = "strong"
            elif reaction in ("brief",):
                reaction = "weak"
            else:
                reaction = "partial"

        turn_index = 0
        try:
            turn_index = int(round_obj.messages.count())
        except Exception:  # noqa: BLE001
            turn_index = 0
        # An opener like "Almost —" is wrong for an off-topic / echoed / "I don't know" answer.
        if variety and not any(
            f in (score_result.get("flags") or [])
            for f in ("off_topic", "question_echo", "keyword_stuffing", "idk", "prompt_injection")
        ):
            used = load_used_openers(conv)
            text, used = apply_variety(
                text,
                reaction=reaction,
                used_openers=used,
                answer_text=answer_text,
                turn_index=turn_index,
                stt_confidence=score_result.get("stt_confidence"),
            )
            store_used_openers(conv, used)

        flagged = bool(score_result.get("flags"))
        if allow_callback and prior_phrases and not flagged and reaction in ("strong", "partial", "adequate"):
            cb = maybe_callback_opener(prior_phrases, chance=0.28)
            if cb:
                text = f"{cb} {text}".strip()
        return text
    except Exception:  # noqa: BLE001
        return (reply or "").strip()


def _drop_question_sentences(text: str) -> str:
    """Remove interrogative sentences from an interviewer reaction that is followed by its own
    next question.  Keeps statements (feedback, acknowledgements) untouched."""
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    kept = [p for p in parts if p and not p.rstrip().endswith("?")]
    return " ".join(kept).strip()


def _clarifications_since(round_obj: InterviewRound, last_q_msg) -> int:
    """How many clarification replies the interviewer already gave on the CURRENT question."""
    if last_q_msg is None:
        return 0
    n = 0
    for m in round_obj.messages.filter(role="interviewer", created_at__gt=last_q_msg.created_at).only("metadata"):
        if isinstance(m.metadata, dict) and m.metadata.get("clarification"):
            n += 1
    return n


def _reprompt_count(round_obj: InterviewRound, question_text: str) -> int:
    """How many times THIS exact question has already been re-asked (WS2)."""
    conv = _conversation_meta(round_obj)
    key = _normalize_q(question_text)
    return int((conv.get("reprompts") or {}).get(key, 0))


def _bump_reprompt(round_obj: InterviewRound, question_text: str) -> int:
    conv = _conversation_meta(round_obj)
    reprompts = conv.setdefault("reprompts", {})
    key = _normalize_q(question_text)
    reprompts[key] = int(reprompts.get(key, 0)) + 1
    return reprompts[key]


def _normalize_q(text: str) -> str:
    import re as _re
    return _re.sub(r"\s+", " ", (text or "").strip().lower())[:200]


def _turns_since_last_cross(round_obj: InterviewRound) -> int:
    conv = _conversation_meta(round_obj)
    # Default high so the FIRST follow-up always qualifies as a cross (WS3).
    return int(conv.get("turns_since_cross", 99))


def _record_cross_state(round_obj: InterviewRound, asked_kind: str) -> None:
    """After asking a question, update 'turns since last cross' (WS3): reset to 0
    when we just cross-questioned, otherwise increment."""
    conv = _conversation_meta(round_obj)
    if asked_kind == "cross":
        conv["turns_since_cross"] = 0
    else:
        conv["turns_since_cross"] = int(conv.get("turns_since_cross", 99)) + 1


def _last_validated_command(round_obj: InterviewRound, question_id) -> str:
    """WS7: the candidate's actual validated practical command/code text, read
    from the round metadata the practical-validate endpoint persists. Returns ''
    when there's nothing validated for this question."""
    if question_id is None:
        return ""
    meta = round_obj.metadata if isinstance(round_obj.metadata, dict) else {}
    bucket = meta.get("practical_validations") or {}
    entry = bucket.get(str(question_id)) or {}
    if not entry.get("validated"):
        return ""
    # Endpoint persists the submitted text under "answer" (and may add "text").
    return (entry.get("text") or entry.get("answer") or entry.get("command") or "").strip()


def _maybe_supplemental_practical(round_obj, snap, asked_ids, category):
    """The DB bank is now a SUPPLEMENT, not the driver. Its highest-value use is
    seeding *practical* (hands-on) questions, because those carry a real
    ``practical_config`` that powers inline command/code validation (P2.4) — the
    generator only produces prose questions. So when the round's rotation lands
    on a practical slot AND the admin has seeded a matching practical question,
    surface it. If the bank is empty this simply returns None and generation
    takes over — the interview still runs fully.
    """
    if category != "practical":
        return None
    try:
        return select_next_question(
            round_type=round_obj.round_type,
            experience_level=snap.get("experience_level", round_obj.campaign.experience_level),
            technology_id=round_obj.campaign.primary_technology_id,
            technology_tags=snap.get("secondary_technologies"),
            difficulty=round_obj.difficulty_level,
            exclude_ids=asked_ids,
            category_preference="practical",
            strong_streak=round_obj.strong_answers_streak,
        )
    except Exception:  # noqa: BLE001 - bank lookup must never break generation
        return None


def ask_next_question(round_obj: InterviewRound) -> InterviewMessage | None:
    """Ask the next question — DYNAMIC GENERATION FIRST, bank as a supplement.

    The interview is now driven by ``question_generator.generate_question``,
    which builds the next question from the candidate's last answer (quoting /
    cross-questioning it), the resume-derived topic agenda, the chosen
    tech/level, and the running conversation. The curated ``InterviewQuestion``
    bank is used only as a *seed/supplement* — specifically to surface
    admin-authored *practical* questions (which carry hands-on validation
    config). With an empty bank the round still runs entirely on generation.
    """
    from apps.interviews.services.v2 import adapter as _v2

    if _v2.is_v2_round(round_obj):
        return _v2.current_question_message(round_obj)  # v2 decides the next question inside submit_answer
    from apps.interviews.services.dialogue import adapter as _dialogue

    if _dialogue.is_dialogue_round(round_obj):
        return _dialogue.current_question_message(round_obj)

    campaign = round_obj.campaign
    snap = _profile_for_round(round_obj)
    category = round_category_mix(round_obj.round_type, round_obj.questions_asked)

    # SUPPLEMENT: only practical slots may borrow a curated banked question,
    # because those carry the practical_config the generator can't synthesize.
    asked_ids = list(
        round_obj.messages.filter(question__isnull=False).values_list("question_id", flat=True)
    )
    banked = _maybe_supplemental_practical(round_obj, snap, asked_ids, category)
    if banked is not None and getattr(banked, "category", "") == "practical":
        content = banked.question_text
        if banked.practical_config.get("setup"):
            content = f"{banked.question_text}\n\n{banked.practical_config['setup']}"
        msg = InterviewMessage.objects.create(
            round=round_obj,
            role="interviewer",
            content=content,
            message_type="practical",
            question=banked,
            metadata={
                "category": "practical",
                "practical_config": banked.practical_config,
                "source": "bank_supplement",
            },
        )
        round_obj.questions_asked += 1
        _record_cross_state(round_obj, "practical")
        round_obj.save(update_fields=["questions_asked", "metadata"])
        return msg

    # PRIMARY: generate the next question dynamically (never returns None).
    conv = _conversation_meta(round_obj)
    memory = conv.get("memory") if isinstance(conv.get("memory"), dict) else empty_memory()
    last_answer, last_quality = _last_candidate_answer(round_obj)
    seconds_left = None
    if round_obj.ends_at:
        seconds_left = max(0, (round_obj.ends_at - timezone.now()).total_seconds())
    tail = [
        {"role": m.role, "content": (m.content or "")[:200]}
        for m in reversed(list(round_obj.messages.order_by("-created_at")[:8]))
    ]
    agenda = (round_obj.metadata or {}).get("topic_agenda") if isinstance(round_obj.metadata, dict) else None

    # WS7 — if the most recently answered question was a practical and the
    # candidate's command/code was validated, feed the ACTUAL command text so the
    # next question quotes what they ran. WS3 — pass 'turns since last cross' so
    # the generator guarantees the first follow-up cross-questions but doesn't
    # quiz on every turn.
    last_q_msg = (
        round_obj.messages.filter(
            role="interviewer", message_type__in=("question", "practical")
        )
        .order_by("-created_at")
        .first()
    )
    last_command = ""
    last_question_kind = ""
    last_practical_config: dict = {}
    if last_q_msg is not None:
        vkey = last_q_msg.question_id if last_q_msg.question_id else f"msg:{last_q_msg.id}"
        last_command = _last_validated_command(round_obj, vkey)
        meta = last_q_msg.metadata if isinstance(last_q_msg.metadata, dict) else {}
        last_question_kind = meta.get("kind") or ""
        last_practical_config = dict(meta.get("practical_config") or {})

    gen = generate_question(
        round_type=round_obj.round_type,
        profile_snapshot=snap,
        difficulty=round_obj.difficulty_level,
        questions_asked=round_obj.questions_asked,
        last_answer=last_answer,
        last_answer_quality=last_quality,
        topic_agenda=agenda,
        asked_texts=_asked_question_texts(round_obj),
        conversation_tail=tail,
        strong_streak=round_obj.strong_answers_streak,
        category_preference=category,
        last_command=last_command,
        turns_since_last_cross=_turns_since_last_cross(round_obj),
        system_design_prompt=conv.get("system_design_prompt", ""),
        system_design_phase=conv.get("system_design_phase", ""),
        # The conversation brain reads ``memory["campaign_memory"]``; it lives next to ``memory`` in
        # round metadata, so it was never found and the policy silently fell back to the raw
        # pattern-extracted claims (fragments cut at 90 characters).
        memory={**memory, "campaign_memory": conv.get("campaign_memory") or {}},
        seconds_left=seconds_left,
        active_incident=conv.get("active_incident"),
        last_question_kind=last_question_kind,
        last_practical_config=last_practical_config,
    )

    # Optional self-hosted LLM phrasing (audit Y1f): rules decide *what* to ask;
    # LLM only rewrites *how* when FIXITLAB_LLM_GENERATE_URL is set.
    try:
        from dataclasses import replace

        from .voice_stack import polish_or_original

        polished = polish_or_original(
            "You are a concise technical interviewer. Rewrite the question below "
            "in natural spoken English. Keep the same technical ask and difficulty. "
            "One question only, under 60 words. No preamble.",
            gen.text,
            max_tokens=120,
        )
        if polished != gen.text:
            gen = replace(gen, text=polished)
    except Exception:  # noqa: BLE001
        pass

    msg = InterviewMessage.objects.create(
        round=round_obj,
        role="interviewer",
        content=gen.text,
        message_type=gen.message_type,
        question=None,  # dynamically generated — not a DB bank row
        metadata={
            "category": gen.category,
            "practical_config": gen.practical_config,
            "topic": gen.topic,
            "difficulty": gen.difficulty,
            "kind": gen.kind,
            "source": "generated",
            # Concepts the answer is graded against (server-side; stripped from API output).
            "expected_keywords": list(gen.expected_keywords or []),
        },
    )
    round_obj.questions_asked += 1
    # Remember which agenda topics have actually been ASKED (the generator's coverage guard).
    if gen.topic:
        asked = memory.setdefault("topics_asked", {})
        asked[gen.topic] = int(asked.get(gen.topic, 0)) + 1
        conv["memory"] = memory
    # WS3 — track whether this turn was a cross-question so the generator can
    # avoid quizzing every turn while still guaranteeing the first follow-up.
    _record_cross_state(round_obj, gen.kind)
    if gen.category == "system_design":
        pc = gen.practical_config or {}
        if pc.get("design_prompt"):
            conv["system_design_prompt"] = pc["design_prompt"]
        if pc.get("design_phase"):
            conv["system_design_phase"] = pc["design_phase"]
    if gen.kind == "incident" or gen.category == "scenario":
        pc = gen.practical_config or {}
        if pc.get("incident_scenario"):
            conv["active_incident"] = {
                "title": pc.get("incident_title"),
                "scenario": pc.get("incident_scenario"),
                "revealed": pc.get("incident_revealed", 0),
                "phase": pc.get("incident_phase", "investigate"),
            }
    if gen.kind in ("live_coding", "live_coding_followup"):
        pc = gen.practical_config or {}
        if pc.get("coding_title"):
            conv["live_coding_title"] = pc["coding_title"]
        if pc.get("live_coding_phase"):
            conv["live_coding_phase"] = pc["live_coding_phase"]
        if pc.get("expected_signals"):
            conv["live_coding_signals"] = pc["expected_signals"]
    round_obj.save(update_fields=["questions_asked", "metadata"])
    return msg


def _recent_tail(round_obj: InterviewRound, limit: int = 6) -> list[dict]:
    return list(
        reversed(
            [
                {"role": m.role, "content": (m.content or "")[:400]}
                for m in round_obj.messages.order_by("-created_at")[:limit]
            ]
        )
    )


def _speech_hints_for_round(
    round_obj: InterviewRound,
    next_q=None,
    *,
    question_meta: dict | None = None,
    answer_text: str = "",
    next_move: str = "",
    scoring_elapsed_ms: float | None = None,
) -> dict:
    """Persona speech cadence + adaptive thinking delay for the frontend TTS layer."""
    from apps.interviews.services.persona_style import speech_profile, thinking_delay_ms

    meta = question_meta if isinstance(question_meta, dict) else {}
    if next_q is not None and isinstance(getattr(next_q, "metadata", None), dict):
        meta = {**meta, **next_q.metadata}
    difficulty = meta.get("difficulty") or round_obj.difficulty_level or 2
    conv = (round_obj.metadata or {}).get("conversation") or {}
    memory = conv.get("memory") if isinstance(conv.get("memory"), dict) else {}
    tone = memory.get("tone") or "neutral"

    profile = speech_profile(round_obj.round_type, round_obj.persona_voice_id or "")
    move = next_move or ("reprompt" if meta.get("reprompt") else "")
    delay = thinking_delay_ms(
        round_obj.round_type,
        difficulty=int(difficulty),
        question_kind=str(meta.get("kind") or ""),
        category=str(meta.get("category") or ""),
        persona_voice_id=round_obj.persona_voice_id or "",
        answer_text=answer_text or "",
        next_move=move,
        scoring_elapsed_ms=scoring_elapsed_ms,
    )
    if tone == "nervous":
        delay = max(500, int(delay * 0.85))
        profile = {**profile, "rate": round(max(0.88, profile.get("rate", 0.96) - 0.04), 2)}
    elif tone == "confident":
        delay = min(3500, int(delay * 1.08))
    return {"speech_profile": profile, "thinking_delay_ms": delay, "candidate_tone": tone}


def _should_reprompt_answer(score_result: dict, correctness: str) -> bool:
    """Re-ask only when the answer genuinely didn't land — not when it's concise but correct."""
    quality = score_result.get("quality", "")
    # Skipped / empty answers always advance (user skip, silence timeout, force next).
    if quality == "skipped":
        return False
    if correctness == CORRECTNESS_CORRECT:
        return False
    if score_result.get("command_validated"):
        return False
    # Soft "partial + adequate" used to skip probes even when the answer missed
    # the question — that made wrong answers feel unchallenged. Always probe
    # off-base / low-relevance; only skip probe when partial is clearly on-topic.
    relevance = float(score_result.get("relevance_score") or score_result.get("relevance") or 0)
    if correctness == CORRECTNESS_OFF_BASE:
        return True
    if relevance and relevance < 0.35:
        return True
    hit_rate = float(score_result.get("keyword_hit_rate") or 0)
    if hit_rate >= 0.45 and correctness == CORRECTNESS_PARTIAL:
        return False
    if correctness == CORRECTNESS_PARTIAL and quality in ("strong",) and hit_rate >= 0.3:
        return False
    if score_result.get("topic_detected") and quality == "brief" and hit_rate >= 0.35:
        return False
    if quality in ("weak", "brief"):
        return True
    if correctness in (CORRECTNESS_OFF_BASE, CORRECTNESS_UNKNOWN, CORRECTNESS_PARTIAL):
        return True
    return False


def _submit_force_advance(
    round_obj: InterviewRound,
    *,
    question,
    question_text: str,
    answer_text: str,
    meta: dict,
) -> dict:
    """User chose to skip / force-advance — move on without scoring or re-prompt."""
    partial = (answer_text or "").strip()
    cand_msg = InterviewMessage.objects.create(
        round=round_obj,
        role="candidate",
        content=partial,
        message_type="skip" if not partial else "text",
        question=question,
        score=None,
        metadata={"user_skip": True, "force_advance": True},
    )
    if not _ai_may_speak(round_obj):
        return _host_mode_response(round_obj, cand_msg=cand_msg, acknowledge=bool(partial))
    next_q = None
    if _should_ask_another(round_obj):
        try:
            next_q = ask_next_question(round_obj)
        except Exception:  # noqa: BLE001
            next_q = None
    try:
        reply = generate_force_advance_reply(
            had_partial_answer=bool(partial),
            has_next_question=bool(next_q),
            conversation_tail=_recent_tail(round_obj),
        )
    except Exception:  # noqa: BLE001
        reply = "No problem — let's move on." if next_q else "No problem — that wraps this round."
    interviewer_msg = InterviewMessage.objects.create(
        round=round_obj,
        role="interviewer",
        content=reply,
        message_type="follow_up",
        metadata={"force_advance": True, "advanced": bool(next_q)},
    )
    return {
        "candidate_message": cand_msg,
        "interviewer_reply": interviewer_msg,
        "reply": reply,
        "advanced": bool(next_q),
        "correctness": "unknown",
        "score": None,
        "next_question": next_q,
        "coaching": None,
        "skipped": not partial,
    }


def _submit_unclear_audio(
    round_obj: InterviewRound,
    *,
    question,
    question_text: str,
    answer_text: str,
    meta: dict,
) -> dict:
    """Voice/transcription was unclear — re-ask WITHOUT judging the answer wrong."""
    partial = (answer_text or "").strip()
    cand_msg = InterviewMessage.objects.create(
        round=round_obj,
        role="candidate",
        content=partial or "[voice unclear]",
        message_type="text",
        question=question,
        score=None,
        metadata={
            "audio_unclear": True,
            "transcription_confidence": meta.get("transcription_confidence"),
        },
    )
    if not _ai_may_speak(round_obj):
        return _host_mode_response(round_obj, cand_msg=cand_msg, acknowledge=True)
    try:
        reply = generate_unclear_audio_reply(
            question_text=question_text,
            partial_transcript=partial,
            conversation_tail=_recent_tail(round_obj),
        )
    except Exception:  # noqa: BLE001
        q = (question_text or "").strip()
        reply = (
            "Sorry — I didn't catch that clearly. Could be the line or background noise. "
            f"Take your time and try again. Same question: {q}" if q else
            "Sorry — I didn't catch that clearly. Take your time and try again."
        )
    interviewer_msg = InterviewMessage.objects.create(
        round=round_obj,
        role="interviewer",
        content=reply,
        message_type="follow_up",
        metadata={"audio_unclear": True, "advanced": False},
    )
    return {
        "candidate_message": cand_msg,
        "interviewer_reply": interviewer_msg,
        "reply": reply,
        "advanced": False,
        "correctness": "unknown",
        "score": None,
        "next_question": None,
        "coaching": None,
        "skipped": False,
    }


def submit_answer(round_obj: InterviewRound, answer_text: str, metadata: dict | None = None) -> dict:
    from apps.interviews.services.v2 import adapter as _v2

    if _v2.is_v2_round(round_obj):
        return _v2.submit(round_obj, answer_text, metadata)
    from apps.interviews.services.dialogue import adapter as _dialogue

    if _dialogue.is_dialogue_round(round_obj):
        return _dialogue.submit(round_obj, answer_text, metadata)
    meta = metadata or {}
    meta.setdefault("round_type", round_obj.round_type)
    input_type = meta.get("input_type")  # "answer" (default) | "question"

    # The last question asked is now usually a DYNAMICALLY GENERATED message with
    # no DB ``question`` FK, so match on message_type (question/practical) rather
    # than on a non-null FK — otherwise we'd score against a stale banked row (or
    # nothing) and the reply wouldn't reference what was actually just asked.
    last_q_msg = (
        round_obj.messages.filter(
            role="interviewer", message_type__in=("question", "practical")
        )
        .order_by("-created_at")
        .first()
    )
    question = last_q_msg.question if last_q_msg else None
    # The stored line may start with a spoken stitch / acknowledgement ("Nice — that's exactly
    # the kind of specificity I was looking for."); scoring, re-asks and clarifications should
    # work on the question itself.
    question_text = _bare_question(last_q_msg.content) if last_q_msg else ""

    # User explicitly skipped or tapped "Next question" — always advance, never re-prompt.
    if meta.get("force_advance") or meta.get("user_skip"):
        return _submit_force_advance(
            round_obj,
            question=question,
            question_text=question_text,
            answer_text=answer_text,
            meta=meta,
        )

    # Voice line was garbled / STT confidence low — empathize and re-ask, don't score as wrong.
    if meta.get("audio_unclear"):
        return _submit_unclear_audio(
            round_obj,
            question=question,
            question_text=question_text,
            answer_text=answer_text,
            meta=meta,
        )

    # ------------------------------------------------------------------ WS5 ---
    # The candidate is ASKING/interrupting, not answering. ANSWER it (repeat /
    # rephrase / define a term / scope) and re-ask the SAME question WITHOUT
    # scoring or advancing. Detected via input_type=='question', a trailing '?',
    # or a meta pattern ("can you repeat", "what do you mean", "clarify"…).
    if is_candidate_question(answer_text, input_type) and answer_text.strip():
        cand_msg = InterviewMessage.objects.create(
            round=round_obj,
            role="candidate",
            content=answer_text,
            message_type="question",
            question=question,
            score=None,
            metadata={"input_type": "question"},
        )
        if not _ai_may_speak(round_obj):
            return _host_mode_response(round_obj, cand_msg=cand_msg, acknowledge=True)
        try:
            reply = generate_clarification_reply(
                candidate_question=answer_text,
                question_text=question_text,
                intent=detect_question_intent(answer_text),
                conversation_tail=_recent_tail(round_obj),
                repeat_count=_clarifications_since(round_obj, last_q_msg),
            )
        except Exception:  # noqa: BLE001 - clarification must never 500 a live round
            reply = f"Sure — here it is again: {question_text}".strip() or "Let me restate the question."
        interviewer_msg = InterviewMessage.objects.create(
            round=round_obj,
            role="interviewer",
            content=reply,
            message_type="follow_up",
            metadata={"clarification": True, "advanced": False},
        )
        return {
            "candidate_message": cand_msg,
            "interviewer_reply": interviewer_msg,
            "reply": reply,
            "advanced": False,
            "correctness": "unknown",
            "score": None,
            "next_question": None,
            "coaching": None,
            "skipped": False,
        }

    # If the candidate already validated their inline practical command/code for
    # THIS question (P2.4), honour that verified correctness in scoring (+15) even
    # if the typed answer here is a prose recap of what they did.
    if last_q_msg and last_q_msg.message_type == "practical" and not meta.get("command_validated"):
        try:
            from apps.interviews.services.practical_lab import practical_validation_passed

            vkey = last_q_msg.question_id if last_q_msg.question_id else f"msg:{last_q_msg.id}"
            if practical_validation_passed(round_obj, vkey):
                meta["command_validated"] = True
        except Exception:  # noqa: BLE001 - never let the bonus lookup break scoring
            pass

    last_q_category = ""
    last_q_kind = ""
    last_q_difficulty = round_obj.difficulty_level or 2
    if last_q_msg is not None and isinstance(last_q_msg.metadata, dict):
        last_q_category = last_q_msg.metadata.get("category") or last_q_msg.metadata.get("kind") or ""
        last_q_kind = last_q_msg.metadata.get("kind") or ""
        last_q_difficulty = last_q_msg.metadata.get("difficulty") or last_q_difficulty
    meta["question_category"] = last_q_category
    meta["question_kind"] = last_q_kind
    # Generated questions have question=None — without the spoken text in meta,
    # semantic relevance always returns 0.5 and correctness becomes length theatre.
    if question_text and not meta.get("question_text"):
        meta["question_text"] = question_text
    if last_q_msg and isinstance(last_q_msg.metadata, dict):
        for key in ("expected_keywords", "expected_signals", "topic"):
            if key in last_q_msg.metadata and key not in meta:
                meta[key] = last_q_msg.metadata[key]

    from apps.interviews.services.realism.timing import wall_ms

    _score_t0 = wall_ms()
    score_result = score_answer(question, answer_text, meta)
    _scoring_elapsed_ms = wall_ms() - _score_t0
    if meta.get("transcription_confidence") is not None:
        score_result["stt_confidence"] = meta.get("transcription_confidence")
    score_result["question_category"] = last_q_category
    score_result["question_kind"] = last_q_kind
    score_result["question_difficulty"] = last_q_difficulty
    score_result["question_topic"] = _detect_topic_from_meta(last_q_msg)
    # Stable key of the question this answer belongs to: the end-of-round aggregate keeps
    # the BEST attempt per question, so being probed and answering again is not penalised
    # twice and a double-submitted answer is not counted twice.
    score_result["question_key"] = _normalize_q(question_text) or f"msg:{last_q_msg.id if last_q_msg else 0}"
    clean_answer, _inj = sanitize_answer(answer_text)
    gated_answer = any(
        f in (score_result.get("flags") or []) for f in ("off_topic", "question_echo", "keyword_stuffing", "prompt_injection")
    ) or _is_small_talk(answer_text)
    if last_q_msg and isinstance(last_q_msg.metadata, dict):
        pc = last_q_msg.metadata.get("practical_config") or {}
        if isinstance(pc, dict):
            score_result["expected_signals"] = pc.get("expected_signals") or []
            score_result["live_coding_phase"] = pc.get("live_coding_phase") or ""

    conv = _conversation_meta(round_obj)
    # Off-topic / echoed / keyword-dump / injected text must not seed the phrases, claims and
    # topic hits that later turns quote back to the candidate.
    memory = update_memory(
        conv.get("memory") if isinstance(conv.get("memory"), dict) else empty_memory(),
        answer_text="" if gated_answer else clean_answer,
        score_result=score_result,
        question_topic=_detect_topic_from_meta(last_q_msg),
    )
    conv["memory"] = memory
    try:
        from apps.interviews.services.conversation import analyze_answer, update_campaign_memory
        from apps.interviews.services.conversation.memory import CampaignMemory

        analysis = analyze_answer(answer_text="" if gated_answer else clean_answer, question_text=question_text)
        camp_mem = CampaignMemory.from_dict(conv.get("campaign_memory") or {})
        camp_mem = update_campaign_memory(
            camp_mem,
            analysis=analysis,
            question_text=question_text,
            topic=score_result.get("topic_detected"),
            score=float(score_result.get("score") or 0),
        )
        conv["campaign_memory"] = camp_mem.to_dict()
        q = score_result.get("quality")
        if q in ("brief", "weak"):
            memory["brief_streak"] = int(memory.get("brief_streak", 0)) + 1
        else:
            memory["brief_streak"] = 0
        conv["memory"] = memory
    except Exception:  # noqa: BLE001
        pass
    score_result["memory_tone"] = memory.get("tone")
    try:
        round_obj.save(update_fields=["metadata"])
    except Exception:  # noqa: BLE001
        pass

    correctness = score_result.get("correctness", "unknown")
    cand_msg = InterviewMessage.objects.create(
        round=round_obj,
        role="candidate",
        content=answer_text,
        message_type=meta.get("input_type", "text"),
        question=question,
        score=score_result["score"],
        metadata=score_result,
    )

    # Warm-up / small-talk answers are not technical evidence: they must neither build a strong
    # streak nor lower the difficulty ("tell me about yourself" scored like a weak technical
    # answer and demoted a mid-level candidate to the junior question band).
    if last_q_kind in ("intro", "discussion"):
        pass
    elif score_result["quality"] == "strong":
        round_obj.strong_answers_streak += 1
        # (3, not 5: the scorer's "strong" band now starts at 60, so a streak of strong answers
        # is reached at lower scores than the old thresholds assumed.)
        if round_obj.strong_answers_streak >= 3:
            round_obj.difficulty_level = min(5, round_obj.difficulty_level + 1)
    else:
        round_obj.strong_answers_streak = 0

    # Micro difficulty: adapt per answer, not only on streaks.
    score_val = float(score_result.get("score") or 0)
    if last_q_kind in ("intro", "discussion"):
        pass
    elif score_val >= 72 and score_result.get("quality") == "strong":
        round_obj.difficulty_level = min(5, round_obj.difficulty_level + 1)
    elif score_val < 42 and score_result.get("quality") in ("weak", "brief"):
        round_obj.difficulty_level = max(1, round_obj.difficulty_level - 1)

    round_obj.save(update_fields=["strong_answers_streak", "difficulty_level"])

    if not _ai_may_speak(round_obj):
        if meta.get("barge_in"):
            score_result["barge_in"] = True
        return _host_mode_response(
            round_obj,
            cand_msg=cand_msg,
            score_result=score_result,
            acknowledge=bool((answer_text or "").strip()),
        )

    # ------------------------------------------------------------------ WS2 ---
    # Acknowledge + validate the prior answer before moving on. When the answer
    # is thin (skipped / brief / weak) and we have NOT already re-prompted this
    # exact question once, DON'T advance — re-ask the SAME question with a
    # clarify/probe reply. Only advance once the answer is adequate+ OR the
    # candidate was already re-prompted once for this question.
    #
    # We deliberately do NOT re-prompt on warm-up/opening slots (intro /
    # experience / personal / casual). Drilling "tell me about yourself" for
    # "concrete commands" reads as broken; those slots always advance.
    warmup_slot = last_q_category in ("intro", "experience", "personal", "casual")

    # Small talk in answer to a question ("nice weather, did you watch the game?"): a human
    # interviewer answers the pleasantry briefly and asks the question again once, instead of
    # silently treating it as an answer and moving on.
    if (
        question_text
        and _is_small_talk(answer_text)
        and _reprompt_count(round_obj, question_text) < 1
    ):
        from apps.interviews.services.interview_ai import _SMALL_TALK_STEERS

        steer = _SMALL_TALK_STEERS[len(question_text) % len(_SMALL_TALK_STEERS)]
        reply = f"{steer} {question_text}"
        _bump_reprompt(round_obj, question_text)
        try:
            round_obj.save(update_fields=["metadata"])
        except Exception:  # noqa: BLE001
            pass
        interviewer_msg = InterviewMessage.objects.create(
            round=round_obj,
            role="interviewer",
            content=reply,
            message_type="follow_up",
            metadata={"prior_score": score_result["score"], "reprompt": True, "small_talk": True, "advanced": False},
        )
        return {
            "candidate_message": cand_msg,
            "interviewer_reply": interviewer_msg,
            "reply": reply,
            "advanced": False,
            "correctness": correctness,
            "score": score_result,
            "next_question": None,
            "coaching": None,
            "skipped": False,
        }

    quality = score_result.get("quality", "")
    q_key = _normalize_q(question_text) or f"msg:{(last_q_msg.id if last_q_msg else 0)}"
    from apps.interviews.services.realism.probe import (
        ProbeAction,
        hint_line,
        move_on_line,
        narrow_prompt,
        next_probe_action,
    )

    # P2.R4 — multi-step probe ladder (narrow → hint → move on) instead of a
    # single re-ask. Warm-up slots still always advance.
    probe_decision = None
    if (
        _should_reprompt_answer(score_result, correctness)
        and bool(question_text)
        and not warmup_slot
    ):
        conv = _conversation_meta(round_obj)
        probe_map = conv.get("probe_state") if isinstance(conv.get("probe_state"), dict) else {}
        probe_decision, probe_map = next_probe_action(
            question_key=q_key,
            quality=quality,
            correctness=correctness,
            probe_state=probe_map,
            max_attempts=3,
        )
        conv["probe_state"] = probe_map
        try:
            round_obj.save(update_fields=["metadata"])
        except Exception:  # noqa: BLE001
            pass

    if probe_decision and probe_decision.action in (
        ProbeAction.NARROW,
        ProbeAction.HINT,
    ):
        follow_ups = []
        expected_kw = []
        if question is not None:
            follow_ups = getattr(question, "follow_ups", None) or []
            expected_kw = getattr(question, "expected_keywords", None) or []
        if last_q_msg and isinstance(last_q_msg.metadata, dict):
            pc = last_q_msg.metadata.get("practical_config") or {}
            if isinstance(pc, dict) and pc.get("expected_signals"):
                expected_kw = list(expected_kw) + list(pc.get("expected_signals") or [])
            # Prefer concepts the candidate has NOT covered yet, so the hint points at a gap.
            gaps = [c for c in (score_result.get("concepts_missing") or []) if c]
            expected_kw = gaps + [k for k in (last_q_msg.metadata.get("expected_keywords") or []) if k not in gaps] + list(expected_kw)
        if probe_decision.action == ProbeAction.NARROW:
            reply = narrow_prompt(
                question_text, follow_ups if isinstance(follow_ups, list) else None, score_result
            )
        else:
            reply = hint_line(expected_kw if isinstance(expected_kw, list) else None, question_text)
        reply = _apply_reply_realism(
            round_obj,
            reply,
            score_result=score_result,
            answer_text=answer_text,
            quality="reprompt",
            allow_callback=False,
        )
        _bump_reprompt(round_obj, question_text)
        try:
            round_obj.save(update_fields=["metadata"])
        except Exception:  # noqa: BLE001
            pass
        interviewer_msg = InterviewMessage.objects.create(
            round=round_obj,
            role="interviewer",
            content=reply,
            message_type="follow_up",
            metadata={
                "prior_score": score_result["score"],
                "reprompt": True,
                "probe_action": probe_decision.action.value,
                "probe_attempt": probe_decision.attempt,
                "advanced": False,
            },
        )
        coaching = _maybe_coaching(round_obj, meta, score_result, answer_text)
        hints = _speech_hints_for_round(
            round_obj,
            question_meta={
                "category": last_q_category,
                "kind": last_q_kind,
                "difficulty": last_q_difficulty,
                "reprompt": True,
            },
            answer_text=answer_text,
            next_move="probe",
            scoring_elapsed_ms=_scoring_elapsed_ms,
        )
        return {
            "candidate_message": cand_msg,
            "interviewer_reply": interviewer_msg,
            "reply": reply,
            "advanced": False,
            "correctness": correctness,
            "score": score_result,
            "next_question": None,
            "coaching": coaching,
            "skipped": quality == "skipped",
            "probe_action": probe_decision.action.value,
            **hints,
        }

    # Graceful move-on after probe ladder — prefix soft redirect, then advance.
    move_on_prefix = ""
    if probe_decision and probe_decision.action == ProbeAction.MOVE_ON:
        move_on_prefix = move_on_line(round_obj.questions_asked) + " "

    # Legacy single-reprompt path kept for non-probe weak answers that somehow
    # skip the ladder (should be rare). Prefer probe_decision above.
    already_reprompted = _reprompt_count(round_obj, question_text) >= 1
    reprompt_now = (
        probe_decision is None
        and _should_reprompt_answer(score_result, correctness)
        and not already_reprompted
        and bool(question_text)
        and not warmup_slot
    )

    if reprompt_now:
        try:
            reply = generate_clarify_probe(
                candidate_answer=clean_answer,
                question_text=question_text,
                conversation_tail=_recent_tail(round_obj),
                correctness=correctness,
            )
        except Exception:  # noqa: BLE001
            reply = "Thanks — can you walk me through that concretely, step by step?"
        reply = _apply_reply_realism(
            round_obj,
            reply,
            score_result=score_result,
            answer_text=answer_text,
            quality="reprompt",
            allow_callback=False,
        )
        _bump_reprompt(round_obj, question_text)
        # Persist the reprompt counter (lives on round.metadata).
        try:
            round_obj.save(update_fields=["metadata"])
        except Exception:  # noqa: BLE001
            pass
        interviewer_msg = InterviewMessage.objects.create(
            round=round_obj,
            role="interviewer",
            content=reply,
            message_type="follow_up",
            metadata={"prior_score": score_result["score"], "reprompt": True, "advanced": False},
        )
        coaching = _maybe_coaching(round_obj, meta, score_result, answer_text)
        hints = _speech_hints_for_round(
            round_obj,
            question_meta={
                "category": last_q_category,
                "kind": last_q_kind,
                "difficulty": last_q_difficulty,
                "reprompt": True,
            },
            answer_text=answer_text,
            next_move="reprompt",
            scoring_elapsed_ms=_scoring_elapsed_ms,
        )
        return {
            "candidate_message": cand_msg,
            "interviewer_reply": interviewer_msg,
            "reply": reply,
            "advanced": False,
            "correctness": correctness,
            "score": score_result,
            "next_question": None,
            "coaching": coaching,
            "skipped": quality == "skipped",
            **hints,
        }

    # Adequate+ (or already re-prompted once) → react and ADVANCE.
    # The reply uses the free rule-based engine; guard it anyway so a single bad
    # answer or snapshot can never 500 the live interview.
    try:
        reply = generate_interviewer_reply(
            persona_name=round_obj.persona_name,
            round_type=round_obj.round_type,
            question_text=question_text,
            candidate_answer=clean_answer,
            score_hint={**score_result, "memory": memory, "barge_in": bool(meta.get("barge_in"))},
            profile_snapshot=_profile_for_round(round_obj),
            conversation_tail=_recent_tail(round_obj, limit=16),
            strong_streak=round_obj.strong_answers_streak,
            advancing=_should_ask_another(round_obj),
        )
    except Exception:  # noqa: BLE001
        reply = "Got it — thanks. Let's keep going."

    reply = _apply_reply_realism(
        round_obj,
        reply,
        score_result=score_result,
        answer_text=clean_answer,
        quality=quality,
        allow_callback=True,
        variety=False,  # the grounded reply already reacts to this answer; an extra opener doubles it
    )
    try:
        round_obj.save(update_fields=["metadata"])
    except Exception:  # noqa: BLE001
        pass

    if move_on_prefix:
        reply = f"{move_on_prefix}{reply}".strip()

    next_q = None
    if _should_ask_another(round_obj):
        try:
            next_q = ask_next_question(round_obj)
        except Exception:  # noqa: BLE001
            next_q = None

    if next_q:
        # The next question is spoken right after this reply: a second question inside the reply
        # ("...What's the rollback plan? Alright, let's move on. <next question>") asks two
        # unrelated things in one breath and is unreadable by TTS.
        reply = _drop_question_sentences(reply)
        try:
            bridge = generate_transition_bridge(
                round_type=round_obj.round_type,
                quality=quality,
                correctness=correctness,
                conversation_tail=_recent_tail(round_obj, limit=16),
            )
            # A one- or two-word acknowledgement ("Got it.") already hands over to the next question;
            # stacking "Nice. Next one for you." on top made three reactions in a row.
            if bridge and not (reply and len(reply.split()) <= 3):
                reply = f"{reply.rstrip()} {bridge}".strip()
        except Exception:  # noqa: BLE001
            pass

    interviewer_msg = InterviewMessage.objects.create(
        round=round_obj,
        role="interviewer",
        content=reply,
        message_type="follow_up",
        metadata={"prior_score": score_result["score"], "advanced": True},
    )

    coaching = _maybe_coaching(round_obj, meta, score_result, answer_text)
    hints = _speech_hints_for_round(
        round_obj,
        next_q,
        answer_text=answer_text,
        scoring_elapsed_ms=_scoring_elapsed_ms,
    )

    return {
        "candidate_message": cand_msg,
        "interviewer_reply": interviewer_msg,
        "reply": reply,
        "advanced": True,
        "correctness": correctness,
        "score": score_result,
        "next_question": next_q,
        "coaching": coaching,
        "skipped": quality == "skipped",
        **hints,
    }


def _maybe_coaching(round_obj, meta, score_result, answer_text):
    """Practice/coaching mode tip (parity: interviewai.io practice mode). When
    the client requests it (or the round/campaign is flagged practice), attach an
    instant, actionable coaching tip from the same free score breakdown.
    Best-effort — never breaks the answer cycle."""
    practice = bool(meta.get("practice")) or bool(
        (round_obj.metadata or {}).get("practice_mode") if isinstance(round_obj.metadata, dict) else False
    )
    if not practice:
        return None
    try:
        from apps.interviews.services.coaching import coaching_tip

        return coaching_tip(score_result, round_type=round_obj.round_type, answer_text=answer_text)
    except Exception:  # noqa: BLE001
        return None


def _target_question_count(round_obj: InterviewRound) -> int:
    base = max(5, round_obj.duration_minutes // 5)
    if round_obj.round_type == "hr":
        return min(8, base)
    if round_obj.round_type == "technical":
        return min(12, base + 2)
    return min(10, base)


def _should_ask_another(round_obj: InterviewRound) -> bool:
    """Skip-on-silence pacing (P2.2).

    The fixed-count cap (`_target_question_count`) is the *baseline* — enough
    questions to fill a round where the candidate answers fully. But when the
    candidate keeps skipping (silence → empty answers posted by the client),
    each question is consumed in seconds, so the baseline count would run out
    while plenty of clock remains and the round would end early.

    To "use the fixed round time", keep asking past the baseline *as long as
    there's still meaningful time left on the clock* — capped at a hard ceiling
    so a runaway can never ask forever. When the round has no ``ends_at`` (e.g.
    legacy rows), fall back to the static baseline.
    """
    baseline = _target_question_count(round_obj)
    asked = round_obj.questions_asked
    if asked < baseline:
        return True

    ends_at = round_obj.ends_at
    if not ends_at:
        return False

    seconds_left = (ends_at - timezone.now()).total_seconds()
    # Stop padding once under a minute remains — no time for another exchange.
    if seconds_left < 60:
        return False

    # Hard ceiling: never exceed ~2x the baseline regardless of skips.
    return asked < baseline * 2


# Tab-hidden time used to be refunded in full, without limit — stepping out to
# look something up was strictly rewarded and never recorded. Credit is now
# capped, but the pause itself is always allowed and always logged: a real
# network drop should not end someone's interview, it should just stop paying
# them for the time. Time beyond the cap is recorded as uncredited and surfaced
# on the report so a human can judge it, rather than silently expiring the round.
MAX_CREDITED_PAUSES = 2
MAX_CREDITED_PAUSE_SECONDS = 60


def pause_state(round_obj: InterviewRound) -> dict:
    """Proctoring counters for this round (pause count + uncredited time)."""
    meta = round_obj.metadata if isinstance(round_obj.metadata, dict) else {}
    state = meta.get("pauses") if isinstance(meta.get("pauses"), dict) else {}
    return {
        "count": int(state.get("count") or 0),
        "credited_count": int(state.get("credited_count") or 0),
        "total_seconds": float(state.get("total_seconds") or 0.0),
        "credited_seconds": float(state.get("credited_seconds") or 0.0),
        "uncredited_seconds": float(state.get("uncredited_seconds") or 0.0),
        "events": list(state.get("events") or []),
    }


def paste_state(round_obj: InterviewRound) -> dict:
    """Paste-into-answer counters (report-only; never blocks the candidate)."""
    meta = round_obj.metadata if isinstance(round_obj.metadata, dict) else {}
    state = meta.get("pastes") if isinstance(meta.get("pastes"), dict) else {}
    return {
        "count": int(state.get("count") or 0),
        "events": list(state.get("events") or []),
    }


def record_paste(round_obj: InterviewRound, *, source: str = "answer") -> dict:
    """Increment paste-into-answer detection for this round.

    Fired by the room on `paste` into the answer field / practical editor.
    Reported on the confidence_analysis.proctoring block; never ends the round.
    """
    if round_obj.status != "in_progress":
        return paste_state(round_obj)
    state = paste_state(round_obj)
    state["count"] += 1
    # Bounded event log — same rationale as pause events.
    label = (source or "answer").strip()[:40] or "answer"
    state["events"] = (state["events"] + [{
        "at": timezone.now().isoformat(),
        "source": label,
    }])[-20:]
    meta = round_obj.metadata if isinstance(round_obj.metadata, dict) else {}
    meta["pastes"] = state
    round_obj.metadata = meta
    round_obj.save(update_fields=["metadata"])
    return state


def pause_round(round_obj: InterviewRound) -> bool:
    """Freeze the countdown while the candidate is away (tab hidden / left room)."""
    if round_obj.status != "in_progress" or round_obj.paused_at:
        return False
    round_obj.paused_at = timezone.now()
    state = pause_state(round_obj)
    state["count"] += 1
    meta = round_obj.metadata if isinstance(round_obj.metadata, dict) else {}
    meta["pauses"] = state
    round_obj.metadata = meta
    # "metadata" MUST stay in update_fields — this save previously listed only
    # ["paused_at"], so a counter written here would be silently discarded while
    # the code above still looked correct.
    round_obj.save(update_fields=["paused_at", "metadata"])
    return True


def resume_round(round_obj: InterviewRound) -> bool:
    """Give back the paused time up to the credit cap, and log the pause."""
    if round_obj.status != "in_progress":
        return False
    if not round_obj.paused_at:
        return True

    away = max(0.0, (timezone.now() - round_obj.paused_at).total_seconds())
    state = pause_state(round_obj)

    # Only the first N pauses earn credit at all, and each is individually capped.
    within_allowance = state["credited_count"] < MAX_CREDITED_PAUSES
    credited = min(away, MAX_CREDITED_PAUSE_SECONDS) if within_allowance else 0.0
    if credited > 0:
        state["credited_count"] += 1

    state["total_seconds"] = round(state["total_seconds"] + away, 1)
    state["credited_seconds"] = round(state["credited_seconds"] + credited, 1)
    state["uncredited_seconds"] = round(state["uncredited_seconds"] + (away - credited), 1)
    # Bounded so a flapping connection can't grow metadata without limit; the
    # aggregate counters above stay exact however many events are trimmed.
    state["events"] = (state["events"] + [{
        "at": round_obj.paused_at.isoformat(),
        "seconds": round(away, 1),
        "credited_seconds": round(credited, 1),
    }])[-20:]

    if round_obj.ends_at and credited > 0:
        round_obj.ends_at = round_obj.ends_at + timedelta(seconds=credited)
    round_obj.paused_at = None
    meta = round_obj.metadata if isinstance(round_obj.metadata, dict) else {}
    meta["pauses"] = state
    round_obj.metadata = meta
    round_obj.save(update_fields=["ends_at", "paused_at", "metadata"])
    return True


def extend_round(round_obj: InterviewRound, minutes: int = 10) -> bool:
    if getattr(round_obj.campaign, "is_sample", False):
        return False
    if round_obj.extension_minutes + minutes > round_obj.max_extension_minutes:
        return False
    round_obj.extension_minutes += minutes
    if round_obj.ends_at:
        round_obj.ends_at = round_obj.ends_at + timedelta(minutes=minutes)
    round_obj.save(update_fields=["extension_minutes", "ends_at"])
    InterviewMessage.objects.create(
        round=round_obj,
        role="system",
        content=f"Interview extended by {minutes} minutes for Q&A.",
        message_type="system",
    )
    return True


def record_av_status(round_obj: InterviewRound, mic_on: bool, camera_on: bool) -> dict:
    # In the desktop app the camera is the candidate's choice; only the microphone is needed.
    camera_optional = bool(getattr(settings, "DESKTOP_MODE", False))
    compliant = mic_on and (camera_on or camera_optional)
    now = timezone.now()
    if compliant:
        round_obj.av_compliant = True
        round_obj.av_warning_started_at = None
        round_obj.save(update_fields=["av_compliant", "av_warning_started_at"])
        return {"action": "ok", "compliant": True}

    if not round_obj.av_warning_started_at:
        round_obj.av_warning_started_at = now
        round_obj.save(update_fields=["av_warning_started_at"])
        InterviewMessage.objects.create(
            round=round_obj,
            role="system",
            content=("Please turn your microphone on." if camera_optional else "Please enable microphone and camera.")
            + " Interview will auto-end in 5 minutes if not enabled.",
            message_type="av_warning",
        )
        return {"action": "warn", "compliant": False, "exit_in_seconds": 300}

    elapsed = (now - round_obj.av_warning_started_at).total_seconds()
    if elapsed >= 300:
        out = end_round(round_obj, reason="av_timeout")
        out["action"] = "end"
        return out

    return {"action": "warn", "compliant": False, "exit_in_seconds": max(0, 300 - int(elapsed))}


def end_round(round_obj: InterviewRound, reason: str = "completed") -> dict:
    """End the round: v1 aggregate scoring and report for every engine; v2 rounds then get their conversation notes added."""
    result = _end_round_v1(round_obj, reason)
    from apps.interviews.services.v2 import adapter as _v2

    if _v2.is_v2_round(round_obj):
        result = _v2.after_end(round_obj, result)
    from apps.interviews.services.dialogue import adapter as _dialogue

    if _dialogue.is_dialogue_round(round_obj) and "closing_remark" in result:
        result["closing_remark"] = _dialogue.farewell(round_obj)
        _dialogue.localise_report(round_obj, result["report"])
    return result


def _end_round_v1(round_obj: InterviewRound, reason: str = "completed") -> dict:
    from django.db import transaction as db_transaction
    with db_transaction.atomic():
        locked = InterviewRound.objects.select_for_update().get(pk=round_obj.pk)
        if locked.status != "in_progress":
            # Already ended by a concurrent request
            return {"already_ended": True, "status": locked.status}

        now = timezone.now()
        round_obj.status = "completed"
        round_obj.ended_at = now
        round_obj.save(update_fields=["status", "ended_at"])

        answer_rows = list(
            round_obj.messages.filter(role="candidate", score__isnull=False)
            .order_by("created_at")
            .values("content", "score", "metadata")
        )
        for row in answer_rows:
            meta = row.get("metadata") or {}
            for key in ("depth_score", "concrete_score", "star_score", "keyword_hit_rate", "relevance_score", "quality"):
                if key in meta and key not in row:
                    row[key] = meta[key]
        counted_rows = best_attempt_per_question([r for r in answer_rows if not is_warmup_row(r)])
        scores = [float(r.get("score") or 0) for r in counted_rows]
        snap = round_obj.campaign.profile_snapshot if round_obj.campaign_id else {}
        agg = aggregate_round_scores(
            scores,
            round_type=round_obj.round_type,
            answer_rows=answer_rows,
            resume_snapshot=snap if isinstance(snap, dict) else {},
        )
        answered = sum(
            1 for r in counted_rows
            if (r.get("metadata") or {}).get("quality") != "skipped" and float(r.get("score") or 0) > 0
        )
        is_sample = bool(getattr(round_obj.campaign, "is_sample", False))
        min_answers = 1 if is_sample else MIN_SCORED_ANSWERS_TO_PASS
        enough_answers = answered >= min_answers
        passed = agg["overall_score"] >= round_obj.pass_threshold and reason != "av_timeout" and enough_answers
        strengths, improvements = build_strengths_and_improvements(
            [{"score": s_} for s_ in scores],
            round_obj.round_type,
            answer_rows=answer_rows,
        )
        if not enough_answers:
            improvements = [
                f"Only {answered} answered question(s) were scored; at least {min_answers} are needed to pass a round."
            ] + improvements
        phrase_coach: dict = {}
        narrative = ""
        conv = (round_obj.metadata or {}).get("conversation") or {}
        try:
            from apps.interviews.services.coaching import build_phrase_coaching
            from apps.interviews.services.conversation_intelligence import build_round_narrative

            msg_rows = list(
                round_obj.messages.filter(role="candidate").values("role", "content", "score", "metadata")
            )
            phrase_coach = build_phrase_coaching(msg_rows, round_type=round_obj.round_type)
            strengths = (strengths + phrase_coach.get("strengths", []))[:6]
            improvements = (improvements + phrase_coach.get("improvements", []))[:6]
            narrative = build_round_narrative(
                conv.get("memory") or {},
                round_obj.round_type,
            )
        except Exception:  # noqa: BLE001
            phrase_coach = {}
            narrative = ""

        round_obj.overall_score = agg["overall_score"]
        round_obj.status = "passed" if passed else "failed"
        round_obj.save(update_fields=["overall_score", "status"])

        # Parity scorecard:
        try:
            from apps.interviews.services.scorecard import build_scorecard_fields

            scorecard = build_scorecard_fields(round_obj, agg, passed=passed, reason=reason)
        except Exception:  # noqa: BLE001
            scorecard = {}
        if phrase_coach.get("summary_line"):
            scorecard = {**scorecard, "phrase_coaching": phrase_coach}
        if narrative:
            scorecard = {**scorecard, "round_narrative": narrative}

        confidence = dict(scorecard.get("confidence_analysis") or {})
        if phrase_coach:
            confidence["phrase_coaching"] = phrase_coach
        if narrative:
            confidence["round_narrative"] = narrative

        # Proctoring signals: report tab-switches and paste-into-answer counts
        # rather than blocking. Only attached when something actually happened,
        # so a clean round has no always-zero field reviewers learn to ignore.
        pauses = pause_state(round_obj)
        pastes = paste_state(round_obj)
        if pauses["count"] or pastes["count"]:
            confidence["proctoring"] = {
                "tab_switches": pauses["count"],
                "away_seconds": pauses["total_seconds"],
                "credited_seconds": pauses["credited_seconds"],
                "uncredited_seconds": pauses["uncredited_seconds"],
                "paste_events": pastes["count"],
            }

        report = InterviewReport.objects.create(
            round=round_obj,
            passed=passed,
            **agg,
            strengths=strengths,
            improvements=improvements,
            summary=_build_summary(round_obj, passed, reason, extra=narrative),
            study_plan=_study_plan(round_obj, memory=conv.get("memory") if isinstance(conv.get("memory"), dict) else {}),
            # Chronological, every scored answer (warm-ups flagged) - the old query had no
            # ordering and silently dropped everything after the 20th row.
            question_breakdown=[
                {
                    "content": r["content"],
                    "score": r["score"],
                    "metadata": r.get("metadata") or {},
                    "counted": r in counted_rows,
                }
                for r in answer_rows[:60]
            ],
            recommendation=scorecard.get("recommendation", ""),
            competency_ratings=scorecard.get("competency_ratings", []),
            confidence_analysis=confidence,
        )

        campaign = round_obj.campaign
        mem_for_close = conv.get("memory") if isinstance(conv.get("memory"), dict) else {}
        try:
            from apps.interviews.services.interview_ai import generate_round_closing

            closing_remark = generate_round_closing(
                round_type=round_obj.round_type,
                passed=passed,
                memory=mem_for_close,
                persona_name=round_obj.persona_name,
            )
        except Exception:  # noqa: BLE001
            closing_remark = "Thanks for your time today — your report is ready."

        result = {"report": report, "passed": passed, "reason": reason, "closing_remark": closing_remark}

        if getattr(campaign, "is_sample", False):
            campaign.status = "completed"
            campaign.completed_at = now
            campaign.save(update_fields=["status", "completed_at", "updated_at"])
            report.summary = (
                report.summary + " This was your free sample — subscribe for full multi-round interviews, "
                "hands-on labs, and FIXIT-INT certificates."
            )
            report.save(update_fields=["summary"])
            result["is_sample"] = True
            result["upgrade_required"] = True
            return result

        if passed:
            nxt = unlock_next_round(campaign, round_obj)
            result["next_round"] = nxt
            if not nxt:
                _finalize_campaign(campaign)
        else:
            campaign.status = "failed"
            campaign.save(update_fields=["status", "updated_at"])

    try:
        from apps.notifications.tasks import send_notification_email
        from django.conf import settings as dj_settings
        from apps.interviews.services.notify import notify_round_results

        notify_round_results(round_obj, passed, agg["overall_score"])

        send_notification_email.delay(
            subject=f"Interview round {round_obj.round_number} results — FixitLab",
            to_email=campaign.user.email,
            template="emails/interview_round_results.html",
            context={
                "round_title": round_obj.title,
                "passed": passed,
                "score": f"{agg['overall_score']:.0f}",
                "summary": report.summary[:500],
                "dashboard_url": f"{getattr(dj_settings, 'FRONTEND_URL', '')}/interviews",
            },
        )
    except Exception:
        pass

    return result


def _build_summary(round_obj: InterviewRound, passed: bool, reason: str, extra: str = "") -> str:
    if reason == "av_timeout":
        base = "Session ended: microphone/camera were not enabled within the grace period."
    elif passed:
        base = (
            f"{round_obj.persona_name} recommends proceeding — solid performance for "
            f"{round_obj.round_type} at {round_obj.campaign.experience_level} level."
        )
    else:
        base = (
            f"Below passing threshold ({round_obj.pass_threshold}). Focus on depth, structure, "
            "and hands-on practice before retrying."
        )
    if extra:
        return f"{base} {extra}".strip()
    return base


def _study_plan(round_obj: InterviewRound, memory: dict | None = None) -> list:
    from apps.interviews.services.conversation_intelligence import weakest_topic
    from apps.interviews.services.resume_context import personalized_study_links

    snap = _profile_for_round(round_obj)
    mem = memory if isinstance(memory, dict) else {}
    agenda = (round_obj.metadata or {}).get("topic_agenda") or []
    weak = []
    if agenda:
        gap = weakest_topic(mem, agenda)
        if gap:
            weak.append(gap)
    hits = mem.get("topics_hit") or {}
    for t, count in sorted(hits.items(), key=lambda x: x[1]):
        if count <= 1 and t not in weak:
            weak.append(t)
    plan = personalized_study_links(snap, weak[:4])
    for item in plan:
        if item.get("title") == "Review round transcript" or not item.get("url"):
            item["url"] = f"/interviews/round/{round_obj.id}/report#transcript"
    return plan


def _finalize_campaign(campaign: InterviewCampaign) -> InterviewCampaign:
    rounds = campaign.rounds.all()
    scores = [r.overall_score for r in rounds if r.overall_score is not None]
    campaign.overall_score = sum(scores) / len(scores) if scores else 0
    campaign.status = "completed"
    campaign.completed_at = timezone.now()
    campaign.save(update_fields=["overall_score", "status", "completed_at", "updated_at"])
    issue_certificate(campaign)
    return campaign
