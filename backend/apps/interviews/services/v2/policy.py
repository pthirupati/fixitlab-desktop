"""Interview policy v2 (A3): decide what a skilled human interviewer does next.

``decide(plan, question, understanding, memory, elapsed_fraction) -> Move``

Thresholds (documented, tested; all in [0, 1])
----------------------------------------------
* quality ``q`` = ``correctness`` blended 70/30 with the mean of ``depth``/``specificity`` when the question has a rubric
  (``correctness`` is not None), else the mean of ``depth`` and ``specificity``.  Answers under ``MIN_WORDS`` words are capped weak.
* ``q >= STRONG_Q`` (0.62) strong, ``q >= ADEQUATE_Q`` (0.40) adequate, ``q < WEAK_Q`` (0.22) weak, in between vague.
* PRAISE (``Move.ack == "positive"``) requires ALL of: ``correctness >= PRAISE_CORRECTNESS`` (0.75) and ``depth >= 0.40``
  (or, with no rubric: ``depth >= 0.60`` and ``specificity >= 0.60``); ``word_count >= 12``; ``confidence >= 0.6``;
  no ``keyword_stuffing / question_echo / copy_paste / injection / contradiction`` flag; not weak.  Nothing else earns praise.
* probes per question: at most ``MAX_PROBES`` (2); 1 after 70% of the time budget; 0 after 85%.  An adequate answer with no
  missing signals (or with ``specificity >= 0.4``) is NEVER probed or re-asked.  Strong answers escalate once.

Conventions with the other modules
----------------------------------
* ``plan`` is a dict (or object); optional keys read here: ``stage``, ``probes_used`` ({question_id: n}), ``silence_count``,
  ``cq_count``, ``upcoming`` (list of the next Questions; used when the plan module is unavailable, e.g. in tests).
* Probe counts are also derived from ``memory.asked_ids`` (ids ``<qid>:p<n>`` / probe-tree ids), so the adapter must pass
  asked probe/rephrase questions to ``memory.update``.
* ``acknowledge_and_advance``: ``Move.question`` is the NEXT question when the plan can peek it (``plan.next_question``); None
  means the caller must fetch it.  With a real plan dict the question is PEEKED (``plan.peek_next_question``): deciding never
  consumes it, the session commits it with ``plan.next_question`` once the move is final.  If the plan has no further question the move is ``transition`` to ``candidate_questions``.
* ``clarify`` / ``answer_candidate_question``: ``Move.question`` is a synthetic Question (kind ``clarification`` /
  ``meta_answer``) whose ``text`` is the in-character answer (never a rubric); a ``probes`` entry ``{"when": "return"}``
  carries a shortened restatement of the pending question.
* Side effects: records skipped topics into ``memory.gaps`` and chosen generic phrases into ``memory.used_phrases``.
"""

from __future__ import annotations

import re
from typing import Any

from . import phrasebank as pb
from .types import INTENTS, Memory, Move, Question, Understanding

STRONG_Q = 0.62
ADEQUATE_Q = 0.40
WEAK_Q = 0.22
PRAISE_CORRECTNESS = 0.75
PRAISE_DEPTH_RUBRIC = 0.40
PRAISE_DEPTH_FREE = 0.60
PRAISE_SPECIFICITY_FREE = 0.60
MAX_PROBES = 2
MAX_REDIRECTS = 3
MAX_CLARIFICATIONS = 4   # per question; a candidate who keeps asking is then treated as attempting an answer
MAX_META = 3
MIN_WORDS = 5
SPOILING_FLAGS = {"keyword_stuffing", "question_echo", "copy_paste", "injection", "contradiction"}


# ── small helpers ─────────────────────────────────────────────────────────────
def _pget(plan: Any, key: str, default: Any = None) -> Any:
    if isinstance(plan, dict):
        return plan.get(key, default)
    return getattr(plan, key, default)


