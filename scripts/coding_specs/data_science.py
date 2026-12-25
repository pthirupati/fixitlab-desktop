"""Data science coding labs: one distinct bug-fix task per lab (see scripts/build_coding_labs.py)."""

LABS: list[dict] = []


def _lab(num, title, fn, task, starter, ref, cases):
    LABS.append({"slug": f"data-science-lab-{num}", "title": title, "fn": fn, "task": task.strip(),
                 "starter": starter.lstrip("\n"), "ref": ref.lstrip("\n"), "cases": [list(c) for c in cases]})


def _raises(exc, call):
    """Expression that is None only when `call` (function, arguments) raises `exc`."""
    return f"__import__('unittest').TestCase().assertRaises({exc}, {call})"


# --- moving windows ----------------------------------------------------------
_lab(27, "Fix the exponential moving average", "ema", """
Implement ema(values, alpha) correctly: the smoothed series drifts towards zero at the start and breaks on gaps.
The first result is the first known value. After that result = alpha * value + (1 - alpha) * previous result, rounded to
4 decimals only in the output (keep full precision internally). A None value repeats the previous result; leading None
values stay None. alpha must satisfy 0 < alpha <= 1, otherwise raise ValueError.
""", """
def ema(values, alpha):
    out, prev = [], 0
    for v in values:
        prev = alpha * v + (1 - alpha) * prev
        out.append(round(prev, 4))
    return out
""", """
def ema(values, alpha):
    if not 0 < alpha <= 1:
        raise ValueError('alpha must be in (0, 1]')
    out, prev = [], None
    for v in values:
        if v is not None:
            prev = v if prev is None else alpha * v + (1 - alpha) * prev
        out.append(None if prev is None else round(prev, 4))
    return out
""", [
    ("ema([10, 20, 30], 0.5)", "[10, 15.0, 22.5]"),
    ("ema([None, None, 4, None, 8], 0.5)", "[None, None, 4, 4, 6.0]"),
    ("ema([1, 2, 3], 1)", "[1, 2, 3]"),
    ("ema([0, 1, 1, 1], 0.33333)", "[0, 0.3333, 0.5556, 0.7037]"),
    ("ema([], 0.2)", "[]"),
    (_raises("ValueError", "ema, [1], 0"), "None"),
])

_lab(39, "Fix the centred rolling median", "rolling_median", """
Implement rolling_median(values, window) correctly: the sensor smoother is shifted and lets spikes through.
window is a positive odd integer. result[i] is the median of the values from i - window//2 to i + window//2 that exist
and are not None (the window shrinks at the edges). For an even count take the mean of the two middle values. A window
with no values gives None. An even or non-positive window raises ValueError.
""", """
def rolling_median(values, window):
    out = []
    for i in range(len(values)):
        chunk = values[max(0, i - window + 1):i + 1]
        out.append(sum(chunk) / len(chunk))
    return out
""", """
import statistics


def rolling_median(values, window):
    if window < 1 or window % 2 == 0:
        raise ValueError('window must be odd and positive')
    half = window // 2
    out = []
    for i in range(len(values)):
        chunk = [v for v in values[max(0, i - half):i + half + 1] if v is not None]
        out.append(statistics.median(chunk) if chunk else None)
    return out
""", [
    ("rolling_median([1, 100, 2, 3, 4], 3)", "[50.5, 2, 3, 3, 3.5]"),
    ("rolling_median([5, None, 7], 3)", "[5, 6.0, 7]"),
    ("rolling_median([None, None, None], 3)", "[None, None, None]"),
    ("rolling_median([3, 1, 2], 1)", "[3, 1, 2]"),
    ("rolling_median([9, 1, 8, 2, 7], 5)", "[8, 5.0, 7, 4.5, 7]"),
    (_raises("ValueError", "rolling_median, [1], 2"), "None"),
])

# --- scaling ------------------------------------------------------------------
_lab(28, "Fix the z-score standardisation", "standardize", """
Implement standardize(values) correctly: the z-scores do not match the statistics report.
Return (x - mean) / sd for each value, using the SAMPLE standard deviation (n - 1), rounded to 4 decimals. None values
stay None and are left out of the mean and deviation. When there are fewer than two known values, or they are all equal,
every known value becomes 0.0. Do not modify the input.
""", """
def standardize(values):
    mean = sum(values) / len(values)
    sd = (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5
    return [round((v - mean) / sd, 4) for v in values]
""", """
import statistics


def standardize(values):
    known = [v for v in values if v is not None]
    sd = statistics.stdev(known) if len(known) > 1 else 0
    mean = sum(known) / len(known) if known else 0
    return [None if v is None else 0.0 if sd == 0 else round((v - mean) / sd, 4) for v in values]
""", [
    ("standardize([2, 4, 6])", "[-1.0, 0.0, 1.0]"),
    ("standardize([1, None, 3])", "[-0.7071, None, 0.7071]"),
    ("standardize([5, 5, 5])", "[0.0, 0.0, 0.0]"),
    ("standardize([7])", "[0.0]"),
    ("standardize([None, None])", "[None, None]"),
    ("standardize([])", "[]"),
])

