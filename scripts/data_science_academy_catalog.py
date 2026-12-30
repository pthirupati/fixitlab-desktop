"""Real Python data-handling labs for the academy data-science pack.

Graded by the python runtime inside the `python:3.12-alpine` sandbox, which has NO
pandas/numpy — so every lab is pure standard library (csv, json, datetime, statistics,
hashlib). The skills are the real ones: cleaning, joins, group-by, timestamps, binning,
descriptive statistics, notebook JSON, data-quality checks, exports, pipelines.

Datasets 2-10 of the datetime, visualization, statistics and notebook topics each have their own task
(data_science_academy_variants); hints are in data_science_academy_hints.

`catalog(topic, n)` -> dict(title, fn, stub, reference, instructions, visible, hidden,
symptom, hints). n (1..10) picks one of ten datasets so repeats are different data and
field names. `tests/test_data_science_academy_labs.py` proves, for every (topic, n), that
the stub FAILS and the reference PASSES all tests.
"""
from __future__ import annotations

from data_science_academy_hints import academy_hints
from data_science_academy_variants import VARIANTS

# name, id field, group field, value field, date field, three group values, unit
DOMAINS = [
    ("retail orders", "order_id", "region", "revenue", "sold_on", ("north", "south", "east"), "USD"),
    ("support tickets", "ticket_id", "team", "minutes_to_resolve", "opened_on", ("billing", "network", "access"), "min"),
    ("sensor readings", "reading_id", "sensor", "temp_c", "taken_on", ("s-a", "s-b", "s-c"), "C"),
    ("web hits", "hit_id", "page", "load_ms", "seen_on", ("home", "search", "cart"), "ms"),
    ("hospital visits", "visit_id", "ward", "wait_min", "arrived_on", ("er", "icu", "opd"), "min"),
    ("parcels", "parcel_id", "depot", "weight_kg", "shipped_on", ("delhi", "pune", "goa"), "kg"),
    ("quiz attempts", "attempt_id", "course", "score", "submitted_on", ("sql", "linux", "python"), "pts"),
    ("transactions", "txn_id", "account_type", "amount", "posted_on", ("savings", "current", "card"), "INR"),
    ("meter reads", "meter_id", "feeder", "kwh", "read_on", ("f1", "f2", "f3"), "kWh"),
    ("matches", "match_id", "map", "duration_s", "played_on", ("dust", "mirage", "inferno"), "s"),
]

TOPICS = (
    "learn-cleaning", "build-joins", "operate-groupby", "troubleshoot-datetime",
    "production-visualization", "security-statistics", "automation-notebooks",
    "backup-quality", "observability-exports", "integration-pipelines",
)


def _d(n: int) -> dict:
    name, idf, grp, val, dt, groups, unit = DOMAINS[(n - 1) % len(DOMAINS)]
    return {"name": name, "id": idf, "grp": grp, "val": val, "dt": dt, "groups": groups, "unit": unit}


def _stub(sig: str, doc: str) -> str:
    return f"def {sig}:\n    \"\"\"{doc}\"\"\"\n    raise NotImplementedError('implement {sig.split('(')[0]}')\n"


# ── 1. learn-cleaning ───────────────────────────────────────────────────────
def _learn_cleaning(n: int) -> dict:
    d = _d(n)
    i, g, v = d["id"], d["grp"], d["val"]
    g1, g2, _ = d["groups"]
    ref = '''\
_NULLS = {"", "n/a", "na", "null", "none", "-"}


def _to_number(x):
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip()
    if s.lower() in _NULLS:
        return None
    s = s.replace(",", "").replace("$", "").replace("₹", "").replace("€", "")
    try:
        return float(s)
    except ValueError:
        return None


def clean_rows(rows, id_field, group_field, value_field):
    seen, out = set(), []
    for row in rows:
        r = {k: (x.strip() if isinstance(x, str) else x) for k, x in row.items()}
        rid = r.get(id_field)
        if rid is None or rid == "":
            continue
        if str(rid) in seen:
            continue
        seen.add(str(rid))
        grp = r.get(group_field)
        r[group_field] = grp.lower() if isinstance(grp, str) else grp
        r[value_field] = _to_number(r.get(value_field))
        out.append(r)
    return out
'''
    visible = [
        ("trims whitespace and lower-cases the group",
         f"r = clean_rows([{{'{i}': ' 1 ', '{g}': ' {g1.title()} ', '{v}': '5'}}], '{i}', '{g}', '{v}')\n"
         f"assert r == [{{'{i}': '1', '{g}': '{g1}', '{v}': 5.0}}], r"),
        ("parses currency and thousands separators",
         f"r = clean_rows([{{'{i}': 1, '{g}': 'a', '{v}': '$1,200.50'}}], '{i}', '{g}', '{v}')\n"
         f"assert r[0]['{v}'] == 1200.5, r"),
    ]
    hidden = [
        ("N/A, empty and dash become None",
         f"rows = [{{'{i}': k, '{g}': 'a', '{v}': x}} for k, x in enumerate(['N/A', '', '-', 'null', None], 1)]\n"
         f"assert [r['{v}'] for r in clean_rows(rows, '{i}', '{g}', '{v}')] == [None] * 5"),
        ("rows without an id are dropped",
         f"rows = [{{'{i}': None, '{g}': 'a', '{v}': 1}}, {{'{i}': '  ', '{g}': 'a', '{v}': 2}}, {{'{i}': 3, '{g}': 'a', '{v}': 3}}]\n"
         f"assert [r['{i}'] for r in clean_rows(rows, '{i}', '{g}', '{v}')] == [3]"),
        ("duplicate ids keep the FIRST row",
         f"rows = [{{'{i}': 'x', '{g}': 'a', '{v}': 1}}, {{'{i}': ' x ', '{g}': 'b', '{v}': 2}}, {{'{i}': 'y', '{g}': 'c', '{v}': 3}}]\n"
         f"r = clean_rows(rows, '{i}', '{g}', '{v}')\nassert [(x['{i}'], x['{v}']) for x in r] == [('x', 1.0), ('y', 3.0)], r"),
        ("numbers stay numbers, negatives survive",
         f"r = clean_rows([{{'{i}': 1, '{g}': 'a', '{v}': -5}}, {{'{i}': 2, '{g}': 'a', '{v}': '-7.5'}}], '{i}', '{g}', '{v}')\n"
         f"assert [x['{v}'] for x in r] == [-5.0, -7.5]"),
        ("input is not mutated and order is preserved",
         f"rows = [{{'{i}': 2, '{g}': ' B ', '{v}': '1'}}, {{'{i}': 1, '{g}': 'A', '{v}': '2'}}]\n"
         f"snap = [dict(x) for x in rows]\nr = clean_rows(rows, '{i}', '{g}', '{v}')\n"
         f"assert rows == snap and [x['{i}'] for x in r] == [2, 1]"),
        ("unparseable text becomes None, not an exception",
         f"r = clean_rows([{{'{i}': 1, '{g}': 'a', '{v}': 'twelve'}}], '{i}', '{g}', '{v}')\nassert r[0]['{v}'] is None"),
    ]
    return dict(
        fn="clean_rows", title=f"Clean the {d['name']} export",
        stub=_stub("clean_rows(rows, id_field, group_field, value_field)",
                   "Return cleaned copies of rows (see the instructions)."),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"The {d['name']} export is messy. Implement clean_rows(rows, id_field, group_field, value_field)\n"
            f"(here: '{i}', '{g}', '{v}') returning NEW cleaned dicts, in input order:\n\n"
            "  1. strip surrounding whitespace from every string value\n"
            "  2. drop rows whose id is missing or blank\n"
            "  3. drop duplicate ids (compare as text), keeping the FIRST occurrence\n"
            "  4. lower-case the group value\n"
            f"  5. turn the value into a float: accept 1,200.50 / $30 / 7; N/A, na, null, none, '-', blank and\n"
            f"     unparseable text become None\n\n"
            "Do not modify the input rows.\n"
        ),
        symptom=f"Reports built from the {d['name']} export double-count rows and choke on '$1,200.50' and 'N/A'.",
        hints=[
            "List what is wrong with a few rows by eye before writing code.",
            "Work row by row: build a new dict instead of editing the original.",
            "A set of ids you have already seen makes first-wins deduplication one line.",
            "Write a small helper that turns one value into float-or-None; try float() and catch ValueError.",
            "Remove ',' and currency symbols before float(); check the null words case-insensitively.",
        ],
    )