SOFT_KINDS = ("star", "bar_raiser", "hm", "hm_project", "hr", "warmup", "tech_mention", "probe")
STAR_KINDS = ("star", "bar_raiser", "hm_project")


def soft_evidence(u: Understanding, question: Question | None) -> float | None:
    """Evidence of a good answer to a SOFT question (behavioural, HR, manager, warm-up, "tell me about X").

    Keyword rubrics are brittle for these: a candidate can give an excellent, specific story without hitting the few stems listed.
    What shows quality here is structure (STAR parts present) and specific detail (numbers, names, what *they* did), so that is
    what is measured.  Capped below the praise bar (0.75) on purpose: praise still needs the rubric to agree.  ``None`` when the
    question is not a soft one."""
    if question is None or not (question.kind in SOFT_KINDS or question.kind.startswith("design_")) \
            or u.intent not in ("answer", "partial_answer"):
        return None
    wc = u.word_count or len(u.text.split())
    if wc < 8:
        return 0.15
    spec = min(1.0, u.specificity * 1.8)
    length = min(1.0, wc / 35.0)
    if question.kind in STAR_KINDS and u.star:
        frac = sum(1 for v in u.star.values() if v) / 4.0
        return round(min(0.72, 0.55 * frac + 0.3 * spec + 0.15 * length), 3)
    return round(min(0.72, 0.45 * length + 0.55 * spec), 3)


def quality(u: Understanding, question: Question | None = None) -> float:
    free = 0.5 * (u.depth + u.specificity)
    corr = u.correctness
    soft = soft_evidence(u, question)
    if soft is not None and not (set(u.flags) & SPOILING_FLAGS):
        corr = soft if corr is None else max(corr, soft)
    q = free if corr is None else 0.7 * corr + 0.3 * free
    if u.word_count and u.word_count < MIN_WORDS:
        q = min(q, WEAK_Q - 0.01)
    return max(0.0, min(1.0, q))


def praise_earned(u: Understanding, question: Question | None = None) -> bool:
    if set(u.flags) & SPOILING_FLAGS or u.confidence < 0.6 or (u.word_count and u.word_count < 12):
        return False
    if quality(u, question) < ADEQUATE_Q:
        return False
    if u.correctness is not None:
        return u.correctness >= PRAISE_CORRECTNESS and u.depth >= PRAISE_DEPTH_RUBRIC
    return u.depth >= PRAISE_DEPTH_FREE and u.specificity >= PRAISE_SPECIFICITY_FREE


def _stage(plan: Any) -> str:
    s = _pget(plan, "stage")
    if isinstance(s, str) and s:
        return s
    try:  # pragma: no cover - depends on A1 module
        from . import plan as plan_mod

        return plan_mod.stage(plan)
    except Exception:
        return "core"


def _peek_next(plan: Any, memory: Memory, u: Understanding | None) -> tuple[bool, Question | None]:
    """(available, question).  ``available`` False means the caller must fetch the next question itself."""
    up = _pget(plan, "upcoming")
    if isinstance(up, list):
        if not up:
            return True, None
        item = up[0]
        return True, item if isinstance(item, Question) else Question(**{k: v for k, v in item.items() if k in Question.__dataclass_fields__})
    if isinstance(plan, dict) and "lists" in plan:  # a real plan: peek on a copy, NEVER consume the question
        try:
            from . import plan as plan_mod

            return True, plan_mod.peek_next_question(plan, memory, u)
        except Exception:  # noqa: BLE001
            return False, None
    return False, None


def _probes_used(plan: Any, q: Question, memory: Memory) -> int:
    n = 0
    used = _pget(plan, "probes_used")
    if isinstance(used, dict):
        n = int(used.get(q.id, 0) or 0)
    prefix = f"{q.id}:"
    tree_ids = {str(p.get("id")) for p in q.probes if p.get("id")}
    m = sum(1 for a in memory.asked_ids if (a.startswith(prefix) and not a.startswith(prefix + "r") and not a.startswith(prefix + "c")
                                            and not a.startswith(prefix + "m")) or a in tree_ids)
    return max(n, m)


