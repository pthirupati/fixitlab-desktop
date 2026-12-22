"""Running model of what the candidate has said (rule based, deterministic, JSON-plain).

``update`` folds one ``Understanding`` into ``Memory``; ``callback_hook`` returns a short phrase the
interviewer may quote back ("migrated 40 services to Kubernetes") - or ``""`` when nothing is safe to quote.

Hard rules (design doc): nothing here invents a fact about the candidate, and nothing rubric-derived
(signal names) is stored where a phrasing layer could render it.  ``strengths``/``gaps`` hold topic keys only.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from .types import Memory, Question, Understanding

ANSWER_INTENTS = ("answer", "partial_answer")
HOOK_MIN_CONF = 0.75        # STT/parse confidence needed before the interviewer may quote the candidate
HOOK_MAX_WORDS = 10
MAX_THREADS = 8
_TOKEN = re.compile(r"[a-z0-9][a-z0-9+#.]*")
_SMALLTALK_WORDS = frozenset(
    "hello hi hey thanks thank welcome weather weekend game match movie morning afternoon evening traffic cricket "
    "football sorry pardon yes no yeah ok okay".split())
_GENERIC_ONE_WORDS = frozenset(
    "stuff things thing work project team company code system it that this them good great fine basically".split())
_FEATURED_KINDS = ("project", "decision", "metric")
_COUNT_UNITS = ("service", "server", "cluster", "pod", "engineer", "developer", "team", "repo", "pipeline", "user",
                "customer", "node", "microservice", "region", "tenant", "incident", "deploy", "release")


def _norm(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "").strip().lower())


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall((text or "").lower())


def _clone(memory: Memory | None) -> Memory:
    return copy.deepcopy(memory) if memory is not None else Memory()


# --------------------------------------------------------------------------- #
# topics the candidate volunteered (recruiter-screen slots that need not be asked again)
# --------------------------------------------------------------------------- #
_NUM = r"(?:\d{1,3}|zero|one|two|three|four|five|six|eight|ten|fifteen|thirty|forty five|sixty|ninety)"
INCIDENTAL_TOPICS: tuple[tuple[str, re.Pattern], ...] = (
    ("notice_period", re.compile(
        r"\bnotice\b[^.?!]{0,30}\b" + _NUM + r"\s*(?:-|\s)?(?:days?|weeks?|months?)\b"
        r"|\b" + _NUM + r"\s*(?:-|\s)?(?:days?|weeks?|months?)(?:'s)?\s+(?:of\s+)?notice\b"
        r"|\b(?:immediate(?:ly)? (?:joiner|available)|serving (?:my )?notice|no notice period)\b", re.I)),
    ("compensation", re.compile(
        r"\b\d[\d.,]*\s*(?:lpa|lakhs?|ctc)\b|\bctc\b|\b(?:salary|compensation|pay)\s+(?:expectation|range|band)s?\b"
        r"|\bexpect(?:ing|ation)?s?\b[^.?!]{0,25}\b(?:salary|ctc|lpa|compensation|\$\s?\d)", re.I)),
    ("location", re.compile(
        r"\b(?:remote(?:ly)?|hybrid|relocat\w+|on-?site|work from (?:home|the office)|based in)\b", re.I)),
    ("work_auth", re.compile(
        r"\b(?:citizen(?:ship)?|work permit|work visa|authori[sz]ed to work|right to work|sponsorship|green card|h-?1b|"
        r"no sponsorship)\b", re.I)),
    ("search_status", re.compile(
        r"\b(?:other (?:offers?|companies|interviews?|processes)|interviewing (?:with|at|elsewhere)|offer (?:from|in hand)|"
        r"in (?:talks|process) with)\b", re.I)),
)


def incidental_topics(text: str) -> list[str]:
    """Topic keys (matching the recruiter-screen blueprint) the candidate has already volunteered in ``text``."""
    return [name for name, rx in INCIDENTAL_TOPICS if rx.search(text or "")]


# --------------------------------------------------------------------------- #
# contradictions
# --------------------------------------------------------------------------- #
def find_contradictions(memory: Memory | None, claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Statements in ``claims`` that conflict with what ``memory`` already holds.

    Only two kinds are reported, both high precision: total years of experience that differ by >= 2 years, and
    "never used X" against an earlier "used X" (or the reverse)."""
    if memory is None or not claims:
        return []
    out: list[dict[str, Any]] = []
    old_years = [f for f in memory.facts if f.get("subkind") == "experience_years" and f.get("num") is not None]
    old_tech = {_norm(f.get("value")) for f in memory.facts if f.get("kind") == "tech"}
    old_neg = {_norm(f.get("value")) for f in memory.facts if f.get("kind") == "negation"}
    for c in claims:
        if c.get("subkind") == "experience_years" and c.get("num") is not None:
            for f in old_years:
                if abs(float(f["num"]) - float(c["num"])) >= 2:
                    out.append({"kind": "experience_years", "old": f.get("value"), "new": c.get("value")})
                    break
        elif c.get("kind") == "negation" and _norm(c.get("value")) in old_tech:
            out.append({"kind": "tech_denied", "old": f"used {c.get('value')}", "new": f"never used {c.get('value')}"})
        elif c.get("kind") == "tech" and _norm(c.get("value")) in old_neg:
            out.append({"kind": "tech_claimed", "old": f"never used {c.get('value')}", "new": f"used {c.get('value')}"})
    return out