# ── 2. build-joins ──────────────────────────────────────────────────────────
def _build_joins(n: int) -> dict:
    d = _d(n)
    i, g = d["id"], d["grp"]
    ref = '''\
def join_rows(left, right, key, how="inner"):
    if how not in ("inner", "left"):
        raise ValueError(how)
    index, fields = {}, []
    for r in right:
        k = r.get(key)
        if k is not None:
            index.setdefault(k, []).append(r)
        for f in r:
            if f != key and f not in fields:
                fields.append(f)
    out = []
    for l in left:
        k = l.get(key)
        matches = index.get(k, []) if k is not None else []
        if not matches and how == "left":
            matches = [None]
        for m in matches:
            row = dict(l)
            for f in fields:
                name = "right_" + f if f in l else f
                row[name] = None if m is None else m.get(f)
            out.append(row)
    return out
'''
    left = f"[{{'{i}': 1, '{g}': 'a'}}, {{'{i}': 2, '{g}': 'b'}}, {{'{i}': 3, '{g}': 'c'}}]"
    visible = [
        ("inner join keeps only matches",
         f"L = {left}\nR = [{{'{i}': 1, 'owner': 'ann'}}, {{'{i}': 3, 'owner': 'cy'}}]\n"
         f"r = join_rows(L, R, '{i}')\nassert r == [{{'{i}': 1, '{g}': 'a', 'owner': 'ann'}}, {{'{i}': 3, '{g}': 'c', 'owner': 'cy'}}], r"),
        ("left join keeps every left row",
         f"L = {left}\nR = [{{'{i}': 1, 'owner': 'ann'}}]\n"
         f"r = join_rows(L, R, '{i}', how='left')\nassert [x['owner'] for x in r] == ['ann', None, None], r"),
    ]
    hidden = [
        ("one-to-many produces one row per match, in right order",
         f"L = [{{'{i}': 1}}]\nR = [{{'{i}': 1, 'n': 'x'}}, {{'{i}': 1, 'n': 'y'}}]\n"
         f"assert [x['n'] for x in join_rows(L, R, '{i}')] == ['x', 'y']"),
        ("NULL keys never match (like SQL)",
         f"L = [{{'{i}': None, 'a': 1}}]\nR = [{{'{i}': None, 'b': 2}}]\n"
         f"assert join_rows(L, R, '{i}') == []\n"
         f"assert join_rows(L, R, '{i}', how='left') == [{{'{i}': None, 'a': 1, 'b': None}}]"),
        ("colliding column names get a right_ prefix",
         f"L = [{{'{i}': 1, 'name': 'left'}}]\nR = [{{'{i}': 1, 'name': 'right'}}]\n"
         f"assert join_rows(L, R, '{i}') == [{{'{i}': 1, 'name': 'left', 'right_name': 'right'}}]"),
        ("left rows come out in left order",
         f"L = [{{'{i}': 3}}, {{'{i}': 1}}, {{'{i}': 2}}]\nR = [{{'{i}': 1, 'v': 1}}, {{'{i}': 2, 'v': 2}}, {{'{i}': 3, 'v': 3}}]\n"
         f"assert [x['{i}'] for x in join_rows(L, R, '{i}')] == [3, 1, 2]"),
        ("unmatched left rows get None for every right column",
         f"L = [{{'{i}': 9}}]\nR = [{{'{i}': 1, 'p': 1, 'q': 2}}]\n"
         f"assert join_rows(L, R, '{i}', how='left') == [{{'{i}': 9, 'p': None, 'q': None}}]"),
        ("unknown join type is an error",
         f"try:\n    join_rows([], [], '{i}', how='outer')\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
        ("inputs are not mutated",
         f"L = [{{'{i}': 1}}]\nR = [{{'{i}': 1, 'v': 1}}]\nsl, sr = [dict(x) for x in L], [dict(x) for x in R]\n"
         f"join_rows(L, R, '{i}')\nassert L == sl and R == sr"),
    ]
    return dict(
        fn="join_rows", title=f"Join {d['name']} to their owners",
        stub=_stub("join_rows(left, right, key, how='inner')", "Join two lists of dicts on key."),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"Enrich {d['name']} with a second table. Implement join_rows(left, right, key, how='inner')\n"
            f"(key here: '{i}'), joining two lists of dicts the way SQL does:\n\n"
            "  - how='inner' keeps only left rows that have a match; how='left' keeps every left row\n"
            "  - one-to-many: one output row per matching right row (right order)\n"
            "  - output rows follow LEFT order; each is the left row plus the right row's other columns\n"
            "  - a right column whose name already exists on the left is added as right_<name>\n"
            "  - unmatched left rows (how='left') get None for every right column\n"
            "  - a key of None never matches anything, as in SQL\n"
            "  - any other value of how raises ValueError\n\n"
            "Do not modify the inputs.\n"
        ),
        symptom="A hand-rolled merge drops unmatched rows silently and multiplies others.",
        hints=[
            "Sketch two tiny tables on paper and write the join result you expect.",
            "Index the right table by key first (dict of key -> list of rows) so lookups are O(1).",
            "Collect the set of right-hand column names while indexing, so unmatched rows can be padded with None.",
            "Loop over left rows; for a left join with no matches, use a single 'empty match'.",
            "Skip None keys on both sides — only real keys may match.",
        ],
    )