def _count_prefixed(memory: Memory, q: Question, tag: str) -> int:
    return sum(1 for a in memory.asked_ids if a.startswith(f"{q.id}:{tag}"))


def _budget(elapsed: float) -> int:
    if elapsed >= 0.85:
        return 0
    if elapsed >= 0.70:
        return 1
    return MAX_PROBES


_FIRST_SENT = re.compile(r"(?<=[.?!])\s+")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _FIRST_SENT.split(text.strip()) if s.strip()]


_LEAD_IN = re.compile(r"^(?:you(?:'re| are| have|'ve been) (?:been )?asked to|you've been asked to|imagine(?: that)?|suppose(?: that)?|assume(?: that)?|"
                      r"let's|let us|say|consider|picture this:?|for this one,?)\s+", re.I)


def shorten(q: Question, level: int = 0) -> str:
    """A strictly shorter, different restatement of ``q.text`` (never identical)."""
    for p in q.probes:
        if p.get("when") in ("short", "repeat") and p.get("text") and len(p["text"]) < len(q.text):
            return p["text"]
    sents = _sentences(q.text) or [q.text.strip()]
    core = next((s for s in reversed(sents) if s.endswith("?")), sents[-1])
    if core.count("?") > 1:
        core = core.split("?")[0] + "?"
    if level == 0 and len(sents) > 1 and len(core.split()) < 7 and core == sents[-1]:
        # a short question that leans on the scenario sentence before it ("... How would you go about it?"): keep the scenario, drop
        # the lead-in, so the repeat is shorter than the original but still makes sense on its own
        prev = _LEAD_IN.sub("", sents[-2]).strip()
        if prev:
            prev = prev[0].upper() + prev[1:]
            cand = f"{prev} {core}"
            if len(cand) < len(q.text.strip()) and prev != sents[-2]:
                return cand
    words = core.split()
    lead = re.match(r"^(to start|so|now|okay|alright|first|next|let's begin|to begin|for starters)[ ,]+", core, re.I)
    if lead and len(words) - len(lead.group(0).split()) >= 5:
        core = core[lead.end():]
        core = core[0].upper() + core[1:]
        words = core.split()
    if level >= 1:
        frames = ("Briefly, ", "In a sentence or two, ", "Just the headline: ")
        body = core.rstrip("?. ")
        body = re.sub(r"^(can|could) you\s+", "", body, flags=re.I)
        return frames[(level - 1) % len(frames)] + body[0].lower() + body[1:] + "?"
    orig_words = len(q.text.split())
    if len(words) >= orig_words and len(words) > 12:
        words = words[:12]
    elif len(words) >= orig_words:
        # nothing to trim: say it in a plainer frame so it is at least not identical
        core = core.rstrip("?. ")
        core = re.sub(r"^(can|could) you\s+", "", core, flags=re.I)
        return "Put simply: " + core[0].lower() + core[1:] + "?"
    out = " ".join(words).rstrip(",;:—- ")
    if not out.endswith("?"):
        out = out.rstrip(".!") + "?"
    if out == q.text.strip():
        out = "Put simply: " + out[0].lower() + out[1:]
    return out


_HOOK_BAD_START = frozenset("instead rather than because and or but so with to of for in on at by from that which when while if as then also "
                            "i i'm we we're my our it this".split())


def _clean_hook(h: str) -> str:
    h = re.sub(r"\s+", " ", (h or "").strip().strip("\"'“”‘’"))
    if not h or "?" in h or not (1 <= len(h.split()) <= 8) or re.search(r"[<>{}\[\]*#`]", h):
        return ""
    if h.split()[0].lower() in _HOOK_BAD_START or h.split()[-1].lower() in ("a", "an", "the", "and", "or", "to", "of", "for", "with"):
        return ""
    return h


