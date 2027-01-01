"""Realise a decided Move as natural spoken English (A3).

``realise(move, memory, persona, understanding, seed, *, llm=None) -> Utterance``

* One reaction at most (never "Great! You mentioned X. Good point." stacks); one question at most per turn.
* References to the candidate come ONLY from ``Move.hook`` / ``Understanding.summary`` and only when they can be found in the
  memory / understanding they claim to come from (never invented); fragments are never wrapped in quote marks.
* Templates come from ``phrasebank`` (>= 15 per slot, style and locale extras).  Chosen templates are recorded in
  ``memory.used_phrases`` (mutated), so a stock phrase is never used twice in a session; exhausted pools are simply omitted.
* Spoken length <= 45 words (lead dropped before the question is touched); TTS chunks <= 25 words; no markdown.
* ``pause_ms_before`` 400..1800ms scaled by the candidate's answer length and depth, jittered by a blake2b seed.
* Deterministic: same (move, memory snapshot, seed) -> same text.  Optional LLM wording (see ``llm/``) replaces ``text`` only
  after strict validation; otherwise the rule text is returned unchanged.
"""

from __future__ import annotations

import re

from . import llm as llm_pkg
from . import phrasebank as pb
from .types import Memory, Move, Persona, Understanding, Utterance

MAX_WORDS = 45
CHUNK_WORDS = 25
_STRIP = re.compile(r"[*#`\[\]<>{}|~_]")
_IRREGULAR = {"led", "built", "ran", "wrote", "moved", "cut", "set", "took", "drove", "owned", "made", "managed", "spent", "grew", "won",
              "kept", "found", "taught", "brought", "began", "chose", "sold", "shipped", "fixed", "paid", "saw", "did", "had", "got",
              "worked", "was", "were", "handled", "reduced", "migrated"}
_SUBJECTS = ("the candidate ", "candidate ", "they ", "he ", "she ", "i ", "you ")


def _words(s: str) -> int:
    return len(s.split())


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", _STRIP.sub("", s or "")).strip()


def _one_question(text: str) -> str:
    """At most one question per spoken line: cut a multi-question text after its first '?'."""
    t = _clean(text)
    if t.count("?") > 1:
        t = t.split("?")[0].strip() + "?"
    return t


def _find_in(h: str, haystacks: list[str]) -> bool:
    hl = h.lower()
    return any(hl in x.lower() for x in haystacks if x)


def _verified_hook(move: Move, memory: Memory, u: Understanding | None) -> str:
    h = re.sub(r"\s+", " ", (move.hook or "").strip().strip("\"'“”‘’"))
    if not h or "?" in h or not (1 <= _words(h) <= 8) or re.search(r"[<>{}\[\]*#`]", h):
        return ""
    hay = [str(f.get("value", "")) for f in memory.facts if isinstance(f, dict)]
    hay += [str(t.get("hook", "")) for t in memory.open_threads if isinstance(t, dict)]
    hay += list(memory.summary_points)
    if u is not None:
        hay += [str(c.get("value", "")) for c in u.claims if isinstance(c, dict)] + [u.summary, u.text]
    return h if _find_in(h, hay) else ""


_SMALL_NUMBERS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_SMALL_COUNT = re.compile(r"(?<![\w.,$-])([1-9]|10)(?=\s+[a-z])")


def _spoken_numbers(hook: str) -> str:
    """Speech repair turned "one team" into "1 team"; a small count is said as a word again."""
    return _SMALL_COUNT.sub(lambda m: _SMALL_NUMBERS[int(m.group(1)) - 1], hook)


def _quotable(hook: str) -> bool:
    """True when the hook reads as part of a sentence: a verb phrase ("built the pipeline"), a gerund or a noun phrase. A clause with
    its own subject and verb ("1 team had to wait a quarter") does not survive "You mentioned ..."."""
    if not hook or _is_verb_phrase(hook):
        return bool(hook)
    first = hook.split()[0].lower()
    if first[0].isdigit() or first in _SMALL_NUMBERS:
        return False
    return not re.search(r"\b(?:had|has|have|was|were|is|are)\b", hook, re.I)


def _hook_key(hook: str) -> str:
    return "hook:" + re.sub(r"\s+", " ", hook.strip().lower())


