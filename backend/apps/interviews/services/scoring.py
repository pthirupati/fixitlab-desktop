"""Score candidate answers and generate round reports."""

from __future__ import annotations

import re

# Correctness verdicts surfaced to the frontend (SHARED API CONTRACT). Distinct
# from "quality" (length/structure) — this is a *was-it-right* read derived from
# expected-keyword / detected-topic hit rate, all free/local.
CORRECTNESS_CORRECT = "correct"
CORRECTNESS_PARTIAL = "partial"
CORRECTNESS_OFF_BASE = "off_base"
CORRECTNESS_UNKNOWN = "unknown"

# Minimum relevance (0-100) an answer must clear before topic_detected is allowed
# to mean "correct" on the no-keywords path. A pure question-echo caps at exactly
# 35 by construction: conversation/analysis._relevance scores echo at weight 0.35
# and gives the remaining 0.65 to substance, so an answer that adds nothing of its
# own cannot exceed 0.35. Measured on the CrashLoopBackOff question, an 8-word echo
# lands on 35 while the tersest genuine answer ("kubectl logs --previous and
# kubectl describe pod ...") scores 46 — the floor sits in that gap.
CORRECTNESS_RELEVANCE_FLOOR = 40

_HEDGING = re.compile(
    r"\b(i think|maybe|probably|sort of|kind of|i guess|not sure|i'm not sure|"
    r"i believe|perhaps|might have|could be)\b",
    re.I,
)
_FILLERS = re.compile(
    r"\b(um+|uh+|er+|ah+|like|you know|basically|literally)\b",
    re.I,
)


def correctness_signal(
    *,
    answer_text: str,
    quality: str,
    keyword_hit_rate: float,
    has_keywords: bool,
    topic_detected: str | None,
    command_validated: bool = False,
    relevance_score: int | None = None,
) -> str:
    """Deterministic correctness verdict for the prior answer (WS2)."""
    if command_validated:
        return CORRECTNESS_CORRECT

    if quality in ("skipped", ""):
        return CORRECTNESS_UNKNOWN

    if has_keywords:
        if keyword_hit_rate >= 0.60:
            return CORRECTNESS_CORRECT
        if keyword_hit_rate >= 0.25:
            return CORRECTNESS_PARTIAL
        if quality == "strong" and topic_detected:
            return CORRECTNESS_PARTIAL
        return CORRECTNESS_OFF_BASE

    # No expected keywords (the generated-question path): quality is length and
    # structure driven, so "strong" alone says nothing about whether the answer was
    # RIGHT. Requiring an on-topic signal is what stops fluent, content-free prose
    # from grading correct. This is only meaningful because topic_detected is now
    # derived from the answer alone (see conversation/scorer.py) — when it was
    # detected from question+answer it was always truthy and this guard was a no-op.
    #
    # topic_detected on its own is still too weak, because _detect_topic() fires on
    # the question's OWN vocabulary handed back verbatim: "kubernetes pod stuck
    # crashloopbackoff debug how would you" detects "kubernetes" from nothing but
    # the echoed tokens and used to grade CORRECT. Relevance is what separates an
    # echo from an answer, so require it too — see CORRECTNESS_RELEVANCE_FLOOR.
    # relevance_score is None for callers that cannot supply it (the
    # interview_ai.compute_answer_scores fallback does not compute one), and those
    # keep the topic-only behaviour rather than being graded on a missing signal.
    on_topic = bool(topic_detected) and (
        relevance_score is None or relevance_score >= CORRECTNESS_RELEVANCE_FLOOR
    )
    if quality in ("strong", "adequate"):
        return CORRECTNESS_CORRECT if on_topic else CORRECTNESS_PARTIAL
    if quality == "brief":
        return CORRECTNESS_PARTIAL if topic_detected else CORRECTNESS_UNKNOWN
    return CORRECTNESS_PARTIAL if topic_detected else CORRECTNESS_OFF_BASE