def _pick_hook(u: Understanding, q: Question, memory: Memory) -> str:
    """A candidate fact to reference: a project / decision clause from this very answer, else a technology, else an open thread.
    Bare numbers ("8 years", "40 services"), roles and companies are never quoted back: out of context they read as a transcript error."""
    order = {"project": 0, "decision": 1, "tech": 2}
    claims = sorted((c for c in u.claims if isinstance(c, dict) and c.get("kind") in order), key=lambda c: order[c["kind"]])
    for c in claims:
        h = _clean_hook(str(c.get("hook") or c.get("value", "")))
        if h and not (c["kind"] == "tech" and h.lower() in (q.text or "").lower()):
            return h
    threads = [t for t in memory.open_threads if isinstance(t, dict)]
    threads.sort(key=lambda t: (t.get("topic") != q.topic, -int(t.get("turn", 0) or 0)))
    for t in threads:
        h = _clean_hook(str(t.get("hook", "")))
        if h:
            return h
    return ""


# blueprint probe vocabulary (``Question.probes[].when``) <- the policy's intents
_WHEN_FOR = {
    "easier": ("shallow", "easier", "weak"), "weak": ("shallow", "easier", "weak"),
    "strong": ("strong", "very_strong", "escalate"), "escalate": ("strong", "very_strong", "escalate"),
    "gap": ("shallow", "gap", "vague"), "vague": ("shallow", "gap", "vague"), "always": ("always",),
}
_STAR_PREFERENCE = ("result", "action", "situation", "task")


def _tree_probe(q: Question, memory: Memory, kinds: tuple[str, ...], missing: list[str], u: Understanding | None = None) -> Question | None:
    """First unasked rung of the question's own probe tree that suits ``kinds`` (the policy's intent) - blueprint ``when`` values are
    shallow / strong / very_strong / always / star_missing:<part>; the policy's own ``missing:<signal>`` form is honoured too."""
    asked = set(memory.asked_ids)
    order: list[str] = []
    if u is not None and u.star and ("gap" in kinds or "vague" in kinds):
        order += [f"star_missing:{p}" for p in _STAR_PREFERENCE if p in u.star and not u.star[p]]
    for k in kinds:
        order += [w for w in _WHEN_FOR.get(k, (k,)) if w not in order]
    if "always" not in order:
        order.append("always")
    for when in order:
        for p in q.probes:
            pid = str(p.get("id") or "")
            if not p.get("text") or (pid and pid in asked) or str(p.get("when", "")) != when:
                continue
            if str(p["text"]) in memory.used_phrases:
                continue  # the same probe wording (shared across a blueprint's questions) is never put to the candidate twice
            memory.used_phrases.append(str(p["text"]))
            return Question(id=pid or f"{q.id}:p{len(asked)}", text=str(p["text"]), kind="probe", topic=q.topic, difficulty=q.difficulty)
    for p in q.probes:  # legacy form: when == "missing:<signal>" and the signal is missing
        when = str(p.get("when", ""))
        pid = str(p.get("id") or "")
        if when.startswith("missing:") and when.split(":", 1)[1] in missing and "gap" in kinds and p.get("text") and pid not in asked:
            return Question(id=pid or f"{q.id}:p{len(asked)}", text=str(p["text"]), kind="probe", topic=q.topic, difficulty=q.difficulty)
    return None


def _generic_probe(q: Question, u: Understanding, memory: Memory, n: int, mode: str, plan_seed: str) -> Question:
    qid = f"{q.id}:p{n + 1}"
    if mode == "escalate":
        slot = "probe_escalate"
    elif mode == "easier":
        if q.kind.startswith(("tech", "design")) or q.kind in ("debug", "probe"):
            slot = "easier_tech"
        elif q.kind in ("star", "behavioural", "intro", "bar_raiser", "hm", "hm_project", "warmup"):
            slot = "easier_star"
        else:
            slot = "easier_general"
    elif mode == "thread":
        slot = "probe_thread"
    else:
        star = (u.star or {}) if q.kind in STAR_KINDS or q.kind in ("hm", "warmup", "hr") else {}
        if star and not star.get("result", True):
            slot = "probe_result"
        elif star and not star.get("action", True):
            slot = "probe_action"
        elif star and not star.get("situation", True):
            slot = "probe_situation"
        elif u.specificity < 0.4:
            slot = "probe_concrete"
        else:
            slot = "probe_depth"
    text = pb.pick(slot, memory, plan_seed, q.id, n)
    if not text:
        text = pb.pick("easier_general" if mode == "easier" else "probe_thread", memory, plan_seed, q.id, n, "fb") or \
            ("Could you say a little more about that?" if mode != "easier" else "Just give me the main idea.")
    return Question(id=qid, text=text, kind="probe", topic=q.topic, difficulty=q.difficulty)


