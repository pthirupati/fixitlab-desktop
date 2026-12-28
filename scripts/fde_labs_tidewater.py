"""Engagement 5, Tidewater Utilities: rescuing an assistant pilot that is slow, fragile and not accepted."""
from fde_common import add

ENG = "Tidewater Utilities"

# ---------------------------------------------------------------------------------------------- 17. latency traces
_TRACES = '''
"""Traces exported from the pilot (read-only). Times are milliseconds from the start of each request."""


def _s(trace, span, parent, name, start, end):
    return {"trace": trace, "span": span, "parent": parent, "name": name, "start_ms": start, "end_ms": end}


def pilot_traces():
    spans = []
    for n in range(20):
        t = "t%02d" % n
        lookups = 3 if n % 4 == 0 else 1
        crm_end = 400 + 1500 * lookups
        end = crm_end + 1700
        spans += [_s(t, t + "r", None, "request", 0, end),
                  _s(t, t + "a", t + "r", "auth", 0, 60),
                  _s(t, t + "v", t + "r", "vector_search", 60, 380),
                  _s(t, t + "k", t + "r", "keyword_search", 60, 400)]
        for i in range(lookups):
            spans.append(_s(t, t + "c%d" % i, t + "r", "crm_lookup", 400 + 1500 * i, 400 + 1500 * (i + 1)))
        spans.append(_s(t, t + "m", t + "r", "model", crm_end, end - 20))
    return spans
'''

_LAT_STARTER = '''
"""Find where the pilot's time goes.

report(spans) -> {"p95_total_ms": int, "p95_self_ms": {span name: int}, "culprit": span name}
    A span's self time is its duration minus the time covered by its children. Children can run in parallel:
    overlapping intervals count once.
    Per trace, add the self time of spans with the same name (serial retries add up).
    p95 is the nearest-rank 95th percentile across traces; a trace without that name counts as 0.
    p95_total_ms is that percentile of the root span's duration (the root has parent None).
    culprit is the name with the largest p95 self time (alphabetically first on a tie).
"""


def report(spans):
    by_name = {}
    for s in spans:
        by_name.setdefault(s["name"], []).append(s["end_ms"] - s["start_ms"])
    means = {k: sum(v) // len(v) for k, v in by_name.items()}
    return {"p95_total_ms": means.get("request", 0), "p95_self_ms": means, "culprit": max(means, key=means.get)}
'''

_LAT_SOLUTION = '''
import math


def _covered(intervals):
    total, last = 0, None
    for start, end in sorted(intervals):
        if last is None or start > last:
            total, last = total + end - start, end
        elif end > last:
            total, last = total + end - last, end
    return total


def _p95(values):
    values = sorted(values)
    return values[math.ceil(0.95 * len(values)) - 1]


def report(spans):
    children = {}
    for s in spans:
        if s["parent"] is not None:
            children.setdefault((s["trace"], s["parent"]), []).append((s["start_ms"], s["end_ms"]))
    traces, totals, names = {}, [], set()
    for s in spans:
        own = s["end_ms"] - s["start_ms"] - _covered(children.get((s["trace"], s["span"]), []))
        per = traces.setdefault(s["trace"], {})
        per[s["name"]] = per.get(s["name"], 0) + own
        names.add(s["name"])
        if s["parent"] is None:
            totals.append(s["end_ms"] - s["start_ms"])
    p95 = {n: _p95([per.get(n, 0) for per in traces.values()]) for n in names}
    culprit = sorted(p95, key=lambda n: (-p95[n], n))[0]
    return {"p95_total_ms": _p95(totals), "p95_self_ms": p95, "culprit": culprit}
'''

