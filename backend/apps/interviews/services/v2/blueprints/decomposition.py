"""Decomposition round: break a large, vague problem into parts, order them and say how to check each one."""

from __future__ import annotations

from ._common import Ctx, make_question
from ._scenario_round import build_round, question

AGENDA = "take a large, vague problem and break it into parts you could actually build and check"
CLARIFICATION = "State any assumption you like; I care about how you break it down."

ITEMS = [
    ("hospital-beds", 2, "A hospital says patients wait too long for a bed. How would you break that problem down?",
     ["separates the stages=arrival/discharge/transfer", "asks for data=data/measure/how long", "picks a first part=first/bottleneck/largest"],
     ["jumps to one solution"],
     "What are the separate steps a patient goes through?",
     "Which part would you attack first, and what tells you that?",
     "How would you know that fixing it did not just move the queue?"),
    ("delivery-late", 2, "A delivery company says parcels arrive late and nobody knows why. How do you take that apart?",
     ["splits the journey=warehouse/route/driver", "finds where time goes=timestamp/scan/measure", "tests one cause=hypothes/test/sample"],
     ["blames the drivers"],
     "Which stages would you list?",
     "Half the timestamps are missing. What do you do?",
     "What would you automate last, and why?"),
    ("support-triage", 2, "You have to route thousands of support messages a day to the right team. Break it into pieces.",
     ["defines the categories=categor/label/team", "handles the unsure ones=human/unsure/fallback", "measures accuracy=accuracy/eval/sample"],
     ["one model does everything"],
     "What goes in and what comes out of each piece?",
     "Two teams claim the same message. How does your design cope?",
     "How do you notice that the categories have gone stale?"),
    ("migration", 3, "Move a company off a twenty-year-old order system without stopping sales. How do you break that down?",
     ["slices by capability=slice/capability/strangler", "runs old and new together=parallel/sync/dual", "plans rollback=rollback/revert/fallback"],
     ["switches over in one weekend"],
     "What would the first slice be?",
     "The two systems disagree about a number. Which wins, and how do you find out?",
     "How do you decide the old system can be switched off?"),
    ("fraud-queue", 3, "A bank's fraud reviewers cannot keep up with their alerts. Break the problem into parts.",
     ["separates detection from review=alert/review/queue", "prioritises=priorit/risk/score", "watches what is missed=false negative/missed/sample"],
     ["raises the threshold and stops there"],
     "Where could the time be going?",
     "How would you check that fewer alerts did not mean more fraud?",
     "Who has to agree to your change, and what would they ask?"),
    ("city-repairs", 3, "A city wants road damage fixed faster. What are the parts, and in what order would you work on them?",
     ["lists report to repair=report/inspect/repair", "removes duplicates=duplicate/merge/location", "orders by impact=priorit/safety/impact"],
     ["only builds a reporting app"],
     "What happens between a report and a repair?",
     "Crews are the real limit. How does your breakdown change?",
     "What would you show the mayor after a month?"),
]

WARMUP = [make_question("decomposition.warm", "To start, what is a large piece of work you once split into smaller ones?", "warmup", "intro", 1,
                        clarifications={"scope": "Any project is fine."})]


def all_questions() -> list:
    return [question("decomposition", i, CLARIFICATION) for i in ITEMS]


def build(ctx: Ctx) -> dict:
    return {"warmup": WARMUP, "core": build_round(ctx, "decomposition", ITEMS, CLARIFICATION)}
