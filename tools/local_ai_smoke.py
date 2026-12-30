"""Set up local AI for real, as a new install would: run on a clean CI machine, never on a learner's.

Downloads Ollama's server build into a temporary data folder, is killed part way, starts again and carries on by
itself, checks the signature, starts the server and pulls the smallest supported model; is closed part way through
that too, carries on again, and generates one answer.
No account or key is configured anywhere.

    python tools/local_ai_smoke.py
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
MODEL = "qwen2.5:1.5b"


def setup_django() -> None:
    sys.path.insert(0, str(BACKEND))
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_desktop"
    import django

    django.setup()


def wait(job) -> None:
    last = ""
    while job.state == "running":
        if (line := f"{job.percent:5.1f}% {job.message}")[:8] != last[:8]:
            print(line, flush=True)
            last = line
        time.sleep(1)
    if job.state != "done":
        raise SystemExit(f"setup {job.state}: {job.error}")
    print(job.message, flush=True)


def interrupted_start() -> None:
    """Ask for local AI as the wizard does, then die in the middle of the download."""
    from desktop import ollama, ollama_server

    job = ollama.request_setup(MODEL)
    part = ollama_server.part_path()
    while job.state == "running":
        if part.is_file() and part.stat().st_size > 50_000_000:
            print(f"killed with {part.stat().st_size} bytes downloaded", flush=True)
            os._exit(0)
        time.sleep(0.05)
    raise SystemExit(f"setup ended before it could be interrupted: {job.state} {job.error or job.message}")


def pulled_mb(message: str) -> int:
    """The megabytes of the model that have arrived, from a progress message ("pulling x (12 / 940 MB)")."""
    found = re.search(r"pulling \w+.*\((\d+) / (\d+) MB\)", message)
    return int(found[1]) if found and int(found[2]) > 500 else 0


def resumed_job():
    from desktop import jobs, ollama

    assert ollama.resume_setup()
    while jobs.latest("ai-setup") is None:
        time.sleep(0.02)
    return jobs.latest("ai-setup")


def interrupted_model() -> None:
    """Start again (the server download carries on), then close the app in the middle of the model."""
    from desktop import config_store, ollama, ollama_server

    part = ollama_server.part_path()
    have = part.stat().st_size
    assert config_store.load()["ai_setup"] == "pending" and have > 0, "nothing to resume"
    assert ollama.find_binary() is None, "this machine already has an Ollama: the test needs one without"
    print(f"resuming from {have} of {ollama_server.build().size} bytes", flush=True)
    job = resumed_job()
    while job.state == "running":
        if pulled_mb(job.message) >= 400:
            print(f"closed at: {job.message}", flush=True)
            ollama.stop_server_we_started()
            os._exit(0)
        time.sleep(0.05)
    raise SystemExit(f"setup ended before the model could be interrupted: {job.state} {job.error or job.message}")


def finish() -> None:
    from desktop import config_store, ollama, ollama_server

    assert config_store.load()["ai_setup"] == "pending", "nothing to resume"
    job = resumed_job()
    try:
        first = 0
        while job.state == "running" and not first:
            first = pulled_mb(job.message)
            time.sleep(0.01)
        print(f"model carried on from: {job.message}", flush=True)
        assert first >= 200, "the model download started again from nothing"
        wait(job)
        program = ollama_server.binary()
        assert program and program.startswith(os.environ["FIXITLAB_DATA_DIR"]), program
        ollama_server.verify_signature(ollama_server.installed()[ollama_server.VERSION])
        status = ollama._get_json("/api/status", timeout=10)
        print("server:", ollama._get_json("/api/version"), status, flush=True)
        assert status["cloud"]["disabled"] is True, status
        request = urllib.request.Request(
            ollama.base_url() + "/v1/chat/completions", method="POST", headers={"Content-Type": "application/json"},
            data=json.dumps({"model": MODEL, "messages": [{"role": "user", "content": "Say hello."}],
                             "max_tokens": 20}).encode())
        with urllib.request.urlopen(request, timeout=300) as response:
            answer = json.load(response)["choices"][0]["message"]["content"]
        print("answer:", answer, flush=True)
        assert answer.strip()
        cfg = config_store.load()
        assert (cfg["ai_setup"], cfg["interview_llm"], cfg["ollama_model"]) == ("", "ollama", MODEL), cfg
        unpacked = ollama_server.size_on_disk()
        print(f"server on disk: {unpacked} bytes (planned for {ollama_server.disk_needed()})", flush=True)
        assert unpacked <= ollama_server.disk_needed()
    finally:
        ollama.stop_server_we_started()
        if ollama.server_log().is_file():
            print("--- server log ---", ollama.server_log().read_text(errors="replace")[-8000:], sep="\n", flush=True)
    time.sleep(2)
    assert not ollama.running(), "the server outlived the app"
    print("OK", flush=True)


def main() -> None:
    if len(sys.argv) > 1:
        setup_django()
        {"start": interrupted_start, "model": interrupted_model, "finish": finish}[sys.argv[1]]()
        return
    with tempfile.TemporaryDirectory(prefix="fxl-ai-", ignore_cleanup_errors=True) as tmp:
        env = {**os.environ, "FIXITLAB_DATA_DIR": str(Path(tmp) / "data"), "OLLAMA_MODELS": str(Path(tmp) / "models"),
               "PYTHONUTF8": "1"}
        for phase in ("start", "model", "finish"):
            subprocess.run([sys.executable, __file__, phase], env=env, check=True, timeout=2400)


if __name__ == "__main__":
    main()
