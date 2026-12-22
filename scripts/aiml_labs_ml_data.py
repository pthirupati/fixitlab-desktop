"""Data preparation / cleaning / leakage labs (slug prefix `ml-`). Registered through aiml_labs_ml.add()."""
from __future__ import annotations

from aiml_labs_ml import _LCG, add

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# target leakage: features that only exist AFTER the outcome, and a split that looks into the future
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_TL_WORLD = _LCG + '''
FEATURES = ["income", "debt_ratio", "credit_score", "collections_calls", "writeoff_amount", "clean_closure_flag"]


def make_rows():
    """400 loan applications over 12 months. Three columns are written by the collections team AFTER a loan defaults."""
    g = LCG(21)
    rows = []
    for i in range(1, 401):
        income = round(2000 + g.rand() * 6000)
        debt = round(g.rand() * 0.9, 3)
        score = int(500 + g.rand() * 300)
        p = 0.08 + 0.35 * debt + (0.10 if score < 580 else 0.0)
        d = 1 if g.rand() < p else 0
        rows.append({"id": i, "month": 1 + ((i - 1) * 12) // 400, "income": income, "debt_ratio": debt,
                     "credit_score": score,
                     "collections_calls": (2 + int(g.rand() * 6)) if d else 0,
                     "writeoff_amount": round(100 + g.rand() * 900, 2) if d else 0.0,
                     "clean_closure_flag": 0 if d else 1,
                     "defaulted": d})
    return rows
'''

_TL_STARTER = '''"""Loan-default model: AUC 0.99 offline, 0.6 in production. Two of the safeguards below are stubs.

Edit the functions in this section. Run prints how well each single column predicts the label on its own.
"""

FEATURES = ["income", "debt_ratio", "credit_score", "collections_calls", "writeoff_amount", "clean_closure_flag"]


def leaky_features(rows, features, label, threshold=0.95):
    """Return the sorted names of features that, ON THEIR OWN, predict `label` with accuracy >= threshold.

    Rule for one feature: pick any value v seen in the column and predict 1 when x > v (or the exact opposite
    rule, 1 when x <= v); the feature's score is the best accuracy over every v and both directions.
    A feature with a single distinct value carries no information and is never reported.
    """
    return []


def safe_features(rows, features, label, threshold=0.95):
    """`features` without the leaky ones, keeping the original order."""
    return list(features)


def temporal_split(rows, cutoff_month, month_key="month"):
    """Train on rows with month <= cutoff_month, test on later months. Keep the input order, never shuffle.

    Raise ValueError when either side would be empty.
    """
    cut = int(len(rows) * 0.8)
    return rows[:cut], rows[cut:]
'''

_TL_REF = '''"""Loan-default model: AUC 0.99 offline, 0.6 in production. Two of the safeguards below are stubs.

Edit the functions in this section. Run prints how well each single column predicts the label on its own.
"""

FEATURES = ["income", "debt_ratio", "credit_score", "collections_calls", "writeoff_amount", "clean_closure_flag"]


def rule_accuracy(values, labels):
    n = len(labels)
    best = 0.0
    for v in sorted(set(values)):
        hits = sum(1 for x, y in zip(values, labels) if (x > v) == bool(y))
        best = max(best, hits / n, (n - hits) / n)
    return best


def leaky_features(rows, features, label, threshold=0.95):
    labels = [r[label] for r in rows]
    out = []
    for f in features:
        values = [r[f] for r in rows]
        if len(set(values)) < 2:
            continue
        if rule_accuracy(values, labels) >= threshold:
            out.append(f)
    return sorted(out)


def safe_features(rows, features, label, threshold=0.95):
    bad = set(leaky_features(rows, features, label, threshold))
    return [f for f in features if f not in bad]


def temporal_split(rows, cutoff_month, month_key="month"):
    train = [r for r in rows if r[month_key] <= cutoff_month]
    test = [r for r in rows if r[month_key] > cutoff_month]
    if not train or not test:
        raise ValueError("cutoff_month %r leaves an empty side" % (cutoff_month,))
    return train, test
'''