# ── 3. operate-groupby ──────────────────────────────────────────────────────
def _operate_groupby(n: int) -> dict:
    d = _d(n)
    g, v = d["grp"], d["val"]
    g1, g2, g3 = d["groups"]
    ref = '''\
def summarize_groups(rows, group_field, value_field):
    buckets = {}
    for r in rows:
        key = r.get(group_field)
        key = "(missing)" if key is None else key
        vals = buckets.setdefault(key, [])
        x = r.get(value_field)
        if x is not None:
            vals.append(x)
    out = {}
    for key in sorted(buckets, key=str):
        vals = buckets[key]
        out[key] = {
            "count": len(vals),
            "sum": round(sum(vals), 2) if vals else 0,
            "mean": round(sum(vals) / len(vals), 2) if vals else None,
            "min": min(vals) if vals else None,
            "max": max(vals) if vals else None,
        }
    return out
'''
    rows = f"[{{'{g}': '{g2}', '{v}': 10}}, {{'{g}': '{g1}', '{v}': 4}}, {{'{g}': '{g1}', '{v}': 6}}]"
    visible = [
        ("count, sum, mean, min, max per group",
         f"r = summarize_groups({rows}, '{g}', '{v}')\n"
         f"assert r['{g1}'] == {{'count': 2, 'sum': 10, 'mean': 5.0, 'min': 4, 'max': 6}}, r"),
        ("groups come out sorted by name",
         f"assert list(summarize_groups({rows}, '{g}', '{v}')) == {sorted([g1, g2])!r}"),
    ]
    hidden = [
        ("missing values are ignored, not counted",
         f"r = summarize_groups([{{'{g}': 'a', '{v}': None}}, {{'{g}': 'a', '{v}': 8}}], '{g}', '{v}')\n"
         f"assert r['a'] == {{'count': 1, 'sum': 8, 'mean': 8.0, 'min': 8, 'max': 8}}, r"),
        ("a group with only missing values still appears",
         f"r = summarize_groups([{{'{g}': 'a', '{v}': None}}], '{g}', '{v}')\n"
         "assert r['a'] == {'count': 0, 'sum': 0, 'mean': None, 'min': None, 'max': None}, r"),
        ("rows with no group go to (missing)",
         f"r = summarize_groups([{{'{g}': None, '{v}': 3}}, {{'{v}': 5}}], '{g}', '{v}')\n"
         "assert r['(missing)']['count'] == 2 and r['(missing)']['sum'] == 8, r"),
        ("mean is rounded to 2 decimals",
         f"r = summarize_groups([{{'{g}': 'a', '{v}': 1}}, {{'{g}': 'a', '{v}': 1}}, {{'{g}': 'a', '{v}': 2}}], '{g}', '{v}')\n"
         "assert r['a']['mean'] == 1.33, r"),
        ("float sums are rounded to 2 decimals",
         f"r = summarize_groups([{{'{g}': 'a', '{v}': 0.1}}, {{'{g}': 'a', '{v}': 0.2}}], '{g}', '{v}')\n"
         "assert r['a']['sum'] == 0.3, r"),
        ("negative values handled",
         f"r = summarize_groups([{{'{g}': 'a', '{v}': -2}}, {{'{g}': 'a', '{v}': -8}}], '{g}', '{v}')\n"
         "assert r['a']['min'] == -8 and r['a']['max'] == -2 and r['a']['mean'] == -5.0, r"),
        ("empty input gives an empty result",
         f"assert summarize_groups([], '{g}', '{v}') == {{}}"),
    ]
    return dict(
        fn="summarize_groups", title=f"Summarise {d['name']} by {g}",
        stub=_stub("summarize_groups(rows, group_field, value_field)", "Aggregate value_field per group."),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"Operations asks for per-{g} numbers from the {d['name']}. Implement\n"
            f"summarize_groups(rows, group_field, value_field) (here '{g}', '{v}') returning a dict\n"
            "group -> {'count', 'sum', 'mean', 'min', 'max'}:\n\n"
            "  - count/sum/mean/min/max use only rows whose value is not None\n"
            "  - mean and sum are rounded to 2 decimals\n"
            "  - a group whose values are all None still appears: count 0, sum 0, others None\n"
            "  - rows with a missing/None group go under the key '(missing)'\n"
            "  - the result's keys are sorted by group name\n"
        ),
        symptom="The dashboard totals disagree with finance because None values were treated as zero and one group vanished.",
        hints=[
            "A group-by is: bucket the rows by key, then aggregate each bucket.",
            "Use a dict of key -> list of values; setdefault keeps it short.",
            "Decide what an empty bucket should report before computing a mean (avoid ZeroDivisionError).",
            "Filter None before aggregating, but still create the bucket.",
            "sorted(buckets, key=str) orders keys even if some are not strings.",
        ],
    )


# ── 4. troubleshoot-datetime ────────────────────────────────────────────────
def _troubleshoot_datetime(n: int) -> dict:
    d = _d(n)
    ref = '''\
from datetime import datetime, timezone


def to_utc_iso(value):
    try:
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(value, tz=timezone.utc)
        else:
            s = str(value).strip()
            if "/" in s:
                dt = datetime.strptime(s, "%d/%m/%Y %H:%M").replace(tzinfo=timezone.utc)
            else:
                if s.endswith("Z") or s.endswith("z"):
                    s = s[:-1] + "+00:00"
                dt = datetime.fromisoformat(s)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError):
        return None


def daily_counts(values):
    counts = {}
    for v in values:
        iso = to_utc_iso(v)
        if iso is None:
            continue
        day = iso[:10]
        counts[day] = counts.get(day, 0) + 1
    return {k: counts[k] for k in sorted(counts)}
'''
    visible = [
        ("offsets are converted to UTC",
         "assert to_utc_iso('2024-03-10T08:30:00+05:30') == '2024-03-10T03:00:00Z'"),
        ("naive timestamps are treated as UTC",
         "assert to_utc_iso('2024-03-10 08:30:00') == '2024-03-10T08:30:00Z'"),
    ]
    hidden = [
        ("a negative offset can roll the UTC date forward",
         "assert to_utc_iso('2024-03-10T23:30:00-05:00') == '2024-03-11T04:30:00Z'"),
        ("a positive offset can roll the UTC date back",
         "assert to_utc_iso('2024-03-10T01:00:00+05:30') == '2024-03-09T19:30:00Z'"),
        ("Z suffix means UTC",
         "assert to_utc_iso('2024-03-10T08:30:00Z') == '2024-03-10T08:30:00Z'"),
        ("epoch seconds (int and float)",
         "assert to_utc_iso(0) == '1970-01-01T00:00:00Z'\nassert to_utc_iso(1710000000) == '2024-03-09T16:00:00Z'\nassert to_utc_iso(1710000000.9) == '2024-03-09T16:00:00Z'"),
        ("day-first dates (DD/MM/YYYY HH:MM) are parsed day-first",
         "assert to_utc_iso('03/04/2024 09:15') == '2024-04-03T09:15:00Z'"),
        ("garbage and impossible dates return None",
         "for bad in (None, '', 'yesterday', '2024-02-30 10:00:00', '31/02/2024 10:00', True):\n"
         "    assert to_utc_iso(bad) is None, bad"),
        ("daily_counts buckets by the UTC date, sorted",
         "r = daily_counts(['2024-03-10T23:30:00-05:00', '2024-03-11 01:00:00', '2024-03-10 12:00:00', 'junk'])\n"
         "assert r == {'2024-03-10': 1, '2024-03-11': 2}, r\nassert list(r) == sorted(r)"),
        ("daily_counts of nothing is empty",
         "assert daily_counts([]) == {} and daily_counts([None, 'x']) == {}"),
    ]
    return dict(
        fn="to_utc_iso", title=f"Fix timestamps in the {d['name']} feed",
        stub=(_stub("to_utc_iso(value)", "Normalise one timestamp to UTC ISO-8601.")
              + "\n" + _stub("daily_counts(values)", "Count timestamps per UTC calendar day.")),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"The {d['name']} feed mixes timestamp styles and per-day counts are wrong around midnight.\n"
            "Implement two functions:\n\n"
            "  to_utc_iso(value) -> 'YYYY-MM-DDTHH:MM:SSZ' (UTC), accepting\n"
            "     - ISO-8601 with an offset (+05:30, -05:00) or Z: convert to UTC\n"
            "     - ISO 'YYYY-MM-DD HH:MM:SS' / 'YYYY-MM-DDTHH:MM:SS' with no zone: assume UTC\n"
            "     - epoch seconds (int or float)\n"
            "     - 'DD/MM/YYYY HH:MM' (DAY first)\n"
            "     - anything else, or an impossible date, -> None (never raise)\n\n"
            "  daily_counts(values) -> {'YYYY-MM-DD': count} by UTC date, keys sorted, skipping unparseable values\n"
        ),
        symptom="Events near midnight land on the wrong day and some rows crash the importer.",
        hints=[
            "Reproduce with a timestamp near midnight and a non-UTC offset: which day does it belong to in UTC?",
            "datetime.fromisoformat handles offsets; astimezone(timezone.utc) converts.",
            "Naive datetimes have no tzinfo — decide on UTC explicitly with .replace(tzinfo=timezone.utc).",
            "Epoch seconds: datetime.fromtimestamp(x, tz=timezone.utc). Day-first needs strptime('%d/%m/%Y %H:%M').",
            "Wrap parsing in try/except ValueError and return None; bool is an int in Python, so exclude it.",
        ],
    )


