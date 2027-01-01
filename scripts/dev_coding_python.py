"""Python and data-science topic labs."""
from dev_coding_common import add

# ------------------------------------------------------------------------------------------------ Python










# ------------------------------------------------------------------------------------------------ Data science (what pandas and matplotlib do, by hand)

_NOTE = "pandas and matplotlib are not installed; you write the operation itself, with the same meaning."

add("data-science", "ds-groupby-missing-values", "medium", "Average Latency per Host Ignoring Missing Samples",
    ticket="The latency report shows web-prod-02 as fastest because missing samples were counted as zero.",
    task="Write mean_by(rows, key, value): the mean of value per key, skipping rows whose value is None (pandas groupby().mean()). A group with no values gives None. Keys come out sorted.",
    starter="""
    def mean_by(rows, key, value):
        out = {}
        for r in rows:
            out.setdefault(r[key], []).append(r[value] or 0)
        return {k: sum(v) / len(v) for k, v in out.items()}
    """,
    solution="""
    def mean_by(rows, key, value):
        groups = {}
        for r in rows:
            groups.setdefault(r[key], [])
            if r[value] is not None:
                groups[r[key]].append(r[value])
        return {k: (sum(v) / len(v) if v else None) for k, v in sorted(groups.items())}
    """,
    visible=[("skips None", "assert mean_by([{'h': 'a', 'ms': 10}, {'h': 'a', 'ms': None}], 'h', 'ms') == {'a': 10}")],
    hidden=[("zero is a value", "assert mean_by([{'h': 'a', 'ms': 0}, {'h': 'a', 'ms': 10}], 'h', 'ms') == {'a': 5}"),
            ("empty group and order", "got = mean_by([{'h': 'b', 'ms': None}, {'h': 'a', 'ms': 2}], 'h', 'ms')\nassert list(got) == ['a', 'b'] and got['b'] is None")],
    hints=["`or 0` turns a missing sample into a real zero.", "Keep the group even when it has no values.", "Filter on `is not None`.", "Return None for an empty list, and sort the keys."],
    learn=["Missing values in aggregations"], limits=_NOTE)

add("data-science", "ds-left-join-one-to-many", "medium", "The Revenue Total Doubled After a Join",
    ticket="Joining orders to the customer table doubled the revenue of some customers.",
    task="Write left_join(orders, customers, key) like pandas merge(how='left', validate='many_to_one'): every order appears once, with the customer's columns added (or none when unmatched). Raise ValueError if the customer table repeats a key.",
    starter="""
    def left_join(orders, customers, key):
        return [{**o, **c} for o in orders for c in customers if o[key] == c[key]]
    """,
    solution="""
    def left_join(orders, customers, key):
        table = {}
        for c in customers:
            if c[key] in table:
                raise ValueError(f"duplicate key {c[key]!r}")
            table[c[key]] = c
        return [{**o, **table.get(o[key], {})} for o in orders]
    """,
    prelude="orders = [{'cid': 1, 'eur': 5}, {'cid': 2, 'eur': 7}, {'cid': 9, 'eur': 1}]",
    visible=[("keeps unmatched orders", "assert len(left_join(orders, [{'cid': 1, 'name': 'a'}], 'cid')) == 3")],
    hidden=[("adds columns", "assert left_join(orders, [{'cid': 2, 'name': 'b'}], 'cid')[1] == {'cid': 2, 'eur': 7, 'name': 'b'}"),
            ("refuses duplicate keys", """
    try:
        left_join(orders, [{'cid': 1}, {'cid': 1}], 'cid')
    except ValueError:
        pass
    else:
        raise AssertionError('a duplicate key would multiply rows')
    """)],
    hints=["An inner join drops orders, and repeated keys multiply them.", "Build a lookup from key to one customer.", "Detect a second row with the same key.", "Iterate orders, not pairs."],
    learn=["Join types and cardinality"], limits=_NOTE)

add("data-science", "ds-pivot-table-sum", "easy", "Build the Region by Month Table",
    ticket="Finance wants one row per region and one column per month, with zero where nothing was sold.",
    task="Write pivot(rows): from dicts with region, month and eur, return {region: {month: total}} where every region has every month seen anywhere (0 if none).",
    starter="""
    def pivot(rows):
        out = {}
        for r in rows:
            out.setdefault(r["region"], {})[r["month"]] = r["eur"]
        return out
    """,
    solution="""
    def pivot(rows):
        months = sorted({r["month"] for r in rows})
        out = {}
        for r in rows:
            row = out.setdefault(r["region"], dict.fromkeys(months, 0))
            row[r["month"]] += r["eur"]
        return out
    """,
    prelude="rows = [{'region': 'eu', 'month': '01', 'eur': 5}, {'region': 'eu', 'month': '01', 'eur': 4}, {'region': 'us', 'month': '02', 'eur': 3}]",
    visible=[("sums repeats", "assert pivot(rows)['eu']['01'] == 9")],
    hidden=[("fills gaps", "assert pivot(rows) == {'eu': {'01': 9, '02': 0}, 'us': {'01': 0, '02': 3}}"), ("empty", "assert pivot([]) == {}")],
    hints=["Assigning keeps only the last row.", "Find all months first.", "dict.fromkeys(months, 0) is a zeroed row.", "Add with +=."],
    learn=["Pivot tables and fill values"], limits=_NOTE)

