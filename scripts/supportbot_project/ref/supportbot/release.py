"""Decide what happens to a canary release."""


def canary_decision(baseline, canary, change):
    """('promote' | 'hold' | 'rollback', reason).

    baseline and canary: {'image', 'requests', 'error_rate', 'p95_ms', 'grounded_rate'}; change: {'id', 'state', 'image'}.
    """
    image = canary.get("image", "")
    if not change or change.get("state") != "approved":
        return "hold", "no approved change request"
    if image != change.get("image") or image.endswith(":latest") or ":" not in image.rsplit("/", 1)[-1]:
        return "hold", "the running image is not the pinned image in the change"
    if canary.get("requests", 0) < 100:
        return "hold", "not enough traffic to judge"
    if canary["error_rate"] > baseline["error_rate"] + 0.02:
        return "rollback", "error rate regressed"
    if canary["p95_ms"] > baseline["p95_ms"] * 1.2:
        return "rollback", "latency regressed"
    if canary["grounded_rate"] < baseline["grounded_rate"] - 0.03:
        return "rollback", "answer quality regressed"
    return "promote", f"healthy under {change.get('id')}"