# ── 5. production-visualization ─────────────────────────────────────────────
def _production_visualization(n: int) -> dict:
    d = _d(n)
    ref = '''\
def histogram(values, bins, lo=None, hi=None):
    if bins < 1:
        raise ValueError("bins must be >= 1")
    vals = [v for v in values if v is not None]
    if lo is None or hi is None:
        if not vals:
            return []
        lo = min(vals) if lo is None else lo
        hi = max(vals) if hi is None else hi
    vals = [v for v in vals if lo <= v <= hi]
    if lo == hi:
        return [(lo, hi, len(vals))]
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in vals:
        counts[min(int((v - lo) / width), bins - 1)] += 1
    return [(round(lo + k * width, 6), round(lo + (k + 1) * width, 6), c) for k, c in enumerate(counts)]


def ascii_bars(counts, width):
    top = max(counts) if counts else 0
    out = []
    for c in counts:
        if c <= 0 or top == 0:
            out.append("")
        else:
            out.append("#" * max(1, round(c / top * width)))
    return out
'''
    visible = [
        ("equal-width bins with counts",
         "assert histogram([1, 2, 3, 4, 5, 6, 7, 8], 4) == [(1, 2.75, 2), (2.75, 4.5, 2), (4.5, 6.25, 2), (6.25, 8.0, 2)], histogram([1, 2, 3, 4, 5, 6, 7, 8], 4)"),
        ("bars scale to the width",
         "assert ascii_bars([2, 4, 1], 8) == ['####', '########', '##'], ascii_bars([2, 4, 1], 8)"),
    ]
    hidden = [
        ("the maximum belongs to the LAST bin (right edge inclusive)",
         "r = histogram([0, 10], 2)\nassert r == [(0, 5.0, 1), (5.0, 10.0, 1)], r"),
        ("a value on an inner edge goes to the upper bin",
         "r = histogram([0, 5, 10], 2)\nassert [c for _, _, c in r] == [1, 2], r"),
        ("None values are ignored",
         "r = histogram([None, 1, None, 3], 2)\nassert sum(c for _, _, c in r) == 2, r"),
        ("explicit lo/hi drop out-of-range values",
         "r = histogram([-5, 1, 2, 3, 99], 3, lo=0, hi=3)\nassert sum(c for _, _, c in r) == 3 and len(r) == 3, r"),
        ("all-equal values form a single bin",
         "assert histogram([4, 4, 4], 5) == [(4, 4, 3)]"),
        ("empty input gives no bins",
         "assert histogram([], 3) == [] and histogram([None], 3) == []"),
        ("bins must be positive",
         "try:\n    histogram([1], 0)\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
        ("small non-zero counts still show one mark; zero shows none",
         "assert ascii_bars([0, 1, 100], 10) == ['', '#', '##########'], ascii_bars([0, 1, 100], 10)"),
        ("all-zero counts give empty bars",
         "assert ascii_bars([0, 0], 5) == ['', ''] and ascii_bars([], 5) == []"),
    ]
    return dict(
        fn="histogram", title=f"Chart-ready bins for {d['name']}",
        stub=(_stub("histogram(values, bins, lo=None, hi=None)", "Equal-width histogram as (low, high, count) tuples.")
              + "\n" + _stub("ascii_bars(counts, width)", "One '#' bar per count, scaled so the largest is `width` wide.")),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"A dashboard needs the distribution of {d['val']} in the {d['name']}, but the plotting library\n"
            "is not available — produce the chart data yourself.\n\n"
            "  histogram(values, bins, lo=None, hi=None) -> [(low, high, count), ...]\n"
            "     - `bins` equal-width bins over [lo, hi] (default: min and max of the non-None values)\n"
            "     - a value on an inner edge belongs to the UPPER bin; the maximum belongs to the last bin\n"
            "     - None values and values outside [lo, hi] are ignored\n"
            "     - low/high rounded to 6 decimals; no data -> []; all values equal (lo == hi) -> one bin\n"
            "     - bins < 1 raises ValueError\n\n"
            "  ascii_bars(counts, width) -> list of '#' strings: the largest count is `width` wide, others\n"
            "     scale proportionally (rounded), any non-zero count shows at least one '#', zero shows ''\n"
        ),
        symptom="The histogram drops the largest value and bars of small groups vanish.",
        hints=[
            "Draw 4 bins over 1..8 and decide which bin each integer belongs to.",
            "width = (hi - lo) / bins; the bin index is int((v - lo) / width).",
            "v == hi gives index == bins — clamp it to the last bin.",
            "Handle lo == hi separately (width would be 0).",
            "For bars: scale by the max count, round, then max(1, ...) for non-zero counts.",
        ],
    )