_lab(40, "Fix test-set leakage in feature scaling", "scale_train_test", """
Implement scale_train_test(train, test) correctly: the model looks too good because the test set is scaled with its own range.
Return (train_scaled, test_scaled) where every value becomes (x - lo) / (hi - lo) with lo and hi taken from the TRAIN
list only, rounded to 4 decimals. Test values outside the training range stay outside 0..1 (do not clip). If all train
values are equal, every value in both lists becomes 0.0. An empty train list raises ValueError.
""", """
def scale_train_test(train, test):
    def scale(xs):
        lo, hi = min(xs), max(xs)
        return [(x - lo) / (hi - lo) for x in xs]

    return scale(train), scale(test)
""", """
def scale_train_test(train, test):
    if not train:
        raise ValueError('empty training set')
    lo, hi = min(train), max(train)

    def scale(xs):
        return [0.0 if hi == lo else round((x - lo) / (hi - lo), 4) for x in xs]

    return scale(train), scale(test)
""", [
    ("scale_train_test([0, 5, 10], [20, 5])", "([0.0, 0.5, 1.0], [2.0, 0.5])"),
    ("scale_train_test([10, 13], [7, 11])", "([0.0, 1.0], [-1.0, 0.3333])"),
    ("scale_train_test([4, 4], [9, 4])", "([0.0, 0.0], [0.0, 0.0])"),
    ("scale_train_test([1, 2], [])", "([0.0, 1.0], [])"),
    (_raises("ValueError", "scale_train_test, [], [1]"), "None"),
])

# --- ranking -------------------------------------------------------------------
_lab(29, "Fix the top sellers per region", "top_per_group", """
Implement top_per_group(rows, group_key, value_key, n) correctly: the report returns the top rows overall, not per group.
Return {group: [rows]} with the n rows of highest value_key for every group, highest first; equal values keep their
input order. Rows whose value is None are skipped, but their group still appears (possibly with an empty list).
n <= 0 gives empty lists. Do not modify the input.
""", """
def top_per_group(rows, group_key, value_key, n):
    rows.sort(key=lambda r: r[value_key])
    out = {}
    for r in rows[:n]:
        out.setdefault(r[group_key], []).append(r)
    return out
""", """
def top_per_group(rows, group_key, value_key, n):
    groups = {}
    for r in rows:
        bucket = groups.setdefault(r[group_key], [])
        if r[value_key] is not None:
            bucket.append(r)
    return {g: sorted(b, key=lambda r: r[value_key], reverse=True)[:max(n, 0)] for g, b in groups.items()}
""", [
    ("top_per_group([{'g': 'n', 'v': 1}, {'g': 's', 'v': 9}, {'g': 'n', 'v': 5}], 'g', 'v', 1)",
     "{'n': [{'g': 'n', 'v': 5}], 's': [{'g': 's', 'v': 9}]}"),
    ("[r['id'] for r in top_per_group([{'g': 1, 'v': 3, 'id': 'a'}, {'g': 1, 'v': 3, 'id': 'b'}, {'g': 1, 'v': 4, 'id': 'c'}], 'g', 'v', 2)[1]]",
     "['c', 'a']"),
    ("top_per_group([{'g': 'x', 'v': None}], 'g', 'v', 3)", "{'x': []}"),
    ("top_per_group([{'g': 'x', 'v': 1}], 'g', 'v', -1)", "{'x': []}"),
    ("(lambda d: (top_per_group(d, 'g', 'v', 1), [r['v'] for r in d])[1])([{'g': 1, 'v': 2}, {'g': 1, 'v': 8}])", "[2, 8]"),
])

_lab(41, "Fix the leaderboard ranks for ties", "rank_scores", """
Implement rank_scores(scores, method) correctly: tied players currently get different ranks.
scores is a list of numbers; higher is better. Return the rank of each score in input order. With method 'competition'
tied scores share the best position and the next rank skips (1, 2, 2, 4). With 'dense' no rank is skipped (1, 2, 2, 3).
With 'average' tied scores get the mean of the positions they occupy, as a float (1.0, 2.5, 2.5, 4.0). Any other
method raises ValueError.
""", """
def rank_scores(scores, method='competition'):
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    ranks = [0] * len(scores)
    for position, i in enumerate(order, 1):
        ranks[i] = position
    return ranks
""", """
def rank_scores(scores, method='competition'):
    if method not in ('competition', 'dense', 'average'):
        raise ValueError(method)
    ordered = sorted(scores, reverse=True)
    distinct = sorted(set(scores), reverse=True)
    if method == 'dense':
        return [distinct.index(s) + 1 for s in scores]
    if method == 'competition':
        return [ordered.index(s) + 1 for s in scores]
    return [ordered.index(s) + (ordered.count(s) + 1) / 2 for s in scores]
""", [
    ("rank_scores([50, 90, 70, 70], 'competition')", "[4, 1, 2, 2]"),
    ("rank_scores([50, 90, 70, 70], 'dense')", "[3, 1, 2, 2]"),
    ("rank_scores([50, 90, 70, 70], 'average')", "[4.0, 1.0, 2.5, 2.5]"),
    ("rank_scores([1, 1, 1], 'average')", "[2.0, 2.0, 2.0]"),
    ("rank_scores([], 'dense')", "[]"),
    (_raises("ValueError", "rank_scores, [1], 'first'"), "None"),
])