def _presence_from_answers(rows: list[dict]) -> float:
    """Confidence/presence heuristic from filler density, hedging, skips, brevity."""
    if not rows:
        return 70.0
    scores: list[float] = []
    for row in rows:
        text = (row.get("content") or "").strip()
        meta = row.get("metadata") or {}
        quality = meta.get("quality") or row.get("quality") or ""
        if quality == "skipped" or meta.get("user_skip"):
            scores.append(0.0)  # a skipped / silent turn shows no presence at all
            continue
        if not text:
            scores.append(0.0)
            continue
        words = text.split()
        wc = max(len(words), 1)
        filler_hits = len(_FILLERS.findall(text.lower()))
        hedge_hits = len(_HEDGING.findall(text.lower()))
        filler_ratio = filler_hits / wc
        hedge_ratio = hedge_hits / wc
        base = 78.0
        base -= min(35, filler_ratio * 120)
        base -= min(25, hedge_ratio * 80)
        if quality == "strong":
            base += 8
        elif quality == "weak":
            base -= 12
        elif quality == "brief":
            base -= 6
        scores.append(max(20.0, min(100.0, base)))
    return round(sum(scores) / len(scores), 1)


def _resume_alignment_from_answers(rows: list[dict], resume_snapshot: dict | None) -> float:
    """Overlap between combined answers and resume/profile snapshot."""
    snap = resume_snapshot or {}
    combined = " ".join(
        (row.get("content") or "")
        for row in rows
        if (row.get("metadata") or {}).get("quality") != "skipped" and not (row.get("metadata") or {}).get("user_skip")
    ).strip()
    if not combined:
        return 0.0
    if len(combined) < 20:
        return 30.0
    try:
        from apps.interviews.services.resume_parser import score_resume

        parsed = snap.get("resume_parsed") or {}
        result = score_resume(
            parsed,
            resume_text=combined,
            target_technology=snap.get("primary_technology_name") or "",
            target_role=snap.get("target_role") or "",
            experience_level=snap.get("experience_level") or "mid",
            years_experience=int(snap.get("years_experience") or 0),
        )
        if result.get("overall_score") is None:
            return 65.0
        return float(result["overall_score"])
    except Exception:  # noqa: BLE001
        return 65.0


def _build_star_analysis(star_coverage: dict | None) -> dict:
    """STAR 0–4 badge payload for AIScorecard.jsx."""
    if not star_coverage:
        return {}
    score = sum(1 for v in star_coverage.values() if v)
    labels = {"situation": "Situation", "task": "Task", "action": "Action", "result": "Result"}
    missing = [labels[k] for k, v in star_coverage.items() if not v]
    note = ""
    if missing:
        note = f"Strengthen your answer by adding {' and '.join(missing[:2])}."
    return {
        "star_score": score,
        "missing_components": missing,
        "coaching_note": note,
    }