# ── 6. security-statistics ──────────────────────────────────────────────────
def _security_statistics(n: int) -> dict:
    d = _d(n)
    ref = '''\
import statistics


def describe(values):
    vals = [v for v in values if v is not None]
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean": None, "median": None, "stdev": None, "p90": None}
    srt = sorted(vals)
    pos = (n - 1) * 0.9
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    p90 = srt[lo] + (srt[hi] - srt[lo]) * (pos - lo)
    return {
        "n": n,
        "mean": round(statistics.fmean(vals), 4),
        "median": round(statistics.median(vals), 4),
        "stdev": round(statistics.stdev(vals), 4) if n > 1 else None,
        "p90": round(p90, 4),
    }


def outliers(values, k=3.0):
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return []
    mean = statistics.fmean(vals)
    sd = statistics.stdev(vals)
    if sd == 0:
        return []
    return [i for i, v in enumerate(values) if v is not None and abs(v - mean) / sd > k]
'''
    data = "[10, 12, 11, 13, 12, 11, 10, 12, 95, 11, 12]"
    visible = [
        ("describe: n, mean, median, stdev, p90",
         "r = describe([1, 2, 3, 4, 5])\nassert r == {'n': 5, 'mean': 3.0, 'median': 3, 'stdev': 1.5811, 'p90': 4.6}, r"),
        ("outliers returns the index of the spike",
         f"assert outliers({data}, k=2.0) == [8]"),
    ]
    hidden = [
        ("None values are skipped by describe",
         "r = describe([None, 2, 4, None])\nassert r['n'] == 2 and r['mean'] == 3.0 and r['median'] == 3.0, r"),
        ("a single value has no stdev",
         "r = describe([7])\nassert r['n'] == 1 and r['stdev'] is None and r['p90'] == 7, r"),
        ("empty input is all None with n == 0",
         "assert describe([]) == {'n': 0, 'mean': None, 'median': None, 'stdev': None, 'p90': None}"),
        ("p90 interpolates linearly between ranks",
         "assert describe([10, 20])['p90'] == 19.0 and describe(list(range(1, 11)))['p90'] == 9.1"),
        ("stdev is the SAMPLE stdev (n-1)",
         "assert describe([2, 4, 4, 4, 5, 5, 7, 9])['stdev'] == 2.1381"),
        ("outlier indexes count None positions too",
         f"v = [None] + {data}\nassert outliers(v, k=2.0) == [9], outliers(v, k=2.0)"),
        ("a constant series has no outliers and no crash",
         "assert outliers([5, 5, 5, 5]) == []"),
        ("too little data has no outliers",
         "assert outliers([]) == [] and outliers([1]) == [] and outliers([None, 3]) == []"),
        ("the threshold is respected",
         f"assert outliers({data}, k=4.0) == []"),
    ]
    return dict(
        fn="describe", title=f"Spot anomalies in the {d['name']}",
        stub=(_stub("describe(values)", "Descriptive statistics of the non-None values.")
              + "\n" + _stub("outliers(values, k=3.0)", "Indexes of values more than k sample-stdevs from the mean.")),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"Security wants to flag suspicious {d['val']} values in the {d['name']}. Use the standard\n"
            "library (`statistics`) — no numpy.\n\n"
            "  describe(values) -> {'n', 'mean', 'median', 'stdev', 'p90'} over the non-None values\n"
            "     - stdev is the SAMPLE standard deviation (None when n < 2)\n"
            "     - p90 is the 90th percentile with linear interpolation (position (n-1)*0.9 in sorted data)\n"
            "     - everything rounded to 4 decimals; no data -> n 0 and all None\n\n"
            "  outliers(values, k=3.0) -> indexes (into the ORIGINAL list, None positions count) of values whose\n"
            "     |value - mean| / stdev > k, using the sample stdev of the non-None values;\n"
            "     fewer than 2 values or a zero stdev -> []\n"
        ),
        symptom="The anomaly alert fires on constant data (ZeroDivisionError) and misses real spikes.",
        hints=[
            "Filter out None first; most edge cases come from short or constant data.",
            "statistics.stdev is the sample stdev (n-1); statistics.pstdev is the population one.",
            "Percentile with interpolation: pos = (n-1)*p; blend sorted[floor] and sorted[floor+1].",
            "Guard stdev == 0 before dividing.",
            "enumerate the ORIGINAL list so returned indexes still line up with it.",
        ],
    )


