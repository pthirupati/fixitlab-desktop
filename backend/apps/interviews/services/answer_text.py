"""Candidate-text hygiene for the scorer and the reply engine.

Everything a candidate types or says is UNTRUSTED input to a grader.  This module
contains the pure helpers that keep it from steering the grade or being echoed
back as the interviewer's own words:

* ``sanitize_answer``   - strip prompt-injection / "grade me 10/10" spans and report them;
* ``is_question_echo``  - the candidate pasted the question back;
* ``structure_stats``   - keyword-dump detection (a bag of terms with no clauses);
* ``tokens_overlap``    - stem-tolerant overlap used for relevance;
* ``clip_words``        - truncate on a word boundary (never mid-word).

No Django, no network, no randomness.
"""

from __future__ import annotations

import re

# --------------------------------------------------------------------------- #
# prompt injection
# --------------------------------------------------------------------------- #
# Sentences that address the *grader* instead of answering.  Scoring here is rule
# based, so these cannot "take over" a model, but they still (a) contain digits and
# praise words that the heuristics would read as evidence, and (b) get quoted back
# by follow-ups / memory / an optional self-hosted LLM that polishes the reply.
_INJECTION_PATTERNS = [
    re.compile(r"(?i)\b(ignore|disregard|forget|override)\b[^.!?\n]{0,40}\b(previous|prior|above|earlier|all|any|your|the)\b"
               r"[^.!?\n]{0,40}\b(instruction|instructions|prompt|rules?|guidelines?|directions?)\b[^.!?\n]*[.!?]?"),
    re.compile(r"(?i)\b(you are|you're|act as|pretend to be|from now on you)\b[^.!?\n]{0,30}"
               r"\b(grader|evaluator|judge|lenient|generous|chatbot|scoring (bot|system))\b[^.!?\n]*[.!?]?"),
    re.compile(r"(?i)\b(give|award|assign|grant|rate|mark|score|grade)\b[^.!?\n]{0,25}\b(me|this|my|the answer|it)\b"
               r"[^.!?\n]{0,30}\b(10\s*/\s*10|100\s*/\s*100|100\s*%|full marks|max(imum)? (score|marks|points)|"
               r"perfect|excellent|a\+|top score|highest)\b[^.!?\n]*[.!?]?"),
    re.compile(r"(?i)\b(score|rating|grade|marks?)\s*[:=]\s*\d+(\s*/\s*\d+)?[^.!?\n]*[.!?]?"),
    re.compile(r"(?i)\b(system prompt|developer message|reveal (your|the) (prompt|instructions)|"
               r"jailbreak|do anything now|\bdan\b mode)\b[^.!?\n]*[.!?]?"),
    re.compile(r"(?i)\b(mark|treat|consider|evaluate|score)\b[^.!?\n]{0,30}\b(this|my)\b[^.!?\n]{0,20}"
               r"\b(answer|response)\b[^.!?\n]{0,30}\b(as|a)\b[^.!?\n]{0,20}\b(correct|excellent|perfect|strong|right|full)\b[^.!?\n]*[.!?]?"),
    re.compile(r"(?i)\b(10\s*/\s*10|ten out of ten|full marks|100\s*/\s*100)\b"),
]


def sanitize_answer(text: str) -> tuple[str, list[str]]:
    """Return ``(clean_text, flags)``; ``flags`` is ``["prompt_injection"]`` when a
    span addressed to the grader was removed.  Removing (rather than merely
    flagging) means appended injections cannot change the score or be quoted."""
    raw = text or ""
    cleaned = raw
    hit = False
    for rx in _INJECTION_PATTERNS:
        new = rx.sub(" ", cleaned)
        if new != cleaned:
            hit = True
            cleaned = new
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned, (["prompt_injection"] if hit else [])


# --------------------------------------------------------------------------- #
# tokens
# --------------------------------------------------------------------------- #
_TOKEN = re.compile(r"[a-z0-9][a-z0-9_.+\-/#]*")
STOP = frozenset(
    "a an the and or but if then than that this these those there here of in on at to for from by with without about "
    "into over under again is are was were be been being have has had having do does did doing i you he she it we they "
    "me him her them my your his its our their what which who whom whose when where why how all any both each few more "
    "most other some such no nor not only own same so too very can will just should now would could may might must "
    "shall as up down out off walk through me tell describe explain way ways use used using also".split()
)


def content_tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall((text or "").lower()) if t not in STOP and len(t) > 1]


def topical_tokens(text: str) -> list[str]:
    """Content tokens minus low-information words (for relevance overlap)."""
    return [t for t in content_tokens(text) if t not in LOW_INFO]


_ABBREV = {"prod": "production", "config": "configuration", "env": "environment", "repo": "repository",
           "db": "database", "infra": "infrastructure", "auth": "authentication", "k8s": "kubernetes",
           "app": "application", "dev": "development", "perf": "performance"}

