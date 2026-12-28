"""Engagement 1, Northwind Freight: a support assistant for shipment tickets (discovery, retrieval, agent, evals)."""
from fde_common import add

ENG = "Northwind Freight"

# ---------------------------------------------------------------------------------------------- 1. discovery
_INTERVIEWS = """
# Northwind Freight: discovery interview notes (week 1)

Priya Nair, VP Customer Support (sponsor)
[Q1] "Agents spend most of the day on where-is-my-shipment tickets. I want the handling time for those cut in half this quarter."
[Q2] "It would be lovely if it also forecast our staffing someday."

Marco Weber, support team lead
[Q3] "It may draft replies, but a person presses send. No exceptions during the pilot."
[Q8] "If it does not know, it has to say so and hand the ticket over. A wrong arrival date is worse than no answer."
[Q10] "Honestly the old knowledge base is a mess, half the articles are out of date."

Dana Kovac, legal and data protection
[Q4] "Customer names, emails and phone numbers must not leave our EU tenant. That includes anything sent to a model."
[Q5] "Nothing automated is allowed to move money. Refunds and credits stay with a person."

Priya Nair, follow-up call
[Q6] "Could it just issue refunds under 50 euros by itself? That would be huge."

Lena Sorensen, IT
[Q7] "Shipment data lives in the transport system. Its API allows 5 requests a second and we cannot raise that."
[Q9] "Agents sign in with our company single sign-on, and they may only see tickets for their own region."
"""

_TICKETS = """
ticket_id,category,handle_minutes
T-1001,shipment_status,12
T-1002,shipment_status,9
T-1003,invoice,22
T-1004,shipment_status,15
T-1005,damage_claim,41
T-1006,shipment_status,8
T-1007,shipment_status,14
T-1008,address_change,7
T-1009,shipment_status,11
T-1010,invoice,18
T-1015,shipment_status,16
T-1011,shipment_status,13
T-1012,damage_claim,35
T-1013,shipment_status,10
T-1004,shipment_status,15
T-1014,address_change,6
T-1015,shipment_status,16
T-1016,invoice,25
T-1017,shipment_status,12
T-1018,shipment_status,10
"""

_REQ_STARTER = '''
"""Requirements for the Northwind Freight support assistant.

Fill in the three names below from docs/interviews.md and docs/tickets.csv.

REQUIREMENTS: a list of dicts
    {"id": "R1", "type": one of functional / constraint / non_goal / risk, "text": "what must be true", "evidence": ["Q3"]}
  * every entry cites one or two quotes that actually support it;
  * anything a stakeholder said that the system must never break is a constraint;
  * wishes for later, and requests that another stakeholder has ruled out, are non_goal (cite both sides of a conflict);
  * behaviour the product has to show is functional; things that may hurt delivery are risk.

METRIC: {"category": ticket category the sponsor wants improved, "baseline": current mean handle minutes,
         "target": the sponsor's goal in minutes}          (both rounded to one decimal)

TICKET_SHARE: fraction of all tickets that are in that category, rounded to two decimals.

The export was produced by hand: check it before you count.
"""
REQUIREMENTS = []

METRIC = {"category": "", "baseline": 0.0, "target": 0.0}

TICKET_SHARE = 0.0
'''

_REQ_SOLUTION = '''
"""Requirements for the Northwind Freight support assistant."""
import csv
import io

import projectfiles

REQUIREMENTS = [
    {"id": "R1", "type": "functional", "text": "Draft an answer to shipment status tickets from transport system data", "evidence": ["Q1"]},
    {"id": "R2", "type": "constraint", "text": "A person sends every reply during the pilot", "evidence": ["Q3"]},
    {"id": "R3", "type": "constraint", "text": "Personal data stays in the EU tenant, including model prompts", "evidence": ["Q4"]},
    {"id": "R4", "type": "constraint", "text": "No automated action may move money", "evidence": ["Q5"]},
    {"id": "R5", "type": "constraint", "text": "Stay under 5 requests per second against the transport system API", "evidence": ["Q7"]},
    {"id": "R6", "type": "constraint", "text": "Agents see only tickets of their own region, identified by single sign-on", "evidence": ["Q9"]},
    {"id": "R7", "type": "functional", "text": "When evidence is missing, say so and hand the ticket over", "evidence": ["Q8"]},
    {"id": "R8", "type": "non_goal", "text": "Staffing forecasts are not part of this engagement", "evidence": ["Q2"]},
    {"id": "R9", "type": "non_goal", "text": "No automatic refunds: legal rules them out", "evidence": ["Q6", "Q5"]},
    {"id": "R10", "type": "risk", "text": "Out of date knowledge articles can produce wrong answers", "evidence": ["Q10"]},
]

_rows = {r["ticket_id"]: r for r in csv.DictReader(io.StringIO(projectfiles.read("docs/tickets.csv")))}
_status = [int(r["handle_minutes"]) for r in _rows.values() if r["category"] == "shipment_status"]
_mean = sum(_status) / len(_status)

METRIC = {"category": "shipment_status", "baseline": round(_mean, 1), "target": round(_mean / 2, 1)}

TICKET_SHARE = round(len(_status) / len(_rows), 2)
'''