add("data-science", "ds-resample-hourly-gaps", "medium", "Show the Hours With No Requests",
    ticket="The traffic chart hid a two hour outage by joining the points on either side.",
    task="Write hourly(events): events are ISO timestamps 'YYYY-MM-DDTHH:MM:SS'. Return [(hour 'YYYY-MM-DDTHH', count)] for every hour from the first to the last, including zeros (pandas resample('h').size()).",
    starter="""
    def hourly(events):
        out = {}
        for e in events:
            out[e[:13]] = out.get(e[:13], 0) + 1
        return sorted(out.items())
    """,
    solution="""
    from collections import Counter
    from datetime import datetime, timedelta

    def hourly(events):
        if not events:
            return []
        counts = Counter(e[:13] for e in events)
        at = datetime.strptime(min(counts), "%Y-%m-%dT%H")
        end = datetime.strptime(max(counts), "%Y-%m-%dT%H")
        out = []
        while at <= end:
            key = at.strftime("%Y-%m-%dT%H")
            out.append((key, counts[key]))
            at += timedelta(hours=1)
        return out
    """,
    visible=[("counts", "assert hourly(['2027-01-01T10:05:00', '2027-01-01T10:59:00']) == [('2027-01-01T10', 2)]")],
    hidden=[("gap is zero", "assert hourly(['2027-01-01T13:00:00', '2027-01-01T10:00:00']) == [('2027-01-01T10', 1), ('2027-01-01T11', 0), ('2027-01-01T12', 0), ('2027-01-01T13', 1)]"),
            ("across midnight", "assert [h for h, _ in hourly(['2027-01-01T23:10:00', '2027-01-02T01:00:00'])] == ['2027-01-01T23', '2027-01-02T00', '2027-01-02T01']"),
            ("empty", "assert hourly([]) == []")],
    hints=["Hours with no event never appear in the counts.", "Walk from the first hour to the last.", "datetime plus timedelta(hours=1).", "Look up each hour in a Counter."],
    learn=["Resampling a time series"], limits=_NOTE)

add("data-science", "ds-histogram-bins", "easy", "Fix the Histogram That Loses the Slowest Request",
    ticket="The response time histogram never shows the slowest request.",
    task="Write histogram(values, bins): equal width bins from min to max; return (edges, counts) with bins+1 edges. Each bin includes its left edge, and the last one also includes the maximum, as matplotlib hist does. All values equal: one bin holds them all in bin 0.",
    starter="""
    def histogram(values, bins):
        lo, hi = min(values), max(values)
        width = (hi - lo) / bins
        edges = [lo + i * width for i in range(bins + 1)]
        counts = [sum(edges[i] <= v < edges[i + 1] for v in values) for i in range(bins)]
        return edges, counts
    """,
    solution="""
    def histogram(values, bins):
        lo, hi = min(values), max(values)
        width = (hi - lo) / bins
        edges = [lo + i * width for i in range(bins + 1)]
        counts = [0] * bins
        for v in values:
            counts[min(int((v - lo) / width), bins - 1) if width else 0] += 1
        return edges, counts
    """,
    visible=[("the maximum is counted", "assert histogram([0, 1, 2, 10], 5)[1] == [2, 1, 0, 0, 1]")],
    hidden=[("edges", "assert histogram([0, 10], 2) == ([0, 5, 10], [1, 1])"), ("all equal", "assert histogram([3, 3, 3], 4)[1] == [3, 0, 0, 0]"),
            ("every value counted", "assert sum(histogram(list(range(101)), 7)[1]) == 101")],
    hints=["Which bin holds a value equal to max?", "The last bin is closed on the right.", "Compute each value's bin index and cap it.", "Handle width 0."],
    learn=["Histogram bin edges"], limits=_NOTE)

add("data-science", "ds-scaling-leakage", "hard", "The Model Looked Better Than It Was",
    ticket="A capacity model scored well offline and badly in production: the scaling used the test data.",
    task="Write scale_split(train, test): standardise both lists with the mean and population standard deviation of train only; return (scaled_train, scaled_test). A zero deviation gives zeros for values equal to the mean and uses 1 as the divisor.",
    starter="""
    from statistics import mean, pstdev

    def scale_split(train, test):
        both = train + test
        m, s = mean(both), pstdev(both)
        return [(x - m) / s for x in train], [(x - m) / s for x in test]
    """,
    solution="""
    from statistics import mean, pstdev

    def scale_split(train, test):
        m, s = mean(train), pstdev(train) or 1
        return [(x - m) / s for x in train], [(x - m) / s for x in test]
    """,
    visible=[("train is centred", "a, _ = scale_split([1, 3], [100])\nassert a == [-1.0, 1.0]")],
    hidden=[("test uses train statistics", "assert scale_split([1, 3], [5])[1] == [3.0]"), ("test does not move train", "assert scale_split([1, 3], [5])[0] == scale_split([1, 3], [5000])[0]"),
            ("constant feature", "assert scale_split([4, 4], [4, 6]) == ([0, 0], [0, 2])")],
    hints=["What do you know at prediction time?", "Fit on train, apply to both.", "Never mix test values into mean or deviation.", "pstdev(train) or 1."],
    learn=["Data leakage", "Fit and transform"], limits="scikit-learn is not needed: this is what StandardScaler fit and transform do.")