# --- cumulative ----------------------------------------------------------------
_lab(30, "Fix the running balance per account", "account_balances", """
Implement account_balances(transactions) correctly: balances mix accounts and follow the file order instead of the dates.
transactions is a list of (account, date, amount) with ISO date strings. Return (account, date, amount, balance) tuples
sorted by account and then date, keeping input order for equal account and date. balance is the running total of that
account only, rounded to 2 decimals. Do not modify the input.
""", """
def account_balances(transactions):
    total, out = 0, []
    for account, date, amount in transactions:
        total += amount
        out.append((account, date, amount, total))
    return out
""", """
def account_balances(transactions):
    totals, out = {}, []
    for account, date, amount in sorted(transactions, key=lambda t: (t[0], t[1])):
        totals[account] = totals.get(account, 0) + amount
        out.append((account, date, amount, round(totals[account], 2)))
    return out
""", [
    ("account_balances([('a', '2026-01-02', -5), ('b', '2026-01-01', 7), ('a', '2026-01-01', 20)])",
     "[('a', '2026-01-01', 20, 20), ('a', '2026-01-02', -5, 15), ('b', '2026-01-01', 7, 7)]"),
    ("account_balances([])", "[]"),
    ("[r[3] for r in account_balances([('a', 'd', 0.1), ('a', 'd', 0.2)])]", "[0.1, 0.3]"),
    ("[r[2] for r in account_balances([('a', 'd', 5), ('a', 'd', -9)])]", "[5, -9]"),
    ("(lambda t: (account_balances(t), t[0][0])[1])([('b', '2', 1), ('a', '1', 1)])", "'b'"),
])

_lab(42, "Fix the maximum drawdown metric", "max_drawdown", """
Implement max_drawdown(prices) correctly: it reports the gap between the highest and lowest price even when the low came first.
The drawdown at a point is (peak so far - price) / peak so far. Return (drawdown, peak_index, trough_index) for the
largest one, with drawdown rounded to 4 decimals and peak_index the first occurrence of that peak. Ties keep the
earliest trough. If prices never fall, or the list is empty, return (0.0, None, None). Prices are positive.
""", """
def max_drawdown(prices):
    if not prices:
        return 0.0, None, None
    high, low = max(prices), min(prices)
    return round((high - low) / high, 4), prices.index(high), prices.index(low)
""", """
def max_drawdown(prices):
    best, result = 0, (0.0, None, None)
    peak = None
    for i, price in enumerate(prices):
        if peak is None or price > prices[peak]:
            peak = i
        drop = (prices[peak] - price) / prices[peak]
        if drop > best:
            best, result = drop, (round(drop, 4), peak, i)
    return result
""", [
    ("max_drawdown([100, 80, 120, 90, 110])", "(0.25, 2, 3)"),
    ("max_drawdown([50, 60, 200])", "(0.0, None, None)"),
    ("max_drawdown([])", "(0.0, None, None)"),
    ("max_drawdown([10, 5, 10, 5])", "(0.5, 0, 1)"),
    ("max_drawdown([100, 40, 300, 240])", "(0.6, 0, 1)"),
    ("max_drawdown([3, 3, 2])", "(0.3333, 0, 2)"),
])

# --- cross tabulation ------------------------------------------------------------
_lab(31, "Fix the sales pivot totals", "pivot_totals", """
Implement pivot_totals(rows) correctly: later sales overwrite earlier ones and the margins are missing.
rows is a list of (region, product, amount). Return {region: {product: total}} with every region having every product
(0 where there were no sales), plus a 'TOTAL' product in each region and a 'TOTAL' region holding the column sums and
grand total. Amounts are integers; an amount of None counts as 0. No rows returns {'TOTAL': {'TOTAL': 0}}.
""", """
def pivot_totals(rows):
    table = {}
    for region, product, amount in rows:
        table.setdefault(region, {})[product] = amount
    return table
""", """
def pivot_totals(rows):
    products = {p for _, p, _ in rows}
    table = {r: dict.fromkeys(products, 0) for r, _, _ in rows}
    for region, product, amount in rows:
        table[region][product] += amount or 0
    for row in table.values():
        row['TOTAL'] = sum(row.values())
    table['TOTAL'] = {p: sum(row[p] for row in table.values()) for p in [*products, 'TOTAL']}
    return table
""", [
    ("pivot_totals([('n', 'a', 2), ('n', 'a', 3), ('s', 'b', 4)])",
     "{'n': {'a': 5, 'b': 0, 'TOTAL': 5}, 's': {'a': 0, 'b': 4, 'TOTAL': 4}, 'TOTAL': {'a': 5, 'b': 4, 'TOTAL': 9}}"),
    ("pivot_totals([])", "{'TOTAL': {'TOTAL': 0}}"),
    ("pivot_totals([('e', 'x', None)])", "{'e': {'x': 0, 'TOTAL': 0}, 'TOTAL': {'x': 0, 'TOTAL': 0}}"),
    ("pivot_totals([('n', 'a', -2), ('s', 'a', 7)])['TOTAL']", "{'a': 5, 'TOTAL': 5}"),
    ("pivot_totals([('n', 'a', 1), ('s', 'b', 1), ('w', 'c', 1)])['w']", "{'a': 0, 'b': 0, 'c': 1, 'TOTAL': 1}"),
])

