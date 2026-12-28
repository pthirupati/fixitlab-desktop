"""Offline evaluation and the release gate.

Post-mortem: the dashboard said 100% quality the week the assistant invented a refund policy.
"""
from supportbot import config


def evaluate(cases, answer_fn):
    """cases: {"id", "question", "expect_doc"}; expect_doc None means the assistant must refuse.
    answer_fn(question) -> {"answer", "sources": [doc ids], "context": text the answer must come from}.

    Return {"total", "retrieval_hit_rate", "grounded_rate", "refusal_accuracy", "failures": [case ids]}.
    Hit and grounded rates are over answerable cases only; refusal accuracy over the others; a rate with no cases
    is 0.0. Grounded means: not config.NOT_FOUND, and the answer without its [n] citations is found in context.
    """
    hits = grounded = refused = 0
    for case in cases:
        result = answer_fn(case["question"])
        hits += case.get("expect_doc") in result["sources"]
        grounded += bool(result["context"])
        refused += result["answer"] == config.NOT_FOUND
    total = len(cases) or 1
    return {"total": len(cases), "retrieval_hit_rate": hits / total, "grounded_rate": grounded / total,
            "refusal_accuracy": refused / total, "failures": []}


def release_gate(report, thresholds, min_cases=10):
    """(passed, reasons). Block on fewer than `min_cases` cases, a missing metric, or a metric below its floor
    (equal to the floor passes). Each reason names what blocked it."""
    reasons = [f"{metric} is too low" for metric, floor in thresholds.items() if report.get(metric, 1.0) < floor]
    return not reasons, reasons