NO_GENERIC_PROBE_KINDS = ("hr", "hm", "warmup", "greeting", "agenda", "candidate_questions", "closing", "clarification", "meta_answer")


def _generic_ok(q: Question) -> bool:
    """Generic ("tell me more") probes only make sense on open questions; logistics (notice period, pay, location) and the blueprint's
    short manager questions have their own probes or none, and are never poked with a generic escalation."""
    return q.kind not in NO_GENERIC_PROBE_KINDS


def _probe_for(q: Question, u: Understanding, memory: Memory, n_probe: int, kinds: tuple[str, ...], mode: str, seed: str,
               allow_generic: bool = True) -> Question | None:
    """The blueprint's own probe for this answer, else a generic one where that is sensible, else None (the caller moves on)."""
    probe = _tree_probe(q, memory, kinds, u.signals_missing, u)
    if probe is None and allow_generic and _generic_ok(q):
        probe = _generic_probe(q, u, memory, n_probe, mode, seed)
    return probe


def _record_gap(memory: Memory, q: Question) -> None:
    g = q.topic or q.id
    if g not in memory.gaps:
        memory.gaps.append(g)


def _return_probe(q: Question, memory: Memory) -> list[dict[str, Any]]:
    return [{"when": "return", "text": shorten(q, level=1 if _count_prefixed(memory, q, "r") else 0), "id": q.id}]


def _clarification_text(q: Question, u: Understanding, memory: Memory) -> str:
    """In-character scope clarification.  The most specific canned text first; a text already said in this session is never said again
    (the canned defaults are shared by every question of a track), so the next candidate is another canned text, then the generic pool."""
    low = u.text.lower()
    toks = set(re.findall(r"[a-z]{3,}", low))
    scored: list[tuple[int, str]] = []
    for key, val in q.clarifications.items():
        if key in ("default", "scope"):
            continue
        kt = set(re.findall(r"[a-z]{3,}", key.lower()))
        scored.append((len(kt & toks), val))
    scored.sort(key=lambda t: -t[0])
    cands = [v for n, v in scored if n > 0]
    cands += [q.clarifications[k] for k in ("scope", "default") if q.clarifications.get(k)]
    cands += [v for n, v in scored if n == 0]
    for c in cands:
        if c and c not in memory.used_phrases:
            memory.used_phrases.append(c)
            return c
    # in-character generic scope; never a brush-off
    return pb.pick("scope_generic", memory, q.id, memory.turns) or "Any reasonable setting is fine, just say which one you picked."


_META_RULES = (
    (("how long", "duration", "how many minutes", "time do we", "much time"), "meta_process", 0),
    (("coding", "hands-on", "hands on", "live code", "whiteboard", "format", "how does this work", "what to expect", "structure"),
     "meta_process", 5),
    (("feedback", "result", "hear back", "next step", "when will", "decision", "scoring", "scored", "graded", "evaluat"), "meta_process", 7),
    (("record", "privacy", "notes", "who sees", "ai", "bot", "human"), "meta_process", 3),
)


