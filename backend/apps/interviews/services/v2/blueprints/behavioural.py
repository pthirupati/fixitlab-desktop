"""Behavioural round (STAR).  Ten themes, each with a junior/mid wording and a senior/principal wording.

Probes ask for the missing STAR part (``star_missing:<part>``), then a theme-specific reflective probe for strong answers.
"""

from __future__ import annotations

from ..types import Question
from ._common import Ctx, entry, make_question

AGENDA = "go through a few real situations from your work, so I can understand how you operate"

STAR_PROBES = {
    "situation": ["Could you set the scene for me, what was going on and what was your role?",
                  "Can you take me back to the start, what was the situation and where did you fit in?",
                  "Help me picture it, what was happening at the time and what was your part?"],
    "task": ["What exactly were you responsible for in that situation?",
             "What was the specific goal you were trying to hit?",
             "What was expected of you in particular there?"],
    "action": ["What did you personally do, as opposed to what the team did?",
               "Which steps did you take yourself?",
               "What was your own contribution, specifically?"],
    "result": ["How did it turn out, and how do you know?",
               "What was the outcome in the end, and what told you that?",
               "What changed as a result, and how did you measure it?"],
}

STAR_SIGNALS = ["gives a specific situation=when/at/project/team", "describes own actions=i decided/i led/i built/i proposed",
                "states a measurable result=reduced/improved/saved/%/hours", "reflects on learning=learned/differently/next time"]
STAR_ANTI = ["blames others", "stays generic with no example", "only says we"]

# theme -> (junior/mid text, senior/principal text, reflective probe, specific clarification key, clarification text)
THEMES: dict[str, tuple[str, str, str, str, str]] = {
    "conflict": (
        "Tell me about a time you disagreed with a teammate. What happened?",
        "Tell me about a serious disagreement with a peer or another team that affected delivery. How did you handle it?",
        "Looking back, what would you do differently in that disagreement?",
        "conflict", "It doesn't need to be dramatic. A real difference of opinion about how to do something counts."),
    "failure": (
        "Tell me about a mistake you made at work and what you took from it.",
        "Tell me about a significant failure you were accountable for. What happened, and what changed afterwards?",
        "What did you change in how you work because of it?",
        "failure", "Something that didn't go as planned, small or large, as long as you were involved."),
    "influence": (
        "Tell me about a time you convinced someone to try your idea.",
        "Tell me about a time you drove a change across teams where you had no authority over anyone. How did you do it?",
        "What would you do if the same people pushed back harder?",
        "influence", "Any case where you had to persuade people without being able to tell them what to do."),
    "deadline": (
        "Tell me about a time you had a tight deadline. How did you manage it?",
        "Tell me about a time you had to deliver under an unrealistic deadline. What did you cut, and how did you decide?",
        "How did you tell stakeholders about the trade-offs you made?",
        "deadline", "Any time pressure that forced you to make choices about what to do first."),
    "mentoring": (
        "Tell me about a time you helped a teammate learn something new.",
        "Tell me about someone you mentored or grew over time. What did you do, and what changed for them?",
        "What did you learn about mentoring from that experience?",
        "mentoring", "Formal or informal both count: pairing, code review, onboarding, anything where you helped someone grow."),
    "ownership": (
        "Tell me about a time you took on something that wasn't strictly your job.",
        "Tell me about a time you owned a problem end to end that nobody else wanted. What did you do?",
        "How did you decide it was worth your time?",
        "ownership", "Something outside your normal responsibilities that you decided to pick up."),
    "customer": (
        "Tell me about a time you helped an unhappy user or customer.",
        "Tell me about a time you changed direction because of what customers or users actually needed.",
        "How did you find out what they really needed?",
        "customer", "Internal users count as customers, for example another team relying on your service."),
    "pressure": (
        "Tell me about a time something broke and you had to help fix it quickly.",
        "Tell me about the most stressful production incident you led. How did you keep yourself and others effective?",
        "What did you change afterwards so it would be less stressful next time?",
        "pressure", "Any outage or urgent problem is fine. Tell me about the one that taught you the most."),
    "feedback": (
        "Tell me about feedback you received that was hard to hear. What did you do with it?",
        "Tell me about a time you gave tough feedback to a peer or someone senior. How did it go?",
        "How did the relationship change afterwards?",
        "feedback", "Feedback from a manager, peer or reviewer. It's fine if it stung at the time."),
    "learning": (
        "Tell me about a time you had to learn something quickly to get a job done.",
        "Tell me about a time you had to become productive in an unfamiliar domain very fast. How did you approach it?",
        "What would you do differently if it happened again tomorrow?",
        "learning", "A new tool, system or domain that you had to pick up while the work was already underway."),
}


def star_probes(deeper: str, variant: int = 0) -> list[tuple[str, str]]:
    """STAR probes; ``variant`` rotates the wording so consecutive questions don't reuse the same stock phrase."""
    probes = [(f"star_missing:{part}", texts[(variant + i) % len(texts)]) for i, (part, texts) in enumerate(STAR_PROBES.items())]
    probes.append(("shallow", "Can you put a number or a concrete detail on that, so I can picture the impact?"))
    probes.append(("strong", deeper))
    return probes


def question_for(theme: str, level: int, prefix: str = "beh") -> Question:
    low, high, deeper, ckey, ctext = THEMES[theme]
    senior = level >= 3
    return make_question(
        f"{prefix}.{theme}.{'high' if senior else 'low'}", high if senior else low, "star", theme,
        3 if level == 3 else 4 if level >= 4 else level, signals=STAR_SIGNALS, anti=STAR_ANTI,
        probes=star_probes(deeper, list(THEMES).index(theme)),
        clarifications={ckey: ctext, "example": "Any real example is fine, from work or a project, whichever you remember best."},
        extra_rubric={"star": True},
    )


def all_questions() -> list[Question]:
    return [question_for(t, lv) for t in THEMES for lv in (1, 3)]


WARMUP = [
    make_question("beh.warm.role", "To get started, tell me a little about your current role and what a typical week looks like.", "warmup", "intro", 1,
                  clarifications={"scope": "Just a short picture of what you do, nothing detailed."}),
]

# Theme order matters: the first are the most commonly valuable and are tier 1.
_ORDER = ["ownership", "conflict", "failure", "influence", "deadline", "mentoring", "pressure", "customer", "feedback", "learning"]


def build(ctx: Ctx) -> dict:
    rng = ctx.rng("beh-order")
    head = _ORDER[:3]
    tail = _ORDER[3:]
    tail = sorted(tail, key=lambda _t: rng.random())
    themes = head + tail
    core = []
    for i, t in enumerate(themes):
        core.append(entry(question_for(t, ctx.level), 1 if i < 3 else 2 if i < 5 else 3, 5.0, flex=False))
    return {"warmup": WARMUP, "core": core}