# ── 7. automation-notebooks ─────────────────────────────────────────────────
def _automation_notebooks(n: int) -> dict:
    d = _d(n)
    ref = '''\
import copy


def build_notebook(title, steps):
    cells = [{"cell_type": "markdown", "metadata": {}, "source": ["# " + title]}]
    for kind, text in steps:
        lines = text.splitlines(keepends=True)
        if kind == "markdown":
            cells.append({"cell_type": "markdown", "metadata": {}, "source": lines})
        elif kind == "code":
            cells.append({"cell_type": "code", "metadata": {}, "execution_count": None,
                          "outputs": [], "source": lines})
        else:
            raise ValueError("unknown cell kind: %r" % (kind,))
    return {
        "nbformat": 4,
        "nbformat_minor": 4,
        "metadata": {
            "kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
            "language_info": {"name": "python"},
        },
        "cells": cells,
    }


def strip_outputs(nb):
    out = copy.deepcopy(nb)
    for cell in out.get("cells", []):
        if cell.get("cell_type") == "code":
            cell["outputs"] = []
            cell["execution_count"] = None
    return out
'''
    visible = [
        ("a title cell then one cell per step",
         "nb = build_notebook('Report', [('code', 'x = 1'), ('markdown', 'done')])\n"
         "assert [c['cell_type'] for c in nb['cells']] == ['markdown', 'code', 'markdown'], nb\n"
         "assert nb['cells'][0]['source'] == ['# Report']"),
        ("nbformat 4 with a python3 kernel",
         "nb = build_notebook('R', [])\nassert nb['nbformat'] == 4 and nb['nbformat_minor'] == 4\n"
         "assert nb['metadata']['kernelspec']['name'] == 'python3' and nb['cells'] != []"),
    ]
    hidden = [
        ("code cells carry the fields Jupyter requires",
         "c = build_notebook('R', [('code', 'a\\nb')])['cells'][1]\n"
         "assert c['execution_count'] is None and c['outputs'] == [] and c['metadata'] == {}, c\n"
         "assert c['source'] == ['a\\n', 'b'], c['source']"),
        ("markdown cells have no outputs or execution_count",
         "c = build_notebook('R', [('markdown', '## hi')])['cells'][1]\n"
         "assert set(c) == {'cell_type', 'metadata', 'source'}, c"),
        ("unknown cell kinds are rejected",
         "try:\n    build_notebook('R', [('raw', 'x')])\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
        ("the notebook is JSON-serialisable",
         "import json\njson.dumps(build_notebook('R', [('code', 'print(1)')]))"),
        ("each notebook gets its own cells (no shared mutable state)",
         "a = build_notebook('A', [('code', 'x')])\nb = build_notebook('B', [('code', 'y')])\n"
         "a['cells'][1]['outputs'].append('junk')\nassert b['cells'][1]['outputs'] == []"),
        ("strip_outputs clears outputs and execution counts",
         "nb = build_notebook('R', [('code', 'x')])\nnb['cells'][1]['outputs'] = [{'output_type': 'stream'}]\n"
         "nb['cells'][1]['execution_count'] = 7\ns = strip_outputs(nb)\n"
         "assert s['cells'][1]['outputs'] == [] and s['cells'][1]['execution_count'] is None"),
        ("strip_outputs does not modify the original",
         "nb = build_notebook('R', [('code', 'x')])\nnb['cells'][1]['outputs'] = [1]\nstrip_outputs(nb)\n"
         "assert nb['cells'][1]['outputs'] == [1]"),
        ("strip_outputs leaves markdown and source untouched",
         "nb = build_notebook('R', [('markdown', 'keep'), ('code', 'z = 2')])\ns = strip_outputs(nb)\n"
         "assert s['cells'][1]['source'] == ['keep'] and s['cells'][2]['source'] == ['z = 2']"),
    ]
    return dict(
        fn="build_notebook", title=f"Generate the {d['name']} report notebook",
        stub=(_stub("build_notebook(title, steps)", "Return a nbformat-4 notebook dict.")
              + "\n" + _stub("strip_outputs(nb)", "Return a copy of nb with all code-cell outputs cleared.")),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"The weekly {d['name']} report is a notebook; automate it. A notebook file is JSON.\n\n"
            "  build_notebook(title, steps) -> dict (nbformat 4, nbformat_minor 4)\n"
            "     - metadata: kernelspec {name 'python3', display_name 'Python 3', language 'python'} and\n"
            "       language_info {name 'python'}\n"
            "     - first cell: markdown with source ['# <title>']\n"
            "     - then one cell per (kind, text) step: kind 'markdown' or 'code' (anything else -> ValueError)\n"
            "     - source is text.splitlines(keepends=True)\n"
            "     - code cells: metadata {}, execution_count None, outputs []; markdown cells: metadata {} only\n\n"
            "  strip_outputs(nb) -> deep copy with every code cell's outputs [] and execution_count None\n"
            "     (commit notebooks without stale outputs); the original must not change\n"
        ),
        symptom="Notebooks committed with huge outputs; generated notebooks fail to open in Jupyter.",
        hints=[
            "Open any .ipynb in a text editor — it is plain JSON with a 'cells' list.",
            "Build every cell as a fresh dict so notebooks never share mutable lists.",
            "splitlines(keepends=True) keeps the newline on all but the last line, as Jupyter expects.",
            "Only code cells have outputs and execution_count.",
            "copy.deepcopy makes strip_outputs safe for the caller's data.",
        ],
    )


# ── 8. backup-quality ───────────────────────────────────────────────────────
def _backup_quality(n: int) -> dict:
    d = _d(n)
    i, v = d["id"], d["val"]
    ref = '''\
import hashlib
import json


def _blank(x):
    return x is None or (isinstance(x, str) and x.strip() == "")


def quality_report(rows, required_fields, key_field):
    missing = {f: 0 for f in required_fields}
    seen, dups = set(), set()
    for r in rows:
        for f in required_fields:
            if _blank(r.get(f)):
                missing[f] += 1
        k = r.get(key_field)
        if k in seen:
            dups.add(k)
        seen.add(k)
    return {
        "rows": len(rows),
        "missing": missing,
        "duplicates": sorted(dups, key=str),
        "passed": not any(missing.values()) and not dups,
    }


def fingerprint(rows):
    canon = sorted(json.dumps(r, sort_keys=True, default=str) for r in rows)
    return hashlib.sha256(json.dumps(canon).encode("utf-8")).hexdigest()
'''
    visible = [
        ("a clean dataset passes",
         f"r = quality_report([{{'{i}': 1, '{v}': 5}}, {{'{i}': 2, '{v}': 6}}], ['{i}', '{v}'], '{i}')\n"
         f"assert r == {{'rows': 2, 'missing': {{'{i}': 0, '{v}': 0}}, 'duplicates': [], 'passed': True}}, r"),
        ("same rows in a different order have the same fingerprint",
         f"a = [{{'{i}': 1}}, {{'{i}': 2}}]\nb = [{{'{i}': 2}}, {{'{i}': 1}}]\nassert fingerprint(a) == fingerprint(b)"),
    ]
    hidden = [
        ("None, empty and blank count as missing; absent keys too",
         f"rows = [{{'{i}': 1, '{v}': None}}, {{'{i}': 2, '{v}': ''}}, {{'{i}': 3, '{v}': '  '}}, {{'{i}': 4}}, {{'{i}': 5, '{v}': 0}}]\n"
         f"r = quality_report(rows, ['{v}'], '{i}')\nassert r['missing'] == {{'{v}': 4}} and r['passed'] is False, r"),
        ("duplicate keys are listed once, sorted",
         f"rows = [{{'{i}': 'b'}}, {{'{i}': 'a'}}, {{'{i}': 'b'}}, {{'{i}': 'b'}}, {{'{i}': 'a'}}]\n"
         f"r = quality_report(rows, [], '{i}')\nassert r['duplicates'] == ['a', 'b'] and r['passed'] is False, r"),
        ("zero is a real value, not missing",
         f"r = quality_report([{{'{i}': 1, '{v}': 0}}], ['{v}'], '{i}')\nassert r['passed'] is True, r"),
        ("an empty dataset passes with 0 rows",
         f"assert quality_report([], ['{i}'], '{i}') == {{'rows': 0, 'missing': {{'{i}': 0}}, 'duplicates': [], 'passed': True}}"),
        ("fingerprint ignores the key order inside a row",
         f"assert fingerprint([{{'a': 1, 'b': 2}}]) == fingerprint([{{'b': 2, 'a': 1}}])"),
        ("fingerprint changes when a value changes",
         f"assert fingerprint([{{'{i}': 1, '{v}': 5}}]) != fingerprint([{{'{i}': 1, '{v}': 6}}])"),
        ("fingerprint notices a duplicated row",
         f"a = [{{'{i}': 1}}]\nassert fingerprint(a) != fingerprint(a + a)"),
        ("fingerprint is a 64-character hex digest, even for no rows",
         "f = fingerprint([])\nassert len(f) == 64 and int(f, 16) >= 0"),
    ]
    return dict(
        fn="quality_report", title=f"Verify the {d['name']} backup",
        stub=(_stub("quality_report(rows, required_fields, key_field)", "Data-quality summary of rows.")
              + "\n" + _stub("fingerprint(rows)", "Order-independent SHA-256 of the dataset.")),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"Before trusting a restore of the {d['name']} backup, check the data and compare it to the source.\n\n"
            "  quality_report(rows, required_fields, key_field) -> dict\n"
            "     'rows': how many rows; 'missing': {field: how many rows lack it} for EVERY required field\n"
            "     (None, '' and whitespace-only strings or an absent key count as missing — 0 does not);\n"
            "     'duplicates': each key value that appears more than once, once, sorted;\n"
            "     'passed': True only when nothing is missing and there are no duplicates\n\n"
            "  fingerprint(rows) -> SHA-256 hex digest of the dataset that is the same for any row order\n"
            "     and any key order inside a row, but changes if any value changes or a row is added/removed\n"
            "     (including an exact duplicate row)\n"
        ),
        symptom="A restore 'looked fine' but silently lost values and duplicated rows.",
        hints=[
            "Write down what 'same data' means: same multiset of rows, regardless of order.",
            "json.dumps(row, sort_keys=True) gives a canonical text for one row.",
            "Sort the canonical row strings, then hash the whole list — duplicates still show up.",
            "Missing means None or blank text; do not use `not value` (it would flag 0).",
            "Track keys you have seen in a set and collect the repeats in another.",
        ],
    )