_TL_DEMO = '''
rows = make_rows()
labels = [r["defaulted"] for r in rows]
print("default rate: %.2f" % (sum(labels) / len(labels)))
for f in FEATURES:
    vals = [r[f] for r in rows]
    best = 0.0
    for v in sorted(set(vals)):
        hits = sum(1 for x, y in zip(vals, labels) if (x > v) == bool(y))
        best = max(best, hits / len(rows), 1 - hits / len(rows))
    print("%-20s best single-rule accuracy %.3f" % (f, best))
print("leaky_features ->", leaky_features(rows, FEATURES, "defaulted"))
train, test = temporal_split(rows, 9)
print("temporal split sizes:", len(train), len(test), "| last train month", max(r["month"] for r in train),
      "| first test month", min(r["month"] for r in test))
'''

add(dict(
    slug="ml-target-leakage", title="Target leakage: the feature that only exists after the loan defaults", category="Fix",
    difficulty="medium", minutes=25, xp=150,
    summary="Detect features that encode the outcome (including one that leaks in the inverse direction) with a single-feature rule test, and split by time so the test set is really the future.",
    symptom="The default model scores AUC 0.99 offline and barely beats a coin in production; three columns are filled in by the collections team after the default.",
    instructions=(
        "Implement three functions in solution.py:\n"
        "  leaky_features(rows, features, label, threshold=0.95): sorted names of features whose best single-value rule "
        "(predict 1 if x > v, or the opposite rule, for any v seen in the column) reaches accuracy >= threshold. A column with "
        "a single distinct value is never reported.\n"
        "  safe_features(rows, features, label, threshold=0.95): the other features, original order.\n"
        "  temporal_split(rows, cutoff_month, month_key='month'): train = month <= cutoff, test = later months, input order "
        "kept, ValueError if a side is empty.\n"
        "Rows are dicts. Do not modify the input."),
    learner_starter=_TL_STARTER, learner_ref=_TL_REF, world=_TL_WORLD, demo=_TL_DEMO,
    visible=[
        ("the three post-outcome columns are found", '''
            rows = W.make_rows()
            assert leaky_features(rows, W.FEATURES, "defaulted") == ["clean_closure_flag", "collections_calls", "writeoff_amount"], leaky_features(rows, W.FEATURES, "defaulted")
        '''),
        ("temporal_split puts the future in the test set", '''
            rows = W.make_rows()
            train, test = temporal_split(rows, 9)
            assert max(r["month"] for r in train) == 9 and min(r["month"] for r in test) == 10
            assert len(train) + len(test) == len(rows)
        '''),
    ],
    hidden=[
        ("honest features are kept, in their original order", '''
            rows = W.make_rows()
            assert safe_features(rows, W.FEATURES, "defaulted") == ["income", "debt_ratio", "credit_score"]
        '''),
        ("an inverted leak (low value means the event happened) is still caught", '''
            rows = [{"a": v, "y": y} for v, y in zip([1, 1, 0, 0, 1, 0, 1, 0], [0, 0, 1, 1, 0, 1, 0, 1])]
            assert leaky_features(rows, ["a"], "y") == ["a"]
        '''),
        ("threshold is honoured in both directions", '''
            rows = W.make_rows()
            assert leaky_features(rows, W.FEATURES, "defaulted", threshold=1.01) == []
            lo = leaky_features(rows, W.FEATURES, "defaulted", threshold=0.5)
            assert lo == sorted(W.FEATURES), lo
        '''),
        ("a constant column carries no information and is never reported", '''
            rows = [{"k": 5, "y": 1 if i % 10 else 0} for i in range(40)]
            assert leaky_features(rows, ["k"], "y", threshold=0.5) == []
        '''),
        ("a column that is only weakly informative is not flagged at the default threshold", '''
            import random
            rnd = random.Random(3)
            rows = [{"n": rnd.random(), "y": rnd.random() < 0.4} for _ in range(200)]
            assert leaky_features(rows, ["n"], "y") == []
        '''),
        ("the functions do not modify their input", '''
            import copy
            rows = W.make_rows()
            snap = copy.deepcopy(rows)
            leaky_features(rows, W.FEATURES, "defaulted"); safe_features(rows, W.FEATURES, "defaulted"); temporal_split(rows, 6)
            assert rows == snap
        '''),
        ("temporal_split keeps order, includes the cutoff month in train and rejects empty sides", '''
            rows = W.make_rows()
            train, test = temporal_split(rows, 6)
            assert [r["id"] for r in train] == sorted(r["id"] for r in train)
            assert [r["id"] for r in test] == sorted(r["id"] for r in test)
            assert {r["month"] for r in train} == set(range(1, 7)) and {r["month"] for r in test} == set(range(7, 13))
            for bad in (0, 12):
                try:
                    temporal_split(rows, bad)
                except ValueError:
                    continue
                raise AssertionError("cutoff %d should raise ValueError" % bad)
        '''),
    ],
    hints=[
        (0, "Run it. Three columns (collections_calls, writeoff_amount, clean_closure_flag) predict the label almost perfectly on their own. Ask when each one is written: before or after the loan outcome is known?"),
        (10, "Leakage detection can be mechanical: for every feature, find the best single threshold rule and see how accurate it is. An honest feature rarely gets near 100% alone; a column derived from the label does."),
        (25, "Write a helper that scores one column: for each distinct value v, count hits for the rule x > v, then take the better of hits/n and (n - hits)/n so the inverted rule (clean_closure_flag is 1 when the loan did NOT default) also counts."),
        (40, "leaky_features loops over `features`, skips columns where len(set(values)) < 2, compares the score with `threshold` and returns sorted(out). safe_features is the complement, built with a list comprehension that keeps the order of `features`."),
        (60, "temporal_split: train = [r for r in rows if r[month_key] <= cutoff_month], test = the rest, and raise ValueError when `not train or not test`. Never shuffle: a random split lets the model see the future."),
    ],
    explanation=("Target leakage means a feature carries information that will not exist when the prediction is made. Here the "
                 "collections columns are populated after a default, so any model that sees them looks perfect offline and useless "
                 "live. A cheap automated screen is the best single-threshold accuracy per column (both directions): honest features "
                 "sit well below 0.95, derived ones at 1.0. The second half of the discipline is the split: random row splits mix "
                 "months, so a model learns patterns from the future of its own test set; a temporal split reproduces production."),
    learn=["Spotting features that only exist after the label", "A mechanical single-feature leakage screen (both directions)",
           "Why constant columns and weak features must not be flagged", "Temporal splits instead of random splits"],
    limits=["Rows are synthetic loan applications generated by a seeded generator; no real credit data.",
            "The screen finds columns that leak almost perfectly; subtle leakage (a proxy that is 80% correlated) needs domain review."],
))

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# messy records: normalise, parse amounts, de-duplicate
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_DD_WORLD = '''
def make_records():
    """Customer export merged from CRM, billing and a spreadsheet: the same person arrives several times, spelled differently."""
    return [
        {"id": 1, "email": " Ana.Lopez@Gmail.com ", "revenue": "$1,200.50", "country": "U.S.A.", "updated_at": 100},
        {"id": 2, "email": "analopez+promo@gmail.com", "revenue": "1.3k", "country": "usa", "updated_at": 250},
        {"id": 3, "email": "ben@example.org", "revenue": "950", "country": "United Kingdom", "updated_at": 120},
        {"id": 4, "email": "BEN@EXAMPLE.ORG", "revenue": "(300)", "country": "uk", "updated_at": 120},
        {"id": 5, "email": "chen@example.org", "revenue": "N/A", "country": "Germany", "updated_at": 90},
        {"id": 6, "email": "not-an-email", "revenue": "10", "country": "de", "updated_at": 95},
        {"id": 7, "email": "dora@example.org", "revenue": "2M", "country": "Atlantis", "updated_at": 300},
        {"id": 8, "email": "", "revenue": "5", "country": "US", "updated_at": 10},
        {"id": 9, "email": "a@b@c.com", "revenue": "5", "country": "US", "updated_at": 10},
    ]
'''

