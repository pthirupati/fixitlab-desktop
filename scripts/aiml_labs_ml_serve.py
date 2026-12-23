"""Model-serving labs: feature parity, micro-batching, deadlines/retries, canary and rollback. Registered through aiml_labs_ml.add()."""
from __future__ import annotations

from aiml_labs_ml import _LCG, add

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# training/serving feature parity
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_SP_WORLD = _LCG + '''
import math

COUNTRIES = ["US", "GB", "DE", "FR", "IN"]


def train_features(req):
    """The feature pipeline the model was TRAINED with (offline job). Serving must reproduce it exactly."""
    days = req["ts_ms"] // 86_400_000
    return {
        "hour_utc": (req["ts_ms"] // 3_600_000) % 24,
        "is_weekend": 1 if (days + 3) % 7 >= 5 else 0,          # 1970-01-01 was a Thursday; Monday = 0
        "amount_log": math.log1p(min(req["amount_cents"] / 100.0, 10_000.0)),
        "country_idx": COUNTRIES.index(req["country"].upper()) if req["country"].upper() in COUNTRIES else len(COUNTRIES),
        "device_known": 0 if req["device"] is None else 1,
        "n_items": min(len(req["items"]), 20),
    }


def make_requests(n=120):
    g = LCG(8)
    base = 1_700_000_000_000
    out = []
    for i in range(n):
        out.append({"ts_ms": base + int(g.rand() * 14 * 86_400_000),
                    "amount_cents": int(g.rand() ** 3 * 2_000_000),
                    "country": ["us", "GB", "de", "Fr", "in", "BR", "JP"][int(g.rand() * 7)],
                    "device": None if g.rand() < 0.2 else ["ios", "android", ""][int(g.rand() * 3)],
                    "items": [0] * int(g.rand() * 30)})
    out.append({"ts_ms": 1_700_006_400_000 - 1, "amount_cents": 0, "country": "US", "device": "", "items": []})
    out.append({"ts_ms": 1_700_006_400_000, "amount_cents": 99_999_999_999, "country": "xx", "device": None, "items": [0] * 25})
    return out
'''

_SP_STARTER = '''"""The fraud model scores 0.93 AUC offline and behaves like a stranger in production. The serving code re-implements the
training feature pipeline by hand, and it drifted. Make serving reproduce training, then prove it with a parity report.

Edit the functions in this section. Run prints how many of the 122 logged requests each feature gets wrong.
"""
import math

COUNTRIES = ["US", "GB", "DE", "FR", "IN"]


def serve_features(req):
    """Must return exactly the dict train_features(req) returns (see the lab world for the training pipeline)."""
    return {
        "hour_utc": (req["ts_ms"] // 3600) % 24,
        "amount_log": math.log1p(req["amount_cents"]),
        "country_idx": COUNTRIES.index(req["country"]),
        "device_known": int(bool(req["device"])),
        "n_items": len(req["items"]),
    }


def parity_report(pairs, serve_fn, tol=1e-9):
    """pairs: list of (request, expected_feature_dict). Return {feature_name: number_of_mismatching_requests}, only for
    features with at least one mismatch.

    A feature mismatches when it is missing from serve_fn's output, present but not in `expected`, or differs by more
    than tol (NaN never matches). When serve_fn raises, count the request under the key "__error__" and carry on."""
    return {}
'''

_SP_REF = '''"""The fraud model scores 0.93 AUC offline and behaves like a stranger in production. The serving code re-implements the
training feature pipeline by hand, and it drifted. Make serving reproduce training, then prove it with a parity report.

Edit the functions in this section. Run prints how many of the 122 logged requests each feature gets wrong.
"""
import math

COUNTRIES = ["US", "GB", "DE", "FR", "IN"]


def serve_features(req):
    days = req["ts_ms"] // 86_400_000
    country = req["country"].upper()
    return {
        "hour_utc": (req["ts_ms"] // 3_600_000) % 24,
        "is_weekend": 1 if (days + 3) % 7 >= 5 else 0,
        "amount_log": math.log1p(min(req["amount_cents"] / 100.0, 10_000.0)),
        "country_idx": COUNTRIES.index(country) if country in COUNTRIES else len(COUNTRIES),
        "device_known": 0 if req["device"] is None else 1,
        "n_items": min(len(req["items"]), 20),
    }


def parity_report(pairs, serve_fn, tol=1e-9):
    bad = {}
    for req, expected in pairs:
        try:
            got = serve_fn(req)
        except Exception:
            bad["__error__"] = bad.get("__error__", 0) + 1
            continue
        for name in set(expected) | set(got):
            if name not in expected or name not in got or not abs(got[name] - expected[name]) <= tol:
                bad[name] = bad.get(name, 0) + 1
    return bad
'''

_SP_DEMO = '''
reqs = make_requests()
pairs = [(r, train_features(r)) for r in reqs]
print("requests:", len(reqs))
print("parity_report ->", parity_report(pairs, serve_features))
'''

