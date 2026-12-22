"""Grounded follow-up question generation from candidate content."""

from __future__ import annotations

import random

from apps.interviews.services.answer_text import clip_words
from apps.interviews.services.conversation.analysis import AnswerAnalysis
from apps.interviews.services.conversation.policy import NextMove, PolicyDecision

_TEMPLATES: dict[NextMove, list[str]] = {
    NextMove.DRILL_DOWN: [
        "You brought up {phrase} — how did you confirm it actually held up under load?",
        "Walk me through what you did with {phrase} — what was the first check?",
        "On {phrase} — what signal told you it was doing the right thing?",
    ],
    NextMove.CLARIFY: [
        "You said “{phrase}” — walk me through exactly how you checked that.",
        "So if I follow you, {phrase} is part of it. What step proved it?",
        "Help me picture it — when you say “{phrase}”, what did you actually run or observe?",
    ],
    NextMove.CHALLENGE: [
        "Earlier you said {claim_a}, but just now {claim_b} — help me square those?",
        "I'm trying to connect the dots — you mentioned {claim_a} before. How does {claim_b} fit?",
        "You told me {claim_a} earlier — what changed in your thinking since then?",
    ],
    NextMove.SCENARIO_ESCALATE: [
        "Good depth — what if {phrase} fails mid-incident? What's plan B?",
        "Let's crank it up: take {phrase} to 10x the load — what breaks first?",
        "Assume {phrase} is misconfigured in production — how do you detect and contain it fast?",
    ],
    NextMove.EASE_REDIRECT: [
        "No worries — take your time. Let's simplify: what's the first command you'd run?",
        "All good — happens on live calls. In plain terms, how would you approach {topic}?",
        "You're fine — let me rephrase. For {topic}, what's one concrete step you'd take?",
    ],
    NextMove.HINT_THEN_MOVE: [
        "That's okay — hint: start from what changed last and what the logs say. Even a partial approach helps.",
        "No problem — I'd start with the signals around {topic}. Want to take a quick stab?",
        "Honesty's fine — if you had to guess the first check for {topic}, what would it be?",
    ],
    NextMove.ANSWER_CANDIDATE: [
        "Good question — we use a structured technical loop with hands-on scenarios. Back to you: {bridge}",
        "Happy to clarify — I'm looking for how you'd troubleshoot in production. So, {bridge}",
    ],
    NextMove.THREAD_BACK: [
        "Earlier you mentioned {earlier} — how does that connect to what you're saying now?",
        "Pulling a thread from before — you said {earlier}. Walk me through that again with more detail.",
    ],
    NextMove.NEW_TOPIC: [],
}

# Used when the candidate's answer contained nothing specific enough to quote: better to
# ask a plain follow-up than to quote a truncated slice of their sentence back at them.
_NO_QUOTE_TEMPLATES: dict[NextMove, list[str]] = {
    NextMove.DRILL_DOWN: [
        "What was the first check you ran, and what did it tell you?",
        "How did you confirm that it actually held up under load?",
    ],
    NextMove.CLARIFY: [
        "Walk me through exactly how you checked that — what did you run or observe?",
        "Help me picture it: what was the very first thing you looked at?",
    ],
    NextMove.SCENARIO_ESCALATE: [
        "Good depth — now assume that approach fails mid-incident. What's plan B?",
        "Let's crank it up: the same problem at 10x the load — what breaks first?",
    ],
}

_ACK_STRONG = [
    "Nice — that's exactly the kind of specificity I was looking for.",
    "Good — you're clearly hands-on with this.",
    "Solid — I like the concrete detail there.",
]
_ACK_NEUTRAL = [
    "Got it — thanks for walking through that.",
    "Okay — I'm with you so far.",
    "Alright — let's keep going.",
]


def _pick_unused(pool: list[str], used: set[str], rng: random.Random) -> str:
    for _ in range(len(pool) * 2):
        choice = pool[rng.randrange(len(pool))]
        if choice.lower() not in used:
            return choice
    return pool[rng.randrange(len(pool))]