add(
    slug="fde-latency-traces-tidewater", engagement=ENG, stage="Troubleshooting", language="python",
    title="Tidewater says the assistant takes seven seconds. Find where",
    difficulty="medium", minutes=35, xp=250,
    summary="Compute self time and tail latency from traces so the fix targets the real cause, not the obvious suspect.",
    ticket="The pilot team wants to buy a faster model because 'the model is slow'. The dashboard shows averages only. Analyse "
           "the traces and tell them what actually dominates the slow requests.",
    objectives=["Subtract child time correctly, including parallel children",
                "Report tail latency per operation, adding up serial repeats",
                "Name the operation responsible for the slow requests"],
    edit="solution.py",
    files={"traces.py": _TRACES, "solution.py": _LAT_STARTER},
    prelude="""
        def s(span, parent, name, start, end, trace="x"):
            return {"trace": trace, "span": span, "parent": parent, "name": name, "start_ms": start, "end_ms": end}
    """,
    visible=[("the pilot's culprit is not the model", """
        out = report(pilot_traces())
        assert out["culprit"] == "crm_lookup", out
        assert out["p95_self_ms"]["crm_lookup"] == 4500 and out["p95_self_ms"]["model"] == 1680, out
    """)],
    hidden=[
        ("parallel children count once", """
            out = report([s("r", None, "request", 0, 100), s("a", "r", "a", 10, 60), s("b", "r", "b", 30, 70), s("c", "r", "c", 40, 50)])
            assert out["p95_self_ms"]["request"] == 40, out
        """),
        ("touching and separate children", """
            out = report([s("r", None, "request", 0, 100), s("a", "r", "a", 0, 20), s("b", "r", "b", 20, 30), s("c", "r", "c", 50, 60)])
            assert out["p95_self_ms"]["request"] == 60, out
        """),
        ("the pilot numbers", """
            out = report(pilot_traces())
            assert out["p95_total_ms"] == 6600, out["p95_total_ms"]
            assert out["p95_self_ms"]["request"] == 20 and out["p95_self_ms"]["auth"] == 60, out["p95_self_ms"]
        """),
        ("tail, absent names and span ids reused across traces", """
            spans = []
            for i in range(20):
                t = "t%d" % i
                spans.append(s("r", None, "request", 0, 1000 if i < 18 else 9000, t))
                if i >= 18:
                    spans.append(s("q", "r", "queue", 0, 8000, t))
            out = report(spans)
            assert out["p95_total_ms"] == 9000 and out["p95_self_ms"] == {"request": 1000, "queue": 8000}, out
            assert out["culprit"] == "queue"
        """),
    ],
    hints=[
        (0, "solution.py averages durations, so the root span looks worst and repeated calls look cheap. Work out self time per span first."),
        (10, "Key children by (trace, parent span id): span ids are only unique inside a trace."),
        (25, "To measure child coverage, sort the intervals and extend the last end only by what is new."),
        (40, "Sum self time per name inside each trace before taking the percentile, so three lookups count as one slow request."),
        (60, "Nearest rank is sorted_values[ceil(0.95 * n) - 1]; include 0 for traces that lack the name."),
    ],
    solution=_LAT_SOLUTION,
    explanation="Tail latency and self time point at serial repeated lookups; a faster model would not have helped.",
    learn=["Self time versus duration", "Why averages mislead", "Finding serial retries in traces"],
    limits=["The traces are a small fixed export shaped like distributed tracing spans."],
)

# ---------------------------------------------------------------------------------------------- 18. resilient client
_MODEL_ERRORS = '''
"""Errors the model providers raise, and the deadline error your client raises (read-only)."""


class Retryable(Exception):
    """429 or 5xx. retry_after is in seconds, or None."""

    def __init__(self, status, retry_after=None):
        super().__init__(str(status))
        self.status, self.retry_after = status, retry_after


class Fatal(Exception):
    """400, 401, 403: the request itself is wrong."""


class CallTimeout(Exception):
    pass


class DeadlineExceeded(Exception):
    pass
'''