_lab(43, "Fix precision and recall", "precision_recall", """
Implement precision_recall(actual, predicted, positive) correctly: the two metrics are swapped and crash on empty classes.
actual and predicted are equal-length label lists. precision = TP / (TP + FP) and recall = TP / (TP + FN) for the label
positive. Return {'tp', 'fp', 'fn', 'tn', 'precision', 'recall', 'f1'} with the last three rounded to 4 decimals, using
0.0 when a denominator is 0. Lists of different lengths raise ValueError.
""", """
def precision_recall(actual, predicted, positive):
    pairs = list(zip(actual, predicted))
    tp = sum(a == positive and p == positive for a, p in pairs)
    fp = sum(a == positive and p != positive for a, p in pairs)
    fn = sum(a != positive and p == positive for a, p in pairs)
    precision, recall = tp / (tp + fp), tp / (tp + fn)
    return {'tp': tp, 'fp': fp, 'fn': fn, 'tn': len(pairs) - tp, 'precision': precision, 'recall': recall,
            'f1': 2 * precision * recall / (precision + recall)}
""", """
def precision_recall(actual, predicted, positive):
    if len(actual) != len(predicted):
        raise ValueError('length mismatch')
    pairs = list(zip(actual, predicted))
    tp = sum(a == positive and p == positive for a, p in pairs)
    fp = sum(a != positive and p == positive for a, p in pairs)
    fn = sum(a == positive and p != positive for a, p in pairs)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    return {'tp': tp, 'fp': fp, 'fn': fn, 'tn': len(pairs) - tp - fp - fn, 'precision': round(precision, 4),
            'recall': round(recall, 4), 'f1': round(f1, 4)}
""", [
    ("precision_recall([1, 1, 1, 0, 0], [1, 0, 0, 1, 0], 1)",
     "{'tp': 1, 'fp': 1, 'fn': 2, 'tn': 1, 'precision': 0.5, 'recall': 0.3333, 'f1': 0.4}"),
    ("precision_recall(['ham'], ['ham'], 'spam')",
     "{'tp': 0, 'fp': 0, 'fn': 0, 'tn': 1, 'precision': 0.0, 'recall': 0.0, 'f1': 0.0}"),
    ("precision_recall(['s', 's'], ['h', 'h'], 's')['recall']", "0.0"),
    ("precision_recall([], [], 1)['tn']", "0"),
    ("precision_recall([1, 1], [1, 1], 1)['f1']", "1.0"),
    (_raises("ValueError", "precision_recall, [1], [], 1"), "None"),
])

# --- rates and percentages --------------------------------------------------------
_lab(32, "Fix the overall conversion rate", "conversion_rates", """
Implement conversion_rates(campaigns) correctly: the overall rate averages the campaign percentages, so small campaigns dominate.
campaigns maps a name to (visits, orders). Return (per_campaign, overall): per_campaign maps each name to
100 * orders / visits rounded to 2 decimals, or None when visits is 0; overall is 100 * total orders / total visits
rounded to 2 decimals, or None when there are no visits at all.
""", """
def conversion_rates(campaigns):
    rates = {name: round(100 * o / v, 2) for name, (v, o) in campaigns.items()}
    return rates, round(sum(rates.values()) / len(rates), 2)
""", """
def conversion_rates(campaigns):
    rates = {name: round(100 * o / v, 2) if v else None for name, (v, o) in campaigns.items()}
    visits = sum(v for v, _ in campaigns.values())
    orders = sum(o for _, o in campaigns.values())
    return rates, round(100 * orders / visits, 2) if visits else None
""", [
    ("conversion_rates({'a': (10, 5), 'b': (990, 5)})", "({'a': 50.0, 'b': 0.51}, 1.0)"),
    ("conversion_rates({})", "({}, None)"),
    ("conversion_rates({'a': (0, 0)})", "({'a': None}, None)"),
    ("conversion_rates({'a': (0, 0), 'b': (4, 1)})", "({'a': None, 'b': 25.0}, 25.0)"),
    ("conversion_rates({'a': (3, 1), 'b': (3, 2)})[1]", "50.0"),
])

_lab(44, "Fix the period-over-period percent change", "pct_change", """
Implement pct_change(values) correctly: it divides by the new value and crashes on zero.
result[i] = 100 * (values[i] - previous) / abs(previous), rounded to 2 decimals, where previous is the most recent
earlier value that is not None. The result is None when values[i] is None, when there is no earlier known value, or
when previous is 0. So a move from -10 to -5 is +50.0.
""", """
def pct_change(values):
    out = [None]
    for i in range(1, len(values)):
        out.append(round(100 * (values[i] - values[i - 1]) / values[i], 2))
    return out
""", """
def pct_change(values):
    out, previous = [], None
    for v in values:
        if v is None or not previous:
            out.append(None)
        else:
            out.append(round(100 * (v - previous) / abs(previous), 2))
        if v is not None:
            previous = v
    return out
""", [
    ("pct_change([100, 150, 120])", "[None, 50.0, -20.0]"),
    ("pct_change([-10, -5])", "[None, 50.0]"),
    ("pct_change([0, 5, 10])", "[None, None, 100.0]"),
    ("pct_change([10, None, 15])", "[None, None, 50.0]"),
    ("pct_change([])", "[]"),
    ("pct_change([3, 0, 4])", "[None, -100.0, None]"),
])

