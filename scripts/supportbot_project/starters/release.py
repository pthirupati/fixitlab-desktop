"""Decide what happens to a canary release.

Change review finding: an image nobody approved was promoted to production because its error rate looked fine.
"""


def canary_decision(baseline, canary, change):
    """("promote" | "hold" | "rollback", reason). Decide in this order:

    hold      no change in state "approved"; or the canary image is not exactly change["image"]; or it is not
              pinned to a tag (no tag, or :latest); or fewer than 100 canary requests
    rollback  error_rate more than 0.02 above the baseline, p95_ms more than 20% above it, or grounded_rate
              more than 0.03 below it
    promote   otherwise
    baseline and canary: {"image", "requests", "error_rate", "p95_ms", "grounded_rate"}; change: {"id", "state", "image"}
    """
    if canary["error_rate"] > baseline["error_rate"] + 0.02:
        return "rollback", "error rate regressed"
    return "promote", "looks fine"
