"""A/B the optional LLM wording layer on the twelve simulated personas (rules only vs rules + LLM wording).

    cd backend && DJANGO_SETTINGS_MODULE=config.test_settings INTERVIEW_LLM_PROVIDER=ollama INTERVIEW_LLM_BASE_URL=http://127.0.0.1:11711/v1 \\
        INTERVIEW_LLM_MODEL=qwen2.5:3b-instruct .venv/bin/python -m apps.interviews.services.v2.eval.llm_ab [--kinds technical_deep_dive] \\
        [--out /tmp/llm_ab] [--seed 1]

The candidates are simulated (not people); the model is whatever the env points at.  Reports per arm: the usual v2 metrics, the share of
interviewer turns whose wording came from the model, guard violation codes, call latency, and writes both transcripts for reading.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter
from pathlib import Path

from .. import llm as llm_pkg
from .. import phrasing
from ..llm import guard
from . import metrics as M
from . import report, runner
from .candidates import CORE_PERSONAS


def _instrument(log: dict):
    real_realise, real_violations, real_provider = phrasing.realise, guard.lead_violations, llm_pkg.get_provider

    def realise(*a, **kw):
        u = real_realise(*a, **kw)
        log["turns"].append({"source": u.source, "words": len(u.text.split()), "text": u.text})
        return u

    def violations(text, **kw):
        v = real_violations(text, **kw)
        log["viol"].update(x.split(":")[0] for x in v)
        if v:
            log["rejected"].append({"text": text, "codes": v})
        return v

    def get_provider(cfg=None):
        p = real_provider(cfg)
        if p is None:
            return None
        real_complete = p.complete

        def timed(system, user, timeout):
            t0 = time.time()
            try:
                return real_complete(system, user, timeout)
            finally:
                log["lat"].append(time.time() - t0)

        p.complete = timed
        return p

    phrasing.realise, guard.lead_violations, llm_pkg.get_provider = realise, violations, get_provider
    return lambda: (setattr(phrasing, "realise", real_realise), setattr(guard, "lead_violations", real_violations),
                    setattr(llm_pkg, "get_provider", real_provider))


def run_arm(kinds, seed: int, llm_on: bool, env: dict) -> dict:
    saved = {k: os.environ.get(k) for k in env}
    for k, v in env.items():
        if llm_on:
            os.environ[k] = v
        else:
            os.environ.pop(k, None)
    llm_pkg.reset_state()
    log = {"turns": [], "viol": Counter(), "rejected": [], "lat": []}
    undo = _instrument(log)
    try:
        runs = [runner.run_v2(k, p, seed=seed) for k in kinds for p in CORE_PERSONAS]
    finally:
        undo()
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    n = len(log["turns"])
    llm_n = sum(1 for t in log["turns"] if t["source"] == "llm")
    lat = sorted(log["lat"])
    return {"runs": runs, "log": log, "summary": runner.summarise(runs), "turns": n, "llm_turns": llm_n,
            "llm_share": round(llm_n / n, 3) if n else 0.0, "stats": dict(llm_pkg.STATS),
            "lat_p50": round(lat[len(lat) // 2], 2) if lat else None, "lat_p95": round(lat[int(len(lat) * 0.95) - 1], 2) if lat else None,
            "lat_max": round(lat[-1], 2) if lat else None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kinds", default="technical_deep_dive")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")
    kinds = args.kinds.split(",")
    env = {k: v for k, v in os.environ.items() if k.startswith("INTERVIEW_LLM_")}
    if not env.get("INTERVIEW_LLM_PROVIDER"):
        raise SystemExit("set INTERVIEW_LLM_PROVIDER (ollama | openai_compat) and INTERVIEW_LLM_BASE_URL / MODEL")
    off = run_arm(kinds, args.seed, False, env)
    on = run_arm(kinds, args.seed, True, env)
    print(report.render_table({"rules only": off["summary"], "rules + LLM wording": on["summary"]}))
    print(f"\nLLM arm: interviewer turns={on['turns']} model-worded={on['llm_turns']} ({on['llm_share']:.0%}); "
          f"guard rejections by code={dict(on['log']['viol'])}; stats={on['stats']}; "
          f"call latency p50/p95/max = {on['lat_p50']}/{on['lat_p95']}/{on['lat_max']} s")
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for arm, name in ((off, "rules"), (on, "llm")):
            for r in arm["runs"]:
                (out / f"{name}--{r['kind']}--{r['persona']}.md").write_text(report.render_transcript_md(r), encoding="utf-8")
        (out / "rejected.json").write_text(json.dumps(on["log"]["rejected"], indent=1))
        (out / "llm_turns.json").write_text(json.dumps([t for t in on["log"]["turns"] if t["source"] == "llm"], indent=1))
        (out / "summary.json").write_text(json.dumps({"off": off["summary"], "on": on["summary"], "llm_share": on["llm_share"],
                                                      "stats": on["stats"], "viol": dict(on["log"]["viol"]),
                                                      "lat": [on["lat_p50"], on["lat_p95"], on["lat_max"]]}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