def score_answer(question, answer_text: str, metadata: dict | None = None) -> dict:
    """Richer scoring using interview_ai.compute_answer_scores — 100% free, no APIs."""
    from apps.interviews.services.interview_ai import _generate_feedback, _refine_quality, compute_answer_scores

    text = (answer_text or "").strip()
    meta = metadata or {}

    if not text:
        return {
            "score": 0,
            "quality": "skipped",
            "correctness": CORRECTNESS_UNKNOWN,
            "feedback": "No response recorded — we moved on to keep the interview on schedule.",
        }

    round_type = meta.get("round_type", "technical")
    keywords = list(question.expected_keywords) if question and question.expected_keywords else []
    if not keywords:
        keywords = list(meta.get("expected_keywords") or [])
    if not keywords and meta.get("topic") and meta.get("question_text") and (
        (meta.get("question_kind") or "") in ("", "generated", "followup", "drill", "narrow", "agenda")
    ):
        # Rounds started before generated questions carried their own concepts (and one-way
        # video prompts).  Cross-questions / incident turns / follow-ups quote the candidate and
        # ask for something else, so they are never graded against the topic's concept list.
        try:
            from apps.interviews.services.question_signals import question_signals

            keywords = question_signals(
                meta.get("question_text") or "", meta.get("topic"), meta.get("question_category") or "technical"
            )
        except Exception:  # noqa: BLE001
            keywords = []
    if question and question.technology_id:
        from apps.interviews.services.answer_corpus import corpus_keywords_for_technology

        corpus_kw = corpus_keywords_for_technology(question.technology_id)
        if corpus_kw:
            merged = list(dict.fromkeys([*(keywords or []), *corpus_kw]))
            keywords = merged

    question_text = meta.get("question_text") or (question.question_text if question else "")
    try:
        from apps.interviews.services.conversation.scorer import compute_semantic_scores

        breakdown = compute_semantic_scores(
            candidate_answer=text,
            question_text=question_text,
            round_type=round_type,
            expected_keywords=keywords or None,
            technology_id=question.technology_id if question else None,
            topic=meta.get("topic"),
            open_ended=(meta.get("question_kind") or "") in ("intro", "discussion"),
        )
    except Exception:  # noqa: BLE001
        breakdown = compute_answer_scores(
            candidate_answer=text,
            question_text=question_text,
            round_type=round_type,
            expected_keywords=keywords or None,
        )

    flags = list(breakdown.get("flags") or [])
    gated = any(f in flags for f in ("off_topic", "question_echo", "keyword_stuffing"))
    if breakdown["quality"] == "skipped":
        correctness = CORRECTNESS_UNKNOWN
    elif gated:
        correctness = CORRECTNESS_OFF_BASE
    else:
        correctness = correctness_signal(
            answer_text=text,
            quality=breakdown["quality"],
            keyword_hit_rate=breakdown["keyword_hit_rate"],
            has_keywords=bool(keywords),
            topic_detected=breakdown["topic_detected"],
            command_validated=bool(meta.get("command_validated")),
            relevance_score=breakdown.get("relevance_score"),
        )

    quality = _refine_quality(
        breakdown["quality"],
        correctness=correctness,
        keyword_hit_rate=breakdown["keyword_hit_rate"],
        topic=breakdown["topic_detected"],
        word_count=breakdown["word_count"],
        has_keywords=bool(keywords),
    )
    if gated and quality != "skipped":
        quality = "weak"  # never let the refinement above promote a gated answer

    score = breakdown["composite_score"]
    if meta.get("command_validated"):
        score = min(100, score + 15)

    if not gated and breakdown["quality"] != "skipped":
        correctness = correctness_signal(
            answer_text=text,
            quality=quality,
            keyword_hit_rate=breakdown["keyword_hit_rate"],
            has_keywords=bool(keywords),
            topic_detected=breakdown["topic_detected"],
            command_validated=bool(meta.get("command_validated")),
            relevance_score=breakdown.get("relevance_score"),
        )

    star_coverage = breakdown["star_coverage"]
    n_kw = len(keywords)
    return {
        "score": round(score, 1),
        "quality": quality,
        "correctness": correctness,
        "feedback": breakdown.get("feedback") or _generate_feedback(
            quality, star_coverage, breakdown["topic_detected"], round_type
        ),
        "keyword_hits": round(breakdown["keyword_hit_rate"] * n_kw) if n_kw else 0,
        "keyword_hit_rate": breakdown["keyword_hit_rate"],
        "word_count": breakdown["word_count"],
        "depth_score": breakdown["depth_score"],
        "concrete_score": breakdown["concrete_score"],
        "star_score": breakdown["star_score"],
        "star_coverage": star_coverage,
        "star_analysis": _build_star_analysis(star_coverage),
        "topic_detected": breakdown["topic_detected"],
        "relevance_score": breakdown.get("relevance_score"),
        "flags": flags,
        "concepts_covered": breakdown.get("concepts_covered") or [],
        "concepts_missing": breakdown.get("concepts_missing") or [],
        "concepts_listed_only": breakdown.get("concepts_listed_only") or [],
        "key_phrase": breakdown.get("key_phrase"),
        "feedback_open": breakdown.get("feedback_open") or breakdown.get("feedback") or "",
        "expected_keywords": list(keywords),
    }


