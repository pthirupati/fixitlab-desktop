"""Anti-gaming semantic scorer - substance-weighted relevance, capped length reward.

Pipeline (all offline, deterministic):

1. ``sanitize_answer``       strip text addressed to the grader (prompt injection);
2. relevance / depth / concrete evidence / STAR on the CLEAN text;
3. ``concept_coverage``      when the question carries expected concepts, how many the
                             candidate actually *explained* (a list of terms earns 0.3);
4. gates                     off-topic, question echo and keyword dump are capped far
                             below any on-topic attempt, so the ladder
                             strong > mediocre > weak > off-topic >= empty holds;
5. label consistency         the quality label can never be higher than the number.
"""

from __future__ import annotations

from apps.interviews.services import answer_match as am
from apps.interviews.services.answer_text import (
    content_tokens,
    topical_tokens,
    is_question_echo,
    sanitize_answer,
    structure_stats,
    tokens_overlap,
)
from apps.interviews.services.feedback import build_feedback
from apps.interviews.services.interview_ai import (
    _assess_quality,
    _detect_topic,
    _refine_quality,
    _score_star_coverage,
)
from apps.interviews.services.topic_lexicon import (
    TOPIC_LABELS,
    behavioral_theme,
    concept_coverage,
    distinct_alias_hits,
    key_phrase,
    theme_covered,
)

ATTEMPT_FLOOR = 3.0  # a non-empty answer that engages the question earns at least this
OFF_TOPIC_CAP = 3.0
OFF_TOPIC_FACTOR = 0.3
ECHO_CAP = 4.0
DUMP_CAP = 8.0
COV_BLEND = 0.85  # weight of expected-content coverage in the composite when the question carries concepts
DEPTH_FROM_EVIDENCE = 0.9
CONCRETE_FROM_EVIDENCE = 0.8


def _empty_result(flags: list[str], quality: str, question_topic: str | None, round_type: str) -> dict:
    star = {"situation": False, "task": False, "action": False, "result": False}
    return {
        "quality": quality,
        "composite_score": 0,
        "depth_score": 0,
        "concrete_score": 0,
        "star_score": 0,
        "star_coverage": star,
        "word_count": 0,
        "topic_detected": None,
        "keyword_hit_rate": 0.0,
        "relevance_score": 0,
        "flags": flags,
        "concepts_covered": [],
        "concepts_missing": [],
        "concepts_listed_only": [],
        "key_phrase": None,
        "feedback": build_feedback(
            quality=quality, flags=flags + (["off_topic"] if "prompt_injection" in flags else []),
            covered=[], listed_only=[], missing=[], key_phrase=None,
            topic_label=TOPIC_LABELS.get(question_topic or ""), round_type=round_type, star=star,
            word_count=0, has_numbers=False, signals_present=False, score=0,
        ),
    }