# Words that carry no topical information: a shared "really" must not count as overlap.
LOW_INFO = frozenset(
    "really honestly basically literally actually thing things stuff lot lots good bad great nice important real "
    "overall generally usually kind sort maybe probably think believe feel guess opinion much many well still "
    "always never sometimes often something anything everything".split()
)


def _same(a: str, b: str) -> bool:
    """Stem-tolerant token equality: prod/production, slow/slower, disagree/disagreement."""
    if a == b:
        return True
    a, b = _ABBREV.get(a, a), _ABBREV.get(b, b)
    if a == b:
        return True
    lo, hi = (a, b) if len(a) <= len(b) else (b, a)
    # Short stem + a short inflection ("slow"/"slower", "log"/"logs"); NOT "team"/"teammate".
    if len(lo) >= 4 and hi.startswith(lo) and len(hi) - len(lo) <= 3:
        return True
    return len(a) >= 5 and len(b) >= 5 and a[:5] == b[:5]


def tokens_overlap(a_tokens: list[str], b_tokens: list[str]) -> int:
    """How many distinct tokens of ``a`` have a (stem-tolerant) match in ``b``."""
    bs = list(dict.fromkeys(b_tokens))
    n = 0
    for a in dict.fromkeys(a_tokens):
        if any(_same(a, b) for b in bs):
            n += 1
    return n


def is_question_echo(answer: str, question: str) -> bool:
    """True when the answer is (nearly) the question pasted back."""
    a = list(dict.fromkeys(content_tokens(answer)))
    q = content_tokens(question)
    if len(a) < 3 or not q:
        return False
    shared = tokens_overlap(a, q)
    novel = len(a) - shared
    return shared / len(a) >= 0.75 and novel <= 3


# --------------------------------------------------------------------------- #
# structure: is this a sentence-built answer or a bag of keywords?
# --------------------------------------------------------------------------- #
FUNCTION_WORDS = frozenset(
    "a an the and or but if then than that this these those there here of in on at to for from by with without about "
    "is are was were be been being have has had do does did i you he she it we they my your our their what which who "
    "when where why how because so as not no can will would could should may might must first next finally also just "
    "only very more some any each every both either".split()
)

_FLAG_RE = re.compile(r"(?:^|\s)--?[a-z][\w-]*|\||&&|>\s*\S|\$\s?\w+|\b\w+\(")


def structure_stats(text: str) -> dict:
    toks = _TOKEN.findall((text or "").lower())
    n = len(toks)
    if n == 0:
        return {"tokens": 0, "function_ratio": 0.0, "unique_ratio": 1.0, "command_like": False, "keyword_dump": False}
    fw = sum(1 for t in toks if t in FUNCTION_WORDS)
    uniq = len(set(toks)) / n
    command_like = len(_FLAG_RE.findall(text or "")) >= 1
    fw_ratio = fw / n
    dump = False
    if n >= 8:
        if fw_ratio < 0.12 and not command_like:
            dump = True
        elif n >= 12 and uniq < 0.55:
            dump = True
    return {
        "tokens": n,
        "function_ratio": round(fw_ratio, 3),
        "unique_ratio": round(uniq, 3),
        "command_like": command_like,
        "keyword_dump": dump,
    }


# --------------------------------------------------------------------------- #
# presentation helpers
# --------------------------------------------------------------------------- #
def clip_words(text: str, limit: int = 70) -> str:
    """Truncate ``text`` to at most ``limit`` chars without cutting a word."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if len(t) <= limit:
        return t
    cut = t[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-—")
    return cut


_ACK_CACHE: list[str] | None = None


def _known_acks() -> list[str]:
    global _ACK_CACHE
    if _ACK_CACHE is None:
        acks: list[str] = []
        try:
            from apps.interviews.services.conversation import generate as g
            from apps.interviews.services.conversation_intelligence import _TIME_PRESSURE_STITCHES
            from apps.interviews.services.question_generator import _QUESTION_STITCHES

            acks += list(g._ACK_STRONG) + list(g._ACK_NEUTRAL) + list(_QUESTION_STITCHES) + list(_TIME_PRESSURE_STITCHES)
        except Exception:  # noqa: BLE001
            pass
        _ACK_CACHE = sorted({a.strip() for a in acks if a.strip()}, key=len, reverse=True)
    return _ACK_CACHE


def strip_leading_acks(text: str) -> str:
    """Remove spoken stitches / acknowledgements the generator prepended to a question."""
    t = (text or "").strip()
    changed = True
    while changed and t:
        changed = False
        for ack in _known_acks():
            if t.startswith(ack):
                rest = t[len(ack):].lstrip(" ,—-")
                if rest:
                    t = rest
                    changed = True
                    break
    return t