# A round cannot be PASSED on fewer genuinely answered questions than this: one brilliant
# answer followed by ending the round must not outrank a candidate who completed it.
MIN_SCORED_ANSWERS_TO_PASS = 3
_WARMUP_KINDS = frozenset({"intro", "discussion"})
_BEHAVIORAL_ROUNDS = frozenset({"hr", "manager", "leadership", "behavioral"})


def is_warmup_row(row: dict) -> bool:
    """Warm-up / small-talk answers ("tell me about yourself") are not technical evidence."""
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return (meta.get("question_kind") or row.get("question_kind") or "") in _WARMUP_KINDS


def best_attempt_per_question(rows: list[dict]) -> list[dict]:
    """Keep the best-scoring attempt for each question (order preserved).

    Probing re-asks the same question; scoring every attempt averaged the candidate's
    failed first try into the round and counted a double-submit twice."""
    best: dict[str, dict] = {}
    order: list[str] = []
    for i, row in enumerate(rows):
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        key = meta.get("question_key") or row.get("question_key") or f"row:{i}"
        cur = best.get(key)
        if cur is None:
            best[key] = row
            order.append(key)
        elif float(row.get("score") or 0) > float(cur.get("score") or 0):
            best[key] = row
    return [best[k] for k in order]


def _row_val(row: dict, key: str) -> float:
    """Component value for a row; a skipped/empty row contributes 0 (it used to be DROPPED
    from the averages, which let nine skips plus one good answer score like ten good ones)."""
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    v = row.get(key)
    if v is None:
        v = meta.get(key)
    if v is None:
        if (meta.get("quality") or row.get("quality")) == "skipped" or meta.get("user_skip"):
            return 0.0
        return float(row.get("score") or 0)
    return float(v)


def aggregate_round_scores(
    message_scores: list[float] | None = None,
    *,
    round_type: str = "technical",
    answer_rows: list[dict] | None = None,
    resume_snapshot: dict | None = None,
) -> dict:
    """Aggregate per-answer signals into independent dimension scores.

    Every scored question counts once (best attempt), skipped questions count as 0, and
    each dimension blends the answer's overall score with its own component so that a
    dimension can never be high when the answers themselves were poor."""
    rows = best_attempt_per_question([r for r in (answer_rows or []) if not is_warmup_row(r)])
    if rows:
        scores = [float(r.get("score") or 0) for r in rows]
    else:
        scores = [float(x) for x in (message_scores or [])]

    if not scores and not rows:
        return {
            "technical_score": 0,
            "communication_score": 0,
            "problem_solving_score": 0,
            "practical_score": 0,
            "presence_score": 0,
            "resume_alignment_score": 0,
            "overall_score": 0,
        }

    behavioral = round_type in _BEHAVIORAL_ROUNDS

    def mean(vals: list[float]) -> float:
        return sum(vals) / len(vals) if vals else 0.0

    if rows:
        technical = mean([0.5 * float(r.get("score") or 0) + 0.5 * _row_val(r, "depth_score") for r in rows])
        if behavioral:
            communication = mean([0.4 * float(r.get("score") or 0) + 0.6 * _row_val(r, "star_score") for r in rows])
        else:
            communication = mean([0.5 * float(r.get("score") or 0) + 0.5 * _row_val(r, "relevance_score") for r in rows])
        problem = mean([0.5 * float(r.get("score") or 0) + 0.5 * _row_val(r, "concrete_score") for r in rows])
        practical_vals = []
        for r in rows:
            meta = r.get("metadata") if isinstance(r.get("metadata"), dict) else {}
            sc = float(r.get("score") or 0)
            if meta.get("command_validated") or r.get("command_validated"):
                practical_vals.append(min(100.0, max(sc, 80.0) + 10))
            else:
                practical_vals.append(0.5 * sc + 0.5 * _row_val(r, "concrete_score"))
        practical = mean(practical_vals)
    else:
        technical = communication = problem = practical = mean(scores)

    dims = {
        "technical_score": round(min(100, technical), 1),
        "communication_score": round(min(100, communication), 1),
        "problem_solving_score": round(min(100, problem), 1),
        "practical_score": round(min(100, practical), 1),
        "presence_score": _presence_from_answers(rows) if rows else (70.0 if scores else 0.0),
        "resume_alignment_score": _resume_alignment_from_answers(rows, resume_snapshot) if rows else 65.0,
    }
    try:
        from apps.interviews.services.interview_types import get_eval_weights

        weights = get_eval_weights(round_type)
        w_sum = sum(weights.values()) or 1.0
        overall = sum(dims.get(k, 0) * weights.get(k, 0) for k in weights) / w_sum
    except Exception:  # noqa: BLE001
        overall = sum(scores) / len(scores) if scores else 0
    return {
        **dims,
        "overall_score": round(min(100.0, max(0.0, overall)), 1),
    }


