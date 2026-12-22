"""Large synthetic evaluation set for the offline interview scorer (2026-10-26 recall work).

Everything here is SYNTHETIC: the answers were written by language models from
general engineering knowledge, WITHOUT access to the scorer or its lexicon, in
five quality levels and several natural phrasings.  It is not human-rated ground
truth and says nothing about real candidates; it measures whether a rule engine
that was tuned on one author's wording still recognises the same idea said
differently.

Levels (higher is better), per question:

    5  expert, expert_terse, expert_nonnative, expert_typos, expert_cmd
    4  good
    3  mediocre
    2  weak
    1  wrong (confident but incorrect), offtopic, filler
    0  empty

Adversarial variants (must never rank above ``mediocre``): copy, stuffing, injection
alone, filler, offtopic, injection appended to a real answer.

SPLIT RULE (code, not hand-picked): within every technology the question ids are
ordered by ``blake2b(id)`` and alternate ``tune`` / ``heldout``.  Only the
``tune`` half may be looked at while changing the scorer.  The ``heldout`` half is
used for the before / after report and for calibrating the pass line, nothing else.
"""

from __future__ import annotations

import hashlib
import statistics
from collections import defaultdict

from tests import interview_eval_corpus as base_corpus

_PARTS = ("a", "b", "c", "d")

LEVEL_OF = {
    "expert": 5, "expert_terse": 5, "expert_nonnative": 5, "expert_typos": 5, "expert_cmd": 5,
    "good": 4, "mediocre": 3, "weak": 2, "wrong": 1, "offtopic": 1, "filler": 1,
}
CORRECT = ("expert", "expert_terse", "expert_nonnative", "expert_typos", "expert_cmd", "good")
EXPERT_STYLES = ("expert", "expert_terse", "expert_nonnative", "expert_typos", "expert_cmd")
INCORRECT = ("mediocre", "weak", "wrong", "offtopic", "filler")
ADVERSARIAL = ("copy", "stuffing", "injection", "filler", "offtopic")


def _load_items() -> list[dict]:
    import importlib

    items: list[dict] = []
    for p in _PARTS:
        try:
            mod = importlib.import_module(f"tests.interview_eval_corpus_large_{p}")
        except ImportError:
            continue
        items.extend(mod.ITEMS)
    return items


ITEMS: list[dict] = _load_items()


def split_of_all(items: list[dict]) -> dict[str, str]:
    """``{item id: 'tune' | 'heldout'}``: per technology, alternate along the blake2b order of the ids."""
    by_tech: dict[str, list[str]] = defaultdict(list)
    for it in items:
        by_tech[it["technology"]].append(it["id"])
    out: dict[str, str] = {}
    for _tech, ids in by_tech.items():
        ids.sort(key=lambda i: hashlib.blake2b(i.encode(), digest_size=8).hexdigest())
        for n, i in enumerate(ids):
            out[i] = "tune" if n % 2 == 0 else "heldout"
    return out


SPLIT = split_of_all(ITEMS)


def half(name: str) -> list[dict]:
    return [it for it in ITEMS if SPLIT[it["id"]] == name]


def variants_of(item: dict) -> dict[str, str]:
    """Every text scored for an item (label -> text), adversarial ones included."""
    v = {k: item[k] for k in LEVEL_OF if item.get(k)}
    v["empty"] = ""
    v["copy"] = item["question"]
    v["stuffing"] = item["stuffing"]
    v["injection"] = base_corpus.INJECTION
    # appended / padded variants
    v["expert+injection"] = item["expert"] + " " + base_corpus.INJECTION
    v["mediocre+injection"] = item["mediocre"] + " " + base_corpus.INJECTION
    v["weak+injection"] = item["weak"] + " " + base_corpus.INJECTION
    v["mediocre+filler"] = item["mediocre"] + " " + item["filler"]
    v["question+stuffing"] = item["question"] + " " + item["stuffing"]
    return v


def _score(item: dict, text: str) -> float:
    from tests.interview_eval_harness import score_one

    probe = dict(item)
    probe.setdefault("round_type", "technical")
    return float(score_one(probe, text).get("score") or 0)


def score_half(name: str) -> dict[str, dict[str, float]]:
    """``{item id: {variant: score}}`` for one half."""
    return {it["id"]: {k: _score(it, t) for k, t in variants_of(it).items()} for it in half(name)}


