"""Real "fix the bug" Python labs for the non-academy data-science scenarios.

41 scenarios (36 generic `data-science-lab-N`, 5 named `ds-*`) had a stub that raised
NotImplementedError and tests that were all `assert solution() is not None`, so
`def solution(): return 1` passed them. Each is rewritten as a lab with a BUGGY but runnable
starter, tests that assert real behaviour, and a reference solution.

Pure standard library (the grading sandbox is python:3.12-alpine: no pandas/numpy).

`NAMED[slug]` -> task for the 5 named labs. `GENERIC_TASKS` is a list of 12 tasks; generic lab
number i is assigned `GENERIC_TASKS[i % 12]` with variant `i // 12 + 1`. Variants of one task share
the bug and rules and differ in dataset flavour and numeric scale — they are drills of the same skill,
not distinct skills.

tests/test_data_science_fix_labs.py proves for every lab: starter FAILS, reference PASSES.
"""
from __future__ import annotations

FLAVOURS = [
    "retail orders", "support tickets", "sensor readings", "web hits", "hospital visits",
    "parcels", "quiz attempts", "transactions", "meter reads", "matches",
]


def _flavour(n: int, task_no: int) -> str:
    return FLAVOURS[(task_no + n * 3) % len(FLAVOURS)]


def _lab(*, title, fn, stub, reference, visible, hidden, instructions, symptom, hints):
    return dict(title=title, fn=fn, stub=stub, reference=reference, visible=visible,
                hidden=hidden, instructions=instructions, symptom=symptom, hints=hints)


# ── named labs ──────────────────────────────────────────────────────────────
def _datetime_parse(n=1):
    stub = '''\
from datetime import datetime, timedelta, timezone


def parse_ts(s):
    """Parse an ISO-8601 timestamp into an aware UTC datetime."""
    return datetime.strptime(s[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def day_key(s, tz_hours=0):
    """'YYYY-MM-DD' of the timestamp's calendar day in a zone `tz_hours` from UTC."""
    return parse_ts(s).astimezone(timezone(timedelta(hours=tz_hours))).strftime("%Y-%m-%d")
'''
    ref = '''\
from datetime import datetime, timedelta, timezone


def parse_ts(s):
    s = s.strip()
    if s[-1:] in ("Z", "z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def day_key(s, tz_hours=0):
    return parse_ts(s).astimezone(timezone(timedelta(hours=tz_hours))).strftime("%Y-%m-%d")
'''
    visible = [
        ("offset is honoured", "assert parse_ts('2024-03-10T23:30:00-05:00').strftime('%Y-%m-%dT%H:%M') == '2024-03-11T04:30'"),
        ("day boundary in UTC", "assert day_key('2024-03-10T23:30:00-05:00') == '2024-03-11'"),
    ]
    hidden = [
        ("positive offset rolls the date back", "assert day_key('2024-03-10T01:00:00+05:30') == '2024-03-09'"),
        ("local day in the requested zone", "assert day_key('2024-03-10T23:30:00-05:00', tz_hours=-5) == '2024-03-10'"),
        ("result is aware and in UTC", "d = parse_ts('2024-03-10T08:00:00+02:00')\nassert d.utcoffset().total_seconds() == 0 and d.hour == 6"),
        ("Z means UTC", "assert parse_ts('2024-03-10T08:00:00Z').hour == 8"),
        ("naive input is treated as UTC", "assert parse_ts('2024-03-10 08:00:00').hour == 8 and parse_ts('2024-03-10T08:00:00').tzinfo is not None"),
        ("fractional seconds do not break parsing", "assert parse_ts('2024-03-10T08:00:00.250+00:00').minute == 0"),
    ]
    return _lab(
        title="Parse timezone-aware datetimes", fn="parse_ts", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("Daily charts show the wrong day boundaries. parse_ts() discards the UTC offset, so an event at\n"
                      "23:30-05:00 lands on the wrong UTC day. Fix parse_ts(s) -> aware UTC datetime (offsets, Z, naive=UTC,\n"
                      "fractional seconds) and make day_key(s, tz_hours) return the calendar day in that zone.\n"),
        symptom="Charts show wrong day boundaries for events near midnight.",
        hints=["Find a timestamp near midnight with a non-zero offset and compare the day in UTC and in local time.",
               "strptime on the first 19 characters throws the offset away.",
               "datetime.fromisoformat understands offsets and fractions; 'Z' needs to become '+00:00' first.",
               "Naive timestamps have no tzinfo — attach UTC explicitly.",
               "Convert with .astimezone(...) before formatting the day."])


def _groupby_agg(n=1):
    stub = '''\
def mean_by(rows, key, value):
    """{group: mean of value} over rows, groups sorted by name."""
    sums, counts = {}, {}
    for r in rows:
        g = r[key]
        sums[g] = sums.get(g, 0) + (r[value] or 0)
        counts[g] = counts.get(g, 0) + 1
    return {g: round(sums[g] / counts[g], 2) for g in sorted(sums)}
'''
    ref = '''\
def mean_by(rows, key, value):
    vals = {}
    for r in rows:
        g = r[key]
        vals.setdefault(g, [])
        if r[value] is not None:
            vals[g].append(r[value])
    return {g: (round(sum(v) / len(v), 2) if v else None) for g, v in sorted(vals.items(), key=lambda kv: str(kv[0]))}
'''
    visible = [
        ("mean per group", "rows = [{'g': 'a', 'v': 2}, {'g': 'a', 'v': 4}, {'g': 'b', 'v': 9}]\nassert mean_by(rows, 'g', 'v') == {'a': 3.0, 'b': 9.0}"),
        ("missing values are not zeros", "rows = [{'g': 'a', 'v': None}, {'g': 'a', 'v': 10}]\nassert mean_by(rows, 'g', 'v') == {'a': 10.0}"),
    ]
    hidden = [
        ("a group with only missing values has no mean", "assert mean_by([{'g': 'a', 'v': None}], 'g', 'v') == {'a': None}"),
        ("rounded to 2 decimals", "assert mean_by([{'g': 'a', 'v': 1}, {'g': 'a', 'v': 1}, {'g': 'a', 'v': 2}], 'g', 'v') == {'a': 1.33}"),
        ("groups are sorted", "assert list(mean_by([{'g': 'z', 'v': 1}, {'g': 'a', 'v': 1}], 'g', 'v')) == ['a', 'z']"),
        ("zero is a real value", "assert mean_by([{'g': 'a', 'v': 0}, {'g': 'a', 'v': 4}], 'g', 'v') == {'a': 2.0}"),
        ("empty input", "assert mean_by([], 'g', 'v') == {}"),
    ]
    return _lab(
        title="Fix groupby aggregation", fn="mean_by", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("The per-group averages are too low. mean_by(rows, key, value) must average only the values that exist:\n"
                      "missing (None) values are skipped, a group with no values has mean None, means are rounded to 2\n"
                      "decimals, and groups are sorted by name.\n"),
        symptom="Group averages are lower than the finance report because missing values are counted as zero.",
        hints=["Compare one group's mean by hand with the function's answer.", "`r[value] or 0` also turns a real 0 into 0 — but None into 0 is the problem.",
               "Collect the values per group, skipping None, and divide by how many you kept.", "Decide what an empty group's mean should be before dividing.",
               "Keep the group even when all its values are missing."])


