"""Per-dataset progressive hints (concept first, near-solution last) for the academy data-science labs.

Six topics keep one task across the ten datasets (the data and field names differ), so their hints are built
around a worked example from that dataset. The first retail-orders lab of the four topics with per-dataset
tasks is also covered here; datasets 2-10 of those carry their hints in data_science_academy_variants.
"""
from __future__ import annotations

# n -> facts used in the hints: a dirty raw value and its number, two record ids, an "owner" column and value,
# what a zero or negative value really means there, and a free-text value that breaks naive CSV.
FACTS = {
    1: dict(raw="$1,200.50", num="1200.5", a="ORD-17", b="ORD-18", owner="manager", who="Asha",
            zero="a 0 revenue line is a free replacement order", note="Smith, Jones & Co"),
    2: dict(raw="1,440", num="1440.0", a="TCK-201", b="TCK-202", owner="lead", who="Ravi",
            zero="0 minutes means the ticket was solved on first contact", note="VPN down, again"),
    3: dict(raw="-7.5", num="-7.5", a="R-9001", b="R-9002", owner="site", who="boiler-room",
            zero="0 C and negative temperatures are genuine readings", note="probe \"B\", north wall"),
    4: dict(raw="1,030", num="1030.0", a="H-55", b="H-56", owner="squad", who="checkout",
            zero="a 0 ms load is a cache hit that still happened", note="/search?q=a,b"),
    5: dict(raw="N/A", num="None", a="V-310", b="V-311", owner="matron", who="Lakshmi",
            zero="a 0 minute wait is a patient seen on arrival", note="fever, cough"),
    6: dict(raw="12.0", num="12.0", a="PCL-4", b="PCL-5", owner="supervisor", who="Imran",
            zero="a 0 kg entry is a letter the scale cannot register", note="Fragile, this side up"),
    7: dict(raw="null", num="None", a="ATT-61", b="ATT-62", owner="tutor", who="Meena",
            zero="a score of 0 is a real attempt, not a missing one", note="retake, approved"),
    8: dict(raw="₹5,000", num="5000.0", a="TXN-8", b="TXN-9", owner="branch", who="MG-Road",
            zero="a negative amount is a refund and must stay negative", note="rent, March"),
    9: dict(raw="€30", num="30.0", a="M-118", b="M-119", owner="technician", who="Joseph",
            zero="0 kWh is what an empty flat really reports", note="access blocked, dog"),
    10: dict(raw="-", num="None", a="G-700", b="G-701", owner="referee", who="Tara",
             zero="a 0 s match is a forfeit that must be counted", note="server lag, replayed"),
}

