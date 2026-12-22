"""Optional verified LLM summary of one candidate answer (OFF unless INTERVIEW_LLM_PROVIDER and INTERVIEW_LLM_SUMMARY=1).

The rule-based ``Understanding.summary`` stays the default and the fallback.  A model summary is used only if EVERY number, name and
content word in it is found in the candidate's own answer (``guard.summary_violations``); otherwise ``None`` and the rule summary stays.
It never changes scoring, intent, claims or the move: it is display / phrasing material only.  Not called by default from the session;
the hook point is ``refine_summary(u)`` after ``understanding.analyse``.
"""

from __future__ import annotations

import logging

from . import llm as llm_pkg
from .llm import guard

log = logging.getLogger(__name__)


def llm_summary(text: str, *, provider=None, config=None, session_key: object = "") -> str | None:
    cfg = config or llm_pkg.LLMConfig.from_env()
    prov = provider or llm_pkg.get_provider(cfg)
    if prov is None or not text or len(text.split()) < 6:
        return None
    raw = llm_pkg.complete_guarded(prov, cfg, guard.SUMMARY_PROMPT, guard.build_summary_prompt(text), session_key)
    s = guard.parse_output(raw) if raw else None
    if not s:
        return None
    s = s.rstrip(".") + "."
    bad = guard.summary_violations(s, text)
    if bad:
        log.info("interview llm summary rejected: %s", ",".join(b.split(":")[0] for b in bad))
        return None
    return s


def refine_summary(u, *, provider=None, config=None, session_key: object = ""):
    """Replace ``u.summary`` with a verified model summary when enabled; returns ``u`` (mutated) either way."""
    cfg = config or llm_pkg.LLMConfig.from_env()
    if not (cfg.enabled and cfg.summary) or u is None or u.intent not in ("answer", "partial_answer"):
        return u
    s = llm_summary(u.text, provider=provider, config=cfg, session_key=session_key)
    if s:
        u.summary = s
    return u
