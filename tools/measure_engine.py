#!/usr/bin/env python3
"""Start the local engine, use it like a learner would, and print what it costs.

    python tools/measure_engine.py                       # from a checkout (needs build/catalog, or starts with an empty one)
    python tools/measure_engine.py --exe path/to/fixitlab-backend
    python tools/measure_engine.py --json perf.json

Reports startup time, idle memory and CPU, request times, and memory after rounds of common pages and lab sessions.
Memory and CPU are summed over the engine and every program it started. Needs psutil (requirements-desktop.txt).
Everything runs in a throwaway data directory.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
MB = 1024 * 1024
PAGES = (
    "/api/desktop/status/", "/api/technologies/", "/api/technologies/linux/", "/api/scenarios/?page_size=50",
    "/api/scenarios/?search=disk", "/api/categories/", "/api/tags/", "/api/stats/", "/api/progress/",
    "/api/labs/active/", "/api/daily-challenge/", "/api/streak/", "/api/xp/", "/api/tutorials/",
    "/api/certifications/", "/api/journeys/", "/api/interviews/stt/config/",
)
LAB_TECHNOLOGIES = ("linux", "kubernetes", "docker", "vmware", "networking", "terraform", "aws", "windows")


class Client:
    def __init__(self, port: int):
        self.base = f"http://127.0.0.1:{port}"
        self.token = ""
        self.times: dict[str, list[float]] = {}
        self.failures: dict[str, str] = {}
        # A system proxy must not sit between this script and the loopback engine.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, path: str, body: dict | None = None, label: str = "", timeout: float = 120):
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        label = label or path
        request = urllib.request.Request(self.base + path, data=data, headers=headers)
        began = time.perf_counter()
        try:
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            self.failures[label] = f"HTTP {exc.code}"
            return None
        except (OSError, ValueError) as exc:
            self.failures[label] = type(exc).__name__
            return None
        self.times.setdefault(label, []).append((time.perf_counter() - began) * 1000)
        try:
            return json.loads(raw)
        except ValueError:
            return None


def tree(process: psutil.Process) -> list[psutil.Process]:
    try:
        return [process, *process.children(recursive=True)]
    except psutil.Error:
        return []


def memory(process: psutil.Process) -> dict:
    """Resident memory, private memory (what closing the app would give back) and threads."""
    rss = private = threads = programs = 0
    for member in tree(process):
        try:
            info = member.memory_info()
            rss += info.rss
            threads += member.num_threads()
            programs += 1
            try:
                private += member.memory_full_info().uss
            except (psutil.Error, AttributeError):
                private += info.rss
        except psutil.Error:
            continue
    return {"rss_mb": round(rss / MB, 1), "private_mb": round(private / MB, 1), "threads": threads,
            "processes": programs}


def cpu_seconds(process: psutil.Process) -> float:
    total = 0.0
    for member in tree(process):
        try:
            times = member.cpu_times()
            total += times.user + times.system
        except psutil.Error:
            continue
    return total


def idle(process: psutil.Process, settle: float, window: float) -> dict:
    time.sleep(settle)
    before, began = cpu_seconds(process), time.monotonic()
    time.sleep(window)
    spent, lasted = cpu_seconds(process) - before, time.monotonic() - began
    return {**memory(process), "cpu_percent_of_one_core": round(max(0.0, spent) * 100 / lasted, 2),
            "window_seconds": window}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def rows(payload) -> list:
    if isinstance(payload, dict):
        payload = payload.get("results") or payload.get("scenarios") or []
    return payload if isinstance(payload, list) else []


def lab_round(client: Client, scenarios: dict[str, list], number: int) -> int:
    """Start, look at, check and stop one lab per technology. Returns how many started."""
    started = 0
    for technology, found in scenarios.items():
        scenario = found[number % len(found)]
        session = client.call(f"/api/labs/{scenario['id']}/start/", body={}, label="lab start")
        session_id = (session or {}).get("id") or (session or {}).get("session_id")
        if not session_id:
            print(f"  lab did not start: {technology} {scenario.get('slug')}", flush=True)
            continue
        started += 1
        for _ in range(3):
            client.call(f"/api/labs/{session_id}/status/", label="lab status")
        client.call(f"/api/labs/{session_id}/hints/", label="lab hints")
        client.call(f"/api/labs/{session_id}/validate/", body={}, label="lab check")
        client.call(f"/api/labs/{session_id}/stop/", body={}, label="lab stop")
    return started


def measure(args, process: psutil.Process, client: Client, log: Path, began: float) -> dict:
    report: dict = {"platform": f"{platform.system()} {platform.machine()}", "cpu_count": os.cpu_count(),
                    "target": "packaged engine" if args.exe else "source checkout"}
    ready = None
    while time.monotonic() - began < args.start_timeout:
        if ready is None and "FIXITLAB_READY port=" in log.read_text(errors="replace"):
            ready = time.monotonic() - began
        if ready is not None and client.call("/api/desktop/status/", label="first status", timeout=10):
            break
        if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
            raise RuntimeError("the engine stopped while starting")
        time.sleep(0.1)
    else:
        raise RuntimeError(f"the engine did not answer within {args.start_timeout}s")
    report["startup"] = {"ready_line_seconds": round(ready, 2),
                         "first_answer_seconds": round(time.monotonic() - began, 2), **memory(process)}
    client.failures.pop("first status", None)

    report["idle_at_start"] = idle(process, args.settle, args.window)

    session = client.call("/api/desktop/session/", body={}, label="sign in")
    client.token = (session or {}).get("access", "")

    for page in PAGES:  # the first visit pays for imports and caches
        client.call(page, label=f"first {page}")
    report["after_first_visit"] = memory(process)

    scenarios = {}
    for technology in LAB_TECHNOLOGIES:
        found = [s for s in rows(client.call(f"/api/scenarios/?technology_slug={technology}&page_size=12",
                                             label="lab list")) if s.get("id")]
        if found:
            scenarios[technology] = found

    checkpoints, started = [], 0
    for number in range(args.rounds):
        for _ in range(args.repeats):
            for page in PAGES:
                client.call(page)
        started += lab_round(client, scenarios, number)
        checkpoints.append({"round": number + 1, **memory(process)})
        print(f"round {number + 1}/{args.rounds}: {checkpoints[-1]}", flush=True)
    report["rounds"] = checkpoints
    report["labs_started"] = started
    report["idle_after_use"] = idle(process, args.settle_after, args.window)
    report["request_ms"] = {name: {"median": round(statistics.median(values), 1), "max": round(max(values), 1),
                                   "count": len(values)} for name, values in sorted(client.times.items())}
    report["failed_requests"] = client.failures
    return report


def markdown(report: dict) -> str:
    lines = [f"### Engine cost: {report['platform']}, {report['cpu_count']} cores, {report['target']}", "",
             f"Ready line after {report['startup']['ready_line_seconds']} s, first answer after "
             f"{report['startup']['first_answer_seconds']} s. Labs started: {report['labs_started']}.", "",
             "| Moment | RSS MB | Private MB | Threads | Processes | Idle CPU % of one core |",
             "|---|---|---|---|---|---|"]
    moments = [("first answer", report["startup"]), ("idle after start", report["idle_at_start"]),
               ("after first visit of each page", report["after_first_visit"]),
               *[(f"after round {r['round']}", r) for r in report["rounds"]],
               ("idle after use", report["idle_after_use"])]
    for name, m in moments:
        lines.append(f"| {name} | {m['rss_mb']} | {m['private_mb']} | {m['threads']} | {m['processes']} | "
                     f"{m.get('cpu_percent_of_one_core', '')} |")
    lines += ["", "| Request | Median ms | Max ms | Count |", "|---|---|---|---|"]
    slowest = sorted(report["request_ms"].items(), key=lambda kv: -kv[1]["median"])[:20]
    lines += [f"| {name} | {t['median']} | {t['max']} | {t['count']} |" for name, t in slowest]
    if report["failed_requests"]:
        lines += ["", "Requests that failed: " + ", ".join(f"{k} ({v})" for k, v in report["failed_requests"].items())]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", help="a packaged engine; default is this checkout")
    ap.add_argument("--json", help="also write the numbers to this file")
    ap.add_argument("--rounds", type=int, default=4)
    ap.add_argument("--repeats", type=int, default=5, help="visits of every page per round")
    ap.add_argument("--settle", type=float, default=70, help="seconds before the first idle measurement")
    ap.add_argument("--settle-after", type=float, default=150)  # past the 2 minute delayed resets
    ap.add_argument("--window", type=float, default=30, help="seconds over which idle CPU is measured")
    ap.add_argument("--start-timeout", type=float, default=240)
    args = ap.parse_args()

    work = Path(tempfile.mkdtemp(prefix="fxl-perf-"))
    port = free_port()
    env = {**os.environ, "FIXITLAB_DATA_DIR": str(work / "data"), "FIXITLAB_PORT": str(port),
           "FIXITLAB_LAB_RUNTIME": "simulation", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    env.pop("FIXITLAB_LAUNCH_TOKEN", None)
    env.pop("FIXITLAB_PARENT_PID", None)
    if args.exe:
        argv, cwd = [str(Path(args.exe).resolve())], None
    else:
        argv, cwd = [sys.executable, "-m", "desktop.run_server"], BACKEND
        env["DJANGO_SETTINGS_MODULE"] = "config.settings_desktop"
        catalog = ROOT / "build" / "catalog" / "catalog.sqlite3.gz"
        if catalog.is_file():
            env.setdefault("FIXITLAB_CATALOG_DB", str(catalog))
        else:
            print("no build/catalog: measuring with an empty catalog (no labs)", flush=True)

    log = work / "engine.log"
    child = None
    try:
        with log.open("wb") as out:
            began = time.monotonic()
            child = subprocess.Popen(argv, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT)
            process = psutil.Process(child.pid)
            report = measure(args, process, Client(port), log, began)
    except (RuntimeError, psutil.Error) as exc:
        print(f"measurement failed: {exc}", file=sys.stderr)
        print(log.read_text(errors="replace")[-6000:] if log.exists() else "", file=sys.stderr)
        return 1
    finally:
        if child is not None and child.poll() is None:
            members = tree(psutil.Process(child.pid))
            for member in members:
                try:
                    member.terminate()
                except psutil.Error:
                    pass
            for member in psutil.wait_procs(members, timeout=10)[1]:
                try:
                    member.kill()
                except psutil.Error:
                    pass
        shutil.rmtree(work, ignore_errors=True)

    text = markdown(report)
    print(text, flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1), encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