_CLIENT_STARTER = '''
"""The assistant's call to the model.

call_model(prompt, primary, fallback, clock, sleep, breaker) -> {"text", "source": "primary"|"fallback", "attempts": int}
    primary(prompt, timeout) and fallback(prompt, timeout) return text or raise. clock() is seconds; sleep(s) waits.
    Budget: DEADLINE seconds in total; each attempt gets min(ATTEMPT_TIMEOUT, time left).
    Primary: up to 3 attempts. Retry only Retryable and CallTimeout. Wait retry_after if given, else 0.5 then 1.0.
             If the wait would use up the remaining time, do not sleep: go to the fallback.
             Fatal is raised to the caller at once, with no fallback.
    Fallback: one attempt with the time left; raise DeadlineExceeded if none is left.
    attempts counts primary attempts made in this call.
    Circuit breaker (breaker is a dict shared between calls, starting empty):
      every failed primary attempt counts; at 3 consecutive failures the circuit opens and primary is not called again
      for OPEN_SECONDS. After that one trial attempt is allowed: success closes the circuit, failure reopens it.
"""
DEADLINE = 10.0
ATTEMPT_TIMEOUT = 4.0
OPEN_SECONDS = 30.0


def call_model(prompt, primary, fallback, clock, sleep, breaker):
    attempts = 0
    while True:
        attempts += 1
        try:
            return {"text": primary(prompt, 60), "source": "primary", "attempts": attempts}
        except Exception:
            sleep(1)
            if attempts > 10:
                return {"text": fallback(prompt, 60), "source": "fallback", "attempts": attempts}
'''

_CLIENT_SOLUTION = '''
DEADLINE = 10.0
ATTEMPT_TIMEOUT = 4.0
OPEN_SECONDS = 30.0


def call_model(prompt, primary, fallback, clock, sleep, breaker):
    start = clock()

    def left():
        return DEADLINE - (clock() - start)

    opened = breaker.get("opened_at")
    if opened is None:
        tries = 3
    elif clock() - opened >= OPEN_SECONDS:
        tries = 1
    else:
        tries = 0
    attempts = 0
    while attempts < tries and left() > 0:
        attempts += 1
        try:
            text = primary(prompt, min(ATTEMPT_TIMEOUT, left()))
        except (Retryable, CallTimeout) as error:
            breaker["failures"] = breaker.get("failures", 0) + 1
            if breaker["failures"] >= 3:
                breaker["opened_at"] = clock()
                break
            wait = getattr(error, "retry_after", None)
            if wait is None:
                wait = 0.5 * attempts
            if attempts >= tries or wait >= left():
                break
            sleep(wait)
        else:
            breaker.clear()
            return {"text": text, "source": "primary", "attempts": attempts}
    if left() <= 0:
        raise DeadlineExceeded("no time left for the fallback")
    return {"text": fallback(prompt, left()), "source": "fallback", "attempts": attempts}
'''

