"""Run the same simulated candidates through the v1 engine (needs Django + a test database) for the side-by-side table.

v1 asks free-text generated questions, so the candidate's answer bank is chosen by classifying the question TEXT that v1 actually asked
(``v1_question_id``); this fixes the old evaluation problem of answers that did not match the question.  The candidate then answers
exactly like it does for v2 (same persona code), so any difference in the metrics comes from the interviewer.
"""

from __future__ import annotations

import re
from typing import Any

from . import metrics as M
from .candidates import PERSONAS, Turn

_RULES: list[tuple[str, str, str]] = [
    (r"tell me (?:a bit )?about yourself|your background|walk me through your (?:career|background)", "hr.warm.intro", "warmup"),
    (r"most recent role|current role|day[- ]to[- ]day", "hr.current_role", "hr"),
    (r"culture|team environment", "hr.culture", "hr"),
    (r"driving your search|why are you looking|leaving", "hr.why_leaving", "hr"),
    (r"two years|say yes to an offer|what would make you say", "hr.motivation", "hr"),
    (r"manager who got the best", "hm.managed_style", "hm"),
    (r"hooked|geek out|excited about|side projects|hobbies", "tech.warm.enjoy", "warmup"),
    (r"feedback", "beh.feedback.high", "star"),
    (r"changed the technical direction|without formal authority|influence", "beh.influence.high", "star"),
    (r"vendor|breaching sla|cross-functional", "hm.stakeholders.high", "hm"),
    (r"disagree|conflict|teammate|colleague|pushback", "beh.conflict.high", "star"),
    (r"mistake|failure|failed|went wrong", "beh.failure.high", "star"),
    (r"mentor|coach|junior", "beh.mentoring.high", "star"),
    (r"deadline|under pressure|tight", "beh.deadline.high", "star"),
    (r"customer|user feedback|stakeholder", "beh.customer.high", "star"),
    (r"error budget|\bslo\b|\bsli\b|service level", "tech.sre.slo-basics", "tech_opener"),
    (r"post-?mortem|blameless", "tech.sre.blameless-review", "tech_opener"),
    (r"major incident|several teams|incident commander|leading an incident", "tech.sre.major-incident", "tech_opener"),
    (r"rollback trigger|rolling|canary|blue[- ]green|deployment strateg", "tech.devops.deploy-strategies", "tech_opener"),
    (r"statefulset", "tech.kubernetes.stateful-workloads", "tech_opener"),
    (r"crash ?loop|crashing", "tech.kubernetes.crashloop", "tech_opener"),
    (r"readiness|liveness|probe", "tech.kubernetes.probes", "tech_opener"),
    (r"kubectl apply|what actually happens when you run", "tech.kubernetes.pod-basics", "tech_opener"),
    (r"terraform|infrastructure as code|\biac\b|state file|plan. and .apply", "tech.devops.iac", "tech_opener"),
    (r"\bdns\b|network|connectivity|unreachable|load balancer", "tech.kubernetes.cluster-networking", "tech_opener"),
    (r"alert|monitor|dashboard|observab", "tech.sre.alert-quality", "tech_opener"),
    (r"pager|on-?call|\bpage\b|incident|outage|\bp1\b|502|tls|cert|oomkilled|triage|bridge|down", "tech.sre.pager-first-ten", "tech_opener"),
    (r"pending|schedul", "tech.kubernetes.pending-pods", "tech_opener"),
    (r"\bpods?\b|kubernetes|k8s|cluster|container", "tech.kubernetes.pod-basics", "tech_opener"),
    (r"pipeline|ci/?cd|build", "tech.devops.pipeline-basics", "tech_opener"),
    (r"secret|vault|credential", "tech.devops.secrets-handling", "tech_opener"),
    (r"design a url|url shortener|shortener", "sd.url_shortener.scale", "design_scale"),
    (r"design|architecture|scale|scal|checkout|failover", "sd.multi_region.scale", "design_scale"),
    (r"lead|own(?:ed)?|responsib", "beh.ownership.high", "star"),
]


def v1_question_id(text: str) -> tuple[str, str]:
    low = (text or "").lower()
    for rx, qid, kind in _RULES:
        if re.search(rx, low):
            return qid, kind
    return "v1.unknown", "default"


def setup_database():
    """Create the test database (for CLI use outside ``manage.py test``).  Returns a teardown callable."""
    import django
    from django.test.runner import DiscoverRunner

    django.setup()
    runner = DiscoverRunner(verbosity=0, interactive=False)
    runner.setup_test_environment()
    old = runner.setup_databases()

    def teardown():
        runner.teardown_databases(old)
        runner.teardown_test_environment()

    return teardown