def _meta_answer(u: Understanding, memory: Memory, stage: str) -> str:
    low = u.text.lower()
    for keys, slot, idx in _META_RULES:
        if any(k in low for k in keys):
            pool = pb.POOLS[slot]
            text = pool[idx % len(pool)]
            if text in memory.used_phrases:
                text = pb.pick(slot, memory, "meta", memory.turns) or text
            else:
                memory.used_phrases.append(text)
            return text
    return pb.pick("meta_unknown", memory, "meta", memory.turns) or "I'd rather not guess, the recruiting team can confirm that."


def _mk(type_: str, q: Question | None, reason: str, *, hook: str = "", ack: str = "neutral", advance: bool = False,
        stage_after: str = "core") -> Move:
    return Move(type=type_, question=q, reason=reason, hook=hook, ack=ack, advance=advance, stage_after=stage_after)


def _advance(plan: Any, memory: Memory, u: Understanding | None, reason: str, ack: str, hook: str = "", stage: str = "core") -> Move:
    avail, nxt = _peek_next(plan, memory, u)
    if avail and nxt is None:
        after = "candidate_questions" if stage == "core" else "closing"
        return _mk("transition", None, reason + "; no further questions", hook=hook, ack=ack, advance=True, stage_after=after)
    return _mk("acknowledge_and_advance", nxt, reason, hook=hook, ack=ack, advance=True, stage_after=stage)