add(dict(
    slug="ml-serving-parity", title="Training/serving skew: the feature code re-implemented by hand drifted", category="Fix",
    difficulty="medium", minutes=30, xp=170,
    summary="Make a serving-side feature function reproduce the training pipeline exactly (time units, weekday, scaling and clipping, case, unknown categories, None) and build the parity report that proves it.",
    symptom="Offline AUC 0.93, online the model flags nothing sensible: hour of day is wrong, amounts are 100x off, lowercase countries crash and the weekend flag is missing.",
    instructions=(
        "In solution.py:\n"
        "  serve_features(req): return exactly the dict that train_features(req) (read it in the lab world) returns.\n"
        "  parity_report(pairs, serve_fn, tol=1e-9): {feature: mismatching request count}, features with zero mismatches omitted; "
        "missing/extra features and exceptions ('__error__') count; NaN never matches.\n"
        "Success = parity_report over the logged requests is {}."),
    learner_starter=_SP_STARTER, learner_ref=_SP_REF, world=_SP_WORLD, demo=_SP_DEMO,
    visible=[
        ("serving reproduces the training features on the logged requests", '''
            for r in W.make_requests():
                assert serve_features(r) == W.train_features(r), (r, serve_features(r), W.train_features(r))
        '''),
        ("parity_report counts mismatches per feature", '''
            pairs = [({"x": i}, {"a": 1.0, "b": 2.0}) for i in range(3)]
            rep = parity_report(pairs, lambda r: {"a": 1.0, "b": 2.5 if r["x"] else 2.0})
            assert rep == {"b": 2}, rep
        '''),
    ],
    hidden=[
        ("hour of day and weekday come from the millisecond timestamp in UTC", '''
            r = {"ts_ms": 1_700_006_400_000, "amount_cents": 0, "country": "US", "device": "x", "items": []}
            f = serve_features(r)
            assert f["hour_utc"] == (1_700_006_400_000 // 3_600_000) % 24 and f["is_weekend"] == W.train_features(r)["is_weekend"]
            sat = {"ts_ms": 1_700_265_600_000, "amount_cents": 1, "country": "US", "device": "x", "items": []}
            assert serve_features(sat)["is_weekend"] == 1 and serve_features(sat) == W.train_features(sat)
        '''),
        ("amounts are converted to dollars, capped at 10000 and log1p-scaled", '''
            r = {"ts_ms": 1_700_000_000_000, "amount_cents": 99_999_999_999, "country": "US", "device": None, "items": []}
            import math
            assert abs(serve_features(r)["amount_log"] - math.log1p(10_000.0)) < 1e-12
            r["amount_cents"] = 12_345
            assert abs(serve_features(r)["amount_log"] - math.log1p(123.45)) < 1e-12
        '''),
        ("country matching ignores case and unknown countries share one bucket", '''
            base = {"ts_ms": 1_700_000_000_000, "amount_cents": 1, "device": None, "items": []}
            assert serve_features(dict(base, country="de"))["country_idx"] == 2
            assert serve_features(dict(base, country="Fr"))["country_idx"] == 3
            assert serve_features(dict(base, country="BR"))["country_idx"] == 5 == serve_features(dict(base, country="xx"))["country_idx"]
        '''),
        ("an empty-string device is known, None is not; the item count is capped at 20", '''
            base = {"ts_ms": 1_700_000_000_000, "amount_cents": 1, "country": "US", "items": []}
            assert serve_features(dict(base, device=""))["device_known"] == 1
            assert serve_features(dict(base, device=None))["device_known"] == 0
            assert serve_features(dict(base, device="a", items=[0] * 50))["n_items"] == 20
            assert serve_features(dict(base, device="a", items=[0] * 7))["n_items"] == 7
        '''),
        ("the output has exactly the training feature names", '''
            r = W.make_requests()[0]
            assert set(serve_features(r)) == set(W.train_features(r))
        '''),
        ("parity_report is empty for a faithful implementation and flags a drifted one per feature", '''
            pairs = [(r, W.train_features(r)) for r in W.make_requests()]
            assert parity_report(pairs, serve_features) == {}
            drifted = lambda r: dict(W.train_features(r), hour_utc=(r["ts_ms"] // 3600) % 24)
            rep = parity_report(pairs, drifted)
            assert list(rep) == ["hour_utc"] and 0 < rep["hour_utc"] <= len(pairs), rep
        '''),
        ("parity_report counts missing features, extra features, NaN and exceptions", '''
            nan = float("nan")
            pairs = [({"i": i}, {"a": 1.0, "b": 2.0}) for i in range(4)]
            def serve(r):
                i = r["i"]
                if i == 0:
                    raise KeyError("boom")
                if i == 1:
                    return {"a": 1.0}
                if i == 2:
                    return {"a": nan, "b": 2.0}
                return {"a": 1.0, "b": 2.0, "c": 9.0}
            rep = parity_report(pairs, serve)
            assert rep == {"__error__": 1, "b": 1, "a": 1, "c": 1}, rep
        '''),
        ("tol is honoured", '''
            pairs = [({}, {"a": 1.0})]
            assert parity_report(pairs, lambda r: {"a": 1.0 + 1e-6}) == {"a": 1}
            assert parity_report(pairs, lambda r: {"a": 1.0 + 1e-6}, tol=1e-3) == {}
        '''),
    ],
    hints=[
        (0, "Run it. parity_report returns {} no matter what, so the skew is invisible, and serve_features disagrees with train_features on nearly every feature. Fix the report first, then let it guide the fixes."),
        (10, "Compare the two implementations line by line. Training reads ts_ms in milliseconds in UTC, converts cents to dollars, caps and log-scales the amount, upper-cases the country and gives unknown values a bucket, treats None (not '') as no device and caps the item count."),
        (25, "hour_utc is (ts_ms // 3_600_000) % 24, not // 3600; amount_log is math.log1p(min(amount_cents / 100.0, 10_000.0)); n_items is min(len(req['items']), 20). Each is a unit or clipping mistake that offline metrics never see."),
        (40, "is_weekend needs the day number: days = ts_ms // 86_400_000 and 1 if (days + 3) % 7 >= 5 else 0 (the epoch started on a Thursday). country_idx uses req['country'].upper(), COUNTRIES.index and len(COUNTRIES) as the unknown bucket; device_known is 0 if req['device'] is None else 1."),
        (60, "parity_report: for each (req, expected) call serve_fn in try/except (count '__error__'), loop over set(expected) | set(got) and count a name when it is missing on either side or not abs(got[name] - expected[name]) <= tol; the negated <= makes NaN count as a mismatch."),
    ],
    explanation=("Training/serving skew is the most common silent ML production bug. Two code paths compute 'the same' features and diverge on "
                 "units, time zones, clipping, case sensitivity, unknown categories and None handling. The offline metric cannot see it because it only "
                 "ever uses the training path. The fixes are to share code where possible and to run a parity check on logged requests in CI and in "
                 "production so drift becomes a failing test, not a mystery."),
    learn=["Common sources of training/serving skew", "Unit and time-zone discipline for timestamps",
           "Handling unknown categories and None the same way in both paths", "Building a feature parity check"],
    limits=["The 'training pipeline' is a Python function in the lab world; real systems usually compare against a feature store or a logged offline dataset.",
            "Six features, synthetic requests."],
))

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# dynamic micro-batching
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_MB_WORLD = _LCG + '''
def make_arrivals(n=60):
    """(arrival_ms, request_id) pairs: a quiet period, a burst and a trickle."""
    g = LCG(14)
    t, out = 0, []
    for i in range(n):
        gap = 40 if i < 20 else (2 if i < 40 else 25)
        t += 1 + int(g.rand() * gap)
        out.append((t, "r%02d" % i))
    return out
'''