# ── 9. observability-exports ────────────────────────────────────────────────
def _observability_exports(n: int) -> dict:
    d = _d(n)
    i, g, v = d["id"], d["grp"], d["val"]
    ref = '''\
import csv
import io
import json
import re


def to_csv(rows, fields):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\\n")
    w.writerow(fields)
    for r in rows:
        w.writerow(["" if r.get(f) is None else r.get(f) for f in fields])
    return buf.getvalue()


def to_jsonl(rows):
    return "".join(json.dumps(r, sort_keys=True) + "\\n" for r in rows)


def _esc_label(s):
    return str(s).replace("\\\\", "\\\\\\\\").replace('"', '\\\\"').replace("\\n", "\\\\n")


def to_prom_gauge(name, help_text, samples):
    if not re.fullmatch(r"[a-zA-Z_:][a-zA-Z0-9_:]*", name):
        raise ValueError("bad metric name: %r" % (name,))
    help_esc = help_text.replace("\\\\", "\\\\\\\\").replace("\\n", "\\\\n")
    lines = ["# HELP %s %s" % (name, help_esc), "# TYPE %s gauge" % name]
    for labels, value in samples:
        if labels:
            inner = ",".join('%s="%s"' % (k, _esc_label(labels[k])) for k in sorted(labels))
            lines.append("%s{%s} %s" % (name, inner, value))
        else:
            lines.append("%s %s" % (name, value))
    return "\\n".join(lines) + "\\n"
'''
    visible = [
        ("csv has a header and one line per row",
         f"assert to_csv([{{'{i}': 1, '{g}': 'a'}}, {{'{i}': 2, '{g}': 'b'}}], ['{i}', '{g}']) == '{i},{g}\\n1,a\\n2,b\\n'"),
        ("prometheus gauge text",
         f"t = to_prom_gauge('{v}_avg', 'Average {v}', [({{'{g}': 'x'}}, 5)])\n"
         f"assert t == '# HELP {v}_avg Average {v}\\n# TYPE {v}_avg gauge\\n{v}_avg{{{g}=\"x\"}} 5\\n', repr(t)"),
    ]
    hidden = [
        ("csv quotes commas, quotes and newlines",
         "t = to_csv([{'a': 'x,y', 'b': 'say \"hi\"', 'c': 'l1\\nl2'}], ['a', 'b', 'c'])\n"
         "assert t == 'a,b,c\\n\"x,y\",\"say \"\"hi\"\"\",\"l1\\nl2\"\\n', repr(t)"),
        ("csv writes None and absent fields as empty, in the given field order",
         "t = to_csv([{'b': 2, 'a': None}], ['b', 'a', 'z'])\nassert t == 'b,a,z\\n2,,\\n', repr(t)"),
        ("csv of no rows is just the header",
         "assert to_csv([], ['a', 'b']) == 'a,b\\n'"),
        ("jsonl: one sorted-key JSON object per line, trailing newline",
         "assert to_jsonl([{'b': 1, 'a': 2}, {'a': 3}]) == '{\"a\": 2, \"b\": 1}\\n{\"a\": 3}\\n'"),
        ("jsonl of nothing is the empty string",
         "assert to_jsonl([]) == ''"),
        ("gauge without labels, labels sorted by name",
         "t = to_prom_gauge('m', 'h', [({}, 1), ({'z': 'b', 'a': 'c'}, 2.5)])\n"
         "assert t.splitlines()[2:] == ['m 1', 'm{a=\"c\",z=\"b\"} 2.5'], t"),
        ("label values are escaped",
         "t = to_prom_gauge('m', 'h', [({'k': 'a\"b\\\\c\\nd'}, 1)])\n"
         "assert t.splitlines()[2] == 'm{k=\"a\\\\\"b\\\\\\\\c\\\\nd\"} 1', repr(t)"),
        ("HELP text escapes backslash and newline",
         "t = to_prom_gauge('m', 'two\\nlines', [])\nassert t.splitlines()[0] == '# HELP m two\\\\nlines', repr(t)"),
        ("invalid metric names are rejected",
         "for bad in ('1abc', 'a-b', '', 'a b'):\n    try:\n        to_prom_gauge(bad, 'h', [])\n        raise SystemExit('accepted ' + bad)\n    except ValueError:\n        pass"),
    ]
    return dict(
        fn="to_csv", title=f"Export {d['name']} for dashboards",
        stub=(_stub("to_csv(rows, fields)", "CSV text with a header row.")
              + "\n" + _stub("to_jsonl(rows)", "JSON Lines text.")
              + "\n" + _stub("to_prom_gauge(name, help_text, samples)", "Prometheus text exposition for one gauge.")),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"Ship the {d['name']} metrics to three consumers. Use the standard library.\n\n"
            "  to_csv(rows, fields) -> text: header line, then one line per row in `fields` order; None/absent\n"
            "     values are empty; use '\\n' line endings; quoting per RFC 4180 (csv module)\n"
            "  to_jsonl(rows) -> one JSON object per line with sorted keys, each line ending in '\\n'\n"
            "  to_prom_gauge(name, help_text, samples) -> Prometheus text format for one gauge:\n"
            "       # HELP <name> <help>      (escape \\\\ and newline in help)\n"
            "       # TYPE <name> gauge\n"
            "       <name>{k=\"v\",...} <value>   (samples = [(labels_dict, value)]; labels sorted by key;\n"
            "                                    no braces when there are no labels; escape \\\\, \" and newline\n"
            "                                    in label values; value rendered with str())\n"
            "     name must match [a-zA-Z_:][a-zA-Z0-9_:]* else ValueError. The text ends with a newline.\n"
        ),
        symptom="The CSV breaks on commas in names and Prometheus rejects the scrape.",
        hints=[
            "Never build CSV by joining with commas — the csv module handles quoting.",
            "csv.writer(buf, lineterminator='\\n') and io.StringIO give you a string.",
            "json.dumps(row, sort_keys=True) makes output stable between runs.",
            "Prometheus escaping: backslash first, then quote, then newline.",
            "re.fullmatch validates the metric name.",
        ],
    )