_DD_STARTER = '''"""Customer export cleaning. Revenue is a string like "$1,200.50", "1.3k", "(300)" or "N/A"; countries come in a dozen spellings.

Edit the functions in this section. Run prints what the current code makes of the export.
"""

COUNTRY_ALIASES = {"US": "US"}


def normalize_email(s):
    """Lower-case and strip. Drop a "+tag" from the local part. For gmail.com and googlemail.com ignore dots in the
    local part and report the domain as gmail.com. Return None unless there is exactly one "@" with text on both sides."""
    return s.strip().lower()


def parse_amount(s):
    """"$1,200.50" -> 1200.5, "1.3k" -> 1300.0, "2M" -> 2000000.0, "950" -> 950.0, "(300)" -> -300.0 (accounting
    negative). "", "N/A" and None -> None."""
    return float(s)


def normalize_country(s):
    """Two-letter code. Strip, upper-case and ignore dots; look the result up in COUNTRY_ALIASES (add the aliases you
    need: US/USA/UNITED STATES, GB/UK/UNITED KINGDOM/GREAT BRITAIN, DE/GERMANY). Unknown -> None."""
    return s


def dedupe(records):
    """Return (clean, rejected_ids).

    * a record with an invalid email goes to rejected_ids (sorted ids, not into clean)
    * records sharing a normalised email are one customer: keep the one with the highest updated_at, a tie goes to the
      record that appears LATER in the input
    * each kept record is a NEW dict with keys id, email (normalised), revenue (float or None), country (code or None),
      updated_at
    * clean is sorted by normalised email
    """
    return records, []
'''