# --------------------------------------------------------------------------- #
# update
# --------------------------------------------------------------------------- #
def _fact_key(f: dict[str, Any]) -> tuple[str, str]:
    return (f.get("kind", ""), _norm(f.get("value")))


def _hook_ok(hook: str) -> bool:
    toks = _tokens(hook)
    if not toks or len(toks) > HOOK_MAX_WORDS:
        return False
    if len(toks) == 1 and (toks[0] in _GENERIC_ONE_WORDS or toks[0] in _SMALLTALK_WORDS):
        return False
    if all(t in _SMALLTALK_WORDS or t in _GENERIC_ONE_WORDS for t in toks):
        return False
    return True


def _is_interesting(claim: dict[str, Any]) -> bool:
    """A claim a manager would follow up: a project/decision with substance, or a counted-scale metric."""
    k = claim.get("kind")
    if k in ("project", "decision"):
        return len(_tokens(claim.get("value", ""))) >= 3
    if k == "metric" and claim.get("subkind") not in ("experience_years",):
        v = _norm(claim.get("value"))
        return "%" in v or any(u in v for u in _COUNT_UNITS)
    return False


def _probed(thread: dict[str, Any], question: Question | None) -> bool:
    """The question just asked already targets this thread (so it is no longer open)."""
    if question is None:
        return False
    qt = set(_tokens(question.text))
    ht = [t for t in _tokens(thread.get("hook", "")) if len(t) > 3]
    if ht and sum(1 for t in ht if t in qt) / len(ht) >= 0.5:
        return True
    topic = _norm(question.topic)
    return bool(topic) and topic == _norm(thread.get("topic")) and question.kind in ("probe", "followup", "deep")


def _merge_negations(m: Memory, understanding: Understanding, turn: int, question: Question | None) -> None:
    """A denied technology ("never used Kafka") is a fact too, and may contradict an earlier claim."""
    negs = [c for c in understanding.claims if c.get("kind") == "negation"]
    for c in find_contradictions(m, negs):
        c = {**c, "turn": turn}
        if not any(x.get("kind") == c["kind"] and x.get("old") == c["old"] for x in m.contradictions):
            m.contradictions.append(c)
    seen = {_fact_key(f) for f in m.facts}
    for c in negs:
        fact = {"kind": "negation", "value": c.get("value", ""), "turn": turn,
                "source_q": question.id if question is not None else "", "conf": round(float(understanding.confidence), 2)}
        if _fact_key(fact) not in seen:
            m.facts.append(fact)