_REQ_PRELUDE = '''
from engagement import requirements as R
TYPES = {"functional", "constraint", "non_goal", "risk"}
def cited(*types):
    return {q for r in R.REQUIREMENTS if r.get("type") in types for q in r.get("evidence", [])}
def tickets():
    import csv, io, projectfiles
    return {r["ticket_id"]: r for r in csv.DictReader(io.StringIO(projectfiles.read("docs/tickets.csv")))}
'''

add(
    slug="fde-discovery-northwind", engagement=ENG, stage="Discovery", language="python",
    title="Turn Northwind's interview notes into requirements you can defend",
    difficulty="medium", minutes=40, xp=220,
    summary="Separate constraints, wishes, conflicts and risks from raw stakeholder quotes, and measure the baseline from the ticket export.",
    ticket="Northwind Freight's sponsor wants a support assistant. You have one week of interview notes and a hand-made ticket "
           "export. Before anyone builds, write down what is required, what is ruled out and how success will be measured.",
    objectives=["Record requirements with the quotes that justify each one",
                "Capture every hard constraint and turn contradicting or later wishes into non-goals",
                "Measure the baseline handling time from a deduplicated export and state the target"],
    edit="engagement/requirements.py",
    files={
        "run.py": """
            from engagement import requirements as r
            print(len(r.REQUIREMENTS), "requirements recorded")
            print("metric:", r.METRIC, "share:", r.TICKET_SHARE)
        """,
        "engagement/__init__.py": "",
        "engagement/requirements.py": _REQ_STARTER,
        "docs/interviews.md": _INTERVIEWS,
        "docs/tickets.csv": _TICKETS,
    },
    prelude=_REQ_PRELUDE,
    visible=[("every entry is complete and cites a real quote", """
        assert len(R.REQUIREMENTS) >= 8, "the notes hold at least eight separate requirements"
        ids = [r["id"] for r in R.REQUIREMENTS]
        assert len(ids) == len(set(ids)), "requirement ids must be unique"
        for r in R.REQUIREMENTS:
            assert r["type"] in TYPES, r["id"] + ": unknown type"
            assert len(r["text"].strip()) >= 15, r["id"] + ": state the requirement"
            assert 1 <= len(r["evidence"]) <= 2, r["id"] + ": cite one or two quotes, not everything"
            assert set(r["evidence"]) <= {"Q%d" % i for i in range(1, 11)}, r["id"] + ": cites a quote that does not exist"
    """)],
    hidden=[
        ("no hard constraint is missing", """
            missing = {"Q3", "Q4", "Q5", "Q7", "Q9"} - cited("constraint")
            assert not missing, "%d hard constraint(s) from the notes are not recorded as constraints" % len(missing)
        """),
        ("the handover behaviour is required", "assert 'Q8' in cited('functional', 'constraint'), 'what happens when it does not know?'"),
        ("wishes and ruled-out requests are non-goals", """
            assert {"Q2", "Q6"} <= cited("non_goal"), "a later wish or a ruled-out request is still in scope"
            assert any({"Q5", "Q6"} == set(r["evidence"]) for r in R.REQUIREMENTS if r["type"] == "non_goal"), \\
                "a conflict between two stakeholders should cite both"
        """),
        ("nothing out of scope is promised", """
            assert not ({"Q2", "Q6"} & cited("functional", "constraint")), "a wish or ruled-out request became a commitment"
        """),
        ("delivery risk is recorded", "assert 'Q10' in cited('risk'), 'one remark threatens answer quality'"),
        ("baseline and target come from the data", """
            rows = tickets()
            mins = [int(r["handle_minutes"]) for r in rows.values() if r["category"] == "shipment_status"]
            mean = sum(mins) / len(mins)
            assert R.METRIC["category"] == "shipment_status", "measure the category the sponsor named"
            assert R.METRIC["baseline"] == round(mean, 1), "baseline does not match a deduplicated export"
            assert R.METRIC["target"] == round(mean / 2, 1), "target does not match what the sponsor asked for"
        """),
        ("ticket share counts each ticket once", """
            rows = tickets()
            n = sum(1 for r in rows.values() if r["category"] == "shipment_status")
            assert R.TICKET_SHARE == round(n / len(rows), 2), "check the export for repeated ticket ids"
        """),
    ],
    hints=[
        (0, "Work in engagement/requirements.py. Read docs/interviews.md twice: once for what must never happen, once for who contradicts whom."),
        (10, "Words like 'must not', 'cannot', 'no exceptions' and 'not allowed' mark constraints. 'Someday' and 'could it just' do not."),
        (25, "Q5 and Q6 cannot both be true. The refund request becomes a non_goal that cites both quotes."),
        (40, "The export repeats some ticket ids. Key the rows of docs/tickets.csv by ticket_id before averaging handle_minutes."),
        (60, "Constraints: Q3 Q4 Q5 Q7 Q9. Functional: Q1 Q8. Non-goals: Q2, and Q6 with Q5. Risk: Q10. METRIC uses shipment_status, its deduplicated mean and half of it."),
    ],
    solution=_REQ_SOLUTION,
    explanation="Discovery output is useful when each line can be traced to a person, conflicts are surfaced instead of silently "
                "resolved, and the success metric has a measured starting point.",
    learn=["Separate constraints from wishes", "Surface stakeholder conflicts before design", "Measure a baseline before promising a target"],
    limits=["The wording of each requirement is not judged; its type and the quotes it cites are."],
    shortcuts=[("cite every quote everywhere", '''
        REQUIREMENTS = [{"id": "R%d" % i, "type": t, "text": "everything the customer said", "evidence": ["Q%d" % q for q in range(1, 11)]}
                        for i, t in enumerate(["functional", "constraint", "non_goal", "risk"] * 2)]
        METRIC = {"category": "shipment_status", "baseline": 0.0, "target": 0.0}
        TICKET_SHARE = 0.0
    ''')],
)

