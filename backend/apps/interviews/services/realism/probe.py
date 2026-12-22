"""P2.R4 — Wrong/weak-answer probing state machine (free, rule-based).

narrow → hint → graceful move-on. Never tells the candidate they failed.
Stored on round.metadata["conversation"]["probe_state"][question_key].
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any


class ProbeAction(str, Enum):
    ACK_ADVANCE = "ack_advance"
    NARROW = "narrow"
    HINT = "hint"
    MOVE_ON = "move_on"


@dataclass
class ProbeDecision:
    action: ProbeAction
    attempt: int
    resolved: bool
    reason: str = ""


def _quality_bucket(quality: str, correctness: str = "") -> str:
    q = (quality or "").lower()
    c = (correctness or "").lower()
    if q in ("strong", "good") or c in ("correct", "partial_credit"):
        if q == "partial" or c == "partial":
            return "partial"
        return "strong"
    if q == "partial":
        return "partial"
    if q in ("skipped", "empty"):
        return "skipped"
    if q in ("off_topic", "off-topic"):
        return "off_topic"
    if q in ("weak", "wrong", "poor") or c in ("incorrect", "wrong"):
        return "weak"
    return q or "weak"


def next_probe_action(
    *,
    question_key: str,
    quality: str,
    correctness: str = "",
    probe_state: dict[str, Any] | None = None,
    max_attempts: int = 3,
) -> tuple[ProbeDecision, dict[str, Any]]:
    """Advance probe ladder for this question; return decision + updated state map."""
    state = dict(probe_state or {})
    entry = dict(state.get(question_key) or {"attempt": 0, "hint_used": False, "resolved": False})
    bucket = _quality_bucket(quality, correctness)

    if bucket in ("strong", "skipped"):
        entry["resolved"] = bucket == "strong"
        entry["attempt"] = int(entry.get("attempt") or 0)
        state[question_key] = entry
        return ProbeDecision(ProbeAction.ACK_ADVANCE, entry["attempt"], entry["resolved"], bucket), state

    if bucket == "partial":
        # Soft single nudge, not the full ladder.
        attempt = int(entry.get("attempt") or 0) + 1
        entry["attempt"] = attempt
        if attempt == 1 and not entry.get("hint_used"):
            entry["hint_used"] = True
            state[question_key] = entry
            return ProbeDecision(ProbeAction.HINT, attempt, False, "partial_nudge"), state
        entry["resolved"] = False
        state[question_key] = entry
        return ProbeDecision(ProbeAction.ACK_ADVANCE, attempt, False, "partial_move"), state

    # weak / wrong / off_topic
    attempt = int(entry.get("attempt") or 0) + 1
    entry["attempt"] = attempt
    if attempt >= max_attempts:
        entry["resolved"] = False
        state[question_key] = entry
        return ProbeDecision(ProbeAction.MOVE_ON, attempt, False, "max_attempts"), state
    if attempt == 1:
        state[question_key] = entry
        return ProbeDecision(ProbeAction.NARROW, attempt, False, "first_weak"), state
    if attempt == 2 and not entry.get("hint_used"):
        entry["hint_used"] = True
        state[question_key] = entry
        return ProbeDecision(ProbeAction.HINT, attempt, False, "second_weak"), state
    state[question_key] = entry
    return ProbeDecision(ProbeAction.MOVE_ON, attempt, False, "ladder_exhausted"), state


def narrow_prompt(question_text: str, follow_ups: list | None = None, score_result: dict | None = None) -> str:
    """Re-ask in a narrower form, shaped by what was (not) said in the weak answer."""
    sr = score_result or {}
    flags = sr.get("flags") or []
    covered = [c for c in (sr.get("concepts_covered") or []) if c]
    missing = [c for c in (sr.get("concepts_missing") or []) if c]
    q = (question_text or "").strip()
    if "idk" in flags:
        return "That's fine, nobody knows everything. If you had to reason it out, what is the first thing you would look at?"
    if "off_topic" in flags and q:
        return f"Let's come back to the question: {q}"
    if covered and missing:
        return f"You have {covered[0]}. What about {missing[0]} — how does that fit in?"
    if follow_ups:
        for fu in follow_ups:
            if isinstance(fu, str) and fu.strip():
                return f"Let's simplify — {fu.strip()}"
            if isinstance(fu, dict) and (fu.get("text") or fu.get("content")):
                return f"Let's simplify — {(fu.get('text') or fu.get('content')).strip()}"
    if missing:
        return f"Let's simplify — what would you check first about {missing[0]}?"
    if q and is_story_question(q):
        return "Let's make it concrete: pick one specific time, and tell me what the situation was, what you did, and how it ended."
    if q:
        return (
            "Let's simplify — just tell me the first concrete step or command you'd run, "
            "not the whole solution."
        )
    return "Let's simplify — what's the first thing you'd check?"


_STORY_RE = re.compile(
    r"\b(tell me about (?:a|an|the|your)\b|describe (?:a|an|leading|the)\b|disagreement|how did (?:it|you) (?:resolve|handle)|walk me through your (?:most recent )?(?:role|background)|"
    r"your background|tell me about yourself|a time (?:you|when)|give me an example|have you ever)\b",
    re.I,
)


def is_story_question(question_text: str) -> bool:
    """Behavioural / experience questions: answered with an example, not a command."""
    return bool(_STORY_RE.search(question_text or ""))


def hint_line(expected_keywords: list | None = None, question_text: str = "") -> str:
    if question_text and is_story_question(question_text):
        return "A concrete example helps here: what was the situation, what did you do yourself, and what changed afterwards?"
    kws = [str(k).strip() for k in (expected_keywords or []) if str(k).strip()]
    if kws:
        soft = kws[0]
        if " " in soft:
            # A concept name ("liveness and readiness probes"), not a single tool word.
            return f"Think about {soft} — no need to recite the whole answer."
        return f"Think about what role {soft} plays here — no need to recite the answer."
    return "Think about the first signal you'd look at before changing anything."


_MOVE_ON_LINES = [
    "No worries — let's move to something else.",
    "That's okay — let's leave that one and try another.",
    "Let's park that one for now.",
    "All right, let's take a different one.",
]


def move_on_line(index: int = 0) -> str:
    """Soft redirect before moving on; ``index`` (e.g. the question number) rotates the wording."""
    return _MOVE_ON_LINES[index % len(_MOVE_ON_LINES)]