# ── main entry ────────────────────────────────────────────────────────────────
def decide(plan: Any, question: Question | None, understanding: Understanding | None, memory: Memory,
           elapsed_fraction: float = 0.0) -> Move:
    stage = _stage(plan)
    seed = str(_pget(plan, "seed", "") or "")
    if stage in ("closing", "done"):
        return _mk("close", None, f"stage {stage}", ack="neutral", advance=True, stage_after="done")
    if stage == "candidate_questions" and understanding is not None:
        return _candidate_questions(plan, question, understanding, memory)
    if question is None:
        avail, nxt = _peek_next(plan, memory, understanding)
        if nxt is not None:
            return _mk("ask", nxt, "no current question; ask next", ack="none", stage_after=stage)
        return _mk("close" if stage != "core" else "transition", None, "nothing left to ask", stage_after="closing"
                   if stage != "core" else "candidate_questions", advance=True)
    u = understanding
    if u is None or stage == "opening":
        return _mk("ask", question, "opening / first question", ack="none", stage_after="warmup" if stage == "opening" else stage)

    intent = u.intent if u.intent in INTENTS else "answer"
    if "injection" in u.flags:
        intent = "injection_attempt"  # even an answer that carries an injected sentence is deflected (nothing from it is rewarded)
    n_probe = _probes_used(plan, question, memory)

    # A candidate who keeps deflecting (injection, small talk, off topic) or keeps asking for a repeat cannot hold the round: after
    # MAX_REDIRECTS restatements the question is dropped (a gap is recorded) and the interview moves on.
    if intent in ("injection_attempt", "smalltalk", "off_topic", "repeat_request") and _count_prefixed(memory, question, "r") >= MAX_REDIRECTS:
        _record_gap(memory, question)
        return _advance(plan, memory, u, f"{intent}: restated {MAX_REDIRECTS} times, moving on", "none", stage=stage)

    if intent == "injection_attempt":
        return _mk("redirect", _restate(question, memory), "injection: neutral deflection, plan continues", ack="none", stage_after=stage)

    # a loop breaker: after MAX_CLARIFICATIONS / MAX_META in-character answers on one question, the next such turn is read as an attempt
    # at the answer (partial) instead of being answered again for ever
    if intent == "clarify_request" and _count_prefixed(memory, question, "c") >= MAX_CLARIFICATIONS:
        intent = "partial_answer"
    if intent == "meta_question" and _count_prefixed(memory, question, "m") >= MAX_META:
        intent = "partial_answer"

    if intent == "clarify_request":
        text = _clarification_text(question, u, memory)
        n = _count_prefixed(memory, question, "c") + 1
        cq = Question(id=f"{question.id}:c{n}", text=text, kind="clarification", topic=question.topic,
                      probes=_return_probe(question, memory))
        return _mk("clarify", cq, "clarification answered in character", ack="neutral", stage_after=stage)

    if intent == "repeat_request":
        level = _count_prefixed(memory, question, "r")
        rq = Question(id=f"{question.id}:r{level + 1}", text=shorten(question, level), kind=question.kind, topic=question.topic,
                      difficulty=question.difficulty)
        return _mk("repeat", rq, f"repeat_request #{level + 1}: shorter rephrase", ack="none", stage_after=stage)

    if intent == "skip_request":
        _record_gap(memory, question)
        return _advance(plan, memory, u, f"skip: gap recorded for {question.topic or question.id}", "neutral", stage=stage)

    if intent == "meta_question":
        n = _count_prefixed(memory, question, "m") + 1
        mq = Question(id=f"{question.id}:m{n}", text=_meta_answer(u, memory, stage), kind="meta_answer", topic=question.topic,
                      probes=_return_probe(question, memory))
        return _mk("answer_candidate_question", mq, "meta question answered generically", ack="neutral", stage_after=stage)

    if intent in ("smalltalk", "off_topic"):
        return _mk("redirect", _restate(question, memory), f"{intent}: one line then redirect (not penalised)", ack="neutral",
                   stage_after=stage)

    if intent == "thinking_aloud":
        return _mk("hold", None, "thinking aloud: give time", ack="encouraging", stage_after=stage)

    if intent == "silence":
        sc = int(_pget(plan, "silence_count", 0) or 0)
        if sc >= 3:
            return _mk("rephrase", _generic_probe(question, u, memory, n_probe, "easier", seed), "long silence: easier rephrase",
                       ack="encouraging", stage_after=stage)
        return _mk("hold" if sc == 0 else "encourage", None, f"silence #{sc + 1}", ack="encouraging", stage_after=stage)

    budget = _budget(elapsed_fraction)
    if stage == "warmup":
        budget = min(budget, 1)  # the intro is rapport, not an exam: at most one follow-up, never an escalation
    hook = _pick_hook(u, question, memory)

    if intent in ("refusal", "partial_answer"):
        if n_probe < 1 and budget > 0:
            probe = _tree_probe(question, memory, ("easier", "weak"), u.signals_missing, u) or \
                _generic_probe(question, u, memory, n_probe, "easier", seed)
            return _mk("rephrase", probe, f"{intent}: supportive easier probe once", hook=hook if intent == "partial_answer" else "",
                       ack="encouraging", stage_after=stage)
        if intent == "refusal":
            _record_gap(memory, question)
        return _advance(plan, memory, u, f"{intent}: moving on after supportive probe", "encouraging" if intent == "refusal"
                        else "neutral", stage=stage)

    # intent == answer
    q = quality(u, question)
    spoiled = bool(set(u.flags) & SPOILING_FLAGS)
    praise = praise_earned(u, question)
    has_missing = bool(u.signals_missing)
    ack = "positive" if praise else ("encouraging" if (q < WEAK_Q or u.tone in ("nervous", "hesitant", "frustrated")) else "neutral")

    if spoiled and n_probe < 1 and budget > 0:
        probe = _probe_for(question, u, memory, n_probe, ("gap", "vague", "always"), "gap", seed)
        if probe is not None:
            return _mk("probe", probe, "flagged answer (stuffing/echo/copy): ask for a concrete example", ack="neutral", stage_after=stage)

    if q < WEAK_Q:
        if n_probe < 1 and budget > 0:
            probe = _tree_probe(question, memory, ("easier", "weak"), u.signals_missing, u) or \
                _generic_probe(question, u, memory, n_probe, "easier", seed)
            return _mk("rephrase", probe, "weak answer: easier rephrase", ack="encouraging", stage_after=stage)
        _record_gap(memory, question)
        return _advance(plan, memory, u, "weak after support: gap recorded, advancing", "encouraging", stage=stage)

    if q >= STRONG_Q and not spoiled:
        probe = _probe_for(question, u, memory, n_probe, ("strong", "escalate"), "escalate", seed) \
            if (n_probe == 0 and budget > 0 and stage != "warmup") else None
        if probe is not None:
            return _mk("probe", probe, "strong answer: escalate", ack=ack, stage_after=stage)
        return _advance(plan, memory, u, "strong answer: advance", ack, hook=hook, stage=stage)

    if q >= ADEQUATE_Q:
        needs_more = has_missing and u.specificity < 0.4
        # an adequate answer earns at most ONE follow-up (a second would be re-asking an answered question)
        probe = _probe_for(question, u, memory, n_probe, ("gap", "vague"), "gap", seed) if (needs_more and n_probe < min(budget, 1)) else None
        if probe is not None:
            return _mk("probe", probe, "adequate but vague on specifics: probe", ack=ack, stage_after=stage)
        return _advance(plan, memory, u, "adequate: never re-ask, advance", ack, hook=hook, stage=stage)

    # vague band
    mode = "thread" if (hook and n_probe == 1) else "gap"
    # a generic "can you be more concrete?" is only fair to an answer that really was unspecific (a second one never to a specific answer)
    probe = _probe_for(question, u, memory, n_probe, ("gap", "vague"), mode, seed, allow_generic=(n_probe == 0 or u.specificity < 0.35)) \
        if n_probe < budget else None
    if probe is not None:
        return _mk("probe", probe, "vague answer: probe", hook=hook, ack="neutral", stage_after=stage)
    _record_gap(memory, question)
    return _advance(plan, memory, u, "vague after probes: gap recorded, advancing", "neutral", hook=hook, stage=stage)