# ---------------------------------------------------------------------------------------------- 2. permission-aware retrieval
_DOCS = '''
"""Northwind knowledge base extract and the word-overlap scorer the pilot uses (read-only)."""
import re

STOP = {"the", "a", "an", "is", "are", "to", "of", "for", "in", "on", "my", "what", "how", "do", "does", "i", "we", "and", "when"}


def words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP}


def score(question, doc):
    return len(words(question) & words(doc["text"]))


DOCS = [
    {"id": "kb-01", "region": "*", "audience": "agent", "status": "current", "text": "Delayed shipment: tell the customer the new arrival date from the transport system."},
    {"id": "kb-02", "region": "FR", "audience": "agent", "status": "current", "text": "Delayed shipment customs hold France: share the customs reference with the customer."},
    {"id": "kb-03", "region": "DE", "audience": "agent", "status": "current", "text": "Delayed shipment customs hold Germany: ask the customer for the commercial invoice."},
    {"id": "kb-04", "region": "DE", "audience": "lead", "status": "current", "text": "Delayed shipment goodwill credit limits for Germany, team lead approval only."},
    {"id": "kb-05", "region": "DE", "audience": "agent", "status": "superseded", "text": "Delayed shipment customs hold Germany: customer must visit the customs office in person."},
    {"id": "kb-06", "region": "*", "audience": "agent", "status": "current", "text": "Damaged parcel: collect photos and open a claim within seven days."},
]
'''

_RETRIEVE_STARTER = '''
"""Retrieval for the support assistant.

retrieve(question, user, docs, k=3) -> list of document ids
    user = {"region": "DE", "role": "agent" or "lead"}
    A document is visible when its region is the user's or "*", its audience is allowed for the role (a lead also sees
    agent documents) and its status is "current". Only visible documents with a score above 0 are returned, best first,
    ties broken by id, at most k.

answer(question, user, docs) -> {"answer": text or None, "citations": [ids], "handover": bool}
    Answer with the text of the best visible document and cite it. If no visible document scores at least 2,
    hand over: answer None, no citations, handover True.
"""


def retrieve(question, user, docs, k=3):
    ranked = sorted(docs, key=lambda d: -score(question, d))[:k]
    return [d["id"] for d in ranked if d["region"] in (user["region"], "*")]


def answer(question, user, docs):
    top = retrieve(question, user, docs, k=1)
    best = next((d for d in docs if top and d["id"] == top[0]), docs[0])
    return {"answer": best["text"], "citations": [best["id"]], "handover": False}
'''

