"""Hiring manager round: ownership, prioritisation, stakeholders, project deep-dive (dynamic from memory hooks), team fit,
how the candidate likes to be managed.  The project deep dive quotes only a short fragment the candidate actually said."""

from __future__ import annotations

from ..types import Question
from ._common import Ctx, entry, make_question, safe_fragment, short_hash
from .behavioural import STAR_ANTI, STAR_SIGNALS, star_probes

AGENDA = "talk about how you work, one or two projects you've owned, and what you'd want from a team"


def _q(slug, text, topic, d, clar, probes, signals=None, anti=None):
    return make_question(f"hm.{slug}", text, "hm", topic, d, signals=signals, anti=anti, probes=probes, clarifications=clar)


STATIC = {
    "ownership": {
        1: _q("ownership.low", "Tell me about something you took responsibility for from start to finish. What was it, and how did it go?", "ownership", 2,
              {"scope": "A task, feature or small project, as long as you owned the outcome."},
              [("shallow", "What decisions were yours to make along the way?"), ("strong", "What would you do differently now?")],
              ["owns outcomes=owned/responsible/delivered"], ["blames circumstances"]),
        3: _q("ownership.high", "Tell me about a system or area you owned end to end. How did you decide what was worth your attention?", "ownership", 3,
              {"scope": "Something where you were the person the others came to."},
              [("shallow", "What did you let slide, and why?"), ("strong", "How did you hand it over, or would you?")],
              ["owns outcomes=owned/responsible/delivered", "sets priorities=priorit/focus/trade"], ["blames circumstances"]),
    },
    "prioritisation": {
        1: _q("prioritise.low", "When you have several tasks and not enough time, how do you decide what to do first?", "prioritisation", 2,
              {"scope": "Think of a typical busy week."},
              [("shallow", "Can you give me a recent example?"), ("strong", "What happens when two people each say theirs is urgent?")],
              ["has a method=impact/urgency/deadline/ask"], ["does everything at once"]),
        3: _q("prioritise.high", "You have more important work than your team can deliver this quarter. How do you decide what gets done and what doesn't?", "prioritisation", 3,
              {"scope": "Assume the team has about six people."},
              [("shallow", "Who do you involve in that decision?"), ("strong", "How do you tell the people whose work gets dropped?")],
              ["explicit criteria=impact/cost/risk/criteria", "communicates trade-offs=tell/communicate/stakeholder"], ["says yes to everything"]),
    },
    "stakeholders": {
        1: _q("stakeholders.low", "Tell me about working with someone outside your team who needed something from you. How did you handle it?", "stakeholders", 2,
              {"scope": "Another team, a customer, or a manager from elsewhere."},
              [("shallow", "How did you keep them updated?"), ("strong", "What if their need had conflicted with your own plans?")],
              ["listens and sets expectations=expectation/update/agree"], ["ignores the stakeholder"]),
        3: _q("stakeholders.high", "Tell me about a time you managed competing demands from several stakeholders. How did you keep everyone aligned?", "stakeholders", 3,
              {"scope": "Product, other engineering teams, or leadership, whichever you've dealt with."},
              [("shallow", "How did you find out what each of them really needed?"), ("strong", "Who ended up unhappy, and how did you handle that?")],
              ["negotiates and aligns=align/negotiat/compromise", "keeps communication open=update/cadence/transparent"], ["avoids the conflict"]),
    },
}

FIXED = [
    _q("technical_decision", "Tell me about a technical decision you owned. What options did you weigh, and why did you choose the one you did?", "technical_decision", 3,
       {"scope": "Something you decided or strongly influenced, not just implemented."},
       [("shallow", "What was the main risk you were accepting?"), ("strong", "Did the decision hold up, and what would you change?")],
       ["weighs options=option/alternativ/trade-off", "explains reasoning=because/reason/risk"], ["no alternatives considered"]),
    _q("team_fit", "What does a great team look like to you, and what do you contribute to making that happen?", "team_fit", 2,
       {"scope": "Think about the best team you've been part of."},
       [("shallow", "Can you give a concrete example of something you did for the team?")],
       ["specific contributions=example/helped/started/organis"], ["only describes what the team should give them"]),
    _q("managed_style", "How do you like to be managed, and what helps you do your best work?", "managed_style", 1,
       {"scope": "Think about feedback, autonomy, and how often you'd like to check in."},
       [("shallow", "What did a past manager do that really worked for you?"), ("strong", "And what hasn't worked, and how did you handle that?")],
       ["self awareness=autonomy/feedback/check-in/clarity"], ["no preference given"]),
    _q("first_ninety", "If you joined, what would you want to focus on in your first few months?", "first_ninety", 2,
       {"scope": "Think about learning, relationships and early contributions."},
       [("shallow", "How would you decide where you could help most?")],
       ["realistic plan=learn/listen/understand/small win"], ["promises to change everything"]),
    _q("ambiguity", "Tell me about a time you had to move forward on something with unclear requirements. How did you approach it?", "ambiguity", 3,
       {"scope": "A project where the goal or the scope wasn't clear at the start."},
       star_probes("How did you check you were heading the right way?", 2), STAR_SIGNALS, STAR_ANTI),
]