_MB_STARTER = '''"""The GPU sits at 9% utilisation because every request is its own batch of one, and the 'batching' knob nobody wired up would
add unbounded latency if it were: a request must never wait longer than max_wait_ms for companions.

Edit the functions in this section. Run prints the batching plan statistics for a few settings.
"""
import math


def plan_batches(arrivals, max_batch, max_wait_ms):
    """arrivals: list of (arrival_ms, request_id). Return [(flush_ms, [request_ids...]), ...] in flush order.

    A batch opens at its first arrival t0. Later arrivals join while the batch has room AND arrive strictly before
    t0 + max_wait_ms (an arrival exactly at the deadline starts a NEW batch). The batch is flushed at the arrival time of its
    max_batch-th request when it fills, otherwise at t0 + max_wait_ms. Sort the input by (time, id) first.
    ValueError for max_batch < 1 or max_wait_ms < 0."""
    return [(t, [rid]) for t, rid in arrivals]


def wait_stats(arrivals, batches):
    """Per-request wait = flush_ms - arrival_ms. Return {"n_batches", "mean_batch_size", "mean_wait", "max_wait", "p95_wait"}
    where p95_wait is the nearest-rank percentile: sorted waits[ceil(0.95 * n) - 1]."""
    return {"n_batches": len(batches), "mean_batch_size": 1.0, "mean_wait": 0.0, "max_wait": 0, "p95_wait": 0}


def tune_max_wait(arrivals, max_batch, candidates, p95_budget_ms):
    """Pick the candidate max_wait_ms with the largest mean_batch_size among those whose p95_wait <= p95_budget_ms
    (a tie goes to the smaller wait). Return None when no candidate fits the budget."""
    return candidates[0]
'''

_MB_REF = '''"""The GPU sits at 9% utilisation because every request is its own batch of one, and the 'batching' knob nobody wired up would
add unbounded latency if it were: a request must never wait longer than max_wait_ms for companions.

Edit the functions in this section. Run prints the batching plan statistics for a few settings.
"""
import math


def plan_batches(arrivals, max_batch, max_wait_ms):
    if max_batch < 1 or max_wait_ms < 0:
        raise ValueError("max_batch must be >= 1 and max_wait_ms >= 0")
    batches, cur, t0 = [], [], None
    for t, rid in sorted(arrivals):
        if cur and t >= t0 + max_wait_ms:
            batches.append((t0 + max_wait_ms, cur))
            cur = []
        if not cur:
            t0 = t
        cur.append(rid)
        if len(cur) == max_batch:
            batches.append((t, cur))
            cur = []
    if cur:
        batches.append((t0 + max_wait_ms, cur))
    return batches


def wait_stats(arrivals, batches):
    at = {rid: t for t, rid in arrivals}
    waits = sorted(flush - at[rid] for flush, ids in batches for rid in ids)
    n = len(waits)
    return {"n_batches": len(batches), "mean_batch_size": n / len(batches), "mean_wait": sum(waits) / n,
            "max_wait": waits[-1], "p95_wait": waits[math.ceil(0.95 * n) - 1]}


def tune_max_wait(arrivals, max_batch, candidates, p95_budget_ms):
    best = None
    for c in sorted(candidates):
        s = wait_stats(arrivals, plan_batches(arrivals, max_batch, c))
        if s["p95_wait"] <= p95_budget_ms and (best is None or s["mean_batch_size"] > best[0]):
            best = (s["mean_batch_size"], c)
    return None if best is None else best[1]
'''

_MB_DEMO = '''
arr = make_arrivals()
for wait in (0, 10, 50, 200):
    b = plan_batches(arr, 8, wait)
    print("max_wait=%-4d batches=%-3d sizes=%s" % (wait, len(b), [len(ids) for _, ids in b][:12]))
print("tune_max_wait for p95 <= 30ms ->", tune_max_wait(arr, 8, [0, 5, 10, 20, 50, 100, 200], 30))
'''