def compute_semantic_scores(
    *,
    candidate_answer: str,
    question_text: str,
    round_type: str,
    expected_keywords: list[str] | None = None,
    reference_text: str = "",
    technology_id: int | None = None,
    topic: str | None = None,
    open_ended: bool = False,
) -> dict:
    """Score from content relevance, not length + buzzwords alone.

    ``open_ended`` marks small-talk / warm-up prompts ("tell me about yourself"): any
    on-topic-looking reply is fine, so the off-topic and echo gates do not apply (an
    introduction shares no vocabulary with its question and is not an evasion)."""
    from apps.interviews.services.conversation.analysis import (
        _domain_terms,
        analyze_answer,
        score_concrete_evidence,
        score_technical_depth,
    )

    raw = candidate_answer or ""
    answer, flags = sanitize_answer(raw)
    question_topic = topic or _detect_topic(question_text)
    if not answer.strip():
        # Nothing left once the injected span is removed.
        return _empty_result(flags, "weak" if flags else "skipped", question_topic, round_type)

    ref = (reference_text or "").strip()
    if not ref and technology_id:
        from apps.interviews.services.answer_corpus import best_reference_answer

        ref = best_reference_answer(question_text, technology_id=technology_id)

    analysis = analyze_answer(answer_text=answer, question_text=question_text, reference_text=ref)
    quality = _assess_quality(answer, question_text)
    star = _score_star_coverage(answer)
    # Topic from the ANSWER only (see git history: concatenating the question made every
    # answer "on topic").  The question's topic is kept separately for feedback wording.
    answer_topic = _detect_topic(answer)
    word_count = analysis.word_count

    depth_score = score_technical_depth(answer)
    concrete_score = score_concrete_evidence(answer)
    star_score = round(sum(star.values()) / 4 * 100)
    length_score = min(55, word_count * 1.2) if word_count < 70 else min(55, word_count * 0.35)
    relevance_score = round(analysis.relevance * 100)

    # ---- concept coverage (question-specific) --------------------------------
    signals = [str(k) for k in (expected_keywords or []) if k not in (None, "")]
    # A restated question is not content: matching, evidence and the keyword-bag test see only what is new.
    core = am.strip_question_echo(answer, question_text) if not open_ended else answer
    cov = am.coverage(core, signals) if signals else None
    expected_hit_rate = cov["soft_rate"] if cov else 0.0
    ev_info = am.evidence_rate(core, question_text)
    ev = ev_info["rate"]
    technical_round = round_type not in ("behavioral", "hr")
    if cov and technical_round:
        expected_hit_rate = am.blend_hit_rate(expected_hit_rate, ev, signals, cov.get("strengths"))
    if technical_round and not open_ended:
        # The lexicon-based depth / concrete sub-scores cannot see ideas the lexicon lacks; they feed the
        # round dimensions, so a correct terse or differently-worded answer must not be dragged down by them.
        credited = min(ev, expected_hit_rate) if cov else ev
        depth_score = max(depth_score, round(DEPTH_FROM_EVIDENCE * credited * 100))
        spec_mass = ev_info["n_spec"] + 0.5 * ev_info["n_rare"]
        concrete_score = max(concrete_score, round(CONCRETE_FROM_EVIDENCE * 100 * min(credited / max(ev, 0.01), 1.0) * min(1.0, spec_mass / 6.0)))

    if round_type in ("behavioral", "hr"):
        composite = (
            depth_score * 0.15 + concrete_score * 0.10 + star_score * 0.40
            + length_score * 0.10 + relevance_score * 0.25
        )
    elif round_type in ("system_design", "live_coding"):
        composite = (
            depth_score * 0.30 + concrete_score * 0.30 + star_score * 0.05
            + length_score * 0.10 + relevance_score * 0.25
        )
    else:
        composite = (
            depth_score * 0.25 + concrete_score * 0.25 + star_score * 0.10
            + length_score * 0.10 + relevance_score * 0.30
        )
    if cov:
        composite = composite * (1 - COV_BLEND) + expected_hit_rate * 100 * COV_BLEND

    # ---- gates ---------------------------------------------------------------
    a_tokens = topical_tokens(answer)
    q_tokens = topical_tokens(question_text)
    q_overlap = tokens_overlap(a_tokens, q_tokens) if q_tokens else 1
    domain_hits = len(set(a_tokens) & _domain_terms()) + distinct_alias_hits(answer)
    stats = structure_stats(core)

    gated = False
    # An answer that shares no content word with the question is off-topic.  Technical vocabulary
    # in the answer only excuses that when the QUESTION is itself technical (a terse on-topic
    # answer may paraphrase); it must not rescue an infrastructure story told in reply to a
    # behavioural question ("tell me about a disagreement ...").
    q_is_technical = bool(question_topic) or bool(signals)
    # Non-technical questions: lexical overlap alone is not evidence of an evasion, so the gate
    # only applies when the question has a recognisable behavioural theme the answer never touches.
    theme = None if q_is_technical else behavioral_theme(question_text)
    theme_ok = theme_covered(theme, answer)
    # An honest "I don't know" is not an evasion: it is handled (and flagged) as such below.
    if not open_ended and not analysis.is_idk and q_tokens and q_overlap == 0 and (
        (q_is_technical and domain_hits == 0) or (not q_is_technical and theme is not None and not theme_ok)
    ):
        flags.append("off_topic")
        composite = min(composite, OFF_TOPIC_CAP) * OFF_TOPIC_FACTOR
        gated = True
    elif not open_ended and is_question_echo(answer, question_text):
        flags.append("question_echo")
        composite = min(composite, ECHO_CAP)
        gated = True
    elif am.is_keyword_bag(core, stats["keyword_dump"], stats):
        flags.append("keyword_stuffing")
        composite = min(composite, DUMP_CAP)
        gated = True

    if not gated:
        # Penalise on RELEVANCE, not on length (a long genuine paraphrase must not
        # eat the penalty, a short keyword dump must not escape it).
        if relevance_score < 20:
            composite *= 0.55
        elif relevance_score < 35:
            composite *= 0.75
        if analysis.vagueness > 0.5:
            composite *= 0.85
        if quality != "skipped" and word_count >= 4:
            composite = max(composite, ATTEMPT_FLOOR if not analysis.is_idk else min(2.0, composite or 2.0))

    if quality == "skipped":
        composite = 0.0
    if analysis.is_idk and not gated:
        flags.append("idk")

    composite = round(min(100, max(0, composite)), 1)

    # ---- label consistent with the number ------------------------------------
    has_keywords = bool(signals)
    quality = _refine_quality(
        quality,
        keyword_hit_rate=expected_hit_rate,
        topic=answer_topic,
        word_count=word_count,
        has_keywords=has_keywords,
    )
    if gated and quality != "skipped":
        quality = "weak"
    if composite < 12 and quality in ("strong", "adequate"):
        quality = "weak"
    elif composite < 60 and quality == "strong":
        quality = "adequate"

    if gated:
        # A gamed / off-topic answer's sub-scores can never exceed its final score; the report
        # averages the sub-scores, and a stuffed answer's raw depth (100) used to lift a round
        # of keyword dumps to 44/100 although every single answer scored 8.
        cap = int(round(composite))
        depth_score = min(depth_score, cap)
        concrete_score = min(concrete_score, cap)
        star_score = min(star_score, cap)
        relevance_score = min(relevance_score, cap)

    kp = key_phrase(answer)
    return {
        "quality": quality,
        "composite_score": composite,
        "depth_score": depth_score,
        "concrete_score": concrete_score,
        "star_score": star_score,
        "star_coverage": star,
        "word_count": word_count,
        "topic_detected": answer_topic if not gated else None,
        "keyword_hit_rate": round(expected_hit_rate, 2),
        "relevance_score": relevance_score,
        "flags": flags,
        "concepts_covered": cov["covered"] if cov else [],
        "concepts_missing": cov["missing"] if cov else [],
        "concepts_listed_only": cov["listed_only"] if cov else [],
        "key_phrase": kp,
        "feedback_open": build_feedback(
            quality=quality,
            flags=flags,
            covered=cov["covered"] if cov else [],
            listed_only=cov["listed_only"] if cov else [],
            missing=cov["missing"] if cov else [],
            key_phrase=kp,
            topic_label=TOPIC_LABELS.get(question_topic or ""),
            round_type=round_type,
            star=star,
            word_count=word_count,
            has_numbers=bool(analysis.numbers),
            signals_present=has_keywords,
            score=composite,
            reveal_missing=False,
        ),
        "feedback": build_feedback(
            quality=quality,
            flags=flags,
            covered=cov["covered"] if cov else [],
            listed_only=cov["listed_only"] if cov else [],
            missing=cov["missing"] if cov else [],
            key_phrase=kp,
            topic_label=TOPIC_LABELS.get(question_topic or ""),
            round_type=round_type,
            star=star,
            word_count=word_count,
            has_numbers=bool(analysis.numbers),
            signals_present=has_keywords,
            score=composite,
        ),
    }