def _is_verb_phrase(hook: str) -> bool:
    """A hook that starts with a past-tense verb ("built the pipeline") needs a subject ("you built ...") in the sentence."""
    w = (hook or "").strip().split(" ")[0].lower()
    return bool(w) and (w in _IRREGULAR or (w.endswith("ed") and len(w) > 3))


def _second_person(summary: str) -> str:
    """Faithful 'you ...' form of a third-person summary, or '' if it cannot be done without guessing."""
    s = re.sub(r"\s+", " ", (summary or "").strip()).rstrip(".!")
    if not s or _words(s) > 16 or "?" in s or re.search(r"[<>{}\[\]*#`\"“”]", s):
        return ""
    low = s.lower()
    for subj in _SUBJECTS:
        if low.startswith(subj):
            rest = s[len(subj):]
            return ("you " + rest) if rest else ""
    first = low.split()[0]
    if first in _IRREGULAR or (first.endswith("ed") and len(first) > 3):
        return "you " + s[0].lower() + s[1:]
    return ""


def _split_long(sentence: str) -> list[str]:
    if _words(sentence) <= CHUNK_WORDS:
        return [sentence]
    parts = re.split(r"(?<=[,;:])\s+|\s+—\s+|\s+-\s+", sentence)
    out: list[str] = []
    cur = ""
    for p in parts:
        cand = (cur + " " + p).strip()
        if cur and _words(cand) > CHUNK_WORDS:
            out.append(cur)
            cur = p
        else:
            cur = cand
    if cur:
        out.append(cur)
    final: list[str] = []
    for c in out:
        w = c.split()
        while len(w) > CHUNK_WORDS:
            final.append(" ".join(w[:CHUNK_WORDS]))
            w = w[CHUNK_WORDS:]
        if w:
            final.append(" ".join(w))
    return final


def chunk(text: str) -> list[str]:
    sents = [s for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s]
    out: list[str] = []
    for s in sents:
        out.extend(_split_long(s))
    return out


def _pause(move: Move, memory: Memory, u: Understanding | None, seed: object) -> int:
    wc = (u.word_count or _words(u.text)) if u is not None else 0
    depth = u.depth if u is not None else 0.0
    base = 400 + min(900, wc * 7) + int(300 * max(0.0, min(1.0, depth)))
    if move.type in ("clarify", "repeat", "hold", "encourage"):
        base -= 150
    jitter = pb.seed_int(seed, "pause", memory.turns, move.type) % 201 - 100
    return max(400, min(1800, base + jitter))


def _sentence(s: str) -> str:
    s = s.strip()
    return s if s[-1:] in ".?!" else s + "."