add(dict(
    slug="ml-microbatch-latency", title="Dynamic micro-batching: fill the GPU without breaking the latency budget", category="Build",
    difficulty="medium", minutes=30, xp=170,
    summary="Implement a size-or-timeout batching plan with exact boundary rules, measure per-request waiting with nearest-rank percentiles, and tune max_wait_ms against a p95 budget.",
    symptom="Throughput is bound by per-request overhead (batches of one) and the last attempt at batching made tail latency unbounded.",
    instructions=(
        "In solution.py:\n"
        "  plan_batches(arrivals, max_batch, max_wait_ms): flush when the batch is full or at first arrival + max_wait_ms; an arrival "
        "exactly at the deadline opens a new batch.\n"
        "  wait_stats(arrivals, batches): n_batches, mean_batch_size, mean_wait, max_wait and the nearest-rank p95_wait.\n"
        "  tune_max_wait(arrivals, max_batch, candidates, p95_budget_ms): best mean batch size within the p95 budget, ties to the smaller wait, None if none fits."),
    learner_starter=_MB_STARTER, learner_ref=_MB_REF, world=_MB_WORLD, demo=_MB_DEMO,
    visible=[
        ("a batch flushes when it is full, at the arrival of its last member", '''
            b = plan_batches([(0, "a"), (1, "b"), (2, "c"), (3, "d")], 2, 100)
            assert b == [(1, ["a", "b"]), (3, ["c", "d"])], b
        '''),
        ("a lonely request flushes at its deadline", '''
            assert plan_batches([(10, "a")], 4, 25) == [(35, ["a"])]
        '''),
    ],
    hidden=[
        ("an arrival exactly at the deadline starts a new batch; one just before joins", '''
            assert plan_batches([(0, "a"), (10, "b")], 8, 10) == [(10, ["a"]), (20, ["b"])]
            assert plan_batches([(0, "a"), (9, "b")], 8, 10) == [(10, ["a", "b"])]
        '''),
        ("no request waits longer than max_wait_ms and every request appears exactly once", '''
            arr = W.make_arrivals()
            for wait in (5, 20, 100):
                b = plan_batches(arr, 8, wait)
                ids = [rid for _, group in b for rid in group]
                assert sorted(ids) == sorted(r for _, r in arr)
                at = {r: t for t, r in arr}
                assert all(f - at[r] <= wait for f, group in b for r in group)
                assert all(len(group) <= 8 for _, group in b)
        '''),
        ("flush times are non-decreasing and unsorted input is sorted first", '''
            arr = [(5, "c"), (0, "a"), (2, "b"), (30, "d")]
            b = plan_batches(arr, 3, 10)
            assert b == [(5, ["a", "b", "c"]), (40, ["d"])], b
            flushes = [f for f, _ in b]
            assert flushes == sorted(flushes)
        '''),
        ("max_wait 0 means batches of one; invalid settings raise ValueError", '''
            assert [len(g) for _, g in plan_batches(W.make_arrivals(), 8, 0)] == [1] * 60
            for mb, mw in ((0, 10), (4, -1)):
                try:
                    plan_batches([(0, "a")], mb, mw)
                except ValueError:
                    continue
                raise AssertionError("expected ValueError for %r" % ((mb, mw),))
        '''),
        ("wait_stats: means, maxima and the nearest-rank p95", '''
            arr = [(0, "a"), (4, "b"), (6, "c"), (30, "d")]
            b = plan_batches(arr, 3, 10)
            s = wait_stats(arr, b)
            assert s["n_batches"] == 2 and abs(s["mean_batch_size"] - 2.0) < 1e-12
            assert s["max_wait"] == 10 and abs(s["mean_wait"] - (6 + 2 + 0 + 10) / 4) < 1e-12
            arr2 = [(0, "r%d" % i) for i in range(20)]
            # all 20 arrive at t=0 and flush at 0 + 3 (batches of 3,3,...): waits are 0 for full batches
            s2 = wait_stats(arr2, plan_batches(arr2, 4, 7))
            assert s2["p95_wait"] == 0 and s2["n_batches"] == 5
        '''),
        ("the p95 uses the nearest-rank rule, not an interpolation", '''
            arr = [(0, "a")] + [(100 + i, "b%d" % i) for i in range(19)]
            b = [(10, ["a"])] + [(100 + 18, ["b%d" % i for i in range(19)])]
            s = wait_stats(arr, b)
            # 20 waits: one 10, then 19 waits 18 - i (18 down to 0); sorted ascending the 19th value (ceil(.95*20)) is 17
            assert s["p95_wait"] == 17, s
        '''),
        ("p95 with ten requests: nearest rank picks the largest wait", '''
            arr = [(i, "r%d" % i) for i in range(10)]
            s = wait_stats(arr, plan_batches(arr, 10, 50))
            assert s["n_batches"] == 1 and s["p95_wait"] == 9 and s["max_wait"] == 9, s
        '''),
        ("tune_max_wait takes the largest mean batch within the p95 budget, ties to the smaller wait", '''
            arr = W.make_arrivals()
            assert tune_max_wait(arr, 8, [200], 5) is None
            pick = tune_max_wait(arr, 8, [0, 5, 10, 20, 50, 100, 200], 30)
            assert pick is not None and pick > 0
            s = wait_stats(arr, plan_batches(arr, 8, pick))
            assert s["p95_wait"] <= 30
            for c in (0, 5, 10, 20, 50, 100, 200):
                sc = wait_stats(arr, plan_batches(arr, 8, c))
                if sc["p95_wait"] <= 30:
                    assert sc["mean_batch_size"] <= s["mean_batch_size"] + 1e-12
            sparse = [(0, "a"), (1000, "b")]
            assert tune_max_wait(sparse, 8, [20, 10], 100) == 10, "a tie must go to the smaller wait"
        '''),
    ],
    hints=[
        (0, "Run it. plan_batches makes a batch of one per request, so the batch sizes never exceed 1 and wait_stats reports no waiting at all. All three functions are stubs."),
        (10, "A micro-batcher has two flush triggers: the batch is full, or the OLDEST request in it has waited max_wait_ms. The deadline belongs to the first arrival, not to the last one."),
        (25, "plan_batches: loop over sorted(arrivals), keep `cur` and `t0`; before adding an arrival close the batch with batches.append((t0 + max_wait_ms, cur)) when t >= t0 + max_wait_ms; after adding, flush at time t when len(cur) == max_batch; flush the remainder at t0 + max_wait_ms."),
        (40, "wait_stats: map request_id to arrival time, compute flush - arrival for each request, sort the waits and take waits[math.ceil(0.95 * n) - 1] for p95_wait; mean_batch_size is n / len(batches)."),
        (60, "tune_max_wait: for c in sorted(candidates) compute wait_stats(arrivals, plan_batches(arrivals, max_batch, c)); keep c only when p95_wait <= p95_budget_ms and its mean_batch_size is strictly greater than the best so far (strict > keeps the smaller wait on ties); return None if nothing fits."),
    ],
    explanation=("Dynamic batching trades latency for throughput: accelerators are efficient on large batches, users are not willing to wait for "
                 "companions. The standard compromise is 'flush when full or when the oldest request has waited max_wait_ms', which bounds the added "
                 "latency by construction. Boundaries must be exact (a request arriving at the deadline cannot be late-joined), and the knob should be "
                 "tuned against a percentile budget, using a well-defined percentile rule."),
    learn=["Size-or-timeout batching and why it bounds latency", "Exact boundary rules for deadlines",
           "Nearest-rank percentiles", "Tuning a batching window against a latency budget"],
    limits=["A discrete-event plan over arrival timestamps, not a live server; model compute time is ignored.",
            "Real batchers also pad to shape buckets and handle priorities."],
))

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# deadlines, retries and fallbacks
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_DL_WORLD = '''
class FakeClock:
    def __init__(self):
        self.t = 0

    def now(self):
        return self.t

    def sleep(self, ms):
        self.t += ms


def scripted_service(clock, script, err):
    """Each call consumes one step: ("ok", latency_ms, value) | ("error", latency_ms) | ("bad", latency_ms) (non-retryable).
    `err` is the retryable exception class (the ServiceError of the client in solution.py). The service honours the timeout
    it is given: if the step needs longer, the clock advances by exactly `timeout_ms` and TimeoutError is raised."""
    steps = list(script)

    def call(features, timeout_ms):
        kind, latency, *rest = steps.pop(0)
        if latency > timeout_ms:
            clock.sleep(timeout_ms)
            raise TimeoutError("no answer within %d ms" % timeout_ms)
        clock.sleep(latency)
        if kind == "ok":
            return rest[0]
        if kind == "error":
            raise err("503")
        raise ValueError("400 bad request")
    call.remaining = lambda: len(steps)
    return call
'''

