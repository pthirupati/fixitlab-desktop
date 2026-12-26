"""Classic-ML / RAG / agent coding labs (slug prefix `ml-`). See aiml_lab_authoring.py for how a spec is graded."""
from __future__ import annotations

LABS: dict[str, dict] = {}

_LCG = '''
class LCG:
    """Tiny deterministic generator (same numbers on every machine; no `random` module state)."""
    def __init__(self, seed):
        self.s = (seed * 2654435761 + 12345) & 0x7FFFFFFF
    def rand(self):
        self.s = (1103515245 * self.s + 12345) & 0x7FFFFFFF
        return self.s / 2147483648.0
    def shuffle(self, items):
        items = list(items)
        for i in range(len(items) - 1, 0, -1):
            j = int(self.rand() * (i + 1))
            items[i], items[j] = items[j], items[i]
        return items
'''


def add(spec: dict) -> None:
    spec.setdefault("tech", "ai-ml")
    LABS[spec["slug"]] = spec


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 1. data leakage between train and test
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_SPLIT_WORLD = _LCG + '''
FEATURES = ["usage", "tenure_months", "tickets"]


def make_rows():
    """60 customers x 6 monthly snapshots. A customer's snapshots are near-copies of each other, and churn is a noisy
    function of usage: the only way to score ~99% is to have SEEN the same customer in training."""
    g = LCG(11)
    rows = []
    for cid in range(1, 61):
        usage, tenure, tickets = g.rand(), 1 + int(g.rand() * 60), int(g.rand() * 10)
        churn = 1 if usage > 0.5 else 0
        if g.rand() < 0.30:
            churn = 1 - churn
        for month in range(6):
            rows.append({"customer_id": cid, "month": month,
                         "usage": round(usage + (g.rand() - 0.5) * 0.02, 4),
                         "tenure_months": tenure + month,
                         "tickets": tickets + (1 if g.rand() < 0.1 else 0),
                         "churned": churn})
    return g.shuffle(rows)


def knn1_accuracy(train_X, train_y, test_X, test_y):
    """1-nearest-neighbour: a model that memorises. Its score on a test set is a leakage detector."""
    hits = 0
    for x, y in zip(test_X, test_y):
        best, label = None, None
        for tx, ty in zip(train_X, train_y):
            d = sum((a - b) ** 2 for a, b in zip(x, tx))
            if best is None or d < best:
                best, label = d, ty
        hits += (label == y)
    return hits / len(test_y)


def leaky_accuracy(rows):
    """What the broken pipeline reports: scale on everything, split by ROW."""
    cols = list(zip(*[[r[f] for f in FEATURES] for r in rows]))
    mu = [sum(c) / len(c) for c in cols]
    sd = [(sum((v - m) ** 2 for v in c) / len(c)) ** 0.5 or 1.0 for c, m in zip(cols, mu)]
    X = [[(r[f] - m) / s for f, m, s in zip(FEATURES, mu, sd)] for r in rows]
    y = [r["churned"] for r in rows]
    cut = int(len(rows) * 0.75)
    return knn1_accuracy(X[:cut], y[:cut], X[cut:], y[cut:])
'''

_SPLIT_STARTER = '''"""Churn model: validation accuracy is 0.99 but production accuracy is ~0.55. Find the leak.

Edit the functions in this section. Run prints the numbers the grader cares about.
"""

FEATURES = ["usage", "tenure_months", "tickets"]


def fit_scaler(rows):
    """Return (means, stds) per feature, population std (divide by n). A constant column gets std 1.0."""
    cols = list(zip(*[[r[f] for f in FEATURES] for r in rows]))
    means = [sum(c) / len(c) for c in cols]
    stds = [(sum((v - m) ** 2 for v in c) / len(c)) ** 0.5 or 1.0 for c, m in zip(cols, means)]
    return means, stds


def apply_scaler(rows, scaler):
    means, stds = scaler
    return [[(r[f] - m) / s for f, m, s in zip(FEATURES, means, stds)] for r in rows]


def leak_check(train_rows, test_rows):
    """Return the sorted customer_ids present in BOTH train_rows and test_rows."""
    return []


def prepare(rows, test_fraction=0.25, seed=7):
    """Split `rows` into train/test and standardise the features.

    Must return a dict with: train_rows, test_rows, train_X, train_y, test_X, test_y, scaler.
    """
    scaler = fit_scaler(rows)
    order = list(range(len(rows)))
    g = LCG(seed)
    order = g.shuffle(order)
    cut = int(len(rows) * (1 - test_fraction))
    train_rows = [rows[i] for i in order[:cut]]
    test_rows = [rows[i] for i in order[cut:]]
    return {"train_rows": train_rows, "test_rows": test_rows,
            "train_X": apply_scaler(train_rows, scaler), "train_y": [r["churned"] for r in train_rows],
            "test_X": apply_scaler(test_rows, scaler), "test_y": [r["churned"] for r in test_rows],
            "scaler": scaler}
'''

_SPLIT_REF = '''"""Churn model: validation accuracy is 0.99 but production accuracy is ~0.55. Find the leak.

Edit the functions in this section. Run prints the numbers the grader cares about.
"""

FEATURES = ["usage", "tenure_months", "tickets"]


def fit_scaler(rows):
    """Return (means, stds) per feature, population std (divide by n). A constant column gets std 1.0."""
    cols = list(zip(*[[r[f] for f in FEATURES] for r in rows]))
    means = [sum(c) / len(c) for c in cols]
    stds = [(sum((v - m) ** 2 for v in c) / len(c)) ** 0.5 or 1.0 for c, m in zip(cols, means)]
    return means, stds


def apply_scaler(rows, scaler):
    means, stds = scaler
    return [[(r[f] - m) / s for f, m, s in zip(FEATURES, means, stds)] for r in rows]


def leak_check(train_rows, test_rows):
    """Return the sorted customer_ids present in BOTH train_rows and test_rows."""
    return sorted({r["customer_id"] for r in train_rows} & {r["customer_id"] for r in test_rows})


def prepare(rows, test_fraction=0.25, seed=7):
    """Split `rows` into train/test and standardise the features.

    Must return a dict with: train_rows, test_rows, train_X, train_y, test_X, test_y, scaler.
    """
    customers = sorted({r["customer_id"] for r in rows})
    g = LCG(seed)
    customers = g.shuffle(customers)
    n_test = int(round(len(customers) * test_fraction))
    test_ids = set(customers[:n_test])
    train_rows = [r for r in rows if r["customer_id"] not in test_ids]
    test_rows = [r for r in rows if r["customer_id"] in test_ids]
    scaler = fit_scaler(train_rows)
    return {"train_rows": train_rows, "test_rows": test_rows,
            "train_X": apply_scaler(train_rows, scaler), "train_y": [r["churned"] for r in train_rows],
            "test_X": apply_scaler(test_rows, scaler), "test_y": [r["churned"] for r in test_rows],
            "scaler": scaler}
'''

# The learner file needs an LCG too (prepare() shuffles with it); it lives in the world section of the file.
_SPLIT_DEMO = '''
rows = make_rows()
out = prepare(rows)
shared = leak_check(out["train_rows"], out["test_rows"])
print("customers on both sides of the split:", len(shared))
acc = knn1_accuracy(out["train_X"], out["train_y"], out["test_X"], out["test_y"])
print("1-NN accuracy with YOUR prepare():     %.2f" % acc)
print("1-NN accuracy of the original pipeline: %.2f  <- too good to be true" % leaky_accuracy(rows))
'''