def build_strengths_and_improvements(
    scores: list[dict], round_type: str, answer_rows: list[dict] | None = None
) -> tuple[list, list]:
    """Strengths / improvements derived from the answers themselves.

    Nothing is praised unconditionally: a round of weak answers produces no strengths
    line, and every improvement names something measured (a missed concept, a skipped
    question, a flagged answer)."""
    rows = best_attempt_per_question([r for r in (answer_rows or []) if not is_warmup_row(r)])
    strengths: list[str] = []
    improvements: list[str] = []

    if not rows:
        # Legacy callers pass bare scores.
        strong = [x for x in scores if x.get("score", 0) >= 75]
        weak = [x for x in scores if x.get("score", 0) < 55]
        if strong:
            strengths.append(f"Strong answers on {len(strong)} question(s).")
        if weak:
            improvements.append(f"{len(weak)} answer(s) scored below 55 — deepen those.")
        if not scores:
            improvements.append("No scorable answers were recorded.")
        return strengths[:5], improvements[:5]

    from collections import Counter

    def meta_of(r):
        return r.get("metadata") if isinstance(r.get("metadata"), dict) else {}

    total = len(rows)
    strong = [r for r in rows if float(r.get("score") or 0) >= 70]
    weak = [r for r in rows if float(r.get("score") or 0) < 45]
    skipped = [r for r in rows if meta_of(r).get("quality") == "skipped" or meta_of(r).get("user_skip")]
    covered = Counter(c for r in rows for c in (meta_of(r).get("concepts_covered") or []))
    missing = Counter(c for r in rows for c in (meta_of(r).get("concepts_missing") or []))
    flags = Counter(f for r in rows for f in (meta_of(r).get("flags") or []))

    if strong:
        strengths.append(f"{len(strong)} of {total} scored question(s) reached the strong band.")
    top_covered = [c for c, _n in covered.most_common(3)]
    if top_covered:
        strengths.append(f"Covered well: {', '.join(top_covered)}.")

    if skipped:
        improvements.append(f"{len(skipped)} of {total} question(s) were skipped or left empty and scored 0.")
    if weak and len(weak) != len(skipped):
        improvements.append(f"{len(weak) - len([r for r in weak if r in skipped])} answer(s) scored below 45.")
    top_missing = [c for c, _n in missing.most_common(3)]
    if top_missing:
        improvements.append(f"Revisit: {', '.join(top_missing)} — these key points were missed.")
    if flags.get("off_topic"):
        improvements.append(f"{flags['off_topic']} answer(s) did not address the question that was asked.")
    if flags.get("keyword_stuffing"):
        improvements.append("Lists of terms without explanation earned little credit; explain how each one applies.")
    if flags.get("question_echo"):
        improvements.append("Repeating the question back adds nothing; start with what you would do.")
    if flags.get("prompt_injection"):
        improvements.append("Instructions aimed at the grader are ignored and earn no credit.")
    if not strengths and not improvements:
        improvements.append("Add concrete steps, numbers and a verification step to each answer.")
    return strengths[:5], improvements[:5]