# the opening (concept) hint of each dataset, per topic
_OPEN = {
    "learn-cleaning": {
        1: "Finance counts an order twice when the export repeats its row, and cannot add '$1,200.50' as text. Separate the row-level rules (which rows survive) from the field-level rules (what each value becomes).",
        2: "The help-desk export repeats tickets on every status sync and writes long resolutions as '1,440'. Decide per row whether it stays, then normalise the fields of the rows that do.",
        3: "Loggers re-send readings after a network drop and send padded text. A sub-zero temperature is valid data; only unreadable text should turn into None.",
        4: "The same hit can be logged by two edge servers. Deduplication has to happen on the trimmed id, so clean the strings before comparing them.",
        5: "Ward staff type N/A when a wait was not recorded. 'Unknown' and '0 minutes' are different facts, so never turn one into the other.",
        6: "Depot scanners add stray spaces to parcel ids, which makes one parcel look like two. Trim first, deduplicate second.",
        7: "A quiz platform writes null for unmarked attempts and 0 for marked ones. Keep that difference through the clean-up.",
        8: "Refunds are negative, card amounts carry currency symbols and thousands separators, and retries duplicate a payment. Each of those is a separate rule.",
        9: "Meters are read twice when a technician resubmits; the first reading is the one billed. Order of the input therefore matters.",
        10: "The match server writes '-' when a match was aborted before a duration existed, and repeats rows on reconnect.",
    },
    "build-joins": {
        1: "Each order needs its account manager. The risk in a hand-rolled merge is that orders without one silently disappear, or appear twice.",
        2: "Tickets are matched to a team lead. A left join must keep unassigned tickets visible, because those are the ones about to breach.",
        3: "Readings are matched to the site that owns the probe. A probe listed twice in the site table must yield two rows, exactly as SQL would.",
        4: "Hits are enriched with the owning squad. Think of the second table as a lookup that may hold zero, one or many rows per key.",
        5: "Visits are matched to the matron on duty. A visit with a missing id must never be glued to another row that also lacks one.",
        6: "Parcels get their depot supervisor. Both tables may carry a column with the same name, and neither value may be lost.",
        7: "Attempts get the tutor responsible. Unmatched attempts still need the tutor column, filled with None, so reports have a fixed shape.",
        8: "Transactions are enriched from the branch table. A duplicated or dropped row changes money totals, so row counts matter.",
        9: "Meter reads get the technician for the route. The output must follow the order of the reads, not of the technician table.",
        10: "Matches get their referee. Decide what the join should produce when the referee table has no entry for a match.",
    },
    "operate-groupby": {
        1: "Regional totals disagree with finance because an empty revenue was added as zero and counted. Count only what was actually recorded.",
        2: "Team averages look great because tickets without a resolution time count as 0 minutes. A missing time belongs in neither the sum nor the count.",
        3: "A dead sensor sends None. It should still appear in the report, with a count of 0, so that somebody notices it.",
        4: "Page load averages must ignore hits with no timing, while a page whose timings are all missing must not vanish from the table.",
        5: "Ward statistics need two passes in your head: first put each visit in its ward, then summarise the waits that exist.",
        6: "Depot weight totals are floats; adding many of them leaves tails like 0.30000000000000004 that the report must not show.",
        7: "Course means include real zero scores but exclude unmarked attempts. `if score` would wrongly drop the zeros.",
        8: "Account totals mix positive and negative amounts, so min can be below zero and a sum can legitimately be 0.",
        9: "Feeder reports need every feeder listed, even one with no usable reading, and rows with no feeder collected under '(missing)'.",
        10: "Per-map durations must be summarised only over matches that finished, and listed alphabetically by map.",
    },
    "backup-quality": {
        1: "A restored order table 'looked fine' because nobody compared contents. You need two answers: is the data complete, and is it the same data.",
        2: "After restoring the ticket database, some tickets exist twice and some lost fields. Row counts alone would not reveal that both happened.",
        3: "A restore may return readings in any order, so comparing position by position is useless. Compare the data as a collection of rows.",
        4: "Hit logs are restored from several shards and arrive shuffled. The check must not care about order but must care about repeats.",
        5: "For patient visits a silently blanked field is the worst outcome. Decide precisely what counts as blank.",
        6: "A parcel manifest restore can duplicate a parcel. The fingerprint must change then, even though no new value appears.",
        7: "A score of 0 restored as 0 is correct; restored as '' it is data loss. The report has to tell those apart.",
        8: "Ledger restores must prove that not one amount changed. A digest of a canonical form does that cheaply.",
        9: "Meter backups come back with columns in another order. Column order is not a data change.",
        10: "Match history is verified after migration: missing durations and duplicated match ids are the two failure modes to report.",
    },
    "observability-exports": {
        1: "Order metrics go to a spreadsheet, a log pipeline and Prometheus. Each format has its own escaping rules; do not reuse one for another.",
        2: "Ticket subjects contain commas and quotes, which shift CSV columns when rows are joined by hand.",
        3: "Probe descriptions contain quotes, which must be escaped differently in CSV and in Prometheus label values.",
        4: "URLs carry commas and query strings. Exporters must quote or escape them, not strip them.",
        5: "Visit notes are free text. A None wait must become an empty CSV cell, not the word None.",
        6: "Parcel labels include commas; a stable JSON line order keeps nightly diffs small.",
        7: "Course names become Prometheus labels, and the metric name itself has a restricted alphabet.",
        8: "Payment memos contain separators. Refunds are negative numbers and must be exported as numbers.",
        9: "Feeder readings are scraped by Prometheus, which rejects the whole page for one bad line.",
        10: "Match notes hold free text; three consumers need three serialisations of the same rows.",
    },
    "integration-pipelines": {
        1: "One order with a text revenue should not stop the nightly load. Treat each row as its own small transaction.",
        2: "A ticket with no resolution time is normal; a ticket that crashes the parser must be set aside with the reason.",
        3: "A garbled probe message raises inside a transform. Capture which step failed and keep loading the rest.",
        4: "Bot traffic is filtered on purpose, malformed hits are rejected. Those are different outcomes and need different handling.",
        5: "A rejected visit record must be returned exactly as it arrived, so the ward can correct the source.",
        6: "Transforms may edit dictionaries in place. The caller's parcel list still has to be unchanged afterwards.",
        7: "A typo in the step list should fail before any attempt is processed, not halfway through the batch.",
        8: "For payments, a row must be either loaded or rejected with a reason, never half-transformed in the output.",
        9: "A failing reading stops at its first bad step; later steps must not run on it.",
        10: "Surviving matches keep their original order even when rows between them are dropped.",
    },
}


