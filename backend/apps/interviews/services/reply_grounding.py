"""Interviewer reactions grounded in what was measured on the candidate's answer.

The legacy reply generator picked a random praise line ("Exactly.", "You nailed the key
idea there.") from the quality label and then glued a random topic follow-up on, so a
candidate could be told "That's the right call" for an answer that never mentioned the
topic, or "Your background sounds relevant" because the answer contained the word
"previous" (``kubectl logs --previous``).  Here every sentence is built from the scorer's
evidence: which concepts were covered, which were missed, the exact phrase the candidate
used, and whether the text was an echo, a keyword list, off-topic or aimed at the grader.
"""

from __future__ import annotations

import random

from apps.interviews.services.topic_lexicon import TOPIC_LABELS


def _list(names: list[str], limit: int = 2) -> str:
    names = [n for n in names if n][:limit]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if any(" and " in n for n in names):
        return f"{names[0]}; {'; '.join(names[1:])}"
    return f"{names[0]} and {names[1]}" if len(names) == 2 else ", ".join(names[:-1]) + f" and {names[-1]}"


def has_evidence(score_hint: dict) -> bool:
    return any(k in score_hint for k in ("flags", "concepts_covered", "concepts_missing", "key_phrase"))


def grounded_reply(
    *,
    score_hint: dict,
    quality: str,
    correctness: str,
    round_type: str,
    rng: random.Random,
) -> str:
    flags = list(score_hint.get("flags") or [])
    covered = list(score_hint.get("concepts_covered") or [])
    listed = list(score_hint.get("concepts_listed_only") or [])
    missing = list(score_hint.get("concepts_missing") or [])
    kp = (score_hint.get("key_phrase") or "").strip()
    stt = score_hint.get("stt_confidence")
    try:
        low_stt = stt is not None and float(stt) < 0.9
    except (TypeError, ValueError):
        low_stt = False
    # A lone plain word ("budgets") quoted back as "you brought up..." sounds like the interviewer
    # latched onto noise; and a low-confidence transcript may contain a mis-heard span.  Only quote
    # multi-word / command-shaped phrases, and never from a shaky transcript.
    if kp and (low_stt or (" " not in kp and not any(c in kp for c in "-/_.()0123456789"))):
        kp = ""
    topic = score_hint.get("question_topic")
    label = TOPIC_LABELS.get(topic or "", "")
    star = score_hint.get("star_coverage") or {}

    lead = ""
    if "prompt_injection" in flags:
        lead = "I can only assess the technical content of an answer, so I've set that part aside. "

    if "off_topic" in flags:
        about = f" about {label}" if label else ""
        return lead + rng.choice([
            f"That didn't address the question{about}, so I can't give it credit.",
            f"I didn't hear anything on the question{about} there — let's try a different angle.",
        ])
    if "idk" in flags:
        hint = f" For example, {_list(missing, 2)}." if missing else ""
        return lead + "That's okay, you don't have to know everything — a partial approach is still worth giving." + hint
    if "question_echo" in flags:
        return lead + "That repeated my question back to me; I need your own approach to be able to assess it."
    if "keyword_stuffing" in flags:
        return lead + (
            "That was a list of terms rather than an explanation, so I can't tell how you would apply them."
        )

    if covered or missing or listed:
        parts = []
        if correctness == "correct" or (covered and not missing):
            parts.append(rng.choice([
                f"That covers it — {_list(covered, 3)}." if covered else "That covers it.",
                f"Yes, you hit the key points: {_list(covered, 3)}." if covered else "Yes, that hits the key points.",
            ]))
            if missing:
                parts.append(f"The one thing I didn't hear was {_list(missing, 1)}.")
        elif covered:
            parts.append(f"You covered {_list(covered, 3)}, but I didn't hear {_list(missing or listed, 2)}.")
        elif kp:
            parts.append(f"You mentioned “{kp}”, but I didn't hear {_list(missing, 2)}.")
        else:
            parts.append(f"I didn't hear the main points yet, for example {_list(missing, 2)}.")
        if listed and covered:
            parts.append(f"{_list(listed, 1)} was only a passing mention.")
        return lead + " ".join(parts)

    if round_type in ("behavioral", "hr", "manager", "leadership") and star:
        gaps = [k for k, v in star.items() if not v]
        if not gaps:
            return lead + "That was a clear story: situation, task, action and a result."
        return lead + f"The story was missing its {', '.join(gaps[:2])}."

    if kp:
        if quality in ("strong", "adequate"):
            return lead + f"You brought up “{kp}”."
        return lead + f"You mentioned “{kp}”, but I need more detail."
    return lead.strip()