PROJECT_FALLBACK = make_question(
    "hm.project", "Tell me about a project you're proud of. What was your own part in it?", "hm_project", "project", 2,
    signals=["clear personal contribution=i built/i led/my part", "describes impact=impact/result/users"], anti=["only describes the team"],
    probes=[("shallow", "What was the hardest part of it for you personally?"), ("strong", "What would you do differently if you started it again?")],
    clarifications={"scope": "Any project you know well, from work or outside it."},
)


_IRREGULAR_PAST = frozenset("led built ran wrote moved cut set took drove owned made managed spent grew won kept found taught brought began "
                            "chose sold shipped fixed paid saw did had got worked handled reduced migrated".split())


def _mention(val: str) -> str:
    """"Earlier you said you built the pipeline." for a clause that starts with a past-tense verb, "Earlier you mentioned Kafka." otherwise."""
    w = val.split(" ")[0].lower()
    if w in _IRREGULAR_PAST or (w.endswith("ed") and len(w) > 3):
        return f"Earlier you said you {val}."
    return f"Earlier you mentioned {val}."


def resolve_project(memory, level: int) -> Question | None:
    """Deep-dive question about a project the candidate named earlier (memory facts kind 'project' or open threads)."""
    cands: list[str] = []
    for f in reversed(getattr(memory, "facts", None) or []):
        if isinstance(f, dict) and f.get("kind") == "project":
            cands.append(str(f.get("value") or ""))
    for t in reversed(getattr(memory, "open_threads", None) or []):
        if isinstance(t, dict):
            cands.append(str(t.get("hook") or ""))
    for raw in cands:
        val = safe_fragment(raw, 8)
        if val:
            qid = f"hm.project.{short_hash(val.lower())}"
            return make_question(
                qid, f"{_mention(val)} Walk me through what your own part in it was.", "hm_project", "project", min(4, max(2, level)),
                signals=["clear personal contribution=i built/i led/my part", "technical or people trade-offs=trade-off/decision/risk"], anti=["only describes the team"],
                probes=[("shallow", "What was the hardest decision you had to make on that project?"),
                        ("strong", "If you ran it again, what would you change first?"),
                        ("very_strong", "How did you know the project had succeeded?")],
                clarifications={"scope": "Just your part in it. I'll ask about the wider team afterwards."},
            )
    return None


WARMUP = [
    make_question("hm.warm.intro", "To start, tell me about your current team and what you spend most of your time on.", "warmup", "intro", 1,
                  clarifications={"scope": "A short overview is fine."}),
]


def all_questions() -> list[Question]:
    out = [PROJECT_FALLBACK] + list(FIXED)
    for variants in STATIC.values():
        out.extend(variants.values())
    return out


def build(ctx: Ctx) -> dict:
    pick = lambda d: d[3] if ctx.level >= 3 else d[1]  # noqa: E731
    core = [
        entry(pick(STATIC["ownership"]), 1, 4.0, flex=False),
        entry(PROJECT_FALLBACK, 1, 6.0, flex=False, dynamic="project"),
        entry(pick(STATIC["prioritisation"]), 1, 4.0),
        entry(pick(STATIC["stakeholders"]), 2, 4.0),
        entry(FIXED[0], 2, 4.0),  # technical decision
        entry(FIXED[1], 1, 3.0),  # team fit
        entry(FIXED[2], 2, 3.0),  # how managed
        entry(FIXED[3], 3, 3.0),
        entry(FIXED[4], 3, 5.0),
    ]
    return {"warmup": WARMUP, "core": core}