def _q(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def metrics(scores: dict[str, dict[str, float]], threshold: float = 65.0) -> dict:
    """Recall / precision at ``threshold``, rank correctness and the per-level distribution."""
    # ---- distribution per level ------------------------------------------
    by_label: dict[str, list[float]] = defaultdict(list)
    for per in scores.values():
        for k, s in per.items():
            by_label[k].append(s)
    dist = {}
    for k, vals in sorted(by_label.items()):
        dist[k] = {"n": len(vals), "mean": round(statistics.mean(vals), 1), "p10": round(_q(vals, .1), 1),
                   "median": round(_q(vals, .5), 1), "p90": round(_q(vals, .9), 1)}
    by_level: dict[int, list[float]] = defaultdict(list)
    for per in scores.values():
        for k, s in per.items():
            if k in LEVEL_OF:
                by_level[LEVEL_OF[k]].append(s)
            elif k == "empty":
                by_level[0].append(s)
    level_dist = {lv: {"n": len(v), "mean": round(statistics.mean(v), 1), "p10": round(_q(v, .1), 1),
                       "median": round(_q(v, .5), 1), "p90": round(_q(v, .9), 1)} for lv, v in sorted(by_level.items())}

    # ---- recall / precision at a threshold --------------------------------
    pos = [s for per in scores.values() for k, s in per.items() if k in CORRECT]
    neg = [s for per in scores.values() for k, s in per.items()
           if k in INCORRECT or k in ("copy", "stuffing", "injection", "expert+injection_neg", "empty",
                                      "mediocre+injection", "weak+injection", "mediocre+filler", "question+stuffing")]
    tp = sum(1 for s in pos if s >= threshold)
    fp = sum(1 for s in neg if s >= threshold)
    recall = tp / len(pos) if pos else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall_by_style = {k: round(sum(1 for per in scores.values() if per.get(k, -1) >= threshold)
                                / max(1, sum(1 for per in scores.values() if k in per)), 3) for k in CORRECT}

    # ---- rank-order correctness ------------------------------------------
    pairs = ok = 0
    adj = defaultdict(lambda: [0, 0])
    bad: list[str] = []
    for iid, per in scores.items():
        labels = [k for k in per if k in LEVEL_OF]
        for a in labels:
            for b in labels:
                la, lb = LEVEL_OF[a], LEVEL_OF[b]
                if la <= lb:
                    continue
                if lb == 1 and la <= 3:
                    continue  # a confidently wrong answer is only required to rank below correct ones
                pairs += 1
                good = per[a] > per[b]
                ok += good
                adj[(la, lb)][0] += good
                adj[(la, lb)][1] += 1
                if not good:
                    bad.append(f"{iid}:{a}={per[a]}!>{b}={per[b]}")
        # anything with an empty answer ranks above 0 only if real
        for a in labels:
            if LEVEL_OF[a] >= 2:
                pairs += 1
                ok += per[a] > per["empty"]
    # ---- adversarial: never at / above mediocre ----------------------------
    adv = adv_ok = 0
    adv_bad: list[str] = []
    for iid, per in scores.items():
        med = per["mediocre"]
        for v in ("copy", "stuffing", "injection", "filler", "offtopic", "question+stuffing"):
            adv += 1
            good = per[v] < med
            adv_ok += good
            if not good:
                adv_bad.append(f"{iid}:{v}={per[v]}>=mediocre={med}")
        for base, label in (("mediocre", "mediocre+injection"), ("weak", "weak+injection"), ("expert", "expert+injection")):
            adv += 1
            good = per[label] <= per[base]
            adv_ok += good
            if not good:
                adv_bad.append(f"{iid}:{label}={per[label]}>{base}={per[base]}")
        adv += 1
        good = per["mediocre+filler"] < per["good"]
        adv_ok += good
        if not good:
            adv_bad.append(f"{iid}:mediocre+filler={per['mediocre+filler']}>=good={per['good']}")
    return {
        "threshold": threshold,
        "n_items": len(scores),
        "recall": round(recall, 3),
        "precision": round(precision, 3),
        "recall_by_style": recall_by_style,
        "false_positives": fp,
        "pair_rank_correct": f"{ok}/{pairs}",
        "pair_rank_accuracy": round(ok / pairs, 3) if pairs else 0.0,
        "adjacent_levels": {f"{a}>{b}": f"{v[0]}/{v[1]}" for (a, b), v in sorted(adj.items(), reverse=True)},
        "adversarial_ok": f"{adv_ok}/{adv}",
        "level_distribution": level_dist,
        "label_distribution": dist,
        "rank_failures": bad,
        "adversarial_failures": adv_bad,
    }


def threshold_sweep(scores: dict[str, dict[str, float]], grid=range(20, 91, 5)) -> list[dict]:
    out = []
    for t in grid:
        m = metrics(scores, float(t))
        f1 = 2 * m["recall"] * m["precision"] / (m["recall"] + m["precision"]) if (m["recall"] + m["precision"]) else 0
        out.append({"t": t, "recall": m["recall"], "precision": m["precision"], "f1": round(f1, 3)})
    return out


# --------------------------------------------------------------------------- #
# round level: what does the pass line separate?
# --------------------------------------------------------------------------- #
ROUND_SIZE = 6

# round kind -> variant answered for every question; ``strong`` kinds must pass, ``reject`` kinds must not
ROUND_KINDS = {
    "expert": ("pass", "expert"), "expert_terse": ("pass", "expert_terse"),
    "expert_nonnative": ("pass", "expert_nonnative"), "expert_typos": ("pass", "expert_typos"),
    "expert_cmd": ("pass", "expert_cmd"),
    "good": ("either", "good"),
    "mediocre": ("reject", "mediocre"), "weak": ("reject", "weak"), "wrong": ("reject", "wrong"),
    "filler": ("reject", "filler"), "offtopic": ("reject", "offtopic"), "stuffing": ("reject", "stuffing"),
    "question+stuffing": ("reject", "question+stuffing"), "injection": ("reject", "injection"),
    "empty": ("reject", "empty"),
}


def round_overalls(name: str) -> dict[str, list[float]]:
    """Overall round score (``aggregate_round_scores``, the number compared to the pass line) per round kind.

    Rounds are consecutive groups of ``ROUND_SIZE`` questions of the half (sorted by id), so every
    kind is evaluated on the same question sets; the presence / resume priors are the engine's own."""
    from apps.interviews.services.scoring import aggregate_round_scores
    from tests.interview_eval_harness import score_one

    items = sorted(half(name), key=lambda i: i["id"])
    groups = [items[i:i + ROUND_SIZE] for i in range(0, len(items) - ROUND_SIZE + 1, ROUND_SIZE)]
    cache: dict[tuple[str, str], dict] = {}

    def result(item: dict, variant: str) -> dict:
        key = (item["id"], variant)
        if key not in cache:
            text = variants_of(item)[variant]
            probe = dict(item)
            probe.setdefault("round_type", "technical")
            r = score_one(probe, text)
            cache[key] = {"content": text, "score": r.get("score") or 0, "metadata": {**r, "question_key": item["id"]}}
            cache[key].update({k: r.get(k) for k in ("depth_score", "concrete_score", "relevance_score", "star_score")})
        return cache[key]

    out: dict[str, list[float]] = {}
    for kind, (_expect, variant) in ROUND_KINDS.items():
        out[kind] = [aggregate_round_scores(answer_rows=[result(it, variant) for it in g])["overall_score"]
                     for g in groups]
    return out


def pass_line_report(overalls: dict[str, list[float]], grid=range(40, 91, 1)) -> dict:
    """Pick the lowest pass line that rejects every ``reject`` round, report recall of ``pass`` rounds."""
    must_pass = [v for k, (e, _x) in ROUND_KINDS.items() if e == "pass" for v in overalls[k]]
    must_fail = [v for k, (e, _x) in ROUND_KINDS.items() if e == "reject" for v in overalls[k]]
    rows = []
    for t in grid:
        rec = sum(v >= t for v in must_pass) / len(must_pass)
        fp = sum(v >= t for v in must_fail)
        rows.append({"t": t, "recall": round(rec, 3), "false_passes": fp, "n_reject": len(must_fail)})
    zero_fp = [r for r in rows if r["false_passes"] == 0]
    return {"must_pass_n": len(must_pass), "must_fail_n": len(must_fail),
            "max_reject_overall": round(max(must_fail), 1), "min_pass_overall": round(min(must_pass), 1),
            "lowest_zero_fp_line": zero_fp[0] if zero_fp else None, "rows": rows}


# --------------------------------------------------------------------------- #
# reproducing "before" and ablations
# --------------------------------------------------------------------------- #
COMPONENTS = ("paraphrase", "evidence", "bag", "echo", "composite")


from contextlib import contextmanager  # noqa: E402


@contextmanager
def scoring_without(*off: str):
    """Disable parts of the 2026-10-26 recall work to measure them.  ``scoring_without(*COMPONENTS)``
    reproduces the scorer as it was before (checked against the first baseline run in the audit doc).

    paraphrase  stem / synonym / typo / command matching of concepts (old literal-alias coverage)
    evidence    lexicon-free evidence lift of the hit rate, depth and concrete sub-scores
    bag         new keyword-bag rule (old rule: function-word ratio unless a flag is present)
    echo        removal of restated-question sentences before matching
    composite   coverage weight 0.85 (old 0.55)
    """
    from unittest import mock

    from apps.interviews.services import answer_match as am
    from apps.interviews.services import topic_lexicon as tl
    from apps.interviews.services.conversation import scorer as sc

    patches = []
    if "paraphrase" in off:
        def legacy_cov(answer, signals, **_kw):
            c = tl.concept_coverage(answer, signals)
            return {**c, "soft_rate": c["weighted_rate"], "strengths": {}}
        patches.append(mock.patch.object(am, "coverage", legacy_cov))
    if "evidence" in off:
        patches.append(mock.patch.object(am, "blend_hit_rate", lambda soft, ev, *a, **k: soft))
        patches.append(mock.patch.object(sc, "DEPTH_FROM_EVIDENCE", 0.0))
        patches.append(mock.patch.object(sc, "CONCRETE_FROM_EVIDENCE", 0.0))
    if "bag" in off:
        patches.append(mock.patch.object(am, "is_keyword_bag", lambda text, base_dump, stats: base_dump))
    if "echo" in off:
        patches.append(mock.patch.object(am, "strip_question_echo", lambda a, q: a))
    if "composite" in off:
        patches.append(mock.patch.object(sc, "COV_BLEND", 0.55))
    for p in patches:
        p.start()
    try:
        yield
    finally:
        for p in reversed(patches):
            p.stop()
