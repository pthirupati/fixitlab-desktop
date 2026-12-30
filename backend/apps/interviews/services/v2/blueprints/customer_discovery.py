"""Customer discovery role-play: the interviewer speaks as a customer with a vague problem and the candidate runs the meeting."""

from __future__ import annotations

from ._common import Ctx, make_question
from ._scenario_round import build_round, question

AGENDA = "role-play a first meeting, with me as the customer and you working out what I really need"
CLARIFICATION = "Treat me as the customer and ask me whatever you would ask them."

ITEMS = [
    ("opening", 2, "I'm your customer. Our support team is drowning in tickets and my boss says to use AI. Where do you start?",
     ["asks before proposing=how many/which/what kind", "finds the people doing the work=agents/team/shadow", "asks for a success measure=metric/success/baseline"],
     ["proposes a product straight away"],
     "What else would you ask me before suggesting anything?",
     "I say I need it live in two weeks. How do you answer me?",
     "I admit nobody has measured anything. How do we agree what success means?"),
    ("real-problem", 2, "I want a dashboard with every number we have. That is the whole request. What do you say to me?",
     ["looks for the decision behind it=decision/why/use", "names who will use it=who/user/audience", "offers a small first version=first/small/prototype"],
     ["just agrees to build it"],
     "Which question would tell you what the dashboard is for?",
     "I insist I want all of it. How do you respond?",
     "How would you show me, a month later, that it changed something?"),
    ("unhappy-user", 2, "I run the team that has to use this, and nobody asked us. We don't want it. Over to you.",
     ["listens first=understand/concern/tell me", "involves them=together/involve/feedback", "agrees a safe trial=trial/pilot/opt"],
     ["cites management backing"],
     "What would you ask me about how we work today?",
     "I say the last tool made our days worse. What now?",
     "What would you take back to the sponsor from this conversation?"),
    ("constraints", 3, "Our data cannot leave our network and our security review takes a quarter. Can you still help us?",
     ["explores the limits=which data/policy/requirement", "offers a fitting design=on-prem/local/anonymi", "starts the review early=security/early/parallel"],
     ["promises an exception"],
     "What would you need to know about that rule?",
     "What could we deliver while the review runs?",
     "Which parts of your product would you have to give up, and would you say so?"),
    ("money", 3, "I have budget for one of my three problems. Help me choose.",
     ["compares value and effort=value/cost/effort", "checks feasibility=data/feasib/risk", "makes the customer decide with facts=you decide/trade/option"],
     ["picks the most interesting one"],
     "What would you need to compare them fairly?",
     "My favourite is the least feasible. How do you tell me?",
     "How would you set it up so that we can stop early if it fails?"),
    ("wrap-up", 3, "We are out of time. Tell me what you heard and what happens next.",
     ["summarises in plain words=you need/i heard/problem", "states open questions=open/unknown/confirm", "sets a next step with an owner=next/by/owner"],
     ["makes a sales pitch"],
     "What is the one thing you still do not know?",
     "I disagree with your summary. What do you do?",
     "What would you write to me today?"),
]

WARMUP = [make_question("customer_discovery.warm", "Before we start, who is the most demanding customer or user you have worked with?",
                        "warmup", "intro", 1, clarifications={"scope": "An internal team counts as a customer."})]


def all_questions() -> list:
    return [question("customer_discovery", i, CLARIFICATION) for i in ITEMS]


def build(ctx: Ctx) -> dict:
    return {"warmup": WARMUP, "core": build_round(ctx, "customer_discovery", ITEMS, CLARIFICATION)}