_DD_REF = '''"""Customer export cleaning. Revenue is a string like "$1,200.50", "1.3k", "(300)" or "N/A"; countries come in a dozen spellings.

Edit the functions in this section. Run prints what the current code makes of the export.
"""

COUNTRY_ALIASES = {
    "US": "US", "USA": "US", "UNITED STATES": "US",
    "GB": "GB", "UK": "GB", "UNITED KINGDOM": "GB", "GREAT BRITAIN": "GB",
    "DE": "DE", "GERMANY": "DE",
}


def normalize_email(s):
    if not isinstance(s, str):
        return None
    s = s.strip().lower()
    if s.count("@") != 1:
        return None
    local, domain = s.split("@")
    if not local or not domain:
        return None
    local = local.split("+")[0]
    if domain in ("gmail.com", "googlemail.com"):
        domain = "gmail.com"
        local = local.replace(".", "")
    if not local:
        return None
    return local + "@" + domain


def parse_amount(s):
    if s is None:
        return None
    t = str(s).strip().replace("$", "").replace(",", "")
    if not t or t.upper() == "N/A":
        return None
    sign = 1.0
    if t.startswith("(") and t.endswith(")"):
        sign, t = -1.0, t[1:-1]
    mult = 1.0
    if t[-1:].lower() == "k":
        mult, t = 1e3, t[:-1]
    elif t[-1:].lower() == "m":
        mult, t = 1e6, t[:-1]
    try:
        return sign * float(t) * mult
    except ValueError:
        return None


def normalize_country(s):
    if not isinstance(s, str):
        return None
    return COUNTRY_ALIASES.get(s.strip().upper().replace(".", ""))


def dedupe(records):
    best, rejected = {}, []
    for r in records:
        key = normalize_email(r.get("email"))
        if key is None:
            rejected.append(r["id"])
            continue
        if key not in best or r["updated_at"] >= best[key]["updated_at"]:
            best[key] = {"id": r["id"], "email": key, "revenue": parse_amount(r.get("revenue")),
                         "country": normalize_country(r.get("country")), "updated_at": r["updated_at"]}
    return [best[k] for k in sorted(best)], sorted(rejected)
'''