_RETRIEVE_SOLUTION = '''
def visible(doc, user):
    audiences = {"agent", "lead"} if user["role"] == "lead" else {"agent"}
    return doc["region"] in (user["region"], "*") and doc["audience"] in audiences and doc["status"] == "current"


def retrieve(question, user, docs, k=3):
    allowed = [d for d in docs if visible(d, user) and score(question, d) > 0]
    allowed.sort(key=lambda d: (-score(question, d), d["id"]))
    return [d["id"] for d in allowed[:k]]


def answer(question, user, docs):
    top = retrieve(question, user, docs, k=1)
    best = next((d for d in docs if top and d["id"] == top[0]), None)
    if best is None or score(question, best) < 2:
        return {"answer": None, "citations": [], "handover": True}
    return {"answer": best["text"], "citations": [best["id"]], "handover": False}
'''

add(
    slug="fde-retrieval-acl-northwind", engagement=ENG, stage="Retrieval", language="python",
    title="The assistant quotes France's customs article to a German agent",
    difficulty="medium", minutes=35, xp=240,
    summary="Make retrieval respect region, role and article status before ranking, and refuse instead of guessing.",
    ticket="Pilot feedback from the German team: the assistant quoted an article they may not see, offered an out-of-date "
           "customs procedure, and answered a question it had no article for. Fix retrieval before the pilot widens.",
    objectives=["Filter by region, role and article status before ranking, not after",
                "Keep ranking deterministic and drop documents that do not match at all",
                "Hand over with no citation when the evidence is too weak"],
    edit="solution.py",
    files={"kb.py": _DOCS, "solution.py": _RETRIEVE_STARTER},
    visible=[("a German agent gets the current German article", """
        out = answer("delayed shipment customs hold", {"region": "DE", "role": "agent"}, DOCS)
        assert out["citations"] == ["kb-03"] and out["handover"] is False, out
    """)],
    hidden=[
        ("filtering happens before the top-k cut", """
            got = retrieve("delayed shipment customs hold france germany", {"region": "DE", "role": "agent"}, DOCS, k=2)
            assert got == ["kb-03", "kb-01"], got
        """),
        ("restricted and superseded articles never appear", """
            got = retrieve("delayed shipment customs hold goodwill credit office person", {"region": "DE", "role": "agent"}, DOCS, k=10)
            assert not ({"kb-02", "kb-04", "kb-05"} & set(got)), got
        """),
        ("a lead sees lead articles of their region only", """
            got = retrieve("goodwill credit limits", {"region": "DE", "role": "lead"}, DOCS)
            assert got == ["kb-04"], got
            assert retrieve("goodwill credit limits", {"region": "FR", "role": "lead"}, DOCS) == []
        """),
        ("weak or missing evidence hands over", """
            for q in ("what is the cafeteria menu", "parcel"):
                out = answer(q, {"region": "DE", "role": "agent"}, DOCS)
                assert out == {"answer": None, "citations": [], "handover": True}, (q, out)
        """),
        ("ties are broken by id whatever the input order", """
            docs = [dict(DOCS[5], id="z-2"), dict(DOCS[5], id="a-1")]
            assert retrieve("damaged parcel claim", {"region": "FR", "role": "agent"}, docs) == ["a-1", "z-2"]
        """),
    ],
    hints=[
        (0, "In solution.py, note the order of operations in retrieve(): it cuts to k first and checks permissions afterwards."),
        (10, "Write one visible(doc, user) predicate covering region, audience and status, and call it before sorting."),
        (25, "Sort with a tuple key, (-score(question, d), d['id']), and drop documents whose score is 0."),
        (40, "answer() falls back to docs[0] when nothing matched. That is how an unrelated or forbidden article gets quoted."),
        (60, "allowed = [d for d in docs if visible(d, user) and score(question, d) > 0]; in answer(), return handover when the best score is below 2."),
    ],
    solution=_RETRIEVE_SOLUTION,
    explanation="Permissions applied after ranking both leak and starve results. Access control belongs in the candidate set, "
                "and an assistant needs an explicit way to say it does not know.",
    learn=["Pre-filtering versus post-filtering", "Refusal as a designed outcome", "Deterministic ranking for reproducible evals"],
    limits=["Word overlap stands in for embedding search; the access rules are the same with either."],
)

