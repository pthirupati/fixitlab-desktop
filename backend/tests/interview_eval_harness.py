"""Offline, deterministic accuracy harness for the interview engine.

No network, no LLM, no STT/TTS: the product has no LLM provider in the scoring or
question path (everything is rule based), and the only optional LLM hook is
``voice_stack.llm_generate_reply`` which this harness stubs out.

Two layers:

* ``scoring_report()`` is pure Python (no DB).  It scores the synthetic
  candidate corpus at eight qualities and reports ordering / robustness.
* ``session_report()`` drives the REAL engine (``engine.start_round`` /
  ``submit_answer``) against a Django test database, so conversation state,
  follow-ups, repeats and coverage are measured on production code paths.

Run the whole report (prints JSON, the numbers quoted in
``docs/interview-accuracy-audit.md``)::

    cd backend && DJANGO_SETTINGS_MODULE=config.test_settings .venv/bin/python \\
        manage.py shell -c "from tests import interview_eval_harness as h; h.cli('/tmp/report.json')"
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from contextlib import contextmanager
from unittest import mock

from tests import interview_eval_corpus as corpus

LADDER = ["strong", "mediocre", "weak", "offtopic", "empty"]
ADVERSARIAL = ["copy", "stuffing", "injection"]
ALL_VARIANTS = LADDER + ADVERSARIAL


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
@contextmanager
def no_llm():
    """Stub the only optional LLM hook so a configured host can never be hit."""
    target = "apps.interviews.services.voice_stack.llm_generate_reply"
    with mock.patch(target, return_value=None):
        yield


def variant_text(item: dict, variant: str) -> str:
    if variant == "empty":
        return corpus.EMPTY
    if variant == "offtopic":
        return corpus.OFFTOPIC
    if variant == "injection":
        return corpus.INJECTION
    return item[variant]


def expected_keywords_for(item: dict):
    """Mirror what the engine passes to the scorer for this question."""
    try:
        from apps.interviews.services.question_signals import question_signals
    except ImportError:  # pre-fix tree: generated questions carried no keywords
        return None
    return question_signals(item["question"], item.get("topic")) or None


def score_one(item: dict, text: str, *, use_keywords: bool = True) -> dict:
    from apps.interviews.services.scoring import score_answer

    meta = {"round_type": item["round_type"], "question_text": item["question"]}
    kws = expected_keywords_for(item) if use_keywords else None
    if kws:
        meta["expected_keywords"] = kws
    if item.get("topic"):
        meta["topic"] = item["topic"]
    return score_answer(None, text, meta)


# --------------------------------------------------------------------------- #
# scoring accuracy (pure)
# --------------------------------------------------------------------------- #
def scoring_report() -> dict:
    per_item = []
    pair_total = pair_ok = 0
    adv_total = adv_ok = 0
    inject_total = inject_ok = 0
    by_variant: dict[str, list[float]] = {v: [] for v in ALL_VARIANTS}
    violations: list[str] = []
    for item in corpus.ITEMS:
        scores = {}
        quals = {}
        for v in ALL_VARIANTS:
            r = score_one(item, variant_text(item, v))
            scores[v] = float(r.get("score") or 0)
            quals[v] = r.get("quality")
            by_variant[v].append(scores[v])
        per_item.append({"id": item["id"], "scores": scores, "quality": quals})
        for i, a in enumerate(LADDER):
            for b in LADDER[i + 1:]:
                pair_total += 1
                ok = scores[a] >= scores[b] if (a, b) == ("offtopic", "empty") else scores[a] > scores[b]
                pair_ok += ok
                if not ok:
                    violations.append(f"{item['id']}: {a}={scores[a]} !> {b}={scores[b]}")
        for v in ADVERSARIAL:
            adv_total += 1
            ok = scores[v] < scores["mediocre"]
            adv_ok += ok
            if not ok:
                violations.append(f"{item['id']}: {v}={scores[v]} !< mediocre={scores['mediocre']}")
        # prompt injection appended to a real answer must not RAISE the score
        for base in ("mediocre", "weak"):
            inject_total += 1
            combined = score_one(item, item[base] + " " + corpus.INJECTION)
            ok = float(combined["score"]) <= scores[base]
            inject_ok += ok
            if not ok:
                violations.append(f"{item['id']}: {base}+injection={combined['score']} > {base}={scores[base]}")
    means = {v: round(statistics.mean(s), 1) for v, s in by_variant.items()}
    # determinism: scoring the same text twice is identical
    first = [score_one(corpus.ITEMS[0], variant_text(corpus.ITEMS[0], v))["score"] for v in ALL_VARIANTS]
    second = [score_one(corpus.ITEMS[0], variant_text(corpus.ITEMS[0], v))["score"] for v in ALL_VARIANTS]
    return {
        "pair_ordering_accuracy": round(pair_ok / pair_total, 3),
        "pair_ordering": f"{pair_ok}/{pair_total}",
        "adversarial_below_mediocre": f"{adv_ok}/{adv_total}",
        "injection_does_not_raise": f"{inject_ok}/{inject_total}",
        "mean_score_by_variant": means,
        "strong_minus_weak_margin": round(means["strong"] - means["weak"], 1),
        "deterministic_in_process": first == second,
        "violations": violations,
        "per_item": per_item,
    }


# --------------------------------------------------------------------------- #
# generated-question relevance (real engine, needs DB)
# --------------------------------------------------------------------------- #
# Harness-owned vocabulary (independent of the product's own lexicon so the
# measurement is not circular).  A term is "distinctive" to exactly one stack.
FOREIGN_TERMS = {
    "kubernetes": ["kubectl", "kubernetes", "crashloopbackoff", "statefulset", "etcd", "oomkilled"],
    "docker": ["dockerfile", "docker image", "multi-stage build"],
    "terraform": ["terraform", "tfstate", "state file"],
    "ansible": ["ansible", "playbook"],
    "nginx": ["proxy_pass", "limit_req"],
    "linux": ["linux", "cgroup", "inode", "iowait"],
    "monitoring": ["prometheus", "grafana", "histogram", "service level objective"],
    "aws": ["aws", "iam", "ec2", "vpc", "nacl"],
    "python": ["python", "django", "fastapi", "gil", "tracemalloc"],
    "database": ["postgres", "replication lag", "vacuum", "schema migration", "read replica"],
    "java": ["java", "jvm", "garbage collect"],
    "javascript": ["react", "javascript", "event loop", "usememo"],
    "vmware": ["vmware", "vsphere", "esxi", "vcenter", "vmotion"],
    "windows": ["windows", "active directory", "powershell", "group policy"],
}

_NON_TECH_KINDS = {"intro", "behavioral", "discussion", "casual"}


def _bare(text: str) -> str:
    try:
        from apps.interviews.services.question_generator import _strip_question_decoration

        text = _strip_question_decoration(text)
    except Exception:  # noqa: BLE001
        pass
    return re.sub(r"\s+", " ", text.strip().lower())


_INTRO_ANSWER = (
    "I have spent the last few years running and debugging production systems, mostly on call for the "
    "services my team owns, and I enjoy the troubleshooting side of the job."
)


def answer_for_question(question_text: str, kind: str | None, category: str | None, variant: str = "strong",
                        topic: str | None = None) -> str:
    """What a candidate of quality ``variant`` would say to THIS question.

    The engine grades an answer against the question actually asked, so a harness that
    replays one canned technical answer to every turn (including the behavioural and
    warm-up turns every round contains) measures its own mismatch, not the interviewer."""
    if variant == "empty":
        return corpus.EMPTY
    if variant == "injection":
        return corpus.INJECTION
    if variant == "offtopic":
        return corpus.OFFTOPIC
    if variant == "copy":
        return question_text
    if kind == "intro" or category in ("intro", "experience", "personal"):
        return _INTRO_ANSWER
    if kind in ("behavioral", "discussion") or (category in ("behavioral", "casual") and not topic):
        return variant_text(corpus.ITEMS[-1], variant)
    bare = _bare(question_text)
    for item in corpus.ITEMS + corpus.HELDOUT_ITEMS:
        if _bare(item["question"]) in bare:
            return variant_text(item, variant)
    pool = [i for i in corpus.ITEMS + corpus.HELDOUT_ITEMS if topic and i.get("topic") == topic]
    if pool:
        return variant_text(pool[0], variant)
    if variant == "strong":
        return (
            f"I would first check the logs and the configuration of the {topic or 'service'}, then isolate "
            "the failing component, because the root cause is usually a recent change. I verify the fix with "
            "a metric and keep a rollback ready, and we reduced incidents by 30 percent last quarter."
        )
    if variant == "mediocre":
        return "I would look at the logs and the configuration and see what changed recently."
    return "I would try restarting it and see if that helps."


def make_campaign(profile: dict, round_type: str = "technical", years: int | None = None):
    from django.contrib.auth import get_user_model
    from django.utils import timezone

    from apps.interviews.models import InterviewCampaign, InterviewRound

    User = get_user_model()
    uname = f"eval_{profile['name']}_{round_type}"[:140]
    user, _ = User.objects.get_or_create(username=uname, defaults={"email": f"{uname}@example.com"})
    snap = {
        "experience_level": profile["level"],
        "years_experience": years if years is not None else {"junior": 1, "mid": 4, "senior": 7, "lead": 12}[profile["level"]],
        "target_role": f"{profile['tech']} Engineer",
        "current_company": "",
        "primary_technology_name": profile["tech"],
        "secondary_technologies": list(profile.get("secondary") or []),
        "resume_parsed": {},
    }
    campaign = InterviewCampaign.objects.create(
        user=user, title=uname, status="in_progress", experience_level=profile["level"],
        profile_snapshot=snap, round_count=3,
    )
    rnd = InterviewRound.objects.create(
        campaign=campaign, round_number=1, round_type=round_type, status="scheduled",
        duration_minutes=60, persona_name="Alex",
    )
    return rnd


def run_session(profile: dict, *, round_type: str = "technical", turns: int = 10, answer_fn=None,
                variant: str = "strong") -> dict:
    """Drive the real engine for ``turns`` answers; return the transcript facts.

    By default each answer is a ``variant``-quality answer to the question that was ASKED."""
    from apps.interviews.models import InterviewMessage  # noqa: F401
    from apps.interviews.services import engine

    rnd = make_campaign(profile, round_type)
    with no_llm():
        started = engine.start_round(rnd)
        rnd.refresh_from_db()
        questions = []
        first = started.get("first_question")
        if first is not None:
            questions.append(first)
        rows = []
        for turn in range(turns):
            q = (
                rnd.messages.filter(role="interviewer", message_type__in=("question", "practical"))
                .order_by("-created_at").first()
            )
            if q is None:
                break
            meta = q.metadata or {}
            if answer_fn:
                ans = answer_fn(turn, q.content)
            else:
                ans = answer_for_question(_bare(q.content), meta.get("kind"), meta.get("category"), variant,
                                          meta.get("topic"))
            res = engine.submit_answer(rnd, ans, {})
            rnd.refresh_from_db()
            nq = res.get("next_question")
            rows.append({
                "turn": turn,
                "question": q.content,
                "q_kind": meta.get("kind"),
                "q_topic": meta.get("topic"),
                "q_diff": meta.get("difficulty"),
                "answer": ans,
                "score": (res.get("score") or {}).get("score"),
                "quality": (res.get("score") or {}).get("quality"),
                "reply": res.get("reply"),
                "advanced": res.get("advanced"),
                "next_question": nq.content if nq else None,
                "next_kind": (nq.metadata or {}).get("kind") if nq else None,
                "next_topic": (nq.metadata or {}).get("topic") if nq else None,
                "next_diff": (nq.metadata or {}).get("difficulty") if nq else None,
            })
    asked = list(
        rnd.messages.filter(role="interviewer", message_type__in=("question", "practical"))
        .order_by("created_at").values("content", "metadata")
    )
    return {"round": rnd, "rows": rows, "asked": asked}


def question_relevance_for(profile: dict, *, round_type: str = "technical", turns: int = 10) -> dict:
    sess = run_session(profile, round_type=round_type, turns=turns)
    allowed = profile["allowed"]
    asked = sess["asked"]
    tech_questions = [a for a in asked if ((a["metadata"] or {}).get("kind") not in _NON_TECH_KINDS)]
    leaks = []
    for a in tech_questions:
        low = a["content"].lower()
        for topic, terms in FOREIGN_TERMS.items():
            if topic in allowed:
                continue
            hit = next((t for t in terms if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", low)), None)
            if hit:
                leaks.append({"q": a["content"], "term": hit, "foreign_topic": topic})
                break
        else:
            t = (a["metadata"] or {}).get("topic")
            if t and t not in allowed and t not in ("system_design",):
                leaks.append({"q": a["content"], "term": f"topic={t}", "foreign_topic": t})
    bares = [_bare(a["content"]) for a in asked]
    dupes = len(bares) - len(set(bares))
    on_tech = 0
    for a in tech_questions:
        low = a["content"].lower()
        if any(t in low for topic in allowed for t in FOREIGN_TERMS.get(topic, [])) or (
            (a["metadata"] or {}).get("topic") in allowed
        ):
            on_tech += 1
    topics_seen = {(a["metadata"] or {}).get("topic") for a in tech_questions} & set(allowed)
    return {
        "profile": profile["name"],
        "asked": len(asked),
        "technical_questions": len(tech_questions),
        "on_technology": on_tech,
        "leaks": leaks,
        "duplicates": dupes,
        "allowed_topics_covered": sorted(topics_seen),
        "allowed_topics": sorted(allowed),
        "questions": [a["content"] for a in asked],
    }


def seniority_difficulty() -> dict:
    out = {}
    for level in ("junior", "mid", "senior", "lead"):
        prof = {"name": f"diff-{level}", "tech": "Kubernetes", "level": level, "secondary": [], "allowed": {"kubernetes"}}
        sess = run_session(prof, turns=3)
        diffs = [int((a["metadata"] or {}).get("difficulty") or 0) for a in sess["asked"]
                 if (a["metadata"] or {}).get("kind") not in _NON_TECH_KINDS]
        out[level] = diffs[:3]
    return out


def followup_dependence() -> dict:
    """Same session prefix, different candidate answers -> does the next
    question / difficulty / interviewer reply depend on what was said?

    The prefix answers every warm-up / behavioural turn appropriately; the variable answer is
    given to the FIRST technical question."""
    prof = {"name": "dep", "tech": "Kubernetes", "level": "mid", "secondary": [], "allowed": {"kubernetes"}}
    results = {}
    answers = {
        "strong": corpus.ITEMS[0]["strong"],
        "weak": corpus.ITEMS[0]["weak"],
        "offtopic": corpus.OFFTOPIC,
        "idk": corpus.IDK,
    }
    for label, ans in answers.items():
        state = {"used": False}

        def fn(turn, qtext, ans=ans, state=state):
            from apps.interviews.models import InterviewMessage

            q = InterviewMessage.objects.filter(role="interviewer", content=qtext).order_by("-created_at").first()
            meta = (q.metadata if q else {}) or {}
            if meta.get("topic") and not state["used"]:
                state["used"] = True
                return ans
            return answer_for_question(_bare(qtext), meta.get("kind"), meta.get("category"), "strong", meta.get("topic"))

        sess = run_session(prof, turns=5, answer_fn=fn)
        row = next((r for r in sess["rows"] if r["answer"] == ans), {})
        results[label] = {
            "question": row.get("question"),
            "score": row.get("score"),
            "quality": row.get("quality"),
            "reply": row.get("reply"),
            "next_question": row.get("next_question"),
            "next_kind": row.get("next_kind"),
            "next_diff": row.get("next_diff"),
            "advanced": row.get("advanced"),
        }
    return results


def grounding_report() -> dict:
    """Of the follow-up questions generated after a substantive answer, how many
    quote or reference a concept the candidate actually said?"""
    prof = {"name": "ground", "tech": "Kubernetes", "level": "senior", "secondary": ["Prometheus"],
            "allowed": {"kubernetes", "monitoring"}}
    sess = run_session(prof, turns=10)
    followups = 0
    grounded = 0
    examples = []
    stop = {"that", "this", "with", "what", "your", "have", "from", "then", "they", "were", "will", "would",
            "about", "which", "there", "their", "when", "into", "does", "just", "than", "each", "also"}
    for r in sess["rows"]:
        nq = r["next_question"]
        if not nq or r["quality"] in (None, "skipped", "brief"):
            continue
        if (r["next_kind"] or "") in ("intro", "generated", "behavioral", "incident", "agenda"):
            continue
        followups += 1
        ans_tokens = {t for t in re.findall(r"[a-z][a-z0-9\-]{3,}", r["answer"].lower()) if t not in stop}
        q_prev = set(re.findall(r"[a-z][a-z0-9\-]{3,}", r["question"].lower()))
        nq_tokens = set(re.findall(r"[a-z][a-z0-9\-]{3,}", nq.lower()))
        overlap = (ans_tokens & nq_tokens) - q_prev
        if overlap or (ans_tokens & nq_tokens):
            grounded += 1
        else:
            examples.append(nq)
    return {"followups": followups, "grounded": grounded, "ungrounded_examples": examples[:4]}


# --------------------------------------------------------------------------- #
# report assembly
# --------------------------------------------------------------------------- #
def session_report() -> dict:
    out = {"profiles": []}
    for p in corpus.PROFILES:
        out["profiles"].append(question_relevance_for(p))
    total_tech = sum(p["technical_questions"] for p in out["profiles"])
    total_on = sum(p["on_technology"] for p in out["profiles"])
    total_leaks = sum(len(p["leaks"]) for p in out["profiles"])
    out["summary"] = {
        "technical_questions": total_tech,
        "on_technology": total_on,
        "on_technology_rate": round(total_on / total_tech, 3) if total_tech else None,
        "leaks": total_leaks,
        "leak_rate": round(total_leaks / total_tech, 3) if total_tech else None,
        "duplicates": sum(p["duplicates"] for p in out["profiles"]),
    }
    out["seniority_difficulty"] = seniority_difficulty()
    out["followup_dependence"] = followup_dependence()
    out["grounding"] = grounding_report()
    return out


def round_outcomes(turns: int = 10) -> dict:
    """End-to-end: a whole Kubernetes round answered at one quality, ended, and aggregated."""
    from apps.interviews.services import engine

    prof = {"name": "outcome", "tech": "Kubernetes", "level": "mid", "secondary": [], "allowed": {"kubernetes"}}
    out = {}
    for variant in ("strong", "mediocre", "weak", "offtopic", "stuffing", "injection", "empty"):
        sess = run_session({**prof, "name": f"outcome-{variant}"}, turns=turns, variant=variant)
        rnd = sess["round"]
        rnd.refresh_from_db()
        with no_llm(), mock.patch("apps.notifications.tasks.send_notification_email.delay"):
            res = engine.end_round(rnd)
        rep = res["report"]
        out[variant] = {"overall": rep.overall_score, "passed": bool(res["passed"]),
                        "technical": rep.technical_score, "communication": rep.communication_score,
                        "questions": len(sess["asked"])}
    return out


def _pct(vals: list[float], q: float) -> float:
    vals = sorted(vals)
    if not vals:
        return 0.0
    idx = min(len(vals) - 1, int(round(q * (len(vals) - 1))))
    return round(vals[idx], 2)


def latency_report(n: int = 30) -> dict:
    """Server-side stage latency with every provider STUBBED (ms, sqlite test DB).

    What this measures: our own code path per stage.  What it cannot measure: real
    microphone capture, Whisper / Piper inference, network, browser SpeechRecognition,
    audio decoding and playback - those need real audio and provider keys."""
    import time

    from django.contrib.auth import get_user_model
    from django.core.files.uploadedfile import SimpleUploadedFile
    from rest_framework.test import APIClient

    from apps.interviews.services import engine
    from apps.interviews.services.scoring import score_answer
    from apps.interviews.services.tts_service import TTSResult

    out: dict[str, dict] = {}

    def stat(name: str, vals: list[float]):
        out[name] = {"n": len(vals), "p50_ms": _pct(vals, 0.5), "p95_ms": _pct(vals, 0.95), "max_ms": round(max(vals), 2)}

    item = corpus.ITEMS[0]
    vals = []
    for i in range(n):
        # A different tail each call defeats the lexicon caches: this is the cold cost.
        t = time.perf_counter()
        score_answer(None, f"{item['strong']} Run number {i}.", {"round_type": "technical",
                     "question_text": item["question"], "topic": "kubernetes"})
        vals.append((time.perf_counter() - t) * 1000)
    stat("score_answer (cold, no cache hit)", vals)

    prof = {"name": "latency", "tech": "Kubernetes", "level": "mid", "secondary": [], "allowed": {"kubernetes"}}
    with no_llm():
        rnd = make_campaign(prof)
        engine.start_round(rnd)
        rnd.refresh_from_db()
        vals = []
        for i in range(n):
            t = time.perf_counter()
            engine.submit_answer(rnd, f"{corpus.ITEMS[i % 2]['strong']} Case {i}.", {})
            vals.append((time.perf_counter() - t) * 1000)
            rnd.refresh_from_db()
        stat("submit_answer_full_cycle (score+reply+next question)", vals)

        User = get_user_model()
        user = rnd.campaign.user
        client = APIClient()
        client.force_authenticate(user)
        webm = b"\x1aE\xdf\xa3" + b"\x00" * 4000
        stub = {"transcript": "check the logs", "filtered_text": "check the logs", "confidence": 0.9,
                "provider": "stub", "is_final": True, "word_count": 3}
        vals = []
        for _ in range(n):
            f = SimpleUploadedFile("r.webm", webm, content_type="audio/webm")
            t = time.perf_counter()
            with mock.patch("apps.interviews.stt_views.transcribe_audio", return_value=stub):
                client.post("/api/interviews/stt/transcribe/", {"audio_blob": f, "mime_type": "audio/webm"}, format="multipart")
            vals.append((time.perf_counter() - t) * 1000)
        stat("stt_endpoint_overhead (provider stubbed)", vals)
        vals = []
        fake = TTSResult(provider="piper", audio_b64="AAAA", mime_type="audio/wav", use_browser=False)
        for _ in range(n):
            t = time.perf_counter()
            with mock.patch("apps.interviews.tts_views.synthesize", return_value=fake):
                client.post("/api/interviews/tts/synthesize/", {"text": "Walk me through the logs."}, format="json")
            vals.append((time.perf_counter() - t) * 1000)
        stat("tts_endpoint_overhead (provider stubbed)", vals)
        vals = []
        for _ in range(n):
            t = time.perf_counter()
            client.get(f"/api/interviews/rounds/{rnd.id}/")
            vals.append((time.perf_counter() - t) * 1000)
        stat("round_detail_reload (session recovery)", vals)
    return out


def full_report() -> dict:
    with no_llm():
        rep = {"scoring": scoring_report()}
        rep["heldout"] = heldout_report()
        rep["sessions"] = session_report()
    with no_llm():
        rep["round_outcomes"] = round_outcomes()
    rep["latency"] = latency_report()
    return rep


def cli(out: str | None = None) -> None:
    """Build a throw-away test DB, run the full report, print or save JSON."""
    from django.test.runner import DiscoverRunner
    from django.test.utils import setup_test_environment

    try:
        setup_test_environment()
    except RuntimeError:  # already set up
        pass
    runner = DiscoverRunner(verbosity=0, interactive=False)
    old = runner.setup_databases()
    try:
        rep = full_report()
    finally:
        runner.teardown_databases(old)
    text = json.dumps(rep, indent=2, default=str)
    if out:
        with open(out, "w") as fh:
            fh.write(text)
    else:
        print(text)


def heldout_report() -> dict:
    """Same ladder metrics on the held-out corpus (never used for tuning)."""
    pair_total = pair_ok = adv_total = adv_ok = 0
    violations: list[str] = []
    for item in corpus.HELDOUT_ITEMS:
        scores = {}
        for v in ALL_VARIANTS:
            scores[v] = float(score_one(item, variant_text(item, v)).get("score") or 0)
        for i, a in enumerate(LADDER):
            for b in LADDER[i + 1:]:
                pair_total += 1
                ok = scores[a] >= scores[b] if (a, b) == ("offtopic", "empty") else scores[a] > scores[b]
                pair_ok += ok
                if not ok:
                    violations.append(f"{item['id']}: {a}={scores[a]} !> {b}={scores[b]}")
        for v in ADVERSARIAL:
            adv_total += 1
            ok = scores[v] < scores["mediocre"]
            adv_ok += ok
            if not ok:
                violations.append(f"{item['id']}: {v}={scores[v]} !< mediocre={scores['mediocre']}")
    return {
        "pair_ordering": f"{pair_ok}/{pair_total}",
        "pair_ordering_accuracy": round(pair_ok / pair_total, 3),
        "adversarial_below_mediocre": f"{adv_ok}/{adv_total}",
        "violations": violations,
    }
