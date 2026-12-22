"""Run simulated candidates through V2Session (pure Python, no DB, no network) and collect transcripts + metrics."""

from __future__ import annotations

from typing import Any

from .. import plan as plan_mod
from ..blueprints import BLUEPRINTS
from ..session import V2Session, default_persona
from . import metrics as M
from .candidates import CORE_PERSONAS, PERSONAS, Turn, base_of, probe_index

ROUND_KINDS = tuple(BLUEPRINTS)
SPEAK_SECONDS_PER_WORD = 0.38
THINK_SECONDS = 2.0

DEFAULT_PROFILE = {
    "years_experience": 8, "primary_technology_name": "Kubernetes", "target_role": "SRE",
    "secondary_technologies": ["Terraform", "AWS"], "candidate_name": "Ravi Kumar", "current_company": "",
}


def _rubric_names(sess: V2Session) -> list[str]:
    q = plan_mod.current_question(sess.plan)
    if q is None:
        return []
    sig = q.rubric.get("signals") or {}
    return list(sig.keys()) if isinstance(sig, dict) else [str(s) for s in sig]


def _turn_from(res, sess: V2Session, turn_no: int) -> Turn:
    base = plan_mod.current_question(sess.plan)
    pending = res.pending
    qid = pending.id if pending is not None else (base.id if base else "")
    return Turn(utterance=res.utterance.text, qid=qid, base_id=base_of(base.id if base else qid), kind=base.kind if base else "",
                topic=base.topic if base else "", stage=res.stage, move=res.kind_of_turn if res.kind_of_turn != "ask" or res.new_question else "ask",
                question_text=pending.text if pending is not None else "", turn=turn_no, probe_n=probe_index(qid))


def _iv_record(res, sess: V2Session, clock: float, duration_min: float) -> dict[str, Any]:
    text = res.utterance.text
    hook = (res.move.hook or "").strip()
    hooks = [hook] if hook and hook.lower() in text.lower() else []
    return {"speaker": "interviewer", "text": text, "move": res.move.type, "stage": res.stage, "hooks": hooks,
            "summary": res.answer_summary, "rubric_names": _rubric_names(sess), "ask_text": res.pending.text if res.pending else "",
            "new_question_kind": res.new_question.kind if res.new_question else "", "reply_text": res.reply_text,
            "question_text": res.question_text, "elapsed_fraction": round(clock / (duration_min * 60), 3), "words": len(text.split()),
            "chunks": list(res.utterance.chunks), "pause_ms": res.utterance.pause_ms_before, "backchannel": res.utterance.backchannel,
            "scored": res.scored, "intent": res.understanding.intent if res.understanding else "",
            "ack": res.move.ack, "reason": res.move.reason}


def run_v2(kind: str, persona: str, *, seed: int = 1, duration: int = 30, profile: dict | None = None, max_turns: int = 120,
           persona_name: str = "Priya", style: str = "warm", time_scale: float = 1.0) -> dict[str, Any]:
    """``time_scale`` stretches the simulated clock (a slow, thoughtful human is several times slower than the word-count clock)."""
    cand = PERSONAS[persona](seed)
    prof = {**DEFAULT_PROFILE, "experience_level": cand.level, "duration_minutes": duration, **(profile or {})}
    sess = V2Session.new(kind, prof, default_persona(kind, persona_name, style), seed=f"{kind}-{persona}-{seed}")
    transcript: list[dict[str, Any]] = []
    clock = 0.0
    res = sess.start()
    clock += len(res.utterance.text.split()) * SPEAK_SECONDS_PER_WORD * time_scale
    transcript.append(_iv_record(res, sess, clock, duration))
    turn_no = 0
    while not res.done and turn_no < max_turns:
        turn_no += 1
        t = _turn_from(res, sess, turn_no)
        rep = cand.respond(t)
        clock += (THINK_SECONDS + len(rep.text.split()) * rep.pace) * time_scale
        ask_text = res.pending.text if res.pending else ""
        transcript.append({"speaker": "candidate", "text": rep.text, "label": rep.label, "norm": "", "ask_text": ask_text,
                           "elapsed_fraction": round(clock / (duration * 60), 3)})
        res = sess.step(rep.text, {"elapsed_fraction": clock / (duration * 60), **rep.meta})
        if res.understanding is not None:
            transcript[-1]["norm"] = res.understanding.text
            transcript[-1]["intent"] = res.understanding.intent
        clock += (res.utterance.pause_ms_before / 1000.0 + len(res.utterance.text.split()) * SPEAK_SECONDS_PER_WORD) * time_scale
        transcript.append(_iv_record(res, sess, clock, duration))
    m = M.session_metrics(transcript, duration_min=duration)
    m["completed"] = bool(res.done)
    m["elapsed_fraction_end"] = round(clock / (duration * 60), 3)
    m["turns"] = turn_no
    m["core_asked"] = sess.plan.get("core_asked", 0)
    m["time_budget"] = plan_mod.time_budget(sess.plan)
    return {"kind": kind, "persona": persona, "seed": seed, "duration": duration, "transcript": transcript, "metrics": m, "session": sess}


def run_suite(kinds=ROUND_KINDS, personas=CORE_PERSONAS, *, seed: int = 1, duration: int = 30) -> list[dict[str, Any]]:
    return [run_v2(k, p, seed=seed, duration=duration) for k in kinds for p in personas]


def summarise(runs: list[dict[str, Any]]) -> dict[str, Any]:
    out = M.aggregate([r["metrics"] for r in runs])
    out["completed_rate"] = round(sum(1 for r in runs if r["metrics"]["completed"]) / max(1, len(runs)), 3)
    out["max_elapsed_fraction_end"] = max((r["metrics"]["elapsed_fraction_end"] for r in runs), default=0.0)
    return out


def by_kind(runs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {k: summarise([r for r in runs if r["kind"] == k]) for k in sorted({r["kind"] for r in runs})}


def by_persona(runs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {p: summarise([r for r in runs if r["persona"] == p]) for p in sorted({r["persona"] for r in runs})}
