"""V2Session: the pure orchestration layer of the v2 interviewer (no Django, no I/O, JSON round-trippable).

One candidate turn runs the pipeline::

    analyse -> memory.update -> policy.decide -> (commit next question) -> plan.advance -> phrasing.realise

State is ``plan`` (dict, see ``plan.py``) + ``Memory`` + ``Persona`` + a small ``state`` dict, all plain JSON via ``to_dict`` /
``from_dict`` (the adapter stores it in ``round.metadata['v2']``).

Conventions this layer owns (the modules never see each other directly):

* ``plan['current']`` is always the BASE question of the thread (it carries the private rubric).  Probes, rephrases, clarifications,
  repeats and redirects are *moves on the base question*; ``state['pending']`` is the question text last spoken to the candidate.
* Deciding never consumes a question: the policy only PEEKS (``plan.peek_next_question``); this layer commits with
  ``plan.next_question`` after the move is final, and asserts the committed question is the peeked one.
* Ids of probe / clarify / repeat / meta / restated questions are appended to ``memory.asked_ids`` (the policy counts them to cap
  probes and to escalate repeats); ``memory`` is mutated by ``decide`` (gaps, phrases) and ``realise`` (used phrases) and is the one
  object that is persisted afterwards.
* A probe answer is judged against the base rubric but never *below* what the candidate already showed on that thread
  (``state['carry']``): a strong first answer followed by a short reply to an escalation probe is not a weak answer.
* ``plan.update_clock`` is fed the elapsed fraction (``meta['elapsed_fraction']``) every turn, so timing trims the core, never the
  candidate-questions slot or the close.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from . import memory as memory_mod
from . import phrasing, plan as plan_mod, policy, understanding as und
from .types import (
    Memory,
    Move,
    Persona,
    Question,
    Understanding,
    Utterance,
    memory_from_dict,
    question_from_dict,
    to_dict,
)

SESSION_VERSION = 1
SCORABLE_INTENTS = ("answer", "partial_answer", "refusal")
UNSCORED_KINDS = ("greeting", "agenda", "candidate_questions", "closing")
_OPENING_CONTROL = ("clarify_request", "repeat_request", "meta_question", "thinking_aloud", "silence", "injection_attempt")
_ROLE_TITLES = {
    "recruiter_screen": "Talent Partner", "hiring_manager": "Engineering Manager", "technical_deep_dive": "Senior Engineer",
    "system_design": "Staff Engineer", "behavioural": "Engineering Manager", "bar_raiser": "Bar Raiser",
    "customer_discovery": "Solutions Lead", "decomposition": "Staff Engineer",
}
_MAX_HISTORY = 6
MAX_THREAD_TURNS = 8


def default_persona(kind: str, name: str = "", style: str = "warm", company: str = "FixitLab") -> Persona:
    return Persona(name=(name or "Priya").strip()[:40] or "Priya", role_title=_ROLE_TITLES.get(kind, "Engineering Manager"),
                   company=company, style=style if style in ("warm", "direct", "formal", "casual") else "warm")


def split_reply_question(text: str, question_text: str) -> tuple[str, str]:
    """Split a spoken utterance into ``(reply, question)`` at the final question sentence ('' question when there is none)."""
    t = (text or "").strip()
    if not question_text:
        return t, ""
    qc = phrasing._one_question(question_text)  # noqa: SLF001 - the exact string phrasing appended
    if qc and t.endswith(qc):
        return t[: -len(qc)].strip(), qc
    sents = [s for s in re.split(r"(?<=[.?!])\s+", t) if s]
    if sents and sents[-1].endswith("?"):
        return " ".join(sents[:-1]).strip(), sents[-1]
    return t, ""


@dataclass
class StepResult:
    utterance: Utterance
    move: Move
    understanding: Understanding | None
    pending: Question | None            # what the candidate is now expected to answer (None once the round is closed)
    base: Question | None               # the question this turn answered (carries the rubric); None for the opening
    new_question: Question | None       # a new plan question was committed this turn (the turn "advanced")
    scored: bool                        # the candidate turn was an answer that should be scored
    stage: str
    done: bool
    time_budget: dict = field(default_factory=dict)
    answer_summary: str = ""
    reply_text: str = ""                # utterance minus the committed question (== text when nothing was committed)
    question_text: str = ""             # the committed question as spoken ('' when the turn did not advance)
    kind_of_turn: str = ""              # move type, for logs/eval


class V2Session:
    def __init__(self, plan: dict, memory: Memory | None = None, persona: Persona | None = None, state: dict | None = None):
        self.plan = plan
        self.memory = memory or Memory()
        self.persona = persona or Persona(**{k: plan.get("persona", {}).get(k) for k in ("name", "role_title", "company", "style", "locale")
                                             if plan.get("persona", {}).get(k)})
        self.state = state or {"v": SESSION_VERSION, "turn": 0, "pending": None, "silence": 0, "carry": {}, "history": [],
                               "done": False, "started": False}

    # ── construction / persistence ───────────────────────────────────────────
    @classmethod
    def new(cls, kind: str, profile: dict | None = None, persona: Persona | None = None, seed: Any = 0) -> "V2Session":
        persona = persona or default_persona(kind)
        plan = plan_mod.start_plan(kind, profile or {}, persona, seed)
        return cls(plan, Memory(), persona)

    def to_dict(self) -> dict:
        return {"v": SESSION_VERSION, "plan": copy.deepcopy(self.plan), "memory": to_dict(self.memory), "persona": to_dict(self.persona),
                "state": copy.deepcopy(self.state)}

    @classmethod
    def from_dict(cls, d: dict) -> "V2Session":
        persona = Persona(**{k: v for k, v in (d.get("persona") or {}).items() if k in Persona.__dataclass_fields__})
        return cls(copy.deepcopy(d["plan"]), memory_from_dict(d.get("memory")), persona, copy.deepcopy(d.get("state")) or None)

    # ── views ─────────────────────────────────────────────────────────────────
    @property
    def kind(self) -> str:
        return self.plan["kind"]

    @property
    def stage(self) -> str:
        return self.plan["stage"]

    @property
    def done(self) -> bool:
        return bool(self.state.get("done"))

    def time_budget(self) -> dict:
        return plan_mod.time_budget(self.plan)

    def pending_question(self) -> Question | None:
        return question_from_dict(self.state.get("pending"))

    # ── helpers ───────────────────────────────────────────────────────────────
    def _tick(self, meta: dict) -> float:
        ef = meta.get("elapsed_fraction")
        if ef is not None:
            plan_mod.update_clock(self.plan, ef)
        return float(self.plan.get("elapsed_fraction", 0.0))

    def _remember_history(self, kind: str, text: str) -> None:
        h = self.state.setdefault("history", [])
        if text:
            h.append(text)
        del h[:-_MAX_HISTORY]

    def _persist_asked(self, q: Question | None) -> None:
        if q is not None and q.id and q.id not in self.memory.asked_ids:
            self.memory.asked_ids.append(q.id)

    def _result(self, utt: Utterance, move: Move, u: Understanding | None, base: Question | None, new_q: Question | None,
                scored: bool) -> StepResult:
        self.state["done"] = self.plan["stage"] == "done" or move.type == "close"
        pending = None if self.state["done"] else self.pending_question()
        if new_q is not None:
            reply, qtext = split_reply_question(utt.text, new_q.text)
        else:
            reply, qtext = utt.text, ""
        summary = ""
        if u is not None and u.intent in ("answer", "partial_answer") and u.summary and base is not None \
                and base.kind not in UNSCORED_KINDS and self.plan["stage"] in ("warmup", "core"):
            summary = u.summary
        return StepResult(utterance=utt, move=move, understanding=u, pending=pending, base=base, new_question=new_q, scored=scored,
                          stage=self.plan["stage"], done=self.state["done"], time_budget=self.time_budget(), answer_summary=summary,
                          reply_text=reply, question_text=qtext, kind_of_turn=move.type)

    def _plain_utterance(self, text: str, pause: int = 600) -> Utterance:
        return Utterance(text=text, chunks=phrasing.chunk(text), pause_ms_before=pause, source="rules",
                         meta={"move": "ask", "words": len(text.split()), "question_marks": text.count("?")})

    # ── start ─────────────────────────────────────────────────────────────────
    def start(self) -> StepResult:
        if self.state.get("started"):
            q = self.pending_question()
            u = Utterance(text=q.text if q else "", chunks=phrasing.chunk(q.text) if q else [], pause_ms_before=400)
            return self._result(u, Move(type="ask", question=q, reason="resume"), None, None, None, False)
        self.state["started"] = True
        plan_mod.update_clock(self.plan, 0.0)
        q = plan_mod.next_question(self.plan, self.memory, None, 0.0)
        self.state["pending"] = to_dict(q) if q else None
        move = Move(type="ask", question=q, reason="opening / first question", ack="none", stage_after="opening")
        self._persist_asked(q)
        utt = self._plain_utterance(q.text if q else "Welcome.", pause=500)
        return self._result(utt, move, None, None, q, False)

    # ── one candidate turn ───────────────────────────────────────────────────
    def step(self, text: str | None, meta: dict | None = None) -> StepResult:
        meta = dict(meta or {})
        st = self.state
        if not st.get("started"):
            self.start()
        if self.done:
            closing = Utterance(text="That's the end of our session, thanks again. Take care.", chunks=["That's the end of our session, thanks again.", "Take care."],
                                pause_ms_before=400, meta={"move": "close", "words": 11, "question_marks": 0})
            return self._result(closing, Move(type="close", reason="already closed", advance=True, stage_after="done"), None, None, None, False)
        elapsed = self._tick(meta)
        base = plan_mod.current_question(self.plan)
        pending = self.pending_question() or base
        raw = text if isinstance(text, str) else ""
        stage = self.plan["stage"]

        if meta.get("unclear_audio"):
            return self._unclear(raw, base, pending)

        conf = meta.get("stt_confidence")
        history = list(st.get("history", []))[-4:]
        if meta.get("force") == "skip":
            u = Understanding(intent="skip_request", text=raw.strip(), word_count=len(raw.split()))
        else:
            u = und.analyse(raw, base, self.memory, 1.0 if conf is None else conf, history)
            u = self._reconcile_input_type(u, meta)
            u = self._carry(u, base, pending)

        # termination guarantee: no thread (one plan question with its probes, clarifications and redirects) lasts more than
        # MAX_THREAD_TURNS candidate turns; the next one is read as "move on" and the question is dropped
        thread = st.setdefault("thread", {"id": "", "n": 0})
        if base is not None and thread.get("id") == base.id:
            thread["n"] = int(thread.get("n", 0)) + 1
        else:
            thread["id"], thread["n"] = (base.id if base is not None else ""), 1
        if thread["n"] > MAX_THREAD_TURNS and u.intent not in ("silence", "thinking_aloud") and stage != "candidate_questions":
            u = Understanding(intent="skip_request", text=u.text, word_count=u.word_count, confidence=u.confidence)

        st["turn"] = int(st.get("turn", 0)) + 1
        self.memory = memory_mod.update(self.memory, u, pending, st["turn"])
        if u.intent in ("silence",):
            st["silence"] = int(st.get("silence", 0)) + 1
        elif u.intent != "thinking_aloud":
            st["silence"] = 0
        self.plan["silence_count"] = st["silence"]
        self.plan["cq_count"] = self.plan.get("cq_answered", 0)

        scored = u.intent in SCORABLE_INTENTS and base is not None and base.kind not in UNSCORED_KINDS and stage in ("warmup", "core")
        if u.intent in ("answer", "partial_answer") and "injection" not in u.flags:
            self._remember_carry(u, base, pending)

        # ---- decide -----------------------------------------------------------
        if stage == "candidate_questions" and elapsed >= 1.1 and u.intent != "clarify_request":
            move = Move(type="close", reason="over time in candidate questions: close", advance=True, stage_after="closing")
        elif stage == "opening" and u.intent not in _OPENING_CONTROL:
            nxt = plan_mod.peek_next_question(self.plan, self.memory, u, elapsed)
            move = Move(type="ask", question=nxt, reason="greeting accepted: next opening question", ack="none", advance=True,
                        stage_after="opening")
        elif stage == "opening":
            # control intents at the greeting (repeat, clarify, ...): answer them like in the core, then return to the greeting
            move = policy.decide({**self.plan, "stage": "core"}, base, u, self.memory, elapsed)
            if move.advance and move.question is not None and move.type in ("acknowledge_and_advance", "transition"):
                # the policy peeked as if in the core, which skips the warm-up: the next question is the one the real plan holds
                move.question = plan_mod.peek_next_question(self.plan, self.memory, u, elapsed)
        else:
            move = policy.decide(self.plan, base, u, self.memory, elapsed)

        new_q = self._apply(move, u, base, elapsed)
        realised = phrasing.realise(move, self.memory, self.persona, u, self.plan.get("seed", 0))
        realised = self._maybe_invite_more(move, realised, stage)

        # ---- pending bookkeeping ------------------------------------------------
        if move.type in ("probe", "rephrase") and move.question is not None:
            st["pending"] = to_dict(move.question)
        elif new_q is not None:
            st["pending"] = to_dict(new_q)
        elif move.type == "close":
            st["pending"] = None
        self._remember_history("candidate", u.text)
        self._remember_history("interviewer", realised.text)
        return self._result(realised, move, u, base, new_q, scored)

    # ── pieces of step ───────────────────────────────────────────────────────
    def _unclear(self, raw: str, base: Question | None, pending: Question | None) -> StepResult:
        """Bad audio: ask to repeat, do not judge, do not touch memory."""
        move = Move(type="hold", reason="unclear_audio", ack="none", stage_after=self.plan["stage"])
        u = Understanding(intent="silence", text=raw.strip(), word_count=len(raw.split()), confidence=0.0, flags=["unclear_audio"])
        realised = phrasing.realise(move, self.memory, self.persona, None, self.plan.get("seed", 0))
        return self._result(realised, move, u, base, None, False)

    @staticmethod
    def _reconcile_input_type(u: Understanding, meta: dict) -> Understanding:
        """The UI says the candidate is ASKING (``input_type == 'question'``) but the text read like an answer: treat it as a clarification."""
        if meta.get("input_type") == "question" and u.intent in ("answer", "partial_answer") and u.word_count <= 40 and not u.flags:
            u.intent = "clarify_request"
            u.claims = [{"kind": "ambiguity", "value": "", "span": u.text}]
            u.correctness = None
            u.signals_hit, u.signals_missing, u.summary = [], [], ""
        return u

    def _carry(self, u: Understanding, base: Question | None, pending: Question | None) -> Understanding:
        """Answering a probe: never rate the thread below what the candidate already showed on it."""
        if base is None or pending is None or pending.id == base.id or u.intent not in ("answer", "partial_answer"):
            return u
        if set(u.flags) & {"injection", "keyword_stuffing", "question_echo", "copy_paste"}:
            return u
        prev = self.state.get("carry", {}).get(base.id)
        if not prev:
            return u
        if prev.get("correctness") is not None:
            u.correctness = max(u.correctness if u.correctness is not None else 0.0, float(prev["correctness"]))
        u.depth = max(u.depth, float(prev.get("depth", 0.0)))
        u.specificity = max(u.specificity, float(prev.get("specificity", 0.0)))
        hit = list(dict.fromkeys(list(prev.get("hits", [])) + list(u.signals_hit)))
        u.signals_hit = hit
        u.signals_missing = [m for m in u.signals_missing if m not in hit]
        return u

    def _remember_carry(self, u: Understanding, base: Question | None, pending: Question | None) -> None:
        if base is None:
            return
        carry = self.state.setdefault("carry", {})
        prev = carry.get(base.id) or {}
        carry[base.id] = {
            "correctness": u.correctness if u.correctness is not None else prev.get("correctness"),
            "depth": max(u.depth, float(prev.get("depth", 0.0))),
            "specificity": max(u.specificity, float(prev.get("specificity", 0.0))),
            "hits": list(dict.fromkeys(list(prev.get("hits", [])) + list(u.signals_hit))),
        }

    def _apply(self, move: Move, u: Understanding, base: Question | None, elapsed: float) -> Question | None:
        """Make the move real: commit the next plan question, persist ids, update the plan.  Returns the committed question."""
        committed: Question | None = None
        stage = self.plan["stage"]
        if move.type == "answer_candidate_question" and stage != "candidate_questions" and move.question is not None \
                and re.search(r"\bhow long\b|how many minutes|how much time|duration|how much longer", u.text, re.I):
            # the length of the round is a fact the plan has: say it instead of a generic non-answer
            move.question = Question(id=move.question.id, kind="meta_answer", topic=move.question.topic, probes=move.question.probes,
                                     text=f"We have about {int(self.plan.get('duration_min', 30))} minutes in total, and I'll keep an eye on the clock.")
        if move.type == "answer_candidate_question" and stage == "candidate_questions" and move.question is not None:
            # a real candidate question: the plan's topic-aware, never-specific answer beats the generic pool
            ans = plan_mod.answer_candidate_question(self.plan, u.text, self.persona)
            move.question = Question(id=move.question.id, text=ans["text"], kind="cq_answer", topic=ans["topic"])
        if move.advance and move.type in ("acknowledge_and_advance", "transition", "ask"):
            peeked = move.question
            committed = plan_mod.next_question(self.plan, self.memory, u, elapsed)
            if committed is None:
                move = self._into_close(move)
                move.type = "close"
            else:
                if peeked is not None and move.type != "ask" and committed.id != peeked.id:  # pragma: no cover - guarded by tests
                    raise AssertionError(f"peeked {peeked.id} but committed {committed.id}")
                move.question = committed
                if move.type == "transition" or committed.kind in ("candidate_questions", "closing"):
                    move.type = "ask"
                    move.ack = move.ack if move.ack != "positive" else "neutral"
        if move.type == "answer_candidate_question" and stage != "candidate_questions":
            pass  # a process/meta question in the core: the plan's candidate-question counter is for the dedicated slot only
        else:
            plan_mod.advance(self.plan, move)
        if move.type == "close":
            self.plan["stage"] = "done"
            self.plan["current"] = None
        if move.type in ("probe", "rephrase", "repeat", "clarify", "answer_candidate_question", "redirect"):
            self._persist_asked(move.question)
        # the advance() bookkeeping may have been bypassed for the plan's closing lines; keep the stage coherent
        return committed

    @staticmethod
    def _into_close(move: Move) -> Move:
        move.question = None
        move.advance = True
        move.stage_after = "done"
        return move

    def _maybe_invite_more(self, move: Move, utt: Utterance, stage_before: str) -> Utterance:
        """After answering a real candidate question, offer one more slot ("Anything else?") when the plan allows it and it fits."""
        if move.type != "answer_candidate_question" or stage_before != "candidate_questions" or self.plan["stage"] != "candidate_questions":
            return utt
        nxt = plan_mod.peek_next_question(self.plan, self.memory, None)
        if nxt is None or nxt.id != "cq.more":
            return utt
        if len(utt.text.split()) + len(nxt.text.split()) > phrasing.MAX_WORDS:
            return utt
        plan_mod.next_question(self.plan, self.memory, None)
        text = f"{utt.text} {nxt.text}"
        self.state["pending"] = to_dict(nxt)
        return Utterance(text=text, chunks=phrasing.chunk(text), pause_ms_before=utt.pause_ms_before, backchannel=utt.backchannel,
                         source=utt.source, meta={**utt.meta, "words": len(text.split()), "question_marks": text.count("?")})
