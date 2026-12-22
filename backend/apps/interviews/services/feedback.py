"""Per-answer written feedback built from evidence, not from the quality label.

The old feedback was one canned sentence per quality band ("Strong, detailed
response with technical depth and concrete evidence.") - identical for every
strong answer, praising answers that never mentioned the topic.  Here every
sentence is derived from something measured on THIS answer: the concepts it
covered / only listed / missed, the specific phrase the candidate used, whether it
was an echo, a keyword list, or contained text aimed at the grader.  Praise is
only emitted when the evidence supports it.
"""

from __future__ import annotations


def _join(names: list[str], limit: int = 3) -> str:
    names = [n for n in names if n][:limit]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    # Concept names themselves contain "and" ("exit code and OOMKilled"), so a plain
    # "a, b and c" list would be ambiguous.
    if any(" and " in n for n in names):
        return "; ".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def build_feedback(
    *,
    quality: str,
    flags: list[str],
    covered: list[str],
    listed_only: list[str],
    missing: list[str],
    key_phrase: str | None,
    topic_label: str | None,
    round_type: str,
    star: dict | None,
    word_count: int,
    has_numbers: bool,
    signals_present: bool,
    score: float,
    reveal_missing: bool = True,
) -> str:
    """``reveal_missing=False`` is the in-round wording: it says what was covered but does
    not list the concepts that were missed, so a candidate cannot read the answer key off
    the feedback, re-answer the same question and take the better attempt."""
    if not reveal_missing:
        missing = []
    if quality == "skipped":
        return "No answer provided."

    parts: list[str] = []
    if "prompt_injection" in flags:
        parts.append("Text addressed to the grader was ignored; only the technical content was assessed.")

    if "off_topic" in flags:
        about = f" about {topic_label}" if topic_label else ""
        parts.append(f"This answer did not address the question{about}.")
        if missing:
            parts.append(f"A relevant answer would touch on {_join(missing, 2)}.")
        else:
            parts.append("Restate the problem in your own words, then say what you would check first.")
        return " ".join(parts)

    if "idk" in flags:
        parts.append("You said you were not sure, which is honest, but no attempt means no credit.")
        parts.append(
            f"Even a partial approach helps: for this question, start with {_join(missing, 2)}."
            if missing else "Even a partial approach helps: name the first thing you would check."
        )
        return " ".join(parts)

    if "question_echo" in flags:
        parts.append("This repeated the question back without adding anything new.")
        if missing:
            parts.append(f"Say what you would actually do, for example around {_join(missing, 2)}.")
        return " ".join(parts)

    if "keyword_stuffing" in flags:
        parts.append("This was a list of terms, not an explanation: no sentence says what you would do or why.")
        parts.append("Pick two of those terms and explain how each helps solve the problem.")
        return " ".join(parts)

    if quality == "brief" and not covered:
        parts.append("The answer was too short to assess.")
        if missing:
            parts.append(f"Cover at least {_join(missing, 2)}.")
        else:
            parts.append("Add a concrete step, command or number.")
        return " ".join(parts)

    if signals_present:
        if covered:
            quoted = f" (for example “{key_phrase}”)" if key_phrase else ""
            parts.append(f"You covered {_join(covered)}{quoted}.")
        if listed_only:
            parts.append(f"{_join(listed_only, 2)} was only listed; explain how it applies.")
        if missing:
            parts.append(f"Missing: {_join(missing, 3)}.")
        if not covered and not listed_only:
            parts.append("None of the key points for this question came up; start with the first check you would run.")
        elif not missing and quality in ("strong", "adequate") and score >= 60:
            parts.append("All the key points were present.")
    else:
        if key_phrase:
            parts.append(f"You mentioned “{key_phrase}”.")
        if round_type in ("behavioral", "hr", "manager", "leadership") and star:
            missing_star = [k for k, v in star.items() if not v]
            if missing_star:
                parts.append(f"Missing STAR components: {', '.join(missing_star)}.")
            else:
                parts.append("The answer covered situation, task, action and result.")
        elif not has_numbers:
            parts.append("No numbers, commands or measurable outcome were given; add one.")
        if word_count < 25 and not parts:
            parts.append("Add detail: the steps, the evidence and how you verified it.")

    if not parts:
        parts.append("Add the specific steps, evidence and a verification step.")
    return " ".join(parts)