def make_campaign(tag: str, level: str, round_type: str = "technical"):
    from django.contrib.auth import get_user_model

    from apps.interviews.models import InterviewCampaign, InterviewRound

    uname = f"v1eval_{tag}_{round_type}"[:140]
    user, _ = get_user_model().objects.get_or_create(username=uname, defaults={"email": f"{uname}@example.com"})
    snap = {"experience_level": level, "years_experience": {"junior": 1, "mid": 4, "senior": 7, "lead": 12}[level],
            "target_role": "Kubernetes Engineer", "current_company": "", "primary_technology_name": "Kubernetes",
            "secondary_technologies": ["Terraform", "AWS"], "resume_parsed": {}}
    campaign = InterviewCampaign.objects.create(user=user, title=uname, status="in_progress", experience_level=level,
                                                profile_snapshot=snap, round_count=3)
    return InterviewRound.objects.create(campaign=campaign, round_number=1, round_type=round_type, status="scheduled",
                                         duration_minutes=60, persona_name="Alex")


_QUOTE = re.compile(r"[“\"]([^”\"]{4,120})[”\"]")


def _quoted(text: str) -> list[str]:
    return [q for q in _QUOTE.findall(text or "") if len(q.split()) >= 2]


def run_v1(persona: str, *, round_type: str = "technical", turns: int = 14, seed: int = 1) -> dict[str, Any]:
    from unittest import mock

    from apps.interviews.services import engine

    cand = PERSONAS[persona](seed)
    rnd = make_campaign(persona, cand.level, round_type)
    transcript: list[dict[str, Any]] = []
    with mock.patch("apps.interviews.services.voice_stack.llm_generate_reply", return_value=None):
        st = engine.start_round(rnd)
        rnd.refresh_from_db()
        transcript.append({"speaker": "interviewer", "text": st["message"].content, "move": "intro", "stage": "", "hooks": [],
                           "summary": "", "rubric_names": [], "ask_text": ""})
        fq = st.get("first_question")
        cur_q = fq.content if fq else ""
        if cur_q:
            transcript.append({"speaker": "interviewer", "text": cur_q, "move": "ask", "stage": "", "hooks": _quoted(cur_q), "summary": "",
                               "rubric_names": [], "ask_text": cur_q})
        move = "ask"
        probe_n = 0
        prev_base = ""
        for i in range(turns):
            if not cur_q:
                break
            qid, kind = v1_question_id(cur_q)
            if qid != prev_base:
                probe_n = 0
            t = Turn(utterance=cur_q, qid=qid, base_id=qid, kind=kind, topic="", stage="core", move=move, question_text=cur_q,
                     turn=i + 1, probe_n=probe_n)
            rep = cand.respond(t)
            meta = {"transcription_confidence": rep.meta["stt_confidence"]} if "stt_confidence" in rep.meta else {}
            if rep.meta.get("input_type"):
                meta["input_type"] = rep.meta["input_type"]
            transcript.append({"speaker": "candidate", "text": rep.text, "label": rep.label, "norm": "", "ask_text": cur_q})
            res = engine.submit_answer(rnd, rep.text, meta)
            rnd.refresh_from_db()
            reply_msg = res.get("interviewer_reply")
            reply = reply_msg.content if reply_msg is not None else (res.get("reply") or "")
            nq = res.get("next_question")
            full = (reply + " " + nq.content).strip() if nq is not None else reply
            transcript.append({"speaker": "interviewer", "text": full, "move": "advance" if nq is not None else "reprompt", "stage": "",
                               "hooks": _quoted(full), "summary": "", "rubric_names": [], "ask_text": nq.content if nq is not None else cur_q})
            prev_base = qid
            if nq is not None:
                cur_q = nq.content
                move = "ask"
                probe_n = 0
            else:
                move = "probe" if res.get("advanced") is False and rep.label not in ("clarify", "repeat", "meta", "smalltalk", "injection", "evasive") else "redirect"
                probe_n += 1
        try:
            end = engine.end_round(rnd, "completed")
            closing = end.get("closing_remark") or ""
        except Exception:  # noqa: BLE001
            closing = ""
        if closing:
            transcript.append({"speaker": "interviewer", "text": closing, "move": "close", "stage": "", "hooks": [], "summary": "",
                               "rubric_names": [], "ask_text": ""})
    m = M.session_metrics(transcript)
    m["completed"] = bool(closing)
    return {"kind": round_type, "persona": persona, "seed": seed, "transcript": transcript, "metrics": m}