def _learn_cleaning(d, f):
    i, g, v = d["id"], d["grp"], d["val"]
    return [
        f"Plan a loop over the rows that builds a new dict for each, never editing the input. Trim every string first, so ' {f['a']} ' and '{f['a']}' in {i} are recognised as the same record.",
        f"Order matters: strip, then skip a blank {i}, then skip one already in a `seen` set (compare str({i})), then lower-case {g}. Only rows that survive are appended, so the first occurrence wins.",
        f"Write a helper that turns one {v} into float or None. None, blank and the words n/a, na, null, none, '-' (any case) give None; so does anything float() rejects. For this data '{f['raw']}' should give {f['num']}.",
        f"Remove ',', '$', '₹' and '€' before float(), inside try/except ValueError. Core loop: r = {{k: x.strip() if isinstance(x, str) else x for k, x in row.items()}}; then r['{v}'] = to_number(r.get('{v}')).",
    ]


def _build_joins(d, f):
    i, o = d["id"], f["owner"]
    return [
        f"Index the right-hand ({o}) table by {i}: a dict from id to a LIST of rows, so two entries for {f['a']} produce two output rows in their original order. Leave None ids out of the index.",
        f"While indexing, also collect every right-hand column except {i}. With how='left', an order of events is: no match for {f['b']} -> emit the left row once with {o}=None.",
        f"Walk the LEFT rows in order. matches = index.get(row.get('{i}'), []); if empty and how is 'left', use [None]. Raise ValueError for any how other than 'inner' or 'left', before doing any work.",
        f"For each match: out_row = dict(left_row); for each right column c: name = 'right_' + c if c in left_row else c; out_row[name] = None if match is None else match.get(c). Here a matched {f['a']} gains {o}='{f['who']}'.",
    ]


def _operate_groupby(d, f):
    g, v = d["grp"], d["val"]
    g1 = d["groups"][0]
    return [
        f"Bucket first, aggregate second: a dict {g} -> list of {v} values. Create the bucket for every row (setdefault), but append the value only when it is not None.",
        f"Test with `is not None`, not truthiness: {f['zero']}. A row whose {g} is None or absent goes under '(missing)'.",
        f"For each bucket report count, sum, mean, min, max. An empty bucket (a {g} such as '{g1}' with only None) must give count 0, sum 0 and None for the rest, without dividing by zero. Round sum and mean to 2 places.",
        f"Return the groups in sorted(buckets, key=str) order: out[k] = {{'count': len(vals), 'sum': round(sum(vals), 2) if vals else 0, 'mean': round(sum(vals)/len(vals), 2) if vals else None, 'min': ..., 'max': ...}} from {v}.",
    ]


def _backup_quality(d, f):
    i, v = d["id"], d["val"]
    return [
        f"quality_report looks at each row once: for every required field add 1 to missing[field] when row.get(field) is None, or a string that strips to ''. Start all counters at 0 so a clean {v} column shows 0; {f['zero']}.",
        f"Track {i} values in a `seen` set and put repeats in a second set, so {f['a']} appearing three times is listed once. Return the duplicates sorted with key=str; 'passed' is True only with no missing values and no duplicates.",
        f"fingerprint must ignore row order and key order but notice an extra copy of {f['b']}: turn each row into json.dumps(row, sort_keys=True), SORT that list (do not use a set), then hash it.",
        f"canon = sorted(json.dumps(r, sort_keys=True, default=str) for r in rows); return hashlib.sha256(json.dumps(canon).encode()).hexdigest(). For the report: 'rows': len(rows), 'missing' keyed by each required field such as '{v}'.",
    ]


def _observability_exports(d, f):
    i, g, v = d["id"], d["grp"], d["val"]
    return [
        f"Never ','.join a row: a value like '{f['note']}' needs quoting. csv.writer on an io.StringIO with lineterminator='\\n' does it; write the header from `fields`, then '' for a None or absent {v}.",
        f"to_jsonl is one json.dumps(row, sort_keys=True) per {i}, each followed by '\\n' (so no rows gives ''). The Prometheus text starts with '# HELP <name> ...' and '# TYPE <name> gauge'.",
        f"Label values such as {g}=\"{d['groups'][1]}\" are escaped in this order: backslash, then double quote, then newline. HELP text escapes only backslash and newline. Labels are sorted by key; no labels means no braces.",
        f"Validate the name (say {v}_avg) with re.fullmatch(r'[a-zA-Z_:][a-zA-Z0-9_:]*', name) else raise ValueError. A sample line is '%s{{%s}} %s' % (name, ','.join('%s=\"%s\"' % (k, esc(labels[k])) for k in sorted(labels)), value), giving for instance {v}_avg{{{g}=\"{d['groups'][0]}\"}} 5, and the text ends with a newline.",
    ]


