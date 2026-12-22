"""Optional FREE LLM wording layer for interview v2 (OFF unless ``INTERVIEW_LLM_PROVIDER`` is set).

Providers: ``ollama`` (recommended; self-hosted open weights on localhost / your own server) and ``openai_compat`` (any
OpenAI-compatible server you point it at).  No paid API is shipped, defaulted or recommended.  Full guide: docs/ops/INTERVIEW_FREE_LLM.md.

PRIVACY: with a LOCAL endpoint (default) nothing leaves your infrastructure.  If you point ``INTERVIEW_LLM_BASE_URL`` at a hosted free tier,
candidate text goes to that third party (which may log or train on it): that is an owner/legal decision and the latest answer is only
sent there when ``INTERVIEW_LLM_SEND_TRANSCRIPT=1``.

Role: WORDING ONLY.  The model receives the rule-decided Move and faithful facts and returns one spoken line.  It never scores, never
changes the Move type, never sees the rubric or expected answers.  Output is parsed strictly and post-checked (``guard.violations``).
On timeout, error, busy model, open circuit breaker or any violation the rule utterance is used unchanged and instantly.

Env: INTERVIEW_LLM_PROVIDER (ollama | openai_compat; unset = off), INTERVIEW_LLM_BASE_URL, INTERVIEW_LLM_MODEL, INTERVIEW_LLM_TIMEOUT
(default 8s, max 20s), INTERVIEW_LLM_MAX_CONCURRENCY (default 2), INTERVIEW_LLM_BREAKER_FAILURES (default 3 per session),
INTERVIEW_LLM_SEND_TRANSCRIPT (default 1 only when the endpoint is local), INTERVIEW_LLM_SUMMARY=1, INTERVIEW_LLM_API_KEY (hosted only).
"""

from __future__ import annotations

import importlib
import logging

from . import guard
from .base import (STATS, LLMConfig, LLMError, LLMProvider, acquire_slot, call_with_deadline, global_breaker, release_slot,
                   reset_state, session_breaker)
from .fake import FakeProvider

log = logging.getLogger(__name__)

__all__ = ["STATS", "FakeProvider", "LLMConfig", "LLMError", "LLMProvider", "complete_guarded", "get_provider", "reset_state",
           "rewrite_text"]


def get_provider(config: LLMConfig | None = None) -> LLMProvider | None:
    """Provider for the configured env, or None when off / misconfigured (never raises)."""
    cfg = config or LLMConfig.from_env()
    if not cfg.enabled:
        return None
    try:
        # both presets share one stdlib-HTTP adapter (no vendor SDK is ever imported)
        if cfg.provider in ("ollama", "openai_compat"):
            return importlib.import_module(f"{__package__}.openai_compat").OpenAICompatProvider(cfg)
    except LLMError as exc:
        log.warning("interview llm disabled: %s", exc)
        return None
    log.warning("interview llm disabled: unknown provider")
    return None


def complete_guarded(prov: LLMProvider, cfg: LLMConfig, system: str, user: str, session_key: object = "") -> str | None:
    """One bounded model call: breakers, concurrency cap, hard deadline.  Returns raw text or None (never raises)."""
    sb = session_breaker(session_key, cfg.breaker_failures) if session_key != "" else None
    gb = global_breaker()
    if gb.open or (sb is not None and sb.open):
        STATS["breaker"] += 1
        return None
    if not acquire_slot(cfg.max_concurrency):
        STATS["busy"] += 1
        return None
    STATS["calls"] += 1
    try:
        raw = call_with_deadline(lambda: prov.complete(system, user, cfg.timeout), cfg.timeout)
    except LLMError as exc:
        STATS["timeouts" if str(exc) == "timeout" else "errors"] += 1
        log.info("interview llm fallback: %s", exc)
        gb.fail()
        if sb is not None:
            sb.fail()
        return None
    except Exception as exc:  # noqa: BLE001
        STATS["errors"] += 1
        log.info("interview llm fallback: %s", type(exc).__name__)
        gb.fail()
        if sb is not None:
            sb.fail()
        return None
    finally:
        release_slot(cfg.max_concurrency)
    gb.ok()
    return raw


LEAD_MOVES = ("ask", "probe", "acknowledge_and_advance", "transition")


def rewrite_text(*, move, draft: str, persona, understanding, style: str, locale: str, provider: LLMProvider | None = None,
                 config: LLMConfig | None = None, expects_question: bool = False, session_key: object = "",
                 question_spoken: str = "", used: list[str] | None = None) -> str | None:
    """Natural spoken turn for ``draft`` or None (caller keeps the rule utterance).  Never raises.

    The model writes ONLY the short reaction in front of the planned question; the rule question is appended verbatim, so it cannot be
    dropped, doubled or altered.  Scripted / safety-critical moves (clarify, repeat, redirect, hold, close, candidate-question answers,
    the opening intro) are never sent to a model.
    """
    cfg = config or LLMConfig.from_env()
    if not cfg.enabled and provider is None:
        return None
    q = move.question
    qs = (question_spoken or (q.text if q is not None else "")).strip()
    if move.type not in LEAD_MOVES or q is None or not qs or not draft.endswith(qs) or (move.reason or "").startswith("opening"):
        return None
    draft_lead = draft[: len(draft) - len(qs)].strip()
    if not draft_lead and move.ack == "none":
        return None
    prov = provider or get_provider(cfg)
    if prov is None:
        return None
    summary = (understanding.summary if understanding is not None else "") or ""
    transcript = (understanding.text if (understanding is not None and cfg.send_transcript) else "")
    user = guard.build_user_prompt(move_type=move.type, ack=move.ack, style=style, locale=locale,
                                   persona_name=getattr(persona, "name", ""), draft=draft_lead, question_text=qs, hook=move.hook,
                                   summary=summary, transcript=transcript)
    raw = complete_guarded(prov, cfg, guard.SYSTEM_PROMPT, user, session_key)
    if raw is None:
        STATS["fallback"] += 1
        return None
    lead = guard.parse_output(raw)
    if lead is None:
        log.info("interview llm fallback: malformed output")
        STATS["fallback"] += 1
        return None
    bad = guard.lead_violations(lead, draft_lead=draft_lead, question=qs, rubric=q.rubric, hook=move.hook or "", summary=summary,
                                transcript=transcript, ack=move.ack, used=used)
    if bad:
        log.info("interview llm fallback: violations=%s", ",".join(b.split(":")[0] for b in bad))
        STATS["violations"] += 1
        STATS["fallback"] += 1
        return None
    text = f"{lead.rstrip()} {qs}"
    if len(text.split()) > guard.MAX_WORDS:
        STATS["violations"] += 1
        STATS["fallback"] += 1
        return None
    STATS["used"] += 1
    if used is not None:
        used.extend("llm:" + n for n in guard.norm_sentences(lead))
    return text