def _restate(question: Question, memory: Memory) -> Question:
    """The pending question for a redirect; shortened after the first redirect so it is never a verbatim repeat."""
    n = _count_prefixed(memory, question, "r")
    if question.id not in memory.asked_ids:
        return question
    return Question(id=f"{question.id}:r{n + 1}", text=shorten(question, n), kind=question.kind, topic=question.topic,
                    difficulty=question.difficulty)


_ASKS = re.compile(r"^(?:tell me|could you tell|can you tell|i(?:'d| would) like to know|i wanted to ask|i was wondering|what about|how about|"
                   r"what|how|who|when|where|why|is|are|do|does|will|can|could|would|which)\b", re.I)
_DECLINE = re.compile(r"\b(no|nope|nothing|none|all good|that's all|that is all|i'm good|im good|covered|that's everything|no more|"
                      r"no further|all set|that's it|i think that's it|we've covered|we have covered)\b", re.I)


def _candidate_questions(plan: Any, question: Question | None, u: Understanding, memory: Memory) -> Move:
    cq = int(_pget(plan, "cq_count", None) or _pget(plan, "cq_answered", 0) or 0)
    low = u.text.lower().strip()
    asks = "?" in low or bool(_ASKS.match(low))
    declined = u.intent in ("refusal", "silence", "skip_request") or (
        not asks and (u.word_count <= 6 or bool(_DECLINE.search(low))) and u.intent not in ("injection_attempt",) and "injection" not in u.flags)
    if declined or cq >= 3:
        return _mk("close", None, "no (more) candidate questions: close", advance=True, stage_after="closing")
    if u.intent in ("injection_attempt",) or "injection" in u.flags:
        return _mk("answer_candidate_question",
                   Question(id="cq:meta", text=pb.pick("meta_unknown", memory, "cq", memory.turns) or "I'd rather not guess on that.",
                            kind="meta_answer"), "injection in candidate-question slot: generic answer", ack="none",
                   stage_after="candidate_questions")
    mq = Question(id=f"cq:{cq + 1}", text=_meta_answer(u, memory, "candidate_questions"), kind="meta_answer")
    return _mk("answer_candidate_question", mq, f"candidate question #{cq + 1} answered generically (no invented facts)",
               ack="neutral", stage_after="candidate_questions")