_DD_DEMO = '''
for r in make_records():
    print(r["id"], repr(r["email"]), r["revenue"], r["country"])
clean, rejected = dedupe(make_records())
print("clean rows:", len(clean), "rejected:", rejected)
'''

add(dict(
    slug="ml-dedupe-normalize", title="Cleaning a merged customer export: spellings, units and duplicates", category="Fix",
    difficulty="medium", minutes=25, xp=150,
    summary="Normalise emails (plus-tags, gmail dots), parse accounting-style amounts with k/M suffixes, map country spellings and de-duplicate by latest update with a deterministic tie-break.",
    symptom="The same customer is counted two or three times, revenue strings crash the feature job and 'USA', 'U.S.A.' and 'us' are three different countries.",
    instructions=(
        "Fix four functions in solution.py (docstrings carry the exact rules):\n"
        "  normalize_email(s), parse_amount(s), normalize_country(s) and dedupe(records) -> (clean, rejected_ids).\n"
        "Do not modify the input records."),
    learner_starter=_DD_STARTER, learner_ref=_DD_REF, world=_DD_WORLD, demo=_DD_DEMO,
    visible=[
        ("normalize_email lower-cases, strips plus-tags and gmail dots", '''
            assert normalize_email(" Ana.Lopez+promo@Gmail.com ") == "analopez@gmail.com"
            assert normalize_email("BEN@EXAMPLE.ORG") == "ben@example.org"
        '''),
        ("parse_amount reads currency, thousands separators and suffixes", '''
            assert parse_amount("$1,200.50") == 1200.5 and parse_amount("1.3k") == 1300.0 and parse_amount("(300)") == -300.0
            assert parse_amount("N/A") is None
        '''),
    ],
    hidden=[
        ("emails: invalid shapes are None, other domains keep their dots, googlemail folds into gmail", '''
            for bad in ("", "not-an-email", "a@b@c.com", "@x.com", "x@", None, "+tag@x.com"):
                assert normalize_email(bad) is None, bad
            assert normalize_email("first.last@example.org") == "first.last@example.org"
            assert normalize_email("A.B@googlemail.com") == "ab@gmail.com"
        '''),
        ("amounts: M suffix, bare numbers, junk and None", '''
            assert parse_amount("2M") == 2000000.0 and parse_amount("950") == 950.0 and parse_amount(" $12 ") == 12.0
            assert parse_amount("") is None and parse_amount(None) is None and parse_amount("twelve") is None
            assert parse_amount("($1,000)") == -1000.0 and parse_amount("0.5k") == 500.0
        '''),
        ("countries map to codes and unknown spellings give None", '''
            for s in ("U.S.A.", "usa", "United States", " us "):
                assert normalize_country(s) == "US", s
            for s in ("uk", "U.K.", "Great Britain", "united kingdom", "GB"):
                assert normalize_country(s) == "GB", s
            assert normalize_country("Germany") == "DE" and normalize_country("de") == "DE"
            assert normalize_country("Atlantis") is None and normalize_country(None) is None
        '''),
        ("dedupe keeps the latest record per customer and rejects invalid emails", '''
            clean, rejected = dedupe(W.make_records())
            assert rejected == [6, 8, 9], rejected
            assert [(r["id"], r["email"]) for r in clean] == [(2, "analopez@gmail.com"), (4, "ben@example.org"),
                                                               (5, "chen@example.org"), (7, "dora@example.org")], clean
        '''),
        ("a tie on updated_at goes to the later record, and kept rows are cleaned", '''
            clean, _ = dedupe(W.make_records())
            ben = [r for r in clean if r["email"] == "ben@example.org"][0]
            assert ben["id"] == 4 and ben["revenue"] == -300.0 and ben["country"] == "GB" and ben["updated_at"] == 120
            ana = clean[0]
            assert ana["revenue"] == 1300.0 and ana["country"] == "US"
            assert [r for r in clean if r["email"] == "chen@example.org"][0]["revenue"] is None
            assert [r for r in clean if r["email"] == "dora@example.org"][0]["country"] is None
            assert set(ana) == {"id", "email", "revenue", "country", "updated_at"}
        '''),
        ("dedupe returns new dicts, leaves the input alone and sorts by email", '''
            import copy
            recs = W.make_records()
            snap = copy.deepcopy(recs)
            clean, _ = dedupe(recs)
            assert recs == snap, "input records were modified"
            assert all(c is not r for c in clean for r in recs)
            assert [c["email"] for c in clean] == sorted(c["email"] for c in clean)
            assert dedupe([]) == ([], [])
        '''),
    ],
    hints=[
        (0, "Run it. normalize_email only strips and lower-cases, parse_amount crashes on '$1,200.50', normalize_country returns its input and dedupe returns the raw export. Four small bugs, one at a time."),
        (10, "Clean field by field before you dedupe: a duplicate key is only reliable once normalize_email has removed the +tag and the gmail dots, so dedupe depends on getting that function exactly right."),
        (25, "parse_amount: remove '$' and ',', treat a leading '(' and trailing ')' as a negative sign, strip a trailing k or m (multiply by 1e3 / 1e6) and return None for '', 'N/A' or text float() rejects."),
        (40, "COUNTRY_ALIASES is a dict from upper-cased, dot-free spellings to codes; normalize_country does s.strip().upper().replace('.', '') and COUNTRY_ALIASES.get(...) so unknown values give None."),
        (60, "dedupe: build `best` keyed by normalize_email(r['email']); on a clash keep the record when r['updated_at'] >= best[key]['updated_at'] (>= makes the later record win a tie); collect ids with a None key into `rejected`, return sorted outputs."),
    ],
    explanation=("Merged exports break feature pipelines in boring ways. The identity key has to be normalised before duplicates can be "
                 "found (plus-tags and provider-specific dot rules), numbers arrive as display strings (currency symbols, thousands "
                 "separators, k/M suffixes, accounting negatives) and categories have many spellings. De-duplication needs an explicit, "
                 "deterministic survivor rule (latest update, later input wins ties) and an explicit reject path rather than silent drops."),
    learn=["Normalising identity keys before de-duplicating", "Parsing messy numeric strings safely (None instead of a crash)",
           "Deterministic survivor and tie-break rules", "Explicit reject lists instead of silent row loss"],
    limits=["The export is a 9-row literal; real pipelines also need fuzzy matching on names, which is out of scope.",
            "The gmail dot rule is provider-specific and applied only to gmail.com / googlemail.com."],
))

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# mislabeled data: find the rows whose label disagrees with all of their neighbours
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_LN_WORLD = _LCG + '''
def make_data():
    """Two well separated 2-D blobs, then 12 of the 120 labels flipped by a careless annotator. Returns X, y, flipped."""
    g = LCG(5)
    X, y = [], []
    for i in range(120):
        c = i % 2
        cx, cy = (0.0, 0.0) if c == 0 else (4.0, 4.0)
        X.append([round(cx + (g.rand() - 0.5) * 2.4, 3), round(cy + (g.rand() - 0.5) * 2.4, 3)])
        y.append(c)
    flipped = sorted(g.shuffle(range(120))[:12])
    for i in flipped:
        y[i] = 1 - y[i]
    return X, y, flipped


def knn_accuracy(train_X, train_y, test_X, test_y, k=3):
    hits = 0
    for x, t in zip(test_X, test_y):
        near = sorted(range(len(train_X)), key=lambda j: (sum((a - b) ** 2 for a, b in zip(x, train_X[j])), j))[:k]
        vote = sum(train_y[j] for j in near) * 2 > k
        hits += int(vote) == t
    return hits / len(test_y)
'''

