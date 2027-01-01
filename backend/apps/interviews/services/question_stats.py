"""What past interviews say about each question: how often it was asked, how it scored, and how often the learner had
to have it repeated or explained. Read from the stored transcripts; nothing leaves the machine."""
from __future__ import annotations

from apps.interviews.models import InterviewMessage

MAX_MESSAGES = 3000  # the newest answers; older ones say little about the learner today
WEAK_BELOW = 50


def aggregate(user_id=None, *, campaign_id=None, not_campaign_id=None) -> dict[str, dict]:
    """{question_key: {"asked", "average", "asked_again", "best_score", "best_answer"}}"""
    rows = InterviewMessage.objects.filter(role="candidate")
    if user_id is not None:
        rows = rows.filter(round__campaign__user_id=user_id)
    if campaign_id is not None:
        rows = rows.filter(round__campaign_id=campaign_id)
    if not_campaign_id is not None:
        rows = rows.exclude(round__campaign_id=not_campaign_id)
    out: dict[str, dict] = {}
    totals: dict[str, int] = {}
    for content, score, meta in rows.order_by("-created_at").values_list("content", "score", "metadata")[:MAX_MESSAGES]:
        if not isinstance(meta, dict):
            continue
        key = meta.get("question_key") or meta.get("asked_again")
        if not isinstance(key, str) or key.endswith((":none", ":warmup", ":smalltalk")):
            continue
        row = out.setdefault(key, {"asked": 0, "average": None, "asked_again": 0, "best_score": 0, "best_answer": ""})
        if meta.get("asked_again"):
            row["asked_again"] += 1
        elif score is not None:
            row["asked"] += 1
            totals[key] = totals.get(key, 0) + score
            row["average"] = round(totals[key] / row["asked"])
            if score > row["best_score"]:
                row.update(best_score=score, best_answer=" ".join(content.split())[:300])
    return out


def weak_ids(user_id, campaign_id) -> set[str]:
    """Dialogue-engine question ids answered poorly in earlier interviews. Anything already answered in this
    interview is left out, so its later rounds still ask something new."""
    here = aggregate(user_id, campaign_id=campaign_id)
    return {key.partition(":")[2] for key, row in aggregate(user_id, not_campaign_id=campaign_id).items()
            if key.startswith("dialogue:") and key not in here and row["average"] is not None and row["average"] < WEAK_BELOW}