_DL_STARTER = '''"""The ranking service has a 200 ms SLO. When the model server hiccups the caller retries with a fixed one-second timeout, waits
a fixed 100 ms between tries and never gives up, so a slow dependency turns into an outage. Put a budget around the call.

Edit the function in this section. Run replays three scripted incidents.
"""


class ServiceError(Exception):
    """A fast, retryable failure (HTTP 503 from the model server)."""


def predict_with_budget(service, features, budget_ms, clock, retries=2, backoff_ms=10, fallback=None):
    """Call service(features, timeout_ms) within an overall budget of budget_ms (use clock.now() / clock.sleep(ms)).

    Return {"value", "source", "attempts", "elapsed_ms", "reason"} where source is "model" or "fallback" and reason is None
    for "model" and otherwise one of "timeout", "errors", "budget".

    * every attempt gets timeout_ms = the budget still left (budget_ms - elapsed)
    * TimeoutError -> give up at once with the fallback (reason "timeout"); the budget is gone, retrying cannot help
    * ServiceError -> retry, at most `retries` extra attempts; sleep backoff_ms * 2**(attempts_so_far - 1) first, but never
      longer than the budget still left; after the last attempt fall back (reason "errors")
    * if the budget is used up before an attempt starts -> fallback (reason "budget")
    * any other exception (a bad request) is a bug in the caller: let it propagate, do not retry
    elapsed_ms is always <= budget_ms."""
    attempts = 0
    while True:
        attempts += 1
        try:
            value = service(features, 1000)
            return {"value": value, "source": "model", "attempts": attempts, "elapsed_ms": clock.now(), "reason": None}
        except Exception:
            if attempts >= 5:
                raise
            clock.sleep(100)
'''

_DL_REF = '''"""The ranking service has a 200 ms SLO. When the model server hiccups the caller retries with a fixed one-second timeout, waits
a fixed 100 ms between tries and never gives up, so a slow dependency turns into an outage. Put a budget around the call.

Edit the function in this section. Run replays three scripted incidents.
"""


class ServiceError(Exception):
    """A fast, retryable failure (HTTP 503 from the model server)."""


def predict_with_budget(service, features, budget_ms, clock, retries=2, backoff_ms=10, fallback=None):
    start = clock.now()
    attempts = 0

    def out(value, source, reason):
        return {"value": value, "source": source, "attempts": attempts, "elapsed_ms": clock.now() - start, "reason": reason}

    while True:
        remaining = budget_ms - (clock.now() - start)
        if remaining <= 0:
            return out(fallback, "fallback", "budget")
        attempts += 1
        try:
            return out(service(features, remaining), "model", None)
        except TimeoutError:
            return out(fallback, "fallback", "timeout")
        except ServiceError:
            if attempts > retries:
                return out(fallback, "fallback", "errors")
            left = budget_ms - (clock.now() - start)
            clock.sleep(max(0, min(backoff_ms * 2 ** (attempts - 1), left)))
'''

_DL_DEMO = '''
for name, script in (("healthy", [("ok", 30, 0.9)]), ("one 503 then ok", [("error", 5), ("ok", 30, 0.8)]),
                     ("slow model", [("ok", 900, 0.7)])):
    clock = FakeClock()
    svc = scripted_service(clock, script, ServiceError)
    try:
        res = predict_with_budget(svc, {"x": 1}, 200, clock, fallback=0.5)
    except Exception as exc:
        res = "crashed: %r" % (exc,)
    print("%-16s %s" % (name, res))
'''