_LN_STARTER = '''"""Image-tagging labels were typed by hand and some are wrong. Find the suspicious rows before they reach training.

Edit the functions in this section. Run prints how a nearest-neighbour model copes with the noisy labels.
"""


def suspect_labels(X, y, k=5, agree=0.8):
    """Return the sorted indices i whose label looks wrong.

    For row i take its k nearest OTHER rows (squared Euclidean distance, ties broken by the lower index; never the row
    itself). Row i is suspect when the share of those neighbours whose label differs from y[i] is >= agree.
    """
    return []


def drop_rows(X, y, indices):
    """New (X, y) without the rows at `indices`, order kept."""
    return X, y
'''

_LN_REF = '''"""Image-tagging labels were typed by hand and some are wrong. Find the suspicious rows before they reach training.

Edit the functions in this section. Run prints how a nearest-neighbour model copes with the noisy labels.
"""


def suspect_labels(X, y, k=5, agree=0.8):
    out = []
    for i, x in enumerate(X):
        others = [j for j in range(len(X)) if j != i]
        others.sort(key=lambda j: (sum((a - b) ** 2 for a, b in zip(x, X[j])), j))
        near = others[:k]
        differ = sum(1 for j in near if y[j] != y[i]) / len(near)
        if differ >= agree:
            out.append(i)
    return out


def drop_rows(X, y, indices):
    gone = set(indices)
    keep = [i for i in range(len(X)) if i not in gone]
    return [X[i] for i in keep], [y[i] for i in keep]
'''