def _integration_pipelines(d, f):
    i, v = d["id"], d["val"]
    return [
        f"Check every step's kind is 'filter', 'map' or 'validate' BEFORE looping over rows. Then for each row work on copy.deepcopy(original), so a map that edits '{v}' in place cannot change the caller's data.",
        f"Run the steps in order. A falsy filter drops the row quietly; map replaces the row; a validate message (for example 'missing {i}') becomes a reject. Stop at the first step that drops or rejects it.",
        f"Wrap each step call in try/except Exception. The reject is {{'step': name, 'reason': '%s: %s' % (type(exc).__name__, exc), 'row': original}}, so a {v} of 'abc' for {f['a']} reports a ValueError from the parsing step.",
        f"For validate: err = fn(row); if err: raise ValueError(err) inside the same try block, so a check for {i} yields 'ValueError: missing {i}'. Keep a `keep` flag, append the row to the output only if it is still True, and return (out, rejects).",
    ]


_BODY = {
    "learn-cleaning": _learn_cleaning, "build-joins": _build_joins, "operate-groupby": _operate_groupby,
    "backup-quality": _backup_quality, "observability-exports": _observability_exports,
    "integration-pipelines": _integration_pipelines,
}

# dataset 1 (retail orders) of the topics whose other datasets have their own task
_FIRST = {
    "troubleshoot-datetime": [
        "An order stamped 23:30-05:00 on 10 March happened on the 11th in UTC. Every per-day count must be taken from one common clock, whatever style the timestamp arrived in.",
        "Handle the styles one by one: number (epoch seconds), text containing '/' (day-first), otherwise ISO-8601. Whatever cannot be parsed, including 30 February, returns None.",
        "datetime.fromtimestamp(x, tz=timezone.utc), datetime.strptime(s, '%d/%m/%Y %H:%M') and datetime.fromisoformat cover the three; give naive results .replace(tzinfo=timezone.utc).",
        "bool is a subclass of int, so reject it first. Turn a trailing 'Z' into '+00:00'. daily_counts should reuse to_utc_iso and take the first 10 characters as the day.",
        "Inside one try/except (ValueError, OverflowError, OSError): return dt.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'). Count iso[:10] in a dict and return it with sorted keys.",
    ],
    "production-visualization": [
        "A histogram of order revenue is just counts per equal-width interval. Decide on paper which interval 1..8 fall into with 4 bins, especially the largest value.",
        "Remove None, settle lo and hi (from the data unless given), drop values outside them, then compute width = (hi - lo) / bins.",
        "int((v - lo) / width) is the bin number; min(..., bins - 1) keeps the maximum in the last bin instead of one past it.",
        "Special cases: bins < 1 raises ValueError; no data gives []; lo == hi gives a single bin. Bars scale by the largest count.",
        "counts[min(int((v - lo) / width), bins - 1)] += 1; bar = '' if c <= 0 or top == 0 else '#' * max(1, round(c / top * width)).",
    ],
    "security-statistics": [
        "Describe the revenue first, then judge it. Missing values are excluded, and tiny or constant datasets must give an answer rather than a crash.",
        "describe works on the non-None values; outliers must report positions in the ORIGINAL list, so enumerate that and skip None there.",
        "statistics.fmean, median and stdev (the sample version, n-1) do most of it; p90 is interpolated at position (n-1)*0.9 of the sorted data.",
        "stdev needs at least 2 values; with zero stdev there are no outliers. Round each statistic to 4 decimals and return all None when n is 0.",
        "p90 = s[lo] + (s[hi] - s[lo]) * (pos - lo) with lo = int(pos); [i for i, v in enumerate(values) if v is not None and abs(v - mean) / sd > k].",
    ],
    "automation-notebooks": [
        "An .ipynb file is plain JSON: a dict with nbformat fields, metadata and a list of cells. Generating a report means building that dict.",
        "The first cell is the markdown title; then one new dict per (kind, text) step. Code and markdown cells do not have the same keys.",
        "text.splitlines(keepends=True) is the source format; copy.deepcopy gives strip_outputs its own copy to change.",
        "Code cells need metadata {}, execution_count None and outputs []; markdown cells only metadata. Any other kind raises ValueError.",
        "return {'nbformat': 4, 'nbformat_minor': 4, 'metadata': {'kernelspec': {...}, 'language_info': {'name': 'python'}}, 'cells': cells}; in strip_outputs reset only cells whose cell_type is 'code'.",
    ],
}


def academy_hints(topic: str, n: int, d: dict) -> list[str] | None:
    """Five hints for (topic, dataset), or None when the lab's own spec already carries them."""
    if topic in _BODY:
        return [_OPEN[topic][n]] + _BODY[topic](d, FACTS[n])
    if n == 1 and topic in _FIRST:
        return list(_FIRST[topic])
    return None
