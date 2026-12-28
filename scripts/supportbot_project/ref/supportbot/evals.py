"""Offline evaluation and the release gate."""
import re

from supportbot import config


def _plain(text):
    return " ".join(re.sub(r"\[\d+\]", "", text).split())


def evaluate(cases, answer_fn):
    """Cases with `expect_doc` must be answered from that document; cases without one must be refused."""
    hits, grounded, refused, answerable, unanswerable, failures = 0, 0, 0, 0, 0, []
    for case in cases:
        result = answer_fn(case["question"])
        answer = result["answer"]
        if case.get("expect_doc"):
            answerable += 1
            hit = case["expect_doc"] in result["sources"]
            quoted = _plain(answer)
            support = answer != config.NOT_FOUND and bool(quoted) and quoted in _plain(result["context"])
            hits += hit
            grounded += support
            if not (hit and support):
                failures.append(case["id"])
        else:
            unanswerable += 1
            ok = answer == config.NOT_FOUND
            refused += ok
            if not ok:
                failures.append(case["id"])
    return {"total": len(cases), "retrieval_hit_rate": hits / answerable if answerable else 0.0,
            "grounded_rate": grounded / answerable if answerable else 0.0,
            "refusal_accuracy": refused / unanswerable if unanswerable else 0.0, "failures": failures}


def release_gate(report, thresholds, min_cases=10):
    """(passed, reasons). Too few cases or a missing metric blocks the release."""
    reasons = []
    if report.get("total", 0) < min_cases:
        reasons.append(f"only {report.get('total', 0)} cases, need {min_cases}")
    for metric, floor in thresholds.items():
        value = report.get(metric)
        if value is None:
            reasons.append(f"{metric} is missing")
        elif value < floor:
            reasons.append(f"{metric} {value:.2f} is below {floor:.2f}")
    return not reasons, reasons