def _lead(move: Move, memory: Memory, persona: Persona, u: Understanding | None, seed: object, slots: list[str]) -> str:
    """Exactly one reaction sentence (or '')."""
    st, lc = persona.style, persona.locale
    key = (seed, memory.turns, move.type)
    hook = _verified_hook(move, memory, u)
    used_key = _hook_key(hook) if hook else ""
    if used_key in memory.used_phrases or not _quotable(hook):
        hook = ""  # each memory hook is quoted once, and only when it reads as part of a sentence
    refers = move.question is not None and bool(re.match(r"\s*(?:earlier )?you (?:mentioned|said|talked about)\b", move.question.text, re.I))
    if refers:
        hook = ""  # the question itself refers back to the candidate: a second reference in front of it would stack two
    if hook and move.type == "probe" and move.question is not None and ":p" not in move.question.id:
        # a blueprint probe is a complete question: "Staying with X." in front of it is only honest when the probe is about X
        overlap = {w for w in re.findall(r"[a-z0-9]{4,}", hook.lower())} & {w for w in re.findall(r"[a-z0-9]{4,}", move.question.text.lower())}
        if not overlap:
            hook = ""
    summ = _second_person(u.summary) if (u is not None and not refers and move.type in ("acknowledge_and_advance", "transition")) else ""
    ack = move.ack
    tpl = ""
    if ack == "none":
        return ""
    vp = _is_verb_phrase(hook)
    if ack == "positive":
        if hook:
            tpl = pb.pick("hook_vp_positive" if vp else "hook_positive", memory, *key, style=st, locale=lc)
        if not tpl:
            tpl = pb.pick("positive_open", memory, *key, style=st, locale=lc)
    elif ack == "encouraging":
        advancing = move.type in ("acknowledge_and_advance", "transition") or (move.type == "ask" and move.advance)
        weak = "weak" in (move.reason or "") or (move.reason or "").startswith(("refusal", "partial_answer"))
        # a weak answer is never told it was "a good start" or "on the right track"
        tpl = (pb.pick("encourage_advance", memory, *key, style=st, locale=lc) if advancing else "") or \
            (pb.pick("encourage_weak", memory, *key, style=st, locale=lc) if weak else pb.pick("encourage_open", memory, *key, style=st, locale=lc))
    else:
        if summ and pb.seed_int(*key, "s") % 2 == 0:
            tpl = pb.pick("summary_ack", memory, *key, style=st, locale=lc)
        elif hook:
            tpl = pb.pick("hook_vp_neutral" if vp else ("hook_continue" if move.type in ("probe", "rephrase") else "hook_neutral"),
                          memory, *key, style=st, locale=lc)
        if not tpl:
            tpl = pb.pick("neutral_open", memory, *key, style=st, locale=lc)
    if not tpl:
        return ""
    slots.append(tpl)
    spoken = _spoken_numbers(hook)
    if tpl.startswith("{hook}"):
        spoken = spoken[:1].upper() + spoken[1:]
    out = tpl.replace("{hook}", spoken).replace("{sum}", summ)
    if "{" in out or ("  " in out):
        return ""
    if ("{hook}" in tpl and not hook) or ("{sum}" in tpl and not summ):
        return ""
    if "{hook}" in tpl:
        memory.used_phrases.append(used_key)
    return out


def _fit(lead: str, rest: list[str], limit: int = MAX_WORDS) -> str:
    """Join lead + rest, dropping the lead (then trailing rest parts) until <= limit words."""
    parts = [lead] + rest if lead else list(rest)
    parts = [p for p in parts if p]
    while len(parts) > 1 and _words(" ".join(parts)) > limit:
        if lead and parts[0] == lead:
            parts.pop(0)
            lead = ""
        else:
            parts.pop()
    return " ".join(parts)