_LN_DEMO = '''
X, y, flipped = make_data()
print("rows:", len(X), "| labels flipped by the annotator:", len(flipped))
print("1-nearest accuracy on the TRUE labels using the noisy training set is limited by those", len(flipped), "labels")
found = suspect_labels(X, y)
print("suspect_labels found", len(found), "rows:", found)
X2, y2 = drop_rows(X, y, found)
print("rows after dropping:", len(X2))
'''

add(dict(
    slug="ml-label-noise", title="Mislabeled training data: find the rows that disagree with all their neighbours", category="Fix",
    difficulty="medium", minutes=25, xp=150,
    summary="Flag likely label errors with a leave-one-out nearest-neighbour disagreement test (never counting the row itself), then drop them without disturbing the rest.",
    symptom="Training accuracy plateaus at 90% however long the model trains; spot checks show a handful of images carry the wrong tag.",
    instructions=(
        "Implement in solution.py:\n"
        "  suspect_labels(X, y, k=5, agree=0.8): sorted indices whose k nearest OTHER rows (squared Euclidean distance, ties by "
        "lower index) disagree with y[i] in at least `agree` of cases.\n"
        "  drop_rows(X, y, indices): new (X, y) without those rows, order kept.\n"
        "Success = nearly all flipped labels are found with very few false alarms."),
    learner_starter=_LN_STARTER, learner_ref=_LN_REF, world=_LN_WORLD, demo=_LN_DEMO,
    visible=[
        ("most of the flipped labels are found", '''
            X, y, flipped = W.make_data()
            found = suspect_labels(X, y)
            assert len(set(found) & set(flipped)) >= 10, "found only %d of %d" % (len(set(found) & set(flipped)), len(flipped))
        '''),
        ("drop_rows removes exactly the requested rows", '''
            X, y, _ = W.make_data()
            X2, y2 = drop_rows(X, y, [0, 5])
            assert len(X2) == len(y2) == len(X) - 2 and X2[0] == X[1]
        '''),
    ],
    hidden=[
        ("precision: clean rows are not accused", '''
            X, y, flipped = W.make_data()
            found = suspect_labels(X, y)
            false_alarms = [i for i in found if i not in flipped]
            assert len(false_alarms) <= 2, false_alarms
            assert set(flipped) <= set(found), "missed flips: %s" % sorted(set(flipped) - set(found))
        '''),
        ("a row is never its own neighbour", '''
            X = [[0.0], [0.1], [0.2], [5.0]]
            y = [0, 0, 1, 1]
            assert suspect_labels(X, y, k=2, agree=1.0) == [2], suspect_labels(X, y, k=2, agree=1.0)
        '''),
        ("agree is a real threshold on the share of disagreeing neighbours", '''
            X = [[0.0], [0.1], [0.2], [0.3], [0.4], [9.0]]
            y = [0, 0, 1, 1, 0, 1]
            assert suspect_labels(X, y, k=4, agree=0.75) == [2, 3], suspect_labels(X, y, k=4, agree=0.75)
            assert suspect_labels(X, y, k=4, agree=1.0) == []
            assert suspect_labels(X, y, k=4, agree=0.5) == [0, 1, 2, 3, 4, 5]
        '''),
        ("k is respected: a larger neighbourhood changes who is suspect", '''
            X = [[0.0], [1.0], [2.0], [3.0], [4.0], [5.0]]
            y = [0, 0, 1, 0, 0, 0]
            assert suspect_labels(X, y, k=1, agree=1.0) == [2, 3], suspect_labels(X, y, k=1, agree=1.0)
            assert suspect_labels(X, y, k=3, agree=1.0) == [2], suspect_labels(X, y, k=3, agree=1.0)
        '''),
        ("ties in distance go to the lower index (deterministic output)", '''
            X = [[0.0], [1.0], [-1.0], [5.0]]
            y = [0, 1, 0, 1]
            assert suspect_labels(X, y, k=1, agree=1.0) == [0, 1], suspect_labels(X, y, k=1, agree=1.0)
        '''),
        ("dropping the suspects does not touch the input and keeps order", '''
            import copy
            X, y, _ = W.make_data()
            sx, sy = copy.deepcopy(X), copy.deepcopy(y)
            found = suspect_labels(X, y)
            X2, y2 = drop_rows(X, y, found)
            assert X == sx and y == sy
            assert len(X2) == len(X) - len(found)
            assert [r for i, r in enumerate(X) if i not in set(found)] == X2
            assert drop_rows(X, y, []) == (X, y) and drop_rows(X, y, []) is not None
        '''),
        ("a model trained on the filtered set is more accurate on the true labels", '''
            X, y, flipped = W.make_data()
            true_y = [1 - v if i in set(flipped) else v for i, v in enumerate(y)]
            noisy = W.knn_accuracy(X, y, X, true_y, k=1)
            X2, y2 = drop_rows(X, y, suspect_labels(X, y))
            clean = W.knn_accuracy(X2, y2, X, true_y, k=1)
            assert clean > noisy + 0.05, (noisy, clean)
        '''),
    ],
    hints=[
        (0, "Run it. 12 of 120 labels were flipped by the annotator, so a model that memorises (1-nearest-neighbour) inherits those errors. suspect_labels returns [] so nothing is cleaned yet."),
        (10, "A flipped label is a point whose neighbours all carry the other label. You do not need a trained model: look at the k nearest OTHER rows and measure how many disagree with y[i]."),
        (25, "For each i build `others` = every index except i (the row would otherwise be its own nearest neighbour with distance 0 and always agree), sort it by (squared distance, index) and keep the first k."),
        (40, "differ = sum(1 for j in near if y[j] != y[i]) / len(near); the row is suspect when differ >= agree. Collect the indices in ascending order, which the loop over enumerate(X) gives for free."),
        (60, "drop_rows: gone = set(indices); keep = [i for i in range(len(X)) if i not in gone]; return [X[i] for i in keep], [y[i] for i in keep]. Return new lists, do not delete from the inputs."),
    ],
    explanation=("Label noise caps the quality of every model downstream and is invisible in aggregate metrics. A cheap, model-free screen "
                 "is neighbourhood disagreement: a point whose k nearest neighbours mostly carry another label is a candidate for relabelling. "
                 "The key detail is excluding the row itself (leave-one-out); otherwise every point 'agrees with itself' and nothing is ever "
                 "flagged. Flagged rows should go to a human, or be dropped, before training."),
    learn=["Why label noise limits accuracy and how to screen for it", "Leave-one-out neighbourhood disagreement",
           "Deterministic tie-breaking so cleaning is reproducible", "Dropping rows without mutating the dataset"],
    limits=["Two synthetic Gaussian blobs; real noise is rarely uniform and needs per-class analysis and human review.",
            "kNN disagreement finds isolated flips, not systematically mislabeled clusters."],
))