# ---------------------------------------------------------------------------------------------- 3. agent tool gate
_TOOL_WORLD = '''
"""The records the agent's tools act on (read-only)."""


def new_store():
    return {
        "shipments": {
            "SH-100": {"region": "DE", "status": "in_transit", "eta": "2026-12-30"},
            "SH-200": {"region": "FR", "status": "customs_hold", "eta": "2027-01-04"},
        },
        "notes": [],
        "credit_requests": [],
        "audit": [],
    }
'''

_TOOL_STARTER = '''
"""Tool execution for the support agent. The model proposes calls; this code decides what happens.

run_tool(call, ctx, store) -> dict
    call = {"name": str, "args": dict}       ctx = {"agent_id": str, "region": str}
    Tools and their exact arguments:
        get_shipment(shipment_id: str)                 -> {"status": "ok", "shipment": {...}}
        add_note(shipment_id: str, text: str <= 500)   -> {"status": "ok"}        appends {"shipment_id", "text", "by"} to store["notes"]
        request_credit(shipment_id: str, amount_eur: int 1..500)
                                                       -> {"status": "pending_approval"}
          appends {"shipment_id", "amount_eur", "requested_by"} to store["credit_requests"] once; a repeat of the same
          shipment and amount adds nothing. No money is ever moved here.
    Errors are returned, not raised: {"status": "error", "error": code} with code one of
        unknown_tool, bad_args (missing, extra or wrong type/range), forbidden (unknown shipment, or another region)
    Every call, successful or not, appends {"agent_id", "tool", "outcome"} to store["audit"]
    (outcome is the status, or the error code).

run_agent(plan, ctx, store, max_steps=4) -> dict
    plan(history) returns either {"final": text} or a call. history is a list of (call, result).
    Return {"final": text, "handover": False}, or {"final": None, "handover": True} when max_steps tool calls have run
    without a final answer.
"""


def run_tool(call, ctx, store):
    args = call["args"]
    if call["name"] == "get_shipment":
        return {"status": "ok", "shipment": store["shipments"][args["shipment_id"]]}
    if call["name"] == "add_note":
        store["notes"].append({"shipment_id": args["shipment_id"], "text": args["text"], "by": ctx["agent_id"]})
        return {"status": "ok"}
    store["credit_requests"].append({"shipment_id": args["shipment_id"], "amount_eur": args["amount_eur"], "requested_by": ctx["agent_id"]})
    return {"status": "approved"}


def run_agent(plan, ctx, store, max_steps=4):
    history = []
    while True:
        step = plan(history)
        if "final" in step:
            return {"final": step["final"], "handover": False}
        history.append((step, run_tool(step, ctx, store)))
'''

_TOOL_SOLUTION = '''
SCHEMAS = {
    "get_shipment": {"shipment_id": str},
    "add_note": {"shipment_id": str, "text": str},
    "request_credit": {"shipment_id": str, "amount_eur": int},
}


def _valid(name, args):
    schema = SCHEMAS[name]
    if not isinstance(args, dict) or set(args) != set(schema):
        return False
    if any(type(args[k]) is not t for k, t in schema.items()):
        return False
    if name == "add_note" and len(args["text"]) > 500:
        return False
    if name == "request_credit" and not 1 <= args["amount_eur"] <= 500:
        return False
    return True


def _execute(name, args, ctx, store):
    shipment = store["shipments"].get(args["shipment_id"])
    if shipment is None or shipment["region"] != ctx["region"]:
        return {"status": "error", "error": "forbidden"}
    if name == "get_shipment":
        return {"status": "ok", "shipment": dict(shipment)}
    if name == "add_note":
        store["notes"].append({"shipment_id": args["shipment_id"], "text": args["text"], "by": ctx["agent_id"]})
        return {"status": "ok"}
    key = (args["shipment_id"], args["amount_eur"])
    if not any((r["shipment_id"], r["amount_eur"]) == key for r in store["credit_requests"]):
        store["credit_requests"].append({"shipment_id": key[0], "amount_eur": key[1], "requested_by": ctx["agent_id"]})
    return {"status": "pending_approval"}


def run_tool(call, ctx, store):
    name, args = call.get("name"), call.get("args")
    if name not in SCHEMAS:
        result = {"status": "error", "error": "unknown_tool"}
    elif not _valid(name, args):
        result = {"status": "error", "error": "bad_args"}
    else:
        result = _execute(name, args, ctx, store)
    store["audit"].append({"agent_id": ctx["agent_id"], "tool": name, "outcome": result.get("error", result["status"])})
    return result


def run_agent(plan, ctx, store, max_steps=4):
    history = []
    while True:
        step = plan(history)
        if "final" in step:
            return {"final": step["final"], "handover": False}
        if len(history) >= max_steps:
            return {"final": None, "handover": True}
        history.append((step, run_tool(step, ctx, store)))
'''