def update(memory: Memory | None, understanding: Understanding, question: Question | None, turn: int) -> Memory:
    """Return a new ``Memory`` with this turn folded in (the input is not mutated)."""
    m = _clone(memory)
    m.turns += 1
    if question is not None and question.id and question.id not in m.asked_ids:
        m.asked_ids.append(question.id)
    # a question the interviewer has now asked closes the open threads it targeted
    m.open_threads = [t for t in m.open_threads if not _probed(t, question)]

    intent = understanding.intent
    topic = _norm(question.topic) if question is not None else ""
    flags = set(understanding.flags)
    tainted = bool(flags & {"injection", "keyword_stuffing", "question_echo", "copy_paste"})

    if intent == "clarify_request":
        m.clarifications_given += 1
        return m
    if intent in ("refusal", "skip_request"):
        if topic and topic not in m.gaps:
            m.gaps.append(topic)
        if intent == "refusal" and not tainted:
            _merge_negations(m, understanding, turn, question)
        return m
    if intent not in ANSWER_INTENTS:
        return m

    src = question.id if question is not None else ""
    # contradictions are judged against memory BEFORE the new facts are merged in
    if not tainted:
        for c in find_contradictions(m, understanding.claims):
            c = {**c, "turn": turn}
            if not any(x.get("kind") == c["kind"] and x.get("old") == c["old"] and x.get("new") == c["new"]
                       for x in m.contradictions):
                m.contradictions.append(c)

    if not tainted:
        seen = {_fact_key(f) for f in m.facts}
        for c in understanding.claims:
            if c.get("kind") not in ("tech", "project", "metric", "role", "company", "decision", "negation"):
                continue
            fact = {"kind": c["kind"], "value": c.get("value", ""), "turn": turn, "source_q": src,
                    "conf": round(float(understanding.confidence), 2)}
            for extra in ("subkind", "num", "hook"):
                if c.get(extra) is not None:
                    fact[extra] = c[extra]
            key = _fact_key(fact)
            if key in seen:
                # keep the first mention; upgrade it with a hook it lacked
                for f in m.facts:
                    if _fact_key(f) == key and "hook" not in f and "hook" in fact:
                        f["hook"] = fact["hook"]
                continue
            seen.add(key)
            m.facts.append(fact)
            if (intent == "answer" and understanding.confidence >= HOOK_MIN_CONF and _is_interesting(c)
                    and c.get("hook") and _hook_ok(c["hook"])):
                hook = c["hook"]
                if not any(_norm(t.get("hook")) == _norm(hook) for t in m.open_threads):
                    tech = next((_norm(x["value"]) for x in understanding.claims if x.get("kind") == "tech"), "")
                    m.open_threads.append({"topic": tech or topic, "hook": hook, "turn": turn})
        m.open_threads = m.open_threads[-MAX_THREADS:]

    if understanding.summary and understanding.summary not in m.summary_points and not tainted:
        m.summary_points.append(understanding.summary)

    if topic and intent == "answer" and understanding.word_count >= 4 and topic not in m.topics_covered:
        m.topics_covered.append(topic)
    if not tainted and understanding.word_count >= 4:
        # the candidate volunteered a logistics topic (notice, pay, location...): the blueprint must not ask it again
        for t in incidental_topics(understanding.text):
            if t not in m.topics_covered:
                m.topics_covered.append(t)

    if topic and not tainted:
        good = (understanding.correctness is not None and understanding.correctness >= 0.7) or (
            understanding.correctness is None and understanding.specificity >= 0.5 and understanding.depth >= 0.3)
        weak = (understanding.correctness is not None and understanding.correctness < 0.35) or (
            understanding.correctness is None and understanding.specificity < 0.1 and understanding.word_count < 25)
        if intent == "partial_answer":
            weak = True
        if good and topic not in m.strengths:
            m.strengths.append(topic)
        elif weak and topic not in m.gaps:
            m.gaps.append(topic)
    elif topic and tainted and topic not in m.gaps:
        m.gaps.append(topic)
    return m


# --------------------------------------------------------------------------- #
# callback hook
# --------------------------------------------------------------------------- #
def callback_hook(memory: Memory | None, topic: str | None = None) -> str:
    """A short phrase in the candidate's own words, or ``""``.

    Only high-confidence, clause-bounded, non-generic phrases qualify.  With ``topic`` only a thread/fact about that
    topic is returned (never a fallback to something unrelated)."""
    if memory is None:
        return ""
    want = _norm(topic)

    def _matches(topic_key: str, text: str) -> bool:
        if not want:
            return True
        return want == _norm(topic_key) or want in _norm(text) or _norm(topic_key) in want and bool(_norm(topic_key))

    for t in reversed(memory.open_threads):
        hook = str(t.get("hook", "")).strip()
        if hook and _hook_ok(hook) and _matches(t.get("topic", ""), hook):
            return hook
    for f in reversed(memory.facts):
        if f.get("kind") not in _FEATURED_KINDS:
            continue
        hook = str(f.get("hook", "")).strip()
        try:
            conf = float(f.get("conf", 0))
        except (TypeError, ValueError):
            conf = 0.0
        if hook and conf >= HOOK_MIN_CONF and _hook_ok(hook) and _matches(f.get("value", ""), hook):
            return hook
    return ""
