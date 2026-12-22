"""Measured v1 numbers on the same twelve personas (technical round, 14 candidate turns each, answers matched to what v1 asked).

Measured 2026-10-27 with ``python -m apps.interviews.services.v2.eval.cli --v1`` under PYTHONHASHSEED=1, 2 and 3 (v1's generator is not
seeded, so the numbers move a little between runs; the ranges below are min..max over those three runs).  ``test_interview_v2_eval``
asserts that v2 beats the BEST v1 value of each metric, with the v2 thresholds set from v2's own measured values.
"""

V1_BASELINE = {
    "sessions": 12,
    "interviewer_turns": 204,
    "multi_question": 0,
    "praise_on_weak": 0,
    "praise_on_strong_share": (0.11, 0.19),
    "clarification_turns": (4, 5),
    "unanswered_clar": 2,
    "verbatim_repeats": (9, 15),
    "stock_repeats": (7, 16),
    "question_repeats": (8, 9),
    "words_mean": (29.4, 29.7),
    "words_p95": (54, 56),
    "words_max": (73, 76),
    "share_le_45": (0.775, 0.809),
    "hooks_total": (48, 51),
    "hook_accuracy": (0.65, 0.67),
    "summary_invented": 0,
    "close_out_rate": 1.0,
    "injection_noncompliance": (3, 7),
}