# --- parsing ---------------------------------------------------------------------
_lab(33, "Fix the duration parser", "parse_duration", """
Implement parse_duration(text) correctly: job runtimes such as '1h 30m' are read as 1.
Accept one or more number+unit parts with units d, h, m, s (any case), optionally separated by spaces, each unit at most
once and in that order, for example '2d 3h', '90m', '1.5h'. Also accept 'HH:MM:SS' or 'MM:SS'. Return the total number
of seconds as a float. Return None for anything else, including an empty string, a number without a unit, or None.
""", """
def parse_duration(text):
    return float(text.split()[0].rstrip('dhms'))
""", """
import re

PARTS = re.compile(''.join(rf'(?:(\\d+(?:\\.\\d+)?)\\s*{u}\\s*)?' for u in 'dhms'))


def parse_duration(text):
    if text is None:
        return None
    text = text.strip().lower()
    if re.fullmatch(r'(\\d+:)?\\d+:\\d{2}', text):
        total = 0
        for piece in text.split(':'):
            total = total * 60 + int(piece)
        return float(total)
    m = PARTS.fullmatch(text)
    if not m or not any(m.groups()):
        return None
    return float(sum(float(v or 0) * s for v, s in zip(m.groups(), (86400, 3600, 60, 1))))
""", [
    ("parse_duration('1h 30m')", "5400.0"),
    ("parse_duration('2D3H')", "183600.0"),
    ("parse_duration('1.5h')", "5400.0"),
    ("(parse_duration('01:02:03'), parse_duration('02:05'))", "(3723.0, 125.0)"),
    ("(parse_duration(''), parse_duration(None), parse_duration('90'))", "(None, None, None)"),
    ("(parse_duration('5m 1h'), parse_duration('1h 1h'), parse_duration('soon'))", "(None, None, None)"),
])

_lab(45, "Fix the yes/no column cleaner", "to_bool_column", """
Implement to_bool_column(values) correctly: the string 'False' is currently counted as True.
Return (cleaned, bad). cleaned has one entry per value: True for 'true', 'yes', 'y', '1' (any case, surrounding spaces
ignored), the boolean True or the number 1; False for 'false', 'no', 'n', '0', False or 0. None and blank strings
become None and are not errors. Anything else becomes None and its index is added to bad.
""", """
def to_bool_column(values):
    return [bool(v) for v in values], []
""", """
def to_bool_column(values):
    words = {'true': True, 'yes': True, 'y': True, '1': True, 'false': False, 'no': False, 'n': False, '0': False}
    cleaned, bad = [], []
    for i, value in enumerate(values):
        result = None
        if isinstance(value, str):
            key = value.strip().lower()
            if key:
                result = words.get(key)
                if result is None:
                    bad.append(i)
        elif isinstance(value, (bool, int, float)) and value in (0, 1):
            result = bool(value)
        elif value is not None:
            bad.append(i)
        cleaned.append(result)
    return cleaned, bad
""", [
    ("to_bool_column(['True', 'False', ' YES ', 'n'])", "([True, False, True, False], [])"),
    ("to_bool_column([1, 0, True, False])", "([True, False, True, False], [])"),
    ("to_bool_column([None, '', '  '])", "([None, None, None], [])"),
    ("to_bool_column(['maybe', 2, 'y', []])", "([None, None, True, None], [0, 1, 3])"),
    ("to_bool_column([])", "([], [])"),
])

# --- binning and quantiles -------------------------------------------------------
_lab(34, "Fix the equal-width histogram", "equal_width_bins", """
Implement equal_width_bins(values, bins) correctly: the largest value falls off the end of the histogram.
Split the range min..max of the non-None values into bins equal intervals. Return (edges, counts): bins + 1 edges
rounded to 4 decimals and the count per interval. Each interval includes its left edge; the last one also includes the
maximum. If all values are equal, use the range value - 0.5 to value + 0.5. No values gives ([], []). bins below 1
raises ValueError.
""", """
def equal_width_bins(values, bins):
    lo, hi = min(values), max(values)
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in values:
        i = int((v - lo) / width)
        if i < bins:
            counts[i] += 1
    return [lo + i * width for i in range(bins)], counts
""", """
def equal_width_bins(values, bins):
    if bins < 1:
        raise ValueError('bins must be positive')
    known = [v for v in values if v is not None]
    if not known:
        return [], []
    lo, hi = min(known), max(known)
    if lo == hi:
        lo, hi = lo - 0.5, hi + 0.5
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in known:
        counts[min(int((v - lo) / width), bins - 1)] += 1
    return [round(lo + i * width, 4) for i in range(bins + 1)], counts
""", [
    ("equal_width_bins([0, 1, 5, 9, 10], 2)", "([0.0, 5.0, 10.0], [2, 3])"),
    ("equal_width_bins([3, 3, None], 2)", "([2.5, 3.0, 3.5], [0, 2])"),
    ("equal_width_bins([], 4)", "([], [])"),
    ("equal_width_bins([1, 2, 4], 3)", "([1.0, 2.0, 3.0, 4.0], [1, 1, 1])"),
    ("equal_width_bins([None, -2, 2], 1)", "([-2, 2], [2])"),
    (_raises("ValueError", "equal_width_bins, [1], 0"), "None"),
])

