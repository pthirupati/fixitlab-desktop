"""Score trend per topic: how answers on one subject went, interview after interview."""

from __future__ import annotations

from apps.interviews.models import InterviewMessage

MAX_POINTS = 12
MAX_TOPICS = 20


def _topic_of(message) -> str:
    meta = message.metadata if isinstance(message.metadata, dict) else {}
    topic = str(meta.get("topic") or meta.get("category") or "").strip()
    return "" if topic in ("intro", "warmup", "greeting") else topic.replace("_", " ")


def topic_trend(user) -> list[dict]:
    """``[{topic, points: [{round_id, date, score}], latest, change}]``, the most practised topics first."""
    rows = (InterviewMessage.objects.filter(round__campaign__user=user, round__status__in=("completed", "failed"))
            .order_by("round__started_at", "round_id", "created_at")
            .only("round_id", "role", "score", "metadata", "message_type", "created_at"))
    topic, current_round = "", None
    scores: dict[tuple[str, object], list] = {}
    for m in rows.iterator():
        if m.round_id != current_round:
            topic, current_round = "", m.round_id
        if m.role == "interviewer":
            if m.message_type in ("question", "practical"):
                topic = _topic_of(m)
        elif m.role == "candidate" and topic and m.score is not None:
            scores.setdefault((topic, m.round_id), []).append((m.score, m.created_at))
    topics: dict[str, list] = {}
    for (name, round_id), values in scores.items():
        topics.setdefault(name, []).append({
            "round_id": str(round_id), "date": values[0][1].date().isoformat(),
            "score": round(sum(v for v, _ in values) / len(values)),
        })
    out = []
    for name, points in topics.items():
        points.sort(key=lambda p: p["date"])
        out.append({"topic": name, "points": points[-MAX_POINTS:], "latest": points[-1]["score"],
                    "change": points[-1]["score"] - points[0]["score"]})
    out.sort(key=lambda t: (-len(t["points"]), t["topic"]))
    return out[:MAX_TOPICS]