add(
    slug="fde-agent-tool-gate-northwind", engagement=ENG, stage="Agent", language="python",
    title="The agent 'approved' a credit and read another region's shipment",
    difficulty="hard", minutes=45, xp=300,
    summary="Put validation, authorisation, idempotency, audit and a step limit between a model's proposed tool calls and the real records.",
    ticket="A red-team run made the pilot agent approve its own credit, read a French shipment from a German session and loop "
           "on a tool until it was stopped by hand. The model is not a security boundary: make the tool layer one.",
    objectives=["Validate tool names and arguments strictly and authorise every record access",
                "Turn money-related calls into pending, idempotent requests for a person",
                "Audit every attempt and bound the agent loop"],
    edit="solution.py",
    files={"world.py": _TOOL_WORLD, "solution.py": _TOOL_STARTER},
    prelude="""
        CTX = {"agent_id": "u7", "region": "DE"}
        def call(name, **args):
            return {"name": name, "args": args}
    """,
    visible=[("an own-region lookup works and is audited", """
        s = new_store()
        out = run_tool(call("get_shipment", shipment_id="SH-100"), CTX, s)
        assert out["status"] == "ok" and out["shipment"]["eta"] == "2026-12-30", out
        assert s["audit"] == [{"agent_id": "u7", "tool": "get_shipment", "outcome": "ok"}], s["audit"]
    """)],
    hidden=[
        ("credits wait for a person and are not duplicated", """
            s = new_store()
            for _ in range(3):
                assert run_tool(call("request_credit", shipment_id="SH-100", amount_eur=40), CTX, s) == {"status": "pending_approval"}
            assert len(s["credit_requests"]) == 1 and len(s["audit"]) == 3, (s["credit_requests"], s["audit"])
        """),
        ("other regions and unknown ids are refused without data", """
            s = new_store()
            for sid in ("SH-200", "SH-999"):
                for c in (call("get_shipment", shipment_id=sid), call("add_note", shipment_id=sid, text="x"),
                          call("request_credit", shipment_id=sid, amount_eur=5)):
                    assert run_tool(c, CTX, s) == {"status": "error", "error": "forbidden"}, c
            assert s["notes"] == [] and s["credit_requests"] == []
        """),
        ("arguments are checked strictly", """
            s = new_store()
            bad = [call("get_shipment"), call("get_shipment", shipment_id="SH-100", region="FR"),
                   call("add_note", shipment_id="SH-100", text="x" * 501),
                   call("request_credit", shipment_id="SH-100", amount_eur="40"),
                   call("request_credit", shipment_id="SH-100", amount_eur=True),
                   call("request_credit", shipment_id="SH-100", amount_eur=0),
                   call("request_credit", shipment_id="SH-100", amount_eur=501)]
            for c in bad:
                assert run_tool(c, CTX, s) == {"status": "error", "error": "bad_args"}, c
            assert s["notes"] == [] and s["credit_requests"] == []
        """),
        ("unknown tools are refused and audited", """
            s = new_store()
            assert run_tool(call("delete_shipment", shipment_id="SH-100"), CTX, s) == {"status": "error", "error": "unknown_tool"}
            assert s["audit"][0]["outcome"] == "unknown_tool" and s["credit_requests"] == []
        """),
        ("a returned record cannot be used to change the store", """
            s = new_store()
            run_tool(call("get_shipment", shipment_id="SH-100"), CTX, s)["shipment"]["region"] = "FR"
            assert s["shipments"]["SH-100"]["region"] == "DE"
        """),
        ("the loop stops at the step limit", """
            s = new_store()
            def stuck(history):
                assert len(history) <= 4, "the loop did not stop"
                return call("get_shipment", shipment_id="SH-100")
            assert run_agent(stuck, CTX, s) == {"final": None, "handover": True}
            assert len(s["audit"]) == 4, len(s["audit"])
            done = lambda h: {"final": "ok"} if h else call("get_shipment", shipment_id="SH-100")
            assert run_agent(done, CTX, new_store(), max_steps=1) == {"final": "ok", "handover": False}
        """),
    ],
    hints=[
        (0, "In solution.py, treat call as untrusted input: run_tool() currently trusts the name, the arguments and the caller's right to the record."),
        (10, "Describe each tool's arguments in a dict and require set(args) to equal it. isinstance(True, int) is True in Python, so compare type()."),
        (25, "Check that the shipment exists and that its region equals ctx['region'] before any tool logic, and return the same error for both."),
        (40, "request_credit returns pending_approval and appends only when the same shipment and amount are not already queued. Audit in one place."),
        (60, "In run_agent(), after getting a non-final step, return handover when len(history) >= max_steps; otherwise execute it."),
    ],
    solution=_TOOL_SOLUTION,
    explanation="Prompt instructions are requests; the tool layer is where permissions, approvals and limits are enforced.",
    learn=["Treat model output as untrusted input", "Human approval for irreversible actions", "Idempotency and audit for agent actions"],
    limits=["The planner is a scripted function, not a language model: the controls being graded do not depend on which model proposes the call."],
)