add(dict(
    slug="ml-inference-deadline", title="Inference deadlines: budgeted retries with backoff and a safe fallback", category="Build",
    difficulty="hard", minutes=35, xp=220,
    summary="Wrap a model call in an overall time budget: shrinking per-attempt timeouts, capped exponential backoff for retryable errors only, a defined fallback, and never exceeding the SLO.",
    symptom="A slow model server turns every request into a 1 s hang, retries pile on, and the page that only needed a ranking shows an error instead of the default order.",
    instructions=(
        "Implement predict_with_budget in solution.py (the docstring lists every rule): the attempt timeout is the budget still left, "
        "timeouts fall back immediately, 503s retry with capped exponential backoff, bad requests propagate, "
        "and elapsed_ms never exceeds budget_ms. Time comes from the clock you are given, so the grader replays incidents exactly."),
    learner_starter=_DL_STARTER, learner_ref=_DL_REF, world=_DL_WORLD, demo=_DL_DEMO,
    visible=[
        ("a healthy call returns the model value in one attempt", '''
            c = W.FakeClock()
            r = predict_with_budget(W.scripted_service(c, [("ok", 30, 0.9)], ServiceError), {}, 200, c, fallback=0.5)
            assert r == {"value": 0.9, "source": "model", "attempts": 1, "elapsed_ms": 30, "reason": None}, r
        '''),
        ("a slow model falls back at the budget instead of hanging", '''
            c = W.FakeClock()
            r = predict_with_budget(W.scripted_service(c, [("ok", 900, 0.7)], ServiceError), {}, 200, c, fallback=0.5)
            assert r["source"] == "fallback" and r["reason"] == "timeout" and r["elapsed_ms"] == 200 and r["value"] == 0.5, r
        '''),
    ],
    hidden=[
        ("a 503 is retried after a backoff and the later success is returned", '''
            c = W.FakeClock()
            r = predict_with_budget(W.scripted_service(c, [("error", 5), ("ok", 30, 0.8)], ServiceError), {}, 200, c, backoff_ms=10)
            assert r["source"] == "model" and r["value"] == 0.8 and r["attempts"] == 2, r
            assert r["elapsed_ms"] == 5 + 10 + 30, r
        '''),
        ("backoff doubles per retry and the retry count is capped", '''
            c = W.FakeClock()
            svc = W.scripted_service(c, [("error", 1)] * 3 + [("ok", 1, 1.0)], ServiceError)
            r = predict_with_budget(svc, {}, 500, c, retries=2, backoff_ms=10, fallback=-1)
            assert r["source"] == "fallback" and r["reason"] == "errors" and r["attempts"] == 3 and r["value"] == -1, r
            assert r["elapsed_ms"] == 1 + 10 + 1 + 20 + 1, r
            assert svc.remaining() == 1, "no more than retries + 1 calls may be made"
        '''),
        ("each attempt is given only the budget that is left", '''
            c = W.FakeClock()
            seen = []
            def svc(features, timeout_ms):
                seen.append(timeout_ms)
                c.sleep(40)
                raise ServiceError("503")
            predict_with_budget(svc, {}, 200, c, retries=2, backoff_ms=10)
            assert seen == [200, 200 - 40 - 10, 200 - 40 - 10 - 40 - 20], seen
        '''),
        ("backoff never sleeps past the budget and elapsed stays within it", '''
            c = W.FakeClock()
            svc = W.scripted_service(c, [("error", 90), ("error", 90), ("ok", 5, 1.0)], ServiceError)
            r = predict_with_budget(svc, {}, 100, c, retries=5, backoff_ms=50, fallback=0)
            assert r["elapsed_ms"] <= 100, r
            assert r["source"] == "fallback" and r["reason"] == "budget", r
        '''),
        ("a timeout is not retried even when retries remain", '''
            c = W.FakeClock()
            svc = W.scripted_service(c, [("ok", 500, 1.0), ("ok", 1, 2.0)], ServiceError)
            r = predict_with_budget(svc, {}, 100, c, retries=3, fallback="default")
            assert r["reason"] == "timeout" and r["attempts"] == 1 and svc.remaining() == 1, r
        '''),
        ("a bad request propagates immediately and is never retried", '''
            c = W.FakeClock()
            svc = W.scripted_service(c, [("bad", 2), ("ok", 1, 1.0)], ServiceError)
            try:
                predict_with_budget(svc, {}, 100, c, retries=3)
            except ValueError:
                assert svc.remaining() == 1
            else:
                raise AssertionError("ValueError must propagate")
        '''),
        ("elapsed time is measured from the moment of the call, not from clock zero", '''
            c = W.FakeClock()
            c.sleep(5000)
            r = predict_with_budget(W.scripted_service(c, [("error", 7), ("ok", 11, 1.0)], ServiceError), {}, 200, c, backoff_ms=10)
            assert r["elapsed_ms"] == 7 + 10 + 11 and r["source"] == "model", r
        '''),
        ("a zero or exhausted budget never calls the service", '''
            c = W.FakeClock()
            svc = W.scripted_service(c, [("ok", 1, 1.0)], ServiceError)
            r = predict_with_budget(svc, {}, 0, c, fallback="d")
            assert r == {"value": "d", "source": "fallback", "attempts": 0, "elapsed_ms": 0, "reason": "budget"}, r
            assert svc.remaining() == 1
        '''),
    ],
    hints=[
        (0, "Run it. The 'slow model' incident returns after a fixed 1000 ms timeout and the 503 case sleeps a fixed 100 ms; nothing is bounded by the 200 ms budget and failures are swallowed by a bare except."),
        (10, "Think in one budget: elapsed time is clock.now() - start, and EVERY attempt's timeout is budget_ms minus that. Retrying after a timeout cannot help because the budget is spent, so only ServiceError is retryable."),
        (25, "Structure: loop; compute remaining = budget_ms - (clock.now() - start); if remaining <= 0 return the fallback with reason 'budget' (attempts unchanged); attempts += 1; call service(features, remaining) inside try with separate except TimeoutError and except ServiceError clauses."),
        (40, "On ServiceError: if attempts > retries return the fallback with reason 'errors'; otherwise sleep backoff_ms * 2 ** (attempts - 1) but cap it with the budget still left, clock.sleep(max(0, min(wait, left))), then loop. Do not catch ValueError, it must propagate."),
        (60, "Build every return through one helper that reports value, source, attempts and elapsed_ms = clock.now() - start; the service itself advances the clock only by min(latency, timeout), which is why elapsed_ms can never exceed budget_ms."),
    ],
    explanation=("A model call without a deadline is an unbounded dependency. The caller owns an end-to-end SLO (budget_ms) and must spend it deliberately: "
                 "per-attempt timeouts shrink with the remaining budget, retries only make sense for fast transient errors, backoff is exponential "
                 "and capped by the budget, and a defined fallback (a default ranking, a cached score) keeps the feature useful. Programming errors "
                 "such as a malformed request must surface instead of being retried."),
    learn=["End-to-end budgets versus per-call timeouts", "Which errors are retryable", "Exponential backoff that respects a deadline",
           "Designing a fallback and reporting why it was used"],
    limits=["A manual clock and scripted services, so the incidents are exact; no threads or sockets.",
            "Real clients also add jitter to backoff and a circuit breaker; both are omitted to keep the arithmetic checkable."],
))

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# canary routing, promotion and rollback
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_CR_WORLD = '''
def request_ids(n=10000):
    return ["req-%05d" % i for i in range(n)]


def feed(router, version, n, errors, latency_ms):
    """Record n outcomes for `version`: the first `errors` of them fail."""
    for i in range(n):
        router.record(version, i >= errors, latency_ms + (i % 5))
'''

