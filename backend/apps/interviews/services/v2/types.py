"""Contract between the v2 interview modules.  Pure data: no Django, no I/O, JSON-serialisable via ``to_dict``/``from_dict``.

Pipeline for one candidate turn::

    raw text --understanding.analyse--> Understanding
    (Understanding, Memory) --memory.update--> Memory      (running summary of what the candidate said)
    (Plan state, Understanding, Memory) --policy.decide--> Move
    (Move, Memory, Persona) --phrasing.realise--> Utterance  (rule-based; an LLM provider may replace the wording only)

Everything an interviewer says must be derivable from ``Move`` + ``Memory``: no module may invent facts about the
candidate, and no module may reveal a rubric/expected answer (``Question.rubric`` is private, never rendered).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

# ── round blueprints ──────────────────────────────────────────────────────────
ROUND_KINDS = ("recruiter_screen", "hiring_manager", "technical_deep_dive", "system_design", "behavioural", "bar_raiser",
               "customer_discovery", "decomposition")
# mapping onto the stored InterviewRound.round_type values (models.ROUND_TYPES) is done in the adapter, not here.

STAGES = ("opening", "warmup", "core", "candidate_questions", "closing", "done")

INTENTS = ("answer", "clarify_request", "repeat_request", "skip_request", "meta_question", "off_topic",
           "smalltalk", "thinking_aloud", "refusal", "partial_answer", "injection_attempt", "silence")

MOVES = ("ask", "probe", "clarify", "repeat", "rephrase", "acknowledge_and_advance", "redirect", "encourage",
         "answer_candidate_question", "transition", "close", "hold")


@dataclass
class Question:
    id: str
    text: str                       # what is said aloud (spoken style, <= 35 words)
    kind: str                       # one of ROUND_KINDS-specific categories, e.g. "intro", "star", "design_open", "debug"
    topic: str = ""                 # canonical topic key, e.g. "kubernetes", "leadership"
    difficulty: int = 2             # 1 junior .. 4 principal
    rubric: dict[str, Any] = field(default_factory=dict)      # PRIVATE: signals/keywords/anti-signals; never rendered
    probes: list[dict[str, Any]] = field(default_factory=list)  # follow-up tree: {when: <signal missing/present>, text, id}
    clarifications: dict[str, str] = field(default_factory=dict)  # canned scope clarifications keyed by ambiguity, e.g. "which cloud"


@dataclass
class Understanding:
    intent: str                                   # one of INTENTS
    text: str                                     # normalised transcript (STT repairs applied)
    summary: str = ""                             # <= 20 words, faithful third-person paraphrase ("Led the Kafka migration at ..., cut lag 40%")
    claims: list[dict[str, Any]] = field(default_factory=list)   # {kind: tech|project|metric|role|company|decision, value, span}; also
    #   kind ambiguity (clarify_request), meta_topic (meta_question), negation ('never used X') - consumers ignore kinds they do not know
    star: dict[str, bool] = field(default_factory=dict)          # situation/task/action/result present?
    signals_hit: list[str] = field(default_factory=list)         # rubric signals satisfied (by name)
    signals_missing: list[str] = field(default_factory=list)
    specificity: float = 0.0                      # 0..1 concrete detail (numbers, names, steps) vs generic
    depth: float = 0.0                            # 0..1 reasoning/trade-off depth
    correctness: float | None = None              # 0..1 vs rubric when the question has one, else None
    confidence: float = 1.0                       # STT/parse confidence
    tone: str = "neutral"                         # nervous|confident|hesitant|neutral|frustrated
    word_count: int = 0
    flags: list[str] = field(default_factory=list)  # injection, keyword_stuffing, question_echo, copy_paste, contradiction; informational: too_short, anti_signal


@dataclass
class Memory:
    """Running model of the candidate; persisted in round.metadata['v2']['memory'] as plain JSON."""
    facts: list[dict[str, Any]] = field(default_factory=list)       # {kind, value, turn, source_q}
    summary_points: list[str] = field(default_factory=list)         # one Understanding.summary per answered question
    topics_covered: list[str] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    open_threads: list[dict[str, Any]] = field(default_factory=list)  # {topic, hook, turn} interesting claims not yet probed
    contradictions: list[dict[str, Any]] = field(default_factory=list)
    asked_ids: list[str] = field(default_factory=list)
    used_phrases: list[str] = field(default_factory=list)          # for never repeating a stock phrase within a session
    clarifications_given: int = 0
    turns: int = 0


@dataclass
class Move:
    type: str                                     # one of MOVES
    question: Question | None = None              # for ask/probe/rephrase/transition
    reason: str = ""                              # debug/audit only
    hook: str = ""                                # a candidate fact (from Memory) the utterance should reference, if any
    ack: str = "neutral"                          # none|neutral|positive|encouraging  — sentiment of acknowledgement; "positive" only if earned
    advance: bool = False                         # moves the plan to the next question
    stage_after: str = "core"


@dataclass
class Utterance:
    text: str                                     # full spoken text (<= ~60 words; split into ``chunks`` for TTS)
    chunks: list[str] = field(default_factory=list)   # sentence-level TTS chunks, each <= 25 words
    pause_ms_before: int = 0                      # natural thinking delay before speaking
    backchannel: str = ""                         # optional short "mm-hm" style cue to play while candidate talks
    source: str = "rules"                         # rules|llm
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Persona:
    name: str = "Priya"
    role_title: str = "Engineering Manager"
    company: str = "FixitLab"
    style: str = "warm"                           # warm|direct|formal|casual
    locale: str = "en-IN"                         # drives phrasing register, not spelling


def to_dict(obj: Any) -> Any:
    if hasattr(obj, "__dataclass_fields__"):
        return {f.name: to_dict(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, (list, tuple)):
        return [to_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {k: to_dict(v) for k, v in obj.items()}
    return obj


def memory_from_dict(d: dict | None) -> Memory:
    d = d or {}
    return Memory(**{f.name: d[f.name] for f in fields(Memory) if f.name in d})


def question_from_dict(d: dict | None) -> Question | None:
    if not d:
        return None
    return Question(**{f.name: d[f.name] for f in fields(Question) if f.name in d})