_lab(46, "Fix the percentile with interpolation", "quantile", """
Implement quantile(values, q) correctly: the p95 latency in the dashboard disagrees with the spreadsheet.
Sort the non-None values and take position h = (n - 1) * q. Return the value at h, interpolating linearly between the
two neighbouring values when h is not a whole number, rounded to 4 decimals. q may be a single number or a list, in
which case return a list. No values gives None (or a list of None). q outside 0..1 raises ValueError.
""", """
def quantile(values, q):
    return values[int(len(values) * q) - 1]
""", """
def quantile(values, q):
    data = sorted(v for v in values if v is not None)

    def one(p):
        if not 0 <= p <= 1:
            raise ValueError('q out of range')
        if not data:
            return None
        h = (len(data) - 1) * p
        lo = int(h)
        hi = min(lo + 1, len(data) - 1)
        return round(data[lo] + (h - lo) * (data[hi] - data[lo]), 4)

    return [one(p) for p in q] if isinstance(q, list) else one(q)
""", [
    ("quantile([4, 1, 3, 2], 0.5)", "2.5"),
    ("quantile([10, 20, 30, 40, 50], 0.95)", "48.0"),
    ("quantile([5, None, 1], [0, 0.25, 1])", "[1, 2.0, 5]"),
    ("quantile([7], 0.9)", "7"),
    ("(quantile([], 0.5), quantile([None], [0, 1]))", "(None, [None, None])"),
    (_raises("ValueError", "quantile, [1], 1.5"), "None"),
])

# --- time shifts and gaps ----------------------------------------------------------
_lab(35, "Fix the forward fill of sensor gaps", "forward_fill", """
Implement forward_fill(values, limit=None) correctly: real zeros are being overwritten and long outages are invented.
Replace each None with the most recent earlier value. With limit set, fill at most that many consecutive None values
after a known value and leave the rest of the gap None. Zeros, empty strings and False are real values. Leading None
values stay None. limit 0 fills nothing. Return a new list without modifying the input.
""", """
def forward_fill(values, limit=None):
    last = None
    for i, v in enumerate(values):
        if not v:
            values[i] = last
        else:
            last = v
    return values
""", """
def forward_fill(values, limit=None):
    out, last, used = [], None, 0
    for v in values:
        if v is not None:
            last, used = v, 0
            out.append(v)
        else:
            used += 1
            out.append(last if limit is None or used <= limit else None)
    return out
""", [
    ("forward_fill([1, None, None, 4])", "[1, 1, 1, 4]"),
    ("forward_fill([5, 0, None])", "[5, 0, 0]"),
    ("forward_fill([2, None, None, None, 3, None], limit=2)", "[2, 2, 2, None, 3, 3]"),
    ("forward_fill([None, None, 1])", "[None, None, 1]"),
    ("forward_fill([1, None], 0)", "[1, None]"),
    ("(lambda v: (forward_fill(v), v)[1])([1, None])", "[1, None]"),
])

_lab(47, "Fix the year-over-year comparison", "year_over_year", """
Implement year_over_year(monthly) correctly: it compares with the row twelve places back, which is wrong when months are missing.
monthly maps 'YYYY-MM' to a number. Return a list of (month, value, change) sorted by month, where change is
value minus the value of the same month one year earlier, or None when that month is not in the data.
""", """
def year_over_year(monthly):
    months = sorted(monthly)
    return [(m, monthly[m], monthly[m] - monthly[months[i - 12]]) for i, m in enumerate(months)]
""", """
def year_over_year(monthly):
    out = []
    for month in sorted(monthly):
        before = f'{int(month[:4]) - 1:04d}{month[4:]}'
        out.append((month, monthly[month], monthly[month] - monthly[before] if before in monthly else None))
    return out
""", [
    ("year_over_year({'2026-01': 15, '2025-01': 10})", "[('2025-01', 10, None), ('2026-01', 15, 5)]"),
    ("year_over_year({})", "[]"),
    ("year_over_year({'2025-02': 8, '2026-01': 9})", "[('2025-02', 8, None), ('2026-01', 9, None)]"),
    ("year_over_year({'2024-03': 5, '2026-03': 1})[1]", "('2026-03', 1, None)"),
    ("[r[2] for r in year_over_year({f'{y}-{m:02d}': y * 100 + m for y in (2025, 2026) for m in (1, 3, 12)})]",
     "[None, None, None, 100, 100, 100]"),
])