add(
    slug="fde-resilient-model-client-tidewater", engagement=ENG, stage="Production readiness", language="python",
    title="One slow provider takes the whole pilot down with it",
    difficulty="expert", minutes=50, xp=350,
    summary="Give the model call a deadline, selective retries with backoff, a fallback and a circuit breaker.",
    ticket="When the model provider had a bad hour, every request retried forever with a 60 second timeout, users queued and "
           "the provider rate limited Tidewater for a day. Rewrite the client.",
    objectives=["Keep every request inside a total time budget",
                "Retry only what can succeed on retry, honouring Retry-After",
                "Stop calling a failing provider and recover by itself"],
    edit="solution.py",
    files={"errors.py": _MODEL_ERRORS, "solution.py": _CLIENT_STARTER},
    prelude="""
        class Clock:
            def __init__(self):
                self.t, self.slept = 100.0, []
            def __call__(self):
                return self.t
            def sleep(self, s):
                self.slept.append(s)
                self.t += s
        def provider(clock, *script, cost=0.0):
            calls = []
            def run(prompt, timeout):
                calls.append(timeout)
                assert len(calls) <= 20, "the provider is being hammered"
                step = script[min(len(calls), len(script)) - 1]
                clock.t += min(cost, timeout)
                if isinstance(step, Exception):
                    raise step
                return step
            run.calls = calls
            return run
    """,
    visible=[("a transient error is retried", """
        c = Clock()
        p = provider(c, Retryable(503), "hello")
        out = call_model("q", p, provider(c, "backup"), c, c.sleep, {})
        assert out == {"text": "hello", "source": "primary", "attempts": 2}, out
        assert c.slept == [0.5], c.slept
    """)],
    hidden=[
        ("retries back off and end in the fallback", """
            c = Clock()
            p = provider(c, Retryable(503))
            f = provider(c, "backup")
            out = call_model("q", p, f, c, c.sleep, {})
            assert out == {"text": "backup", "source": "fallback", "attempts": 3}, out
            assert c.slept == [0.5, 1.0] and len(p.calls) == 3 and len(f.calls) == 1, c.slept
        """),
        ("a bad request is not retried or rerouted", """
            c = Clock()
            p, f = provider(c, Fatal("400")), provider(c, "backup")
            try:
                call_model("q", p, f, c, c.sleep, {})
            except Fatal:
                pass
            else:
                raise AssertionError("Fatal must reach the caller")
            assert len(p.calls) == 1 and f.calls == []
        """),
        ("attempt timeouts shrink with the budget", """
            c = Clock()
            p, f = provider(c, CallTimeout(), cost=4.0), provider(c, "backup")
            try:
                out = call_model("q", p, f, c, c.sleep, {})
            except DeadlineExceeded:
                pass
            else:
                raise AssertionError("ten seconds were used up, the fallback had none left")
            assert p.calls == [4.0, 4.0, 0.5] and f.calls == [], p.calls
        """),
        ("Retry-After is honoured only if it fits", """
            c = Clock()
            p = provider(c, Retryable(429, 2), "ok")
            assert call_model("q", p, provider(c, "b"), c, c.sleep, {})["source"] == "primary" and c.slept == [2]
            c = Clock()
            p, f = provider(c, Retryable(429, 60), "ok"), provider(c, "b")
            out = call_model("q", p, f, c, c.sleep, {})
            assert out == {"text": "b", "source": "fallback", "attempts": 1} and c.slept == [], (out, c.slept)
        """),
        ("the circuit opens, stays open, then tries once", """
            c, br = Clock(), {}
            p, f = provider(c, Retryable(503)), provider(c, "b")
            call_model("q", p, f, c, c.sleep, br)
            assert len(p.calls) == 3
            out = call_model("q", p, f, c, c.sleep, br)
            assert out["attempts"] == 0 and len(p.calls) == 3, out
            c.t += 31
            out = call_model("q", p, f, c, c.sleep, br)
            assert out["attempts"] == 1 and len(p.calls) == 4, out
            out = call_model("q", p, f, c, c.sleep, br)
            assert out["attempts"] == 0, "a failed trial must reopen the circuit"
        """),
        ("success closes the circuit", """
            c, br = Clock(), {}
            call_model("q", provider(c, Retryable(503)), provider(c, "b"), c, c.sleep, br)
            c.t += 31
            assert call_model("q", provider(c, "up"), provider(c, "b"), c, c.sleep, br)["source"] == "primary"
            p = provider(c, Retryable(500), "again")
            assert call_model("q", p, provider(c, "b"), c, c.sleep, br) == {"text": "again", "source": "primary", "attempts": 2}
        """),
    ],
    hints=[
        (0, "solution.py catches Exception and loops. Separate the three error types in errors.py first: only two of them deserve a retry."),
        (10, "Record start = clock() and derive the remaining budget from it before every attempt and every sleep."),
        (25, "Decide how many primary attempts this call may make from the breaker: 3 when closed, 0 while open, 1 after OPEN_SECONDS."),
        (40, "Count consecutive failures in the breaker dict, set opened_at at three, and clear the dict on success."),
        (60, "Never sleep a wait that is >= the time left. After the loop raise DeadlineExceeded if nothing is left, otherwise call the fallback once."),
    ],
    solution=_CLIENT_SOLUTION,
    explanation="Timeouts, selective retry, fallback and a breaker keep a dependency's bad hour from becoming the customer's outage.",
    learn=["Deadline budgets", "Retry-After and backoff", "Circuit breakers", "Degraded modes"],
    limits=["Time is a controlled clock so the behaviour is exact; real clients add jitter to the backoff."],
)