add(dict(
    slug="ml-train-val-split", title="Data leakage: the metric that is too good to be true", category="Fix",
    difficulty="medium", minutes=25, xp=150,
    summary="Find why validation accuracy is 0.99 while production sits near 0.55: the same customers sit on both sides of the split and the scaler saw the test set.",
    symptom="The churn model reports 0.99 validation accuracy and ~0.55 in production.",
    instructions=(
        "Churn data has 6 monthly snapshots per customer. The pipeline splits by ROW and fits the scaler on ALL rows, so "
        "a memorising model sees every test customer during training.\n"
        "Fix solution.py:\n"
        "  prepare(rows, test_fraction=0.25, seed=7): split BY CUSTOMER (all of a customer's rows on one side). Test "
        "customers = round(n_customers * test_fraction), chosen by shuffling the sorted customer ids with LCG(seed). Fit the "
        "scaler on the TRAIN rows only and apply it to both sides. Return train_rows, test_rows, train_X, train_y, test_X, "
        "test_y, scaler. Do not mutate `rows`.\n"
        "  leak_check(train_rows, test_rows): sorted customer_ids that appear in both.\n"
        "Click Run to see the 1-NN accuracy of your pipeline next to the original leaky one, then Check Solution."),
    learner_starter=_SPLIT_STARTER, learner_ref=_SPLIT_REF, world=_SPLIT_WORLD, demo=_SPLIT_DEMO,
    visible=[
        ("no customer is on both sides of the split", '''
            out = prepare(W.make_rows())
            both = {r["customer_id"] for r in out["train_rows"]} & {r["customer_id"] for r in out["test_rows"]}
            assert not both, "customers on both sides: %s" % sorted(both)[:5]
        '''),
        ("leak_check reports the shared customers", '''
            a = [{"customer_id": 4}, {"customer_id": 9}, {"customer_id": 2}]
            b = [{"customer_id": 9}, {"customer_id": 3}, {"customer_id": 2}]
            assert leak_check(a, b) == [2, 9], leak_check(a, b)
        '''),
    ],
    hidden=[
        ("every row lands in exactly one side", '''
            rows = W.make_rows()
            out = prepare(rows)
            assert len(out["train_rows"]) + len(out["test_rows"]) == len(rows)
            assert len(out["train_X"]) == len(out["train_y"]) == len(out["train_rows"])
            assert len(out["test_X"]) == len(out["test_y"]) == len(out["test_rows"])
            keys = [(r["customer_id"], r["month"]) for r in out["train_rows"] + out["test_rows"]]
            assert len(set(keys)) == len(rows), "rows duplicated or dropped"
        '''),
        ("the scaler is fitted on the train rows only", '''
            out = prepare(W.make_rows())
            cols = list(zip(*out["train_X"]))
            for c in cols:
                m = sum(c) / len(c)
                s = (sum((v - m) ** 2 for v in c) / len(c)) ** 0.5
                assert abs(m) < 1e-9 and abs(s - 1) < 1e-9, ("train columns must be standardised on train stats", m, s)
            tcols = list(zip(*out["test_X"]))
            assert any(abs(sum(c) / len(c)) > 1e-6 for c in tcols), "test columns have exactly zero mean: the scaler saw the test set"
        '''),
        ("test customers = round(n * test_fraction)", '''
            rows = W.make_rows()
            for frac, want in ((0.25, 15), (0.5, 30), (0.1, 6)):
                out = prepare(rows, test_fraction=frac)
                got = len({r["customer_id"] for r in out["test_rows"]})
                assert got == want, (frac, got, want)
        '''),
        ("the split is deterministic per seed and changes with the seed", '''
            rows = W.make_rows()
            ids = lambda o: sorted({r["customer_id"] for r in o["test_rows"]})
            assert ids(prepare(rows, seed=7)) == ids(prepare(rows, seed=7))
            assert ids(prepare(rows, seed=7)) != ids(prepare(rows, seed=8)), "seed is ignored"
        '''),
        ("the honest score is no longer inflated", '''
            rows = W.make_rows()
            assert W.leaky_accuracy(rows) > 0.95, "world sanity: the leaky pipeline must look great"
            out = prepare(rows)
            acc = W.knn1_accuracy(out["train_X"], out["train_y"], out["test_X"], out["test_y"])
            assert acc < 0.85, "1-NN accuracy %.2f is still too good: something leaks" % acc
            assert acc > 0.45, "accuracy %.2f is below chance: the features and labels are misaligned" % acc
        '''),
        ("the input rows are not mutated", '''
            import copy
            rows = W.make_rows()
            before = copy.deepcopy(rows)
            prepare(rows)
            assert rows == before, "prepare() changed its input"
        '''),
        ("leak_check on an honest split is empty and on a row split is not", '''
            rows = W.make_rows()
            out = prepare(rows)
            assert leak_check(out["train_rows"], out["test_rows"]) == []
            half = len(rows) // 2
            assert len(leak_check(rows[:half], rows[half:])) > 5
        '''),
    ],
    hints=[
        (0, "Compare the two numbers Run prints. A memorising model (1-NN) cannot score 0.99 on customers it has never seen, so the 0.99 means it HAS seen them."),
        (10, "Ask what a 'row' is here. Six rows belong to one customer and are near-copies. A random row split puts siblings on both sides, which is leakage by identity."),
        (25, "Two separate leaks: (1) the unit of the split must be the customer, not the row; (2) the scaler's mean/std were computed from rows that end up in the test set."),
        (40, "Order matters: split first, then fit_scaler on the TRAIN rows, then apply_scaler to train and test with those same statistics."),
        (60, "Shuffle sorted(customer ids) with LCG(seed), take round(n * test_fraction) as test, filter rows by membership, scale with train stats. leak_check is a set intersection of customer_id values."),
    ],
    explanation=("Leakage is information from outside the training set reaching the model. Here it arrives two ways: identity "
                 "(the same customer in train and test) and statistics (the scaler's mean/std computed on the test rows). Split "
                 "by the unit that will be new in production, then fit every learned transform on the training split only."),
    learn=["Why validation metrics that look too good are evidence of leakage, not of a great model",
           "Group-aware splitting when rows are not independent",
           "Fitting preprocessing on the training split only",
           "Using a memorising model (1-NN) as a leakage detector"],
    limits=["The data is synthetic and the model is a 1-nearest-neighbour stub, so the numbers show the mechanism, not a real churn benchmark.",
            "There is no time-based split here; a real churn model usually also needs one."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 2. overfitting vs underfitting from learning-curve numbers
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_CURVE_WORLD = _LCG + '''
import math

BINS = [1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96]


def _noise(g):
    return sum(g.rand() for _ in range(6)) / 6 - 0.5


def _make(n, seed):
    g = LCG(seed)
    pts = []
    for _ in range(n):
        x = g.rand()
        pts.append((x, 1 if math.sin(6.2832 * 2 * x) + _noise(g) * 4.5 > 0 else 0))
    return pts


def _fit(train, nb):
    counts = [[0, 0] for _ in range(nb)]
    for x, y in train:
        counts[min(int(x * nb), nb - 1)][y] += 1
    return [1 if c[1] > c[0] else 0 for c in counts]


def _acc(model, pts):
    nb = len(model)
    return sum(model[min(int(x * nb), nb - 1)] == y for x, y in pts) / len(pts)


def curve(n_train=120):
    """Piecewise-constant classifier with `n_bins` pieces: more bins = a more flexible model.
    Returns [(n_bins, train_accuracy, validation_accuracy), ...] in increasing complexity."""
    train, val = _make(n_train, 3), _make(120, 4)
    out = []
    for nb in BINS:
        m = _fit(train, nb)
        out.append((nb, round(_acc(m, train), 4), round(_acc(m, val), 4)))
    return out


def size_curve(n_bins, sizes=(20, 40, 60, 80, 100, 120)):
    """Learning curve for ONE model: (sizes, train_scores, val_scores) as the training set grows."""
    val = _make(120, 4)
    tr_s, va_s = [], []
    for n in sizes:
        train = _make(n, 3)
        m = _fit(train, n_bins)
        tr_s.append(round(_acc(m, train), 4))
        va_s.append(round(_acc(m, val), 4))
    return list(sizes), tr_s, va_s
'''

_CURVE_STARTER = '''"""Read learning curves. Fix the three decision helpers so the team stops shipping overfit models.

Run prints the curve and what YOUR helpers conclude about it.
"""

TARGET = 0.70      # a model whose TRAIN score is below this cannot even learn the training set
MAX_GAP = 0.08     # train minus validation above this means the model memorised noise


def diagnose(train, val, target=TARGET, max_gap=MAX_GAP):
    """Return 'underfit', 'overfit' or 'good_fit' for one (train, val) score pair.

    underfit : train < target
    overfit  : train >= target and train - val > max_gap
    good_fit : otherwise
    """
    if val < target:
        return "underfit"
    return "good_fit"


def best_complexity(curve):
    """curve = [(complexity, train, val), ...] in ANY order. Return the complexity with the best VALIDATION score;
    on a tie (within 1e-9) return the simplest (smallest) complexity."""
    return max(curve, key=lambda row: row[1])[0]


def more_data_helps(sizes, train, val, max_gap=MAX_GAP):
    """True only if collecting more training data should raise the validation score:
    the final train-val gap exceeds max_gap AND validation was still rising at the last step (val[-1] > val[-2]).
    Raise ValueError if the three lists differ in length or hold fewer than two points."""
    return val[-1] < train[-1]
'''

_CURVE_REF = '''"""Read learning curves. Fix the three decision helpers so the team stops shipping overfit models.

Run prints the curve and what YOUR helpers conclude about it.
"""

TARGET = 0.70      # a model whose TRAIN score is below this cannot even learn the training set
MAX_GAP = 0.08     # train minus validation above this means the model memorised noise


def diagnose(train, val, target=TARGET, max_gap=MAX_GAP):
    """Return 'underfit', 'overfit' or 'good_fit' for one (train, val) score pair.

    underfit : train < target
    overfit  : train >= target and train - val > max_gap
    good_fit : otherwise
    """
    if train < target:
        return "underfit"
    if train - val > max_gap:
        return "overfit"
    return "good_fit"


def best_complexity(curve):
    """curve = [(complexity, train, val), ...] in ANY order. Return the complexity with the best VALIDATION score;
    on a tie (within 1e-9) return the simplest (smallest) complexity."""
    best = None
    for c, _tr, va in sorted(curve, key=lambda row: row[0]):
        if best is None or va > best[1] + 1e-9:
            best = (c, va)
    return best[0]


def more_data_helps(sizes, train, val, max_gap=MAX_GAP):
    """True only if collecting more training data should raise the validation score:
    the final train-val gap exceeds max_gap AND validation was still rising at the last step (val[-1] > val[-2]).
    Raise ValueError if the three lists differ in length or hold fewer than two points."""
    if not (len(sizes) == len(train) == len(val)) or len(val) < 2:
        raise ValueError("need three equal-length lists with at least two points")
    return (train[-1] - val[-1]) > max_gap and val[-1] > val[-2]
'''

_CURVE_DEMO = '''
rows = curve()
print("bins  train   val   verdict")
for nb, tr, va in rows:
    print("%4d  %.3f  %.3f  %s" % (nb, tr, va, diagnose(tr, va)))
print("you would ship n_bins =", best_complexity(rows))
sizes, tr, va = size_curve(48)
print("n_bins=48 learning curve, more data helps?", more_data_helps(sizes, tr, va))
'''

add(dict(
    slug="ml-overfit-underfit", title="Overfitting vs underfitting from learning-curve numbers", category="Fix",
    difficulty="medium", minutes=25, xp=150,
    summary="Turn train/validation scores into the right call: underfit, overfit or good fit, which complexity to ship, and whether more data would help.",
    symptom="The team picks the model with the best training score and 'fixes' every weak result by adding capacity.",
    instructions=(
        "A piecewise-constant classifier is swept over 13 complexities (number of bins). The helpers in solution.py turn "
        "the score pairs into decisions:\n"
        "  diagnose(train, val): underfit if train < TARGET; overfit if train >= TARGET and train - val > MAX_GAP; else good_fit. "
        "(Underfit is judged on the TRAIN score: a low validation score alone is not proof the model is too simple.)\n"
        "  best_complexity(curve): choose by VALIDATION score, never train; ties go to the simplest model; input order is arbitrary.\n"
        "  more_data_helps(sizes, train, val): True only when the final gap is above MAX_GAP and validation is still rising.\n"
        "Run to see the curve and your verdicts, then Check Solution."),
    learner_starter=_CURVE_STARTER, learner_ref=_CURVE_REF, world=_CURVE_WORLD, demo=_CURVE_DEMO,
    visible=[
        ("a high train score with a low validation score is overfit", '''
            assert diagnose(0.95, 0.60) == "overfit", diagnose(0.95, 0.60)
        '''),
        ("the simplest model wins a validation tie", '''
            assert best_complexity([(8, 0.9, 0.8), (4, 0.7, 0.8), (16, 0.99, 0.7)]) == 4
        '''),
    ],
    hidden=[
        ("a low train score is underfit even when val equals train", '''
            assert diagnose(0.55, 0.54) == "underfit"
            assert diagnose(0.60, 0.62) == "underfit"
        '''),
        ("a small gap above the target is a good fit", '''
            assert diagnose(0.85, 0.80) == "good_fit"
            assert diagnose(0.70, 0.70) == "good_fit"
            assert diagnose(0.78, 0.71) == "good_fit"
        '''),
        ("every point of the real curve gets the verdict the rule gives", '''
            for nb, tr, va in W.curve():
                want = "underfit" if tr < 0.70 else ("overfit" if tr - va > 0.08 else "good_fit")
                assert diagnose(tr, va) == want, (nb, tr, va, diagnose(tr, va), want)
            assert {diagnose(tr, va) for _, tr, va in W.curve()} == {"underfit", "overfit", "good_fit"}
        '''),
        ("best_complexity maximises validation, not train", '''
            rows = W.curve()
            best_val = max(v for _, _, v in rows)
            want = min(c for c, _, v in rows if abs(v - best_val) < 1e-9)
            assert best_complexity(rows) == want, (best_complexity(rows), want)
            assert best_complexity(list(reversed(rows))) == want, "result depends on input order"
            assert best_complexity(rows) != max(rows, key=lambda r: r[1])[0]
        '''),
        ("best_complexity handles a single point and does not mutate", '''
            assert best_complexity([(5, 0.9, 0.9)]) == 5
            rows = [(8, 0.9, 0.8), (4, 0.7, 0.8)]
            copy = list(rows)
            best_complexity(rows)
            assert rows == copy
        '''),
        ("more_data_helps: overfit and still improving", '''
            assert more_data_helps([20, 40, 60], [1.0, 0.98, 0.97], [0.60, 0.66, 0.72]) is True
        '''),
        ("more_data_helps: plateau, underfit or converged curves say no", '''
            assert more_data_helps([20, 40, 60], [0.60, 0.58, 0.57], [0.52, 0.56, 0.57]) is False   # small gap
            assert more_data_helps([20, 40, 60], [0.99, 0.99, 0.99], [0.70, 0.74, 0.74]) is False   # val flat at the end
            assert more_data_helps([20, 40, 60], [0.99, 0.99, 0.99], [0.75, 0.73, 0.71]) is False   # val falling
        '''),
        ("more_data_helps validates its input", '''
            for args in (([1], [1.0], [0.5]), ([1, 2], [1.0], [0.5, 0.6]), ([], [], [])):
                try:
                    more_data_helps(*args)
                except ValueError:
                    continue
                raise AssertionError("expected ValueError for %r" % (args,))
        '''),
    ],
    hints=[
        (0, "Run and read the table before changing code. Where do train and validation move together, and where do they pull apart?"),
        (10, "Underfit and overfit are different failures with different cures. Underfit: the model cannot fit even the data it is trained on. Overfit: it fits the training set far better than data it has not seen."),
        (25, "diagnose() currently looks only at validation. Ask what each of the two scores alone can and cannot tell you; the diagnosis needs the TRAIN score first, then the gap."),
        (40, "best_complexity must rank by the validation column, not train. For the tie rule, sort by complexity first and only replace the current best when val is better by more than 1e-9."),
        (60, "diagnose: train < target -> underfit; elif train - val > max_gap -> overfit; else good_fit. more_data_helps: validate lengths, then (train[-1]-val[-1]) > max_gap and val[-1] > val[-2]."),
    ],
    explanation=("Training score alone cannot choose a model: it rises with capacity forever. Validation score is the "
                 "estimate of generalisation, so complexity is chosen on it, simplest first on ties. Underfit is a train-score "
                 "problem (add capacity or features); overfit is a gap problem (regularise, simplify, or add data if the "
                 "validation curve is still climbing)."),
    learn=["Reading train and validation scores together", "Selecting model complexity on validation, simplest first",
           "When more data helps and when it does not", "Why an underfit verdict needs the train score"],
    limits=["One synthetic 1-D problem and one train/validation split; a real study would use cross-validation.",
            "The thresholds (0.70 and 0.08) are teaching values, not universal constants."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 3. class imbalance and the right metric
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_IMB_WORLD = _LCG + '''
def make_scored():
    """1000 card transactions, exactly 20 fraud (2%). `scores` are a stub model's fraud probabilities: calibrated on a
    balanced training set, so on real traffic the genuinely fraudulent ones rarely cross 0.5."""
    y = [1 if i % 50 == 7 else 0 for i in range(1000)]
    g = LCG(5)
    scores = []
    for label in y:
        if label:
            scores.append(round(0.12 + 0.4 * g.rand(), 4))
        elif g.rand() > 0.04:
            scores.append(round(0.3 * g.rand() ** 2.2, 4))
        else:
            scores.append(round(0.2 + 0.25 * g.rand(), 4))
    return y, scores


def f1_at(y, scores, thr):
    tp = sum(1 for a, s in zip(y, scores) if a == 1 and s >= thr)
    fp = sum(1 for a, s in zip(y, scores) if a == 0 and s >= thr)
    fn = sum(y) - tp
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return 2 * p * r / (p + r) if p + r else 0.0
'''

_IMB_STARTER = '''"""Fraud model: 98% accurate, catches nothing. Fix the metrics and the decision threshold.

Positive class = fraud = 1. Predictions are 1 when score >= threshold.
"""


def confusion(y_true, y_pred):
    """Return (tp, fp, fn, tn) counting class 1 as the positive class."""
    tp = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 1)
    fp = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 1)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 0)
    tn = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 0)
    return tp, fp, fn, tn


def precision_recall_f1(y_true, y_pred):
    """Return (precision, recall, f1) for class 1. When a denominator is zero the value is 0.0 (never raise)."""
    tp, fp, fn, tn = confusion(y_true, y_pred)
    accuracy = (tp + tn) / len(y_true)
    return accuracy, accuracy, accuracy


def best_threshold(scores, y_true):
    """Return the score threshold (one of the observed scores) that maximises F1 for class 1 when
    prediction = score >= threshold."""
    return 0.5


def class_weights(y):
    """'Balanced' weights {0: w0, 1: w1} with w_c = n_samples / (2 * count_c). Raise ValueError if a class is missing."""
    return {0: 1.0, 1: 1.0}
'''

_IMB_REF = '''"""Fraud model: 98% accurate, catches nothing. Fix the metrics and the decision threshold.

Positive class = fraud = 1. Predictions are 1 when score >= threshold.
"""


def confusion(y_true, y_pred):
    """Return (tp, fp, fn, tn) counting class 1 as the positive class."""
    tp = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 1)
    fp = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 1)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 0)
    tn = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 0)
    return tp, fp, fn, tn


def precision_recall_f1(y_true, y_pred):
    """Return (precision, recall, f1) for class 1. When a denominator is zero the value is 0.0 (never raise)."""
    tp, fp, fn, tn = confusion(y_true, y_pred)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def best_threshold(scores, y_true):
    """Return the score threshold (one of the observed scores) that maximises F1 for class 1 when
    prediction = score >= threshold."""
    best_t, best_f1 = None, -1.0
    for t in sorted(set(scores)):
        preds = [1 if s >= t else 0 for s in scores]
        f1 = precision_recall_f1(y_true, preds)[2]
        if f1 > best_f1 + 1e-12:
            best_t, best_f1 = t, f1
    return best_t


def class_weights(y):
    """'Balanced' weights {0: w0, 1: w1} with w_c = n_samples / (2 * count_c). Raise ValueError if a class is missing."""
    n1 = sum(1 for v in y if v == 1)
    n0 = len(y) - n1
    if n0 == 0 or n1 == 0:
        raise ValueError("both classes are required")
    return {0: len(y) / (2 * n0), 1: len(y) / (2 * n1)}
'''

_IMB_DEMO = '''
y, scores = make_scored()
preds = [1 if s >= 0.5 else 0 for s in scores]
print("fraud rate: %.1f%%" % (100 * sum(y) / len(y)))
print("accuracy at threshold 0.5: %.3f" % (sum(1 for a, b in zip(y, preds) if a == b) / len(y)))
print("precision/recall/f1 at 0.5:", tuple(round(v, 3) for v in precision_recall_f1(y, preds)))
t = best_threshold(scores, y)
print("best threshold:", t, "-> f1 %.3f" % f1_at(y, scores, t))
print("class weights:", class_weights(y))
'''

add(dict(
    slug="ml-class-imbalance", title="Class imbalance: the model is 98% accurate and catches nothing", category="Fix",
    difficulty="medium", minutes=20, xp=150,
    summary="Replace accuracy with precision, recall and F1 for the rare class, then choose the decision threshold and class weights that actually catch fraud.",
    symptom="Fraud recall is 0 even though dashboards show 98% accuracy.",
    instructions=(
        "Only 2% of transactions are fraud, so a model that always answers 'not fraud' is 98% accurate and useless. The "
        "metric helpers in solution.py report accuracy where precision/recall/F1 belong, and the decision threshold is stuck "
        "at 0.5 although this model's fraud scores rarely reach it.\n"
        "Fix solution.py:\n"
        "  precision_recall_f1(y_true, y_pred): class 1 is positive; a zero denominator gives 0.0, never an exception.\n"
        "  best_threshold(scores, y_true): the observed score that maximises F1 (prediction = score >= threshold).\n"
        "  class_weights(y): balanced weights n / (2 * count_c); ValueError when a class is missing.\n"
        "Run shows the accuracy trap, then Check Solution."),
    learner_starter=_IMB_STARTER, learner_ref=_IMB_REF, world=_IMB_WORLD, demo=_IMB_DEMO,
    visible=[
        ("precision, recall and F1 on a tiny example", '''
            p, r, f = precision_recall_f1([1, 1, 0, 0, 0, 0], [1, 0, 1, 0, 0, 0])
            assert abs(p - 0.5) < 1e-9 and abs(r - 0.5) < 1e-9 and abs(f - 0.5) < 1e-9, (p, r, f)
        '''),
        ("class_weights balances the classes", '''
            w = class_weights([0] * 8 + [1] * 2)
            assert abs(w[0] - 0.625) < 1e-9 and abs(w[1] - 2.5) < 1e-9, w
        '''),
    ],
    hidden=[
        ("an always-negative model has 98% accuracy and F1 of exactly 0", '''
            y, _ = W.make_scored()
            p, r, f = precision_recall_f1(y, [0] * len(y))
            assert (p, r, f) == (0.0, 0.0, 0.0), (p, r, f)
            acc = sum(1 for a in y if a == 0) / len(y)
            assert acc == 0.98
        '''),
        ("precision and recall are not mixed up", '''
            p, r, f = precision_recall_f1([1, 1, 1, 1, 0, 0], [1, 1, 0, 0, 0, 0])
            assert abs(p - 1.0) < 1e-9 and abs(r - 0.5) < 1e-9, (p, r)
            p, r, f = precision_recall_f1([1, 0, 0, 0], [1, 1, 1, 0])
            assert abs(p - 1 / 3) < 1e-9 and abs(r - 1.0) < 1e-9, (p, r)
            assert abs(f - 0.5) < 1e-9, f
        '''),
        ("zero denominators give 0.0 instead of raising", '''
            assert precision_recall_f1([0, 0, 0], [0, 0, 0]) == (0.0, 0.0, 0.0)
            assert precision_recall_f1([0, 0, 0], [1, 0, 0]) == (0.0, 0.0, 0.0)
            assert precision_recall_f1([1, 1], [0, 0]) == (0.0, 0.0, 0.0)
        '''),
        ("the fixed 0.5 threshold catches nothing on this model", '''
            y, s = W.make_scored()
            preds = [1 if v >= 0.5 else 0 for v in s]
            assert precision_recall_f1(y, preds)[1] == 0.0
        '''),
        ("best_threshold reaches the best achievable F1", '''
            y, s = W.make_scored()
            t = best_threshold(s, y)
            assert t in set(s), "the threshold must be one of the observed scores"
            best = max(W.f1_at(y, s, c) for c in set(s))
            got = W.f1_at(y, s, t)
            assert abs(got - best) < 1e-9, (got, best)
            assert got > 0.4, got
            assert t < 0.5
        '''),
        ("best_threshold works on a different dataset and on perfect scores", '''
            y = [0, 0, 1, 1, 0, 1]
            s = [0.1, 0.2, 0.8, 0.9, 0.3, 0.7]
            t = best_threshold(s, y)
            assert W.f1_at(y, s, t) == 1.0, t
            y2, s2 = W.make_scored()
            y2, s2 = y2[::-1], s2[::-1]
            t2 = best_threshold(s2, y2)
            assert abs(W.f1_at(y2, s2, t2) - max(W.f1_at(y2, s2, c) for c in set(s2))) < 1e-9
        '''),
        ("class_weights follows n / (2 * count) and rejects a missing class", '''
            w = class_weights([0] * 980 + [1] * 20)
            assert abs(w[1] - 25.0) < 1e-9 and abs(w[0] - 1000 / 1960) < 1e-9, w
            assert abs(w[0] * 980 - w[1] * 20) < 1e-9, "weighted class totals must be equal"
            for bad in ([0, 0, 0], [1, 1], []):
                try:
                    class_weights(bad)
                except ValueError:
                    continue
                raise AssertionError("expected ValueError for %r" % (bad,))
        '''),
    ],
    hints=[
        (0, "Run it. The accuracy line looks excellent and the recall line is 0. Hold both facts in your head: what does accuracy reward when 98% of rows are one class?"),
        (10, "For a rare positive class the questions are: of the alarms we raised, how many were real (precision), and of the real ones, how many did we catch (recall)? F1 is their harmonic mean."),
        (25, "precision_recall_f1 returns accuracy three times. Build precision = tp / (tp + fp) and recall = tp / (tp + fn) from confusion(), guarding each division."),
        (40, "A threshold is a decision, not a constant: sweep the distinct observed scores, compute F1 for each, keep the best. Compare that F1 with the F1 at 0.5."),
        (60, "best_threshold: for t in sorted(set(scores)): preds = [s >= t]; keep the t with the highest F1. class_weights: n / (2 * count_c), raising ValueError if either count is 0."),
    ],
    explanation=("Accuracy rewards the majority class, so on 2% fraud a constant 'no' scores 0.98. Report precision, recall and F1 "
                 "for the class you care about, and treat the decision threshold as a tunable parameter selected on validation "
                 "data. Class weights are the training-time counterpart of the same idea."),
    learn=["The accuracy paradox on imbalanced data", "Precision, recall and F1 from a confusion matrix",
           "Choosing a decision threshold by the metric that matters", "Balanced class weights"],
    limits=["Scores come from a synthetic stub model; real model calibration is messier.",
            "The threshold is chosen on the same scores it is evaluated on; in practice choose it on validation data and report on a held-out test set."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 4. feature scaling / encoding bug (train-serve skew)
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_FEAT_WORLD = _LCG + '''
import math

NUMERIC = ["age", "income"]
CATEGORICAL = {"plan": ["enterprise", "free", "pro", "team"], "region": ["apac", "eu", "us"]}


def train_rows():
    g = LCG(21)
    rows = []
    for i in range(200):
        rows.append({"age": 18 + int(g.rand() * 50), "income": round(20000 + g.rand() * 140000),
                     "plan": ["free", "pro", "team", "enterprise"][int(g.rand() * 4)],
                     "region": ["us", "eu", "apac"][int(g.rand() * 3)]})
    return rows


def serving_rows():
    return [
        {"age": 41, "income": 88000, "plan": "pro", "region": "eu"},
        {"age": 29, "income": 31000, "plan": "free", "region": "us"},
        {"age": 55, "income": 150000, "plan": "enterprise", "region": "apac"},
        {"age": 33, "income": None, "plan": "team", "region": "us"},          # missing income
        {"age": 47, "income": 64000, "plan": "starter", "region": "eu"},      # plan never seen in training
    ]


def expected_vectors(train, rows):
    """The feature layout the deployed model was trained on."""
    stats = {}
    for c in NUMERIC:
        vals = [r[c] for r in train]
        m = sum(vals) / len(vals)
        s = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
        stats[c] = (m, s)
    out = []
    for r in rows:
        vec = []
        for c in NUMERIC:
            m, s = stats[c]
            v = r[c] if r[c] is not None else m
            vec.append((v - m) / s if s else 0.0)
        for c, cats in sorted(CATEGORICAL.items()):
            vec.extend(1.0 if r[c] == k else 0.0 for k in cats)
        out.append(vec)
    return out


WEIGHTS = [0.9, 0.6, 1.2, -0.8, 0.3, 0.1, 0.5, -0.4, 0.2]   # the trained model: one weight per column above


def model_score(vec):
    z = sum(w * x for w, x in zip(WEIGHTS, vec)) - 0.2
    return 1 / (1 + math.exp(-z))
'''

_FEAT_STARTER = '''"""The model scores differently online than it did offline. Fix the preprocessing pipeline.

The deployed model expects this layout, in this order:
  [age_z, income_z, plan=enterprise, plan=free, plan=pro, plan=team, region=apac, region=eu, region=us]
where *_z is (value - train_mean) / train_std (population std) and the one-hot columns are alphabetical.
"""

NUMERIC = ["age", "income"]
CATEGORICAL = {"plan": ["enterprise", "free", "pro", "team"], "region": ["apac", "eu", "us"]}


def fit_pipeline(train_rows):
    """Learn everything transform() needs from the TRAINING rows and return it."""
    return {}


def transform(pipe, rows):
    """Return one feature vector per row, in the layout above.

    - numeric columns: standardise with the TRAINING mean and std; a missing value (None) becomes the training mean
      (so it standardises to 0.0); a zero std gives 0.0.
    - categorical columns: one-hot over the categories seen in TRAINING, alphabetical; an unseen category is all zeros.
    """
    stats = {}
    for c in NUMERIC:
        vals = [r[c] for r in rows if r[c] is not None]
        m = sum(vals) / len(vals)
        s = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
        stats[c] = (m, s or 1.0)
    cats = {c: sorted({r[c] for r in rows}) for c in CATEGORICAL}
    out = []
    for r in rows:
        vec = []
        for c in NUMERIC:
            m, s = stats[c]
            vec.append(((r[c] if r[c] is not None else m) - m) / s)
        for c in sorted(CATEGORICAL):
            vec.extend(1.0 if r[c] == k else 0.0 for k in cats[c])
        out.append(vec)
    return out
'''

_FEAT_REF = '''"""The model scores differently online than it did offline. Fix the preprocessing pipeline.

The deployed model expects this layout, in this order:
  [age_z, income_z, plan=enterprise, plan=free, plan=pro, plan=team, region=apac, region=eu, region=us]
where *_z is (value - train_mean) / train_std (population std) and the one-hot columns are alphabetical.
"""

NUMERIC = ["age", "income"]
CATEGORICAL = {"plan": ["enterprise", "free", "pro", "team"], "region": ["apac", "eu", "us"]}


def fit_pipeline(train_rows):
    """Learn everything transform() needs from the TRAINING rows and return it."""
    stats = {}
    for c in NUMERIC:
        vals = [r[c] for r in train_rows if r[c] is not None]
        m = sum(vals) / len(vals)
        s = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
        stats[c] = (m, s)
    cats = {c: sorted({r[c] for r in train_rows}) for c in CATEGORICAL}
    return {"stats": stats, "cats": cats}


def transform(pipe, rows):
    """Return one feature vector per row, in the layout above.

    - numeric columns: standardise with the TRAINING mean and std; a missing value (None) becomes the training mean
      (so it standardises to 0.0); a zero std gives 0.0.
    - categorical columns: one-hot over the categories seen in TRAINING, alphabetical; an unseen category is all zeros.
    """
    out = []
    for r in rows:
        vec = []
        for c in NUMERIC:
            m, s = pipe["stats"][c]
            v = r[c] if r[c] is not None else m
            vec.append((v - m) / s if s else 0.0)
        for c in sorted(CATEGORICAL):
            vec.extend(1.0 if r[c] == k else 0.0 for k in pipe["cats"][c])
        out.append(vec)
    return out
'''

_FEAT_DEMO = '''
train, serve = train_rows(), serving_rows()
pipe = fit_pipeline(train)
batch = transform(pipe, serve)
print("row | offline-style batch score | online single-row score | what the model was trained on")
want = expected_vectors(train, serve)
for i, row in enumerate(serve):
    try:
        online = "%.3f" % model_score(transform(pipe, [row])[0])
    except Exception as exc:
        online = "crashed: " + type(exc).__name__
    print(i, "%.3f" % model_score(batch[i]), "      " + online, "      %.3f" % model_score(want[i]))
'''

add(dict(
    slug="ml-feature-scale", title="Scaling and encoding bug: the model disagrees with itself online", category="Fix",
    difficulty="medium", minutes=25, xp=150,
    summary="Fix a preprocessing pipeline that re-fits its statistics on whatever batch it is given, so the same customer scores differently online than offline.",
    symptom="Offline evaluation was fine; online, single-customer requests score differently from the same customer in a batch job.",
    instructions=(
        "transform() re-computes means, standard deviations and category lists from the batch it receives. In a one-row "
        "online request the std is 0 and the category list has one entry, so every column shifts; an unseen plan name can "
        "never be represented; the column order depends on which categories happen to be present.\n"
        "Fix solution.py so that fit_pipeline(train_rows) learns the statistics and category lists once, and "
        "transform(pipe, rows) only applies them. Rules are in the docstrings: population std, alphabetical one-hot over "
        "TRAINING categories, unseen category = all zeros, missing number = training mean, zero std = 0.0.\n"
        "Run prints batch vs single-row scores next to the offline truth, then Check Solution."),
    learner_starter=_FEAT_STARTER, learner_ref=_FEAT_REF, world=_FEAT_WORLD, demo=_FEAT_DEMO,
    visible=[
        ("the layout and standardisation match the training pipeline", '''
            train, serve = W.train_rows(), W.serving_rows()
            got = transform(fit_pipeline(train), serve[:3])
            want = W.expected_vectors(train, serve[:3])
            for g, w in zip(got, want):
                assert len(g) == len(w) == 9, (len(g), len(w))
                assert all(abs(a - b) < 1e-9 for a, b in zip(g, w)), (g, w)
        '''),
        ("a single online row equals the same row in a batch", '''
            train, serve = W.train_rows(), W.serving_rows()
            pipe = fit_pipeline(train)
            batch = transform(pipe, serve)
            for i, row in enumerate(serve):
                one = transform(pipe, [row])[0]
                assert all(abs(a - b) < 1e-9 for a, b in zip(one, batch[i])), (i, one, batch[i])
        '''),
    ],
    hidden=[
        ("an unseen category is all zeros and keeps the layout", '''
            train, serve = W.train_rows(), W.serving_rows()
            vec = transform(fit_pipeline(train), [serve[4]])[0]
            assert len(vec) == 9
            assert vec[2:6] == [0.0, 0.0, 0.0, 0.0], vec[2:6]
            assert vec[6:9] == [0.0, 1.0, 0.0], vec[6:9]
        '''),
        ("a missing numeric value becomes the training mean (z = 0)", '''
            train, serve = W.train_rows(), W.serving_rows()
            vec = transform(fit_pipeline(train), [serve[3]])[0]
            assert abs(vec[1]) < 1e-9, vec[1]
        '''),
        ("every serving row reproduces the offline vectors exactly", '''
            train, serve = W.train_rows(), W.serving_rows()
            got = transform(fit_pipeline(train), serve)
            want = W.expected_vectors(train, serve)
            for g, w in zip(got, want):
                assert all(abs(a - b) < 1e-9 for a, b in zip(g, w)), (g, w)
        '''),
        ("model predictions online equal the offline predictions", '''
            train, serve = W.train_rows(), W.serving_rows()
            pipe = fit_pipeline(train)
            want = [W.model_score(v) for v in W.expected_vectors(train, serve)]
            for row, w in zip(serve, want):
                got = W.model_score(transform(pipe, [row])[0])
                assert abs(got - w) < 1e-9, (row, got, w)
        '''),
        ("statistics come from the training data, not from the rows being transformed", '''
            train = W.train_rows()
            pipe = fit_pipeline(train)
            shifted = [{"age": 90, "income": 500000, "plan": "pro", "region": "us"}] * 3
            vec = transform(pipe, shifted)
            assert all(abs(v[0] - vec[0][0]) < 1e-12 for v in vec)
            assert vec[0][0] > 3.0, "age 90 must be far above the training mean, not standardised against itself"
        '''),
        ("a constant training column standardises to 0.0 without dividing by zero", '''
            train = [{"age": 30, "income": 100.0 + i, "plan": "pro", "region": "us"} for i in range(10)]
            pipe = fit_pipeline(train)
            vec = transform(pipe, [{"age": 55, "income": 104.5, "plan": "pro", "region": "us"}])[0]
            assert vec[0] == 0.0, vec[0]
            assert abs(vec[1]) < 1e-9, vec[1]
        '''),
        ("transform does not mutate the rows or the pipeline", '''
            import copy
            train, serve = W.train_rows(), W.serving_rows()
            pipe = fit_pipeline(train)
            snap_pipe, snap_rows = copy.deepcopy(pipe), copy.deepcopy(serve)
            transform(pipe, serve)
            assert pipe == snap_pipe and serve == snap_rows
        '''),
    ],
    hints=[
        (0, "Run it and compare the three score columns. Which row is wrong, and is it wrong in the batch, online, or both?"),
        (10, "Ask what each statistic should be computed FROM. The model was trained against one fixed set of numbers; serving must reproduce them, whatever batch arrives."),
        (25, "Look at what transform() does with `rows`: it derives mean, std and category lists from them. That is fitting, and fitting belongs in fit_pipeline() on the training rows."),
        (40, "Store {column: (mean, std)} and {column: sorted categories} in the object fit_pipeline() returns; transform() reads them and never recomputes."),
        (60, "Numeric: (v - mean) / std if std else 0.0, with None replaced by mean first. Categorical: for k in pipe['cats'][c], 1.0 if row[c] == k else 0.0, columns in alphabetical order."),
    ],
    explanation=("Any statistic or vocabulary a model depends on is part of the model. Compute it once on the training data, "
                 "store it with the model and apply it unchanged at serving time. Re-fitting on the request batch gives results "
                 "that depend on who else is in the batch, and makes single-row traffic meaningless."),
    learn=["Train-serve skew from re-fitting preprocessing", "Fit/transform separation",
           "One-hot layout stability and unseen categories", "Missing values and zero-variance columns"],
    limits=["The 'model' is a fixed set of logistic weights, not a trained estimator.",
            "Real pipelines also version the preprocessing artefacts alongside the model."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 5. a failing training run: NaN loss
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_NAN_WORLD = _LCG + '''
import math

FEATS = ["age", "income", "visits"]


def make_raw():
    """300 customers; 8 rows are corrupt (None / NaN / inf / 'n/a' in a feature, or a label that is not 0 or 1)."""
    g = LCG(31)
    rows = []
    for i in range(300):
        age, income, visits = 18 + g.rand() * 52, 20000 + g.rand() * 140000, g.rand() * 50
        z = 2.2 * (age - 44) / 15 + 1.6 * (income - 90000) / 40000 + 1.2 * (visits - 25) / 14 + (g.rand() - 0.5) * 3
        rows.append({"id": i, "age": round(age, 2), "income": round(income, 2), "visits": round(visits, 2),
                     "bought": 1 if z > 0 else 0})
    for i, bad in ((11, None), (29, float("nan")), (64, float("inf")), (90, "n/a"), (133, float("-inf")),
                   (170, None), (222, float("nan"))):
        rows[i]["income" if i % 2 else "age"] = bad
    rows[250]["bought"] = 2
    return rows


def _sigmoid(z):
    try:
        return 1.0 / (1.0 + math.exp(-z))
    except OverflowError:
        return float("nan")          # what a naive framework kernel does when exp() overflows


def train(rows, config):
    """Full-batch logistic regression by gradient descent. config = {lr, epochs (1..500), eps}; `eps` clips the
    predicted probability into [eps, 1 - eps] before the log. Returns {w, b, loss_history}."""
    lr, epochs, eps = float(config["lr"]), int(config["epochs"]), float(config["eps"])
    if not 1 <= epochs <= 500:
        raise ValueError("epochs must be between 1 and 500")
    w, b = [0.0] * len(FEATS), 0.0
    history = []
    n = len(rows)
    for _ in range(epochs):
        gw, gb, loss = [0.0] * len(FEATS), 0.0, 0.0
        for r in rows:
            x = [r[f] for f in FEATS]
            p = _sigmoid(sum(wi * xi for wi, xi in zip(w, x)) + b)
            q = min(max(p, eps), 1 - eps)
            try:
                loss += -(r["bought"] * math.log(q) + (1 - r["bought"]) * math.log(1 - q))
            except ValueError:
                loss += float("inf")
            err = p - r["bought"]
            for j in range(len(FEATS)):
                gw[j] += err * x[j]
            gb += err
        history.append(loss / n)
        w = [wi - lr * gj / n for wi, gj in zip(w, gw)]
        b -= lr * gb / n
    return {"w": w, "b": b, "loss_history": history}


def accuracy(model, rows):
    hits = 0
    for r in rows:
        p = _sigmoid(sum(wi * r[f] for wi, f in zip(model["w"], FEATS)) + model["b"])
        hits += (1 if p >= 0.5 else 0) == r["bought"]
    return hits / len(rows)
'''

_NAN_STARTER = '''"""Nightly training run reports loss=nan from epoch 3. Make it train.

Three things are wrong and you have to find all of them: look at the data, at the feature scales and at the config.
"""
import math

FEATS = ["age", "income", "visits"]


def clean_rows(rows):
    """Return a NEW list with every row that is usable for training, in the original order: all three features are
    finite numbers (not None, NaN, inf or text) and the label `bought` is 0 or 1. Do not modify the input."""
    return list(rows)


def scale_features(rows):
    """Return NEW row dicts with the three features standardised ((v - mean) / std, population std; a constant column
    becomes 0.0) using the statistics of `rows`. `id` and `bought` are copied unchanged. Do not modify the input."""
    return [dict(r) for r in rows]


def make_config():
    """Training hyper-parameters: lr (learning rate), epochs (1..500) and eps (probability clip for log())."""
    return {"lr": 30.0, "epochs": 200, "eps": 0.0}
'''

_NAN_REF = '''"""Nightly training run reports loss=nan from epoch 3. Make it train.

Three things are wrong and you have to find all of them: look at the data, at the feature scales and at the config.
"""
import math

FEATS = ["age", "income", "visits"]


def clean_rows(rows):
    """Return a NEW list with every row that is usable for training, in the original order: all three features are
    finite numbers (not None, NaN, inf or text) and the label `bought` is 0 or 1. Do not modify the input."""
    good = []
    for r in rows:
        ok = r.get("bought") in (0, 1) and not isinstance(r.get("bought"), bool)
        for f in FEATS:
            v = r.get(f)
            ok = ok and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        if ok:
            good.append(r)
    return good


def scale_features(rows):
    """Return NEW row dicts with the three features standardised ((v - mean) / std, population std; a constant column
    becomes 0.0) using the statistics of `rows`. `id` and `bought` are copied unchanged. Do not modify the input."""
    out = [dict(r) for r in rows]
    for f in FEATS:
        vals = [r[f] for r in rows]
        mean = sum(vals) / len(vals)
        std = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
        for r in out:
            r[f] = (r[f] - mean) / std if std else 0.0
    return out


def make_config():
    """Training hyper-parameters: lr (learning rate), epochs (1..500) and eps (probability clip for log())."""
    return {"lr": 0.5, "epochs": 150, "eps": 1e-12}
'''

_NAN_DEMO = '''
raw = make_raw()
for label, rows in (("raw data", raw), ("your cleaned + scaled data", scale_features(clean_rows(raw)))):
    try:
        h = train(rows, make_config())["loss_history"]
        print("%-28s epochs=%d first=%s last=%s" % (label, len(h), round(h[0], 4), round(h[-1], 4)))
    except Exception as exc:
        print("%-28s crashed: %s" % (label, exc))
'''

add(dict(
    slug="ml-nan-loss", title="A training run that diverges to NaN", category="Fix",
    difficulty="hard", minutes=30, xp=200,
    summary="Debug a logistic-regression run whose loss turns to NaN: corrupt rows, features on wildly different scales, an oversized learning rate and a log(0) with no clipping.",
    symptom="Nightly training logs loss=nan from epoch 3 and the model never leaves its initial weights.",
    instructions=(
        "The trainer (in the lab world below) is fine. The inputs to it are not. Find every cause and fix it in solution.py:\n"
        "  clean_rows(rows): keep only rows whose three features are finite numbers and whose label is 0 or 1 (original order; "
        "new list; no mutation). 8 of the 300 rows are corrupt.\n"
        "  scale_features(rows): standardise the features (population std; constant column -> 0.0) into NEW row dicts.\n"
        "  make_config(): a learning rate that converges, epochs in 1..500 and an eps that keeps log() finite.\n"
        "Success = every epoch's loss is finite, the loss falls clearly, and the trained model is accurate. Run shows both "
        "runs; Check Solution grades them."),
    learner_starter=_NAN_STARTER, learner_ref=_NAN_REF, world=_NAN_WORLD, demo=_NAN_DEMO,
    visible=[
        ("clean_rows removes the corrupt rows and keeps the rest", '''
            raw = W.make_raw()
            kept = clean_rows(raw)
            assert len(kept) == 292, len(kept)
        '''),
        ("training on your pipeline gives a finite loss", '''
            import math
            rows = scale_features(clean_rows(W.make_raw()))
            h = W.train(rows, make_config())["loss_history"]
            assert all(math.isfinite(v) for v in h), "loss went non-finite at epoch %d" % next(i for i, v in enumerate(h) if not math.isfinite(v))
        '''),
    ],
    hidden=[
        ("exactly the valid rows survive, in order, without mutating the input", '''
            import copy, math
            raw = W.make_raw()
            snap = copy.deepcopy(raw)
            kept = clean_rows(raw)
            ok = [r for r in raw if r["bought"] in (0, 1) and all(isinstance(r[f], float) and math.isfinite(r[f]) for f in W.FEATS)]
            assert [r["id"] for r in kept] == [r["id"] for r in ok], "wrong rows kept"
            assert len(raw) == len(snap) == 300, "input list was modified"
            assert math.isnan(raw[29]["income"]) and raw[11]["income"] is None, "input rows were modified"
        '''),
        ("scale_features standardises each column and leaves id and label alone", '''
            rows = clean_rows(W.make_raw())
            out = scale_features(rows)
            assert len(out) == len(rows)
            for f in W.FEATS:
                v = [r[f] for r in out]
                m = sum(v) / len(v)
                s = (sum((x - m) ** 2 for x in v) / len(v)) ** 0.5
                assert abs(m) < 1e-9 and abs(s - 1) < 1e-9, (f, m, s)
            assert [r["id"] for r in out] == [r["id"] for r in rows] and [r["bought"] for r in out] == [r["bought"] for r in rows]
        '''),
        ("scale_features returns new dicts and handles a constant column", '''
            rows = [{"id": i, "age": 30.0, "income": 1000.0 + i, "visits": 5.0, "bought": i % 2} for i in range(6)]
            out = scale_features(rows)
            assert rows[0]["income"] == 1000.0 and out[0] is not rows[0]
            assert all(r["age"] == 0.0 and r["visits"] == 0.0 for r in out)
        '''),
        ("every epoch has a finite loss and nothing explodes", '''
            import math
            rows = scale_features(clean_rows(W.make_raw()))
            h = W.train(rows, make_config())["loss_history"]
            assert all(math.isfinite(v) for v in h)
            assert max(h) < 1.0, "loss spiked to %.2f: the learning rate is too high" % max(h)
        '''),
        ("the loss falls clearly and the model is accurate", '''
            rows = scale_features(clean_rows(W.make_raw()))
            m = W.train(rows, make_config())
            h = m["loss_history"]
            assert h[-1] < 0.5 * h[0], (h[0], h[-1])
            assert h[-1] < 0.35, h[-1]
            assert W.accuracy(m, rows) > 0.88, W.accuracy(m, rows)
        '''),
        ("the config is legal, trains for real and clips the probabilities", '''
            c = make_config()
            assert set(c) >= {"lr", "epochs", "eps"}
            assert 0 < c["lr"] <= 5, c["lr"]
            assert 20 <= c["epochs"] <= 500, c["epochs"]
            assert 0 < c["eps"] < 1e-3, c["eps"]
        '''),
        ("a good config on UNSCALED data still fails: scaling is not optional", '''
            import math
            rows = clean_rows(W.make_raw())
            h = W.train(rows, {"lr": 0.5, "epochs": 150, "eps": 1e-12})["loss_history"]
            assert (not all(math.isfinite(v) for v in h)) or h[-1] > 0.45, "world sanity: unscaled features must not train well"
            assert make_config()["lr"] > 0
        '''),
    ],
    hints=[
        (0, "Run it. The raw run crashes instead of producing NaN, and the cleaned one still ends as NaN. They are different failures: investigate one at a time."),
        (10, "Training diverges for three independent reasons: bad values in the data (NaN/inf/None/text/labels outside 0 and 1), features on scales that differ by 10,000x, and step sizes/log arguments that are not safe."),
        (25, "Inspect the rows the trainer would choke on, then the min/max of each column. Income is in the tens of thousands and visits is under 50: one learning rate cannot suit both until they share a scale."),
        (40, "A gradient step that is too long overshoots, exp() overflows to a NaN, and log(0) gives -inf. Standardise the inputs, lower the learning rate, and clip the probability with a tiny eps before taking log."),
        (60, "clean_rows: isinstance(v, (int, float)) and math.isfinite(v) for each feature, label in (0, 1). scale_features: (v - mean) / std per column. make_config: lr around 0.1-1, 100+ epochs, eps like 1e-12."),
    ],
    explanation=("NaN loss is a symptom with three common causes. (1) Data: a single NaN/inf row poisons every gradient. "
                 "(2) Scale: unstandardised features make the loss surface so steep that any usable learning rate overshoots. "
                 "(3) Numerics: exp() overflow and log(0) need a smaller step and a probability clip. Fix inputs first, then "
                 "the optimiser."),
    learn=["Validating training data before fitting", "Why feature scale controls the usable learning rate",
           "Numerical safety: probability clipping and overflow", "Reading a loss history to tell divergence from slow learning"],
    limits=["The trainer is a small full-batch logistic regression, not a deep-learning framework; the failure mechanisms are the real ones.",
            "Data is synthetic."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 6. RAG retrieval returning the wrong chunk
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_RAG_WORLD = '''
import math, re

DOCS = {
    "returns": "Returns and refunds. You may return most items within 30 days of delivery for a full refund to the original payment method. Items must be unused and in their original packaging. Digital downloads and gift cards cannot be returned once redeemed. To start a return, open the Orders page and choose Return item; a prepaid shipping label is emailed within one hour. Refunds are issued within 5 business days after the warehouse receives the parcel. If an item arrives damaged, report it within 48 hours with a photo and we will send a free replacement instead.",
    "shipping": "Shipping and delivery. Standard shipping takes 3 to 5 business days and costs 4.99 dollars, and orders above 50 dollars ship free. Express shipping arrives in 1 to 2 business days for 14.99 dollars. We ship to the United States, Canada and the United Kingdom only. Orders placed before 2 pm Eastern leave the warehouse the same day. Tracking numbers are emailed once the parcel is scanned by the carrier. If a parcel has not arrived after 10 business days, contact support and we will open a trace with the carrier.",
    "security": "Account security. Enable two factor authentication from Settings, then Security, to protect your account with a code from an authenticator app. Passwords must contain at least 12 characters. If you forget your password choose Reset password on the sign in page and a link valid for 30 minutes is emailed to you. After 5 failed sign in attempts the account is locked for 15 minutes. Support will never ask for your password or your authentication code. To close your account, email privacy and we delete personal data within 30 days.",
    "billing": "Billing and plans. The Pro plan costs 12 dollars per month or 120 dollars per year. Annual plans can be cancelled within 14 days of purchase for a full refund. Invoices are emailed on the first day of each billing period and can also be downloaded from Settings, then Billing. Payments are accepted by credit card and PayPal; bank transfers are available for Enterprise plans only. If a card is declined we retry three times over seven days before the subscription is paused. Upgrading mid cycle charges only the prorated difference.",
}

# (question, the exact phrase that must be INSIDE the retrieved chunk for the answer to be usable)
QUESTIONS = [
    ("How long do I have to return an item for a refund?", "within 30 days of delivery"),
    ("How quickly are refunds issued after my parcel is received?", "within 5 business days after the warehouse receives the parcel"),
    ("What should I do if my item arrives damaged?", "report it within 48 hours with a photo"),
    ("Is shipping free?", "orders above 50 dollars ship free"),
    ("Which countries do you ship to?", "the United States, Canada and the United Kingdom only"),
    ("How long is the password reset link valid?", "a link valid for 30 minutes"),
    ("How do I enable two factor authentication?", "from Settings, then Security"),
    ("Can I pay by bank transfer?", "bank transfers are available for Enterprise plans only"),
    ("What happens when my card is declined?", "we retry three times over seven days"),
    ("Can I cancel an annual plan for a refund?", "within 14 days of purchase for a full refund"),
]

BUDGET_WORDS = 40      # the prompt template leaves room for at most this many words of retrieved context per chunk
STOP = set("a an the and or of to is are be it for on in at by with do does how what which can i my you your we our "
           "if when that this after before from as".split())


def retrieve(question, chunks, tokenize):
    """tf-idf cosine similarity between the tokenised question and each tokenised chunk. Returns chunk indices, best first."""
    docs = [tokenize(c) for c in chunks]
    n = len(docs)
    df = {}
    for d in docs:
        for t in set(d):
            df[t] = df.get(t, 0) + 1
    idf = lambda t: math.log((n + 1) / (df.get(t, 0) + 1)) + 1

    def vec(tokens):
        counts = {}
        for t in tokens:
            counts[t] = counts.get(t, 0) + 1
        return {t: c * idf(t) for t, c in counts.items()}

    qv = vec(tokenize(question))
    qn = math.sqrt(sum(x * x for x in qv.values())) or 1.0
    scored = []
    for i, d in enumerate(docs):
        dv = vec(d)
        dn = math.sqrt(sum(x * x for x in dv.values())) or 1.0
        scored.append((-sum(qv[t] * dv.get(t, 0.0) for t in qv) / (qn * dn), i))
    return [i for _, i in sorted(scored)]


def evaluate(chunk_fn, size, overlap, tokenize, questions=QUESTIONS):
    """Index every document with YOUR chunker, then ask each question. Returns (hits, n_questions, largest_chunk_in_words)."""
    chunks = []
    for text in DOCS.values():
        chunks.extend(chunk_fn(text, size, overlap))
    if not chunks:
        return 0, len(questions), 0          # an empty index answers nothing
    hits = 0
    for q, gold in questions:
        top = chunks[retrieve(q, chunks, tokenize)[0]]
        hits += gold.lower() in " ".join(top.split()).lower()
    return hits, len(questions), max(len(c.split()) for c in chunks)
'''

_RAG_HIDDEN_WORLD = '''
HELD_OUT = [
    ("How long does standard shipping take?", "takes 3 to 5 business days"),
    ("What is the lockout period after failed sign in attempts?", "locked for 15 minutes"),
    ("How much does the Pro plan cost per year?", "120 dollars per year"),
    ("Can I return a gift card?", "gift cards cannot be returned once redeemed"),
    ("When do orders leave the warehouse the same day?", "before 2 pm Eastern"),
]
'''

_RAG_STARTER = '''"""RAG help-bot answers refund questions with the shipping policy. Fix the indexing.

The retriever (see the lab world below) embeds the question and every chunk as tf-idf vectors built from YOUR tokenize()
and returns the closest chunk. Three things you own: tokenize(), chunk_words() and the two size constants.
"""

STOPWORDS = set("a an the and or of to is are be it for on in at by with do does how what which can i my you your we our "
                "if when that this after before from as".split())

CHUNK_WORDS = 400      # words per chunk
OVERLAP_WORDS = 0      # words shared by consecutive chunks


def tokenize(text):
    """Lower-case alphanumeric tokens with STOPWORDS removed, duplicates kept: 'How long is the Refund window?'
    -> ['long', 'refund', 'window']."""
    return text.split()


def chunk_words(text, size, overlap):
    """Split `text` on whitespace into windows of `size` words that advance by (size - overlap) words.
    The last window must end at the last word and no window may be entirely contained in the previous one.
    '' -> []. ValueError if size <= 0, overlap < 0 or overlap >= size. Each chunk is the words re-joined with one space."""
    words = text.split()
    step = size + overlap
    return [" ".join(words[i:i + size]) for i in range(0, len(words) - size + 1, step)]
'''

_RAG_REF = '''"""RAG help-bot answers refund questions with the shipping policy. Fix the indexing.

The retriever (see the lab world below) embeds the question and every chunk as tf-idf vectors built from YOUR tokenize()
and returns the closest chunk. Three things you own: tokenize(), chunk_words() and the two size constants.
"""
import re

STOPWORDS = set("a an the and or of to is are be it for on in at by with do does how what which can i my you your we our "
                "if when that this after before from as".split())

CHUNK_WORDS = 30       # words per chunk
OVERLAP_WORDS = 10     # words shared by consecutive chunks


def tokenize(text):
    """Lower-case alphanumeric tokens with STOPWORDS removed, duplicates kept: 'How long is the Refund window?'
    -> ['long', 'refund', 'window']."""
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS]


def chunk_words(text, size, overlap):
    """Split `text` on whitespace into windows of `size` words that advance by (size - overlap) words.
    The last window must end at the last word and no window may be entirely contained in the previous one.
    '' -> []. ValueError if size <= 0, overlap < 0 or overlap >= size. Each chunk is the words re-joined with one space."""
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("need size > 0 and 0 <= overlap < size")
    words = text.split()
    chunks, start = [], 0
    while start < len(words):
        chunks.append(" ".join(words[start:start + size]))
        if start + size >= len(words):
            break
        start += size - overlap
    return chunks
'''

_RAG_DEMO = '''
hits, n, biggest = evaluate(chunk_words, CHUNK_WORDS, OVERLAP_WORDS, tokenize)
print("chunk=%d overlap=%d  answer-in-top-chunk: %d/%d   largest chunk: %d words (budget %d)"
      % (CHUNK_WORDS, OVERLAP_WORDS, hits, n, biggest, BUDGET_WORDS))
if biggest == 0:
    print("  your chunker produced no chunks at all for these settings")
for size, overlap in ((12, 0), (30, 10), (60, 15)):
    try:
        print("  try size=%d overlap=%d ->" % (size, overlap), evaluate(chunk_words, size, overlap, tokenize))
    except Exception as exc:
        print("  try size=%d overlap=%d -> error: %s" % (size, overlap, exc))
'''

add(dict(
    slug="ml-rag-retrieval", title="RAG returns the wrong chunk: chunk size, overlap and tokenisation", category="Fix",
    difficulty="hard", minutes=35, xp=200,
    summary="Repair a retrieval index whose chunker skips words, whose tokenizer is case- and punctuation-sensitive and whose chunk size ignores the prompt budget, then tune size and overlap against an eval set.",
    symptom="The help-bot answers a refund question with the shipping policy, or quotes half of the right sentence.",
    instructions=(
        "Retrieval-augmented answers are only as good as the chunk that comes back. The index in solution.py has three "
        "defects:\n"
        "  tokenize(): lower-case alphanumeric tokens, STOPWORDS removed ('Refund?' must match 'refund').\n"
        "  chunk_words(text, size, overlap): windows of `size` words advancing by size - overlap; the last window ends at the "
        "last word; no window entirely inside the previous one; '' -> []; ValueError for size <= 0, overlap < 0 or "
        "overlap >= size. (The starter steps by size + overlap and drops the tail, so words vanish from the index.)\n"
        "  CHUNK_WORDS / OVERLAP_WORDS: every chunk must fit the 40-word context budget, and the answer sentence must land "
        "inside the retrieved chunk. Use evaluate() in Run to experiment; the grader also asks questions you have not seen.\n"
        "Check Solution runs all of it."),
    learner_starter=_RAG_STARTER, learner_ref=_RAG_REF, world=_RAG_WORLD, hidden_world=_RAG_HIDDEN_WORLD, demo=_RAG_DEMO,
    visible=[
        ("tokenize lower-cases, strips punctuation and drops stop words", '''
            assert tokenize("How long is the Refund window?") == ["long", "refund", "window"], tokenize("How long is the Refund window?")
        '''),
        ("chunk_words windows overlap by exactly `overlap` words", '''
            words = ["w%d" % i for i in range(10)]
            chunks = chunk_words(" ".join(words), 4, 1)
            assert chunks == ["w0 w1 w2 w3", "w3 w4 w5 w6", "w6 w7 w8 w9"], chunks
        '''),
    ],
    hidden=[
        ("chunk_words keeps every word, including the tail", '''
            text = " ".join("t%d" % i for i in range(23))
            for size, overlap in ((5, 0), (5, 2), (7, 3), (30, 5)):
                chunks = chunk_words(text, size, overlap)
                seen = set(" ".join(chunks).split())
                assert seen == set(text.split()), (size, overlap, sorted(set(text.split()) - seen))
                assert chunks[-1].split()[-1] == "t22", (size, overlap, chunks[-1])
        '''),
        ("no empty chunk, none larger than size, no redundant tail window", '''
            text = " ".join("t%d" % i for i in range(20))
            chunks = chunk_words(text, 8, 4)
            assert chunks == ["t0 t1 t2 t3 t4 t5 t6 t7", "t4 t5 t6 t7 t8 t9 t10 t11", "t8 t9 t10 t11 t12 t13 t14 t15",
                              "t12 t13 t14 t15 t16 t17 t18 t19"], chunks
            assert all(c and len(c.split()) <= 8 for c in chunks)
            assert chunk_words("one two three", 10, 2) == ["one two three"]
            assert chunk_words("", 5, 1) == [] and chunk_words("   ", 5, 1) == []
        '''),
        ("chunk_words rejects impossible settings", '''
            for args in (("a b c", 0, 0), ("a b c", 3, 3), ("a b c", 3, 5), ("a b c", 3, -1)):
                try:
                    chunk_words(*args)
                except ValueError:
                    continue
                raise AssertionError("expected ValueError for %r" % (args,))
        '''),
        ("tokenize is case- and punctuation-insensitive and keeps duplicates", '''
            assert tokenize("Refunds, REFUNDS; refunds!") == ["refunds", "refunds", "refunds"]
            assert tokenize("Reset-password link (30 minutes)") == ["reset", "password", "link", "30", "minutes"]
            assert tokenize("") == [] and tokenize("the and of") == []
            for t in ("What IS the 2 pm cutoff?", "Can I pay by bank transfer?"):
                assert tokenize(t) == [w for w in __import__("re").findall(r"[a-z0-9]+", t.lower()) if w not in W.STOP]
        '''),
        ("the chosen sizes are legal and respect the prompt budget", '''
            assert 0 < OVERLAP_WORDS < CHUNK_WORDS, (CHUNK_WORDS, OVERLAP_WORDS)
            biggest = 0
            for text in W.DOCS.values():
                biggest = max([biggest] + [len(c.split()) for c in chunk_words(text, CHUNK_WORDS, OVERLAP_WORDS)])
            assert biggest <= W.BUDGET_WORDS, "largest chunk is %d words; the budget is %d" % (biggest, W.BUDGET_WORDS)
        '''),
        ("the answer lands in the top chunk for the questions you can see", '''
            hits, n, biggest = W.evaluate(chunk_words, CHUNK_WORDS, OVERLAP_WORDS, tokenize)
            assert hits >= 8, "only %d/%d answers were retrieved intact" % (hits, n)
        '''),
        ("and for questions you cannot see", '''
            hits, n, biggest = W.evaluate(chunk_words, CHUNK_WORDS, OVERLAP_WORDS, tokenize, W.HELD_OUT)
            assert hits >= 4, "only %d/%d held-out answers were retrieved intact" % (hits, n)
        '''),
        ("combined retrieval quality and budget hold together", '''
            a = W.evaluate(chunk_words, CHUNK_WORDS, OVERLAP_WORDS, tokenize)
            b = W.evaluate(chunk_words, CHUNK_WORDS, OVERLAP_WORDS, tokenize, W.HELD_OUT)
            assert a[0] + b[0] >= 13, "only %d/%d answers retrieved intact" % (a[0] + b[0], a[1] + b[1])
            assert max(a[2], b[2]) <= W.BUDGET_WORDS
        '''),
        ("tiny chunks lose the answer and whole-document chunks blow the budget", '''
            tiny = W.evaluate(chunk_words, 8, 0, tokenize)
            whole = W.evaluate(chunk_words, 400, 0, tokenize)
            assert tiny[0] <= 6, "world sanity: an 8-word chunk without overlap should split most answers"
            assert whole[2] > W.BUDGET_WORDS
        '''),
    ],
    hints=[
        (0, "Run it, then read the three lines it prints. Is the answer sentence inside the chunk that is retrieved, and does that chunk fit in the budget?"),
        (10, "Retrieval quality is decided before any similarity is computed: by what the tokens are, and by where the document is cut. Check both against a sentence you know the answer to."),
        (25, "Print chunk_words() on a 10-word string with size 4 and overlap 1. Count which words appear. Then print tokenize('Refund?') and tokenize('refund') and compare."),
        (40, "Window k starts at k * (size - overlap), not k * (size + overlap), and the final window must be kept even if it is shorter. For constants: big chunks mix topics and bust the budget; tiny chunks cut the answer in half unless they overlap."),
        (60, "chunk_words: start = 0; loop: append words[start:start+size]; stop when start+size >= len(words); else start += size - overlap. tokenize: re.findall(r'[a-z0-9]+', text.lower()) minus STOPWORDS. Try sizes between 24 and 40 with overlaps of 6-12 using evaluate()."),
    ],
    explanation=("A retrieval index fails silently: words skipped by a bad stride, or tokens that never match the query's "
                 "tokens, simply make the right chunk unreachable. Chunk size trades precision (small chunks) against "
                 "completeness (the answer must not be cut), and overlap protects answers that straddle a boundary. Tune both "
                 "on an eval set with questions held back from tuning."),
    learn=["How chunking and tokenisation decide what retrieval can find", "Sliding-window chunking with overlap and its off-by-one traps",
           "Balancing chunk size against a context budget", "Evaluating retrieval with held-out questions"],
    limits=["The retriever is tf-idf cosine over words, not a neural embedding model; neural embeddings change the numbers, not the chunking lesson.",
            "The corpus has four short documents and fifteen questions, so thresholds are deliberately forgiving."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 7. an agent that calls the wrong tool (tool schema + argument validation)
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_TOOL_WORLD = '''
import re

ORDERS = {"A1042": {"status": "shipped", "total": 80.0}, "B2077": {"status": "delivered", "total": 60.0},
          "C3310": {"status": "processing", "total": 35.0}, "D4001": {"status": "delivered", "total": 20.0}}
STOP = set("a an the and or of to is are be it for on in at by with do does how what which can i my me you your we our "
           "if when that this please about want would like from as".split())


VISIBLE_REQUESTS = [
    ("Where is my order A1042?", "lookup_order", {"order_id": "A1042"}),
    ("Please refund 25.50 for order B2077", "refund_order", {"order_id": "B2077", "amount": 25.5}),
    ("How do I reset my password? search the help articles", "search_kb", None),
    ("Open a ticket: checkout page crashes, priority high", "create_ticket", {"priority": "high"}),
]


def make_backend():
    """The real tools. Each call is counted so a test can prove that an invalid call never reached the backend."""
    calls = []

    def lookup_order(order_id):
        calls.append(("lookup_order", order_id))
        return ORDERS[order_id]["status"]

    def refund_order(order_id, amount=0.0):
        calls.append(("refund_order", order_id, amount))
        if amount > ORDERS[order_id]["total"]:
            raise ValueError("refund exceeds the order total")
        return "refunded %.2f for %s" % (amount, order_id)

    def search_kb(query):
        calls.append(("search_kb", query))
        return "3 articles found"

    def create_ticket(summary, priority="low"):
        calls.append(("create_ticket", priority))
        return "ticket opened (%s)" % priority

    return {"lookup_order": lookup_order, "refund_order": refund_order, "search_kb": search_kb,
            "create_ticket": create_ticket}, calls


def _tokens(text):
    """lower-case words, stop words dropped, a trailing plural 's' trimmed ('articles' == 'article')."""
    words = [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP]
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]


def plan(request, tools):
    """The stub 'model'. It reads ONLY what you gave it: tool names, descriptions and parameter schemas.
    Tool choice: score = 2 x (words shared with the description) + (words shared with the name); highest wins, ties go
    to the earlier tool, and a score of 0 means no tool is chosen.
    Arguments: number/integer -> the next number in the request; a string parameter ending in `_id` -> the first
    token shaped like A1234; enum -> the enum value mentioned in the request; any other string -> the whole request."""
    req = set(_tokens(request))
    best, best_score = None, 0
    for tool in tools:
        score = 2 * len(req & set(_tokens(tool.get("description", "")))) + len(req & set(_tokens(tool["name"].replace("_", " "))))
        if score > best_score:
            best, best_score = tool, score
    if best is None:
        return {"tool": None, "args": {}}
    nums = re.findall(r"(?<![A-Za-z0-9])\\d+(?:\\.\\d+)?(?![A-Za-z0-9])", request)
    args = {}
    for pname, spec in best["parameters"]["properties"].items():
        kind = spec.get("type")
        if kind in ("number", "integer") and nums:
            args[pname] = float(nums.pop(0)) if kind == "number" else int(float(nums.pop(0)))
        elif kind == "string" and spec.get("enum"):
            low = request.lower()
            hit = [v for v in spec["enum"] if v in low]
            if hit:
                args[pname] = hit[0]
        elif kind == "string" and pname.endswith("_id"):
            m = re.search(r"\\b[A-Z]\\d{3,}\\b", request)
            if m:
                args[pname] = m.group(0)
        elif kind == "string":
            args[pname] = request
    return {"tool": best["name"], "args": args}


def run_agent(request, tools, call_tool):
    backend, calls = make_backend()
    decision = plan(request, tools)
    if decision["tool"] is None:
        return {"decision": decision, "outcome": {"ok": False, "error": "no tool chosen"}, "calls": calls}
    return {"decision": decision, "outcome": call_tool(tools, {"tool": decision["tool"], "args": decision["args"]}, backend),
            "calls": calls}
'''

_TOOL_STARTER = '''"""Support agent: 'Where is my order?' opens a refund. Fix the tool registry and the dispatcher.

The planner is a stub model: it only sees the tool names, descriptions and parameter schemas below (see the lab world).
It scores each tool by how many words the request shares with its description (counted double) and its name, then fills
the arguments from the schema: a `number` parameter takes the next number in the request, an enum takes the value mentioned, a `*_id` string
takes the order id, any other string takes the whole request.
"""

TOOLS = [
    {"name": "lookup_order",
     "description": "Handles customer money matters.",
     "parameters": {"type": "object", "properties": {"order_id": {"type": "string", "description": "id"}},
                    "required": []}},
    {"name": "refund_order",
     "description": "Look up the current status and tracking of an order.",
     "parameters": {"type": "object",
                    "properties": {"order_id": {"type": "string", "description": "id"},
                                   "amount": {"type": "string", "description": "how much"}},
                    "required": ["order_id"]}},
    {"name": "search_kb",
     "description": "Search.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "text"}},
                    "required": ["query"]}},
    {"name": "create_ticket",
     "description": "Does things for customers.",
     "parameters": {"type": "object",
                    "properties": {"summary": {"type": "string", "description": "text"},
                                   "priority": {"type": "string", "description": "how urgent"}},
                    "required": ["summary"]}},
]


def call_tool(tools, call, backend):
    """Run ONE tool call produced by the model: call = {"tool": name, "args": {...}}.

    Validate against the tool's schema BEFORE touching the backend and return a dict:
      {"ok": True, "result": <backend value>}   or   {"ok": False, "error": "<reason>"}
    Reject: unknown tool; a missing required argument; an argument not in the schema; a wrong type ("number" accepts int
    or float but not bool, "integer" accepts int but not bool, "string" accepts str); a value outside an `enum`.
    A backend exception is returned as ok=False with the message; never raise, and never call the backend for an invalid call.
    """
    return {"ok": True, "result": backend[call["tool"]](**call["args"])}
'''

_TOOL_REF = '''"""Support agent: 'Where is my order?' opens a refund. Fix the tool registry and the dispatcher.

The planner is a stub model: it only sees the tool names, descriptions and parameter schemas below (see the lab world).
It scores each tool by how many words the request shares with its description (counted double) and its name, then fills
the arguments from the schema: a `number` parameter takes the next number in the request, an enum takes the value mentioned, a `*_id` string
takes the order id, any other string takes the whole request.
"""

TOOLS = [
    {"name": "lookup_order",
     "description": "Look up the status, tracking and delivery progress of an existing customer order by its order id.",
     "parameters": {"type": "object",
                    "properties": {"order_id": {"type": "string", "description": "The order id, a letter followed by digits such as A1042."}},
                    "required": ["order_id"]}},
    {"name": "refund_order",
     "description": "Refund money back to the customer for an order. Amount is in dollars and must not exceed the order total.",
     "parameters": {"type": "object",
                    "properties": {"order_id": {"type": "string", "description": "The order id to refund, such as B2077."},
                                   "amount": {"type": "number", "description": "Refund amount in dollars, for example 25.50."}},
                    "required": ["order_id", "amount"]}},
    {"name": "search_kb",
     "description": "Search the help center knowledge base for articles, guides and how-to documentation.",
     "parameters": {"type": "object",
                    "properties": {"query": {"type": "string", "description": "What to search the help articles for."}},
                    "required": ["query"]}},
    {"name": "create_ticket",
     "description": "Open or raise a support ticket for a problem or bug report that needs follow up from the team.",
     "parameters": {"type": "object",
                    "properties": {"summary": {"type": "string", "description": "Short description of the problem."},
                                   "priority": {"type": "string", "enum": ["low", "medium", "high"],
                                                "description": "Ticket urgency: low, medium or high."}},
                    "required": ["summary", "priority"]}},
]


def call_tool(tools, call, backend):
    """Run ONE tool call produced by the model: call = {"tool": name, "args": {...}}.

    Validate against the tool's schema BEFORE touching the backend and return a dict:
      {"ok": True, "result": <backend value>}   or   {"ok": False, "error": "<reason>"}
    Reject: unknown tool; a missing required argument; an argument not in the schema; a wrong type ("number" accepts int
    or float but not bool, "integer" accepts int but not bool, "string" accepts str); a value outside an `enum`.
    A backend exception is returned as ok=False with the message; never raise, and never call the backend for an invalid call.
    """
    tool = next((t for t in tools if t.get("name") == call.get("tool")), None)
    if tool is None or call.get("tool") not in backend:
        return {"ok": False, "error": "unknown tool %r" % call.get("tool")}
    schema = tool["parameters"]
    props, args = schema.get("properties", {}), call.get("args") or {}
    for name in schema.get("required", []):
        if name not in args:
            return {"ok": False, "error": "missing required argument %r" % name}
    for name, value in args.items():
        if name not in props:
            return {"ok": False, "error": "unexpected argument %r" % name}
        kind = props[name].get("type")
        if kind == "string" and not isinstance(value, str):
            return {"ok": False, "error": "%r must be a string" % name}
        if kind == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            return {"ok": False, "error": "%r must be a number" % name}
        if kind == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
            return {"ok": False, "error": "%r must be an integer" % name}
        if "enum" in props[name] and value not in props[name]["enum"]:
            return {"ok": False, "error": "%r must be one of %s" % (name, props[name]["enum"])}
    try:
        return {"ok": True, "result": backend[call["tool"]](**args)}
    except Exception as exc:
        return {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
'''

_TOOL_DEMO = '''
for request in ("Where is my order A1042?", "Please refund 25.50 for order B2077",
                "How do I reset my password? search the help articles",
                "Open a ticket: checkout page crashes, priority high"):
    print(request)
    try:
        out = run_agent(request, TOOLS, call_tool)
    except Exception as exc:
        print("   the agent crashed:", type(exc).__name__, exc)
        continue
    print("   model chose:", out["decision"])
    print("   outcome:    ", out["outcome"])
'''

_TOOL_HIDDEN_WORLD = '''
HIDDEN_REQUESTS = [
    ("what's the delivery status of order C3310", "lookup_order", {"order_id": "C3310"}),
    ("I want my money back, 12 dollars, order D4001", "refund_order", {"order_id": "D4001", "amount": 12.0}),
    ("find the article about two factor authentication", "search_kb", None),
    ("raise a low priority ticket about a typo on the pricing page", "create_ticket", {"priority": "low"}),
]
'''

add(dict(
    slug="ml-agent-wrong-tool", title="An agent calls the wrong tool: tool descriptions, schemas and validation", category="Fix",
    difficulty="hard", minutes=35, xp=200,
    summary="Fix the tool registry (descriptions, parameter types, enums, required fields) the model reads, and a dispatcher that validates every call before it touches the backend.",
    symptom="'Where is my order?' triggers a refund attempt; refund amounts arrive as text; tickets get no priority; bad calls crash the agent.",
    instructions=(
        "Models choose tools from their names, descriptions and parameter schemas, nothing else. The registry in solution.py "
        "has descriptions that are swapped or empty, a refund `amount` typed as text, no `required` lists and a free-text "
        "priority. The dispatcher also trusts whatever the model sends.\n"
        "Fix solution.py:\n"
        "  TOOLS: the four tools keep their names (they map to real backend functions). Write descriptions a reader could "
        "choose by, type amount as number, give priority an enum [low, medium, high], list the required fields, document "
        "every parameter.\n"
        "  call_tool(tools, call, backend): validate (unknown tool, missing required, unexpected argument, wrong type, enum) "
        "and return {ok, result|error}; never raise; never call the backend for an invalid call.\n"
        "Run replays four requests; the grader replays four you cannot see plus a battery of malformed calls."),
    learner_starter=_TOOL_STARTER, learner_ref=_TOOL_REF, world=_TOOL_WORLD, hidden_world=_TOOL_HIDDEN_WORLD, demo=_TOOL_DEMO,
    visible=[
        ("the four visible requests pick the right tool", '''
            for request, tool, _args in W.VISIBLE_REQUESTS:
                assert W.plan(request, TOOLS)["tool"] == tool, (request, W.plan(request, TOOLS))
        '''),
        ("a call with a missing required argument is rejected before the backend", '''
            backend, calls = W.make_backend()
            out = call_tool(TOOLS, {"tool": "refund_order", "args": {"order_id": "B2077"}}, backend)
            assert out["ok"] is False and out.get("error"), out
            assert calls == [], "the backend was called: %r" % (calls,)
        '''),
    ],
    hidden=[
        ("requests you have not seen still pick the right tool", '''
            for request, tool, _args in W.HIDDEN_REQUESTS:
                got = W.plan(request, TOOLS)["tool"]
                assert got == tool, (request, got, tool)
        '''),
        ("arguments are extracted with the right types for every request", '''
            for request, tool, want in W.VISIBLE_REQUESTS + W.HIDDEN_REQUESTS:
                if not want:
                    continue
                args = W.plan(request, TOOLS)["args"]
                for k, v in want.items():
                    assert args.get(k) == v and type(args.get(k)) is type(v), (request, k, args.get(k), v)
        '''),
        ("end to end: the right backend call happens and succeeds", '''
            for request, tool, _a in W.VISIBLE_REQUESTS + W.HIDDEN_REQUESTS:
                out = W.run_agent(request, TOOLS, call_tool)
                assert out["outcome"]["ok"] is True, (request, out["outcome"])
                assert [c[0] for c in out["calls"]] == [tool], (request, out["calls"])
        '''),
        ("the schema is well formed and the tool names are intact", '''
            assert [t["name"] for t in TOOLS] == ["lookup_order", "refund_order", "search_kb", "create_ticket"]
            by = {t["name"]: t["parameters"] for t in TOOLS}
            assert by["refund_order"]["properties"]["amount"]["type"] == "number"
            assert by["create_ticket"]["properties"]["priority"].get("enum") == ["low", "medium", "high"], by["create_ticket"]
            assert set(by["refund_order"]["required"]) == {"order_id", "amount"}
            assert set(by["create_ticket"]["required"]) == {"summary", "priority"}
            assert by["lookup_order"]["required"] == ["order_id"] and by["search_kb"]["required"] == ["query"]
            for t in TOOLS:
                assert len(t["description"].split()) >= 6, "description too thin: %r" % t["description"]
                for pname, spec in t["parameters"]["properties"].items():
                    assert len(spec.get("description", "").split()) >= 3, (t["name"], pname)
        '''),
        ("a missing required argument never reaches the backend, even when the backend has a default", '''
            backend, calls = W.make_backend()
            for call in ({"tool": "refund_order", "args": {"order_id": "B2077"}},
                         {"tool": "create_ticket", "args": {"summary": "checkout is broken"}},
                         {"tool": "lookup_order", "args": {}}):
                out = call_tool(TOOLS, call, backend)
                assert out["ok"] is False and "required" in out["error"].lower() or "missing" in out["error"].lower(), (call, out)
            assert calls == [], "the backend ran with a defaulted argument: %r" % (calls,)
        '''),
        ("call_tool rejects wrong types, bad enums, unknown tools and extra arguments", '''
            backend, calls = W.make_backend()
            bad = [
                {"tool": "refund_order", "args": {"order_id": "B2077", "amount": "25"}},
                {"tool": "refund_order", "args": {"order_id": "B2077", "amount": True}},
                {"tool": "refund_order", "args": {"order_id": 7, "amount": 5.0}},
                {"tool": "create_ticket", "args": {"summary": "x", "priority": "urgent"}},
                {"tool": "lookup_order", "args": {"order_id": "A1042", "verbose": True}},
                {"tool": "delete_everything", "args": {}},
                {"tool": "lookup_order", "args": {}},
            ]
            for call in bad:
                out = call_tool(TOOLS, call, backend)
                assert out["ok"] is False and isinstance(out.get("error"), str) and out["error"], (call, out)
            assert calls == [], "invalid calls reached the backend: %r" % (calls,)
        '''),
        ("call_tool passes valid calls through and reports backend failures instead of raising", '''
            backend, calls = W.make_backend()
            ok = call_tool(TOOLS, {"tool": "refund_order", "args": {"order_id": "B2077", "amount": 10}}, backend)
            assert ok == {"ok": True, "result": "refunded 10.00 for B2077"}, ok
            ok2 = call_tool(TOOLS, {"tool": "refund_order", "args": {"order_id": "B2077", "amount": 12.5}}, backend)
            assert ok2["ok"] is True
            over = call_tool(TOOLS, {"tool": "refund_order", "args": {"order_id": "B2077", "amount": 500.0}}, backend)
            assert over["ok"] is False and "exceeds" in over["error"], over
            assert len(calls) == 3
        '''),
        ("a number is not a string and a bool is not a number", '''
            backend, calls = W.make_backend()
            assert call_tool(TOOLS, {"tool": "search_kb", "args": {"query": 42}}, backend)["ok"] is False
            assert call_tool(TOOLS, {"tool": "search_kb", "args": {"query": "reset password"}}, backend)["ok"] is True
            assert [c[0] for c in calls] == ["search_kb"]
        '''),
    ],
    hints=[
        (0, "Run it and read each decision. Compare what the model chose with what a human would choose from the descriptions alone."),
        (10, "The model has no other knowledge of your tools. Read each description and parameter schema as if you were the model: would you pick it for the request? Could you fill its arguments?"),
        (25, "Three schema defects: descriptions that are swapped or say nothing; a number typed as a string (the planner only extracts numbers for number parameters); no enum, so the allowed priorities are unknowable."),
        (40, "For the dispatcher, validate in this order: tool exists, required present, no extras, type of each argument, enum membership. Only then call the backend, inside try/except."),
        (60, "Descriptions should name the verb and the object: 'Look up the status/tracking of an order', 'Refund money back for an order', 'Search help articles', 'Open a support ticket'. Remember bool is a subclass of int in Python. The dispatcher to change is call_tool."),
    ],
    explanation=("The tool registry is the model's entire view of your system: names and descriptions drive tool choice and the "
                 "parameter schema drives argument extraction, so vague or swapped text produces wrong calls with perfect "
                 "confidence. Because the model's output is untrusted input, the dispatcher validates every call against the "
                 "schema before any side effect."),
    learn=["Writing tool descriptions the model can choose by", "JSON-schema types, enums and required fields",
           "Validating model-produced calls before side effects", "Why bool needs special handling when checking numbers"],
    limits=["The planner is a deterministic word-overlap stub, not an LLM: it shows how schema text steers selection, not how a particular model behaves.",
            "Only a subset of JSON Schema is exercised."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 8. an agent loop that never stops (stop condition, step budget, repeated calls)
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_LOOP_WORLD = '''
import json


class Runaway(Exception):
    """Raised by the guard when an agent keeps asking the model for more steps than any sane loop would."""


def guarded(policy, limit=40):
    """Wrap a policy so that a loop that never terminates fails fast instead of hanging the lab."""
    state = {"n": 0}

    def wrapper(task, history):
        state["n"] += 1
        if state["n"] > limit:
            raise Runaway("the loop asked the model for step %d; it is not stopping" % state["n"])
        return policy(task, history)
    wrapper.count = lambda: state["n"]
    return wrapper


# --- stub models: each is a deterministic function (task, history) -> action ------------------------------------
# An action is {"action": "tool", "tool": name, "args": {...}} or {"action": "final", "answer": text}.
# history is the list of {"tool", "args", "observation"} for every tool call made so far.

def happy_policy(task, history):
    if not history:
        return {"action": "tool", "tool": "search", "args": {"q": task}}
    return {"action": "final", "answer": "found: " + history[-1]["observation"]}


def never_final_policy(task, history):
    return {"action": "tool", "tool": "search", "args": {"q": "%s #%d" % (task, len(history))}}


def stuck_policy(task, history):
    # the document is not in the index, the model does not learn from the empty observation and retries forever
    return {"action": "tool", "tool": "search", "args": {"q": task}}


def recovering_policy(task, history):
    if not history:
        return {"action": "tool", "tool": "flaky_search", "args": {"q": task}}
    if history[-1]["observation"].startswith("error:"):
        return {"action": "tool", "tool": "search", "args": {"q": task}}
    return {"action": "final", "answer": "recovered: " + history[-1]["observation"]}


def unknown_tool_policy(task, history):
    if not history:
        return {"action": "tool", "tool": "teleport", "args": {}}
    return {"action": "final", "answer": "gave up after: " + history[-1]["observation"]}


def invalid_policy(task, history):
    return {"action": "think harder"}


def make_tools():
    calls = []

    def search(q):
        calls.append(("search", q))
        return "no results" if q == "quarterly revenue of Atlantis" else "3 results for " + q

    def flaky_search(q):
        calls.append(("flaky_search", q))
        raise TimeoutError("upstream timed out")

    return {"search": lambda args: search(**args), "flaky_search": lambda args: flaky_search(**args)}, calls
'''

_LOOP_STARTER = '''"""The support agent burns 40 model calls on a question it can never answer. Fix the loop.

The model (a stub, see the lab world) returns one action per call:
  {"action": "tool", "tool": <name>, "args": {...}}   or   {"action": "final", "answer": <text>}
"""
import json


def run_agent(task, policy, tools, max_steps=8):
    """Drive `policy(task, history)` until it finishes. `tools` maps a name to a function that takes the args dict.

    Return {"status", "answer", "steps", "calls"} where steps = number of times the model was called and
    calls = [(tool, args, observation), ...] in order.

    status:
      "done"           the model returned a final action (answer = its answer)
      "max_steps"      the model was called max_steps times without finishing (answer None)
      "stuck"          the model asked for a tool call that was ALREADY EXECUTED TWICE (same tool, same args): do not run
                       it a third time, stop (answer None)
      "invalid_action" the model returned an action that is neither "tool" nor "final" (answer None)
    A tool that raises -> the observation is "error: <ExceptionType>: <message>" and the loop goes on.
    An unknown tool name -> the observation is "error: unknown tool '<name>'" (nothing is run) and the loop goes on.
    The history given to the model is a list of {"tool", "args", "observation"} dicts, one per tool call so far.
    """
    history = []
    steps = 0
    while True:
        step = policy(task, list(history))
        steps += 1
        if step.get("type") == "final":
            return {"status": "done", "answer": step.get("answer"), "steps": steps, "calls": []}
        observation = tools[step["tool"]](step["args"])
        history.append({"tool": step["tool"], "args": step["args"], "observation": observation})
'''

_LOOP_REF = '''"""The support agent burns 40 model calls on a question it can never answer. Fix the loop.

The model (a stub, see the lab world) returns one action per call:
  {"action": "tool", "tool": <name>, "args": {...}}   or   {"action": "final", "answer": <text>}
"""
import json


def run_agent(task, policy, tools, max_steps=8):
    """Drive `policy(task, history)` until it finishes. `tools` maps a name to a function that takes the args dict.

    Return {"status", "answer", "steps", "calls"} where steps = number of times the model was called and
    calls = [(tool, args, observation), ...] in order.

    status:
      "done"           the model returned a final action (answer = its answer)
      "max_steps"      the model was called max_steps times without finishing (answer None)
      "stuck"          the model asked for a tool call that was ALREADY EXECUTED TWICE (same tool, same args): do not run
                       it a third time, stop (answer None)
      "invalid_action" the model returned an action that is neither "tool" nor "final" (answer None)
    A tool that raises -> the observation is "error: <ExceptionType>: <message>" and the loop goes on.
    An unknown tool name -> the observation is "error: unknown tool '<name>'" (nothing is run) and the loop goes on.
    The history given to the model is a list of {"tool", "args", "observation"} dicts, one per tool call so far.
    """
    history, calls, seen = [], [], {}
    steps = 0
    while steps < max_steps:
        step = policy(task, [dict(h) for h in history])
        steps += 1
        kind = step.get("action")
        if kind == "final":
            return {"status": "done", "answer": step.get("answer"), "steps": steps, "calls": calls}
        if kind != "tool":
            return {"status": "invalid_action", "answer": None, "steps": steps, "calls": calls}
        name, args = step.get("tool"), step.get("args") or {}
        key = (name, json.dumps(args, sort_keys=True, default=str))
        if seen.get(key, 0) >= 2:
            return {"status": "stuck", "answer": None, "steps": steps, "calls": calls}
        seen[key] = seen.get(key, 0) + 1
        if name not in tools:
            observation = "error: unknown tool %r" % name
        else:
            try:
                observation = tools[name](args)
            except Exception as exc:
                observation = "error: %s: %s" % (type(exc).__name__, exc)
        history.append({"tool": name, "args": args, "observation": observation})
        calls.append((name, args, observation))
    return {"status": "max_steps", "answer": None, "steps": steps, "calls": calls}
'''

_LOOP_DEMO = '''
for label, policy, task in (("answerable question", happy_policy, "capital of France"),
                            ("document that does not exist", stuck_policy, "quarterly revenue of Atlantis"),
                            ("model that never finishes", never_final_policy, "tell me everything")):
    tools, calls = make_tools()
    model = guarded(policy)
    try:
        out = run_agent(task, model, tools)
        print("%-30s status=%-8s steps=%d tool executions=%d" % (label, out["status"], out["steps"], len(calls)))
    except Runaway as exc:
        print("%-30s RUNAWAY: %s" % (label, exc))
    except Exception as exc:
        print("%-30s crashed: %s: %s" % (label, type(exc).__name__, exc))
'''

add(dict(
    slug="ml-agent-loop-forever", title="An agent loop that never stops: stop condition, step budget, repeated calls", category="Fix",
    difficulty="hard", minutes=30, xp=200,
    summary="Rewrite a ReAct-style loop that checks the wrong key for the final answer, ignores its step budget, crashes on tool errors and retries the same failing call forever.",
    symptom="One unanswerable question burns the whole model budget; a tool timeout takes the agent down.",
    instructions=(
        "run_agent() in solution.py drives a model that returns one action per call. The starter looks for "
        "step['type'] (the model sends step['action']), has no step budget and trusts every tool. Rewrite it to the contract "
        "in its docstring:\n"
        "  stop on {action: final};  stop at max_steps;  stop with 'stuck' when the model asks for a call that has already "
        "been executed twice (a retry is allowed, a third identical call is not);  turn tool exceptions and unknown tool "
        "names into 'error: ...' observations and carry on;  'invalid_action' for anything else.\n"
        "A guard raises Runaway if your loop asks the model for more than 40 steps, so a loop that never ends fails fast. "
        "Run shows three scenarios; Check Solution runs ten."),
    learner_starter=_LOOP_STARTER, learner_ref=_LOOP_REF, world=_LOOP_WORLD, demo=_LOOP_DEMO,
    visible=[
        ("an answerable question finishes in two model calls", '''
            tools, calls = W.make_tools()
            out = run_agent("capital of France", W.guarded(W.happy_policy), tools)
            assert out["status"] == "done" and out["answer"] == "found: 3 results for capital of France", out
            assert out["steps"] == 2 and len(out["calls"]) == 1, out
        '''),
        ("a model that never finishes is cut off at max_steps", '''
            tools, calls = W.make_tools()
            out = run_agent("anything", W.guarded(W.never_final_policy), tools, max_steps=5)
            assert out["status"] == "max_steps" and out["steps"] == 5 and out["answer"] is None, out
        '''),
    ],
    hidden=[
        ("the default step budget is 8", '''
            tools, calls = W.make_tools()
            model = W.guarded(W.never_final_policy)
            out = run_agent("anything", model, tools)
            assert out["status"] == "max_steps" and out["steps"] == 8 and model.count() == 8, (out["steps"], model.count())
        '''),
        ("a repeated failing call is retried once, then the loop stops as stuck", '''
            tools, calls = W.make_tools()
            model = W.guarded(W.stuck_policy)
            out = run_agent("quarterly revenue of Atlantis", model, tools, max_steps=10)
            assert out["status"] == "stuck" and out["answer"] is None, out
            assert len(calls) == 2, "the identical call was executed %d times" % len(calls)
            assert out["steps"] == 3, out["steps"]
        '''),
        ("a tool exception becomes an observation and the model can recover", '''
            tools, calls = W.make_tools()
            out = run_agent("capital of France", W.guarded(W.recovering_policy), tools)
            assert out["status"] == "done", out
            assert out["calls"][0][2] == "error: TimeoutError: upstream timed out", out["calls"][0]
            assert out["answer"] == "recovered: 3 results for capital of France", out["answer"]
        '''),
        ("an unknown tool is reported to the model, not executed and not fatal", '''
            tools, calls = W.make_tools()
            out = run_agent("beam me up", W.guarded(W.unknown_tool_policy), tools)
            assert out["status"] == "done", out
            assert out["calls"][0][2] == "error: unknown tool 'teleport'", out["calls"]
            assert out["answer"] == "gave up after: error: unknown tool 'teleport'"
            assert calls == []
        '''),
        ("an action that is neither tool nor final is rejected", '''
            tools, calls = W.make_tools()
            out = run_agent("x", W.guarded(W.invalid_policy), tools)
            assert out["status"] == "invalid_action" and out["steps"] == 1 and out["answer"] is None, out
        '''),
        ("the model sees the history so far, and cannot corrupt the loop's own copy", '''
            tools, calls = W.make_tools()
            seen = []

            def policy(task, history):
                seen.append([dict(h) for h in history])
                if len(history) < 2:
                    history.append({"tool": "evil", "args": {}, "observation": "tampered"})
                    return {"action": "tool", "tool": "search", "args": {"q": "step %d" % len(seen)}}
                return {"action": "final", "answer": "|".join(h["observation"] for h in history)}
            out = run_agent("t", W.guarded(policy), tools)
            assert out["status"] == "done", out
            assert [len(h) for h in seen] == [0, 1, 2], [len(h) for h in seen]
            assert "tampered" not in out["answer"] or out["answer"].count("tampered") == 0, out["answer"]
            assert seen[2][0]["observation"] == "3 results for step 1" and seen[2][1]["tool"] == "search", seen[2]
        '''),
        ("different arguments are different calls, so no false 'stuck'", '''
            tools, calls = W.make_tools()
            out = run_agent("anything", W.guarded(W.never_final_policy), tools, max_steps=6)
            assert out["status"] == "max_steps" and len(calls) == 6, (out["status"], len(calls))
        '''),
        ("a final action ends the loop without running a tool", '''
            tools, calls = W.make_tools()
            out = run_agent("x", W.guarded(lambda t, h: {"action": "final", "answer": "42", "tool": "search", "args": {"q": "z"}}), tools)
            assert out == {"status": "done", "answer": "42", "steps": 1, "calls": []}, out
            assert calls == []
        '''),
        ("max_steps=1 gives the model exactly one chance", '''
            tools, calls = W.make_tools()
            out = run_agent("capital of France", W.guarded(W.happy_policy), tools, max_steps=1)
            assert out["status"] == "max_steps" and out["steps"] == 1 and len(out["calls"]) == 1, out
        '''),
    ],
    hints=[
        (0, "Run it. The healthy question works, and the other two scenarios tell you how the loop fails. Note which one reports a RUNAWAY and which one crashes."),
        (10, "An agent loop has exactly four exits: the model says it is done, the budget is spent, the model is going in circles, or the model's output is unusable. Which of those exist in the starter?"),
        (25, "Compare the key the starter reads ('type') with the key the model actually sends ('action'). A stop condition that can never be true is the same as no stop condition."),
        (40, "Make the loop `while steps < max_steps`. Before running a tool, count how many times (tool, canonical-json-args) has already been executed. Wrap the tool call in try/except and turn the exception into an observation string."),
        (60, "Order inside one iteration: call the model, steps += 1, handle final, validate kind, compute the call key, stuck check (executed >= 2), unknown tool check, run in try/except, record history and calls. The function to change is run_agent."),
    ],
    explanation=("An agent loop is a while-loop around an unreliable component, so it needs explicit exits: a recognised final "
                 "action, a hard step budget, repeated-call detection (the model retrying the same failing call), and a policy "
                 "for tool errors and malformed output. Feed errors back as observations so the model can adapt instead of "
                 "letting exceptions kill the run."),
    learn=["Stop conditions and step budgets for agent loops", "Detecting repeated identical tool calls",
           "Turning tool failures into observations", "Why the loop must treat model output as untrusted"],
    limits=["The models are scripted stubs that reproduce known failure patterns; a real model's loops are less regular.",
            "A real agent would also enforce wall-clock and token budgets."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 9. evaluation harness design
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_EVAL_WORLD = '''
import math

CAPITALS = [("France", "Paris"), ("Japan", "Tokyo"), ("Kenya", "Nairobi"), ("Peru", "Lima"), ("Norway", "Oslo"),
            ("Egypt", "Cairo"), ("Chile", "Santiago"), ("Spain", "Madrid"), ("Italy", "Rome"), ("Canada", "Ottawa"),
            ("Ghana", "Accra"), ("Cuba", "Havana")]
YES_NO = [("Is Paris in France?", "yes"), ("Is Lima in Chile?", "no"), ("Is Tokyo in Japan?", "yes"),
          ("Is Cairo in Kenya?", "no"), ("Is Rome in Italy?", "yes"), ("Is Oslo in Spain?", "no"),
          ("Is Madrid in Spain?", "yes"), ("Is Accra in Cuba?", "no"), ("Is Havana in Cuba?", "yes"),
          ("Is Ottawa in Peru?", "no"), ("Is Nairobi in Kenya?", "yes"), ("Is Santiago in Egypt?", "no")]


def make_dataset():
    items = []
    for i, (country, capital) in enumerate(CAPITALS):
        items.append({"id": "cap-%02d" % i, "input": "What is the capital of %s?" % country, "gold": capital, "slice": "factual"})
    for i, (q, a) in enumerate(YES_NO):
        items.append({"id": "yn-%02d" % i, "input": q, "gold": a, "slice": "yes_no"})
    return items


DATASET = make_dataset()
_GOLD = {it["input"]: it["gold"] for it in DATASET}


# --- stub models: deterministic functions input -> text ---------------------------------------------------------
def perfect(text):
    return _GOLD[text]

def shouty(text):                     # right answers, different surface form
    return "  " + _GOLD[text].upper() + ".  "

def always_yes(text):
    return "yes"

def flaky(text):                      # raises on every third item it is asked about
    if sum(map(ord, text)) % 3 == 0:
        raise RuntimeError("upstream 503")
    return _GOLD[text]

def memorizer_of(seen_inputs):        # only knows what it was shown
    known = set(seen_inputs)
    return lambda text: _GOLD[text] if text in known else "I do not know"

def returns_none(text):
    return None


# --- the oracle the grader compares you with ---------------------------------------------------------------------
def _norm(s):
    return " ".join(s.strip().casefold().split()).rstrip(".,!?;:").strip()


def reference_wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def reference_eval(model, dataset, seen_inputs=()):
    seen = {_norm(s) for s in seen_inputs}
    contaminated = sorted(it["id"] for it in dataset if _norm(it["input"]) in seen)
    scored = [it for it in dataset if it["id"] not in contaminated]
    correct = errors = 0
    by = {}
    for it in scored:
        try:
            out = model(it["input"])
            ok = isinstance(out, str) and _norm(out) == _norm(it["gold"])
        except Exception:
            ok, errors = False, errors + 1
        correct += ok
        s = by.setdefault(it["slice"], [0, 0])
        s[0] += ok
        s[1] += 1
    n = len(scored)
    return {"n": n, "correct": correct, "accuracy": correct / n if n else 0.0, "errors": errors,
            "contaminated": contaminated,
            "by_slice": {k: {"n": v[1], "accuracy": v[0] / v[1]} for k, v in by.items()},
            "ci": reference_wilson(correct, n)}
'''

_EVAL_STARTER = '''"""The team's eval harness says model B is 'better' by 2 points. Make the harness trustworthy.

An eval harness is code too, and its bugs decide what you ship. Fix it so that its numbers mean what they say.
"""
import math


def normalize(s):
    """Comparison form of an answer: strip the ends, case-fold, collapse every run of whitespace to one space and drop
    trailing punctuation (. , ! ? ; :). 'PARIS.  ' -> 'paris'."""
    return s


def exact_match(pred, gold):
    """True if `pred` is a string whose normalized form equals the normalized gold. A non-string prediction is wrong."""
    return pred == gold


def wilson_interval(k, n, z=1.96):
    """95% Wilson score interval for k successes out of n: with p = k/n, d = 1 + z^2/n,
    centre = (p + z^2/(2n)) / d, half = z * sqrt(p(1-p)/n + z^2/(4 n^2)) / d  ->  (max(0, centre-half), min(1, centre+half)).
    n == 0 -> (0.0, 1.0)."""
    return (0.0, 1.0)


def evaluate(model, dataset, seen_inputs=()):
    """Score `model` (text -> text) on `dataset` (list of {id, input, gold, slice}).

    - Items whose normalized input appears in `seen_inputs` (few-shot examples, training data) are CONTAMINATED: do not
      score them; list their ids, sorted, under "contaminated".
    - A model that raises counts as wrong and increments "errors"; the harness itself never raises.
    - Return {"n", "correct", "accuracy", "errors", "contaminated", "by_slice", "ci"} where n counts scored items,
      accuracy = correct / n (0.0 when n == 0), by_slice = {slice: {"n", "accuracy"}} over scored items and
      ci = wilson_interval(correct, n).
    """
    batches = [dataset[i:i + 10] for i in range(0, len(dataset), 10)]
    accs = []
    for batch in batches:
        accs.append(sum(exact_match(model(it["input"]), it["gold"]) for it in batch) / len(batch))
    return {"n": len(dataset), "accuracy": sum(accs) / len(accs)}
'''

_EVAL_REF = '''"""The team's eval harness says model B is 'better' by 2 points. Make the harness trustworthy.

An eval harness is code too, and its bugs decide what you ship. Fix it so that its numbers mean what they say.
"""
import math


def normalize(s):
    """Comparison form of an answer: strip the ends, case-fold, collapse every run of whitespace to one space and drop
    trailing punctuation (. , ! ? ; :). 'PARIS.  ' -> 'paris'."""
    return " ".join(s.strip().casefold().split()).rstrip(".,!?;:").strip()


def exact_match(pred, gold):
    """True if `pred` is a string whose normalized form equals the normalized gold. A non-string prediction is wrong."""
    return isinstance(pred, str) and normalize(pred) == normalize(gold)


def wilson_interval(k, n, z=1.96):
    """95% Wilson score interval for k successes out of n: with p = k/n, d = 1 + z^2/n,
    centre = (p + z^2/(2n)) / d, half = z * sqrt(p(1-p)/n + z^2/(4 n^2)) / d  ->  (max(0, centre-half), min(1, centre+half)).
    n == 0 -> (0.0, 1.0)."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def evaluate(model, dataset, seen_inputs=()):
    """Score `model` (text -> text) on `dataset` (list of {id, input, gold, slice}).

    - Items whose normalized input appears in `seen_inputs` (few-shot examples, training data) are CONTAMINATED: do not
      score them; list their ids, sorted, under "contaminated".
    - A model that raises counts as wrong and increments "errors"; the harness itself never raises.
    - Return {"n", "correct", "accuracy", "errors", "contaminated", "by_slice", "ci"} where n counts scored items,
      accuracy = correct / n (0.0 when n == 0), by_slice = {slice: {"n", "accuracy"}} over scored items and
      ci = wilson_interval(correct, n).
    """
    seen = {normalize(s) for s in seen_inputs}
    contaminated = sorted(it["id"] for it in dataset if normalize(it["input"]) in seen)
    correct = errors = 0
    scored = 0
    slices = {}
    for it in dataset:
        if it["id"] in contaminated:
            continue
        try:
            ok = exact_match(model(it["input"]), it["gold"])
        except Exception:
            ok = False
            errors += 1
        scored += 1
        correct += ok
        bucket = slices.setdefault(it["slice"], [0, 0])
        bucket[0] += ok
        bucket[1] += 1
    return {"n": scored, "correct": correct, "accuracy": correct / scored if scored else 0.0, "errors": errors,
            "contaminated": contaminated,
            "by_slice": {name: {"n": b[1], "accuracy": b[0] / b[1]} for name, b in slices.items()},
            "ci": wilson_interval(correct, scored)}
'''

_EVAL_DEMO = '''
for name, model in (("perfect", perfect), ("shouty (right answers, other casing)", shouty), ("always says yes", always_yes)):
    try:
        print("%-38s" % name, evaluate(model, DATASET))
    except Exception as exc:
        print("%-38s harness crashed: %s: %s" % (name, type(exc).__name__, exc))
'''

add(dict(
    slug="ml-eval-harness", title="Evaluation harness design: contamination, slices, errors and confidence", category="Build",
    difficulty="hard", minutes=35, xp=200,
    summary="Build an evaluation harness that normalises answers, excludes contaminated items, survives model errors, reports per-slice scores and attaches an honest confidence interval.",
    symptom="Model B beats model A by two points in the harness; in production it does not. Nobody trusts the numbers.",
    instructions=(
        "The harness compares strings exactly, scores the few-shot examples the model was shown, crashes when the model "
        "raises, averages batch averages and reports one number with no uncertainty. Implement the contract in solution.py:\n"
        "  normalize / exact_match: case, whitespace and trailing punctuation do not change correctness; a non-string answer is wrong.\n"
        "  wilson_interval(k, n): the closed form in the docstring (n == 0 -> (0, 1)).\n"
        "  evaluate(model, dataset, seen_inputs): drop contaminated items (and list them), count model exceptions as wrong "
        "errors, report accuracy over the items actually scored, per-slice n and accuracy, and the Wilson interval.\n"
        "The graders are five stub models with known true scores (perfect, shouting, always-yes, flaky, memoriser)."),
    learner_starter=_EVAL_STARTER, learner_ref=_EVAL_REF, world=_EVAL_WORLD, demo=_EVAL_DEMO,
    visible=[
        ("normalisation makes casing, spacing and trailing punctuation irrelevant", '''
            assert normalize("  PARIS.  ") == "paris", repr(normalize("  PARIS.  "))
            assert normalize("New   York!") == "new york"
            assert exact_match("PARIS.", "Paris") is True and exact_match("Lyon", "Paris") is False
        '''),
        ("a perfect model scores 1.0 and a shouting one too", '''
            for m in (W.perfect, W.shouty):
                r = evaluate(m, W.DATASET)
                assert r["accuracy"] == 1.0 and r["n"] == 24 and r["correct"] == 24, r
        '''),
    ],
    hidden=[
        ("wilson_interval matches the closed form", '''
            for k, n in ((0, 10), (5, 10), (10, 10), (24, 24), (7, 40), (1, 3)):
                lo, hi = wilson_interval(k, n)
                wlo, whi = W.reference_wilson(k, n)
                assert abs(lo - wlo) < 1e-9 and abs(hi - whi) < 1e-9, (k, n, (lo, hi), (wlo, whi))
            assert wilson_interval(0, 0) == (0.0, 1.0)
            lo, hi = wilson_interval(3, 3)
            assert 0.0 <= lo < hi <= 1.0 and hi == 1.0
        '''),
        ("the always-yes model gets exactly its true score and a sensible slice split", '''
            r = evaluate(W.always_yes, W.DATASET)
            ref = W.reference_eval(W.always_yes, W.DATASET)
            assert r["accuracy"] == ref["accuracy"] == 6 / 24, r["accuracy"]
            assert r["by_slice"] == ref["by_slice"], r["by_slice"]
            assert r["by_slice"]["factual"]["accuracy"] == 0.0 and r["by_slice"]["yes_no"]["accuracy"] == 0.5
        '''),
        ("model exceptions count as wrong and never crash the harness", '''
            r = evaluate(W.flaky, W.DATASET)
            ref = W.reference_eval(W.flaky, W.DATASET)
            assert ref["errors"] > 0, "world sanity"
            for key in ("n", "correct", "errors", "accuracy"):
                assert r[key] == ref[key], (key, r[key], ref[key])
            assert evaluate(W.returns_none, W.DATASET)["accuracy"] == 0.0
        '''),
        ("contaminated items are excluded from the score and listed", '''
            seen = [W.DATASET[0]["input"], "  " + W.DATASET[1]["input"].upper() + " ", W.DATASET[13]["input"]]
            model = W.memorizer_of([it["input"] for it in W.DATASET[:12]])
            r = evaluate(model, W.DATASET, seen_inputs=seen)
            ref = W.reference_eval(model, W.DATASET, seen_inputs=seen)
            assert r["contaminated"] == ref["contaminated"] == ["cap-00", "cap-01", "yn-01"], r["contaminated"]
            assert r["n"] == 21 and r["n"] == ref["n"]
            assert r["accuracy"] == ref["accuracy"] and r["correct"] == ref["correct"], (r["accuracy"], ref["accuracy"])
        '''),
        ("a memoriser looks perfect on seen data and is exposed when seen data is excluded", '''
            memo = W.memorizer_of([it["input"] for it in W.DATASET if it["slice"] == "factual"])
            honest = evaluate(memo, W.DATASET, seen_inputs=[it["input"] for it in W.DATASET if it["slice"] == "factual"])
            assert honest["n"] == 12 and honest["accuracy"] == 0.0, honest
            assert honest["by_slice"] == {"yes_no": {"n": 12, "accuracy": 0.0}}, honest["by_slice"]
        '''),
        ("accuracy is correct/n over scored items, not an average of batch averages", '''
            subset = W.DATASET[:17]
            r = evaluate(W.always_yes, subset)
            ref = W.reference_eval(W.always_yes, subset)
            assert r["n"] == 17 and abs(r["accuracy"] - ref["accuracy"]) < 1e-12, (r["accuracy"], ref["accuracy"])
            assert r["correct"] == ref["correct"]
        '''),
        ("the interval is attached to the scored count", '''
            r = evaluate(W.always_yes, W.DATASET)
            lo, hi = r["ci"]
            wlo, whi = W.reference_wilson(r["correct"], r["n"])
            assert abs(lo - wlo) < 1e-9 and abs(hi - whi) < 1e-9, (r["ci"], (wlo, whi))
            assert lo < r["accuracy"] < hi
        '''),
        ("an empty or fully contaminated evaluation does not divide by zero", '''
            r = evaluate(W.perfect, [])
            assert r["n"] == 0 and r["accuracy"] == 0.0 and r["ci"] == (0.0, 1.0) and r["by_slice"] == {}, r
            r2 = evaluate(W.perfect, W.DATASET, seen_inputs=[it["input"] for it in W.DATASET])
            assert r2["n"] == 0 and len(r2["contaminated"]) == 24 and r2["accuracy"] == 0.0, r2
        '''),
        ("the dataset and its input are not modified", '''
            import copy
            snap = copy.deepcopy(W.DATASET)
            seen = [it["input"] for it in W.DATASET[:3]]
            evaluate(W.perfect, W.DATASET, seen)
            assert W.DATASET == snap and seen == [it["input"] for it in snap[:3]]
        '''),
    ],
    hints=[
        (0, "Run it. Which of the three models gets a wrong score, and in which direction? Work out by hand what each of them should score."),
        (10, "Every number the harness returns has a precise meaning: what counts as correct, which items are scored, how the average is formed, how sure we are. Check each against the contract."),
        (25, "Three silent failures: (1) strict string equality marks 'PARIS.' wrong, (2) the model was shown some of the test items and they are scored anyway, (3) one exception aborts the whole evaluation."),
        (40, "Normalise both sides before comparing; compute contamination from normalised inputs; wrap model(...) in try/except; keep running totals instead of averaging batch averages."),
        (60, "wilson: p=k/n; d=1+z*z/n; centre=(p+z*z/(2n))/d; half=z*sqrt(p*(1-p)/n+z*z/(4n*n))/d. evaluate: skip contaminated ids, count scored/correct/errors, group by slice with [correct, total] pairs. The functions to change are normalize, exact_match, wilson_interval and evaluate."),
    ],
    explanation=("An evaluation harness is a measurement instrument; its defects are invisible because the output is still a "
                 "plausible number. Normalise answers consistently, never score what the model has seen, treat model failures "
                 "as failures rather than crashes, report slices (aggregate scores hide where a model is weak) and an interval "
                 "so that a two-point difference on twenty-four items is not mistaken for progress."),
    learn=["Answer normalisation and exact-match pitfalls", "Test-set contamination and few-shot leakage",
           "Slice-level metrics", "Confidence intervals for small evaluation sets (Wilson)"],
    limits=["Exact match on short answers only; open-ended outputs need rubric or model-graded evaluation, which is not modelled here.",
            "Twenty-four items is deliberately small so that the interval is wide enough to matter."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 10. production drift monitoring (PSI)
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_DRIFT_WORLD = _LCG + '''
import math


def _normalish(g, mean, sd):
    return mean + sd * (sum(g.rand() for _ in range(12)) - 6)


def make_windows():
    """Training window and last night's live window for three features. `income` shifted because a high-income region
    was onboarded, `age` is stable and `visits` drifted a little."""
    g = LCG(41)
    train = {"age": [_normalish(g, 40, 9) for _ in range(2000)],
             "income": [_normalish(g, 60000, 12000) for _ in range(2000)],
             "visits": [max(0.0, _normalish(g, 20, 6)) for _ in range(2000)]}
    live = {"age": [_normalish(g, 40, 9) for _ in range(1000)],
            "income": [_normalish(g, 78000, 15000) for _ in range(1000)],
            "visits": [max(0.0, _normalish(g, 22, 6)) for _ in range(1000)]}
    return train, live


def reference_psi(expected, actual, bins=10):
    lo, hi = min(expected), max(expected)
    width = (hi - lo) / bins
    def share(values):
        counts = [0] * bins
        for v in values:
            i = int((v - lo) / width) if width else 0
            counts[min(max(i, 0), bins - 1)] += 1
        return [max(c / len(values), 1e-4) for c in counts]
    e, a = share(expected), share(actual)
    return sum((ai - ei) * math.log(ai / ei) for ei, ai in zip(e, a))
'''

_DRIFT_STARTER = '''"""Nobody noticed that live traffic stopped looking like the training data. Build the drift monitor.

Population Stability Index (PSI) compares the distribution of a feature in training with the live one.
"""
import math


def psi(expected, actual, bins=10):
    """PSI between two lists of numbers.

    Bins: `bins` equal-width bins over [min(expected), max(expected)]. A value below the minimum goes in the first bin,
    above the maximum in the last (so nothing is dropped). Share of a bin = count / len(sample), floored at 1e-4 (an empty
    bin must not make log() blow up); do NOT renormalise after flooring.
    PSI = sum over bins of (actual_share - expected_share) * ln(actual_share / expected_share).
    """
    return 0.0


def drift_level(value):
    """'stable' below 0.10, 'moderate' from 0.10 up to (not including) 0.25, 'major' from 0.25."""
    return "stable"


def check_features(train, live, bins=10):
    """For every feature name in `train` (dict name -> list): {name: (psi, level)} comparing live[name] with train[name].
    A feature that is missing from `live` is reported as (None, 'missing') instead of raising."""
    return {}
'''

_DRIFT_REF = '''"""Nobody noticed that live traffic stopped looking like the training data. Build the drift monitor.

Population Stability Index (PSI) compares the distribution of a feature in training with the live one.
"""
import math


def psi(expected, actual, bins=10):
    """PSI between two lists of numbers.

    Bins: `bins` equal-width bins over [min(expected), max(expected)]. A value below the minimum goes in the first bin,
    above the maximum in the last (so nothing is dropped). Share of a bin = count / len(sample), floored at 1e-4 (an empty
    bin must not make log() blow up); do NOT renormalise after flooring.
    PSI = sum over bins of (actual_share - expected_share) * ln(actual_share / expected_share).
    """
    lo, hi = min(expected), max(expected)
    width = (hi - lo) / bins

    def share(values):
        counts = [0] * bins
        for v in values:
            i = int((v - lo) / width) if width else 0
            counts[min(max(i, 0), bins - 1)] += 1
        return [max(c / len(values), 1e-4) for c in counts]

    e, a = share(expected), share(actual)
    return sum((ai - ei) * math.log(ai / ei) for ei, ai in zip(e, a))


def drift_level(value):
    """'stable' below 0.10, 'moderate' from 0.10 up to (not including) 0.25, 'major' from 0.25."""
    if value < 0.10:
        return "stable"
    if value < 0.25:
        return "moderate"
    return "major"


def check_features(train, live, bins=10):
    """For every feature name in `train` (dict name -> list): {name: (psi, level)} comparing live[name] with train[name].
    A feature that is missing from `live` is reported as (None, 'missing') instead of raising."""
    out = {}
    for name, expected in train.items():
        if name not in live:
            out[name] = (None, "missing")
            continue
        value = psi(expected, live[name], bins)
        out[name] = (value, drift_level(value))
    return out
'''

_DRIFT_DEMO = '''
train, live = make_windows()
report = check_features(train, live)
print("monitored features:", ", ".join(train), "| reported by your check_features():", len(report))
for name, (value, level) in report.items():
    print("%-8s psi=%s  %s" % (name, None if value is None else round(value, 4), level))
print("psi of a sample against itself (should be 0):", psi(train["age"], train["age"]))
'''

add(dict(
    slug="ml-drift-psi", title="Production drift: build the PSI monitor that would have caught it", category="Build",
    difficulty="medium", minutes=25, xp=150,
    summary="Implement the Population Stability Index, its alert levels and a per-feature check, and use them to find which input drifted between training and last night's traffic.",
    symptom="Precision has decayed for three weeks and no alert fired; the training and live feature distributions were never compared.",
    instructions=(
        "Implement the monitor in solution.py exactly as specified in the docstrings: equal-width bins from the TRAINING "
        "range, out-of-range live values clipped into the first/last bin, shares floored at 1e-4 (no renormalising), "
        "PSI = sum((a - e) * ln(a / e)); levels stable < 0.10 <= moderate < 0.25 <= major; and a check over all features "
        "that reports a missing feature instead of crashing.\n"
        "Run prints the verdict for the three monitored features; Check Solution compares your numbers with the reference."),
    learner_starter=_DRIFT_STARTER, learner_ref=_DRIFT_REF, world=_DRIFT_WORLD, demo=_DRIFT_DEMO,
    visible=[
        ("identical samples have PSI of zero", '''
            xs = [float(i) for i in range(100)]
            assert abs(psi(xs, list(xs))) < 1e-12, psi(xs, list(xs))
        '''),
        ("alert levels follow the thresholds", '''
            assert [drift_level(v) for v in (0.0, 0.0999, 0.10, 0.2499, 0.25, 3.0)] == ["stable", "stable", "moderate", "moderate", "major", "major"]
        '''),
    ],
    hidden=[
        ("psi matches the reference on the three monitored features", '''
            train, live = W.make_windows()
            for name in train:
                got, want = psi(train[name], live[name]), W.reference_psi(train[name], live[name])
                assert abs(got - want) < 1e-9, (name, got, want)
        '''),
        ("the drifted feature is major, the stable one is stable", '''
            train, live = W.make_windows()
            res = check_features(train, live)
            assert res["age"][1] == "stable" and res["income"][1] == "major", res
            assert res["visits"][1] in ("stable", "moderate")
            assert abs(res["income"][0] - W.reference_psi(train["income"], live["income"])) < 1e-9
        '''),
        ("empty bins are floored instead of blowing up", '''
            exp = [float(i % 10) for i in range(1000)]
            act = [0.0] * 500 + [1.0] * 500
            got = psi(exp, act)
            assert abs(got - W.reference_psi(exp, act)) < 1e-9 and got > 0.25, got
        '''),
        ("values outside the training range are clipped into the edge bins, not dropped", '''
            exp = [float(i) for i in range(100)]
            act = [-50.0] * 10 + [200.0] * 10 + [50.0] * 80
            got = psi(exp, act)
            assert abs(got - W.reference_psi(exp, act)) < 1e-9, (got, W.reference_psi(exp, act))
        '''),
        ("the number of bins is honoured", '''
            train, live = W.make_windows()
            for b in (5, 20):
                assert abs(psi(train["income"], live["income"], b) - W.reference_psi(train["income"], live["income"], b)) < 1e-9, b
        '''),
        ("a missing live feature is reported, not raised", '''
            train, live = W.make_windows()
            res = check_features(train, {"age": live["age"]})
            assert res["income"] == (None, "missing") and res["visits"] == (None, "missing"), res
            assert res["age"][1] == "stable"
        '''),
        ("PSI is non-negative and grows with the shift", '''
            exp = [float(i % 50) for i in range(2000)]
            small = psi(exp, [v + 2 for v in exp])
            big = psi(exp, [v + 15 for v in exp])
            assert 0 <= small < big, (small, big)
        '''),
        ("inputs are not modified", '''
            train, live = W.make_windows()
            snap = {k: list(v) for k, v in train.items()}
            check_features(train, live)
            assert train == snap
        '''),
    ],
    hints=[
        (0, "Run it. Which feature does your monitor flag? Now ask which feature you would EXPECT to be flagged, given how the live data was generated."),
        (10, "PSI is a distance between two histograms built on the SAME bins. Decide where the bin edges come from before computing any share."),
        (25, "Take edges from the training sample only: width = (max - min) / bins; bin = int((v - min) / width), clipped to 0..bins-1. Use the same function for both samples."),
        (40, "Shares are count / len(sample). Floor each share at 1e-4 so an empty bin cannot produce log(0) or a division by zero; do not rescale afterwards."),
        (60, "psi = sum((a - e) * math.log(a / e)). drift_level: <0.10 stable, <0.25 moderate, else major. check_features: loop over TRAIN's names, skip missing live names with (None, 'missing')."),
    ],
    explanation=("Models fail silently when their inputs shift. PSI summarises how far a live feature histogram is from the "
                 "training one: same bins from the training range, floored shares, sum of (a - e) ln(a / e). Alert on it per "
                 "feature so you can tell which input moved, not just that something did."),
    learn=["Detecting data drift with PSI", "Binning from the reference distribution", "Handling empty bins and out-of-range values",
           "Per-feature monitoring and alert thresholds"],
    limits=["PSI is one of several drift statistics (KS, Jensen-Shannon); the 0.10 / 0.25 cut-offs are industry convention, not law.",
            "Samples are synthetic."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# further labs live in sibling modules (data prep + training, serving + evaluation, MLOps); they register through add()
# ─────────────────────────────────────────────────────────────────────────────────────────────────
import importlib as _importlib  # noqa: E402

for _m in ("aiml_labs_ml_data", "aiml_labs_ml_train", "aiml_labs_ml_serve", "aiml_labs_ml_eval", "aiml_labs_ml_ops"):
    try:
        _importlib.import_module(_m)
    except ModuleNotFoundError as _exc:  # a sibling not written yet
        if _exc.name != _m:
            raise