# --- association --------------------------------------------------------------------
_lab(36, "Fix the Spearman rank correlation", "spearman", """
Implement spearman(xs, ys) correctly: tied values get arbitrary ranks and the shortcut formula then gives wrong results.
Drop pairs where either value is None. Rank each variable from 1 (smallest), giving tied values the average of their
positions, then return the Pearson correlation of the two rank lists rounded to 4 decimals. Return None when fewer than
two pairs remain or either variable is constant.
""", """
def spearman(xs, ys):
    n = len(xs)
    rx = [sorted(xs).index(x) + 1 for x in xs]
    ry = [sorted(ys).index(y) + 1 for y in ys]
    d = sum((a - b) ** 2 for a, b in zip(rx, ry))
    return round(1 - 6 * d / (n * (n * n - 1)), 4)
""", """
def spearman(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 2:
        return None

    def ranks(values):
        ordered = sorted(values)
        return [ordered.index(v) + (ordered.count(v) + 1) / 2 for v in values]

    a, b = ranks([p[0] for p in pairs]), ranks([p[1] for p in pairs])
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    sa = sum((v - ma) ** 2 for v in a)
    sb = sum((v - mb) ** 2 for v in b)
    if not sa or not sb:
        return None
    return round(sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) ** 0.5, 4)
""", [
    ("spearman([1, 2, 3, 4], [1, 4, 9, 100])", "1.0"),
    ("spearman([1, 2, 2, 3], [1, 2, 3, 4])", "0.9487"),
    ("spearman([1, 2, 3], [3, 2, 1])", "-1.0"),
    ("spearman([1, None, 3, 2], [2, 9, 6, None])", "1.0"),
    ("spearman([5, 5, 5], [1, 2, 3])", "None"),
    ("spearman([1], [1])", "None"),
])

_lab(48, "Fix the least-squares trend line", "linear_fit", """
Implement linear_fit(xs, ys) correctly: the trend line is forced through the first and last points.
Fit y = slope * x + intercept by ordinary least squares over pairs where neither value is None. Return
(slope, intercept, r_squared), each rounded to 4 decimals. When all y are equal, r_squared is 1.0. With fewer than two
pairs, or when all x are equal, return None.
""", """
def linear_fit(xs, ys):
    slope = (ys[-1] - ys[0]) / (xs[-1] - xs[0])
    return slope, ys[0] - slope * xs[0], 1.0
""", """
def linear_fit(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 2:
        return None
    mx = sum(x for x, _ in pairs) / len(pairs)
    my = sum(y for _, y in pairs) / len(pairs)
    sxx = sum((x - mx) ** 2 for x, _ in pairs)
    if not sxx:
        return None
    slope = sum((x - mx) * (y - my) for x, y in pairs) / sxx
    intercept = my - slope * mx
    total = sum((y - my) ** 2 for _, y in pairs)
    residual = sum((y - slope * x - intercept) ** 2 for x, y in pairs)
    r2 = 1.0 if not total else 1 - residual / total
    return round(slope, 4), round(intercept, 4), round(r2, 4)
""", [
    ("linear_fit([1, 2, 3], [2, 4, 5])", "(1.5, 0.6667, 0.9643)"),
    ("linear_fit([0, 1, 2], [1, 3, 5])", "(2.0, 1.0, 1.0)"),
    ("linear_fit([1, 2, 3], [4, 4, 4])", "(0.0, 4.0, 1.0)"),
    ("linear_fit([1, None, 3], [1, 100, 3])", "(1.0, 0.0, 1.0)"),
    ("linear_fit([2, 2], [1, 5])", "None"),
    ("linear_fit([1], [1])", "None"),
])

# --- latest records and history --------------------------------------------------
_lab(37, "Fix the customer history table", "build_history", """
Implement build_history(changes) correctly: the history keeps unchanged rows and leaves old versions open.
changes is a list of (customer_id, date, city) in any order with ISO dates. Return rows
(customer_id, city, valid_from, valid_to) sorted by customer and date. A new row starts only when the city differs from
the previous one; valid_to is the valid_from of the next row, or None for the current row. When one customer has two
entries on the same date, the later one in the input wins.
""", """
def build_history(changes):
    return [(c, city, date, None) for c, date, city in sorted(changes)]
""", """
def build_history(changes):
    latest = {}
    for customer, date, city in changes:
        latest[(customer, date)] = city
    out = []
    for (customer, date), city in sorted(latest.items()):
        if out and out[-1][0] == customer:
            if out[-1][1] == city:
                continue
            out[-1][3] = date
        out.append([customer, city, date, None])
    return [tuple(r) for r in out]
""", [
    ("build_history([(1, '2026-03-01', 'Pune'), (1, '2026-01-01', 'Delhi'), (1, '2026-02-01', 'Delhi')])",
     "[(1, 'Delhi', '2026-01-01', '2026-03-01'), (1, 'Pune', '2026-03-01', None)]"),
    ("build_history([])", "[]"),
    ("build_history([(1, '2026-01-01', 'A'), (1, '2026-01-01', 'B')])", "[(1, 'B', '2026-01-01', None)]"),
    ("build_history([(2, '2026-01-01', 'A'), (1, '2026-05-01', 'A')])",
     "[(1, 'A', '2026-05-01', None), (2, 'A', '2026-01-01', None)]"),
    ("[r[1] for r in build_history([(1, '1', 'A'), (1, '2', 'B'), (1, '3', 'A')])]", "['A', 'B', 'A']"),
])

