#!/usr/bin/env python3
"""What the local AI costs while the app is in use: memory, answer time and how the engine keeps responding.

    python tools/measure_local_ai.py [--models gemma3:4b qwen2.5:1.5b] [--json ai.json] [--check]

Starts the engine (with build/catalog if present), sets up the app's own Ollama in a temporary folder, asks the
model for interview turns with the prompts the app sends, and reads the engine's pages meanwhile. Run on a clean CI
machine, never a learner's. --check fails when a model the app would offer on this much memory is over
tools/local_ai_budgets.json. The interface (Electron) is not part of the sum.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tools")]

import measure_engine as engine  # noqa: E402

GB, MB = 1024 ** 3, 1024 ** 2
PAGES = ("/api/desktop/status/", "/api/technologies/", "/api/scenarios/?page_size=50", "/api/scenarios/?search=disk")
TURNS = (
    ("I would check df first, then look for deleted files still held open with lsof.", "How would you free the space safely?"),
    ("We restart the pod and see whether the readiness probe passes afterwards.", "What would you look at before restarting it?"),
    ("I roll back the deployment and compare the config map with the last release.", "How do you know the rollback worked?"),
    ("The RAID array is degraded, so I check which disk failed and order a spare.", "What do you tell the service owner?"),
) * 2


def total_ollama() -> int:
    size = 0
    for process in psutil.process_iter(["name"]):
        try:
            if "ollama" in (process.info["name"] or "").lower() or "llama" in (process.info["name"] or "").lower():
                size += process.memory_info().rss
        except psutil.Error:
            continue
    return size


def page_times(client, seconds: float = 0, until: threading.Event | None = None) -> list[float]:
    client.times.clear()
    end = time.monotonic() + seconds
    while time.monotonic() < end or (until is not None and not until.is_set()):
        for page in PAGES:
            client.call(page, timeout=60)
        time.sleep(0.5)
    return sorted(t for values in client.times.values() for t in values)


def p95(values: list[float]) -> float:
    return round(values[int(0.95 * (len(values) - 1))], 1) if values else 0.0


def answers(model: str) -> list[float]:
    from apps.interviews.services.v2.llm import guard
    from apps.interviews.services.v2.llm.base import LLMConfig
    from apps.interviews.services.v2.llm.openai_compat import OpenAICompatProvider
    from desktop import ollama

    provider = OpenAICompatProvider(LLMConfig(provider="ollama", base_url=ollama.base_url() + "/v1", model=model))
    seconds = []
    for said, question in TURNS:
        user = guard.build_user_prompt(move_type="probe", ack="neutral", style="friendly", locale="en", persona_name="Alex",
                                       draft="Thanks for that.", question_text=question, hook=said, summary=said, transcript=said)
        began = time.monotonic()
        provider.complete(guard.SYSTEM_PROMPT, user, 600)
        seconds.append(round(time.monotonic() - began, 2))
        print(f"{model}: answer in {seconds[-1]} s", flush=True)
    return seconds


def measure_model(model: str, client, engine_process) -> dict:
    from desktop import jobs, ollama

    job = ollama.request_setup(model)
    while job.state == "running":
        time.sleep(2)
    if job.state != "done" or not ollama.running():
        return {"model": model, "error": job.error or job.message or jobs.latest("ai-setup").message}
    free_before, swap_before = psutil.virtual_memory().available, psutil.swap_memory().used
    done, result = threading.Event(), {}
    pages: list[float] = []
    reader = threading.Thread(target=lambda: pages.extend(page_times(client, until=done)))
    psutil.cpu_percent()
    reader.start()
    try:
        seconds = answers(model)
        cpu = psutil.cpu_percent()
        loaded = ollama._get_json("/api/ps", timeout=10) or {}
        result = {
            "model": model, "first_answer_s": seconds[0], "warm_answer_median_s": round(statistics.median(seconds[1:]), 2),
            "warm_answer_max_s": max(seconds[1:]), "ollama_rss_mb": round(total_ollama() / MB),
            "model_loaded_mb": round(sum(m.get("size", 0) for m in loaded.get("models", [])) / MB),
            "available_before_mb": round(free_before / MB), "available_with_model_mb": round(psutil.virtual_memory().available / MB),
            "swap_grew_mb": round(max(0, psutil.swap_memory().used - swap_before) / MB),
            "cpu_percent_of_machine": cpu,
        }
    finally:
        done.set()
        reader.join()
        body = json.dumps({"model": model, "keep_alive": 0}).encode()
        urllib.request.urlopen(urllib.request.Request(ollama.base_url() + "/api/generate", data=body), timeout=60).read()  # noqa: S310
        ollama.stop_server_we_started()
    result["page_p95_ms_while_answering"] = p95(pages)
    result["engine_private_mb"] = engine.memory(engine_process)["private_mb"]
    return result


def check(report: dict) -> list[str]:
    """Budgets apply to the model the app would choose for this much memory; others are only reported."""
    from desktop import system_probe

    budgets = json.loads((ROOT / "tools" / "local_ai_budgets.json").read_text())
    chosen = system_probe.recommend(report["ram_gb"])["ollama_model"]
    over = [f"idle pages p95 {report['page_p95_ms_idle']} ms"] if report["page_p95_ms_idle"] > budgets["page_p95_ms_idle"] else []
    for row in report["models"]:
        if row["model"] != chosen:
            continue
        if "error" in row:
            return over + [f"{chosen}: {row['error']}"]
        over += [f"{chosen}: {key} {row[key]} over {limit}" for key, limit in budgets["chosen_model"].items() if row[key] > limit]
    return over


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", default=["qwen2.5:1.5b", "gemma3:4b"])
    ap.add_argument("--json")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="fxl-ai-cost-"))
    os.environ.update(FIXITLAB_DATA_DIR=str(work / "ai"), OLLAMA_MODELS=str(work / "models"),
                      DJANGO_SETTINGS_MODULE="config.settings_desktop", PYTHONUTF8="1")
    import django

    django.setup()
    port = engine.free_port()
    env = {**os.environ, "FIXITLAB_DATA_DIR": str(work / "engine"), "FIXITLAB_PORT": str(port)}
    catalog = ROOT / "build" / "catalog" / "catalog.sqlite3.gz"
    if catalog.is_file():
        env["FIXITLAB_CATALOG_DB"] = str(catalog)
    log = work / "engine.log"
    with log.open("wb") as out:
        child = subprocess.Popen([sys.executable, "-m", "desktop.run_server"], cwd=ROOT / "backend", env=env,
                                 stdout=out, stderr=subprocess.STDOUT)
    try:
        client = engine.Client(port)
        deadline = time.monotonic() + 300
        while not client.call("/api/desktop/status/", timeout=10):
            if time.monotonic() > deadline or child.poll() is not None:
                print(log.read_text(errors="replace")[-6000:], file=sys.stderr)
                return 1
            time.sleep(1)
        client.token = (client.call("/api/desktop/session/", body={}) or {}).get("access", "")
        page_times(client, 5)  # the first visit pays for imports
        process = psutil.Process(child.pid)
        report = {"platform": f"{platform.system()} {platform.machine()}", "cpu_count": os.cpu_count(),
                  "ram_gb": round(psutil.virtual_memory().total / GB, 1),
                  "page_p95_ms_idle": p95(page_times(client, 20)), "engine": engine.memory(process),
                  "models": [measure_model(m, client, process) for m in args.models], "failed_requests": client.failures}
    finally:
        child.terminate()
    text = f"### Local AI cost: {report['platform']}, {report['cpu_count']} cores, {report['ram_gb']} GB\n\n```json\n" \
           + json.dumps(report, indent=1) + "\n```\n"
    print(text, flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1), encoding="utf-8")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    over = check(report) if args.check else []
    for line in over:
        print(f"::error::{line}", flush=True)
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