# ── 10. integration-pipelines ───────────────────────────────────────────────
def _integration_pipelines(n: int) -> dict:
    d = _d(n)
    i, v = d["id"], d["val"]
    ref = '''\
import copy


def run_pipeline(rows, steps):
    for name, kind, fn in steps:
        if kind not in ("filter", "map", "validate"):
            raise ValueError("unknown step kind: %r" % (kind,))
    out, rejects = [], []
    for original in rows:
        row = copy.deepcopy(original)
        keep = True
        for name, kind, fn in steps:
            try:
                if kind == "filter":
                    if not fn(row):
                        keep = False
                        break
                elif kind == "map":
                    row = fn(row)
                else:
                    err = fn(row)
                    if err:
                        raise ValueError(err)
            except Exception as exc:
                rejects.append({"step": name, "reason": "%s: %s" % (type(exc).__name__, exc), "row": original})
                keep = False
                break
        if keep:
            out.append(row)
    return out, rejects
'''
    steps = (f"[('parse', 'map', lambda r: {{**r, '{v}': float(r['{v}'])}}), "
             f"('positive', 'filter', lambda r: r['{v}'] > 0)]")
    visible = [
        ("map then filter",
         f"rows = [{{'{i}': 1, '{v}': '5'}}, {{'{i}': 2, '{v}': '-1'}}]\nout, rej = run_pipeline(rows, {steps})\n"
         f"assert out == [{{'{i}': 1, '{v}': 5.0}}] and rej == [], (out, rej)"),
        ("a failing row is rejected, not fatal",
         f"rows = [{{'{i}': 1, '{v}': 'x'}}, {{'{i}': 2, '{v}': '3'}}]\nout, rej = run_pipeline(rows, {steps})\n"
         f"assert [r['{i}'] for r in out] == [2] and len(rej) == 1 and rej[0]['step'] == 'parse', (out, rej)"),
    ]
    hidden = [
        ("rejects carry the step, reason and the ORIGINAL row",
         f"rows = [{{'{i}': 1, '{v}': 'x'}}]\nout, rej = run_pipeline(rows, {steps})\n"
         f"assert rej[0]['row'] == {{'{i}': 1, '{v}': 'x'}} and 'ValueError' in rej[0]['reason'], rej"),
        ("filtered-out rows are dropped silently, not rejected",
         f"rows = [{{'{i}': 1, '{v}': '-4'}}]\nout, rej = run_pipeline(rows, {steps})\nassert out == [] and rej == []"),
        ("order of surviving rows is preserved",
         f"rows = [{{'{i}': k, '{v}': str(k)}} for k in (3, 1, 2)]\nout, _ = run_pipeline(rows, {steps})\n"
         f"assert [r['{i}'] for r in out] == [3, 1, 2]"),
        ("input rows are never mutated, even by a map that edits in place",
         f"def bad(r):\n    r['{v}'] = 99\n    return r\n"
         f"rows = [{{'{i}': 1, '{v}': 1}}]\nout, _ = run_pipeline(rows, [('inplace', 'map', bad)])\n"
         f"assert rows == [{{'{i}': 1, '{v}': 1}}] and out == [{{'{i}': 1, '{v}': 99}}]"),
        ("validate steps reject with their message",
         f"chk = ('need-id', 'validate', lambda r: None if r.get('{i}') else 'missing id')\n"
         f"out, rej = run_pipeline([{{'{v}': 1}}, {{'{i}': 2}}], [chk])\n"
         f"assert len(out) == 1 and rej[0]['reason'].endswith('missing id') and rej[0]['step'] == 'need-id', rej"),
        ("an unknown step kind fails fast, before any row is processed",
         "try:\n    run_pipeline([], [('s', 'explode', lambda r: r)])\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
        ("no steps returns every row; no rows returns nothing",
         f"rows = [{{'{i}': 1}}]\nassert run_pipeline(rows, []) == (rows, [])\nassert run_pipeline([], {steps}) == ([], [])"),
        ("a row is rejected at the FIRST failing step only",
         f"calls = []\n"
         f"s = [('a', 'map', lambda r: 1 / 0), ('b', 'map', lambda r: calls.append(1) or r)]\n"
         f"out, rej = run_pipeline([{{'{i}': 1}}], s)\nassert len(rej) == 1 and rej[0]['step'] == 'a' and calls == []"),
    ]
    return dict(
        fn="run_pipeline", title=f"Resilient {d['name']} ingestion pipeline",
        stub=_stub("run_pipeline(rows, steps)", "Run rows through steps; return (output_rows, rejects)."),
        reference=ref, visible=visible, hidden=hidden,
        instructions=(
            f"The nightly {d['name']} load stops at the first bad row. Implement\n"
            "run_pipeline(rows, steps) -> (output_rows, rejects), where steps is a list of\n"
            "(name, kind, fn) and kind is one of:\n\n"
            "  'filter'   keep the row only if fn(row) is truthy (a dropped row is NOT a reject)\n"
            "  'map'      replace the row with fn(row)\n"
            "  'validate' fn(row) returns None when fine, or an error message string -> reject\n\n"
            "Rules:\n"
            "  - an exception inside any step rejects that row (processing continues with the next row)\n"
            "  - a reject is {'step': name, 'reason': '<ExcType>: <message>', 'row': <the ORIGINAL input row>};\n"
            "    for validate errors the reason is 'ValueError: <message>'\n"
            "  - a row stops at its first failing step\n"
            "  - surviving rows keep input order; the caller's rows are never mutated\n"
            "  - an unknown kind raises ValueError up front, before processing anything\n"
        ),
        symptom="One malformed row aborts the nightly load and nobody knows which row or why.",
        hints=[
            "Decide the unit of failure: one row, not the whole batch.",
            "Wrap each step call in try/except Exception and record where it happened.",
            "Work on copy.deepcopy(row) so a mutating step cannot corrupt the input.",
            "Check step kinds before the loop so a typo fails fast.",
            "Keep the original row for the reject record — it is what an operator will want to fix.",
        ],
    )


_BUILDERS = {
    "learn-cleaning": _learn_cleaning,
    "build-joins": _build_joins,
    "operate-groupby": _operate_groupby,
    "troubleshoot-datetime": _troubleshoot_datetime,
    "production-visualization": _production_visualization,
    "security-statistics": _security_statistics,
    "automation-notebooks": _automation_notebooks,
    "backup-quality": _backup_quality,
    "observability-exports": _observability_exports,
    "integration-pipelines": _integration_pipelines,
}


def catalog(topic: str, n: int) -> dict | None:
    fn = _BUILDERS.get(topic)
    if not fn:
        return None
    variant = VARIANTS.get((topic, n))
    spec = dict(variant) if variant else fn(n)
    # a variant task brings its own hints; the shared ones describe the dataset-1 task
    hints = None if variant and topic == "observability-exports" else academy_hints(topic, n, _d(n))
    if hints:
        spec["hints"] = hints
    return spec