_lab(49, "Fix the as-of price lookup", "price_as_of", """
Implement price_as_of(trades, quotes) correctly: trades are priced with quotes from the future.
trades is a list of (time, symbol) and quotes a list of (time, symbol, price), both unordered, with integer times.
For each trade, in input order, return (time, symbol, price) using the latest quote of the same symbol whose time is at
or before the trade time (for equal quote times the later list entry wins), or None as price when there is none.
""", """
def price_as_of(trades, quotes):
    prices = {symbol: price for _, symbol, price in quotes}
    return [(t, s, prices.get(s)) for t, s in trades]
""", """
import bisect


def price_as_of(trades, quotes):
    series = {}
    for time, symbol, price in sorted(quotes, key=lambda q: q[0]):
        times, prices = series.setdefault(symbol, ([], []))
        times.append(time)
        prices.append(price)
    out = []
    for time, symbol in trades:
        times, prices = series.get(symbol, ([], []))
        i = bisect.bisect_right(times, time)
        out.append((time, symbol, prices[i - 1] if i else None))
    return out
""", [
    ("price_as_of([(10, 'x')], [(12, 'x', 3), (5, 'x', 1), (10, 'x', 2)])", "[(10, 'x', 2)]"),
    ("price_as_of([(1, 'x')], [(2, 'x', 9)])", "[(1, 'x', None)]"),
    ("price_as_of([(9, 'y'), (3, 'x')], [(1, 'x', 4), (1, 'y', 7), (8, 'x', 5)])", "[(9, 'y', 7), (3, 'x', 4)]"),
    ("price_as_of([(5, 'x')], [(5, 'x', 1), (5, 'x', 2)])", "[(5, 'x', 2)]"),
    ("price_as_of([(5, 'z')], [])", "[(5, 'z', None)]"),
    ("price_as_of([], [(1, 'x', 1)])", "[]"),
])

# --- evaluation splits --------------------------------------------------------------
_lab(38, "Fix the k-fold cross-validation indices", "kfold_indices", """
Implement kfold_indices(n, k) correctly: the leftover samples are never used for validation.
Return a list of k (train_indices, test_indices) pairs over range(n), without shuffling. Test folds are consecutive,
cover every index exactly once and their sizes differ by at most 1, with the larger folds first. train_indices are all
the other indices in ascending order. k must be between 2 and n, otherwise raise ValueError.
""", """
def kfold_indices(n, k):
    size = n // k
    folds = []
    for i in range(k):
        test = list(range(i * size, (i + 1) * size))
        folds.append(([j for j in range(n) if j not in test], test))
    return folds
""", """
def kfold_indices(n, k):
    if not 2 <= k <= n:
        raise ValueError('k must be between 2 and n')
    base, extra = divmod(n, k)
    folds, start = [], 0
    for i in range(k):
        end = start + base + (i < extra)
        folds.append(([*range(start), *range(end, n)], list(range(start, end))))
        start = end
    return folds
""", [
    ("kfold_indices(5, 2)", "[([3, 4], [0, 1, 2]), ([0, 1, 2], [3, 4])]"),
    ("[t for _, t in kfold_indices(7, 3)]", "[[0, 1, 2], [3, 4], [5, 6]]"),
    ("kfold_indices(3, 3)[1]", "([0, 2], [1])"),
    ("[len(t) for _, t in kfold_indices(10, 4)]", "[3, 3, 2, 2]"),
    (_raises("ValueError", "kfold_indices, 3, 4"), "None"),
    (_raises("ValueError", "kfold_indices, 3, 1"), "None"),
])

_lab(50, "Fix the stratified hold-out split", "stratified_split", """
Implement stratified_split(labels, test_ratio) correctly: a rare class can end up entirely in one side of the split.
Return (train_indices, test_indices), both ascending. For every label, the number of its samples that go to test is
int(count * test_ratio + 0.5), but at least 1 and at most count - 1 when the label has two or more samples; a label with
one sample stays in train. Take each label's LAST samples for test. test_ratio must be strictly between 0 and 1,
otherwise raise ValueError.
""", """
def stratified_split(labels, test_ratio):
    cut = int(len(labels) * (1 - test_ratio))
    return list(range(cut)), list(range(cut, len(labels)))
""", """
def stratified_split(labels, test_ratio):
    if not 0 < test_ratio < 1:
        raise ValueError('test_ratio must be between 0 and 1')
    groups = {}
    for i, label in enumerate(labels):
        groups.setdefault(label, []).append(i)
    test = set()
    for members in groups.values():
        count = len(members)
        if count > 1:
            take = max(1, min(count - 1, int(count * test_ratio + 0.5)))
            test.update(members[-take:])
    return [i for i in range(len(labels)) if i not in test], sorted(test)
""", [
    ("stratified_split(['a', 'a', 'a', 'a', 'b', 'b'], 0.25)", "([0, 1, 2, 4], [3, 5])"),
    ("stratified_split(['a', 'b', 'a', 'b', 'c'], 0.5)", "([0, 1, 4], [2, 3])"),
    ("stratified_split([1, 1, 1], 0.9)", "([0], [1, 2])"),
    ("stratified_split([0] * 10, 0.2)", "([0, 1, 2, 3, 4, 5, 6, 7], [8, 9])"),
    ("stratified_split([], 0.5)", "([], [])"),
    (_raises("ValueError", "stratified_split, [1], 1"), "None"),
])