def _slot_values(analysis: AnswerAnalysis, decision: PolicyDecision, used_texts: set[str] | None = None) -> dict[str, str]:
    # The key phrase is a real technical phrase the candidate used (lexicon driven, so it is
    # identical with or without spaCy); spaCy entities are only a fallback.  A phrase that an
    # earlier question already drilled is skipped, so consecutive follow-ups do not keep
    # circling the same two words.
    blob = " ".join(used_texts or ())
    fresh = [p for p in (analysis.key_phrases or ([analysis.key_phrase] if analysis.key_phrase else []))
             if p and p.lower() not in blob.lower()]
    phrase = fresh[0] if fresh else (analysis.entities[0] if analysis.entities and analysis.entities[0].lower() not in blob.lower() else "")
    if not phrase and analysis.evidence:
        cand = analysis.evidence[0].split()[0]
        if cand.lower() not in blob.lower():
            phrase = cand
    prior = decision.prior_claim or phrase
    topic = decision.thread_key if decision.thread_key not in ("", "general") else "this area"
    return {
        "tool": phrase,
        "claim": phrase,
        "phrase": phrase,
        "claim_a": clip_words(prior, 70),
        "claim_b": phrase,
        "topic": topic,
        "earlier": clip_words(prior, 70),
        "bridge": "what's your go-to first step when something's on fire?",
    }


def generate_acknowledgement(analysis: AnswerAnalysis, rng: random.Random) -> str:
    if analysis.depth >= 0.5 and analysis.confidence >= 0.6:
        return _pick_unused(_ACK_STRONG, set(), rng)
    return _pick_unused(_ACK_NEUTRAL, set(), rng)


def generate_follow_up_question(
    *,
    analysis: AnswerAnalysis,
    decision: PolicyDecision,
    used_texts: set[str],
    rng: random.Random | None = None,
    bridge_question: str = "",
) -> tuple[str, str]:
    """Return (acknowledgement, question). Question is empty for NEW_TOPIC (caller picks bank)."""
    rng = rng or random.Random()
    ack = generate_acknowledgement(analysis, rng)

    if decision.move == NextMove.NEW_TOPIC:
        return ack, ""

    pool = _TEMPLATES.get(decision.move, _TEMPLATES[NextMove.DRILL_DOWN])
    if not pool:
        return ack, bridge_question

    slots = _slot_values(analysis, decision, used_texts)
    if not slots["phrase"] and decision.move in _NO_QUOTE_TEMPLATES:
        pool = _NO_QUOTE_TEMPLATES[decision.move]
    elif not slots["phrase"] and decision.move == NextMove.CHALLENGE and not decision.prior_claim:
        pool = _NO_QUOTE_TEMPLATES[NextMove.CLARIFY]
    # Render first, then pick: matching the raw "{phrase}" template against already-asked
    # questions never matched, so the same follow-up was asked again with a different prefix.
    # A template whose quoted slot is empty ("Earlier you mentioned  - ...") is never rendered.
    import re
    import string

    rendered: list[str] = []
    for template in pool:
        needed = {f for _lit, f, _spec, _conv in string.Formatter().parse(template) if f}
        if any(f in ("phrase", "claim", "claim_a", "claim_b", "earlier", "tool") and not slots.get(f) for f in needed):
            continue
        try:
            rendered.append(template.format(**slots))
        except KeyError:
            rendered.append(template)

    def _norm(t: str) -> str:
        return re.sub(r"\s+", " ", t.strip().lower())

    fresh = [q for q in rendered if _norm(q) not in used_texts]
    if not fresh:
        return ack, ""  # nothing new to ask about this: let the caller pick a bank question
    question = fresh[rng.randrange(len(fresh))]

    if decision.move == NextMove.ANSWER_CANDIDATE and bridge_question:
        question = question.replace("{bridge}", bridge_question[:120])

    return ack, question