_CR_STARTER = '''"""Model v7 went to 100% of traffic on a Friday and its error rate tripled before anyone noticed. Ship through a canary with an
automatic rollback decision instead.

Edit the class in this section. Run exercises the router with a healthy and an unhealthy canary.
"""
import hashlib
import math


class ModelRouter:
    """Routes requests between a stable model version and an optional canary.

    route(request_id): the same id always goes to the same version. bucket = int.from_bytes(blake2b(id.encode(), digest_size=4).digest(), "big") % 100;
        canary when bucket < canary_pct, else stable.
    start_canary(version, pct): set the canary and clear its statistics (0 <= pct <= 100, else ValueError).
    record(version, ok, latency_ms): remember one outcome for that version.
    p95(version): nearest-rank 95th percentile latency (sorted[ceil(0.95 * n) - 1]).
    decide(min_requests=50, max_error_delta=0.02, max_latency_ratio=1.5): "hold" until the canary has min_requests outcomes;
        "rollback" if canary_error_rate > stable_error_rate + max_error_delta OR canary p95 > max_latency_ratio * stable p95;
        otherwise "promote". The stable version needs min_requests outcomes too, else "hold".
    promote(): the canary becomes stable (old stable kept as `previous`), canary cleared, pct 0. ValueError without a canary.
    rollback(): drop the canary and send all traffic to stable. ValueError without a canary.
    rollback_to_previous(): after a promotion, make `previous` stable again (ValueError when there is none).
    """

    def __init__(self, stable):
        self.stable = stable
        self.canary = None
        self.canary_pct = 0
        self.previous = None
        self.stats = {}

    def start_canary(self, version, pct):
        self.canary, self.canary_pct = version, pct

    def route(self, request_id):
        return self.canary if self.canary else self.stable

    def record(self, version, ok, latency_ms):
        self.stats.setdefault(version, []).append((ok, latency_ms))

    def p95(self, version):
        return 0

    def decide(self, min_requests=50, max_error_delta=0.02, max_latency_ratio=1.5):
        return "promote"

    def promote(self):
        self.stable = self.canary

    def rollback(self):
        self.canary_pct = 0

    def rollback_to_previous(self):
        self.stable = self.previous
'''

_CR_REF = '''"""Model v7 went to 100% of traffic on a Friday and its error rate tripled before anyone noticed. Ship through a canary with an
automatic rollback decision instead.

Edit the class in this section. Run exercises the router with a healthy and an unhealthy canary.
"""
import hashlib
import math


class ModelRouter:
    def __init__(self, stable):
        self.stable = stable
        self.canary = None
        self.canary_pct = 0
        self.previous = None
        self.stats = {}

    def start_canary(self, version, pct):
        if not 0 <= pct <= 100:
            raise ValueError("pct must be between 0 and 100")
        self.canary, self.canary_pct = version, pct
        self.stats[version] = []

    def route(self, request_id):
        bucket = int.from_bytes(hashlib.blake2b(request_id.encode(), digest_size=4).digest(), "big") % 100
        if self.canary is not None and bucket < self.canary_pct:
            return self.canary
        return self.stable

    def record(self, version, ok, latency_ms):
        self.stats.setdefault(version, []).append((ok, latency_ms))

    def p95(self, version):
        lat = sorted(l for _, l in self.stats.get(version, []))
        return lat[math.ceil(0.95 * len(lat)) - 1] if lat else 0

    def _error_rate(self, version):
        rows = self.stats.get(version, [])
        return sum(1 for ok, _ in rows if not ok) / len(rows) if rows else 0.0

    def decide(self, min_requests=50, max_error_delta=0.02, max_latency_ratio=1.5):
        if self.canary is None:
            raise ValueError("no canary running")
        if len(self.stats.get(self.canary, [])) < min_requests or len(self.stats.get(self.stable, [])) < min_requests:
            return "hold"
        if self._error_rate(self.canary) > self._error_rate(self.stable) + max_error_delta:
            return "rollback"
        if self.p95(self.canary) > max_latency_ratio * self.p95(self.stable):
            return "rollback"
        return "promote"

    def promote(self):
        if self.canary is None:
            raise ValueError("no canary to promote")
        self.previous, self.stable = self.stable, self.canary
        self.canary, self.canary_pct = None, 0

    def rollback(self):
        if self.canary is None:
            raise ValueError("no canary to roll back")
        self.canary, self.canary_pct = None, 0

    def rollback_to_previous(self):
        if self.previous is None:
            raise ValueError("no previous version")
        self.stable, self.previous = self.previous, None
'''

_CR_DEMO = '''
r = ModelRouter("v6")
r.start_canary("v7", 10)
ids = ["req-%05d" % i for i in range(2000)]
share = sum(1 for i in ids if r.route(i) == "v7") / len(ids)
print("canary share of 2000 requests: %.3f (asked for 0.10)" % share)
print("sticky:", all(r.route(i) == r.route(i) for i in ids[:50]))
for i in range(60):
    r.record("v6", i >= 1, 40 + i % 5)
    r.record("v7", i >= 9, 45 + i % 5)
print("decide ->", r.decide())
'''