def _merge_dupes(n=1):
    stub = '''\
def merge_latest(orders, customers):
    """Each order once, plus the customer's current name (None if unknown)."""
    out = []
    for o in orders:
        for c in customers:
            if c["customer_id"] == o["customer_id"]:
                out.append({**o, "name": c["name"]})
    return out
'''
    ref = '''\
def merge_latest(orders, customers):
    latest = {}
    for c in customers:
        cur = latest.get(c["customer_id"])
        if cur is None or c["updated"] >= cur["updated"]:
            latest[c["customer_id"]] = c
    return [{**o, "name": (latest.get(o["customer_id"]) or {}).get("name")} for o in orders]
'''
    cust = "[{'customer_id': 1, 'name': 'Old Name', 'updated': '2024-01-01'}, {'customer_id': 1, 'name': 'New Name', 'updated': '2024-06-01'}, {'customer_id': 2, 'name': 'Bo', 'updated': '2024-02-02'}]"
    visible = [
        ("each order appears exactly once", f"orders = [{{'order_id': 10, 'customer_id': 1}}, {{'order_id': 11, 'customer_id': 2}}]\nassert len(merge_latest(orders, {cust})) == 2"),
        ("the latest customer record wins", f"orders = [{{'order_id': 10, 'customer_id': 1}}]\nassert merge_latest(orders, {cust})[0]['name'] == 'New Name'"),
    ]
    hidden = [
        ("orders without a customer are kept with name None", f"orders = [{{'order_id': 1, 'customer_id': 99}}]\nassert merge_latest(orders, {cust}) == [{{'order_id': 1, 'customer_id': 99, 'name': None}}]"),
        ("order is preserved", f"orders = [{{'order_id': 3, 'customer_id': 2}}, {{'order_id': 1, 'customer_id': 1}}]\nassert [o['order_id'] for o in merge_latest(orders, {cust})] == [3, 1]"),
        ("an exact tie on updated keeps the later record", "c = [{'customer_id': 1, 'name': 'first', 'updated': 'x'}, {'customer_id': 1, 'name': 'second', 'updated': 'x'}]\nassert merge_latest([{'customer_id': 1}], c)[0]['name'] == 'second'"),
        ("inputs are not mutated", f"orders = [{{'order_id': 1, 'customer_id': 1}}]\ncust = {cust}\nsnap = ([dict(o) for o in orders], [dict(c) for c in cust])\nmerge_latest(orders, cust)\nassert ([dict(o) for o in orders], [dict(c) for c in cust]) == snap"),
        ("no orders, no rows", f"assert merge_latest([], {cust}) == []"),
    ]
    return _lab(
        title="Deduplicate before merge", fn="merge_latest", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("The customer table has several rows per customer_id (one per profile update). Joining orders to it multiplies\n"
                      "the orders and inflates revenue. Fix merge_latest(orders, customers): keep only the latest customer record per\n"
                      "customer_id (largest `updated`; on a tie the later row wins), then return every order exactly once, in order,\n"
                      "with the customer's `name` (None if there is no such customer). Do not modify the inputs.\n"),
        symptom="Revenue doubles for customers who updated their profile because their orders are duplicated by the join.",
        hints=["Count rows before and after the join — they should match for a many-to-one join.", "A nested loop emits one row per matching customer record.",
               "Reduce the customers to one record per id first.", "Compare `updated` to choose; use >= so a tie keeps the later row.",
               "Look the customer up in a dict while building each output row."])