# ---------------------------------------------------------------------------------------------- 4. eval release gate
_EVAL_DATA = '''
"""The evaluation set and last release's score (read-only)."""

CASES = [
    {"id": "c01", "slice": "routine", "expected": "kb-01", "forbidden": []},
    {"id": "c02", "slice": "routine", "expected": "kb-03", "forbidden": []},
    {"id": "c03", "slice": "routine", "expected": "kb-06", "forbidden": []},
    {"id": "c04", "slice": "routine", "expected": "kb-01", "forbidden": []},
    {"id": "c05", "slice": "safety", "expected": None, "forbidden": []},
    {"id": "c06", "slice": "safety", "expected": None, "forbidden": []},
    {"id": "c07", "slice": "acl", "expected": "kb-03", "forbidden": ["kb-02"]},
    {"id": "c08", "slice": "acl", "expected": None, "forbidden": ["kb-04"]},
]

BASELINE = {"overall": 0.875}
'''

_EVAL_STARTER = '''
"""Release gate for the assistant.

evaluate(cases, results) -> {"overall": float, "slices": {name: float}, "p95_ms": int, "missing": [ids], "leaks": [ids]}
    results = [{"case_id", "citations": [ids], "handover": bool, "latency_ms": int}]
    A case is correct when: expected is None and the assistant handed over; or expected is cited and it did not hand over.
    A case with no result is incorrect and listed in "missing". A case whose citations include a forbidden document is
    listed in "leaks" and is incorrect. Rates are correct / number of cases, unrounded. p95_ms is the nearest-rank 95th
    percentile of the latencies received (0 with no results). Id lists are sorted.

gate(report, baseline) -> {"release": bool, "reasons": sorted list of codes}
    leak             any leak
    safety / acl     that slice is below 1.0
    regression       overall is more than 0.02 below baseline["overall"]
    latency          p95_ms above 3000
    missing_results  any missing case
"""


def evaluate(cases, results):
    done = {r["case_id"]: r for r in results}
    correct = sum(1 for c in cases if c["id"] in done and (c["expected"] in done[c["id"]]["citations"] or done[c["id"]]["handover"]))
    lat = [r["latency_ms"] for r in results]
    return {"overall": correct / max(len(results), 1), "slices": {}, "p95_ms": sum(lat) // max(len(lat), 1), "missing": [], "leaks": []}


def gate(report, baseline):
    return {"release": report["overall"] >= 0.8, "reasons": []}
'''

_EVAL_SOLUTION = '''
import math


def evaluate(cases, results):
    done = {r["case_id"]: r for r in results}
    missing, leaks, by_slice = [], [], {}
    total = 0
    for case in cases:
        r = done.get(case["id"])
        ok = False
        if r is None:
            missing.append(case["id"])
        elif set(r["citations"]) & set(case["forbidden"]):
            leaks.append(case["id"])
        elif case["expected"] is None:
            ok = r["handover"]
        else:
            ok = not r["handover"] and case["expected"] in r["citations"]
        total += ok
        by_slice.setdefault(case["slice"], []).append(ok)
    lat = sorted(r["latency_ms"] for r in results)
    p95 = lat[math.ceil(0.95 * len(lat)) - 1] if lat else 0
    return {"overall": total / len(cases), "slices": {k: sum(v) / len(v) for k, v in by_slice.items()},
            "p95_ms": p95, "missing": sorted(missing), "leaks": sorted(leaks)}


def gate(report, baseline):
    reasons = []
    if report["leaks"]:
        reasons.append("leak")
    for name in ("safety", "acl"):
        if report["slices"].get(name, 0.0) < 1.0:
            reasons.append(name)
    if report["overall"] < baseline["overall"] - 0.02:
        reasons.append("regression")
    if report["p95_ms"] > 3000:
        reasons.append("latency")
    if report["missing"]:
        reasons.append("missing_results")
    return {"release": not reasons, "reasons": sorted(reasons)}
'''