add(dict(
    slug="ml-canary-rollback", title="Model versions: sticky canary routing, an automatic decision and rollback", category="Build",
    difficulty="hard", minutes=35, xp=220,
    summary="Build a router with deterministic hash-bucket canary traffic, a promote/rollback/hold gate on error-rate and latency, and a one-step rollback to the previous version.",
    symptom="Model v7 was switched to 100% on a Friday; its error rate tripled and there was no safe way back except a redeploy.",
    instructions=(
        "Implement ModelRouter in solution.py (the docstring lists exact rules): sticky blake2b-bucket routing, per-version statistics "
        "reset on start_canary, nearest-rank p95, decide() with hold/rollback/promote, promote(), rollback() and rollback_to_previous(). "
        "Invalid operations raise ValueError."),
    learner_starter=_CR_STARTER, learner_ref=_CR_REF, world=_CR_WORLD, demo=_CR_DEMO,
    visible=[
        ("routing is sticky and follows the requested percentage", '''
            r = ModelRouter("v6")
            r.start_canary("v7", 10)
            ids = W.request_ids(5000)
            first = [r.route(i) for i in ids]
            assert first == [r.route(i) for i in ids]
            share = first.count("v7") / len(ids)
            assert 0.08 < share < 0.12, share
        '''),
        ("an unhealthy canary is rolled back, a healthy one promoted", '''
            r = ModelRouter("v6"); r.start_canary("v7", 10)
            W.feed(r, "v6", 100, 1, 40); W.feed(r, "v7", 100, 20, 40)
            assert r.decide() == "rollback"
            r2 = ModelRouter("v6"); r2.start_canary("v7", 10)
            W.feed(r2, "v6", 100, 1, 40); W.feed(r2, "v7", 100, 2, 41)
            assert r2.decide() == "promote"
        '''),
    ],
    hidden=[
        ("0% sends everything to stable and 100% everything to the canary", '''
            r = ModelRouter("v6"); r.start_canary("v7", 0)
            assert {r.route(i) for i in W.request_ids(500)} == {"v6"}
            r.start_canary("v7", 100)
            assert {r.route(i) for i in W.request_ids(500)} == {"v7"}
        '''),
        ("the bucket is the documented blake2b digest, so routing is the same in every process", '''
            import hashlib
            r = ModelRouter("a"); r.start_canary("b", 30)
            for i in W.request_ids(300):
                bucket = int.from_bytes(hashlib.blake2b(i.encode(), digest_size=4).digest(), "big") % 100
                assert r.route(i) == ("b" if bucket < 30 else "a"), i
        '''),
        ("widening the canary only ADDS requests to it (nobody flips back to stable)", '''
            r = ModelRouter("a"); r.start_canary("b", 10)
            small = {i for i in W.request_ids(2000) if r.route(i) == "b"}
            r.start_canary("b", 40)
            big = {i for i in W.request_ids(2000) if r.route(i) == "b"}
            assert small < big
        '''),
        ("decide holds until both versions have enough traffic", '''
            r = ModelRouter("v6"); r.start_canary("v7", 10)
            W.feed(r, "v6", 100, 0, 40); W.feed(r, "v7", 49, 0, 40)
            assert r.decide() == "hold"
            W.feed(r, "v7", 1, 0, 40)
            assert r.decide() == "promote"
            r2 = ModelRouter("v6"); r2.start_canary("v7", 10)
            W.feed(r2, "v7", 100, 0, 40); W.feed(r2, "v6", 10, 0, 40)
            assert r2.decide() == "hold"
        '''),
        ("a latency regression alone triggers rollback, with the 1.5x ratio exact", '''
            r = ModelRouter("v6"); r.start_canary("v7", 10)
            W.feed(r, "v6", 100, 0, 100); W.feed(r, "v7", 100, 0, 148)
            assert r.p95("v6") == 104 and r.p95("v7") == 152
            assert r.decide() == "promote"
            r2 = ModelRouter("v6"); r2.start_canary("v7", 10)
            W.feed(r2, "v6", 100, 0, 100); W.feed(r2, "v7", 100, 0, 160)
            assert r2.decide() == "rollback"
        '''),
        ("the error-rate gate is relative to stable and exactly max_error_delta wide", '''
            r = ModelRouter("v6"); r.start_canary("v7", 10)
            W.feed(r, "v6", 100, 10, 40); W.feed(r, "v7", 100, 12, 40)
            assert r.decide() == "promote"
            W.feed(r, "v7", 0, 0, 40)
            r2 = ModelRouter("v6"); r2.start_canary("v7", 10)
            W.feed(r2, "v6", 100, 10, 40); W.feed(r2, "v7", 100, 13, 40)
            assert r2.decide() == "rollback"
            assert r2.decide(max_error_delta=0.05) == "promote"
        '''),
        ("p95 is the nearest-rank value", '''
            r = ModelRouter("a")
            for ms in range(1, 11):
                r.record("a", True, ms)
            assert r.p95("a") == 10
            for ms in range(11, 21):
                r.record("a", True, ms)
            assert r.p95("a") == 19 and r.p95("never-seen") == 0
        '''),
        ("rollback() returns all traffic to stable; promote() makes the canary stable and keeps the old one", '''
            r = ModelRouter("v6"); r.start_canary("v7", 50)
            r.rollback()
            assert r.canary is None and r.canary_pct == 0 and {r.route(i) for i in W.request_ids(200)} == {"v6"}
            r.start_canary("v7", 50)
            r.promote()
            assert (r.stable, r.previous, r.canary, r.canary_pct) == ("v7", "v6", None, 0)
            assert {r.route(i) for i in W.request_ids(200)} == {"v7"}
            r.rollback_to_previous()
            assert r.stable == "v6" and r.previous is None
        '''),
        ("start_canary resets that version's statistics and operations without a canary raise ValueError", '''
            r = ModelRouter("v6")
            for op in (r.promote, r.rollback, r.rollback_to_previous, r.decide):
                try:
                    op()
                except ValueError:
                    continue
                raise AssertionError("expected ValueError from %s" % op.__name__)
            r.start_canary("v7", 5)
            W.feed(r, "v7", 100, 90, 40)
            r.start_canary("v7", 5)
            assert r.stats["v7"] == []
            try:
                r.start_canary("v8", 101)
            except ValueError:
                pass
            else:
                raise AssertionError("pct 101 must raise ValueError")
        '''),
    ],
    hints=[
        (0, "Run it. route() ignores the percentage, decide() always says promote and the statistics are never compared. Start with routing: it must be deterministic per request id."),
        (10, "Sticky routing means a pure function of the request id: hash it with blake2b (not hash(), which changes per process), take the bucket modulo 100 and compare with canary_pct. Raising the percentage then only moves requests INTO the canary."),
        (25, "route: bucket = int.from_bytes(hashlib.blake2b(request_id.encode(), digest_size=4).digest(), 'big') % 100; return self.canary when a canary exists and bucket < self.canary_pct, else self.stable. start_canary validates 0 <= pct <= 100 and resets self.stats[version]."),
        (40, "decide: ValueError without a canary; 'hold' while len(self.stats[canary]) or len(self.stats[stable]) is below min_requests; 'rollback' when the canary error rate exceeds the stable rate plus max_error_delta or p95(canary) > max_latency_ratio * p95(stable); else 'promote'. p95 uses sorted latencies[math.ceil(0.95 * n) - 1]."),
        (60, "promote: self.previous, self.stable = self.stable, self.canary, then clear canary and canary_pct. rollback drops only the canary; rollback_to_previous swaps stable back to self.previous and clears it. Each raises ValueError when there is nothing to act on."),
    ],
    explanation=("Safe model rollout means exposing a small, stable slice of traffic to the new version, comparing it with the incumbent on the "
                 "metrics users feel (errors, tail latency) and acting automatically on the comparison. Determinism matters: a hash bucket keeps a user on "
                 "one version and makes widening the canary monotonic. The gate must wait for enough data on BOTH versions and must always have a "
                 "one-step way back."),
    learn=["Hash-bucket canary routing that is sticky and monotonic", "A promote / rollback / hold gate on errors and tail latency",
           "Why the gate needs a minimum sample on both arms", "Keeping the previous version for one-step rollback"],
    limits=["An in-memory router; real rollouts also use shadow traffic and statistical tests rather than fixed deltas.",
            "Latencies and error counts are fed by the grader, no real model is served."],
))
