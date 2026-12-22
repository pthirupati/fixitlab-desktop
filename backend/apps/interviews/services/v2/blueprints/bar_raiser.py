"""Bar raiser: ambiguity, values, hardest decision, disagree-and-commit, raising the bar.  Two wordings per theme (level)."""

from __future__ import annotations

from ..types import Question
from ._common import Ctx, entry, make_question
from .behavioural import STAR_ANTI, STAR_SIGNALS, star_probes

AGENDA = "explore how you handle ambiguity, tough calls and standards, using examples from your own experience"

THEMES: dict[str, tuple[str, str, str, str]] = {
    "ambiguity": (
        "Tell me about a time you were given a vague task with no clear instructions. What did you do first?",
        "Tell me about a time you had to deliver something important when the goal was unclear and nobody could tell you what good looked like.",
        "How did you decide when you knew enough to commit to a direction?",
        "Unclear goals, missing requirements or an owner who couldn't tell you what they wanted all count."),
    "values": (
        "Tell me about a time you did the right thing even though it was harder or slower.",
        "Tell me about a time you held a standard that cost you time, popularity or a deadline. Why did you hold it?",
        "What would have made you back down, if anything?",
        "A moment where cutting a corner was easier and you chose not to."),
    "hardest_decision": (
        "Tell me about a hard decision you had to make at work. How did you decide?",
        "What's the hardest decision you've made with incomplete information, and what was the outcome?",
        "Knowing what you know now, would you decide the same way?",
        "A decision with real trade-offs where there was no clearly right answer."),
    "disagree_commit": (
        "Tell me about a time you disagreed with a decision but still had to go along with it. What did you do?",
        "Tell me about a time you strongly disagreed with a decision from leadership, then committed and made it work. How did you handle both parts?",
        "How did you speak up before the decision was made?",
        "A decision you didn't agree with that you eventually supported anyway."),
    "raise_the_bar": (
        "Tell me about something you did that made your team's work noticeably better.",
        "Tell me about a time you raised the standard for a team, through a hire, a practice or a decision. What changed afterwards?",
        "How did you make sure the improvement lasted?",
        "A practice, tool, hiring decision or habit that improved things for others, not just for you."),
    "simplify": (
        "Tell me about a time you made something simpler that other people found too complicated.",
        "Tell me about a time you removed complexity from a system or process that everyone else had accepted. How did you build the case?",
        "What did you lose by simplifying, if anything?",
        "A system, process or design that you made easier to run or understand."),
    "trust": (
        "Tell me about a time you had to earn the trust of a new team or a sceptical colleague.",
        "Tell me about a time you had to rebuild trust after something went wrong between you and another team. What did you do?",
        "How did you know trust had actually returned?",
        "A situation where trust was low, either new or damaged, and you worked on it."),
    "long_term": (
        "Tell me about a time you chose a longer-term fix over a quick patch.",
        "Tell me about a time you had to trade short-term delivery against long-term health. How did you make the call, and who did you bring along?",
        "How did you measure whether the longer-term choice paid off?",
        "A moment where the quick option and the lasting option pulled in different directions."),
}


def question_for(theme: str, level: int) -> Question:
    low, high, deeper, clar = THEMES[theme]
    senior = level >= 3
    return make_question(
        f"bar.{theme}.{'high' if senior else 'low'}", high if senior else low, "bar_raiser", theme, 4 if senior else 3 if level == 2 else 2,
        signals=STAR_SIGNALS, anti=STAR_ANTI, probes=star_probes(deeper, list(THEMES).index(theme) + 1),
        clarifications={theme: clar, "example": "Any real example is fine, from work or a project, whichever you remember best."},
        extra_rubric={"star": True},
    )


def all_questions() -> list[Question]:
    return [question_for(t, lv) for t in THEMES for lv in (1, 3)]


WARMUP = [
    make_question("bar.warm.proud", "To begin, what's a piece of work from the last year that you're proud of?", "warmup", "intro", 1,
                  clarifications={"scope": "Anything you're proud of, big or small."}),
]

_ORDER = ["ambiguity", "hardest_decision", "disagree_commit", "values", "raise_the_bar", "simplify", "trust", "long_term"]


def build(ctx: Ctx) -> dict:
    rng = ctx.rng("bar-order")
    tail = sorted(_ORDER[3:], key=lambda _t: rng.random())
    themes = _ORDER[:3] + tail
    core = [entry(question_for(t, ctx.level), 1 if i < 3 else 2 if i < 5 else 3, 5.0) for i, t in enumerate(themes)]
    return {"warmup": WARMUP, "core": core}