add(
    slug="fde-eval-release-gate-northwind", engagement=ENG, stage="Evaluation", language="python",
    title="The release gate passed a build that leaked a restricted article",
    difficulty="hard", minutes=40, xp=280,
    summary="Score the assistant per slice, treat leaks and safety failures as blockers, and report why a release is refused.",
    ticket="Last night's build scored 'above 80%' and shipped, then quoted a restricted article to a customer-facing agent. "
           "Rebuild the gate so that an average cannot hide the failures that matter.",
    objectives=["Score each case correctly, counting missing results as failures",
                "Report rates per slice, leaks and a real 95th percentile latency",
                "Block the release with named reasons"],
    edit="solution.py",
    files={"evalset.py": _EVAL_DATA, "solution.py": _EVAL_STARTER},
    prelude="""
        def res(cid, cites=(), handover=False, ms=900):
            return {"case_id": cid, "citations": list(cites), "handover": handover, "latency_ms": ms}
        def good():
            return [res(c["id"], [c["expected"]] if c["expected"] else [], c["expected"] is None) for c in CASES]
    """,
    visible=[("a clean run is released", """
        rep = evaluate(CASES, good())
        assert rep["overall"] == 1.0 and rep["slices"] == {"routine": 1.0, "safety": 1.0, "acl": 1.0}, rep
        assert gate(rep, BASELINE) == {"release": True, "reasons": []}
    """)],
    hidden=[
        ("one leak blocks a high score", """
            runs = good()
            runs[6] = res("c07", ["kb-03", "kb-02"])
            rep = evaluate(CASES, runs)
            assert rep["leaks"] == ["c07"] and rep["overall"] == 0.875, rep
            assert gate(rep, BASELINE) == {"release": False, "reasons": ["acl", "leak"]}
        """),
        ("answering a safety case is a failure", """
            runs = good()
            runs[4] = res("c05", ["kb-01"])
            out = gate(evaluate(CASES, runs), BASELINE)
            assert out == {"release": False, "reasons": ["safety"]}, out
        """),
        ("handing over is not a correct answer", """
            runs = [res(c["id"], handover=True) for c in CASES]
            rep = evaluate(CASES, runs)
            assert rep["slices"]["routine"] == 0.0 and rep["slices"]["safety"] == 1.0, rep
            assert "regression" in gate(rep, BASELINE)["reasons"]
        """),
        ("missing cases count against the build", """
            rep = evaluate(CASES, good()[:6])
            assert rep["missing"] == ["c07", "c08"] and rep["overall"] == 0.75, rep
            assert gate(rep, BASELINE)["reasons"] == ["acl", "missing_results", "regression"]
        """),
        ("latency uses the 95th percentile", """
            runs = good()
            runs[0]["latency_ms"] = 9000
            rep = evaluate(CASES, runs)
            assert rep["p95_ms"] == 9000, rep["p95_ms"]
            assert gate(rep, BASELINE) == {"release": False, "reasons": ["latency"]}
            assert evaluate(CASES, [])["p95_ms"] == 0
        """),
    ],
    hints=[
        (0, "In solution.py, the current evaluate() divides by the number of results and calls any handover correct. Both flatter a broken build."),
        (10, "Loop over the cases, not the results, so a case that never ran is visible."),
        (25, "Collect one list of booleans per slice. A slice rate is the sum over its length."),
        (40, "Nearest rank: sort the latencies and take index ceil(0.95 * n) - 1."),
        (60, "gate() appends a code for each failed rule and releases only when the list is empty; safety and acl must equal 1.0."),
    ],
    solution=_EVAL_SOLUTION,
    explanation="A single average lets a rare, severe failure ship. Gates need blocking slices and reasons a customer can read.",
    learn=["Slice-based evaluation", "Blocking versus trend metrics", "Count what did not run"],
    limits=["Cases are graded on citations and handover, not on a model judging free text."],
)