# ---------------------------------------------------------------------------------------------- 20. acceptance
_ACCEPT_DATA = '''
"""The acceptance criteria and scope agreed at kickoff (read-only)."""

CRITERIA = [
    {"id": "AC1", "kind": "must", "metric": "answer_accuracy", "op": ">=", "threshold": 0.90},
    {"id": "AC2", "kind": "must", "metric": "p95_latency_ms", "op": "<=", "threshold": 3000},
    {"id": "AC3", "kind": "must", "metric": "restricted_leaks", "op": "<=", "threshold": 0},
    {"id": "AC4", "kind": "should", "metric": "weekly_active_share", "op": ">=", "threshold": 0.60},
]

SCOPE = {"included": {"billing_questions", "outage_status", "meter_reading_help"},
         "excluded": {"payment_plans", "disconnection_decisions"}}
'''

_ACCEPT_STARTER = '''
"""Decide whether the pilot is accepted.

decide(criteria, evidence, today) -> {"decision", "unmet": [ids], "conditions": [ids]}
    evidence = [{"metric", "value", "measured_on": "YYYY-MM-DD", "environment": "production"|"staging"}]
    For each metric use only the newest production measurement that is at most 14 days old. A criterion with no such
    measurement is not met.
    decision: "reject" if any must is unmet; else "accept_with_conditions" if any should is unmet; else "accept".
    unmet lists every unmet criterion id, sorted. conditions lists the unmet "should" ids, sorted, and is empty
    when the decision is "reject".

classify_request(topic, scope) -> "in_scope" | "excluded" | "change_request"
    A topic agreed as included, one agreed as excluded, or something new that needs a change request.
"""
from datetime import date


def decide(criteria, evidence, today):
    best = {}
    for e in evidence:
        best[e["metric"]] = e["value"]
    unmet = [c["id"] for c in criteria if best.get(c["metric"], 0) < c["threshold"]]
    return {"decision": "accept" if len(unmet) < 2 else "reject", "unmet": unmet, "conditions": []}


def classify_request(topic, scope):
    return "in_scope"
'''

_ACCEPT_SOLUTION = '''
from datetime import date


def decide(criteria, evidence, today):
    now = date.fromisoformat(today)
    latest = {}
    for e in evidence:
        when = date.fromisoformat(e["measured_on"])
        if e["environment"] != "production" or not 0 <= (now - when).days <= 14:
            continue
        if e["metric"] not in latest or when > latest[e["metric"]][0]:
            latest[e["metric"]] = (when, e["value"])
    unmet, must_failed = [], False
    for c in criteria:
        found = latest.get(c["metric"])
        met = found is not None and (found[1] >= c["threshold"] if c["op"] == ">=" else found[1] <= c["threshold"])
        if not met:
            unmet.append(c["id"])
            must_failed = must_failed or c["kind"] == "must"
    if must_failed:
        return {"decision": "reject", "unmet": sorted(unmet), "conditions": []}
    return {"decision": "accept_with_conditions" if unmet else "accept", "unmet": sorted(unmet), "conditions": sorted(unmet)}


def classify_request(topic, scope):
    if topic in scope["included"]:
        return "in_scope"
    return "excluded" if topic in scope["excluded"] else "change_request"
'''

