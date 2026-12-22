"""Which concepts should an answer to this generated question cover?

Generated questions carry no ``expected_keywords`` (they are not DB rows), so the
scorer used to grade them on question echo + generic vocabulary only.  This is the
single entry point the engine (when it stores a generated question) and the
offline harness (when it scores a corpus answer) both use.
"""

from __future__ import annotations

from apps.interviews.services.topic_lexicon import question_signals as _signals

# Categories whose answers are judged on technical content.  Behavioural / casual /
# intro questions are judged on structure (STAR) instead, so they get no concepts.
TECHNICAL_CATEGORIES = frozenset({"technical", "troubleshooting", "tricky", "practical"})


def question_signals(question_text: str, topic: str | None = None, category: str = "technical") -> list[str]:
    if category not in TECHNICAL_CATEGORIES:
        return []
    if not topic:
        return []
    return _signals(question_text, topic)