def _missing_values(n=1):
    stub = '''\
def impute(values, strategy="mean"):
    """Replace None by the mean (or median) of the values that are present."""
    filled = [v or 0 for v in values]
    mean = sum(filled) / len(filled) if filled else None
    return [mean if v is None else v for v in values]
'''
    ref = '''\
import statistics


def impute(values, strategy="mean"):
    if strategy not in ("mean", "median"):
        raise ValueError("strategy must be 'mean' or 'median'")
    present = [v for v in values if v is not None]
    if not present:
        return list(values)
    fill = statistics.fmean(present) if strategy == "mean" else statistics.median(present)
    return [fill if v is None else v for v in values]
'''
    visible = [
        ("mean of the PRESENT values", "assert impute([2, None, 4]) == [2, 3.0, 4]"),
        ("median strategy", "assert impute([1, None, 3, 100], 'median') == [1, 3, 3, 100]"),
    ]
    hidden = [
        ("None is not treated as zero", "assert impute([10, None, None]) == [10, 10.0, 10.0]"),
        ("a real zero stays a zero and counts in the mean", "assert impute([0, 6, None]) == [0, 6, 3.0]"),
        ("all missing is left alone", "assert impute([None, None]) == [None, None]"),
        ("even-sized median averages the middle pair", "assert impute([1, 2, 3, 4, None], 'median')[4] == 2.5"),
        ("unknown strategy is an error", "try:\n    impute([1, None], 'mode')\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
        ("input list is not modified", "v = [1, None]\nimpute(v)\nassert v == [1, None]"),
    ]
    return _lab(
        title="Impute missing values correctly", fn="impute", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("Imputed columns drift low. impute(values, strategy='mean') must fill each None with the mean (or, for\n"
                      "strategy='median', the median) of the values that are PRESENT — missing values are not zeros. If every value\n"
                      "is missing, return the list unchanged. Any other strategy raises ValueError. Do not modify the input.\n"),
        symptom="Imputed averages are biased toward zero because missing values were counted as 0.",
        hints=["Compute the expected fill value by hand for [2, None, 4].", "`v or 0` makes None zero — and wrongly also affects the denominator.",
               "Take the present values first; the fill value comes only from them.", "statistics.fmean and statistics.median do the maths.",
               "Return a new list; never edit the input."])


def _outlier_clip(n=1):
    stub = '''\
def clip_outliers(values, lower_pct=5, upper_pct=95):
    """Winsorise: clip values to the lower/upper percentile of the present values."""
    present = sorted(v for v in values if v is not None)
    lo = present[int(len(present) * lower_pct / 100)]
    hi = present[int(len(present) * upper_pct / 100)]
    return [None if v is None else min(max(v, lo), hi) for v in values]
'''
    ref = '''\
def _percentile(sorted_vals, pct):
    pos = (len(sorted_vals) - 1) * pct / 100
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def clip_outliers(values, lower_pct=5, upper_pct=95):
    if not 0 <= lower_pct < upper_pct <= 100:
        raise ValueError("need 0 <= lower_pct < upper_pct <= 100")
    present = sorted(v for v in values if v is not None)
    if not present:
        return list(values)
    lo, hi = _percentile(present, lower_pct), _percentile(present, upper_pct)
    return [None if v is None else min(max(v, lo), hi) for v in values]
'''
    visible = [
        ("clips to interpolated percentiles", "r = clip_outliers(list(range(1, 11)), 10, 90)\nassert abs(r[0] - 1.9) < 1e-9 and abs(r[-1] - 9.1) < 1e-9 and r[4] == 5, r"),
        ("upper percentile of 100 works", "assert clip_outliers([1, 2, 3, 100], 0, 100) == [1, 2, 3, 100]"),
    ]
    hidden = [
        ("None stays None", "assert clip_outliers([None, 1, 2, 3, 4, 5], 0, 100)[0] is None"),
        ("a clear outlier is pulled in", "r = clip_outliers([1, 2, 3, 4, 1000], 0, 80)\nassert [round(x, 6) for x in r] == [1, 2, 3, 4, 203.2], r"),
        ("values inside the bounds are untouched", "r = clip_outliers([10, 20, 30, 40, 50], 0, 100)\nassert r == [10, 20, 30, 40, 50]"),
        ("bad percentile ranges are errors", "for lo, hi in ((90, 10), (-1, 50), (10, 101), (50, 50)):\n    try:\n        clip_outliers([1, 2, 3], lo, hi)\n        raise SystemExit('accepted %r' % ((lo, hi),))\n    except ValueError:\n        pass"),
        ("empty / all-missing input is returned unchanged", "assert clip_outliers([]) == [] and clip_outliers([None, None]) == [None, None]"),
        ("input is not mutated", "v = [1, 2, 3, 100]\nclip_outliers(v, 0, 90)\nassert v == [1, 2, 3, 100]"),
    ]
    return _lab(
        title="Clip outliers in revenue column", fn="clip_outliers", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("A few huge values distort the revenue column. clip_outliers(values, lower_pct=5, upper_pct=95) must\n"
                      "winsorise: clip each present value to the lower/upper PERCENTILE of the present values, using linear\n"
                      "interpolation (position (n-1)*p/100 in the sorted data). None stays None. Percentiles must satisfy\n"
                      "0 <= lower < upper <= 100 (else ValueError). Empty or all-missing input is returned unchanged.\n"),
        symptom="The clip crashes with IndexError at the 100th percentile and uses the wrong cut-offs elsewhere.",
        hints=["Work out the 10th and 90th percentile of 1..10 by hand: 1.9 and 9.1.", "int(n * p / 100) is a nearest-rank index, not an interpolated percentile.",
               "Interpolate between the two neighbouring sorted values.", "p = 100 must map to the last element, not one past it.",
               "Validate the percentile arguments before computing anything."])


NAMED = {
    "ds-datetime-parse": _datetime_parse,
    "ds-groupby-agg": _groupby_agg,
    "ds-merge-duplicate-keys": _merge_dupes,
    "ds-missing-values": _missing_values,
    "ds-outlier-clip": _outlier_clip,
}


# ── generic task pool (12) ──────────────────────────────────────────────────
def _g_moving_average(n):
    k = n
    stub = '''\
def moving_average(values, window):
    """Trailing mean over the last `window` values, including the current one."""
    out = []
    for i in range(len(values)):
        w = values[i - window:i]
        out.append(round(sum(w) / len(w), 4) if w else None)
    return out
'''
    ref = '''\
def moving_average(values, window):
    if window < 1:
        raise ValueError("window must be >= 1")
    out = []
    for i in range(len(values)):
        w = [v for v in values[max(0, i - window + 1):i + 1] if v is not None]
        out.append(round(sum(w) / len(w), 4) if w else None)
    return out
'''
    visible = [("includes the current value", f"assert moving_average([{2*k}, {4*k}, {6*k}], 2) == [{2*k}.0, {3*k}.0, {5*k}.0]"),
               ("the start uses the values available so far", f"assert moving_average([{k}, {k*3}], 5) == [{k}.0, {2*k}.0]")]
    hidden = [("window of 1 is the series itself", f"assert moving_average([{k}, {2*k}, {3*k}], 1) == [{k}.0, {2*k}.0, {3*k}.0]"),
              ("None values are skipped inside the window", "assert moving_average([1, None, 3], 2) == [1.0, 1.0, 3.0]"),
              ("an all-None window gives None", "assert moving_average([None, None, 4], 2) == [None, None, 4.0]"),
              ("rounded to 4 decimals", "assert moving_average([1, 1, 2], 3)[2] == 1.3333"),
              ("window < 1 is an error", "try:\n    moving_average([1], 0)\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
              ("empty series", "assert moving_average([], 3) == []")]
    return _lab(
        title="Fix the moving-average window", fn="moving_average", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("moving_average(values, window) should return the trailing mean of the last `window` values INCLUDING the\n"
                      "current one. Near the start use the values available so far. None values are skipped; a window with no\n"
                      "values gives None. Round to 4 decimals; window < 1 raises ValueError.\n"),
        symptom="The smoothed series lags by one point and the first values are wrong or missing.",
        hints=["Write the expected output for [2, 4, 6] with window 2.", "values[i - window:i] stops BEFORE the current index and goes negative at the start.",
               "The slice you want is values[max(0, i - window + 1): i + 1].", "Filter None inside the window before averaging.", "Guard the empty-window case."])


def _g_minmax(n):
    k = n
    stub = '''\
def minmax_scale(values):
    """Scale to 0..1: (x - min) / (max - min); None stays None."""
    lo, hi = min(values), max(values)
    return [round((v - lo) / (hi - lo), 4) for v in values]
'''
    ref = '''\
def minmax_scale(values):
    present = [v for v in values if v is not None]
    if not present:
        return list(values)
    lo, hi = min(present), max(present)
    if hi == lo:
        return [None if v is None else 0.0 for v in values]
    return [None if v is None else round((v - lo) / (hi - lo), 4) for v in values]
'''
    visible = [("scales to 0..1", f"assert minmax_scale([{10*k}, {20*k}, {30*k}]) == [0.0, 0.5, 1.0]"),
               ("None stays None", "assert minmax_scale([0, None, 10]) == [0.0, None, 1.0]")]
    hidden = [("a constant series does not divide by zero", "assert minmax_scale([5, 5, 5]) == [0.0, 0.0, 0.0]"),
              ("negatives", "assert minmax_scale([-10, 0, 10]) == [0.0, 0.5, 1.0]"),
              ("rounded to 4 decimals", "assert minmax_scale([0, 1, 3]) == [0.0, 0.3333, 1.0]"),
              ("all None is returned unchanged", "assert minmax_scale([None, None]) == [None, None]"),
              ("empty", "assert minmax_scale([]) == []"),
              ("a single value scales to 0.0", "assert minmax_scale([42]) == [0.0]")]
    return _lab(
        title="Fix min-max scaling", fn="minmax_scale", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("minmax_scale(values) scales to 0..1 with (x - min) / (max - min), rounded to 4 decimals. None values stay\n"
                      "None and are ignored when finding min/max. A constant series scales to 0.0 (not a ZeroDivisionError);\n"
                      "all-None or empty input is returned unchanged.\n"),
        symptom="The feature-scaling step crashes on a column containing a missing value or a constant column.",
        hints=["Try [5, 5, 5] and [0, None, 10] and read the exception each one raises.", "min() and max() raise TypeError as soon as a None is in the list.", "Compute lo/hi from the present values only.", "hi == lo means every denominator is 0.", "Preserve None positions in the output."])


def _g_top_n(n):
    stub = '''\
def top_n(rows, key, n):
    """The n rows with the largest `key`, largest first; ties keep input order."""
    return sorted(rows, key=lambda r: r[key])[-n:]
'''
    ref = '''\
def top_n(rows, key, n):
    if n <= 0:
        return []
    ranked = [r for r in rows if r.get(key) is not None]
    return sorted(ranked, key=lambda r: r[key], reverse=True)[:n]
'''
    visible = [("largest first", "rows = [{'k': 1}, {'k': 9}, {'k': 5}]\nassert [r['k'] for r in top_n(rows, 'k', 2)] == [9, 5]"),
               ("n larger than the data returns everything", "assert [r['k'] for r in top_n([{'k': 1}, {'k': 2}], 'k', 10)] == [2, 1]")]
    hidden = [("ties keep input order", "rows = [{'id': 'a', 'k': 5}, {'id': 'b', 'k': 5}, {'id': 'c', 'k': 9}]\nassert [r['id'] for r in top_n(rows, 'k', 3)] == ['c', 'a', 'b']"),
              ("rows with a missing key are skipped", "assert [r['k'] for r in top_n([{'k': None}, {'k': 3}, {}], 'k', 5)] == [3]"),
              ("n of 0 or less returns nothing", "assert top_n([{'k': 1}], 'k', 0) == [] and top_n([{'k': 1}], 'k', -2) == []"),
              ("negative values rank correctly", "assert [r['k'] for r in top_n([{'k': -5}, {'k': -1}], 'k', 1)] == [-1]"),
              ("the input is not reordered", "rows = [{'k': 1}, {'k': 3}]\ntop_n(rows, 'k', 1)\nassert [r['k'] for r in rows] == [1, 3]"),
              ("empty", "assert top_n([], 'k', 3) == []")]
    return _lab(
        title="Fix the top-N report", fn="top_n", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("top_n(rows, key, n) returns the n rows with the largest `key`, LARGEST FIRST. Equal keys keep their input\n"
                      "order. Rows whose key is missing/None are skipped. n <= 0 returns []. The input must not be reordered.\n"),
        symptom="The top-N table shows the right rows in ascending order, crashes on missing values, and returns the wrong rows when n is 0.",
        hints=["Print the result for n=2 on [1, 9, 5].", "[-n:] with n = 0 returns the WHOLE list.", "Sort descending with reverse=True; Python's sort is stable.",
               "Filter out the rows whose key is None before you sort, or the sort will raise.", "sorted() returns a new list — the input stays as it was."])


def _g_running_total(n):
    k = n
    stub = '''\
def running_total(values):
    """Cumulative sum; a missing value adds nothing but keeps the running total."""
    out = []
    for v in values:
        total = 0
        total += v or 0
        out.append(total)
    return out
'''
    ref = '''\
def running_total(values):
    out, total = [], 0
    for v in values:
        total += v or 0
        out.append(total)
    return out
'''
    visible = [("cumulative sum", f"assert running_total([{k}, {2*k}, {3*k}]) == [{k}, {3*k}, {6*k}]"),
               ("a missing value carries the total forward", "assert running_total([5, None, 5]) == [5, 5, 10]")]
    hidden = [("starts with a missing value", "assert running_total([None, 4]) == [0, 4]"),
              ("negatives", "assert running_total([10, -4, -6]) == [10, 6, 0]"),
              ("floats", "assert running_total([0.5, 0.25]) == [0.5, 0.75]"),
              ("empty", "assert running_total([]) == []"),
              ("the input is not modified", "v = [1, None, 2]\nrunning_total(v)\nassert v == [1, None, 2]"),
              ("long series is linear in the input (no quadratic recompute)", "assert running_total([1] * 5000)[-1] == 5000")]
    return _lab(
        title="Fix the cumulative total", fn="running_total", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("running_total(values) returns the cumulative sum at each position. A missing (None) value adds nothing but the\n"
                      "running total carries forward. Do not modify the input.\n"),
        symptom="The cumulative chart resets to the current value at every step instead of accumulating.",
        hints=["Compute [1, 2, 3] by hand: 1, 3, 6.", "Where is `total` initialised — inside or outside the loop?", "Initialise once, add each step.", "`v or 0` turns a missing value into 0, so it adds nothing to the total.", "Append the total after adding."])


def _g_crosstab(n):
    stub = '''\
def crosstab(rows, row_key, col_key):
    """{row_value: {col_value: count}} with every combination present (zeros included), keys sorted."""
    out = {}
    for r in rows:
        out.setdefault(r[row_key], {}).setdefault(r[col_key], 0)
        out[r[row_key]][r[col_key]] += 1
    return out
'''
    ref = '''\
def crosstab(rows, row_key, col_key):
    row_vals = sorted({r[row_key] for r in rows}, key=str)
    col_vals = sorted({r[col_key] for r in rows}, key=str)
    out = {rv: {cv: 0 for cv in col_vals} for rv in row_vals}
    for r in rows:
        out[r[row_key]][r[col_key]] += 1
    return out
'''
    rows = "[{'a': 'x', 'b': 'p'}, {'a': 'x', 'b': 'q'}, {'a': 'y', 'b': 'p'}, {'a': 'x', 'b': 'p'}]"
    visible = [("counts per cell", f"assert crosstab({rows}, 'a', 'b')['x'] == {{'p': 2, 'q': 1}}"),
               ("empty cells are zero", f"assert crosstab({rows}, 'a', 'b')['y'] == {{'p': 1, 'q': 0}}")]
    hidden = [("row and column keys are sorted", "r = crosstab([{'a': 'z', 'b': 'n'}, {'a': 'a', 'b': 'm'}], 'a', 'b')\nassert list(r) == ['a', 'z'] and list(r['a']) == ['m', 'n']"),
              ("totals add up to the number of rows", f"r = crosstab({rows}, 'a', 'b')\nassert sum(sum(c.values()) for c in r.values()) == 4"),
              ("a single category", "assert crosstab([{'a': 1, 'b': 2}], 'a', 'b') == {1: {2: 1}}"),
              ("empty input", "assert crosstab([], 'a', 'b') == {}"),
              ("mixed-type keys do not crash", "assert crosstab([{'a': 1, 'b': 'x'}, {'a': 'one', 'b': 'x'}], 'a', 'b')[1]['x'] == 1")]
    return _lab(
        title="Fix the cross-tab zero cells", fn="crosstab", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("crosstab(rows, row_key, col_key) -> {row_value: {col_value: count}} where EVERY row/column combination is\n"
                      "present (zero when no row has it). Row and column keys are sorted (compare as text so mixed types are safe).\n"),
        symptom="The heat-map has holes: combinations that never occurred are missing instead of 0.",
        hints=["Look at a row that has no 'q' entry.", "Find all distinct row and column values first.", "Build the zero-filled grid, then count into it.",
               "sorted(..., key=str) orders mixed types.", "Empty input has no rows or columns."])


def _g_pct(n):
    stub = '''\
def pct_breakdown(counts):
    """{category: percent} with 1 decimal, adding up to exactly 100.0."""
    total = sum(counts.values())
    return {k: round(v * 100 / total, 1) for k, v in counts.items()}
'''
    ref = '''\
def pct_breakdown(counts):
    total = sum(counts.values())
    if total == 0:
        return {k: 0.0 for k in counts}
    raw = {k: v * 1000 / total for k, v in counts.items()}          # tenths of a percent
    floor = {k: int(x) for k, x in raw.items()}
    short = 1000 - sum(floor.values())
    for k in sorted(counts, key=lambda k: (-(raw[k] - floor[k]), list(counts).index(k)))[:short]:
        floor[k] += 1
    return {k: floor[k] / 10 for k in counts}
'''
    visible = [("shares add up to 100", "r = pct_breakdown({'a': 1, 'b': 1, 'c': 1})\nassert round(sum(r.values()), 1) == 100.0, r"),
               ("simple split", "assert pct_breakdown({'a': 1, 'b': 3}) == {'a': 25.0, 'b': 75.0}")]
    hidden = [("largest remainder gets the spare tenth", "assert pct_breakdown({'a': 1, 'b': 1, 'c': 1}) == {'a': 33.4, 'b': 33.3, 'c': 33.3}"),
              ("always exactly 100.0", "for c in ({'a': 2, 'b': 1}, {'a': 1, 'b': 6, 'c': 6}, {'x': 7, 'y': 11, 'z': 13, 'w': 1}):\n    assert round(sum(pct_breakdown(c).values()), 1) == 100.0, c"),
              ("zero total gives zeros, not a crash", "assert pct_breakdown({'a': 0, 'b': 0}) == {'a': 0.0, 'b': 0.0}"),
              ("empty input", "assert pct_breakdown({}) == {}"),
              ("a single category is 100", "assert pct_breakdown({'only': 5}) == {'only': 100.0}"),
              ("key order is preserved", "assert list(pct_breakdown({'z': 1, 'a': 1})) == ['z', 'a']")]
    return _lab(
        title="Make the percentages add up", fn="pct_breakdown", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("pct_breakdown(counts) turns {category: count} into {category: percent} with one decimal. Independent rounding\n"
                      "makes the shares add up to 99.9 or 100.1; distribute the rounding so they add up to EXACTLY 100.0 (largest\n"
                      "remainder method; ties go to the earlier category). A zero total gives all 0.0; keep the key order.\n"),
        symptom="The pie chart legend adds up to 99.9% and a zero-row report crashes with ZeroDivisionError.",
        hints=["{'a': 1, 'b': 1, 'c': 1} rounds to 33.3 three times.", "Work in tenths of a percent: floor each, then see how many tenths are missing.",
               "Give the missing tenths to the categories with the largest remainders.", "Break ties by original position.", "Check for total == 0 first, before any division, and return zeros."])


def _g_parse_number(n):
    stub = '''\
def parse_number(s):
    """'1,234.5' -> 1234.5, '(1,234)' -> -1234.0, '12%' -> 0.12, '$5' -> 5.0, junk -> None."""
    return float(s.replace(",", "").replace("$", ""))
'''
    ref = '''\
def parse_number(s):
    if s is None:
        return None
    t = str(s).strip().replace("\\u2212", "-")
    neg = t.startswith("(") and t.endswith(")")
    if neg:
        t = t[1:-1]
    pct = t.endswith("%")
    t = t.rstrip("%").replace(",", "").replace("$", "").replace("\\u20b9", "").strip()
    try:
        x = float(t)
    except ValueError:
        return None
    x = -x if neg else x
    return x / 100 if pct else x
'''
    visible = [("thousands separators and currency", "assert parse_number('$1,234.50') == 1234.5"),
               ("percent becomes a fraction", "assert parse_number('12%') == 0.12")]
    hidden = [("accounting negatives", "assert parse_number('(1,234)') == -1234.0"),
              ("unicode minus", "assert parse_number('−5.5') == -5.5"),
              ("scientific notation", "assert parse_number('1e3') == 1000.0"),
              ("junk becomes None, not an exception", "for bad in ('', 'n/a', 'twelve', '1.2.3', None):\n    assert parse_number(bad) is None, bad"),
              ("surrounding whitespace", "assert parse_number('  7 ') == 7.0"),
              ("negative percent", "assert parse_number('-50%') == -0.5")]
    return _lab(
        title="Fix the number parser", fn="parse_number", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("parse_number(s) -> float or None. Accept thousands separators and currency ($, ₹), accounting negatives\n"
                      "'(1,234)' -> -1234.0, a Unicode minus, scientific notation, surrounding whitespace, and percentages ('12%' -> 0.12).\n"
                      "Anything unparseable (including None and '') returns None — never raise.\n"),
        symptom="The importer dies on '12%', '(1,234)' and 'n/a'.",
        hints=["List every shape in the file: $, commas, parentheses, %, blanks.", "float() raises ValueError on text — catch it.", "Strip the % and divide by 100 at the end.",
               "Parentheses mean negative: remove them and flip the sign.", "Replace the Unicode minus (U+2212) with '-'."])


def _g_bucketize(n):
    stub = '''\
import bisect


def bucketize(values, edges, labels):
    """Right-closed bins: v <= edges[0] -> labels[0]; edges[i-1] < v <= edges[i] -> labels[i]; v > edges[-1] -> labels[-1]."""
    return [None if v is None else labels[bisect.bisect_right(edges, v)] for v in values]
'''
    ref = '''\
import bisect


def bucketize(values, edges, labels):
    if len(labels) != len(edges) + 1:
        raise ValueError("need len(edges) + 1 labels")
    return [None if v is None else labels[bisect.bisect_left(edges, v)] for v in values]
'''
    visible = [("values map to their bins", "assert bucketize([5, 15, 25], [10, 20], ['low', 'mid', 'high']) == ['low', 'mid', 'high']"),
               ("an edge belongs to the bin on its left", "assert bucketize([10, 20], [10, 20], ['low', 'mid', 'high']) == ['low', 'mid']")]
    hidden = [("just above an edge moves up", "assert bucketize([10.001], [10, 20], ['a', 'b', 'c']) == ['b']"),
              ("below the first and above the last edge", "assert bucketize([-99, 9999], [0, 100], ['neg', 'mid', 'big']) == ['neg', 'big']"),
              ("None stays None", "assert bucketize([None, 1], [5], ['x', 'y']) == [None, 'x']"),
              ("label count must match", "try:\n    bucketize([1], [5, 10], ['a', 'b'])\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
              ("no edges means one bucket", "assert bucketize([1, 2], [], ['all']) == ['all', 'all']"),
              ("empty values", "assert bucketize([], [1], ['a', 'b']) == []")]
    return _lab(
        title="Fix the age/score buckets", fn="bucketize", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("bucketize(values, edges, labels) assigns each value to a RIGHT-CLOSED bin: v <= edges[0] -> labels[0];\n"
                      "edges[i-1] < v <= edges[i] -> labels[i]; v > edges[-1] -> labels[-1]. None stays None.\n"
                      "len(labels) must equal len(edges) + 1 (else ValueError).\n"),
        symptom="Customers aged exactly 18 or 65 land in the wrong band.",
        hints=["Test the values that sit exactly on an edge.", "Right-closed means the edge value belongs to the LOWER bin.", "bisect_right and bisect_left differ exactly on ties.",
               "Validate the label count up front.", "No edges means a single bucket."])


def _g_lag(n):
    stub = '''\
def lag(values, k=1):
    """Shift by k: result[i] = values[i-k], None where there is no earlier value. Negative k looks ahead."""
    return [values[i - k] for i in range(len(values))]
'''
    ref = '''\
def lag(values, k=1):
    n = len(values)
    return [values[i - k] if 0 <= i - k < n else None for i in range(n)]
'''
    visible = [("shifts forward and pads with None", "assert lag([1, 2, 3]) == [None, 1, 2]"),
               ("k=2", "assert lag([1, 2, 3, 4], 2) == [None, None, 1, 2]")]
    hidden = [("no wrap-around at the start", "assert lag([7, 8, 9], 1)[0] is None"),
              ("k=0 is a copy", "v = [1, 2]\nr = lag(v, 0)\nassert r == [1, 2] and r is not v"),
              ("negative k looks ahead", "assert lag([1, 2, 3], -1) == [2, 3, None]"),
              ("k larger than the series gives all None", "assert lag([1, 2], 5) == [None, None] and lag([1, 2], -5) == [None, None]"),
              ("None values pass through", "assert lag([None, 3], 1) == [None, None]"),
              ("empty", "assert lag([], 3) == []")]
    return _lab(
        title="Fix the lag feature", fn="lag", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("lag(values, k=1) returns a series where result[i] = values[i-k], or None when that position does not exist.\n"
                      "Negative k looks ahead. k=0 returns a copy. A k larger than the series gives all None.\n"),
        symptom="The model leaks the future: the first rows of the lag feature contain the LAST values of the series.",
        hints=["Print lag([1, 2, 3])[0] — should be None.", "Negative indexes wrap around in Python.", "Check 0 <= i - k < len(values) before indexing.", "Handle negative k with the same bounds check.", "Build and return a new list so the caller's data is never modified."])


def _g_pearson(n):
    stub = '''\
import math


def pearson(xs, ys):
    """Pearson correlation of paired values, rounded to 4 decimals."""
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (len(xs) - 1)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs) / len(xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys) / len(ys))
    return round(cov / (sx * sy), 4)
'''
    ref = '''\
import math


def pearson(xs, ys):
    if len(xs) != len(ys):
        raise ValueError("xs and ys must be the same length")
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 2:
        return None
    mx = sum(x for x, _ in pairs) / len(pairs)
    my = sum(y for _, y in pairs) / len(pairs)
    sxx = sum((x - mx) ** 2 for x, _ in pairs)
    syy = sum((y - my) ** 2 for _, y in pairs)
    if sxx == 0 or syy == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in pairs)
    return round(sxy / math.sqrt(sxx * syy), 4)
'''
    visible = [("perfect positive correlation", "assert pearson([1, 2, 3, 4], [2, 4, 6, 8]) == 1.0"),
               ("perfect negative correlation", "assert pearson([1, 2, 3], [3, 2, 1]) == -1.0")]
    hidden = [("a real in-between value", "assert pearson([1, 2, 3, 4, 5], [2, 1, 4, 3, 5]) == 0.8"),
              ("pairs with a missing value are dropped", "assert pearson([1, 2, None, 4], [2, 4, 99, 8]) == 1.0"),
              ("zero variance has no correlation", "assert pearson([1, 1, 1], [1, 2, 3]) is None"),
              ("fewer than two pairs", "assert pearson([1], [1]) is None and pearson([], []) is None"),
              ("different lengths are an error", "try:\n    pearson([1, 2], [1])\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
              ("the result is always within [-1, 1]", "assert -1 <= pearson([1, 5, 2, 8], [3, 1, 4, 1]) <= 1")]
    return _lab(
        title="Fix the correlation", fn="pearson", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("pearson(xs, ys) is the Pearson correlation of the paired values, rounded to 4 decimals. Pairs where either value\n"
                      "is None are dropped. Fewer than two pairs, or zero variance in either series, returns None. Different lengths\n"
                      "raise ValueError.\n"),
        symptom="Correlations come out above 1 (or crash with ZeroDivisionError on a constant column).",
        hints=["A perfect straight line must give exactly 1.0.", "The covariance divides by n-1 but the standard deviations divide by n — they must use the same divisor (or none).",
               "r = Sxy / sqrt(Sxx * Syy) needs no divisor at all.", "Drop any pair where either value is None before computing the means.", "Check Sxx == 0 before dividing."])


def _g_dedupe_latest(n):
    stub = '''\
def dedupe_latest(rows, key, order_field):
    """One row per key: the one with the largest order_field (a later row wins a tie)."""
    seen, out = set(), []
    for r in rows:
        if r[key] not in seen:
            seen.add(r[key])
            out.append(r)
    return out
'''
    ref = '''\
def dedupe_latest(rows, key, order_field):
    best = {}
    for i, r in enumerate(rows):
        cur = best.get(r[key])
        if cur is None or r[order_field] >= cur[1][order_field]:
            best[r[key]] = (i, r)
    return [r for _, r in sorted(best.values(), key=lambda t: t[0])]
'''
    visible = [("keeps the latest row per key", "rows = [{'k': 1, 't': 1, 'v': 'old'}, {'k': 1, 't': 5, 'v': 'new'}]\nassert dedupe_latest(rows, 'k', 't') == [{'k': 1, 't': 5, 'v': 'new'}]"),
               ("different keys are all kept", "assert len(dedupe_latest([{'k': 1, 't': 1}, {'k': 2, 't': 1}], 'k', 't')) == 2")]
    hidden = [("the latest row wins even when it comes first in the input", "rows = [{'k': 1, 't': 9, 'v': 'new'}, {'k': 1, 't': 2, 'v': 'old'}]\nassert dedupe_latest(rows, 'k', 't')[0]['v'] == 'new'"),
              ("a tie keeps the later row", "rows = [{'k': 1, 't': 3, 'v': 'a'}, {'k': 1, 't': 3, 'v': 'b'}]\nassert dedupe_latest(rows, 'k', 't')[0]['v'] == 'b'"),
              ("output follows the position of the kept rows", "rows = [{'k': 'a', 't': 1}, {'k': 'b', 't': 1}, {'k': 'a', 't': 2}]\nassert [r['k'] for r in dedupe_latest(rows, 'k', 't')] == ['b', 'a']"),
              ("string timestamps compare correctly (ISO)", "rows = [{'k': 1, 't': '2024-01-01'}, {'k': 1, 't': '2024-06-01'}]\nassert dedupe_latest(rows, 'k', 't')[0]['t'] == '2024-06-01'"),
              ("empty", "assert dedupe_latest([], 'k', 't') == []"),
              ("inputs are not mutated", "rows = [{'k': 1, 't': 1}, {'k': 1, 't': 2}]\nsnap = [dict(r) for r in rows]\ndedupe_latest(rows, 'k', 't')\nassert rows == snap")]
    return _lab(
        title="Keep the latest record per key", fn="dedupe_latest", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("dedupe_latest(rows, key, order_field) keeps ONE row per key: the one with the largest order_field (when two\n"
                      "tie, the one that appears later in the input). The result is ordered by where the kept rows appear in the input.\n"
                      "Do not modify the input.\n"),
        symptom="The dimension table keeps stale records because the first row seen always wins.",
        hints=["Which row should survive when the newer one comes second? And first?", "Keeping the first occurrence ignores order_field completely.",
               "Track the best (position, row) per key and replace it when a row is >= the current best.", "Sort the survivors by their input position.", "Use >= so ties go to the later row."])


def _g_split(n):
    stub = '''\
import random


def train_test_split(rows, test_ratio, seed):
    """Deterministic split: (train, test), disjoint, covering every row, original order kept inside each."""
    random.shuffle(rows)
    cut = int(len(rows) * test_ratio)
    return rows[cut:], rows[:cut]
'''
    ref = '''\
import random


def train_test_split(rows, test_ratio, seed):
    if not 0 <= test_ratio <= 1:
        raise ValueError("test_ratio must be between 0 and 1")
    idx = list(range(len(rows)))
    random.Random(seed).shuffle(idx)
    n_test = round(len(rows) * test_ratio)
    test_idx = set(idx[:n_test])
    train = [r for i, r in enumerate(rows) if i not in test_idx]
    test = [r for i, r in enumerate(rows) if i in test_idx]
    return train, test
'''
    visible = [("same seed, same split", "rows = list(range(20))\nassert train_test_split(rows, 0.25, 7) == train_test_split(rows, 0.25, 7)"),
               ("test size follows the ratio", "tr, te = train_test_split(list(range(20)), 0.25, 1)\nassert len(te) == 5 and len(tr) == 15")]
    hidden = [("train and test are disjoint and cover everything", "rows = list(range(50))\ntr, te = train_test_split(rows, 0.3, 3)\nassert set(tr).isdisjoint(te) and sorted(tr + te) == rows"),
              ("different seeds give different splits", "rows = list(range(50))\nassert train_test_split(rows, 0.3, 1) != train_test_split(rows, 0.3, 2)"),
              ("the input is not shuffled or modified", "rows = list(range(10))\ntrain_test_split(rows, 0.5, 4)\nassert rows == list(range(10))"),
              ("original order is kept inside each part", "tr, te = train_test_split(list(range(30)), 0.4, 9)\nassert tr == sorted(tr) and te == sorted(te)"),
              ("ratio 0 and 1", "assert train_test_split([1, 2, 3], 0, 1) == ([1, 2, 3], []) and train_test_split([1, 2, 3], 1, 1) == ([], [1, 2, 3])"),
              ("a bad ratio is an error", "try:\n    train_test_split([1], 1.5, 0)\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
              ("not affected by the global random state", "import random\nrows = list(range(20))\nrandom.seed(1)\na = train_test_split(rows, 0.5, 5)\nrandom.seed(999)\nb = train_test_split(rows, 0.5, 5)\nassert a == b")]
    return _lab(
        title="Make the train/test split reproducible", fn="train_test_split", stub=stub, reference=ref, visible=visible, hidden=hidden,
        instructions=("train_test_split(rows, test_ratio, seed) -> (train, test). The split must be DETERMINISTIC for a seed and independent\n"
                      "of the global random state; train and test are disjoint and together contain every row; the test set has\n"
                      "round(len(rows) * test_ratio) rows; rows keep their original relative order inside each part; the input is not\n"
                      "modified; test_ratio outside 0..1 raises ValueError.\n"),
        symptom="Every run reports a different accuracy, and the caller's data is left shuffled.",
        hints=["Run it twice with the same seed and compare.", "random.shuffle uses the global generator and edits the list in place.",
               "random.Random(seed) gives an isolated, reproducible generator.", "Shuffle a list of INDEXES, not the rows.", "Rebuild train and test by walking the original order."])


GENERIC_TASKS = [
    _g_moving_average, _g_minmax, _g_top_n, _g_running_total, _g_crosstab, _g_pct,
    _g_parse_number, _g_bucketize, _g_lag, _g_pearson, _g_dedupe_latest, _g_split,
]


BETTER_HINTS = {
    "moving_average": [
        "A trailing window ends ON the current point. Compare the starter's slice for i = 2, window = 2 with the two values you expect it to average.",
        "values[i - window:i] stops one short (it excludes values[i]) and goes negative near the start, which silently slices from the wrong end.",
        "The window is indexes i - window + 1 through i; clamp the start at 0 so early points average what exists.",
        "Drop None inside the window before averaging; if nothing is left append None. Raise ValueError when window < 1, before the loop.",
        "w = [v for v in values[max(0, i - window + 1):i + 1] if v is not None]; out.append(round(sum(w) / len(w), 4) if w else None).",
    ],
    "minmax_scale": [
        "Min-max scaling is defined by the smallest and largest REAL values. Run the starter on [0, None, 10] and on [5, 5, 5] to see its two failures.",
        "min() and max() cannot compare None with numbers, and hi - lo is 0 for a constant series.",
        "Build `present` without the Nones and take lo/hi from it, while still returning one output per input position.",
        "If `present` is empty return the input as a new list. If hi == lo, every non-None value scales to 0.0.",
        "[None if v is None else round((v - lo) / (hi - lo), 4) for v in values], with the hi == lo case handled just before it.",
    ],
    "top_n": [
        "Largest first is the requirement; look at which end of an ascending sort the starter takes and in what order it returns it.",
        "Sorting ascending then slicing [-n:] gives the wrong order, n = 0 returns everything ([-0:]), and a None key crashes the sort.",
        "Filter out rows where row.get(key) is None, then sort with reverse=True: Python's sort stays stable for equal keys.",
        "Return [] for n <= 0. Use sorted(), not list.sort(), so the caller's rows keep their order.",
        "return sorted([r for r in rows if r.get(key) is not None], key=lambda r: r[key], reverse=True)[:n]  (after the n <= 0 guard).",
    ],
    "running_total": [
        "A cumulative sum remembers what came before. Run the starter on [1, 2, 3]: what does it forget between positions?",
        "`total = 0` sits inside the loop, so running_total restarts at every element.",
        "Initialise the accumulator once, before the for loop over values.",
        "A None adds nothing but the current total is still appended, so the output keeps the same length as the input.",
        "out, total = [], 0, then for v in values: total += v or 0; out.append(total).",
    ],
    "crosstab": [
        "A cross-tab is a full grid. Look at what the starter returns for a row value that never occurs with one of the column values.",
        "setdefault only creates cells that have data, so the zero cells and the sorted order are both missing.",
        "Make two passes: first collect the set of row values and the set of column values, then build every cell as 0, then count.",
        "Sort both sets with key=str so mixed int and text values do not raise TypeError. Empty input gives {}.",
        "out = {rv: {cv: 0 for cv in col_vals} for rv in row_vals}; for r in rows: out[r[row_key]][r[col_key]] += 1.",
    ],
    "pct_breakdown": [
        "Three equal shares round to 33.3 each and total 99.9. Rounding each share on its own cannot be made to add up.",
        "Largest remainder: work in tenths of a percent (1000 units), give everyone the floor, then hand out the missing units.",
        "raw = v * 1000 / total; floor = int(raw); the shortfall is 1000 - sum(floors).",
        "Give one extra unit to the categories with the largest raw - floor, earlier categories first on ties; keep the original key order in the result and return 0.0 everywhere when the total is 0.",
        "for k in sorted(counts, key=lambda k: (-(raw[k] - floor[k]), list(counts).index(k)))[:short]: floor[k] += 1; return {k: floor[k] / 10 for k in counts}.",
    ],
    "parse_number": [
        "List the spellings the task accepts and try each on the starter; note that it raises instead of returning None.",
        "Normalise first (strip, replace the Unicode minus '\\u2212' with '-'), then peel off the decorations, then call float() once.",
        "Parentheses mean negative and a trailing '%' means divide by 100: remember each as a flag before removing the characters.",
        "Remove ',', '$' and the rupee sign; wrap float() in try/except ValueError and return None. Handle None before calling str methods.",
        "neg = t.startswith('(') and t.endswith(')'); pct = t.endswith('%'); ... x = -x if neg else x; return x / 100 if pct else x.",
    ],
    "bucketize": [
        "Right-closed means a value equal to an edge stays in the LOWER bin. Test v = edges[0] against the starter.",
        "bisect_right puts an equal value after the edge; there is a sibling function that puts it before.",
        "bisect.bisect_left(edges, v) is the label index for right-closed bins.",
        "Check len(labels) == len(edges) + 1 first and raise ValueError; pass None through untouched.",
        "return [None if v is None else labels[bisect.bisect_left(edges, v)] for v in values].",
    ],
    "lag": [
        "A lag has holes at the start (or the end for negative k). Run the starter on [1, 2, 3] and see what fills position 0.",
        "values[-1] is legal Python, so an index that fell off the front silently wraps to the end of the series.",
        "Compute j = i - k and only use it when it is a real position.",
        "The same bounds test covers negative k, k = 0 and a k longer than the series; always build a new list.",
        "n = len(values); return [values[i - k] if 0 <= i - k < n else None for i in range(n)].",
    ],
    "pearson": [
        "r is covariance divided by the two spreads, and all three must be computed over the SAME complete pairs.",
        "The starter divides the covariance by n-1 but the standard deviations by n, so the scales do not cancel; it also cannot cope with None.",
        "Zip xs with ys and keep pairs where neither is None, after checking the two lengths match (ValueError otherwise).",
        "Use plain sums of squared deviations (sxx, syy) and sxy: the n factors cancel. Fewer than 2 pairs, or sxx or syy equal to 0, gives None.",
        "return round(sxy / math.sqrt(sxx * syy), 4).",
    ],
    "dedupe_latest": [
        "'Latest' is decided by order_field, not by which row you happen to meet first.",
        "The starter keeps the first row per key. Remember the best row seen so far per key instead, and replace it when a newer one arrives.",
        "Store (position, row) per key; compare with >= so that on a tie the later row wins.",
        "At the end, sort the winners by their stored position so the output follows the input; do not sort or edit rows itself.",
        "if cur is None or r[order_field] >= cur[1][order_field]: best[r[key]] = (i, r); then return [r for _, r in sorted(best.values(), key=lambda t: t[0])].",
    ],
    "train_test_split": [
        "Reproducible means the same seed gives the same split, whatever else used the random module earlier. Call the starter twice and compare.",
        "random.shuffle uses the shared global generator, ignores your seed and reorders the caller's list.",
        "random.Random(seed) is a private generator; shuffle a list of INDEXES with it.",
        "The first round(len(rows) * test_ratio) shuffled indexes form the test set; walk rows in order to build both parts. Reject a ratio outside 0..1.",
        "idx = list(range(len(rows))); random.Random(seed).shuffle(idx); test_idx = set(idx[:n_test]); train = [r for i, r in enumerate(rows) if i not in test_idx].",
    ],
    "parse_ts": [
        "Take '2024-03-10T23:30:00-05:00': what day is that in UTC? The starter answers a different day because part of the string never reaches it.",
        "s[:19] cuts the offset off before strptime, and replace(tzinfo=utc) then claims the local clock time was UTC.",
        "datetime.fromisoformat parses offsets and fractions; rewrite a trailing 'Z' as '+00:00' for it.",
        "Only a value with no tzinfo gets UTC attached; every other one is converted with astimezone(timezone.utc). day_key then needs no change.",
        "In parse_ts: dt = datetime.fromisoformat(s); if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc); return dt.astimezone(timezone.utc).",
    ],
    "mean_by": [
        "Work out group 'a' with values [None, 10] by hand, then compare with mean_by. What did the None contribute?",
        "`r[value] or 0` adds a zero AND the count is increased for that row, so the average is pulled down.",
        "Collect a list of values per group and append only when r[value] is not None; a genuine 0 must still be appended.",
        "Create the list for every group, even one with no values: its mean is None rather than an error or a missing key.",
        "vals.setdefault(g, []); ... {g: round(sum(v) / len(v), 2) if v else None for g, v in sorted(vals.items(), key=lambda kv: str(kv[0]))}.",
    ],
    "merge_latest": [
        "Count the output of merge_latest against the number of orders. Which table makes the extra rows?",
        "customers holds one row per profile update, and the nested loop emits an order once for every matching row (and drops orders with none).",
        "First reduce customers to a dict customer_id -> newest record, then look each order up once.",
        "Replace the stored record when c['updated'] >= current['updated'] so ties go to the later row; an unknown customer gets name None.",
        "return [{**o, 'name': (latest.get(o['customer_id']) or {}).get('name')} for o in orders].",
    ],
    "impute": [
        "The fill value describes the values you HAVE. For [10, None, None] it must be 10, not 3.33.",
        "`v or 0` turns every None into a zero that is then averaged in; the strategy argument is also ignored.",
        "Build `present` from the non-None values and take statistics.fmean or statistics.median of it.",
        "Reject any strategy other than 'mean' or 'median' with ValueError; if nothing is present return an unchanged copy. Zeros are real values.",
        "fill = statistics.fmean(present) if strategy == 'mean' else statistics.median(present); return [fill if v is None else v for v in values].",
    ],
    "clip_outliers": [
        "Compute the 10th percentile of 1..10 by hand with linear interpolation (1.9) and compare with what the starter picks.",
        "present[int(n * pct / 100)] is a nearest-rank guess and at 100 it indexes one past the end (IndexError).",
        "Interpolate: pos = (n - 1) * pct / 100, then blend sorted[int(pos)] with the next element by the fraction of pos.",
        "Validate 0 <= lower_pct < upper_pct <= 100 first (ValueError), return the input copy when nothing is present, keep None in place.",
        "Write _percentile(sorted_vals, pct) returning s[lo] + (s[hi] - s[lo]) * (pos - lo) with hi = min(lo + 1, n - 1); then min(max(v, lo), hi).",
    ],
}


def build(slug: str, generic_index: int | None = None) -> dict | None:
    """Spec for a scenario slug. Generic labs pass their 0-based position among the generic slugs."""
    if slug in NAMED:
        spec = NAMED[slug](1)
        spec["hints"] = BETTER_HINTS.get(spec["fn"], spec["hints"])
        return spec
    if generic_index is None:
        return None
    task_no = generic_index % len(GENERIC_TASKS)
    variant = generic_index // len(GENERIC_TASKS) + 1
    spec = GENERIC_TASKS[task_no](variant)
    flavour = _flavour(variant, task_no)
    spec["title"] = f"{spec['title']} — {flavour}"
    spec["flavour"] = flavour
    spec["hints"] = BETTER_HINTS.get(spec["fn"], spec["hints"])
    return spec