add(
    slug="fde-acceptance-gate-tidewater", engagement=ENG, stage="Delivery", language="python",
    title="Tidewater wants to sign off on staging numbers from last month",
    difficulty="easy", minutes=30, xp=180,
    summary="Judge acceptance from recent production evidence against agreed criteria, and keep scope changes visible.",
    ticket="The steering group meets on Friday. Someone proposes accepting the pilot on staging numbers and adding payment "
           "plans 'while we are at it'. Produce the decision the contract supports.",
    objectives=["Use only recent production evidence",
                "Separate blocking criteria from conditions",
                "Tell an agreed topic from an excluded one and from a change request"],
    edit="solution.py",
    files={"contract.py": _ACCEPT_DATA, "solution.py": _ACCEPT_STARTER},
    prelude="""
        def e(metric, value, day="2026-12-20", env="production"):
            return {"metric": metric, "value": value, "measured_on": day, "environment": env}
        GOOD = [e("answer_accuracy", 0.93), e("p95_latency_ms", 2100), e("restricted_leaks", 0), e("weekly_active_share", 0.7)]
        TODAY = "2026-12-28"
    """,
    visible=[("everything met is accepted", """
        assert decide(CRITERIA, GOOD, TODAY) == {"decision": "accept", "unmet": [], "conditions": []}
    """)],
    hidden=[
        ("staging and stale numbers do not count", """
            runs = [e("answer_accuracy", 0.99, env="staging"), e("p95_latency_ms", 10, day="2026-12-13"),
                    e("restricted_leaks", 0, day="2026-12-14"), e("weekly_active_share", 0.7)]
            out = decide(CRITERIA, runs, TODAY)
            assert out == {"decision": "reject", "unmet": ["AC1", "AC2"], "conditions": []}, out
        """),
        ("the newest measurement wins in any order", """
            runs = GOOD + [e("p95_latency_ms", 9000, day="2026-12-27"), e("answer_accuracy", 0.1, day="2026-12-19")]
            for order in (runs, list(reversed(runs))):
                out = decide(CRITERIA, order, TODAY)
                assert out == {"decision": "reject", "unmet": ["AC2"], "conditions": []}, out
        """),
        ("a missed should is a condition", """
            runs = GOOD[:3] + [e("weekly_active_share", 0.4)]
            out = decide(CRITERIA, runs, TODAY)
            assert out == {"decision": "accept_with_conditions", "unmet": ["AC4"], "conditions": ["AC4"]}, out
        """),
        ("thresholds are inclusive and a leak rejects", """
            edge = [e("answer_accuracy", 0.90), e("p95_latency_ms", 3000), e("restricted_leaks", 0), e("weekly_active_share", 0.6)]
            assert decide(CRITERIA, edge, TODAY)["decision"] == "accept"
            assert decide(CRITERIA, edge + [e("restricted_leaks", 1, day="2026-12-21")], TODAY)["decision"] == "reject"
            assert decide(CRITERIA, [], TODAY)["unmet"] == ["AC1", "AC2", "AC3", "AC4"]
        """),
        ("scope is explicit", """
            assert classify_request("outage_status", SCOPE) == "in_scope"
            assert classify_request("payment_plans", SCOPE) == "excluded"
            assert classify_request("solar_tariffs", SCOPE) == "change_request"
        """),
    ],
    hints=[
        (0, "solution.py takes the last value it sees and treats every criterion as 'at least'. Read the op field in contract.py."),
        (10, "Filter evidence first: environment production, and (today - measured_on).days between 0 and 14."),
        (25, "Keep the measurement with the latest date per metric, not the last one in the list."),
        (40, "Missing evidence means unmet. A latency or leak criterion must not pass just because no number exists."),
        (60, "Any unmet must gives reject with empty conditions; otherwise unmet shoulds become the conditions."),
    ],
    solution=_ACCEPT_SOLUTION,
    explanation="Acceptance is a comparison of agreed criteria with evidence that reflects production now.",
    learn=["Acceptance criteria as data", "Evidence freshness", "Change control"],
    limits=["The criteria are agreed numbers; negotiating them is part of discovery, not of this check."],
)