def _rule_text(move: Move, memory: Memory, persona: Persona, u: Understanding | None, seed: object, slots: list[str]) -> tuple[str, bool]:
    st, lc = persona.style, persona.locale
    key = (seed, memory.turns, move.type)
    q = move.question
    qtext = _one_question(q.text) if q is not None else ""
    t = move.type
    reason = move.reason or ""
    expects_q = False

    def pk(slot: str, *extra: object) -> str:
        v = pb.pick(slot, memory, *key, *extra, style=st, locale=lc)
        if v:
            slots.append(v)
        return v

    if t in ("ask", "probe", "rephrase", "acknowledge_and_advance", "transition") and q is not None:
        expects_q = True
        rest: list[str] = []
        if t == "ask" and reason.startswith("opening") and memory.turns == 0:
            intro = pk("open_intro")
            lead = intro.replace("{name}", persona.name).replace("{company}", persona.company) if intro else ""
            return _fit(lead, [qtext]), expects_q
        lead = _lead(move, memory, persona, u, seed, slots)
        if t == "rephrase" and not lead:
            lead = pk("rephrase_lead")
        elif t == "rephrase":
            pass
        elif t == "probe" and not lead and move.ack != "none":
            lead = pk("probe_lead")
        elif t in ("transition", "acknowledge_and_advance") and len(lead.split()) <= 3 and pb.seed_int(*key, "t") % 2 == 0:
            # a reaction of more than a word or two already hands over to the next question; two stacked fillers sound mechanical
            tr = pk("transition")
            rest.append(tr) if tr else None
        if lead:
            lead = _sentence(lead)
        rest.append(qtext)
        return _fit(lead, rest), expects_q

    if t in ("acknowledge_and_advance", "transition") and q is None:
        if move.stage_after == "candidate_questions":
            invite = pk("cq_invite")
            return invite or "That covers what I wanted to ask. What questions do you have for me?", True
        lead = _lead(move, memory, persona, u, seed, slots)
        return _fit(_sentence(lead) if lead else "", [pk("transition")]) or "Okay, let's continue.", False

    if t == "clarify" and q is not None:
        lead = pk("clarify_lead")
        go = pk("go_ahead")
        return _fit(_sentence(lead) if lead else "", [_sentence(qtext), go] if go else [_sentence(qtext)], limit=MAX_WORDS), False

    if t == "repeat" and q is not None:
        lead = pk("repeat_lead")
        return _fit(lead, [qtext]), True

    if t == "redirect" and q is not None:
        if "injection" in reason:
            first = pk("injection")
        elif reason.startswith("smalltalk"):
            first = pk("smalltalk")
        else:
            first = pk("off_topic")
        # the injection line already says it will carry on: a second opener after it sounds mechanical
        back = "" if "injection" in reason else pk("redirect_back")
        return _fit(first, [qtext] if not back else [back, qtext]) if _words(" ".join([first, back, qtext])) <= MAX_WORDS \
            else _fit(first, [qtext]), True

    if t == "answer_candidate_question" and q is not None:
        lead = "" if q.kind == "cq_answer" else pk("meta_lead")  # the plan's own answers already open with an acknowledgement
        ret = next((p for p in q.probes if p.get("when") == "return" and p.get("text")), None)
        body = [_sentence(qtext)]
        text = _fit(_sentence(lead) if lead else "", body)
        if ret and _words(text) + _words(ret["text"]) + 2 <= MAX_WORDS:
            back = pk("redirect_back")
            text = " ".join(x for x in (text, _sentence(back) if back else "", _one_question(ret["text"])) if x)
            return text, True
        return text, False

    if t == "hold" and reason == "unclear_audio":
        return pk("unclear_audio") or "Sorry, I didn't catch that. Could you say it again?", True
    if t in ("hold", "encourage"):
        # both draw from the union so a long session of silences does not exhaust one pool (hold first for "hold")
        order = ("hold", "encourage") if t == "hold" else ("encourage", "hold")
        for slot in order:
            v = pk(slot)
            if v:
                return v, False
        return pk("backchannel") or "Mm-hm.", False
    if t == "close":
        return pk("close") or "Thanks for your time today. You'll hear about next steps from the recruiting team.", False
    # defensive fallback: never emit nothing
    return (qtext or "Let's continue."), bool(qtext.endswith("?"))


def realise(move: Move, memory: Memory, persona: Persona | None, understanding: Understanding | None, seed: object = 0,
            *, llm=None, llm_config=None) -> Utterance:
    persona = persona or Persona()
    slots: list[str] = []
    text, expects_q = _rule_text(move, memory, persona, understanding, seed, slots)
    text = _clean(text)
    if _words(text) > MAX_WORDS:  # last resort: keep whole sentences within budget, question last
        sents = chunk(text)
        keep: list[str] = []
        for s in reversed(sents):
            if _words(" ".join([s] + keep)) <= MAX_WORDS:
                keep.insert(0, s)
        text = " ".join(keep) or " ".join(text.split()[:MAX_WORDS])
    source = "rules"
    try:
        new = llm_pkg.rewrite_text(move=move, draft=text, persona=persona, understanding=understanding, style=persona.style,
                                   locale=persona.locale, provider=llm, config=llm_config, expects_question=expects_q and "?" in text,
                                   session_key=seed, used=memory.used_phrases,
                                   question_spoken=_one_question(move.question.text) if move.question is not None else "")
    except Exception:  # noqa: BLE001 - the LLM layer must never break the interview
        new = None
    if new:
        text, source = new, "llm"
    wc = _words(text)
    back = ""
    if understanding is not None and (understanding.word_count or 0) >= 40 and move.type not in ("close", "hold", "encourage"):
        back = pb.pick("backchannel", memory, seed, memory.turns, "bc", style=persona.style, locale=persona.locale)
    elif move.type == "hold":
        back = pb.pick("backchannel", memory, seed, memory.turns, "bc", style=persona.style, locale=persona.locale)
    return Utterance(text=text, chunks=chunk(text), pause_ms_before=_pause(move, memory, understanding, seed), backchannel=back,
                     source=source, meta={"move": move.type, "slots": slots, "words": wc, "question_marks": text.count("?")})
